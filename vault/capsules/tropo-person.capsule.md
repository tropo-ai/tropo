---
uid: '91c88f58ba2d'
type: capsule-definition
capsule_kind: instance-type
name: person
extends: entity
title: "person - Capsule Definition"
version: '1.1'
supersedes_version: '1.0'
compatible_capsule_versions: ['0.1', '1.0']
status: locked
locked_by: mike-maziarz
locked_at: '2026-10-09'
v1_0_locked_at: '2026-10-07'
lock_note: "Mike verbatim, 2026-10-09, in Argus A215's session, answering one walked question ('Do you approve amending the person and company rules (1.0 → 1.1) so a confirmed fact keeps its original source and cites your words beside it?'): 'yes'. Recorded as evt_b51c083be28ac6fe_00002891; the question, what he was told it sets in motion and the bytes it is bound to are on decision record f0152d3afe1e."
v1_0_lock_note: "Mike verbatim, 2026-10-07, in Argus A211's session, answering A210's decision board item 2 (capsule locks for ERM B1, then B2): 'lock when you bring landing'. Argus read it back to him as his word given then for each landing, to be reported when done, and Mike answered 'okay, proceed'. Locked at B1's landing under the Mike-locked dev-spec f015e652f0dc (AC9), per Rule 1 of the capsule-of-capsules; the mint registry is regenerated in the same commit."
mindbridge_0_1_lock: "MindBridge's lock of 0.1, kept as provenance: locked_by mike-maziarz, locked_at 2026-10-03. Its lock_note, verbatim: Mike verbatim, 2026-10-03, in session: 'no, proceed', in reply to Cosmo's message that offered this capsule for reading before locking. Cosmo's reading: lock it and carry on. That reading is Cosmo's, not Mike's. If it is wrong, set status back to draft and regenerate the mint registry; nothing is converted until the lock, and the conversion is one git revert."
v1_0_amendment_note: "0.1 -> 1.0: adopted into argo-os ship scope under Mike-locked dev-spec f015e652f0dc (locked 2026-10-04), contract #2 of v1.103. Three amendments, additive at ERROR grade: A, check 10 is structural, with a defined scan surface and two tiers (ERROR for an unambiguous phone shape in at least five national formats, or an email outside identifiers.email_work; WARN for a bare 7-15 digit run), its rule in vault/tools/lib/personal_contact.py; B, identifiers takes any key, each sourced in identifier_sources (source, issuer, as_of), a missing sibling an ERROR except for the two 0.1 keys, which WARN until the named ratchet; C, optional Truth Levels flags (contested, superseded, retracted) on fact, affiliation and owner items. Also: the in-place conversion sentence rewritten to route 2 (core Rule 4); the stale lock line corrected; extraction_scope ship; the 14 checks given OS callers (vault/tools/lib/person_checks.py, run by tropo-validate's person records section and tropo-check-one); compatible_capsule_versions ['0.1'] so a 0.1 record passes check-one's CAPSULE-VERSION and is still checked for its sections (f015f273c38c). Every 0.1 record stays valid at ERROR grade. Template 1.0 -> 1.1: the identifiers comment and an identifier_sources line; tokens unchanged."
v1_1_amendment_note: "1.0 -> 1.1: one amendment, additive, decision record f0152d3afe1e (Argus A214, Metis G153 concurring, 2026-10-09). An item at level confirmed may keep the source it was first drawn from and cite the record of the principal's words as confirmed_source, with confirmed_by, confirmed_on and level_note, the fields the interaction capsule already carries. Rule 3 and check 8 read confirmed_source when its key is present, otherwise source; a broken explicit confirmation warns and never falls back to the original source, so a record confirmed under 1.0 (the principal's words as its source) is valid unchanged and nothing is migrated. Reason: ERM B4's confirm (dev-spec f0151e47e6f6 AC8) keeps the original evidence and adds the confirmation; under 1.0 check 8 warned on every such fact."
mint_mode: human
mint_template: vault/capsules/templates/person.template.md
mint_template_version: '1.1'
mint_template_sha256: 36aa63e1c3c5872eb2bf84d4e3fda10850f30818ff88849d2d9f7863f260d3e4
mint_output_home: vault/files
template_enforced_from: '2026-10-03'
owner: argus
author: cosmo-c23
created: '2026-10-03'
created_by: cosmo-c23
modified: '2026-10-04'
modified_by: talos-t105
schema_version: 2
capsule_version: '1.1'
governed_by: 8dd772a0
extraction_scope: ship
provenance_note: "Proposed by Cosmo C23 for the MindBridge Studio, the first real Studio after argo-os, with Mike's go on 2026-10-03 ('we can design the person capsule'). Built from the ERM pilot (design brief 91c8b928fb65, a MindBridge record): 18 party records, 26 interactions, 28 acceptance cases, a privacy audit. Mike chose entity as the target family on 2026-10-03 ('i agree on 2'); person is a subtype that extends entity, as agent and vault-entity do. Locked at 0.1 by Mike in MindBridge on 2026-10-03 (see mindbridge_0_1_lock). Adopted by argo-os at 1.0 under f015e652f0dc (see v1_0_amendment_note); the argo-os lock is Mike's (see lock_pending)."
---

