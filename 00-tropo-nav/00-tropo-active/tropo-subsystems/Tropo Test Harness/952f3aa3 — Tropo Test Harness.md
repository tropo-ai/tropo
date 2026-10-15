---
uid: 952f3aa3
subsystem_home: vault/tools/tests/   # v1.95 A5: the folder this subsystem lives in; the shipped map places it in the layer that folder belongs to
type: project
subsystem_name: tropo-test-harness
title: Tropo Test Harness
description: 'First-class Tropo-OS subsystem for release-cycle test infrastructure. Hosts the canonical discovery surface for the four-primitive test harness Vela authored during the v1.40-v1.42 cycle arc: vela-test-plan (cycle-specific substrate verification; Argus-authored per cycle) + release-cold-boot-walk (user-experience first-encounter persona walks; ships in every release) + release-tropo-work-walk (PROPOSED — user-experience tropo-work depth walks; extends personas with scenario tails first per earn-the-abstraction-strict) + feature-specific test cases (PROPOSED — persistent per-feature mechanical verification; Mike-V47 pinned idea 2026-05-18). Each component lives at its canonical type-location (playbooks at .tropo/playbooks/; personas at .tropo/personas/; test cases will live at .tropo/test-cases/; per-cycle runs at argo-os/playbook-runs/; aggregate reports at <RELEASES_DIR>/v<X.Y.Z>/); this hub indexes the substrate as a coherent subsystem. Elevated to subsystem-class
  per Mike-V47 directive 2026-05-18 — load-bearing release-cycle infrastructure that compounds across every release; deserves first-class subsystem treatment alongside Tropo Work, Tropo Governance, Tropo Agents.'
status: active
state: active
owner: vela
author: vela-v47
created: 2026-05-18
created_by: vela-v47
modified: 2026-10-06
modified_by: orpheus-o44
schema_version: 2
extraction_scope: ship
governed_by: 8dd772a0
member_of:
  - aae9a37b
aligned_with:
  - 6f3d2a18
  - a7c9d4e2
  - 7b69bd19
  - 839a65f9
  - 0aefe71d
provenance: 'Authored 2026-05-18 by Vela V47 in Chief-of-Staff mode per Mike-V47 directive 2026-05-18 ''Tropo Test Harness is a legit piece of first-class harness; include it in tropo-subsystems.'' V47 initial proposal pulled back from subsystem-class elevation per earn-the-abstraction-strict reading; Mike overrode — release-cycle test infrastructure is substantive enough to deserve subsystem-class home. Calibration: when substrate is load-bearing AND compounds across releases AND has multi-component composability, elevation to subsystem-class is correct posture, not over-investment.'
tags:
  - tropo-subsystems
  - tropo-test-harness
  - subsystem-hub
  - first-class
  - release-cycle-infrastructure
  - harness
  - vela-owned
  - mike-V47-elevated
  - substrate-quality-leverage
lifecycle: standing
---

## Charter

The instruments a release must survive: the validator in release mode, the agent-executed test harness, the cold-boot walk, the external test, and the suites that prove each gate can change its verdict. Silence is a claim; this subsystem exists so the world can say something other than what we hoped.

Charter dated 2026-09-05 by metis-g121; the subsystem list was ruled by Mike on 2026-09-07 ("yes, 9, retire the prose").

## What it owns today

- `vault/tools/tests/` — the test corpus, 402 Python files (`find vault/tools/tests -name '*.py' | wc -l`, 2026-09-14) — and its runner `vault/tools/tropo-run-suites.py`.
- The four release instruments, named once as data at `vault/tools/lib/release_verify.py:47` (`full-validator`, `release-harness`, `external-test`, `cold-walk`). Historically read from there by the freeze, `vault/tools/tropo-freeze-release-candidate.py` — that door was deleted in v1.100 by f015578a82ba; nothing reads the instruments list as its single consumer now, and the release machinery that replaced the old path owns its own read. *[Reworded 2026-09-20 by vela-v84 at argus-a190's AC4b pre-measure: the sentence went false at the deletion landing.]*
- The cold-boot walk: playbook `vault/playbooks/6f3d2a18.md` ("Release Cold-Boot Walk") and the three personas under `.tropo/personas/cold-boot/` (capsule `a7c9d4e2`; engineer, enterprise, operator).
- `vault/tools/tropo-check-spec-verifiability.py` — the check that resolves a spec's `-k` selector against the suite's own test names. BUILT; it has no automated caller.
- The negative control — a test must change verdict when its mechanism is removed. RULED, not wired: no validator check names one.

This subsystem holds no rows in `.tropo-studio/registries/subsystem-registry.jsonl` (`grep -c 952f3aa3`, 0 of 156 rows, 2026-09-14).

## Current account

The current architecture of this subsystem is Architecture Review v6, section 18 — Verification and quality — "done" means independently proven, with the release gates and the candidate lane in section 16 — Release engineering — construction, authorization, fire, measured on 2026-10-04 against public release v1.102.0 and shipped in this Studio at `docs/architecture-review/`.

## History

This hub's prose through 2026-09-14 (1,609 words, last edited 2026-09-05 per `git log`) retires to `library/subsystem-hub-history/` as dated history. Release rows in this file's frontmatter are derived by the release step and remain current; this hub carries none.
