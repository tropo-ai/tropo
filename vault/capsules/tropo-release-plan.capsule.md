---
uid: a3f1e7b2
name: release-plan
type: capsule-definition
extends: core
version: '1.10'
supersedes_version: '1.9'
v1_10_amendment_note: "2026-09-12, talos-t69, F1 dev-spec f01534a55e2b, whose committed_substrate names this file with change_class: AMENDED and the scope 'Declare composable release_claims and compatibility; amend the landed R1 contract once.' The native F1 lock is that amendment authorization (contract §Dependencies: 'The native lock records the resulting implementation authorization, including the enumerated capsule amendments'); status stays locked and this is an amend-in-place on the v1.5-v1.9 precedent. ADDITIVE: two optional fields (release_claims, rehearsal_return_mode) and one new Check 28, all gated so no existing instance changes meaning — the locked-plan requirement fires only for plans authored at capsule_version 1.10 or later, and every plan authored below that boundary keeps the historical fixed instrument set when the field is absent (Argus ruling f015f679b22e §4: 'Pre-F1 absent fields retain the historical full set, including old locked runs. Never interpret absent as empty/patch or rewrite old plans.'). The companion template gains both keys as REQUIRED choice markers, so mint_template_version and mint_template_sha256 move with it. EXPLICITLY NOT TAKEN BY THIS AMENDMENT: Check 20's and Check 21's declared severity escalation 'at v1.10'. Neither check has a code reader today, so promoting them by arriving at this version number would be a rule nothing enforces announcing itself as ERROR. They keep their current severity; escalating them is a separate decision that lands with their implementation."
v1_9_amendment_note: "2026-09-10, argus-a177, R1 dev-spec f015bc9a82a5 under Mike's delegated proceed authority. Modern authoring drops obsolete arrays and preserves explicit legacy reads; stable check numbers, lifecycle and fan-in authority retained. Adds companion native mint and declares kernel_substrate_touched. Existing instances and historical locks preserved."
mint_mode: human
mint_template: vault/capsules/templates/release-plan.template.md
mint_template_version: '1.1'
mint_template_sha256: ac5fb5e6e26048f4d12fbcc39c44120390d5d8035af4513b9615f44e68c33448
mint_output_home: vault/files
template_enforced_from: '2026-09-10'
template_enforced_from_version: '1.9'
v1_8_amendment_note: 'v1.7 -> v1.8 amendment 2026-09-06 by talos-t63 under the standing amendment authority (v1.7 precedent) on the release driver''s ruling (Metis G122, v1.95 candidate #2, 4262d5fa full-release-validation M2 regression): `locked` had no meta_status_rollup bucket since v1.6 introduced it, so every locked release-plan resolved to lifecycle-N/A in the meta_status view; `locked` is the ignition and the run is in flight, so it rolls up to in-progress, between specify and active exactly as the lifecycle table orders it. One line; no rule, check, transition or instance changes. Ships in 1.96 and is disclosed on the v1.95 release entry as a carry.'
v1_7_amendment_note: 'v1.6 -> v1.7 amendment 2026-09-06 by talos-t63 on Argus A172''s ruling (1) under task f015ef8ff398 step 2 (the --check flag; Talos half: one declared plan-status set): the §Frontmatter field table listed `status` WITHOUT `locked` while Check 2 (Validation Checks, core check 2) and `enforced_enums.status.canonical` both carried it since v1.6 -- one enum spoken three ways inside one file, and the two tool readers that grew apart (the preflight''s lock-plan-record hand list lacked `specify` and refused the v1.95 ignition) were the same defect one file over. ONE LINE: the table row now lists the seven values and names Check 2 as the enum''s home; `lib/release_capsule_contract.PLAN_STATUSES` is that enum in code and `test_release_plan_status_set_one_reader` reads Check 2 verbatim and goes red on drift. No rule, check, transition, or instance changes; status stays locked, amend-in-place per the v1.5/v1.6 precedent (the approved task carries the authority). Argus''s ruling (2) -- LOCKABLE_STATUSES = {specify} per the transitions -- is a 1.96 code change after the box seals, not this amendment. cc Metis G122.'
v1_6_amendment_note: 'v1.5 -> v1.6 amendment 2026-08-10 by talos-t40 (lifecycle reconciliation added same day per argus-a147 stage-4 review: the enum lives on status: while the lifecycle table and transitions said stage:, and adding `locked` to one and not the other left them disagreeing about which states exist; status: is now declared canonical with stage: read as the legacy synonym, the table and transitions carry `locked`, and there is deliberately no transition out of it) under Mike-locked dev-spec 0a0a6777 (two-pipeline split), whose committed_substrate names this file with change_class: AMENDED and the scope "Add locked lifecycle, immutable dev-spec fan-in, manifest/digest, and release activation/run links." That is the lock-break authorization; status stays locked and this is an amend-in-place, following the v1.5 (Mike-A100) and v1.3/v1.4 (Mike-A98/A99-signed) precedent where the approved spec carried the authority. Implements contract §3: adds the `locked` status enum value — the release ignition, symmetric with the dev-spec lock — plus five fields (`dev_spec_uids`, `fan_in_manifest_ref`, `fan_in_digest`, `release_activation_uid`, `release_pipeline_run_uid`) and Checks 24-27. ADDITIVE: every field is optional below `status: locked`, no existing field/rule/check changes, and no existing instance is modified — the 30 pre-v1.6 release-plans stay valid because the new requirements fire only at a status none of them holds.'
v1_5_amendment_note: 'v1.4 -> v1.5 amendment 2026-06-06 by Vela V59 per the member_of DISAMBIGUATE build (spec 6f5bb2cb v0.4; Mike-A100 approved 9 lock-breaks; core.capsule v1.5 Rule 9: member_of=parent, subsystem_hub=subsystem). Check 20 + the capabilities_touched field desc + the Composes-With derivation note retargeted from member_of: to subsystem_hub: for capabilities_touched -> hub resolution; the hardcoded 7-hub set softened to the dynamic hub set (from subsystem_name:; 11 at present). Status stays locked (amend-in-place per the approved lock-break). Exact edits drafted by Argus A101 (event 2013); landed by Vela V59 (release lane) as the independent member_of edit (Argus verified zero capability/release-plan stragglers; validator 55/0 before+after). Sibling release.capsule Rule 12 lands atomically with Talos f5e2d1c7.py; status-enum done->shipped split to a focused follow-up (e68503aa, Mike Call-1).'
tier: os
author: d.pm
created: 2026-04-19
modified: '2026-09-12'
modified_by: talos-t69
v1_89_stage_eradication: 'talos-t46 2026-08-18 per Mike-locked dev-spec 63aaea28 (file named in committed_substrate — the lock authorization). Live contract lines now read canonical status: only; the stage: spellings that remained in field contracts were identity synonyms of the same-named status values (per the v1.6 canonical declaration), so each became status: with no semantic change. Historical amendment notes keep their original vocabulary — history is not rewritten.'
meta_status_rollup_added: argus-a104 2026-06-08 — new meta_status_rollup per 4acf3f2d v0.4 DERIVE (Mike-signed 7-capsule lock-break batch); additive (type had no rollup); prior modified vela-v59 2026-06-06
status: locked
locked_by: argus-a49
locked_at: 2026-05-07
last_body_refactor: 2026-05-11
history_file: 3ef45183
enforced_enums:
  status:
    canonical:
      - design
      - specify
      - locked
      - active
      - build
      - done
      - cancelled
    aliases:
      shipped: done