# person - Capsule Definition v1.1 (locked by Mike, 2026-10-09; 1.0 locked 2026-10-07)

**Relations**

| Relation | Target |
|---|---|
| Governed by | [capsule-definition (38c63381)](tropo-capsule-definition.capsule.md) |
| Extends | [entity (1e9c3f7a)](tropo-entity.capsule.md) |
| Formalizes | the ERM design brief, `91c8b928fb65` (decisions D1, D4, D5, D6, D9, D12): an external reference, a record in the MindBridge Studio and not in this one |
| Adopted by | ERM B1, dev-spec `f015e652f0dc` (1.0 in ship scope, amendments A to C) |
| Companion | [person.template.md](templates/person.template.md), hash-bound above |

*A person record says who someone is, how sure we are of each thing we say about them, and how to tell them apart from someone with a similar name. It holds no contact details and no events: what happened between people is a separate record, and a briefing is rendered on request and never stored.*

---

## Intent

Name the people a Studio's work depends on, so that a question about a person is answered from a record that says how current and how sure each line is.

**Why this earns being a type and not a field on a note.** A person is the one kind of record whose meaning depends on three things a plain note cannot enforce. First, identity: whether two mentions are the same person is decided by names, aliases, identity keys and a "not to be confused with" list, and a matcher can only rely on a fixed shape. Second, certainty: every statement carries a level (confirmed, sourced or unverified) and a source, and that is checkable only when each statement is a structured item. Third, privacy: a rule that no personal phone number or email is ever stored needs a verifier that knows where such things could appear. The ERM pilot ran 18 such records as ordinary notes with extra fields. It passed 28 acceptance cases, but only a helper script and a hand-run audit checked the shape, and a mistyped field name was silent.

**What it is not.** A Studio user who acts, signs or attests is a `principal`; a person who is also a principal links to that record with `principal_uid`. An agent is an `agent`. A company is the sibling type `company` (not yet proposed). A meeting, email or introduction is an *interaction*, which is its own record, so that dated facts live on the thing that happened.

**Why a subtype that extends `entity`.** Mike chose `entity` as the family. The existing subtype capsules (`agent`, `vault-entity`) are their own types that extend `entity`, and the mint tool resolves a type to one capsule. `person` follows that precedent, so it is mintable today. When `entity` becomes mintable, a person record is re-minted as the new type, the old record superseded and every reference re-pointed; a record never changes `type:` in place (core Rule 4).

## Required Frontmatter

In addition to `entity` and `core`.

