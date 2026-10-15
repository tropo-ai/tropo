---
uid: 38c63381
name: capsule-definition
type: capsule-definition
capsule_kind: meta
title: "capsule-definition — Capsule Definition (the capsule of capsules)"
version: '1.3'
compatible_capsule_versions: ['1.1', '1.2']
mint_mode: human
mint_template: vault/capsules/templates/capsule-definition.template.md
mint_template_version: '1.0'
mint_template_sha256: d2a1d6c83065b20ba385036359e7c85fc920cbb36ee18925e0117a875af44379
mint_output_home: vault/capsules
mint_basename: capsule
template_enforced_from: '2026-07-13'
template_enforced_from_note: 'ADDED 2026-07-31 per core.capsule v1.9 §Governance Rule 11 (OPTIONAL `template_enforced_from`). Value is the date THIS capsule''s §Template leg was authored, derived from the first commit introducing the ## §Template heading in this file and cross-checked against this capsule''s own changelog/amendment note. Declares the mint-time contract''s start so instances predating the scaffold are not judged against it. One-line enforcement-scope metadata; no schema/enum/state-machine/template change, so no version bump (the extraction_scope sweep precedent).'
v1_1_amendment_note: "v1.0 → v1.1. Adds the OPTIONAL `instance_verifier_severity:` block — the declared grade for each check in the generic instance-verifier tier this capsule already defines (§The Three Legs, leg 3). Purely additive: no schema, enum, state machine, required section, or existing check changed. Written because the tier's grades were previously hardcoded in tool code with nothing governing them: the live Template + Body Shape check landed section-presence at FAIL, skipping the WARN→ERROR-ratchet the studio uses for every other new check, and there was no capsule declaration to contradict it. Grades now live here once and are read straight from this capsule, per the `enforced_enums` idiom (core.capsule §Governance Rule 8)."
v1_2_amendment_note: "v1.1 -> v1.2 under Mike-locked dev-spec f01569bcd334 (ERM B2, amendment A12; capsule-of-capsules Rule 2): one Governance Rule, the OS-wide privacy rule ERM B1 (f015e652f0dc) promised: a capsule of a type about people or companies has its instances scanned by the shared scan in vault/tools/lib/personal_contact.py through the type's own check family. It is text and an obligation, not a generic engine; its callers are the person, company and interaction check families. Also compatible_capsule_versions ['1.1'] (the f015f273c38c mechanism for an additive minor bump), so a capsule document stamped capsule_version 1.1 still passes check-one's CAPSULE-VERSION. No schema, enum, state machine, required section, template or capsule-document check changed. Sequencing: the Studio-authored types spec (f015219a69e7) amends this capsule at a distinct anchor; whichever lands second takes the next minor and keeps this text and note. Prior modification attribution: {'modified': '2026-09-10', 'modified_by': 'argus-a177'}."
v1_3_amendment_note: "v1.2 → v1.3. Bounded amendment under locked dev-spec f015219a69e7 v0.4 (status locked, locked_by metis, locked_at 2026-10-06), whose Implementation Contract lists exactly eight edits (Governance Rule 2): a Studio authors its own record types under its own prefix (<prefix>-<type>.capsule.md declaring name: <type>, never tropo-) and the Studio's principal locks them, and this capsule becomes the front door that stamps the draft scaffold. The eight edits: (1) the meta row of the Capsule Kinds table (a meta capsule may declare a template; this one does); (2) Rule 1 (locked by the Studio's principal); (3) Rule 4 and check capsule-filename-type-match (both filename forms); (4) the frontmatter table gains name and the optional mint_basename; (5) the mint-refusal sentence, stated once, with the plant cure for a draft only; (6) the §Template scaffold's comments (the principal's lock flips status; the plant test is named with --output-dir), the scaffold now identical to the new companion capsule-definition.template.md; (7) one Intent paragraph; (8) this note, the version bump and the changelog row. The frontmatter also declares the mint binding the registry reads so the front door is human-mintable (mint_mode human, the companion template, its version and sha256, mint_output_home vault/capsules, mint_basename capsule) and name: capsule-definition, which the bound-template loader requires of every bound capsule (lib/template_leg.py _leg_from_binding; all fourteen other human-mintable capsules declare it). The §Template scaffold, byte-identical to the companion, also changes tokens and fields beyond the comment edits of item 6, each forced by a locked criterion or by the template leg's own rule and by nothing else: uid quoted (the form thirteen of the fourteen other companions use); `name: <<MINT:title>>` (AC5's name metadata, and the loader requires name of the capsule it stamps); the optional title token in title and in the heading (AC5, the front door's --title); `created_by_activation_uid: <<MINT:activation_uid>>` (activation_uid is one of the five tokens the template leg requires of every companion); mint_mode: disabled (AC5); `template_enforced_from_version: '0.1'` with a comment line above it (AC6: a Studio capsule that declared no enforcement start had every instance grandfathered by the leg's rule 1, so a record missing a required section passed check-one; found at the landing gate by Orpheus O44's walk and argus-a212, 2026-10-07; the version floor checks every record minted at or above 0.1, same-day ones included). Its other comment edits name the three legs as placeholders (AC5) and say that a Studio type's enums are not enforced and that a lifecycle machine declaration is not supported for a Studio capsule in this release (AC6). No schema, enum, state machine, required section, check grade or instance_verifier_severity changed. Version order: ERM B2 (f01569bcd334) landed first and took 1.2 (its Governance Rule 6, the privacy rule, and compatible_capsule_versions ['1.1']); this amendment is the next free minor, 1.3, rebased onto B2's result at a distinct anchor, and its compatible_capsule_versions is ['1.1', '1.2'] so a capsule document stamped at either earlier version still passes check-one's CAPSULE-VERSION."
status: locked
locked_by: mike-maziarz
locked_at: '2026-07-13'
lock_note: "Mike verbatim 2026-07-13, live in session: 'Lock it and proceed with the plan.' First capsule locked under the closed-registry law it itself defines (b600698e §9 Q1) — the fixed point set."
owner: argus
author: argus-a130
created: '2026-07-13'
created_by: argus-a130
modified: "2026-10-07"
modified_by: "talos-t110"
schema_version: 2
extraction_scope: ship
governed_by: 8dd772a0
instance_verifier_severity:
  sections-present: WARN
  placeholder-survival: FAIL
  stray-mint-token: ERROR
  body-unreadable: FAIL
