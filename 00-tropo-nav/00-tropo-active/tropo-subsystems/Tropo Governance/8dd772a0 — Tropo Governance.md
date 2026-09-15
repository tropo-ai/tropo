---
uid: 8dd772a0
subsystem_home: .tropo/   # v1.95 A5: the folder this subsystem lives in; the shipped map places it in the layer that folder belongs to
type: project
status: evergreen
state: active
title: Tropo Governance
description: Living history of Tropo Governance — architectural invariants, ADRs, operating principles, verification instruments (sa.cold-boot / sa.research / sa.arch-specs / sa.skeptic), three-instrument discipline, kernel validator. One subsystem spanning governance + verification per sa.research 029.
owner: argus
created: 2026-04-14 00:00:00+00:00
modified: 2026-08-26
modified_by: vela-v74
tags:
  - governance
  - tvs
  - subsystem-hub
  - build
  - standing
  - p0
subsystem_name: tropo-governance
subsystem_scope: ADRs (35+), operating principles, architectural invariants (ADR-035/032/031/024/036/037), verification instruments (sa.cold-boot/research/arch-specs/skeptic), three-instrument discipline.
file_ext: md
schema_version: 2
extraction_scope: ship
slug: tropo-governance
primary_collection: 11ebe520
tasks_collection: b6fe95ef
member_of:
  - aae9a37b
lifecycle: standing
created_by: argus-a23
last_release_reflected: "1.98.0"
aligned_with: 8a4e21c5
release_history:
  - release_uid: f015f934b8e4
    release_version: "1.98.0"
    summary: 'Governance owns the rules the crew and the box run under. v1.98 closes three of them at the point where a fact was read twice: the briefing version now has one reader that all three build and publish paths call, so a box cannot be sealed carrying another release''s notes; the completion gate attributes a published event by the release tag the event itself declares, so verification can reach green again after three releases in which it could not; and the shipped Vault write guide points only at files that ship, so a first-time user''s first instruction is one they can follow. The human instruments were excused by the founder''s explicit recorded judgement, and the release''s own motion was measured against a definition ruled before the run.'
    registry_uid: d3d88409
    derived_from: capabilities_touched
  - release_uid: f01511b08f86
    release_version: "1.97.0"
    summary: 'Governance owns the rules the crew and the box run under. The assembled v1.97 includes claim-aware release checks, a shared selection policy, explicit exclusions and human excusals, and the roadmap as the source of release placements. The real rehearsal on candidate 5098 recorded four passing stages, failed retirement on the Captain’s Log verifier mismatch, and did not run successor. Mike accepted that disclosed result and excused F1 for v1.97; it remains EXCUSED / NOT VERIFIED and unqualified. The later-calendar return is separately excused. Self-Healing adds an explicit obligation to raise and file improvements. These accepted limits are retained alongside the completed development records.'
    registry_uid: c30647f1
    derived_from: capabilities_touched
  - release_uid: f01576b6ade3
    release_version: "1.96.0"
    summary: 'Governance owns the rulings. v1.96 records Mike''s principle that gates on his path warn, explain and let him decide; the fire-path hold released for the promotion shape; the memory brief closed as shipped; four tasks cut to v1.97 by decision.'
    registry_uid: 932251fb
    derived_from: capabilities_touched
  - release_uid: 64b10a96
    release_version: "1.93.0"
    summary: 'v1.93 is the one-member release that answers one question: did releasing actually get cheaper. The release runner drives the real release for the first time — every deterministic step machine-executed, every halt a declared judgment or an unmet precondition with a paste-able command — and the machine scores its own fire for the first time (the card v1.92 could not produce). The target: Mike''s judgments unchanged, the mechanical tax (v1.92: ~20 CLI invocations, 4 live repairs, 6 hand-authored events) eliminated. Gesture count and scorecard publish beside the version, whatever they say.