| Field | Constraint |
|---|---|
| `uid` | the uid as minted via the ADR-050 chokepoint (`tropo-mint-id.py`); never a hand-coded length |
| `type` | `person` (literal) |
| `title` | the person's name, identical to `name`; ≤ 100 characters |
| `name` | the canonical name as the person writes it; ≤ 100 characters |
| `status` | enum: `proposed` / `active` / `archived` |
| `state` | enum: `active` / `archived`; `archived` exactly when `status: archived` |
| `principal` | the record's own `uid` (an atomic entity signs for itself; entity Rule 2) |
| `aliases` | array of strings; may be empty |
| `not_to_be_confused_with` | array of strings (names of different people); may be empty |
| `identifiers` | map; any key: an identifier for this person from one issuer (a Microsoft person id, a business address, a CRM id, a chat handle), each with its sibling in `identifier_sources`; `m365_person_id` is a GUID and `email_work` an address; never a personal contact detail; may be empty (1.0, amendment B) |
| `affiliations` | array of affiliation items; may be empty |
| `facts` | array of fact items; may be empty |
| `relationship_owners` | array of owner items; may be empty |
| `created` / `created_by` / `modified` / `modified_by` | provenance |
| `schema_version` / `capsule_version` / `governed_by` | per core |

**Fact item.** `text` (string), `level` (enum: `confirmed` / `sourced` / `unverified`), `source` (uid of the record it comes from). Optional: `as_of` (a date, or null when undated), `note`, `flags`. An item at level `confirmed` may also carry `confirmed_by` (the principal who confirmed it), `confirmed_on` (a date), `confirmed_source` (uid of the record of the principal's words) and `level_note` (what the confirmation covers and what it does not); the same four are optional on an affiliation item and an owner item (1.1).

**Affiliation item.** `org` (string), `role` (string), `level`, `source`. Optional: `as_of`, `since`, `status` (`current` by default, or `former`), `represents` (an organization the person represents there, for example a board seat held for an investor), `flags`.

**Owner item.** `rank` (enum: `ultimate` / `second`), `owner` (uid of a `person`), `level`, `declared_by` (who said it), `declared_on` (a date), `source`. Optional: `flags`.

**Flags** (1.0, amendment C; the Truth Levels convention). Optional on any fact, affiliation or owner item: a list whose values are `contested` (two current sources disagree; waiting on a ruling), `superseded` (it was true and has been replaced; kept as history) and `retracted` (it was never true, or was withdrawn; kept visible so nobody reuses it). Absent means none.

**Identifier source** (1.0, amendment B). The sibling of an `identifiers` key, under the same key in `identifier_sources`: `source` (uid of the record that shows the identifier), `issuer` (who issued it: a tenant, a CRM, a directory) and `as_of` (a date). An identifier means something only within its issuer.

## Optional Frontmatter

| Field | Purpose |
|---|---|
| `member_of` | the owning project; the Studio inbox is the fallback |
| `description` | one line for search and listings |
| `identifier_sources` | map keyed like `identifiers`, one identifier source per key (see above). A minted record carries it empty; a 0.1 record without it is valid, and its keys warn until the ratchet in check 9 (1.0, amendment B) |
| `principal_uid` | the uid of this person's `principal` record, when they act in this Studio |
| `merged_into` | the uid of the surviving record; legal only when `status: archived`, and set when this record was a duplicate |
| `tags` / `refs` | per core |
| `extraction_scope` | defaults to `argo-private`: records about people are private by default |
| `created_by_activation_uid` | per core |

## State Machine

```
proposed -> active -> archived
proposed -> archived
```

| State | Meaning |
|---|---|
| `proposed` | **The only legal birth value.** The record exists but identity is not settled: created from a mention, or a possible duplicate. Nothing about the person is yet confirmed. |
| `active` | Identity is settled. It requires an identity key or at least one fact at level `confirmed`. |
| `archived` | No longer in use: a duplicate that was merged (with `merged_into`), or a record made in error. Terminal. A person who left an organization stays `active` and gains a `former` affiliation; this is not archiving. |

`archived` is terminal, as in `entity`: revival is a new record. Nothing is deleted.

## Governance Rules

1. **Check before creating.** Search names, aliases and identifiers first. If a match is possible but not sure, create the record as `proposed` and name the possible match in `not_to_be_confused_with` or `merged_into` later. A silent duplicate is the defect this rule prevents.
2. **A person is their own principal.** `principal` equals `uid` (entity Rule 2). A person who also acts in this Studio links to a `principal` record with `principal_uid`; the two records are never merged.
3. **Every statement carries a level and a source.** The level is `unverified` by default, `sourced` when a dated record held in the Studio says it and nothing held contradicts it, and `confirmed` only when the principal said it in their own words and a record of those words is cited: as the item's `source`, or, when the item keeps the source it was first drawn from, as its `confirmed_source` (1.1). An agent never marks its own claim confirmed. What has happened to a statement since is a flag, not an edit: `contested`, `superseded` or `retracted` (1.0, amendment C), and nothing flagged is deleted.
4. **Dated facts live on records, not on links.** A fact carries `as_of`. What happened between people (a meeting, an email, an introduction) is a separate interaction record that points at its source. The graph's links stay for navigation.
5. **No personal contact details, ever.** No personal phone number, personal email address or home address appears anywhere in the record, in the frontmatter or the body. A business email address and a Microsoft person id are identity keys and live only under `identifiers`; an email address is legal only as the value of `identifiers.email_work`. A town is context, not a contact detail. The record points at the source file that holds anything more. An identifier is never a contact detail: a phone number under any `identifiers` key is still a phone number (1.0).
6. **Pronouns are a sourced fact.** Never inferred from a name. If the only evidence is how the principal writes about the person, the fact says so and cites those words.
7. **Aliases are matched, names are not guessed.** Aliases hold the other forms a name takes in the sources. A name that belongs to a different person goes in `not_to_be_confused_with`. A match on an identity key beats a match on a name.
8. **Ownership is declared and ranked.** A relationship owner is a `person` record, with a rank of `ultimate` or `second`, a date and who declared it. There is at most one `ultimate` owner. A thread may name a different owner on its own record, but not here.
9. **A person never becomes another kind of record.** Subtype immutability (entity Rule 7): a person is not converted into a company or an agent; archive the record and create the new one.
10. **Nothing is deleted.** A duplicate is archived with `merged_into`. Removal of a record goes through the recycle discipline.
11. **A briefing is a view.** The page that answers "brief me on this person" is rendered from records on request and never stored.
12. **Keep every identifier, with its source** (1.0, amendment B; Mike, 2026-10-03: "they are all breadcrumbs"). `identifiers` takes any key, and each key has a sibling in `identifier_sources` saying which record shows it, who issued it and as of when. An identifier is a reference, never the record's key. The same identifier on two person records is ambiguous: it is warned and answered as ambiguous, never merged.

## Validation Checks

Each check is named, and each carries its grade. The generic instance verifier (`check-one`) grades the four generic checks (placeholder survival, sections present, stray mint token, body readable). The checks below are specific to this type. Since 1.0 they run in the OS: `vault/tools/lib/person_checks.py`, entry `run_all_person_checks(vault, only=None)`, called by `tropo-validate.py`'s "person records" section (customer mode included) and by `tropo-check-one.py`'s DISPATCHER row for `person`. Mint runs only the generic template tier. The pack's reference verifier, `person_verify.py`, stays in MindBridge (see Changelog).

1. `person-type-literal` (ERROR): `type` is `person`.
2. `person-name-present` (ERROR): `name` is present, at most 100 characters, and equals `title`.
3. `person-status-enum` (ERROR): `status` is `proposed`, `active` or `archived`; a new record is `proposed`.
4. `person-state-matches-status` (ERROR): `state` is `archived` exactly when `status` is `archived`.
5. `person-principal-is-self` (ERROR): `principal` equals the record's `uid`.
6. `person-levels-valid` (ERROR): every item in `facts`, `affiliations` and `relationship_owners` has a `level` in the enum and a `source`; its `flags`, when present, are a list of `contested`, `superseded` and `retracted` only (1.0).
7. `person-sources-resolve` (WARN): each `source` uid names a record that exists in the Studio.
8. `person-confirmed-cites-principal` (WARN): a `confirmed` item cites a record that carries `surfaced_by`, which is where the principal's own words are kept: its `confirmed_source` when that key is present, otherwise its `source` (1.1; an item confirmed before 1.1, with the principal's words as its `source`, reads as it always did). An explicit `confirmed_source` that is null, blank, malformed, unresolved, or cites a record without `surfaced_by` is a WARN and never falls back to `source` (1.1); existing source-only behavior is unchanged.
9. `person-identifiers-valid` (ERROR, with two WARNs): `identifiers` and `identifier_sources` are maps; `m365_person_id` is a GUID; `email_work` looks like an address; every key has a sibling in `identifier_sources` carrying `source`, `issuer` and `as_of`, and a key without one is an ERROR. **The ratchet:** at 1.0 a missing sibling for the two 0.1 keys (`m365_person_id`, `email_work`) is a WARN, so records made under 0.1 stay valid; it becomes an ERROR at the version after MindBridge backfills their sources. The same identifier (key and value) on two person records is a WARN naming both.
10. `person-no-personal-contact` (ERROR, with a WARN tier; 1.0, amendment A): structural, over a defined surface. **Scanned:** every string in the record and its body, identifier values and the free-form metadata in `identifier_sources` included, and the comments in its frontmatter. **Exempt by field, at their declared paths only:** at the top level, `uid`, `principal`, `principal_uid`, `merged_into`, `member_of`, `refs`, `created`, `modified`, `capsule_version`, `schema_version` and `created_by_activation_uid`; inside fact, affiliation and owner items, `source`, `as_of`, `since` and `declared_on`. A same-named key anywhere else is scanned; nothing is exempted by its lexical shape. **ERROR:** an email address anywhere except as the value of `identifiers.email_work`; a phone number in an unambiguous shape anywhere scanned: a leading `+` and country code, or a national grouping with separators (US, UK, DE, IN, JP and the trunk-0 grouping most national plans share). Phones are recognised before anything is stripped, so `202.555.0123` is a phone, not a version. **Stripped**, before the WARN tier only: ISO dates and timestamps, dotted version strings and year ranges (`2019-2024`); hex is never stripped. **WARN:** a bare run of 7 to 15 digits that is not phone-shaped (a registry number, a ZIP+4, an amount), with the message to remove it if it is a contact detail. The rule's one home is `vault/tools/lib/personal_contact.py`, which every type about people calls.
11. `person-owners-valid` (ERROR): each owner item has a rank in the enum, at most one is `ultimate`, and each `owner` resolves to a `person`.
12. `person-active-has-anchor` (WARN): a record with `status: active` has an identity key or at least one `confirmed` item.
13. `person-alias-collision` (WARN): no alias equals another person's name or alias unless it is listed in `not_to_be_confused_with`.
14. `person-merged-into-resolves` (ERROR): `merged_into` appears only when `status: archived`, and resolves to a `person`.

