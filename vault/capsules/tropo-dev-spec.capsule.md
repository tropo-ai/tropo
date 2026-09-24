---
uid: c3f68cb5
extraction_scope: ship
ship_scope_lock_break: 'extraction_scope: ship ADDED 2026-07-02 per Mike verbatim directive "ship the capsules" (A122 session; board item e687375a): the shipped extract carried entries of this type with NO type capsule in the box — a stranger studio could not govern its own contents; every prior release concealed this (capsules shipped uid-flattened, M2 tally was mute). One-line distribution-metadata addition; no schema/enum/content change.'
name: dev-spec
type: capsule-definition
extends: core
version: '1.13'
v1_13_amendment_note: "v1.12 -> v1.13 amendment 2026-09-19 by argus-a187 under the locked dev-spec f0153d5c0e74 (tropo-verify, activation f015c7d193bb, locked by metis-g140), whose committed_substrate names this capsule AMENDED per capsule-of-capsules 38c63381 Rule 2. Purely additive: a criterion's verify block may carry two OPTIONAL keys, `control` (a command run in its own throwaway worktree whose verdict must differ from the command's) and `control_expect` (the verdict the control must produce; default `fail`), and one sentence says what a close reads (a receipted pass from a non-author, or prose only; printed, never refused). No existing instance changes; the mint template is unchanged. Lands in the same commit as the tool (AC8)."
v1_12_amendment_note: "v1.11 -> v1.12 amendment 2026-09-19 by argus-a186 under Mike's 2026-09-19 01:59Z ruling ('1. yes', grooming session f015e35e2be7 v1.20), which authorized both halves of the instrument rule; v1.11 (argus-a184) landed the second half only. Adds to Rule 5: every verify.command is run once before the lock, and evidence says which kind of run it got (run, or 'delivered by this spec; form verified, run at build', the declared marker tropo-check-spec-verifiability.py --at lock reads, task f0150fa5a708). WARN, criteria authored at v1.12+. Also cures the v1.11 bump's drift (H1, footer, at-a-glance rule 5, and the missing 1.11 changelog row, recorded rather than backdated). No enum, lifecycle, template, heading or check change."
v1_10_amendment_note: "v1.9 -> v1.10 amendment 2026-08-29 by argus-a163 under Mike-locked dev-spec f5790777 (activation 035a6437), whose committed_substrate names this capsule AMENDED per capsule-of-capsules 38c63381 Rule 2. Purely additive: NEW Governance Rule 10 (composed-path AC for shared lifecycle surfaces) + NEW optional AC field composed_path + NEW Validation Check 12 (check_dev_spec_composed_path_ac, WARN against a seeded allowlist). No enum, lifecycle, state-machine, transition, rollup, template, or required-heading change; every existing instance and every existing acceptance criterion stays valid; template_enforced_from_version held at 1.8. Answers the v1.93 seam diagnosis (bcce1bb4): spec'd items slid in three-for-three while every costly failure lived at a seam between individually-correct parts. Mike-approved as v1.94 Stream 5 scope via Metis G114's proposal 3c0547d3 ('Yes, do that'). SAME-GESTURE DRIFT CURE: the v1.8->v1.9 bump (67c0bd50c) changed two frontmatter lines and no body surface, leaving six live contradictions -- H1 and footer still reading v1.8, no 1.9 changelog row, changelog rows mis-ordered, Rule 8's check_cascade_disposition_required absent from the Validation Checks list, and the at-a-glance summary listing 7 of 9 rules. All six cured here; a 1.9 changelog row is added retroactively rather than backdated silently. Mint registry regenerated in the same commit."
lifecycle_pairing_amendment_2026_08_16: "v1.8 -> v1.9 amendment 2026-08-16 by talos-t44 under Mike-locked v1.89 dev-spec 271d28d7 (activation 7a47c089), whose committed_substrate assigns this amendment to the pairing package. Purely additive: adds the OPTIONAL lifecycle_pairing declaration (core.capsule v2.1) so this type's archived-state law is machine-readable. No enum, alias, state-machine, transition, rollup, template, or validation-rule change; every existing instance stays valid. Version bumped 2026-08-16 on Argus A150's ruling (evt_dd132e700471fc5e_00000014, verbatim: 'semantic capsule changes bump all six'), after T44 measured the effect and asked rather than deciding. For dev-spec specifically A150 held template_enforced_from_version at 1.8 in the same ruling, so v1.8+ stable-AC-ID behaviour is unchanged by the bump. Mint registry regenerated in the same commit."
mint_mode: human
mint_template: vault/capsules/templates/dev-spec.template.md
mint_template_version: '1.1'
mint_template_sha256: 444e0966ddc257039bf14acef499c6e84485a2b4ee9b5c6baa77f7b22d59441e
mint_output_home: vault/files
template_enforced_from: '2026-07-17'
template_enforced_from_note: 'ADDED 2026-07-31 per core.capsule v1.9 §Governance Rule 11 (OPTIONAL `template_enforced_from`). Value is the date THIS capsule''s §Template leg was authored, derived from the first commit introducing the ## §Template heading in this file and cross-checked against this capsule''s own changelog/amendment note. Declares the mint-time contract''s start so instances predating the scaffold are not judged against it. One-line enforcement-scope metadata; no schema/enum/state-machine/template change, so no version bump (the extraction_scope sweep precedent).'
template_enforced_from_version: '1.8'
template_enforced_from_version_note: 'ADDED at v1.8 because the revised companion replaces the v1.7 free-form body with seven required headings. The generic companion verifier grandfathers stamped pre-v1.8 instances by capsule_version, avoiding false body-shape and capsule-version failures without migrating legacy content; v1.8+ instances are checked against every required heading even on the amendment date.'
v1_8_amendment_note: "v1.7 → v1.8 amendment 2026-08-03 by Argus A144 under the governed parent-authored dev-spec companion decision. target_release and target_stream move from required fields to optional routing metadata. New v1.8+ acceptance_criteria are non-empty stable-ID objects with standalone verification instructions and evidence; pre-v1.8 list-of-strings remain valid without migration, and paired test-specs continue to cover them by 1-based integer while v1.8 criteria pair by AC ID. The body contract now requires seven named sections and permits four named optional sections to be omitted. Lifecycle remains status draft → locked → done and state active → archived."
v1_7_companion_template_amendment: "Mike-approved typed-mint pilot, 2026-08-03. Moves the single scaffold to a hash-bound visible companion and resolves the capsule's contradictory lifecycle to status draft → locked → done with state active → archived. Existing off-canon values require separate evidence-based migration; no bulk relabel is authorized here."
v1_6_amendment_note: "v1.5 → v1.6 amendment 2026-07-17 by Argus A133 under Mike/Metis ROUTE authorization for B4a and Contract C0 plus Template-Leg Contract b933eafb. Adds only the generic dev-spec §Template mint scaffold; no substrate-ref schema, lifecycle, pairing, severity, or validator change."
v1_5_amendment_note: "v1.4 → v1.5 amendment 2026-07-17 by Argus A133 under Mike's explicit 'proceed with the build plan' authorization for the active Gardener Pruning cycle. Defines the spec-family substrate-ref union already used by committed_substrate in live practice: ordered classification as 8-hex UID, canonical safe Studio-relative path, or exact opaque planned identifier. Adds strict no-fuzzy identity rules and current/archive UID↔path equivalence so dev/test pairing can share one parser. Schema-only, additive alignment; no lifecycle or severity change."
v1_4_amendment_note: 'v1.3 → v1.4 amendment 2026-07-07 by Talos T25 per ADR-052 (ee0e35ad, Mike-accepted: "I decide on lightweight lock-time coupling") + Argus A127''s work-order (event 00005883, Item 2). Additive + non-breaking; refines Rule 9''s enforcement surface without touching Validation Check 10 (check_dev_spec_activation_coupling stays the BACKSTOP, unmodified). (1) NEW optional field dev_spec_activation_uid — the correlated type:activation UID, written atomically by the new runnable lock gesture (see below) alongside status:locked. Purely additive symmetry: check_dev_spec_activation_coupling still correlates from the ACTIVATION side (dev_spec_uid match, any status) per its own existing, unmodified logic; this field just makes the pairing discoverable from the dev-spec side too. (2) The forthcoming lock-dev-spec.skill.md named in this capsule''s own Studio-Shop-Signage is now a REAL, runnable tool: vault/tools/tropo-lock-dev-spec.py. Per ADR-052''s decision, locking a dev-spec through this tool ATOMICALLY opens (or reuses, if one is already correlated) the dev-spec''s dev-pipeline activation in the SAME indivisible act — refusing the lock entirely (dev-spec file byte-for-byte unchanged) if the activation cannot be opened. This makes Rule 9''s discipline correct-by-construction for locks performed through the tool; hand-edited status:locked writes remain possible (this is a lightweight coupling, not a filesystem-level write-lock) and are exactly what Validation Check 10 continues to backstop, per ADR-052''s explicit "primary + backstop, not primary replaces backstop" framing. Gauntlet-proven in test_systemic_feed_pipeline_v184.py.'
v1_3_amendment_note: 'v1.2 → v1.3 amendment 2026-07-07 by Talos T25 per Argus A127''s dev-spec 8f15f08d (Pipeline-Activation Coupling Gate; assigned_to: talos in 8f15f08d''s own frontmatter — Argus specs the governance, Talos builds the enforcement + this capsule amendment as committed_substrate of that build, Argus verifies two-sided per the session''s build/verify lane). Additive + non-breaking. (1) NEW optional field build_status (enum: built_pending_verify | mike-signed-accepted [terminal]) — formalizes a studio convention already observed in-substrate on 92093c81 + 8e551957 before this field existed in the capsule. (2) NEW Rule 9 (Activation-Coupling): a dev-spec at status:locked and/or terminal build_status MUST have a correlated type:activation entry (dev_spec_uid match, any status) somewhere in vault/files/ — closes the off-pipeline gap named in 8e8a0962 (v1.81/v1.82 reached locked + mike-signed-accepted with ZERO activations). Cured retroactively for those two by Talos T25 the same session (activations 413db7f5/019c765a). (3) NEW Validation Check 10 (check_dev_spec_activation_coupling in tropo-validate.py): WARN at v1.3 against the named {92093c81, 8e551957} grandfather allowlist; ERROR-ratchet once the vault is genuinely clean of the violation class — NOT merely once the 2-uid allowlist empties, per a verify-before-designing finding: 9 OTHER pre-existing dev-specs (5e12ab9c, 81e52840, dabe7c64, 98b9610a, 0c61a52b, 55c33476, c036dd4b, 2fe61817, bc730fe4) were found off-pipeline on the same live scan, contradicting 8f15f08d''s own AC-6 premise that only the two named UIDs would be flagged. Flagged to Argus for judgment on those 9 (separate cleanup item vs allowlist expansion) rather than silently absorbed into this fix or silently allowed to ERROR-break the validator. Gauntlet-proven in test_dev_spec_activation_coupling.py + test_capability_chain_smoke.py.'
v1_2_amendment_note: 'v1.1 → v1.2 amendment 2026-06-07 by Talos T13 per Mike-A103 signed lock-break (verbatim ''do it right, let''s build'' 2026-06-07) + Argus A103 dev-spec e26935da S5. Additive + non-breaking. (1) NEW optional field cascade_disposition (object; two keys doc + test; each: {mode: triggered|attested; evidence_ref: uid|path [required for attested]; attested_by: principal-label [required for attested, resolved via _resolve_principal_uid to a registered type:principal != cycle executor]; reason: one-line}). mode:triggered means cascade proven via triggered_doc/test_activation_uids; mode:attested means proven by another path. (2) NEW Rule 8: a dev-spec reaching terminal status with EMPTY triggered_doc/test_activation_uids MUST carry cascade_disposition covering BOTH doc and test (each triggered+done, OR attested with independent attestor + evidence_ref) — UNLESS pre-S5 grandfathered (target_release < 1.66.0). Closes finding 15c085de (retroactive anchoring must not bypass the
  doc/test cascade). Independence reuses _resolve_principal_uid from S1 (ed04d931). Engine enforcement in check_triggered_pipeline_completion (~L1807); validator check in d2b9c8e6.py (WARN now, ERROR-ratchet next cycle per gradual discipline).'
