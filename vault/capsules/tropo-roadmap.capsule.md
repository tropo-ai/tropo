---
uid: f0152eaf5662
name: roadmap
type: capsule-definition
capsule_kind: instance-type
title: "roadmap — Capsule Definition"
extends: core
version: '1.0'
status: locked
locked_by: argus
locked_at: '2026-09-10'
lock_note: "Argus A177 ratified under Mike’s explicit session authority to proceed, implementing locked R1 dev-spec f015bc9a82a5. This records delegated authority, not a fabricated separate human gesture."
owner: argus
author: argus-a177
created: '2026-09-10'
created_by: argus-a177
modified: '2026-09-10'
modified_by: argus-a177
schema_version: 2
extraction_scope: ship
governed_by: 8dd772a0
v1_0_amendment_note: 'Initial v1.0 contract by Argus A177, 2026-09-10, implementing dev-spec f015bc9a82a5 and the roadmap rulings in brief f01517ca848c. Mike delegated proceed authority in-session; Argus ratified the tested contract in the active development run. No new verbatim human lock is asserted.'
refs:
  - f015bc9a82a5
  - f01517ca848c
  - ee814120
  - 38c63381
mint_mode: human
mint_template: vault/capsules/templates/roadmap.template.md
mint_template_version: '1.0'
mint_template_sha256: 8f070196ebd78846ed00e7caa96e5f48c102aef68f24cd12a9f0f866a08c967a
mint_output_home: vault/files
template_enforced_from: '2026-09-10'
template_enforced_from_version: '1.0'
enforced_enums:
  status: [active]
  state: [active, archived]
meta_status_rollup:
  standing: [active]
roadmap_validation:
  planning_value_drift: WARN
  placement_drift: WARN
  ratchet: false
---

# roadmap — Capsule Definition

## Intent

A roadmap is a Studio's living release horizon and ordered placements of work. It makes a reversible planning judgment visible before that work needs a design brief, development specification, or release plan. Empty releases, an empty roadmap, and a Studio with no roadmap are all useful, valid states.

This record earns a type because neither a label on individual work nor a release plan can hold an ordered horizon with visible empty releases and current placements. The generated release board derives its planning data from the roadmap and reads each placed record's title, type, status, and owner live. The [R1 development contract](../files/roadmap-work-model-living-placements-release-board-and-f015bc9a82a5.md) implements the approved [work-model brief](../files/the-roadmap-type-and-the-release-board-rendered-from-it-the-f01517ca848c.md).

## Required Frontmatter

The [core capsule](tropo-core.capsule.md) is inherited without a field specialization. The complete birth contract is:

| Field | Type | Constraint |
|---|---|---|
| `uid` | string | The UID as minted through the canonical chokepoint; unique and immutable, per core Check 1. |
| `type` | string | Literal `roadmap`. |
| `title` | string | Nonempty human-readable title, at most 100 characters and without control characters, per core. The shared native minter must require it before any UID is minted or file written. |
| `owner` | string | Existing accountable agent or human identifier, at most 30 characters, per core. The person or agent who grooms this map; carries no placement-approval role. |
| `status` | enum | `status:` ∈ {active}. Birth value `active`; no transitions. |
| `state` | enum | `state:` ∈ {active, archived}. Birth value `active`; archive or restore through this field. |
| `releases` | ordered list of objects | Required, empty list legal. Horizon entries follow the table below. |
| `rows` | ordered list of objects | Required, empty list legal. Placement rows follow the table below. |
| `created` / `modified` | ISO date | Core provenance: creation immutable; modification date not earlier than creation. |
| `created_by` / `modified_by` | identifier | Standard author provenance; grooming updates modification provenance without adding placement stamps. |
| `created_by_activation_uid` | UID or null | Standard mint provenance; null is legal. Grooming requires no activation. |
| `schema_version` | integer | `2`. |
| `capsule_version` | string | Version of this capsule used at mint; initially `'1.0'`. |
| `governed_by` | UID | Standard core governance anchor, `8dd772a0`, as used by the companion template. It is not an organizational parent. |

### Horizon entries

| Field | Type | Constraint |
|---|---|---|
| `version` | string | Required. Normalized numeric release, the special value `later`, or preserved nonnumeric spelling with an advisory warning. |
| `theme` | string | Optional release theme. An explicitly declared empty release remains visible. |
| `auto_added` | boolean | Optional; `true` identifies an entry appended by a placement gesture. Absence means explicitly declared. Only unthemed auto-added entries may disappear automatically when emptied. |

### Placement rows