**Versions.** 1.0 declares `compatible_capsule_versions: ['0.1']`: a record stamped `capsule_version: '0.1'` passes check-one's CAPSULE-VERSION against this capsule and is still checked for its required sections (f015f273c38c). The amendments are additive at ERROR grade, so every record made under 0.1 stays valid; only check 9's ratchet, named above, will change that, and only after the backfill.

## §Template (v1.0 companion scaffold, template 1.1; contract at [b933eafb](../../vault/files/b933eafb.md))

The single mint and verifier scaffold is the visible companion [person.template.md](templates/person.template.md), hash-bound in this capsule's frontmatter. It births at the only legal value `status: proposed`, makes the record its own principal by construction (`principal` takes the same token as `uid`), and requires `Who` and `Sources`: a surviving `<!-- REQUIRED: -->` is a deterministic INCOMPLETE. The fenced copy below is the reference rendering; the companion is the one the mint reads.

*Stamped by `mint file --type person`; `<<MINT:*>>` tokens only.*

~~~markdown
---
uid: '<<MINT:uid>>'
type: person
title: "<<MINT:title>>"
name: "<<MINT:title>>"           # the canonical name as the person writes it; change it only to correct it
status: proposed                 # birth value. proposed | active | archived
state: active
principal: '<<MINT:uid>>'        # a person is their own principal: an atomic entity signs for itself
aliases: []                      # other forms of the name: a nickname, "Last, First", a short form
not_to_be_confused_with: []      # names of different people who could be mistaken for this one
identifiers: {}                  # any identifier, each with its source in identifier_sources; never a personal contact detail
identifier_sources: {}           # per identifiers key: {source, issuer, as_of}
affiliations: []                 # {org, role, level, source, as_of, since, status, represents}
facts: []                        # {text, level, source, as_of, note}; level is confirmed | sourced | unverified
relationship_owners: []          # {rank, owner, level, declared_by, declared_on, source}; rank is ultimate | second
member_of:
  - "2d5f9b04" # <!-- OPTIONAL: replace with the owning project; the Studio inbox is the fallback -->