meta_status_rollup:
  to-do:
    - design
    - specify
  in-progress:
    - locked
    - active
    - build
  done:
    - done
    - cancelled
    - shipped
schema_version: 2
extraction_scope: ship
governed_by: 222873b9
pattern_exemplar: e7b3c509
aligned_with:
  - e1c47a9f
  - fd2d9e77
  - e7a3b591
composes_with:
  - b19e8d43
  - 8a4e21c5
  - 5a8f3b2c
tags:
  - capsule-definition
  - release-plan
  - 5-section-pedagogy
  - v1.19.0-stream-c-refactored
---

# release-plan — Capsule Definition v1.10

## 1. Intent

A release-plan coordinates one release: its thesis, work groups, blocking decisions, verification and the completed specifications to ship. Modern release authority is the immutable ordered dev-spec fan-in written by the release lock. The roadmap is fluid planning; the release-plan is the later ignition contract. Drafting a plan does not fire it or require completed fan-in fields.

The release capsule records what actually shipped. The corresponding shipped_release link connects the plan to that outcome. A singular locked basis_spec remains the pre-v1.87 legacy authority; it is not a prerequisite for drafting a modern plan.

---

## 2. Schema

### Required Frontmatter (in addition to core)

| Field | Type | Constraint |
|-------|------|-----------|
| `title` | string | ≤100 chars; format `"Tropo-OS v{version} — Release Plan"` |
| `description` | string | ≤120 chars; what this release delivers |
| `owner` | string | Agent coordinating the plan (typically `d.pm` or the Founder) |
| `status` | enum | `design` / `specify` / `locked` / `active` / `build` / `done` / `cancelled` — the same set as Check 2 and `enforced_enums.status.canonical`; one enum, three places, aligned at v1.7 |
| `state` | enum | `active` / `archived` |
| `release_version` | string | Semver `^\d+\.\d+\.\d+$`; must match the corresponding release entry when one exists |
| `member_of` | UID array | Projects this plan belongs to (typically the release coordination project + pipeline stage folder) |