'
    registry_uid: 0e03fac5
    derived_from: capabilities_touched
  - release_uid: b7f176ab
    release_version: 1.92.0
    summary: "v1.92 conforms the release runtime to the pipeline that already governs it. Every one of 634913c2's twelve leaves now binds exactly one executor; every stop site in the build path declares whether it earned the right to stop (120 sites, 28 priced / 16 warn / 65 misuse, enumerated by AST); the completion verifier reads what producers actually write and returned complete for the first time in this Studio's history; the governance preflight gained a producer for its inputs and the lock now runs its own boundary. The dev-pipeline ships fully formed, the retirement driver walks its eight steps against the real playbook, and the subsystem-registry deriver stops churning identity. Proven by shipping v1.92 itself through the new path, every step run."
    registry_uid: 622755f8
    derived_from: capabilities_touched
    # Same release, re-vesseled after 088e21aa/42261546's abandon+re-lock
    # (vela-v74, 2026-08-26; content unchanged, identity only). Not a field
    # — the abandoned entry is unindexed/unshipped, and a real field here
    # would be a dangling UID cross-reference in the built box.
  - release_uid: e4f5353a
    release_version: 1.91.0
    summary: "v1.91 ship: the release path made honest about itself. Every declared release event now has exactly one writer named in its own declaration; the four orphaned events (completion_verified, fire_authorized, orchestrator_invoked, scope_locked) gained emitters and the overloaded package_frozen was split by assertion into bytes-produced and evidence-bound. One reader answers each question, one receipt shape serves both the freeze gate and the publisher (they previously shared one field of ten), and the authorisation allowlist derives from the declared event set instead of a hand-kept list. The build reaches its own gates rather than refusing at enforcement; everything that can refuse the outward act now refuses before the fire; the retirement procedure gained an observer that reads all eight of its steps. tropo-events.capsule moved v1.11 to v1.13 (registering tropo.release.scope_locked under Mike's word). 23 of 23 non-deferred acceptance criteria verified green on their own locked commands, each paired by an agent that did not build it."
    registry_uid: 9db48800
    derived_from: capabilities_touched
  - release_uid: 37d7b13a
    release_version: 1.54.0
    summary: v1.54 Lane V V2 + V3 + Lane R R1 capsule schema amendments at release.capsule v3.6→v3.7 (substrate_verify_twice_findings field + Rule 14 extended derivation + Check 26 + path-pattern table) + doc-spec.capsule v1.0.1→v1.0.2 (mirror substrate_verify_twice_findings field + Check 15). Governance-class kernel substrate touch.
    registry_uid: abf01a03
    derived_from: capabilities_touched
  - release_uid: 6632f651
    release_version: 1.27.0
    summary: 'v1.27.0 ship — Dev-Pipeline Enforcement Hardening governance contributions. AMENDED validate-capability-membership.py (Stream A) — Rule 11/Rule 12/Check 21 fire on status:shipped (post-v1.21.0 convention) in addition to legacy status:done. NEW brief-based fallback derives structural-consistency from release entry''s own capabilities_touched + hub_summaries when no shipped_release_plan exists. NEW grace-period mechanism honors sweep_history_backfilled_at flag (INFO not ERROR on Stream-E-backfilled entries). NEW R12-brief-capabilities-no-uid-shape finding (v1.27.0.1 bundled remediation per sa.skeptic-005 P0-2). NEW tropo-validate.py check_release_documentation_deliverables() function (Stream C) — verifies state:active shipped release has hub-body Change Log + RELEASE-NOTES + channels/releases.md coverage for current version. WARN at v1.27.0 grace period; ERROR ratchet planned v1.28.0+. STREAM E historical sweep — 7 release entries (v1.16.0 → v1.24.0) backfilled with subsystems_touched
      + 31 retroactive registry rows + 2 legacy grace-flag entries. Closes the silent bypass that let v1.20.0 → v1.26.0 ship without documentation enforcement firing. Mike-A59 directive operationalized at substrate level: skipping discipline should be deliberate, not absent.'
    registry_uid: 8a4e21d5
    derived_from: capabilities_touched
  - release_uid: bcdf390c
    release_version: 1.26.0
    summary: 'v1.26.0 ship — Memory Subsystem v2 → v3 governance contributions. NEW [score formula doctrine (5f2c1b94)](../../.tropo-studio/score-formula-doctrine.md) — governance-class document declaring the composite math for memory ranking (HN-adapted recency decay + Reddit Hot log-compressed usage + Wilson lower bound for explicit pins + subtype weight). Initial calibration thresholds 0.55/0.30/0.10 (v1.26.0.1 recalibrated from 0.65/0.35/0.15 per Stream 8 sa.skeptic P1-5 finding). AMENDED tropo-validate.py with `check_memory_typing()` — 7 validation checks against memory.capsule v1.0; WARN severity at v1.26.0 grace period; ERROR ratchet planned. CLOSED ADR-020 (Curator Protocol) + ADR-021 (Historian Protocol) — both accepted March 2026, operationalized at v1.26.0 in one composable sa.memory-curator agent rather than two separate protocols (earn-the-abstraction strict). HONEST PIPELINE FINDING surfaced post-ship: dev-pipeline''s `update-subsystem-canonical-docs` executor (v1.9.2 substrate)
      skipped v1.26.0 documentation derivation because the post-v1.21.0 brief-based release pattern bypasses the executor''s plan-based input. Filed as roadmap follow-up: dev-pipeline enforcement hardening cycle to extend Pure Enforcement gates + executor to brief-based releases.'
    registry_uid: f1b3e4d8
    derived_from: capabilities_touched
  - release_uid: 4920ce3a
    release_version: 1.20.0
    summary: v1.20.0 ship — kernel governance authority. NEW typed primitive governance-contract.capsule v1.0 (UID 7901662b) authored at .tropo/capsules/. Lock C Layer 2 operationalized. 13 governance-contract instances authored under this typed primitive at vault/files/<uid>.md, replacing per-folder .tropo-studio/CAPSULE.md substrate for heterogeneous folders. Validator extension check_governance_contract_typing() added to tropo-validate.py at WARN severity (ratchets to ERROR at v1.21.0+). Convergence machinery now lives in governance hub as typed primitive.
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: f6d7719f
    release_version: 1.19.0
    summary: v1.19.0 ship — kernel capsule library refactor + cross-cutting governance touches. Capsules in this hub's governance shape (release-plan, release, capsule-history adjacency through pattern) refactored to v1.18.0 5-section pedagogy pattern; capsule-history.capsule (5ec083a3) governs all 10 new .history.md companions. Validators remain at v1.18.0 state; no v1.19.0 validator extension required given migration-mechanic nature of work. Per OP 11 (Verify Against Canonical Reference), all migration mechanics verified against canonical capsule contracts before execution.
    registry_uid: pending
    derived_from: capabilities_touched
  - release_uid: 2b7d9f1c
    release_version: 1.12.2
    summary: v1.12.2 hardens governance via standalone validate-release-manifest.py — 23 ship-artifact validation checks per capsule v1.1.4 become mechanically enforceable at ship-artifact-authoring-time (not just at build-time). Mirrors v1.10's enforcement promotion thesis applied to the new ship-artifact substrate v1.12.1 made operational. Once this exists, every Phase 2/4/5 implementation in subsequent v1.12.3-v1.12.5 cycles gets validated against the same checks. tropo-work hub Current State refreshed at v1.12.1 reflection (project-tree cycle defect fix + 242-node restoration documented).
    registry_uid: 29d9d821
    derived_from: capabilities_touched
  - release_uid: 8e9d5b3f
    release_version: 1.12.1
    summary: v1.12.1 closes Phase E deferral from Phase D project-plan c8f2a1d7 (Mike-personally-locked 2026-04-25 with 'starter/ deletion fires post-Phase-E'). Restores governance directive after 16 generations of erosion. Build-Release Pipeline arch-spec 747c33c9 + ship-artifact.capsule v1.1.4 become operational (were locked but inert). Plus project-tree cycle defect fix + rebuild-vault.py cycle-detection hardening (governance-class drift-prevention). Plus 'starter' vocabulary swept from active substrate per Mike-A51 directive 2026-05-08.
    registry_uid: 191785c5
    derived_from: capabilities_touched
  - release_uid: d3861073
    release_version: 1.12.0
    summary: 'v1.11 ship: Pure Enforcement substrate extended with Check 24 in validate-capability-membership.py — L1 canonical entry MUST reference all 7 active subsystem hub UIDs by UID; ERROR in STRICT mode. New drift-prevention check formalizes the L1/L2/L3 documentation hierarchy as enforceable substrate, not just architectural intent. Also: TROPO-CONTROL.md amended to reference L1 canonical entry; .tropo-studio/CAPSULE.md boot contract amended with L1 read as first step. The L1/L2/L3 model is governance-class architectural decision (Mike-A50 2026-05-08); validator codifies one-way reference flow + hub coverage. Governance hub last_release_reflected: 1.10.0 (current); v1.11 brings v1.11 row + bump.'
    registry_uid: 9a230150
    derived_from: capabilities_touched
  - release_uid: c3aac804
    release_version: 1.11.0
    summary: 'v1.11 ship: Pure Enforcement substrate extended with Check 24 in validate-capability-membership.py — L1 canonical entry MUST reference all 7 active subsystem hub UIDs by UID; ERROR in STRICT mode. New drift-prevention check formalizes the L1/L2/L3 documentation hierarchy as enforceable substrate, not just architectural intent. Also: TROPO-CONTROL.md amended to reference L1 canonical entry; .tropo-studio/CAPSULE.md boot contract amended with L1 read as first step. The L1/L2/L3 model is governance-class architectural decision (Mike-A50 2026-05-08); validator codifies one-way reference flow + hub coverage. Governance hub last_release_reflected: 1.10.0 (current); v1.11 brings v1.11 row + bump.'
    registry_uid: 40eda74d
    derived_from: capabilities_touched
  - release_uid: 407e7bea
    release_version: 1.10.0
    summary: 'v1.10 ship: Pure Enforcement — the soft-gates v1.7-v1.9.x introduced as WARNING / honor-system become ERROR-level + hard-gated at the build step. validate-capability-membership.py mode default flipped from SOFT (v1.8-v1.9 semantics) to STRICT (v1.10+); Checks 19-23 at ERROR; new Rule 11 (subsystem-registry consistency) + Rule 12 (release.subsystems_touched matches derived(release-plan.capabilities_touched)) + structural-consistency check added. Pre-v1.9.2 cycles grandfathered (release_version comparison + capsule_version check + explicit UID set) — v1.9.2 was the first cycle whose subsystems_touched was actually derived mechanically; reconstructing strict-derivation-compatible historical data is retroactive standards. build-release.py wired with Step 0 pre-flight gate that runs the validator before any extract work; build refuses on ERROR. Bypass via TROPO_SKIP_ENFORCEMENT_GATE=1 (emergency only). Yaml parsing upgraded from hand-rolled minimal parser to yaml.safe_load (PyYAML
      6.0.3) for robust comment + nested-dict handling. Substrate-membership-backfill gap (Operating Principles + many KB articles + scripts lacking direct hub member_of) identified during pre-cycle audit but routed to v1.11 Substrate Repair scope per Mike-A50 don''t-over-engineer calibration. The Enforcement layer of the v1.7-v1.10 substrate stack lands here.'
    registry_uid: 8144f4ef
    derived_from: capabilities_touched
  - release_uid: f604209d
    release_version: 1.9.1
    summary: 'v1.9.1 ship: Universal .tropo-vault/ → .tropo-studio/ namespace rename (81 active directories) + VAULT.md → STUDIO.md (UID f1a7b3c2 preserved) + Operating Principles v2.1 → v2.2 (UID a4f9e2b1 preserved) — §3 catalog promoted to permanent OS feature with two new entries; boundary clarification: boot-contract gauntlet-required, non-boot-contract self-heals. Mike-A48 self-healing vault doctrine codified.'
    registry_uid: 5d318183
    derived_from: capabilities_touched
  - release_uid: 1b4bb15a
    release_version: 1.9.0
    summary: 'Operating Principles v2.0 → v2.1 (NEW fourth-bullet vault-meaning-install rule + bounded fix-on-encounter directive); v1.9.0 brief + release plan + activation root authored under governance hub; release.capsule + release-plan.capsule unchanged from v1.8 (carry forward). Hub itself promoted extraction_scope: argo-reference → ship (capability-membership references resolve in user vaults).'
    registry_uid: 1b4bb15a
    derived_from: capabilities_touched
  - release_uid: e8a7c4d2
    release_version: 1.6.0
    summary: 'v1.4 → v1.6 catch-up consolidated. Touched: pipeline.capsule v2.0 → v2.2 (activation-root-project pattern; v2.2 §Workshop signage), project.capsule v2.x → v2.4 (Workshop signage; tropo-work L0 root sub-pattern), capsule-vs-instance-naming KB rule (9b3e8c47, NEW v1.6), edge-types.definitions.jsonl `dispatches` row (NEW v1.7 in flight).'
    registry_uid: 913343a0
    derived_from: manual_authoring
  - release_uid: a676a5f2
    release_version: 1.7.0
    summary: 'v1.7 ship: subsystem-hub.capsule v1.2 → v1.3 (substantive simplification + release_history field NEW); release.capsule v3.2 → v3.3 (NEW Rule 11 + Check 22 soft-gated subsystem-registry enforcement; hard-gated v1.10); edge-types.definitions.jsonl `dispatches` row (C2 codification); 35-ADR status:accepted cascade + ADR-038 collision renumber (B1+B8); 24-aggregator archive (B2+B3, includes 4 TVS-prefixed Governance files); subsystem-registry.jsonl NEW vault-root primitive.'
    registry_uid: 1cc58ae9
    streams_touched:
      - A
      - B
      - C
    derived_from: manual_authoring
  - release_uid: 14e5f79c
    release_version: 1.8.0
    summary: 'v1.8 ship: release-plan.capsule v1.2 + release.capsule v3.4 (Rule 12 derived-not-authored) + subsystem-hub.capsule v1.4 + NEW validate-capability-membership.py validator + 23 governance-class primitives backfilled with member_of:[8dd772a0].'
    registry_uid: 5b8d2c41
    streams_touched:
      - A
      - B
      - E
      - F
      - K
    derived_from: capabilities_touched