extraction_scope: argo-private   # records about people are private by default
created: '<<MINT:date>>'
created_by: <<MINT:author>>
created_by_activation_uid: <<MINT:activation_uid>>
modified: '<<MINT:date>>'
modified_by: <<MINT:author>>
schema_version: 2
capsule_version: '<<MINT:capsule_version>>'
governed_by: 8dd772a0
---

# <<MINT:title>>

## Who
<!-- REQUIRED: one or two sentences: who this person is and why they matter to this Studio's work -->

## Sources
<!-- REQUIRED: a link to each record the facts above come from; every fact carries a source uid -->
~~~

**Leg rules:** `status: proposed` is the only birth value; `principal` and `uid` take the same token so a minted record is valid by construction; `identifiers` is empty at birth because a key is a fact that needs a source, and `identifier_sources` is empty with it.

## Inheritance

Extends `entity` (1e9c3f7a), as `agent` and `vault-entity` do, and through it `core.capsule` (ee814120). The `entity` rules for atomic subtypes apply: the record is its own principal (Rule 2), has no `members` (Rule 3), and its subtype is immutable (Rule 7). Governed by the capsule-of-capsules (38c63381). Pattern exemplar: `principal` (8c19ed59), the small human-mintable type this one is modeled on.

## Changelog

| Version | Date | Change | Author |
|---------|------|--------|--------|
| 1.1 | 2026-10-09 | Keep original evidence in `source` and optional principal confirmation in `confirmed_source` on existing fact, affiliation/role and owner items; check 8 selects an explicit confirmation without fallback on invalid data. Source-only 1.0 records remain compatible. Decision f0152d3afe1e; lock words recorded at approval. | metis-g153 / argus-a214 |
| 1.0 | 2026-10-04 | **Adopted into argo-os ship scope** under Mike-locked dev-spec `f015e652f0dc` (ERM B1). Amendments, additive at ERROR grade: A, check 10 structural with a defined surface and two tiers (`lib/personal_contact.py`); B, any identifier, sourced in `identifier_sources`, the 0.1 keys warning until the named ratchet; C, optional Truth Levels flags on items. The in-place conversion sentence rewritten to route 2. `compatible_capsule_versions: ['0.1']` (f015f273c38c). The 14 checks run in `lib/person_checks.py`, called by tropo-validate and tropo-check-one. Template 1.1: the identifiers comment and an `identifier_sources` line. Status draft until Mike locks it here (AC9). | talos-t105 |
| 0.1 | 2026-10-03 | Initial proposal, from the ERM pilot. Schema, state machine, template and fourteen checks. Status draft; awaits Mike's lock. *Corrected at adoption (1.0): Mike locked 0.1 in MindBridge the same day, "no, proceed" (see `mindbridge_0_1_lock`); this row predates that lock.* Reference verifier: `agents/cosmo/.tropo-capsule/workspace/erm/person_verify.py`, an external reference to the MindBridge Studio. | cosmo-c23 |

---

*person capsule | v1.1, confirmation amendment locked by Mike 2026-10-09; v1.0 adopted 2026-10-04 under f015e652f0dc, locked by Mike 2026-10-07 at B1's landing (0.1 was locked by Mike in MindBridge on 2026-10-03) | UID 91c88f58ba2d | proposed by the MindBridge Studio, finished, tested and shipped by the Argo-OS crew*