### Optional Frontmatter

| Field | Type | Purpose |
|-------|------|---------|
| `basis_spec` | UID | **Optional legacy (v1.87+).** The singular locked architectural spec a pre-v1.87 plan implements; must resolve to a `design-spec` at `status: locked`. A multi-stream release has no single architectural document to name, so from v1.87 the authority is the locked ordered fan-in below. Plans that carry it keep the old check. |
| `foundation` | UID array | Locked `design-spec` entries this release references (context, not scope) |
| `supersedes` / `superseded_by` | UID | Bidirectional pair for major re-planning |
| `shipped_release` | UID | The corresponding `release` entry. Required when `status: done` |
| `target_date` | ISO date | Planned release date (best-effort, not enforced) |
| `locked_by` / `locked_at` | string / ISO datetime | Required at `status: locked` and every status after it. **v1.6:** written by `tropo-lock-release-plan.py` as part of the lock transaction, so the provenance of the ignition is recorded by the gesture rather than by hand. |
| `arch_specs` | UID array | Tracking pointers for related architecture specifications; no dependency on obsolete subsystem arrays. |
| `capabilities_touched` | UID array | **v1.2+; required under v1.2 opt-in.** TYPED list of governed primitives this release touches. Each UID must resolve to an entry whose `subsystem_hub:` includes at least one subsystem hub UID (v1.5 member_of DISAMBIGUATE — was `member_of:`). Empty `[]` legal at `status: design`; non-empty at `status: specify` onward. Mirrored to release.capsule at ship; derived `subsystems_touched:` computed via 1-hop graph traversal. *(v1.3 soft principle: list only substantively-amended capabilities; lifecycle marker change OR non-trivial body content change; metadata-only edits not listed.)* |
| `hub_summaries` | `{hub_uid: text}` map | **v1.3+; required under v1.3 opt-in.** Per-touched-subsystem-hub 3-5 sentence summary describing what the cycle does to that subsystem. Empty `{}` legal at `status: design`; populated for every derived hub at `status: locked` for cycles touching ≥ 1 subsystem (ZERO-touch may keep `{}`). Consumed by dev-pipeline step `update-subsystem-canonical-docs` at ship to write hub `release_history:` rows. Length: 50-1500 chars per entry. |
| `capsule_version` | string | Template provenance; historical versions retain their declared compatibility. New version 1.9+ instances use the companion template; earlier instances are grandfathered by its version floor. **v1.10:** this field is also the authoring-version boundary Check 28 reads — a plan declaring `1.10` or later is an F1-era plan and owes an explicit `release_claims:` before it locks. |
| `kernel_substrate_touched` | string array | Studio-relative kernel substrate paths touched by this release; empty [] means no kernel paths. Optional during drafting; the existing release lock requires an explicit value and copies it into the release entry. |
| `refs` | UID array | Supporting record references. |
| `proposer` | string | Optional originator of the proposal. |
| `relationships` | typed-edge array | Schema-v2 unified relationships for cross-cutting references |
| `dev_spec_uids` | UID array, **ordered** | **v1.6+ (0a0a6777 §3).** The dev-specs this release fans in, in plan order. Order is part of the plan's identity and feeds `fan_in_digest`, so the same members in a different order are a different plan. Required non-empty at `status: locked`. Each member must be a `done` dev-spec unreserved by another release-plan that still holds reservations (Check 26). |
| `fan_in_manifest_ref` | repo-relative path | **v1.6+ (0a0a6777 §3).** The fan-in manifest written by the lock, one row per member, each binding the seven AC5 values. Lives inside the release run folder rather than as a separate governed entry: it is evidence produced BY this run and its immutability comes from `fan_in_digest`, not from a lifecycle of its own. Required at `status: locked`. |
| `fan_in_digest` | 64-hex SHA-256 | **v1.6+ (0a0a6777 §3).** SHA-256 over the ordered manifest rows. The plan's binding claim about exactly which work, in exactly which verified state, is being released. Required at `status: locked`; a mismatch against the manifest on disk is Check 25. |
| `release_activation_uid` | UID | **v1.6+ (0a0a6777 §3).** The release-pipeline activation this lock opened. Symmetric with `dev_spec_activation_uid` on the dev side. Required at `status: locked`. |
| `release_pipeline_run_uid` | UID | **v1.6+ (0a0a6777 §3).** The single immutable release run this lock opened. Exactly one per locked plan — a second run would mean two contracts for one release. Required at `status: locked`. |
| `release_claims` | enum array, composable | **v1.10+ (F1 f01534a55e2b §1).** What this release CLAIMS, and therefore which verification instruments it owes: `[patch]`, `[first-minute]`, `[machinery]` or `[first-minute, machinery]`. Order is normalized on read; DUPLICATES ARE INVALID SHAPE, not a stronger claim; `patch` IS the baseline and never composes with a claim that adds verification. Classification is the release owner's judgment — never a file-count or diff-size inference. Required at `status: locked` for plans authored at `capsule_version: '1.10'` or later (Check 28); a plan authored below that boundary keeps the historical fixed instrument set when the field is absent, and ABSENT IS NEVER READ AS EMPTY OR AS `patch`. One policy definition: `lib/release_capsule_contract.check_plan_claims` validates the shape by importing `lib/release_verify.normalize_claims`, and the release lock evaluates the same declaration through `lib/release_verify.resolve_selection`. |
| `rehearsal_return_mode` | enum | **v1.10+ (F1 f01534a55e2b §1).** `fresh-context` or `calendar` — which return the candidate rehearsal must actually perform. Optional; absent means `fresh-context`. Declare `calendar` when the release claims date-sensitive return behaviour. This is the DECLARED mode only: §1's first-run rule upgrades the EFFECTIVE mode to `calendar` regardless of what is declared here while the scenario contract is unqualified, and the lock binds the declared AND the effective mode onto the run snapshot so a later reader can SEE the upgrade rather than infer it from the two disagreeing. |