v1_1_amendment_note: 'v1.0 → v1.1 amendment 2026-05-28 by Argus A87 captain-mode per v1.59 dev-spec d8c3f1b7 V1 + Mike-A87 walk lock by-number 2026-05-28. Two changes. (1) acceptance_criteria field type formalized from `string` to `list of strings` (substrate-honest: existing 25-30 dev-specs already use list-of-strings shape; v1.0 schema said `string` but practice diverged; v1.1 ratifies the practice). Each entry is a Mike-walkable success condition; not box-checkable; ≤300 chars per entry recommended. (2) NEW cross-validation pairing rule (V1): every entry in dev-spec.acceptance_criteria MUST have at least one paired entry in the triggering test-spec''s behaviors_covered with verifies_acceptance_criterion:<int> set to that entry''s 1-based positional index. Paired with test-spec.capsule v1.0 → v1.1 amendment (Rule 3 extension covering acceptance_criteria coverage; existing target_substrate cross-validation rule unchanged). Pointer mechanism = 1-based positional index per Mike-A87 walk lean
  lowest-churn (vs by-name list-of-objects with stable IDs which would require migration of 25-30 dev-specs). Honest tradeoff: by-number is fragile under middle-insertion of acceptance_criteria entries (later indices shift); ratchet to by-name available as v1.60+ amendment if reorder-breakage becomes empirical pattern. Engine refusal: pipeline-runtime.py lock-step validator extension refuses dev-spec or test-spec lock when pairing rule fails (mismatch surface: acceptance_criteria entry with no behaviors_covered pairing; OR behaviors_covered.verifies_acceptance_criterion pointing at non-existent index). Vela V54 test-spec body at 6183301b for v1.59 already dogfooded this pattern by populating verifies_acceptance_criterion on every behavior in the very test-spec that verifies V1 — empirical proof point captured for H1 retrospective.'
tier: os
author: argus-a80
created: 2026-05-23
modified: "2026-09-20"
created_by: argus-a80
modified_by: "argus-a190"   # v1.13 content patch: four SHARED-LIFECYCLE-SURFACES rows removed with the deletion (below); prior argus-a186 v1.12
v1_13_surface_patch_note: "2026-09-20 by argus-a190 under Mike's D2 ruling on dev-spec f015578a82ba (the old release path deletion): four rows removed from the SHARED-LIFECYCLE-SURFACES block because the files no longer exist on this tree (tropo-release.py, tropo-release-run.py, tropo-release-validation-gate.py, tropo-freeze-release-candidate.py). Lands in the same commit set as the deletion, never before it. No schema, enum, lifecycle, template, rule or check change, so no version bump (the extraction_scope-sweep precedent); check_dev_spec_composed_path_ac parses the block and needs no code change."
status: locked
lifecycle_pairing:
  terminal_statuses: [done]
  archived_state_allowed_statuses: any
enforced_enums:
  status:
    - draft
    - locked
    - done
  state:
    - active
    - archived
meta_status_rollup:
  to-do:
    - draft
  in-progress:
    - locked
  done:
    - done
