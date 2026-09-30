---
uid: 1aba710c
subsystem_home: library/   # v1.95 A5: the folder this subsystem lives in; the shipped map places it in the layer that folder belongs to
type: project
state: active
status: active
title: Tropo Library
description: 'Tropo Library (NARROWED v1.8) — content-storage substrate: packs (library/packs/*), crew-narrative files (captains-log, crew-status-reports), library content storage. Canonical OS documentation re-homed to NEW tropo-documentation hub (f87e33f0) per Mike-A46 v1.8 mid-cycle resolution of brief D4. Subject-specific docs re-homed to their describing subsystem via per-doc judgment.'
owner: argus
created: 2026-04-21
modified: 2026-05-25
modified_by: orpheus-o11
created_by: argus-a31
v1_8_naming_resolved: true
tags:
  - library
  - subsystem-hub
  - build
  - standing
  - p0
subsystem_name: tropo-library
subsystem_scope: '(NARROWED v1.8) Content-storage substrate: packs (library/packs/*), crew-narrative files (captains-log, crew-status-reports), library content-storage. EXCLUDES canonical OS documentation (now at tropo-documentation hub f87e33f0).'
file_ext: md
schema_version: 2
extraction_scope: ship
slug: tropo-library
lifecycle: standing
last_release_reflected: "1.97.0"
aligned_with: 8a4e21c5
release_history:
  - release_uid: f01511b08f86
    release_version: "1.97.0"
    summary: 'The Library owns what the Studio knows and how it is read. Orient retrieval, source tiers and agent adoption are accepted and natively closed for v1.97. The six fixed reader cases returned 10/10 required sources and 12/15 expected passages in the scored window; Mike accepted the three retained omissions. These results apply to those cases, while historical retrieval, pruning and Librarian evidence remain separately recorded. The Company Brain’s three doors—read-only knowledgebase mounts, curated ingest and cited query-time reach—and its document/derived-fact layers remain the agreed design. Acceptance of Orient does not claim a running company-wide composition or completed entity resolution.'
    registry_uid: 55c76864
    derived_from: capabilities_touched
  - release_uid: 4920ce3a
    release_version: 1.20.0
    summary: v1.20.0 ship — kernel substrate work. governance-contract.capsule v1.0 authored at .tropo/capsules/ — typed primitive completing v1.18.0 capsule-body-as-pedagogy precedent for folder governance. Capsule library reaches 15 of 42 capsules under 5-section pedagogy pattern (4 v1.18.0 + 10 v1.19.0 + 1 v1.20.0). File-level governance via type contracts AND folder-level governance via new typed primitive compose without overlap.
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: f6d7719f
    release_version: 1.19.0
    summary: 'v1.19.0 ship — kernel substrate work: 10 capsules refactored to the 5-section pedagogy pattern (Intent / Schema / State Machine / Validation Rules / Composes-With) with .history.md companions governed by capsule-history.capsule (5ec083a3). Capsules: project-plan / release-plan / release / ship-artifact / task / tool / pipeline-run / session-agent / pipeline / how-to. Avg ~46% active-body line reduction; substrate-load-bearing content preserved. Combined with v1.18.0''s 4 capsules, the capsule-body-as-pedagogy pattern is now operational across 14 of 42 capsules. Stream D update: hub Current State narrative refreshed to reflect KB articles'' new canonical location (vault/files/, navigable via subsystem hub member lists).'
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: 1b4bb15a
    release_version: 1.9.0
    summary: library/the-workshop-manifesto.md → library/the-studio-manifesto.md filename rename (UID fbb13cca preserved; body restored from Mike's backup per historical-preservation discipline); library docs concept-word sweep. Hub promoted to ship.
    registry_uid: 1b4bb15a
    derived_from: capabilities_touched
  - release_uid: e8a7c4d2
    release_version: 1.6.0
    summary: 'v1.4 → v1.6 catch-up. Workshop manifesto v1.0.2 (fbb13cca, v1.4); Tropo Handbook rev 3 (c92ae197, v1.4 → status:published v1.7 Stream B5); how-pipelines-work.md (v1.5); how-to-maintain-your-vault.md (v1.5); capsule-vs-instance-naming.md (9b3e8c47, v1.6); how-tropo-subsystems-work.md (0b9188b9, NEW v1.7 Stream A4). Hub scope itself reframed v1.7 Stream D1: storage-substrate moved to Rendering + Governance; library/ + .tropo/kb/ content authority is the new scope. Placeholder name retained pending v1.8.'
    registry_uid: 0e00daf6
    derived_from: manual_authoring
  - release_uid: a676a5f2
    release_version: 1.7.0
    summary: 'v1.7 ship: NEW how-tropo-subsystems-work.md (0b9188b9, A4) consolidating v1.7 substrate; collection restoration (4c1f8a26 moved from collections/master/ to vault-root collections/ per v1.3 cite alignment; A2); Tropo Handbook frontmatter currency fix (c92ae197, draft → published, 1.4.0-draft → 1.7.0; B5); KB how-naming-conventions-work.md re-indexed (B7); SCOPE REFRAME (D1) — content authority replacing storage substrate framing; placeholder name retained pending v1.8 Documentation thesis. Sa.hub-groomer dogfood for this hub deferred to v1.8 first-real-use per Patient Honing (substrate verified via cold-boot 130 PASS-WITH-FINDINGS; in-cycle Round 2 remediation pressure took priority).'
    registry_uid: 72037877
    streams_touched:
      - A
      - B
      - D
    derived_from: manual_authoring
  - release_uid: 14e5f79c
    release_version: 1.8.0
    summary: 'v1.8 ship: hub NARROWED scope (content-storage substrate + starter packs + crew-narratives ONLY; canonical OS documentation re-homed to NEW tropo-documentation hub f87e33f0 per Mike-A46 mid-cycle elevation); 41 capabilities at narrowed scope; v1_8_naming_pending flipped to v1_8_naming_resolved.'
    registry_uid: a03c7196
    streams_touched:
      - A
      - B
      - E
      - F
      - K
    derived_from: capabilities_touched
member_of:
  - aae9a37b
---

## Charter

Content that is neither capsule, script nor governance: the handbook, the manifesto, packs, narratives, and dated history that has retired from live surfaces. The place hub prose goes when the hubs thin to registry rows. Read at need, never at boot.

Charter dated 2026-09-05 by metis-g121; the subsystem list was ruled by Mike on 2026-09-07 ("yes, 9, retire the prose").

## What it owns today

- `library/` at the Studio root — 79 tracked files (`git ls-files library | wc -l`, commit `0e8fb4f57`). Not `vault/library/`, which has never existed; corrected in the registry and in this file's `subsystem_home` 2026-09-07 (`ef4809ad8`).
- Three packs at `library/packs/` — `agent-identity`, `governed-work`, `verification` — each carrying a README, walkthrough and verification receipts.
- The long document for strangers: `library/the-studio-manifesto.md` (`fbb13cca`). A stranger's how-to pages are the Tropo documentation (navigation `f015e2d4c58d`), which replaced the retired single long guide on 2026-09-29; its verbatim copy is in `library/handbook-history/`.
- Crew narratives: the append-only `library/captains-log.md` (`42aca2a4`) and `library/crew-status-reports/`; 24 documents at `library/docs/` (`ls library/docs | wc -l`); superseded governance editions at `library/operating-agreement-archive/`.
- Its own governance: `library/CAPSULE.md` (`a5e2b467`, owner orpheus) under the folder contract `vault/files/f146d74d.md`.

## Current account

Architecture Review v5, section 2 — The system map — three layers, nine subsystems, and a CI lane outside them — at `docs/architecture-review-v5/`, measured at commit `51803f445` on 2026-09-08. It carries the ruling, bands this subsystem `primitives` off its home folder, and counts 7 index records declaring it (`vault/00-index.jsonl`, built 2026-09-08 20:32 here; the review calls that column a floor). Retiring the hub prose is open task `vault/files/f01578e255b6.md`, `status: new`.

## History

The prose this body replaces ran 2,623 words, last edited 2026-09-14 (`git log -1 --date=short -- vault/files/1aba710c.md`). It retires to `library/subsystem-hub-history/` as dated history. At commit `0e8fb4f57` that folder holds a README and none of the prose: the move is the owner's step, landing in this same commit. The release rows above are derived and stay as found.