### Legacy-read compatibility

Modern version 1.9 authoring omits streams, gates, ship_criteria and sub_systems. Old instances are not rewritten or invalidated by the new scaffold. A pre-v1.87 streams array is an ordered list of stream projects and still participates in the legacy build overlap test. Legacy gates and ship_criteria remain task references; sub_systems remains the v1.1 informal names list, superseded by capabilities_touched. Tombstones retain check addresses; they do not demand migrations. Existing basis_spec authority and pre-v1.87 build derivation remain as declared in Check 5 and the build capsule.

### Body shape — 7 required sections + 2 optional, in order

1. **`## Thesis`** — One-paragraph statement of what this release delivers and why. **(v1.1+)** MUST include an explicit intent statement in the opening sentence.
2. **`## Foundation`** — Bulleted list of `foundation` specs as clickable links; the locked architectural context.
3. **`## Streams`** — Work groups, owners and scope in prose. Project links are useful when they exist; no stream-project array is required.
4. **`## Sub-Systems`** — Human-readable effects on the capabilities and subsystem hubs this release touches, or an explicit none.
5. **`## Blocking Decisions`** — Outstanding decisions and their rationale in prose, or an explicit none.
6. **`## Ship Gates`** — Verification and delivery requirements in prose, including an explicit Definition of Done. Evidence links may name tasks or other records.
7. **`## Out of Scope`** — What this release explicitly does NOT include; prevents scope creep.
8. *(optional)* **`## Triage Notes`** — Record of project moves / rehoming done when the plan was drafted.
9. *(optional)* **`## Lessons / Reflections`** — Populated after `status: done` for retrospective value.