schema_version: 2
governed_by: 222873b9
aligned_with:
  - de5160c0
  - a7f2e9c4
  - de5181b0
pattern_family: spec-family
v1_0_authoring_context: 'Authored by Argus A80 2026-05-23 as the third *-spec capsule per c3dc9f00 v0.2 §1 (renamed from ''design-spec'' to ''dev-spec'' per Mike-A80 walk 2026-05-23 to avoid collision with locked design-spec.capsule v2.1 at UID de5160c0). Locked at v1.0 per Mike-G57 velocity calibration ''v1.0 capsules will be easy ... done by end of work day'' + the locked Captain''s Briefing v3.0 §Three-Pipeline Substrate-Enforcement direction. Composes with doc-spec.capsule v1.0 + test-spec.capsule v1.0 (forthcoming this cycle); together they form the *-spec family — symmetric activation-input shape across dev / doc / test pipelines per the v1.46 pipeline-runtime engine. Mike-A80 framing: ''It''s like an ignition key that fits.'''
subsystem_hub:
  - 8dd772a0
s5_uid_rule_sweep_2026_09_05: "Bounded S5 UID guidance amendment under locked spec f0152efa4cd6, implementing Mike's 2026-09-05 ruling to use the uid as minted / per core check 1. By argus-a177, 2026-09-10. Capsule versions, locks, enums, lifecycle declarations, histories and templates preserved. Prior modification attribution: {'modified': '2026-08-29', 'modified_by': 'argus-a163'}."
---

# dev-spec — Capsule Definition v1.12

**Relations**

| Relation | Target |
|---|---|
| Governed by | [capsule-definition meta (222873b9)](../../vault/files/222873b9.md) |
| Aligned with | [design-spec capsule (de5160c0)](tropo-design-spec.capsule.md) — retrospective architectural-record sibling; lexically distinct |
| Aligned with | [arch-spec capsule (a7f2e9c4)](tropo-arch-spec.capsule.md) — heavier formal-contract sibling |
| Aligned with | [design-brief capsule (de5181b0)](tropo-design-brief.capsule.md) — exploratory upstream sibling |
| Pattern family | `spec-family` — dev-spec + doc-spec + test-spec (symmetric activation-input shape across dev / doc / test pipelines) |
| Extends | `core` |

*A dev-pipeline activation-input commitment — declares what a dev-cycle (or per-stream sub-cycle) will author, amend, or refactor + the acceptance criteria for clean close. The "ignition key" for dev-pipeline activations (Mike-A80 framing).*

*First of the spec-family alongside `doc-spec` and `test-spec`. Each *-spec is the symmetric activation-input for its corresponding pipeline (dev / doc / test). Together they enforce upfront commitment to "what will be built / documented / tested" before any pipeline engine fires.*

---

## Intent

A `dev-spec` entry is a forward-looking, per-cycle (or per-stream) commitment. It answers four questions before a dev-pipeline activation fires:

1. **What does this cycle (or stream) commit to authoring / amending / refactoring?** Enumerated substrate targets — UIDs, paths, change classes, brief descriptions. No fuzzy framing; "we'll author capsules" is rejected by validator.
2. **What is the acceptance criterion for clean close?** Mike-walkable success conditions; the substrate that verifies the cycle did what it said it would.
3. **What doc-pipeline activations does this dev-cycle trigger?** Populated at activation-time by the engine; honest record of the cross-pipeline cascade.
4. **What test-pipeline activations does this dev-cycle trigger?** Same; engine writes; honest record.

The dev-pipeline engine refuses to activate without a compliant dev-spec entry. The dev-cycle cannot close-ship until corresponding doc-pipeline + test-pipeline activations close clean. The symmetric `*-spec` shape across all three pipelines is the substrate-level enforcement of the discipline that Captain's Briefing v3.0 names as the v2.0.0 substrate-readiness condition.

---

## Required Frontmatter (in addition to core)