| Field | Type | Constraint |
|---|---|---|
| `record` | UID | Required. Resolves the placed work record; never copy its title, status, or type into the row. Eligible work types are `task`, `design-brief`, `dev-spec`, `design-spec`, and `test-spec`. A missing record is reported at WARN. |
| `release` | string | Required. A normalized horizon version. A gesture naming a new release appends that horizon entry. A manually drifted row outside the horizon is reported at WARN. |
| `tier` | enum | Required; `core` or `extended`. The gesture supplies `core` when omitted. Core is the release floor; extended is cut-eligible. This is the row's sole judgment field. |
| `builder` | string | Optional free text; no roster lookup. When absent the board uses the record's live assignment or owner. |
| `size` | enum | Optional; `S`, `M`, or `L`. Input `small`, `medium`, and `large` normalizes to these values. S means a day or less, M two to four days, L a week or more; an estimate is never a placement prerequisite. |
| `note` | string | Optional one-line explanation of why the work earns this slot. |

## Optional Frontmatter

| Field | Purpose |
|---|---|
| `description` | Board subtitle, at most 120 characters. |
| `member_of` | Actual organizational parent UIDs, per core. The companion starts at the Studio inbox; a more specific parent may replace it. Subsystem hubs never belong here. |
| `subsystem_hub` | Core subsystem membership when useful; separate from `member_of`. |
| `author`, `refs`, `tags`, and other core optional fields | Standard attribution, relations, and discovery; none becomes a placement prerequisite. |

No score, approval, `placed_by`, `placed_at`, placement history, or expected-spawn field is introduced. A second row judgment field requires a ruling; adding estimates or descriptive prose does not create one.

## State Machine

Legal birth is `status: active, state: active`. `status` has exactly one value and no transition or lock. `locked`, `done`, and `cancelled` are not roadmap statuses. Archiving an old roadmap changes `state` to `archived`; restoring it changes `state` to `active`, with status remaining active. No lifecycle-machine declaration or new lifecycle gate is needed.

`meta_status_rollup.standing` maps `active` to the existing standing bucket. A living roadmap is standing structure, not permanently unfinished work. The undispositioned-backlog age check must exempt this type; a quiet roadmap never becomes a stale-work warning merely because time passed. Keeping core's required status avoids creating a new core-field specialization.

## Governance Rules

1. **One living roadmap is a convention, not a write gate.** Active selection is `type: roadmap AND state: active`. No active map is normal and quiet. Multiple active maps warn; readers select the newest actual source modification time, breaking ties by canonical relative path, and name the other sources with the cure `state: archived`. An unreadable map is reported, never silently replaced with an empty map.
2. **Placement is reversible judgment.** Add, move, edit, and remove require no approval, lock, receipt, bus event, activation, pipeline run, record-status change, or placement history. This applies to the gesture, not to the existing mint integrity checks. A newly placed idea need not traverse every later work stage.
3. **Order belongs to the source.** A new row appends. Re-adding an existing row updates it in place without duplication. Move and set preserve that row's position; remove closes the gap without reordering other rows. Declared horizon order is preserved even when the board groups normalized numeric releases numerically, unknown buckets in declaration order after those, and `later` last.
4. **Normalize once, preserve intent.** Trim outer whitespace. On parseable numeric input, remove one leading `v` or `V` and pad one or two numeric components to three. Casefold `later`. Preserve unknown nonnumeric spelling after outer trim, with one explanatory warning when entered. The same shared reader serves grooming, rendering, and status. No consumer keeps a private work-type population or normalization rule.
5. **Empty horizons tell the truth.** Keep manually declared empty entries. Automatically prune only unthemed entries explicitly marked `auto_added: true` when their last row leaves. An explicit drop of an occupied release lists its rows and returns without mutation. A roadmap with no rows is valid.
6. **Rows are planning truth; source records are work truth.** A row's record UID drives live joins. `target_release` on an editable work record is a planning label, not membership, approval, or status. Placement gestures update eligible editable labels and the map atomically. They preserve unrelated text, comments, body, and status. Their transaction failure restores all changed sources and derived indexes together; a post-commit rendering failure reports itself without undoing the placement.
7. **Protected work stays intact.** Any dev-spec at `locked` or `done`, and every record referenced by any current or archived release plan's `dev_spec_uids`, keeps its bytes through placement, move, or removal. Terminal work is never relabelled as open. Its row may move or disappear; a differing protected label is explained as intentional divergence, not a failed writer. A closed placed record remains visible with its truthful outcome; cancelled work is not built work.
8. **Body prose is light.** `## The road` is required: one paragraph about where the Studio is and what its next releases are for. `## Slots`, `## Not on the road, and why`, and `## Grooming log` are optional. Grooming-log prose is never required, validated, or read by a tool. Making it compulsory would create a receipt, which this type forbids. Ordinary structural scans still apply to the file as a whole.
9. **Planning drift is advisory permanently.** The four placement checks below and unknown roadmap status, tier, or size values WARN, with no WARN-to-ERROR ratchet. The capsule's `roadmap_validation` block is a narrowly scoped declaration for roadmap readers: `planning_value_drift` covers those values and release spelling; `placement_drift` covers the four named placement checks; `ratchet: false` binds both. Consumers must honor it even when their generic enum path ordinarily ratchets. It is not a generic severity framework or permission to weaken other types.
10. **Structural integrity remains.** Invalid YAML, malformed record UIDs, unresolved mint tokens, invalid capsule/template/registry bindings, and the existing core structural checks retain their established failures. Required field presence and valid core `state` are not silently waived. Roadmap planning advice must never permit a corrupt-file write. The generic body verifier still reads required headings and unconsumed authoring placeholders; its grades remain declared by the capsule of capsules.
11. **Drift is visible without a nag.** Separately report open labelled work outside the horizon; open labelled work without a row even when its label is on the horizon; editable rows with a missing or disagreeing label; and intentional protected-label divergence. Closed off-road records and unlabelled, unplaced backlog are not drift warnings. No map or zero drift is quiet. Studio status may show its summary and cure only in Studio-wide work and nightly paths, without per-agent notices, events, durable placement logs, or changed exit status.