---

## 3. State Machine

```
design ⇄ specify → locked → active → build → done
                         └──────────→ build
any status → cancelled

Visibility is separate: state active / archived.
```

**Vocabulary note (v1.6).** This section said `stage:` throughout while the
enforced enum has always been on `status:`. They were the same lifecycle spoken
two ways, which is survivable until a new value is added to one and not the
other — as v1.6 did with `locked`, leaving the enum and the table disagreeing
about what states exist. The canonical field is **`status:`**; `stage:` is the
legacy spelling and is read as a synonym wherever it survives in prose or in
pre-v1.6 instances. Nothing is renamed in existing files.

| `status:` | Meaning |
|-----------|---------|
| `design` | Plan being drafted; streams being identified; not yet committed |
| `specify` | Plan committed; streams acknowledged; gates declared |
| `locked` | **v1.6 (0a0a6777 §3).** The release IGNITION has fired. Members are fanned in and reserved, the fan-in manifest and its digest are written, and exactly one release activation and run are open. Symmetric with the dev-spec lock. The plan's membership is frozen here: it is what the digest attests to. |
| `active` | Release cycle underway against the locked membership |
| `build` | Release in flight; streams executing; plan is live reference |
| `done` | Release shipped; corresponding release entry exists at `status: done` |
| `cancelled` | Release abandoned before shipping (any-status terminal) |

**Valid transitions:**

- `design → specify` — Founder approves; streams committed
- `specify → design` — Revision needed (gate rejected, stream reshaped)
- `specify → locked` — **v1.6.** The release-plan lock fires. The ONLY entry into
  `locked`, and it is a transaction: reservations, manifest, digest, activation
  and run all land together or none of them do.
- `locked → active` / `locked → build` — Work begins against the frozen membership
- `active → build` — Streams enter execution
- `build → done` — Corresponding release entry reaches `status: done`
- `any → cancelled` — Release abandoned (Founder approval required)

**There is no transition OUT of `locked` back to `specify`.** Unlocking would
release reservations that other plans may already have been refused on, and
would orphan an activation and run that exist. Cancel and supersede instead —
which is the same shape the dev-spec lock has, and the reason the release lock
refuses to re-lock an already-locked plan.

---

## 4. Validation Rules

### Governance Rules (9)

1. **Distinct from `release`.** A release-plan plans; a release records. They are 1:1 and linked via `shipped_release:` on the plan.
2. **Founder-gated transitions.** `design → specify` requires Founder approval. `specify → locked` is the lock gesture (see Check 24) and records `locked_by:`/`locked_at:` as its provenance. `locked → active`/`build` may be self-triggering (first work item starts). `build → done` requires the corresponding release entry at `status: done`.
3. **Retired modern array rule (v1.9).** Blocking decisions are declared in the body; legacy gates arrays retain their historical meaning.
4. **Retired modern array rule (v1.9).** Work groups are prose; legacy streams arrays retain their project-membership meaning.
5. **Version is immutable.** Once `release_version:` is set, it cannot change. If the target version changes, cancel the plan and create a new one.
6. **One active plan per version.** Two release-plan entries with the same `release_version:` in `state: active` is a governance violation.
7. **Planning prose is editable during design and specify.** Ignition freezes the fan-in; later substantive changes follow existing Founder authority and cancellation/supersession rules.
8. **Body immutability after `done`.** Once `status: done`, body is read-only except §Lessons / Reflections which may be appended retrospectively.
9. **The declared owner coordinates the release.** Owner edits the planning prose during design/specify; later changes follow Rule 7. No array or director identity is required.