| Field | Type | Constraint |
|-------|------|-----------|
| `type` | string | Literal `dev-spec` |
| `description` | string | Required one-line committed build summary. The mint companion scaffolds this field; authors must consume its placeholder before lock. |
| `committed_substrate` | list of objects | Each object has `target` (spec-family substrate-ref per §Substrate Reference Syntax), `change_class` (one of: `NEW` / `AMENDED` / `REFACTORED` / `DEPRECATED`), `description` (≤ 200 chars) |
| `acceptance_criteria` | list of objects (v1.8+) | Non-empty list. Each object is `{id: AC<number>, behavior: <non-empty>, verify: {method: automated\|manual\|peer-review, command: <non-empty command/procedure, or N/A with a reason>, evidence: <non-empty expected proof>}}`. **v1.13 (`f0153d5c0e74`):** the verify block may also carry `control:` (a command run in its own throwaway worktree whose verdict must differ from the command's) and `control_expect:` (the verdict the control must produce; default `fail`). Both are optional; `tropo-verify` reads them, and a criterion without a control can at best read `unverified` there. IDs are unique and stable: edits and reordering do not renumber an existing criterion. The verify block makes the dev-spec independently executable at handoff; a paired test-spec still supplies independent and/or deeper verification. Every criterion must have test-spec behavior coverage through `verifies_acceptance_criterion: AC<number>`. **Legacy compatibility:** pre-v1.8 list-of-strings remain valid without bulk migration and retain 1-based integer test-spec pointers. |

## Substrate Reference Syntax (v1.5; shared by the spec family)

Every substrate-ref is a non-empty string classified in this strict order:

1. **UID** — the uid as minted, per core check 1.
2. **Path** — either contains `/` OR is a root filename matching `^[A-Za-z0-9._-]+\.[A-Za-z0-9]+$` (for example `CLAUDE.md`); it is canonical POSIX Studio-relative syntax with no leading `/` or `./`, no `.`/`..` segments, no backslash/NUL/repeated separator, and no symlink/root escape when it exists. A directory target may retain one trailing `/` only when the dev-spec declares that directory as the substrate boundary.
3. **Opaque planned identifier** — contains no `/`, is not UID-shaped, is not root-file-shaped, and matches `^[a-z][a-z0-9.-]*$` (for example `gardener-body-judge`). It is legal only as an exact `committed_substrate.target` declaration; no slug inference is permitted.

Identity matching is exact. UID equals the same UID. Path/opaque equals the exact same canonical literal. UID may equal a path only when the current/archive index maps that UID to that exact canonical path. Prefix, containment, basename, case-fold, fuzzy, and “looks related” matches are forbidden. A missing path is only an expected mid-cycle condition for `change_class: NEW`; unsafe path syntax is always invalid.

## Optional Frontmatter

| Field | Type | Purpose |
|-------|------|---------|
| `target_release` | string | Optional routing metadata: semver release the cycle ships against. It does not determine the v1.8 schema contract. |
| `target_stream` | string OR null | Optional routing metadata: stream identifier for multi-stream cycles; `null` may denote a whole-cycle route. |
| `triggered_doc_spec_uids` | list of UIDs | Populated by engine at doc-pipeline trigger fire; honest record of which doc-spec entries the dev-pipeline activation triggered. Spec UIDs (the input contracts) — semantically distinct from `triggered_doc_activation_uids` below. |
| `triggered_doc_activation_uids` | list of UIDs | **v1.0.1 amendment** (Argus A80 2026-05-23 per Talos T9 engine impl note). Populated by engine at doc-pipeline trigger fire — the RUNTIME activation UIDs (paired companion to `triggered_doc_spec_uids` per the spec-vs-activation semantic split). Close enforcement check at engine-level reads these (not the spec UIDs) because activation UIDs carry `status:done` — the coupling gate per Pipeline-Runtime Engine Extension §Three-Pipeline Coupling State Machine. Each entry pairs 1:1 with the same-index entry in `triggered_doc_spec_uids` (spec[0] → activation[0]). |
| `triggered_test_spec_uids` | list of UIDs | Populated by engine at test-pipeline trigger fire; honest record of cascade. Spec UIDs. |
| `triggered_test_activation_uids` | list of UIDs | **v1.0.1 amendment** (Argus A80 2026-05-23). Runtime activation UIDs paired companion to `triggered_test_spec_uids` — same pattern as doc-side above. Close enforcement uses these for coupling gate. |
| `cascade_disposition` | object (optional) | **v1.2 (S5, e26935da).** Per-`doc` + per-`test` disposition of the three-pipeline cascade, REQUIRED at terminal status when `triggered_doc/test_activation_uids` are empty (Rule 8). Each leg: `mode: triggered` (proven via the activation UIDs) \| `mode: attested` (proven by another path, incl. a no-per-stream-deliverable). `attested` requires `evidence_ref` (uid\|path), `attested_by` (a principal-label resolving via `_resolve_principal_uid` to a registered `type:principal` ≠ the cycle executor — independence; exempt for pre-S5 `target_release < 1.66.0`), and `reason`. Enforced by `check_triggered_pipeline_completion` + the validator. Closes `15c085de`. |
| `references_cycle_brief` | UID | The exploratory cycle brief (design-brief class) that preceded this spec, if any. Briefs explore; specs commit; this field preserves the cycle-brief role |
| `risk_register` | list of objects | Inherited from upstream cycle-brief if one exists; each entry has `risk`, `mitigation` |
| `gauntlet_rounds_required` | integer | Default per Argus discipline pin (5+); explicit override for higher or lower rigor cycles |
| `pipeline_run_uid` | UID | Backreference to the pipeline-run.capsule instance this spec activated (engine writes) |
| `closed_at` | ISO 8601 | When the dev-cycle activation closed clean (engine writes at close) |
| `acceptance_evidence` | list of UIDs | UIDs of substrate that ratifies acceptance_criteria met (e.g., release entry, vela-test-plan, ship artifacts) |
| `build_status` | enum (optional) | **v1.3 (8f15f08d, Talos T25 2026-07-07).** Formalizes a studio convention observed in-substrate since before this field existed (`92093c81`, `8e551957`) into the capsule contract. Enum: `built_pending_verify` (in-flight; build produced, verification not yet converged) \| `mike-signed-accepted` (**terminal** — Mike has signed the build). The terminal set is `{mike-signed-accepted}`; `check_dev_spec_activation_coupling` reads the terminal set from this capsule contract rather than hard-coding the literal, per Rule 9. |
| `dev_spec_activation_uid` | UID (optional) | **v1.4 (ADR-052 ee0e35ad, Talos T25 2026-07-07).** Written atomically by `vault/tools/tropo-lock-dev-spec.py` alongside `status: locked` — the correlated `type: activation` UID the lock gesture opened (or reused, if one was already correlated) in the same indivisible act. Purely additive discoverability from the dev-spec side; `check_dev_spec_activation_coupling` continues to correlate from the ACTIVATION side (`dev_spec_uid` match, any status) per its own unmodified logic — this field is not read by that check. |
| `composed_path` (on an `acceptance_criteria` entry) | boolean (optional) | **v1.10 (f5790777, Argus A163 2026-08-29).** Marks the ONE acceptance criterion that carries the end-to-end burden required by Rule 10 when this dev-spec targets a shared lifecycle surface. Additive: absent is legal and means absent; every pre-v1.10 AC stays valid. Machine-checkable so compliance is read from a declared field rather than inferred from command strings. |

## Body Contract (v1.8)

The companion's required headings are exact verifier keys. A v1.8 instance MUST retain and complete all seven: **Intent; Current State and Gap; Desired Capability; Scope Boundaries; Implementation Contract; Acceptance and Verification; Handoff.** The generic companion verifier reports every missing required heading and every surviving `REQUIRED` marker. `template_enforced_from_version: '1.8'` keeps pre-v1.8 instances on their historical free-form body contract; no legacy body migration is required.

Four named sections are optional and may be omitted entirely when they do not apply: **Dependencies and Sequencing; Risks and Failure Modes; Migration, Compatibility, and Rollback; Reference Scenarios and Examples.** Omitting one is not a defect. Adding other useful headings is allowed when they do not weaken or replace the seven required sections.

---

## State Machine

```
status: draft → status: locked → status: done
state:  active → state: archived
```

**Strict status enum:** `status:` ∈ {draft, locked, done}

**Strict visibility enum:** `state:` ∈ {active, archived}

| Status | State | Meaning |
|--------|-------|---------|
| `draft` | `active` | Under authoring; not yet committed; engine refuses to activate against it |
| `locked` | `active` | Lock tool completed and the dev-pipeline activation is open; cycle work is in flight |
| `done` | `active` | Cycle closed clean; `closed_at` set; corresponding doc + test pipeline activations are also `done` |
| any status | `archived` | Historical visibility. Status is preserved; supersession additionally requires `superseded_by:`. |

### Valid transitions

- `draft, active` → `locked, active` (only through `vault/tools/tropo-lock-dev-spec.py`; the tool opens or reuses the correlated activation atomically)
- `locked, active` → `done, active` (engine fires at close; all triggered activation UIDs must also be `done`)
- `*, active` → `*, archived` (visibility-only archive; supersession requires the bidirectional `supersedes:` / `superseded_by:` pair)

### Invalid transitions

- `done` → `locked` (cannot un-close a cycle; supersede if scope reshapes after close)
- `locked` → `draft` (cannot un-lock; supersede if scope reshapes mid-cycle)
- `locked, active` → `done, active` while any triggered doc/test activation is not `done` (engine refuses; this is the three-pipeline coupling enforcement)

---

## Governance Rules (in addition to core)

1. **Locking authority locks the v1.0** of any cycle-or-stream-scope dev-spec. Mike walks the cycle brief + walks the dev-spec; locking is the act that lets the engine activate. Captain-mode authority (Argus) may lock without Mike-walk for established / non-strategic cycles where Mike has pre-authorized the scope.
2. **`committed_substrate` must list at least one substrate target per stream.** Anti-fuzzy-framing gate. "We'll author capsules" is not a target; `{target: "vault/files/abc12345.md", change_class: "NEW", description: "doc-spec.capsule v1.0"}` is.
3. **Cycle close requires all triggered_*_spec_uids `done`.** Engine-level enforcement at close-time; the three-pipeline coupling lives here. If a triggered doc-pipeline or test-pipeline activation enters `failed` or `blocked`, the dev-spec activation flips to `blocked_on_triggered_failure`.
4. **Multi-stream cycles author one dev-spec per stream.** Composes with the "many more, smaller releases" doctrine. Each stream's dev-spec carries its own `committed_substrate` + `acceptance_criteria`. When optional routing metadata is used, sibling stream specs share `target_release` and use distinct `target_stream` values.
5. **`acceptance_criteria` must be stable, observable, standalone, and independently covered.** For v1.8+, every criterion has a unique stable `AC<number>` ID (`AC0` is admitted for a criterion that runs before AC1, and one lower-case letter suffix for a sibling, as in `AC4b`; ruled 2026-09-19, Mike "q1 - Yes" on the crew's call), a non-empty behavior, and a complete verify block (`method`, `command`, `evidence`). A bare `N/A` command is invalid; it must include the reason. The dev-spec verify block lets a receiving builder execute the handoff without first locating a test-spec. The paired test-spec remains required and supplies independent and/or deeper behavioral verification, with every v1.8 criterion covered by its stable AC ID. Pre-v1.8 list-of-strings and their 1-based test pointers remain valid without migration.

   **v1.11 (Mike-ruled 2026-09-19, "1. yes"; argus-a184 authored; task `f01508e57009`): `evidence` MUST name the other state that produces the same output, and the criterion must demonstrate it.**

   The existing discipline — *a negative test must change verdict when the mechanism it names is removed* — is **necessary and not sufficient**. It was measured insufficient on 2026-09-18: a type-name regex carried a mutation control and still passed, because the mutation and the assertion disagreed about the subject.

   So a complete `evidence` field answers **what else produces this exact output?** and says how the criterion tells them apart. Nine instruments were measured in one session whose verdict could not distinguish their target state from a different one: a census `grep` printing *no matches* and exiting 0 (indistinguishable from *no readers*, in a deletion spec); `skipped` meaning three different things; unittest's loader error reading as a failing test; a discarded `returncode` hiding 2,233 silent failures behind `[DONE]`. **Five of the nine were caught by accident rather than by a control**, which is why this is a field requirement and not a habit.

   **This is a WARN at v1.11, not an ERROR** (`deb77758`: warn-safe is the default; a refusal earns its existence by naming an irreversible harm, and a missing sentence in an evidence field is not one). It applies to criteria authored at v1.11+; existing criteria are not migrated in bulk.

   **v1.12 (the same ruling's first half: Mike, 2026-09-19 01:59Z, "1. yes", grooming session `f015e35e2be7` v1.20; worded by argus-a186): every `verify.command` is run once before the lock, and its `evidence` says which of two kinds of run it got.**

   - **Run.** The command tests something that exists when the spec is locked. Run it exactly as written, before the lock, and record in `evidence` what it printed and the date. If it cannot pass yet, that is a finding for the lock, not something to discover after it.
   - **Form verified.** The command tests something this spec builds, so it cannot pass before the build. Check its form instead: every file, module, class, selector and flag it names either resolves today or is created by an entry in this spec's `committed_substrate`. Write the phrase **`delivered by this spec; form verified, run at build`** in `evidence`. That exact phrase is the declared marker the lock-time verifiability check reads (`tropo-check-spec-verifiability.py --at lock`, task `f0150fa5a708`), so the rule and the instrument share one source. **At close there is no exemption:** every named target must exist and the command must have run.

   **Why, measured.** On 2026-09-19, 10 of 13 locked verify commands on `f015053eb8c7` named test classes that did not exist. That was found only after the lock, by three independent routes, and cost three authorized lock amendments. The same night, three criteria on `f015578a82ba` named a flag the release tool does not have. They were caught because the locker ran `--help` before the lock, and that is the practice this rule makes the default. **A WARN, like v1.11**, applies to criteria authored at v1.12+.
6. **Supersession requires bidirectional pointer pair.** If dev-spec B supersedes dev-spec A, then A has `superseded_by: B-uid` AND B has `supersedes: A-uid`. The vault steward audits this. Composes with v2.1 design-spec.capsule Rule 3 + arch-spec sibling discipline.
7. **Legacy grandfather (v1.10–v1.50).** Cycles pre-v1.51 grandfathered as pre-dev-spec-discipline; their cycle briefs (design-brief class) suffice as historical activation record. No retroactive dev-spec authoring required. v1.51+ enforces strict.
8. **(NEW v1.2) Retroactive anchoring must not bypass the doc/test cascade.** A dev-spec reaching terminal status with EMPTY `triggered_doc_activation_uids` AND `triggered_test_activation_uids` MUST carry `cascade_disposition` covering BOTH doc and test — each either `mode: triggered` (proven via the activation UIDs) or `mode: attested` (proven by another path, with `evidence_ref` + independent `attested_by`). **Exception:** `target_release < 1.66.0` (pre-S5 grandfather) — executor-of-record attestation allowed. Independence uses `_resolve_principal_uid`; `attested_by` must resolve to a registered `type:principal` that is NOT the cycle executor. Closes finding `15c085de`. Engine enforcement in `check_triggered_pipeline_completion`; validator WARN at v1.66, ERROR-ratchet next cycle.
9. **(NEW v1.3, 8f15f08d; REFINED v1.4 per ADR-052) Activation-Coupling — a dev-spec that has turned its ignition key must have a correlated pipeline activation.** A dev-spec at `status: locked`, and/or carrying a terminal `build_status` (per the enum above), MUST have at least one `type: activation` entry anywhere in `vault/files/` whose `dev_spec_uid` equals this dev-spec's `uid` — of ANY activation `status` (a `retired` activation still proves the pipeline was opened; existence is the gate, not activeness — see `2ffdd9d6`/`35c12763` precedent). Locking a dev-spec (the ignition moment) or reaching a terminal `build_status` (the escalation — work has reached shippable state) **without** ever opening the correlated dev-pipeline activation is the off-pipeline gap this rule closes ([8e8a0962](../../vault/files/8e8a0962.md)). **v1.4 PRIMARY mechanism (ADR-052, `ee0e35ad`, Mike-accepted "I decide on lightweight lock-time coupling"):** lock THROUGH `vault/tools/tropo-lock-dev-spec.py`, which flips `status: locked` and opens (or reuses) the correlated activation as ONE indivisible act, refusing the lock entirely if the activation cannot be opened. This is the correct-by-construction on-ramp — the compliant path and the easy path are the same act. **BACKSTOP (unchanged):** `check_dev_spec_activation_coupling` in [`tropo-validate.py`](../tools/tropo-validate.py) remains the always-on net that catches any escape around the tool (hand-edited `status: locked`, legacy/imported drift). Cure for anything the backstop still catches: open a correlated activation retroactively (feed-the-pipeline, per Mike's ruling on `8e8a0962` — NOT attested-cut) or prospectively (`tropo-lock-dev-spec.py`, or the lower-level `pipeline-activate.py --dev-spec-uid` on-ramp it wraps). WARN at v1.3 (grandfather allowlist `{92093c81, 8e551957}` per `8f15f08d`'s named cure targets), ERROR-ratchet once the vault reaches a genuinely clean pass for this violation class (Talos T25 2026-07-07 verify-before-designing finding: 9 OTHER pre-existing dev-specs were found off-pipeline at the moment the two named UIDs were cured, so the ratchet is keyed on whole-vault cleanliness, not merely the 2-uid allowlist emptying — see the check's own docstring for the full disclosure; flagged to Argus for a broader-cleanup judgment call, still in progress and explicitly out of THIS amendment's scope).

10. **(NEW v1.10, f5790777) Composed-path AC for shared-lifecycle surfaces.** Any dev-spec whose `committed_substrate` targets a **shared lifecycle surface** — the pipeline runtime, receipt writers/readers, gates/checkpoints, the freeze/fire path, or any module two or more lifecycle tools import — MUST carry at least one acceptance criterion whose `verify.command` executes the **whole affected chain end-to-end on a throwaway instance** (a scratch run-dir, disposable candidate, or fixture studio), not merely the unit under change. That criterion declares `composed_path: true`. **The composed-path AC proves the seams; the per-item ACs prove the items.** A dev-spec that targets a shared surface and carries only unit-level ACs is non-compliant.

    **The surface set below is the SINGLE DECLARED SOURCE.** `check_dev_spec_composed_path_ac` parses this block at runtime; it carries no second copy. Do not duplicate this list into code, and do not maintain a parallel list anywhere — one fact in two places that disagree is this studio's dominant defect shape. Derived by AST import-analysis across 24 lifecycle tools (2026-08-29), not by guess: a path qualifies when 2+ lifecycle tools import it, or when it is itself a named lifecycle surface.

<!-- SHARED-LIFECYCLE-SURFACES:BEGIN -->
vault/tools/lib/release_package.py
vault/tools/lib/release_verify.py
vault/tools/lib/release_gates.py
vault/tools/lib/release_saga.py
vault/tools/lib/release_closure.py
vault/tools/lib/release_metrics.py
vault/tools/lib/release_receipt.py
vault/tools/lib/release_completion.py
vault/tools/lib/release_gate_inputs.py
vault/tools/lib/release_legs.py
vault/tools/lib/release_site.py
vault/tools/lib/release_bindings.py
vault/tools/lib/event_identity.py
vault/tools/lib/tropo_roots.py
vault/tools/lib/ignition.py
vault/tools/lib/tool_telemetry.py
vault/tools/lib/lock_transaction.py
vault/tools/lib/fan_in.py
.tropo/scripts/lib/_identity.py
.tropo/scripts/lib/event_emitter.py
.tropo/scripts/lib/release_authorization.py
.tropo/scripts/lib/release_validators.py
vault/tools/9e7003b1.py
vault/tools/e337f1dd.py
vault/tools/tropo-release-preflight.py
vault/tools/tropo-publish-release.py
vault/tools/tropo-validate.py
vault/tools/tropo-emit-event.py
vault/tools/tropo-check-events.py
vault/tools/tropo-check-harness-receipt.py
vault/tools/tropo-drain-tool-telemetry.py
vault/tools/tropo-lock-dev-spec.py
vault/tools/tropo-lock-release-plan.py
vault/tools/tropo-verify-release-live.py
<!-- SHARED-LIFECYCLE-SURFACES:END -->

    **WARN at v1.10** against a seeded allowlist of the non-terminal dev-specs measured non-compliant at authoring time (17 as seeded; the count lives in the constant, not in this sentence — an independent audit on 2026-08-30 found this prose saying 16 against a 17-entry constant, which is the one-fact-two-places shape this very rule's preamble names); **ERROR-ratchet** once the in-flight population is clean. The seed is deliberate and load-bearing: the sibling precedent (Rule 9 / Check 10) derives ERROR from an EMPTY allowlist, so a check that inherited an empty seed would have shipped ERROR on day one against all 59 shared-surface dev-specs and broken the validator for the crew. Existing `done` and `locked` dev-specs are grandfathered (standing pattern, Rule 7's precedent); the rule binds new and `draft` specs.

---

## Validation Checks (run at vault rebuild)

In addition to core checks:

1. `check_dev_spec_required_fields` — v1.8+ requires `type` / `description` / `status` / `state` / `committed_substrate` / `acceptance_criteria`; `target_release` and `target_stream` are optional routing metadata. Pre-v1.8 instances retain their historical required-field contract. (WARN at v1.0; ERROR ratchet at v1.1)
2. `check_dev_spec_committed_substrate_non_empty` — at least one entry per stream (anti-fuzzy-framing)
3. `check_dev_spec_committed_substrate_resolvable` — each `target` parses through the shared §Substrate Reference Syntax; UIDs resolve current/archive, paths are canonical/safe (missing allowed only for NEW), opaque identifiers are exact declarations; each `change_class` is one of the four enum values
4. `check_dev_spec_acceptance_criteria_present` — v1.8+ enforces a non-empty object list, unique stable `AC<number>` IDs (`AC0` and a single letter suffix admitted, 2026-09-19), non-empty behaviors, and complete valid verify blocks; legacy pre-v1.8 list-of-strings remains accepted
5. `check_dev_spec_target_stream_consistent` — when optional routing metadata is present, multi-stream cycle = unique `target_stream` per dev-spec + same `target_release` across all the cycle's specs
6. `check_dev_spec_triggered_uids_resolvable` — `triggered_doc_spec_uids` + `triggered_test_spec_uids` each resolve to entries of correct type
7. `check_dev_spec_acceptance_evidence_resolvable` — when present, each UID resolves
8. `check_dev_spec_close_invariants` — `status: done` + `state: active` requires `closed_at` + every `triggered_*_spec_uid` at `status: done`; runtime activation completion is checked through the paired `triggered_*_activation_uid` fields (the three-pipeline coupling enforcement)
9. `check_dev_spec_supersession_bidirectional` — if `superseded_by:` set, the target also has `supersedes:` pointing back (Rule 6)
10. **(NEW v1.3, 8f15f08d; BACKSTOP, unmodified by v1.4)** `check_dev_spec_activation_coupling` — a dev-spec at `status: locked` and/or terminal `build_status` has at least one correlated `type: activation` entry (`dev_spec_uid` match, any activation status) somewhere in `vault/files/` (Rule 9). WARN at v1.3 against the named `{92093c81, 8e551957}` grandfather allowlist; ERROR-ratchet once the vault is genuinely clean of this violation class. Implemented in [`tropo-validate.py`](../tools/tropo-validate.py); gauntlet-proven in `vault/tools/tests/test_dev_spec_activation_coupling.py` + `test_capability_chain_smoke.py`. Per ADR-052 (v1.4), this check remains the always-on backstop beneath the new PRIMARY lock-time coupling tool (`tropo-lock-dev-spec.py`) — not removed, not weakened.

11. **(CURE, added v1.10 — the check existed; this list did not name it)** `check_cascade_disposition_required` — a dev-spec at terminal status with empty `triggered_doc/test_activation_uids` carries a valid `cascade_disposition` covering both legs (Rule 8); `target_release < 1.66.0` pre-S5 grandfathered. WARN; ERROR-ratchet pending. Implemented in [`tropo-validate.py`](../tools/tropo-validate.py). *Rule 8 has asserted this check since v1.2 while this list ran 1-10 and never enumerated it — the only rule claiming a validator with no listed check. Cured under f5790777.*
12. **(NEW v1.10, f5790777)** `check_dev_spec_composed_path_ac` — a non-terminal dev-spec whose `committed_substrate` targets a declared shared lifecycle surface carries at least one acceptance criterion with `composed_path: true` (Rule 10). The check PARSES the surface set from this capsule's `SHARED-LIFECYCLE-SURFACES` block — it holds no second copy — and refuses loudly if that block is unreadable rather than silently passing. WARN at v1.10 against the seeded 16-UID allowlist; ERROR-ratchet when the allowlist empties. Implemented in [`tropo-validate.py`](../tools/tropo-validate.py); gauntlet at `vault/tools/tests/test_dev_spec_composed_path_ac.py` (known-positive fires, known-negative passes, verdict changes when the mechanism is removed).

Authoring lane for the validators: Argus (in the v1.51 cycle that authors this capsule); Check 10 built by Talos T25 2026-07-07 per Argus's dev-spec `8f15f08d`. The v1.4 lock-time coupling tool is Talos's build per ADR-052 (`ee0e35ad`) + event `00005883` Item 2.

---

## Inheritance

Extends `core`. Inherits all core rules + frontmatter floor (uid / type / status / state).

---

## Studio — Shop Signage

*What's on the wall above this bench. Scan before you author a dev-spec.*

**Tools available:**
- `vault/tools/tropo-lock-dev-spec.py` — **next action after authoring**; validates the draft, flips `status: draft → locked`, and atomically opens or reuses the correlated dev-pipeline activation
- `vault/00-index.jsonl` — grep `type: dev-spec` for live cycle activations; check parent cycle brief before authoring
- `vault/00-index.jsonl` — grep `type: design-brief` AND `member_of: <dev-pipeline-inbox-uid>` for upstream cycle briefs the dev-spec composes with
- `vault/00-index.jsonl` — verify cross-references resolve (`refs:`, `composes_with:`, `references_cycle_brief:` UIDs)
- Companion capsules: [doc-spec capsule](tropo-doc-spec.capsule.md) and [test-spec capsule](tropo-test-spec.capsule.md); together they form the *-spec family
- Sibling for retrospective architectural records: [design-spec capsule (de5160c0)](tropo-design-spec.capsule.md) — lexically distinct; different concept (post-hoc record vs forward-looking commitment)
- Sibling for heavier formal contracts: [arch-spec capsule (a7f2e9c4)](tropo-arch-spec.capsule.md)

**Skills:**
- `author-dev-spec.skill.md` *(forthcoming v1.51)* — scaffold the spec from a cycle brief; pre-fill `references_cycle_brief:` + `target_release:` + `risk_register:` from the brief
- `vault/tools/tropo-lock-dev-spec.py` — the shipped Mike-walk/captain-mode gate; locking and correlated activation opening are one indivisible gesture
- `close-dev-spec.skill.md` *(forthcoming v1.51)* — at cycle close, verify all `triggered_*_spec_uids` at `status: done`; populate `closed_at` + `acceptance_evidence`; flip the dev-spec to `status: done`

**Procedures:**
- **Author** — capture the dev-pipeline activation commitment in spec form. Required v1.8 fields: `committed_substrate` (with at least one resolvable target per stream) + object-form `acceptance_criteria`; `target_release` / `target_stream` are optional routing metadata. Complete the seven required body sections; delete any of the four optional sections that genuinely do not apply. Optional frontmatter also includes `references_cycle_brief:` if one exists, `risk_register:` inherited from brief, and `gauntlet_rounds_required:` if non-default
- **Walk + Lock** — Mike-walk gate (cycle-brief walk + dev-spec walk are typically the same Mike-session); run `python3 vault/tools/tropo-lock-dev-spec.py --dev-spec-uid <uid> --locked-by <principal>`. The tool flips `status: draft → locked`, sets lock provenance, and opens/reuses the correlated dev-pipeline activation atomically
- **Cycle work in flight** — substrate authoring per `committed_substrate`; engine fires doc-pipeline + test-pipeline triggers per Three-Pipeline Substrate-Enforcement Architecture; cascade activations populate `triggered_doc_spec_uids` + `triggered_test_spec_uids` honestly
- **Close** — when cycle substrate is complete + all triggered activations are done + acceptance criteria are verifiable, `close-dev-spec.skill.md` sets `closed_at` + `acceptance_evidence` and flips `status: locked → done`
- **Supersede mid-cycle** — if scope substantively reshapes (the v1.50 Phase 1 grooming → registry primitive pattern), author a successor at `status: draft`; on lock, atomically set predecessor `state: archived` + `superseded_by:` + successor `supersedes:` (Rule 6 bidirectional pair). The reshape itself surfaces honestly in release notes per stm-a79-005 mid-cycle reframe pattern

**Rules (at-a-glance):**
1. **Locking authority locks v1.0** — Mike-walk for strategic cycles; captain-mode for established / pre-authorized cycles
2. **`committed_substrate` is anti-fuzzy** — at least one resolvable target per stream
3. **Cycle close requires all triggered_*_spec_uids done** — three-pipeline coupling enforcement at engine close-time
4. **Multi-stream = one dev-spec per stream** — composes with "many more, smaller releases" doctrine
5. **`acceptance_criteria` is stable-ID + standalone** — v1.8 uses unique `AC<number>` objects with behavior + verify method/command/evidence; paired test-spec coverage points at the ID, while legacy criteria keep integer pointers. v1.11: `evidence` names the other state that prints the same output. v1.12: every command is run once before the lock, or its form is verified and `evidence` says so (both WARN). v1.13: the verify block may carry `control` and `control_expect`; at close, `tropo-close-dev.py` prints per criterion a receipted pass from a non-author (written by `tropo-verify`) or prose only, and never refuses on it
6. **Supersession bidirectional** — `supersedes:` ↔ `superseded_by:` pair
7. **Legacy v1.10–v1.50 grandfathered** — pre-dev-spec-discipline; cycle briefs suffice as historical activation record; v1.51+ enforces
8. **Retroactive anchoring must not bypass the cascade** — terminal status with empty triggered activation UIDs requires `cascade_disposition` on BOTH doc and test legs, independently attested
9. **Activation-Coupling** — a `locked` or terminal-`build_status` dev-spec must have a correlated `type: activation`; lock through `tropo-lock-dev-spec.py` and it is correct by construction
10. **Composed-path AC for shared-lifecycle surfaces** — touching the pipeline runtime, receipts, gates, or the fire path requires ONE acceptance criterion (`composed_path: true`) that runs the whole chain end-to-end on a throwaway

**Pitfalls:**
- **Fuzzy `committed_substrate`** — Validation Check 2/3 violation; “we'll author capsules” is rejected; name the exact UID, canonical path, or planned identifier
- **Malformed or box-checkable `acceptance_criteria`** — Validation Check 4 + Rule 5 violation; v1.8 requires unique stable IDs, observable behavior, executable verification, and explicit evidence
- **Close-attempt while triggered activation incomplete** — engine refuses; the three-pipeline coupling lives at engine close-time
- **Multi-stream cycle with one dev-spec** — Rule 4 violation; author one per stream
- **One-way supersession pointer** — Rule 6 violation; vault steward audit catches the asymmetry
- **Authoring a v1.10–v1.50 cycle's dev-spec retroactively** — Rule 7 violation; legacy grandfathered honestly

**Worked examples:**
- *(forthcoming)* — **v1.51 cycle dev-spec** at recursive-bootstrap pattern: v1.51's own dev-spec is the first instance; activates v1.51 against itself; dogfoods the discipline. Same shape as v1.46 pipeline-runtime engine v3.0 self-validating bootstrap
- *(forthcoming)* — multi-stream v1.51 example: Phase A (Argus self-walked schemas) + Phase B (cross-lane semantics walks) + Phase C (pipeline definitions) + Phase D (integration + recursive bootstrap activation) — each phase may be its own dev-spec entry

**Go next:**
- Companion capsules → [doc-spec capsule](tropo-doc-spec.capsule.md) + [test-spec capsule](tropo-test-spec.capsule.md)
- Upstream brief → [design-brief capsule (de5181b0)](tropo-design-brief.capsule.md) — briefs explore; specs commit; specs `references_cycle_brief:` upstream
- Retrospective sibling → [design-spec capsule (de5160c0)](tropo-design-spec.capsule.md) — when capturing architectural-record post-hoc rather than committing-to-build forward
- Heavier sibling → [arch-spec capsule (a7f2e9c4)](tropo-arch-spec.capsule.md) — when full formal-contract rigor needed
- Pipeline engine substrate → [pipeline capsule](tropo-pipeline.capsule.md) + [pipeline-run capsule](tropo-pipeline-run.capsule.md)
- Strategic-frame parent → [Captain's Briefing v3.0 (a5f4b26b)](../../vault/files/a5f4b26b.md) §Three-Pipeline Substrate-Enforcement
- Architectural design-brief → [Three-Pipeline Substrate-Enforcement Architecture (c3dc9f00)](../../vault/files/c3dc9f00.md) §1 dev-spec.capsule

---

## Why `dev-spec` (not `design-spec`)

The activation-input concept needs a slot name that doesn't collide with the locked `design-spec.capsule v2.1` (UID `de5160c0`) which captures a different concept (retrospective architectural-record vs forward-looking activation-commitment). The lexically symmetric trio — `dev-spec` / `doc-spec` / `test-spec` — also reads as one architectural pattern (each *-spec is the activation-input for its corresponding pipeline), which sharpens the Three-Pipeline Substrate-Enforcement thesis. Mike-A80 framing 2026-05-23: *"It's like an ignition key that fits."*

Original c3dc9f00 v0.2 §1 named the slot `design-spec` (Mike-A79 walk 2026-05-22). Argus A80 caught the collision at boot per investigate-before-designing discipline (Tier 3 Rule 1) + surfaced as substrate-coherence finding; Mike-A80 walk 2026-05-23 ratified the rename. Cascade through c3dc9f00 v0.2 → v0.3 + Captain's Briefing v3.0 amend_history + roadmap v3 same-batch per stm-a79-004 multi-doc amendment cascade doctrine.

---

## §Template (v1.8 — companion scaffold)

The single mint and verifier scaffold is the visible companion
[dev-spec.template.md](templates/dev-spec.template.md), hash-bound in this
capsule's frontmatter. It births at `status: draft`, explains the dev-pipeline
root, requires an explicit `change_class` choice, and authors v1.8 acceptance
criteria as stable-ID objects with standalone verify blocks. Its seven required
headings and four deletable optional headings are the body contract described
above. Test-spec pairing uses the stable AC ID for v1.8 criteria and the
historical 1-based integer only for legacy pre-v1.8 criteria.

## Changelog

| Version | Date | Change | Author |
|---------|------|--------|--------|
| 1.12 | 2026-09-19 | **The instrument rule's first half (Mike, 2026-09-19 01:59Z, "1. yes"; grooming session `f015e35e2be7` v1.20).** Rule 5: every `verify.command` is run once before the lock; a command testing what the spec builds gets its form verified instead, and `evidence` carries the declared marker `delivered by this spec; form verified, run at build`, which the lock-time verifiability check reads. No exemption at close. WARN, criteria authored at v1.12+. Measured basis: 10 of 13 dead commands on `f015053eb8c7`, found after its lock. Also cured the v1.11 bump's drift: H1, footer, at-a-glance rule 5 and the 1.11 row below. | argus-a186 |
| 1.11 | 2026-09-19 | **The instrument rule's second half (same ruling; task `f01508e57009`).** Rule 5: `evidence` must name the other state that produces the same output, and the criterion must demonstrate it. WARN, criteria authored at v1.11+. *(Row added 2026-09-19 by argus-a186. The v1.11 bump changed the version field, `modified_by` and Rule 5 but wrote no row, and left the H1 and footer at v1.10. Recorded here rather than backdated.)* | argus-a184 |
| 1.10 | 2026-08-29 | **The Seam Rule (f5790777, Mike-locked; activation 035a6437).** NEW Rule 10: a dev-spec targeting a shared lifecycle surface must carry one acceptance criterion running the whole chain end-to-end on a throwaway. NEW optional AC field `composed_path`. NEW Validation Check 12 (`check_dev_spec_composed_path_ac`), WARN against a seeded 16-UID allowlist — seeded because the sibling precedent derives ERROR from an empty one and would have broken the validator against 59 specs on day one. The surface set is declared ONCE in Rule 10 and parsed from there by the check. Answers the v1.93 seam diagnosis (bcce1bb4). Additive; no enum, lifecycle, template, or heading change. Also cured six drift defects left by the under-applied v1.9 bump: H1, footer, the missing 1.9 row, changelog ordering, Rule 8's unlisted check (now 11), and the at-a-glance summary listing 7 of 9 rules. | argus-a163 |
| 1.9 | 2026-08-16 | Added the OPTIONAL `lifecycle_pairing` declaration (core.capsule v2.1) so this type's terminal-status and archived-state law is machine-readable. Purely additive; no enum, alias, state-machine, transition, rollup, template, or validation change; `template_enforced_from_version` held at 1.8 per Argus A150's ruling. Mint registry regenerated in the same commit. *(Row added retroactively 2026-08-29 under f5790777 — the v1.9 bump changed frontmatter only and never wrote this row; recorded here rather than backdated silently.)* | talos-t44 |
| 1.8 | 2026-08-03 | Aligned schema and verifier prose to the parent-authored companion: routing metadata optional; stable-ID acceptance objects with standalone verification; dual legacy/new test pairing; seven required and four optional body sections; lifecycle unchanged. No bulk migration of legacy criteria. | argus-a144 |
| 1.7 | 2026-08-03 | Mike-approved typed-mint pilot: moved the single scaffold to a visible hash-bound companion and resolved lifecycle vocabulary to `status: draft → locked → done` plus `state: active → archived`. No bulk instance migration. | argus-a144 |
| 1.6 | 2026-07-17 | Added the generic dev-spec §Template mint scaffold under [Template-Leg Contract](../files/b933eafb.md); no schema/lifecycle/pairing/validator change. | argus-a133 |
| 1.5 | 2026-07-17 | Defined the shared spec-family substrate-ref union and exact identity matching used by dev/test pairing: UID, canonical safe path, or exact opaque planned identifier. | argus-a133 |
| 1.4 | 2026-07-07 | **Coupling runnable-lock (ADR-052 `ee0e35ad`, event 00005883 Item 2).** NEW optional `dev_spec_activation_uid` field (purely additive discoverability; not read by the validator check). Rule 9 REFINED (not replaced) to name the lock-time coupling tool (`vault/tools/tropo-lock-dev-spec.py`) as the PRIMARY correct-by-construction mechanism — locking a dev-spec through it atomically opens (or reuses) its correlated activation as one indivisible act; `check_dev_spec_activation_coupling` stays the always-on BACKSTOP, unmodified. Validation Check 10 unchanged. Gauntlet-proven in `test_systemic_feed_pipeline_v184.py`. | talos-t25 |
| 1.3 | 2026-07-07 | **Pipeline-Activation Coupling Gate (8f15f08d).** NEW optional `build_status` field (enum, terminal set `{mike-signed-accepted}`). NEW Rule 9 + Validation Check 10: a locked/terminal-build-status dev-spec must have a correlated `type:activation` entry (any status). WARN at v1.3 against a named `{92093c81, 8e551957}` grandfather allowlist; ERROR-ratchet keyed on whole-vault cleanliness for this violation class (see `v1_3_amendment_note` for the verify-before-designing finding that widened the ratchet bar beyond 8f15f08d's own AC-6 premise). Committed substrate of dev-spec 8f15f08d (`assigned_to: talos`); Argus specs, Talos builds (this amendment + the validator check), Argus verifies two-sided per session lane. | talos-t25 |
| 1.2 | 2026-06-07 | Added independent doc/test cascade-disposition attestations for terminal cycles that legitimately do not fire a pipeline leg. | talos-t13 |
| 1.1 | 2026-05-28 | Formalized `acceptance_criteria` as a list and paired every criterion by 1-based index to test-spec behavior coverage. | argus-a87 |
| 1.0 | 2026-05-23 | Initial version locked. Forward-looking activation-input commitment capsule for dev-pipeline cycles. Anti-fuzzy-framing gate on `committed_substrate`. Three-pipeline coupling enforcement at engine close-time (Rule 3 + Validation Check 8). Multi-stream cycles = one dev-spec per stream (Rule 4). Legacy v1.10–v1.50 grandfathered (Rule 7). Authored by Argus A80 per c3dc9f00 v0.2 §1 spec + Mike-A80 rename walk 2026-05-23. First of the *-spec family alongside forthcoming doc-spec + test-spec. | argus-a80 |

---

*dev-spec capsule definition | LOCKED v1.12 | the instrument rule (v1.11 name the colliding state, argus-a184; v1.12 run every command once before the lock, argus-a186) under Mike's 2026-09-19 "1. yes" | v1.10 the Seam Rule, Argus A163 under f5790777 | prior locks preserved | First of the *-spec family*
*"The ignition key for dev-pipeline activations. Commit to what gets built before the engine fires."*