provenance_note: "Authored per the Mike-walked Type Disposition sheet (5dcbadbd, Table A row 1, verdict GOVERN — 'the registry's own backbone must be first through the gate') inside the S2 activation (0d9f89bc, dev-spec bba40cd7). The type capsule-definition had 65 instances and no governing capsule — the highest-irony row on the sheet. Awaits Mike's lock per the walked closed-registry law (b600698e §9 Q1)."
tags:
  - capsule-definition
  - meta-capsule
  - closed-registry
  - governed-autonomy-s2
s5_uid_rule_sweep_2026_09_05: "Bounded S5 UID guidance amendment under locked spec f0152efa4cd6, implementing Mike's 2026-09-05 ruling to use the uid as minted / per core check 1. By argus-a177, 2026-09-10. Capsule versions, locks, enums, lifecycle declarations, histories and templates preserved. Prior modification attribution: {'modified': '2026-07-31', 'modified_by': 'cursor-agent'}."
---

# capsule-definition — Capsule Definition

*The capsule of capsules: the governance contract every capsule document in `vault/capsules/` must satisfy — including this one (see §Self-Hosting). Sixty-five capsule documents followed this shape by convention; from this capsule's lock forward, the convention is a contract.*

## Intent

Define what a **capsule document** is and must contain, so that: (1) every governed type's contract is itself governed — the closed registry (Governed Autonomy S2, `bba40cd7`) can resolve `type → capsule → legs` deterministically; (2) proposing a **new type** is a governed, mintable gesture with a scaffold, not a blank page; (3) capsule amendments follow one auditable pattern instead of sixty-five drifting habits.