### Validation Checks (ERROR-severity at check-in; version-gated as noted)

Core checks (1-12; fire on all instances):

1. `release_version:` matches semver `^\d+\.\d+\.\d+$`
2. `status:` ∈ {design, specify, locked, active, build, done, cancelled} *(v1.6 adds `locked` — the release ignition, per 0a0a6777 §3)*
3. `state:` is one of `active` / `archived`
4. `member_of:` non-empty array of valid UIDs
5. **Authority (v1.87+ amendment; enforced by `lib/release_capsule_contract.check_release_plan`).** For a LOCKED plan whose `release_version:` is ≥ 1.87.0, every fan-in field is present and non-empty: `dev_spec_uids`, `fan_in_manifest_ref`, `fan_in_digest`, `release_activation_uid`, `release_pipeline_run_uid`. These are the fields the release lock itself authors, so requiring them requires that the lock actually ran. For a plan below 1.87.0, or any plan carrying `basis_spec:`, the legacy check stands: `basis_spec:` resolves to a `design-spec` that is locked. A locked v1.87+ plan may NOT satisfy this check through `basis_spec:` — compatibility is a branch for old plans, not a fallback for new ones.
6. **TOMBSTONE (v1.9).** No modern streams-array requirement. Historical pre-v1.87 stream membership retains its legacy meaning.
7. **TOMBSTONE (v1.9).** No modern gates-array check; historical decision-task arrays remain readable.
8. `foundation:` (if present) — every UID resolves to a `design-spec`
9. **TOMBSTONE (v1.9).** No modern ship_criteria-array check; historical task arrays remain readable.
10. If `status: locked` (or later), `locked_by:` + `locked_at:` present
11. If `status: done`, `shipped_release:` present and resolves to a release entry at `status: done`
12. If `shipped_release:` present, its `release_version:` equals this plan's `release_version:`

v1.1 checks (gated on `capsule_version: "1.1"`; pre-v1.1 instances grandfathered):

13. Body contains all 7 required sections in declared order
14. **TOMBSTONE (v1.9).** No modern sub_systems-array shape check; preserve historical string-array meaning.
15. If `arch_specs:` present, every UID resolves to a `design-spec` or `arch-spec`
16. **TOMBSTONE (v1.9).** No modern sub_systems nonempty requirement; old v1.1 instances remain historical records.
17. *(honor-system)* §Thesis opens with explicit intent statement as a discrete claim
18. *(honor-system)* §Ship Gates contains explicit "Definition of Done" sub-paragraph

v1.2 checks (gated on `capsule_version: "1.2"`):

19. `capabilities_touched:` non-empty at `status: specify` onward
20. *(WARN at v1.8-v1.9.x; the escalation to ERROR proposed "at v1.10" was NOT taken by the v1.10 amendment — see v1_10_amendment_note. Stays WARN until a code reader lands.)* Every UID in `capabilities_touched:` resolves to a vault entry whose `subsystem_hub:` includes at least one subsystem hub UID (the dynamic hub set derived from `subsystem_name:`) [v1.5 member_of DISAMBIGUATE: was `member_of:`]

v1.3 checks (gated on `capsule_version: "1.3"`):

21. *(honor-system at v1.9.2-v1.9.x; the escalation to ERROR proposed "at v1.10" was NOT taken by the v1.10 amendment — see v1_10_amendment_note. Stays honor-system until a code reader lands.)* `hub_summaries:` populated for every subsystem hub UID present in the derived `subsystems_touched:` set (ZERO-touch cycles may keep `{}`)
22. Each `hub_summaries[hub_uid]` text VALUE is 50-1500 chars
23. *(honor-system)* `capabilities_touched:` follows the soft principle (lists only substantively-amended capabilities; lifecycle marker change OR non-trivial body content change; metadata-only edits not listed)