## Validation Checks

| Check | What it reads | Grade |
|---|---|---|
| `roadmap-core-floor` | Core schema, UID/YAML integrity, required fields, provenance, core state, and valid capsule binding. | Existing core grades; no roadmap waiver. |
| `roadmap-native-title` | Shared native mint rejects absent, blank, or invalid title before UID allocation and source/derived writes. Automatic birth uses the existing Studio name plus “roadmap” and an existing invoking/founder identity. | Existing native mint refusal. |
| `roadmap-template-binding` | Companion path, version, exact SHA-256, allowed tokens, output home, and generated registry match. | Existing binding failure. |
| `roadmap-body-shape` | Exact `The road` heading for version 1.0 onward, including records born on 2026-09-10. Optional headings may be removed. Required authoring markers are consumed. | Generic instance-verifier grades from the [capsule of capsules](tropo-capsule-definition.capsule.md). |
| `multiple-active-roadmaps` | More than one active roadmap source; warning names the selected source and archive cure for the others. Zero is legal. | WARN, no ratchet. |
| `missing-referenced-record` | A row's well-formed record UID cannot resolve to live source through current/archive resolution. | WARN, no ratchet. |
| `row-outside-horizon` | Normalized row release has no matching normalized declared horizon entry. | WARN, no ratchet. |
| `invalid-release-number` | Horizon release cannot normalize as a numeric release or `later`; preserve its text and declaration order. | WARN, no ratchet. |
| `roadmap-planning-values` | Unknown roadmap status or row tier/size; release planning-value drift. The enum declaration and schema tables remain the canonical vocabulary. | WARN, no ratchet, including generic enum consumers. |
| `roadmap-label-drift` | Open outside-horizon labels, labelled unplaced work, editable row/label mismatch, and protected divergence reported as distinct observations. | Advisory; never a gate or placement receipt. |
| `roadmap-standing` | Active maps roll up to standing and are outside undispositioned-backlog age checking. | No stale-backlog finding. |

The declaration is a contract for the R1 readers, not evidence that those readers are already implemented. Acceptance requires exercising actual native mint, generic enum and body checks, grooming, render, and status paths named by the [R1 development contract](../files/roadmap-work-model-living-placements-release-board-and-f015bc9a82a5.md). Malformed structure and broken bindings must still fail in those same paths.

## §Template

The sole mint scaffold is the [roadmap companion template](templates/roadmap.template.md), bound by `mint_template`, `mint_template_version`, and `mint_template_sha256` above. Do not embed a second copy here. Register the capsule and companion together in the [generated mint registry](mint-registry.json) at production landing.

The companion carries exactly the five mandatory token names `uid`, `date`, `author`, `capsule_version`, and `activation_uid`, plus the legal title token, using the actual `<<MINT:lowercase_name>>` grammar. It stamps a named active roadmap, active state, empty `releases` and `rows`, standard provenance, core governance, and the Studio inbox as its initial actual parent. The title token does not itself enforce the native title guard.

`template_enforced_from: '2026-09-10'` plus `template_enforced_from_version: '1.0'` makes the required heading contract apply to new version-1.0 records on the authoring day. The current version-aware reader grandfathers parseable older versions; its date fallback remains unchanged for missing/unparseable version stamps. The `The road` REQUIRED marker is consumed by authoring before verification. An automatic first placement supplies a meaningful paragraph before the first canonical save. Optional sections may be removed freely; neither empty list needs a fabricated placement.

## Inheritance

Extends the [core capsule](tropo-core.capsule.md), the universal instance floor, without adding a core-field specialization. This capsule follows the [capsule-definition contract](tropo-capsule-definition.capsule.md) for its schema, companion template, verifier declarations, and change history. Roadmaps do not inherit the [release-plan capsule](tropo-release-plan.capsule.md): planning a release neither locks its work nor ignites its delivery machinery.

## Changelog

| Version | Date | Change | Author |
|---|---|---|---|
| 1.0 | 2026-09-10 | Initial contract: standing roadmap, ordered horizon and rows, reversible grooming, advisory planning checks with preserved structural floor, required The road body, and one bound companion template. Implements the R1 development contract under Mike's delegated proceed authority; Argus A177 ratified the contract in the active development run. | argus-a177 |