A capsule is a **self-contained unit of work definition**: an agent holding a capsule has everything needed to create, work, and verify instances of its type correctly (Mike's founding intent, restated as the binding requirement).

**Studios are encouraged to author their own types.** A Studio's own type is a capsule document in that Studio's `vault/capsules/`, named with the Studio's own prefix and never `tropo-` (`<prefix>-<type>.capsule.md`, declaring `name: <type>`: Tropo owns the `tropo-` prefix, and an upgrade overwrites it), and **the Studio's principal** locks it (Mike in this Studio); until that lock it is a draft and mints nothing a reader will trust. A locked Studio type stays the Studio's own, and Tropo may adopt one by renaming it to `tropo-<type>`.

## Capsule Kinds (the field that scopes every rule below)

Every capsule declares `capsule_kind:` in frontmatter — the rules bind by kind:

| Kind | What it governs | Mintable instances? | Three-legs rule |
|---|---|---|---|
| `instance-type` | A type agents create records of (`document`, `note`, `task`, `dev-spec`, …) | **Yes** — via `mint file --type <type>` | **BINDS**: schema + template + verifier required for mint to accept the type |
| `meta` | OS structure, not instances (`core`, `kernel`, `events`, `vault`, `node`, this capsule) | No | Schema leg only; template/verifier not applicable. A `meta` capsule **may declare a template**: this capsule does, because it stamps the draft scaffold a new type starts from (`mint file --type capsule-definition`) |
| `convention` | A substrate convention outside `vault/files/` (`playbook-run` → `playbook-runs/`, `activation-log` → sa.* records, `loop-run`) | No (instances live outside the index by design) | Schema leg + the convention's own verification path; no mint template |

*(Un-kinded capsules default to `instance-type` if their type has index records, else `meta` — the migration sweep stamps explicit kinds; the default exists so the rule is total, not so it is relied on.)*

## Required Frontmatter (every capsule document)

| Field | Constraint |
|---|---|
| `uid` | the uid as minted via the ADR-050 chokepoint |
| `type` | `capsule-definition` (literal) |
| `name` | the type string this capsule governs — **required for a Studio capsule**, whose filename is `<prefix>-<type>.capsule.md` and must end `-<name>.capsule.md`; a `tropo-` capsule may declare it, and it must agree with the filename |
| `capsule_kind` | enum per §Capsule Kinds |
| `title` | `"<type-name> — Capsule Definition"` pattern |
| `version` | quoted semver-ish string; bumps on every amendment |
| `status` | enum: `draft` → `locked` (Mike) → `retired` (tombstone-in-place per the how-to precedent; never deleted) |
| `owner` | the accountable agent slug |
| `created` / `created_by` / `modified` / `modified_by` | standard provenance |
| `v<N>_amendment_note` | one per version bump — what changed, under what authority (see §Governance Rules) |
| `mint_basename` | optional — `capsule` makes the mint write `<mint_output_home>/<prefix>-<title-slug>.capsule.md`; absent, the default `<slug>-<uid>.md` is unchanged (this capsule declares it, being the one type whose output name is not the default) |

## Required Body Sections (in canonical order)

1. `## Intent` — what the type is FOR, one or two paragraphs
2. `## Required Frontmatter` — the instance schema (table), including every **enforced enum** with its full value set
3. `## Optional Frontmatter` — table, each field with purpose
4. `## State Machine` — instance lifecycle: states, legal transitions, the legal **birth value** (instance-type kinds)
5. `## Governance Rules` — numbered, binding
6. `## Validation Checks` — what the verifier reads; each check named
7. `## §Template` — **instance-type kinds only**: the mint-stamped scaffold per the Template-Leg Contract (`b933eafb`)
8. `## Inheritance` — what it extends (`core.capsule` ee814120 is the instance-floor root) and what patterns on it
9. `## Changelog` — one row per version, newest first, never edited retroactively

*(`meta` and `convention` kinds may omit 3/4/7 where genuinely inapplicable — omission is a declaration, not an oversight, and the §Intent must say why.)*

## The Three Legs (the closed-registry criterion — S2, walked law b600698e §9 Q1)

An `instance-type` is **governed** — and therefore mintable — when its capsule carries:

1. **Schema** — §Required Frontmatter + §State Machine + enforced enums (what a valid instance IS)
2. **Template** — §Template per the Template-Leg Contract (what mint STAMPS; placeholders consumed by the work)
3. **Verifier** — §Validation Checks readable by the generic instance verifier (`check-one`): placeholder survival, section presence, enum validity, `capsule_version` stamp — plus any type-specific checks, which live HERE, with their type, not bolted onto the global monolith

`mint file --type <T>` resolves T's capsule and **refuses** when the capsule is absent, `status: draft`/`retired`, or missing a required leg — naming the missing piece and the cure: *propose the capsule (mint one from §Template below) → the Studio's principal locks.* For a **draft** the cure includes a plant test, `tropo-mint-id.py --type <type> --author <slug> --output-dir agents/<slug>/.tropo-capsule/workspace/<dir>`, which stamps one instance into scratch and mints nothing real; a **retired** capsule offers no plant cure. The refusal is the registry's closure; there is no separate edict.

## Governance Rules

1. **New types enter by proposal, permanently** (Mike-locked, b600698e §9 Q1): a new type = a new capsule document, minted from this capsule's §Template, reviewed, **locked by the Studio's principal** (Mike in this Studio). No agent — any class, any generation — creates a type by writing `type:` frontmatter alone.
2. **Locked capsules amend only under authority**: an amendment to a `status: locked` capsule requires a Mike-locked dev-spec naming it as committed substrate (precedent: dev-spec capsule v1.2–v1.4; design-brief v3.3). Every amendment = version bump + `v<N>_amendment_note` + changelog row, additive and non-breaking unless the authorizing spec says otherwise.
3. **Retirement is tombstone-in-place** (the how-to precedent, v1.60): `status: retired` + `retired_at/by/via` naming the authority and evidence. The file stays readable; the registry stops resolving it; history is never rewritten.
4. **One capsule per type; one type per capsule.** The capsule's filename must match the type string it governs exactly: a `tropo-` capsule's filename is `tropo-<type>.capsule.md`; a Studio capsule's is `<prefix>-<type>.capsule.md`, declaring `name: <type>` (the prefix is the Studio's own, never `tropo-`) — the publish-pipeline dot/dash mismatch (5dcbadbd Table A row 5) is the defect class this rule ends.
5. **Self-containment is the bar**: a stranger holding only the capsule (plus core.capsule it extends) can create, work, and verify a correct instance cold. If the capsule needs a companion explainer, the capsule is incomplete.
6. **A type about people or companies scans its instances through the one shared privacy rule** (v1.2 amendment under Mike-locked dev-spec f01569bcd334, A12; the OS-wide rule ERM B1, f015e652f0dc, promised). A capsule of a type about people or companies (today `person`, `company` and `interaction`, and any later type, Tropo-adopted or Studio-authored, that declares itself so) must have its instances scanned by the shared scan in `vault/tools/lib/personal_contact.py` (`scan`) through the type's own check family, so the rule is written once and a new people or company type inherits it. This is an obligation on the capsule and its check family, written here as text: a Studio-authored people or company type wires its own family to the shared scan under its own contract. It is not a generic engine: no field, resolver or source-string check claims to prove that an arbitrary type's instances reach the scan; the three adopted types' check families are its callers, and each is tested through tropo-check-one and tropo-validate.