24. **(NEW v1.6 / 0a0a6777 AC4)** At `status: locked`, all five ignition fields are present: `dev_spec_uids:` (non-empty, ordered), `fan_in_manifest_ref:`, `fan_in_digest:` (64-hex), `release_activation_uid:`, `release_pipeline_run_uid:`. Below `locked` they are OPTIONAL, which is why this amendment cannot invalidate an existing instance — the requirement fires only at a status no pre-v1.6 plan holds.
25. **(NEW v1.6 / 0a0a6777 AC4)** `fan_in_digest:` equals the SHA-256 of the ordered rows in the manifest at `fan_in_manifest_ref:`. A plan whose digest and manifest disagree is asserting two different release contents; neither can be trusted over the other, so the mismatch is the finding rather than a preference for either.
26. **(NEW v1.6 / 0a0a6777 AC5)** Every UID in `dev_spec_uids:` resolves to a `dev-spec` at `status: done` that no OTHER release-plan holding reservations lists. A plan releases its reservations at `design`, `specify`, `done`, and `cancelled`; any other status still holds them, so an unrecognized value fails CLOSED and keeps the claim.
27. **(NEW v1.6 / 0a0a6777 AC4)** Exactly one `release_pipeline_run_uid:` per locked plan, and it resolves to a `pipeline-run` whose `pipeline:` is the release-pipeline root. Two runs for one plan would be two contracts for one release.

v1.10 checks (F1 f01534a55e2b §1; enforced by `lib/release_capsule_contract.check_plan_claims`, reached from `check_release_plan` → `run_all_release_plan_checks` for check-in and from `tropo-lock-release-plan.py --check` and its lock transaction):

28. **(NEW v1.10 / F1 §1 + Argus ruling f015f679b22e §4)** `release_claims:` shape and compatibility, validated from ONE policy definition (`release_verify.normalize_claims` and `release_verify.RETURN_MODES`, imported rather than restated). Three strengths, deliberately different:
    - A **present** `release_claims:` is validated at **EVERY status** — closed vocabulary (`patch` / `first-minute` / `machinery`), order normalized, duplicates refused as invalid shape, `patch` never composed with a claim that adds verification. A present `rehearsal_return_mode:` is likewise one of `fresh-context` / `calendar` at every status.
    - **Absent is legal below `locked`.** Incomplete design may omit the field.
    - At **`status: locked`**, a plan whose `capsule_version:` is `1.10` or later must carry a real declaration, and the companion template's `<!-- REQUIRED: … -->` marker is **not** one — an untouched marker never passes as a choice (§1: "never a default that silently lowers verification").
    **Authoring-version boundary.** Plans authored at or after capsule v1.10 declare their claims before the ignition fires. Plans authored before it — and plans carrying no `capsule_version:` at all — keep the historical full instrument set when the field is absent. No existing instance, old lock, receipt or completed release is rewritten by this check.

Core checks inherited: UID uniqueness, UID immutability, type immutability, owner/created/modified invariants.

The valid subsystem hub set referenced in Check 20 is the dynamic hub set derived from `subsystem_name:` (11 at present; was a hardcoded 7 pre-v1.5 member_of DISAMBIGUATE). The original 7: `8dd772a0` (tropo-governance) / `dbc1cbbf` (tropo-rendering) / `2d083137` (tropo-work) / `99ed55fd` (tropo-agents) / `76bab75f` (tropo-playbooks) / `1aba710c` (tropo-library) / `f87e33f0` (tropo-documentation).

---

## 5. Composes-With