---

## Charter

The rules that hold everything else accountable: the OS invariants, the operating principles, the capsule contracts and the validators that enforce them. It owns the release gates' authority stack and the decisions record. If a thing can refuse, this subsystem says on what grounds.

Charter dated 2026-09-05 by metis-g121; the nine-subsystem list was ruled by Mike 2026-09-07 — `ruled_verbatim: "1. yes, 9, retire the prose"`, `.tropo-studio/registries/subsystems.yaml`.

## What it owns today

- `.tropo/TROPO-CONTROL.md` — the OS invariants (§1), and the precedence order between `AGENTS.md`, `STUDIO.md` and `CAPSULE.md` (§4).
- `.tropo-studio/operating-principles.md` — the operating principles.
- `.tropo/SELF-HEALING.md` — the human-review locus. RULED and live.
- `vault/capsules/` — 70 capsule contracts, 34 declaring `enforced_enums` (`ls`/`grep -l`, 2026-09-14). PROVEN: the validator reads permitted values from the capsule.
- `vault/tools/tropo-validate.py` — the validate-time gate, 120 check functions (`grep -c '^def check_'`, 2026-09-14). PROVEN.
- The release authority stack — `vault/tools/lib/release_gates.py` (ordered phases, input availability; 494 lines), `vault/tools/tropo-release-preflight.py` (the gate roster), `vault/tools/lib/build_guards.py` (one guard definition read by both the build tool and the preflight; 742 lines, `wc -l` 2026-09-14). BUILT, exercised end to end once, at v1.95.
- The decisions record in `vault/files/` — 68 entries typed `decision` (`vault/00-index.jsonl`, built 2026-09-08 — a floor); ADR-044 (`vault/files/bfcd1a5b.md`) is the decision of record for the gradual-structure model.
- 71 of the 156 rows in `.tropo-studio/registries/subsystem-registry.jsonl` (`grep -c`, 2026-09-14) — the largest share of any subsystem.

## Current account

Architecture Review v5, sections 17 (Governance and enforcement), 2 (The system map) and 22 (How Tropo builds software — the process canon), measured at commit `51803f445` on 2026-09-08 against studio version 1.95.0; shipped at `docs/architecture-review-v5/`.

## History

This hub's prose (10,041 words, last edited 2026-09-14 per `git log`) is recycled to `library/subsystem-hub-history/` as dated history. The frontmatter release rows are derived by the release step and remain current.