## Validation Checks

1. `capsule-yaml-parses` — frontmatter is valid YAML with all §Required Frontmatter fields (ERROR)
2. `capsule-kind-declared` — `capsule_kind` present and in-enum (WARN until the kind-stamping sweep completes; ERROR-ratchet after)
3. `capsule-sections-present` — required body sections per kind (WARN → ERROR-ratchet, same schedule)
4. `capsule-filename-type-match` — filename type-string == governed type: `tropo-<type>.capsule.md` for a `tropo-` capsule, `<prefix>-<type>.capsule.md` declaring `name: <type>` for a Studio capsule (ERROR; the rule-4 net)
5. `instance-type-has-legs` — `instance-type` + `status: locked` ⇒ all three legs present (**this is the check S2's mint refusal reads**; lands with the S2 build)
6. `capsule-changelog-current` — a changelog row exists for the frontmatter `version` (WARN — the v3.2 missing-row class)

## Generic Instance-Verifier Checks (v1.1 amendment 2026-07-31)

The checks above grade **capsule documents**. This section grades the *other* tier this capsule defines: the **generic instance verifier** (§The Three Legs, leg 3) that runs over every *instance* of any type carrying a §Template leg — `check-one` per-entry, and the validator's Live Template + Body Shape pass in bulk. Type-specific instance checks still live on their own type's capsule; only the four generic-tier checks are graded here, because there is exactly one of each across all types and duplicating the grade per type is how grades drift.

| Check | What it reads | Grade |
|---|---|---|
| `sections-present` | Every fixed-title §Template heading carrying a REQUIRED placeholder survives, by exact title, in an instance **minted from that leg** | `WARN` → ERROR-ratchet once the substrate is cured |
| `placeholder-survival` | No `&lt;!-- REQUIRED: … --&gt;` placeholder survives to verification (escaped here so this capsule does not trip its own check) | `FAIL` (deterministic INCOMPLETE per the Template-Leg Contract `b933eafb`) |
| `stray-mint-token` | No `<<MINT:*>>` token survives in a minted file | `ERROR` (tool defect, not an authoring gap — `b933eafb`) |
| `body-unreadable` | The instance's canonical file reads as UTF-8 | `FAIL` |

The machine-readable `instance_verifier_severity:` block in this capsule's frontmatter carries the same four grades; **the block and this table MUST agree** — the block is what tools read, the table is what a reader is owed. Same contract as `enforced_enums` (core.capsule §Governance Rule 8): the capsule declares, the verifier reads it straight from the capsule, and no tool keeps a private second copy. A check this capsule does not grade is **not** silently defaulted: the verifier withholds its findings and reports the undeclared grade as an ERROR, so the gap is loud and self-curing.

**Why `sections-present` is WARN.** It rides the studio's standing WARN-then-ratchet discipline for any newly-landed check — land advisory, cure the substrate, then ratchet — the same schedule check 2 and check 3 above carry. It also fails softer by nature than its neighbours: a surviving placeholder or a stray mint token is unambiguous evidence of an incomplete or malformed mint, whereas an absent heading may equally mean the instance was never minted from the leg at all. Enforcement scope is bounded by each capsule's `template_enforced_from` (core.capsule §Optional Frontmatter); the ratchet to ERROR is a deliberate, separate amendment once the in-scope population is clean.

## §Template (the scaffold for PROPOSING a new type — the registry's front door)

*Stamped by `mint file --type capsule-definition`; `<<MINT:*>>` tokens only. Completing this scaffold IS drafting a type proposal; Mike's lock makes it law.*

~~~markdown
---
uid: '<<MINT:uid>>'
name: "<<MINT:title>>"   # this type's own name: its records carry it as type:, and this file is named <prefix>-<name>.capsule.md with your Studio's own prefix
type: capsule-definition
capsule_kind: instance-type   # one of: instance-type | meta | convention — see the capsule-of-capsules §Capsule Kinds
title: "<<MINT:title>> — Capsule Definition"
version: '0.1'
# every record minted at or above this capsule version is checked against your template's required sections; raise it when the template's body changes
template_enforced_from_version: '0.1'
status: draft                  # the principal's lock flips this; mint refuses a draft type
mint_mode: disabled            # to plant-test, declare human and the four mint_ binding fields; a draft stays disabled in the registry until the lock
owner: <<MINT:author>>
author: <<MINT:author>>
created: '<<MINT:date>>'
created_by: <<MINT:author>>
created_by_activation_uid: <<MINT:activation_uid>>
modified: '<<MINT:date>>'
modified_by: <<MINT:author>>
schema_version: 2
capsule_version: '<<MINT:capsule_version>>'
governed_by: 8dd772a0
---

# <<MINT:title>> — Capsule Definition

## Intent
<!-- REQUIRED: what this type is FOR and why it earns being a type rather than a field on an existing one (the earn-the-abstraction bar) -->

## Required Frontmatter
<!-- REQUIRED: LEG schema (1 of 3): the instance schema table, every enum with its full value set; a Studio type's enums are documented here and not enforced in this release -->

## Optional Frontmatter
<!-- OPTIONAL: table of optional fields (delete if none) -->

## State Machine
<!-- REQUIRED for instance-type: states, legal transitions, and the single legal BIRTH value, as prose; a lifecycle machine declaration is not supported for a Studio capsule in this release -->

## Governance Rules
<!-- REQUIRED: numbered, binding -->

## Validation Checks
<!-- REQUIRED: LEG verifier (3 of 3): what the verifier reads for this type, as named checks; the generic instance verifier reads the template leg, and type-specific checks live here -->

## §Template
<!-- REQUIRED for instance-type: LEG template (2 of 3): the mint-stamped instance scaffold per the Template-Leg Contract (b933eafb), frontmatter defaults valid-by-construction plus a body skeleton with consumable placeholders, saved as a companion under vault/capsules/templates and bound by the four mint_ fields. Plant-test before the lock: tropo-mint-id.py --type <type> --author <slug> --output-dir agents/<slug>/.tropo-capsule/workspace/<dir> stamps one instance into scratch, and tropo-check-one passes it with zero edits beyond placeholder consumption -->

## Inheritance
<!-- REQUIRED: extends core.capsule (ee814120); name any pattern_exemplar -->

## Changelog
| Version | Date | Change | Author |
|---------|------|--------|--------|
| 0.1 | <<MINT:date>> | Initial proposal. | <<MINT:author>> |
~~~

**Leg rules:** `status: draft` is the only legal birth value — a proposed type is refusable-by-construction until Mike locks it; the §Intent placeholder demands the earn-the-abstraction justification up front (the counterforce to type sprawl, structural).

## Inheritance

Extends nothing — this is the root of the capsule layer. `core.capsule` (ee814120) remains the root of the **instance** layer (the frontmatter floor every instance inherits); the two roots are complementary, not nested: core governs records, this governs the documents that govern records.

## Self-Hosting

This capsule is `type: capsule-definition` — it governs its own type and must satisfy its own contract. Verified at authoring: all required fields present, all required-for-`meta` sections present, filename matches governed type, changelog current. Every future amendment to this capsule re-runs that self-check; the capsule of capsules passing its own gate is the registry's fixed point.

## Changelog

| Version | Date | Change | Author |
|---------|------|--------|--------|
| 1.3 | 2026-10-07 | **Studio-authored record types** (dev-spec `f015219a69e7` v0.4, locked 2026-10-06; Governance Rule 2). A Studio authors its own types under its own prefix (`<prefix>-<type>.capsule.md` declaring `name: <type>`, never `tropo-`), locked by the Studio's principal. Eight bounded edits: the `meta` row may declare a template (this capsule does); Rule 1 (the Studio's principal locks); Rule 4 and check `capsule-filename-type-match` (both filename forms); the frontmatter table gains `name` and the optional `mint_basename`; the mint-refusal sentence stated once with the plant cure for a draft only; the §Template scaffold's comments (the principal's lock flips status; the plant test is named with `--output-dir`), now identical to the new companion `capsule-definition.template.md`; one Intent paragraph. Declares the mint binding so the front door is human-mintable (`mint_mode: human`, the companion template and its sha256, `mint_output_home: vault/capsules`, `mint_basename: capsule`) with `name: capsule-definition`. The scaffold's tokens and fields also change (quoted `uid`, `name`, the `title` token in `title` and the heading, `created_by_activation_uid`, `mint_mode: disabled`, `template_enforced_from_version: '0.1'` so a Studio type's records are checked against its template from the first mint, AC6), each forced by AC5 or by the template leg's exact token set, as the `v1_3_amendment_note` traces edit by edit (traced at the gate, 2026-10-07, `talos-t110`). No schema, enum, state machine, required section, check grade or `instance_verifier_severity` changed. | talos-t109 |
| 1.2 | 2026-10-06 | **The OS-wide privacy rule for types about people or companies** (Governance Rule 6), under Mike-locked dev-spec f01569bcd334 (ERM B2, A12): such a type's instances are scanned by the shared `vault/tools/lib/personal_contact.py` scan through the type's own check family; text and an obligation, not an engine. `compatible_capsule_versions: ['1.1']` so capsule documents stamped 1.1 stay current (f015f273c38c). See v1_2_amendment_note. | argus-a209 |
| 1.1 | 2026-07-31 | **Generic instance-verifier grades declared.** Adds the optional `instance_verifier_severity:` frontmatter block + the §Generic Instance-Verifier Checks section that mirrors it in prose. Grades the four generic-tier checks this capsule already defines in §The Three Legs leg 3 (`sections-present` WARN→ratchet, `placeholder-survival` FAIL, `stray-mint-token` ERROR, `body-unreadable` FAIL). Purely additive — no schema, enum, state machine, required section, or capsule-document check changed. Closes the gap that let the Live Template + Body Shape check land `sections-present` at FAIL against no governing declaration. | cursor-agent |
| 1.0 | 2026-07-13 | Initial authoring per the Mike-walked GOVERN verdict (5dcbadbd row 1) inside the S2 activation (0d9f89bc). Defines capsule kinds (instance-type / meta / convention), the required capsule shape, the three-legs closed-registry criterion, the amendment/retirement law, six validation checks, and the new-type proposal §Template — the registry's front door. Status draft; awaits Mike's lock per the walked closed-registry law. | argus-a130 |

---

*capsule-definition capsule | v1.0 DRAFT — awaiting Mike's lock | UID 38c63381 | Governed Autonomy S2 (bba40cd7)*
*"The registry's backbone goes through the gate first. The capsule of capsules passing its own gate is the fixed point."*