- **[release.capsule (b19e8d43)](tropo-release.capsule.md)** — atomic-triangle partner. release-plan plans; release records. 1:1 link via `shipped_release:`. At ship, release derives `subsystems_touched:` from this plan's `capabilities_touched:` via 1-hop `subsystem_hub:` graph traversal (v1.5 member_of DISAMBIGUATE).
- **[build.capsule (b3d7e5a1)](tropo-build.capsule.md)** — upstream of the release. Atomic-triangle: `release-plan.shipped_release` ↔ `build.composes_into` ↔ `release.derived_from`.
- **[project.capsule (34e4cb0b)](tropo-project.capsule.md)** — organizational work groups may be linked from the narrative; no modern streams array is required.
- **[task.capsule (3289712a)](tropo-task.capsule.md)** — tasks may supply work or evidence links; modern decisions and ship gates are prose.
- **[subsystem-hub.capsule (8a4e21c5)](tropo-subsystem-hub.capsule.md)** — release_history rows on each touched hub are derived from this plan's `capabilities_touched:` (computed `subsystems_touched:`) + `hub_summaries:` at ship via dev-pipeline step `update-subsystem-canonical-docs`.
- **[pipeline.capsule (5a8f3b2c)](tropo-pipeline.capsule.md)** — the dev-pipeline cycle executes against this capsule; step `update-subsystem-canonical-docs` consumes `hub_summaries:` at ship.
- **[design-spec.capsule](tropo-design-spec.capsule.md)** / **[arch-spec.capsule (a7f2e9c4)](tropo-arch-spec.capsule.md)** — the locked architectural foundation `basis_spec:` resolves to.
- **[core.capsule (ee814120)](tropo-core.capsule.md)** — inherited floor for UID/owner/modified invariants; core's `status:` carries the lifecycle enum directly (the prior `stage:`-as-lifecycle convention is reconciled to `status:`).
- **[capsule-definition meta-capsule (222873b9)](../../vault/files/222873b9.md)** — this capsule's own governance.

### Legacy Tag Conventions

Historical stream-project arrays used the stream tag; historical blocking-decision task arrays used the decision tag. Those tags remain ordinary searchable tags on old records. Modern plans do not require tagged projects or task arrays to express their work groups, decisions or ship criteria.

## §Template

The canonical companion is [release-plan.template.md](templates/release-plan.template.md), bound by the frontmatter hash. Native mint uses that single source. Birth is design; no ignition field is prefilled. Seven REQUIRED-marked sections and release_version are consumed by the author. Creation before 2026-09-10 always predates this first companion, including historical records carrying the inherited 2.5 stamp. On that date and later, version 1.9 is the enforcement floor; older same-day versions remain grandfathered. The shared TemplateLeg reader applies this release-plan-specific compatibility branch without changing other types.

## Changelog

| Version | Date | Change | Author |
|---------|------|--------|--------|
| 1.10 | 2026-09-12 | Declare composable `release_claims` and optional `rehearsal_return_mode`; Check 28 and the authoring-version boundary; companion template gains both as REQUIRED choice markers. | talos-t69 |
| 1.9 | 2026-09-10 | Modern prose/fan-in contract, legacy-array tombstones and compatibility, kernel declaration, native companion mint. | argus-a177 |

Earlier immutable version entries remain in the history companion; amendment notes above retain the 1.5–1.8 provenance.

### History

Detailed v1.1 + v1.2 + v1.3 amendment-block prose at the top of the original v1.3 body, the migration policy paragraphs per version, the Known Enforcement Gaps table, the original Resolutions section (Argus A28 v1.0 review), the Argus Review Amendments section (v1.0 lock), the full §Studio — Shop Signage authoring procedure (human-facing quick-ref preserved per Mike-A55 *"capsules are agent-read, not human-read"* directive), the Relationship-to-release comparison table, the Extension-from-core and Inheritance sections, and the full changelog are preserved in the companion [release-plan.history.md (3ef45183)](tropo-release-plan.history.md) governed by `capsule-history.capsule` (5ec083a3).

---

*release-plan capsule definition | LOCKED v1.10 | Previous locks and detailed history remain in [release-plan.history.md](tropo-release-plan.history.md). R1 amendment by Argus A177, 2026-09-10; F1 claims amendment by Talos T69, 2026-09-12.*
*"The plan coordinates; the release records. Capabilities are the typed unit. Subsystems derive. Per-hub summaries authored at lock; the executor reads them at ship."*
