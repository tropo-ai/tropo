---
uid: '91c82d1e4d8c'
type: capsule-definition
capsule_kind: instance-type
name: company
extends: entity
title: "company - Capsule Definition"
version: '1.1'
supersedes_version: '1.0'
compatible_capsule_versions: ['0.1', '1.0']
status: locked
locked_by: mike-maziarz
locked_at: '2026-10-09'
v1_0_locked_at: '2026-10-07'
lock_note: "Mike verbatim, 2026-10-09, in Argus A215's session, answering one walked question ('Do you approve amending the person and company rules (1.0 → 1.1) so a confirmed fact keeps its original source and cites your words beside it?'): 'yes'. Recorded as evt_b51c083be28ac6fe_00002891; the question, what he was told it sets in motion and the bytes it is bound to are on decision record f0152d3afe1e."
v1_0_lock_note: "Mike verbatim, 2026-10-07, in Argus A211's session, answering A210's decision board item 2 (capsule locks for ERM B1, then B2): 'lock when you bring landing'. Argus read it back to him as his word given then for each landing, to be reported when done, and Mike answered 'okay, proceed'. Locked at B2's landing under the Mike-locked dev-spec f01569bcd334 (AC15), per Rule 1 of the capsule-of-capsules; the mint registry is regenerated in the same commit."
v1_0_amendment_note: "0.1 -> 1.0: adopted into argo-os ship scope under Mike-locked dev-spec f01569bcd334 (locked 2026-10-06), contract #6 of v1.103. Amendments, each additive at ERROR grade for a record stamped 0.1: A1 portable (owner argus, no other Studio's name, path, uid length or governance uid; the provenance is credit, not a dependency); A2 principal null while proposed, required from active, checked at every status when present, template birth value null; A3 an owner item flagged superseded or retracted is history and stops counting toward the one-ultimate rule; A4 a retracted confirmed item is no anchor, collisions compare current companies only and a not_to_be_confused_with pairing silences both ways; A5 the capsule and its checks agree (identifier_sources sources resolve, a confirmed item whose source does not resolve is a WARN, the contact-key list is this capsule's and matches whole words, the key and value bounds are stated, a new record is proposed, at most one self is checked, no people list is checked by the one check this adoption adds, company-no-people-list, and a table names the checks that hold each rule); A8 'the principal' who confirms is the Studio's human principal; A10 the street address is a WARN shape of the shared privacy scan, called with no email exception; A11 a malformed record is a finding; A13 the change-type-in-place sentence is replaced by route 2. compatible_capsule_versions ['0.1'] so a 0.1 record passes check-one's CAPSULE-VERSION and is still checked for its sections (f015f273c38c). The 18 checks run in vault/tools/lib/company_checks.py, called by tropo-validate's company records section and tropo-check-one. Template 1.0 -> 1.1: principal null at birth; tokens unchanged."
v1_1_amendment_note: "1.0 -> 1.1: one amendment, additive, decision record f0152d3afe1e (Argus A214, Metis G153 concurring, 2026-10-09). An item at level confirmed may keep the source it was first drawn from and cite the record of the principal's words as confirmed_source, with confirmed_by, confirmed_on and level_note, the fields the interaction capsule already carries. Rule 3 and check 8 read confirmed_source when its key is present, otherwise source; a broken explicit confirmation warns and never falls back to the original source, so a record confirmed under 1.0 (the principal's words as its source) is valid unchanged and nothing is migrated. Reason: ERM B4's confirm (dev-spec f0151e47e6f6 AC8) keeps the original evidence and adds the confirmation; under 1.0 check 8 warned on every such fact."
mint_mode: human
mint_template: vault/capsules/templates/company.template.md
mint_template_version: '1.1'
mint_template_sha256: 9fdc1cb5dace2116861d5b719482fea713f513c1d734b7169cff2a0758935325
mint_output_home: vault/files
template_enforced_from: '2026-10-03'
owner: argus
author: cosmo-c24
created: '2026-10-03'
created_by: cosmo-c24
modified: '2026-10-06'
modified_by: argus-a209
schema_version: 2
capsule_version: '1.2'
governed_by: 8dd772a0
extraction_scope: ship
provenance_note: "Drafted by Cosmo C24 as drop 2 of the transfer to the Argo-OS crew: this capsule and its template at MindBridge origin cca66f3 (2026-10-04), the reference verifier company_verify.py at MindBridge origin 9307654, on Mike's word of 2026-10-03 ('proceed with your order of work'). Built from the ERM pilot (design brief 91c8b928fb65, a record of the source Studio): one real company record, its ranked relationship owners and the person capsule it follows. Adopted by argo-os at 1.0 under f01569bcd334 (see v1_0_amendment_note) after Mike decided on 2026-10-05 that Argo completes it ('we should complete it'). These commits are credit; nothing here depends on them. The argo-os lock is Mike's (see lock_pending)."
---

# company - Capsule Definition v1.1 (locked by Mike, 2026-10-09; 1.0 locked 2026-10-07)

**Relations**

| Relation | Target |
|---|---|
| Governed by | [capsule-definition (38c63381)](tropo-capsule-definition.capsule.md) |
| Extends | [entity (1e9c3f7a)](tropo-entity.capsule.md) |
| Sibling | [person (91c88f58ba2d)](tropo-person.capsule.md), whose rules this capsule repeats where they apply |
| Sibling | [interaction (91c8b768f179)](tropo-interaction.capsule.md): what happened with a company is an interaction that points at it |
| Formalizes | the ERM design brief `91c8b928fb65` (decisions D1, D2, D4, D5, D6, D9, D12): an external reference, credited in `provenance_note`, not a record of this Studio |
| Adopted by | ERM B2, dev-spec `f01569bcd334` (1.0 in ship scope, amendments A1 to A5, A8, A10, A11 and A13) |
| Companion | [company.template.md](templates/company.template.md), hash-bound above |

*A company record says what an organization is to this Studio, how sure we are of each thing we say about it, who on our side owns the relationship, and how to tell it apart from a company with a similar name. It holds no contact details and no list of its people, and it holds no events: what happened with a company is a separate record, and a briefing is rendered on request and never stored.*

---

## Intent

Name the organizations a Studio's work depends on (an owner, a customer, a prospect, a partner), so that a question about an organization is answered from a record that says how current and how sure each line is, and who on our side owns the relationship.

**Why this earns being a type and not a field on a note.** The reasons are the person capsule's, with one added. First, identity: whether two mentions are the same company is decided by names, aliases, identifiers and a "not to be confused with" list (1.0, A5, f01569bcd334: identifiers, since every identifier is recorded with its issuer, not the email domain alone). Second, certainty: every statement carries a level and a source, which is checkable only when each statement is a structured item. Third, privacy: no contact detail belongs in the record (1.0, A5: every contact detail, as Rule 5 says, not only a personal one). The added reason is **ownership**: who on our side owns the relationship is a declaration, with a rank and a date, found in no source document. The ERM pilot held one real company as an ordinary note. Its ranked owners, its roles and its seats were all checked by a helper script and a hand-run audit, and a mistyped field name was silent.

**What it is not.** A person is the sibling type `person`. A meeting, email or introduction is an `interaction`, its own record. A department or team inside a company is not modelled in v1.0: it is a fact on the company, or a note, until a real case needs more.

**Why a subtype that extends `entity`.** For the reason the person capsule gives: `agent`, `vault-entity` and `person` are their own types that extend `entity`, and the mint tool resolves a type to one capsule. When `entity` becomes mintable, a company record is re-minted by route 2: mint the final record, supersede the note, re-point every reference by tool; a record never changes its type in place (core Rule 4; 1.0, A13, f01569bcd334, replacing the 0.1 sentence that converted a company by rewriting its type).

## Required Frontmatter

In addition to `entity` and `core`.

| Field | Constraint |
|---|---|
| `uid` | the uid as minted via the ADR-050 chokepoint (`tropo-mint-id.py`); never a hand-coded length |
| `type` | `company` (literal) |
| `title` | the company's name, identical to `name`; at most 100 characters |
| `name` | the canonical name as the company writes it; at most 100 characters |
| `status` | enum: `proposed` / `active` / `archived` |
| `state` | enum: `active` / `archived`; `archived` exactly when `status: archived` |
| `principal` | the uid of a `person` record: the person who answers for this company in this Studio. Never the record's own uid (entity Rule 2, composite subtypes). **Null while the company is `proposed`; required from `active` on** (1.0, A2, f01569bcd334) |
| `aliases` | array of strings; may be empty |
| `not_to_be_confused_with` | array of strings (names of different companies); may be empty |
| `identifiers` | map of identifier name to value; any name in lowercase snake case (a letter, then 1 to 40 letters, digits or underscores), none that names a contact detail (see **Contact keys** below); each value 1 to 200 characters (1.0, A5: the bounds the check applies, stated here). `email_domain` (a bare domain such as `example.com`) needs no recorded source; every other key needs an entry in `identifier_sources`. May be empty |
| `identifier_sources` | map from each identifier name (except `email_domain`) to `{issuer, source, as_of}`: who issued the identifier, the uid of the record it comes from, and the date. May be empty when only `email_domain` is used |
| `roles` | array of role items; may be empty |
| `facts` | array of fact items; may be empty |
| `relationship_owners` | array of owner items; may be empty |
| `created` / `created_by` / `modified` / `modified_by` | provenance |
| `schema_version` / `capsule_version` / `governed_by` | per core |

**Contact keys** (1.0, A5, f01569bcd334; the list `company-identifiers-valid` applies, matched against the whole words of a snake-case key, so `excellence_id` is an identifier and `mobile_phone` is not): `phone`, `mobile`, `cell`, `fax`, `email`, `address`. `email_domain` is the one key with a contact word in it that is allowed.

**Role item.** `role` (enum: `self` / `investor` / `customer` / `prospect` / `partner` / `vendor` / `competitor` / `other`), `level` (enum: `confirmed` / `sourced` / `unverified`), `source` (uid of the record it comes from). Optional: `as_of`, `note`. A company may hold several roles at once, and a role is a claim like any other: it carries a level and a source.

**Fact item.** `text` (string), `level`, `source`. Optional: `as_of` (a date, or null when undated), `note`. The same shape as a person's fact. As there, an item at level `confirmed` may also carry `confirmed_by`, `confirmed_on`, `confirmed_source` and `level_note`; the same four are optional on a role item and an owner item (1.1).

**Owner item.** `rank` (enum: `ultimate` / `second`), `owner` (uid of a `person`), `level`, `declared_by` (who said it), `declared_on` (a date), `source`. The same shape as a person's owner item. It names who on **our** side owns the relationship with this company. An owner item flagged `superseded` or `retracted` is history: it is kept, and it does not count toward the one-ultimate rule, so a handover keeps the old owner, flagged, beside the new one (1.0, A3, f01569bcd334).

**Flags.** Any role, fact or owner item may carry `flags`, a non-empty list drawn from `contested` (two current sources disagree), `superseded` (it was true and has been replaced) and `retracted` (it was never true, or was withdrawn), and an optional `flag_note` saying why. They are the Truth Levels convention's flags, which sit beside the three levels. A flagged item is kept, never deleted.

## Optional Frontmatter

| Field | Purpose |
|---|---|
| `member_of` | the owning project; the Studio inbox is the fallback |
| `description` | one line for search and listings |
| `merged_into` | the uid of the surviving record; legal only when `status: archived`, never the record's own uid, and set when this record was a duplicate |
| `supersedes` | the uid of the pilot note or earlier record this one replaces. Written by the converter (route 2). The replaced record carries `superseded_by` in return |
| `tags` / `refs` | per core |
| `extraction_scope` | defaults to `argo-private`: records about companies are private by default |
| `created_by_activation_uid` | per core |

## State Machine

```
proposed -> active -> archived
proposed -> archived
```

| State | Meaning |
|---|---|
| `proposed` | **The only legal birth value.** The record exists but identity is not settled: created from a mention, or a possible duplicate. `principal` may be null (1.0, A2). |
| `active` | Identity is settled, and a principal answers for it (1.0, A2). It is expected to carry an identifier (any key in `identifiers`) or at least one item at level `confirmed` that is not flagged `retracted`; check 12 warns when it carries neither (1.0, A4 and A5: the check is a WARN, as the source graded it, and this text now says so). |
| `archived` | No longer in use: a duplicate that was merged (with `merged_into`), a company that ceased to exist, or a record made in error. Terminal. A company that was acquired stays `active` and gains a fact; it is not archived unless it truly ceased to exist as its own record. |

`archived` is terminal, as in `entity`: revival is a new record. Nothing is deleted.

## Governance Rules

1. **Check before creating.** Search names, aliases and identifiers first (1.0, A5: identifiers, not the email domain alone). If a match is possible but not sure, create the record as `proposed` and name the possible match in `not_to_be_confused_with` or `merged_into` later. A silent duplicate is the defect this rule prevents.
2. **A company names a principal on our side from `active` on.** `principal` is a `person` record in this Studio: the one who answers for the record. It is never the company itself (entity Rule 2: a composite entity cannot be its own principal). For an outside company this is a bend, because the company's own signatory is not in our Studio. The principal here stands for the Studio's side. Settled at adoption (1.0, A2, f01569bcd334, closing the open question the 0.1 text left for the crew): the principal is the Studio person who answers for the relationship. A company proposed from a source before anyone answers for it carries `principal: null`; it is required when the company is promoted to `active`, and a principal that is named is checked at every status.
3. **Every statement carries a level and a source.** The level is `unverified` by default, `sourced` when a dated record held in the Studio says it and nothing held contradicts it, and `confirmed` only when the principal said it in their own words and a record of those words is cited: as the item's `source`, or, when the item keeps the source it was first drawn from, as its `confirmed_source` (1.1). An agent never marks its own claim confirmed. Here "the principal" is the Studio's human principal (a `principal` record with `principal_class: human`), not the company's `principal` field (1.0, A8, f01569bcd334).
4. **Dated facts live on records, not on links.** A fact carries `as_of`. What happened with a company (a meeting, a contract, an introduction) is an `interaction` record that points at its source.
5. **No contact details, ever.** No email address, phone number or street address appears anywhere in the record. The check is the shared privacy rule, `vault/tools/lib/personal_contact.py`, called with the person type's one exception switched off (1.0, A10, f01569bcd334): an email address anywhere, `identifiers.email_work` included, and a phone number in an unambiguous shape (a leading `+` and country code, or a national grouping with separators) are ERRORs; a bare run of 7 to 15 digits that is not phone-shaped is a WARN, with the message to remove it if it is a contact detail; and **a street address is a WARN shape check: a number, a street word and a place** (221B Baker Street, London), never a claim that a thing is an address. The email domain is an identity key and lives only under `identifiers`. A city or country is context, not a contact detail. The record points at the source file that holds anything more.
6. **Ownership is declared and ranked.** A relationship owner is a `person` record, with a rank of `ultimate` or `second`, a date and who declared it. There is at most one `ultimate` owner among the owner items flagged neither `superseded` nor `retracted` (1.0, A3, f01569bcd334): a handover flags the old owner `superseded` and adds the new one. A thread may name a different owner on its own record, but not here.
7. **Roles are claims.** A role says what the company is to this Studio and carries a level and a source. At most one company record in a Studio carries the role `self`: the organization the Studio works for. (Checked since 1.0 by `company-roles-valid`, across the current company records, counting role items flagged neither `superseded` nor `retracted`; A5, f01569bcd334.)
8. **Its people are not stored here.** Who works at a company is derived from each person's `affiliations`. The company record holds no list of people, so no fact is stored twice. A board seat is held by a person, on the person's record, with `represents` naming the company. (Checked since 1.0 by `company-no-people-list`: none of `affiliations`, `members`, `people`, `employees`, `staff` or `contacts` holds anything; A5, f01569bcd334.)
9. **A company never becomes another kind of record.** Subtype immutability (entity Rule 7): archive the record and create the new one.
10. **Nothing is deleted.** A duplicate is archived with `merged_into`. Removal of a record goes through the recycle discipline.
11. **A briefing is a view.** The page that answers "brief me on this company" is rendered from records on request and never stored.
12. **Identifiers are breadcrumbs, each with its issuer and source.** Mike, 2026-10-03: "they are all breadcrumbs. in the world of the agentic brains, we will constantly need to assemble the connections with the context that is being fed to our agents." A company may hold any number of identifiers (a CRM id, a directory id, a domain), each recorded with who issued it, the record it comes from and the date. An identifier is a reference and never the record's own key. A shared identifier on two records is a warning and an ambiguous answer, never a merge. The warning compares current company records only, and a pair is not warned when either record names the other in `not_to_be_confused_with` (1.0, A4, f01569bcd334).
13. **Flags travel with the levels.** A contested, superseded or retracted item keeps its level and gains a flag; nothing is deleted (Rule 10).
14. **A pilot note converts by route 2.** A record's type does not change in place (core Rule 4). The converter mints a new company record, supersedes the note (`state: archived`, `superseded_by`), re-points every reference to the new uid, and checks the mapping. The one recorded exemption, Mike's one-time ruling for 17 person records converted in place in another Studio before this rule (f015258c603c, question 1), covers nothing else (1.0, A13, f01569bcd334). No converter ships with this adoption; route 2 tooling is ERM B4's.

## Validation Checks

Each check is named, and each carries its grade. The generic instance verifier (`check-one`) grades the four generic checks (placeholder survival, sections present, stray mint token, body readable). The checks below are specific to this type. Since 1.0 they run in the OS: `vault/tools/lib/company_checks.py`, entry `run_all_company_checks(vault, only=None)`, called by `tropo-validate.py`'s "company records" section (customer mode included) and by `tropo-check-one.py`'s DISPATCHER row for `company`. Mint runs only the generic template tier. The source kit's reference verifier is credited in the Changelog; nothing runs it. A rule 1.0 makes stricter is a WARN for a record stamped `capsule_version: '0.1'` and an ERROR for a new one (see Versions below).

1. `company-type-literal` (ERROR): `type` is `company`, and the record carries its `uid` (1.0, A11).
2. `company-name-present` (ERROR): `name` is present, at most 100 characters, and equals `title`.
3. `company-status-enum` (ERROR): `status` is `proposed`, `active` or `archived`; a new record is `proposed` (1.0, A5: the template births it so, and the check says so).
4. `company-state-matches-status` (ERROR): `state` is `archived` exactly when `status` is `archived`.
5. `company-principal-valid` (ERROR, a WARN for a 0.1 record when only the required principal is missing): a `principal` that is present is one uid, not the record's own, and resolves to a `person`, at every status; from `status: active` on, `principal` is present (1.0, A2).
6. `company-levels-valid` (ERROR): `roles` and `facts` are lists (1.0, A11), and every item in `roles`, `facts` and `relationship_owners` is a map with a `level` in the enum and one `source` uid.
7. `company-sources-resolve` (WARN): each item's `source` uid, and each `identifier_sources` entry's `source` (1.0, A5), names a record that exists in the Studio.
8. `company-confirmed-cites-principal` (WARN): a `confirmed` item cites a record that carries `surfaced_by`, which is where the principal's own words are kept: its `confirmed_source` when that key is present, otherwise its `source` (1.1); a `confirmed` item whose cited record does not resolve is a WARN too (1.0, A5 and A8; the source verifier was silent there). An explicit `confirmed_source` that is null, blank, malformed, unresolved, or cites a record without `surfaced_by` is a WARN and never falls back to `source` (1.1); existing source-only behavior is unchanged.
9. `company-identifiers-valid` (ERROR): `identifiers` and `identifier_sources` are maps (1.0, A11); each key is lowercase snake case (a letter, then 1 to 40 letters, digits or underscores) and has none of the **Contact keys** as a whole word; each value is 1 to 200 characters; `email_domain`, when present, is a bare domain with no `@`, no scheme and no path; every other key has an `identifier_sources` entry with `issuer`, `source` and an `as_of` date; and `identifier_sources` names no key that is not in `identifiers`.
10. `company-no-contact-details` (ERROR, with a WARN tier): the shared scan of `vault/tools/lib/personal_contact.py`, called with no email exception (Rule 5; 1.0, A10): an email address anywhere and a phone number in an unambiguous shape are ERRORs; a bare run of digits that is not phone-shaped and a street-address shape (a number, a street word and a place) are WARNs.
11. `company-owners-valid` (ERROR): `relationship_owners` is a list (1.0, A11); each owner item has a rank in the enum and an `owner` that resolves to a `person`; at most one is `ultimate` among the items flagged neither `superseded` nor `retracted` (1.0, A3).
12. `company-active-has-anchor` (WARN): a record with `status: active` has at least one identifier or at least one `confirmed` item that is not flagged `retracted` (1.0, A4).
13. `company-alias-collision` (WARN): no alias equals the name or an alias of another **current** company, unless it is listed in `not_to_be_confused_with`; a pair is not warned when either record names the other there (1.0, A4: an archived or merged duplicate never warns, and the pairing is symmetric).
14. `company-merged-into-resolves` (ERROR): `merged_into` appears only when `status: archived`, is not the record's own uid (1.0, A11), and resolves to a `company`, current or archived.
15. `company-roles-valid` (ERROR, a WARN for a 0.1 record on the `self` rule): each role item's `role` is in the enum; at most one current company carries a `self` role flagged neither `superseded` nor `retracted` (Rule 7; 1.0, A5).
16. `company-identifier-collision` (WARN): no identifier (the same key and the same value) appears on another **current** company record, and a pair is not warned when either record names the other in `not_to_be_confused_with` (1.0, A4). A match is an ambiguous answer, never a merge.
17. `company-flags-valid` (ERROR): a `flags` list on a role, fact or owner item is non-empty and drawn from `contested`, `superseded` and `retracted`; a `flag_note` is a string.
18. `company-no-people-list` (ERROR, a WARN for a 0.1 record): none of `affiliations`, `members`, `people`, `employees`, `staff` or `contacts` holds anything (Rule 8; 1.0, A5, the one check this adoption adds).

### Rules and the checks that hold them (1.0, A5, f01569bcd334)

Every rule above and every structural field names the checks that hold it, or says why none can. `CapsulesAndChecksAgree` (the test of f01569bcd334) reads this table: a rule naming a check the library lacks, or a check no row names, fails it.

| Rule | Held by |
|---|---|
| Rule 1, check before creating | `company-alias-collision`, `company-identifier-collision` |
| Rule 2, a principal on our side | `company-principal-valid` |
| Rule 3, a level and a source | `company-levels-valid`, `company-sources-resolve`, `company-confirmed-cites-principal` |
| Rule 4, dated facts live on records | none: where a fact is written is not something one record can show |
| Rule 5, no contact details | `company-no-contact-details`, `company-identifiers-valid` |
| Rule 6, ownership declared and ranked | `company-owners-valid` |
| Rule 7, roles are claims | `company-roles-valid`, `company-levels-valid` |
| Rule 8, its people are not stored here | `company-no-people-list` |
| Rule 9, never another kind of record | `company-type-literal` |
| Rule 10, nothing is deleted | `company-merged-into-resolves`, `company-state-matches-status` |
| Rule 11, a briefing is a view | none: a briefing is never a record |
| Rule 12, identifiers are breadcrumbs | `company-identifiers-valid`, `company-identifier-collision`, `company-sources-resolve` |
| Rule 13, flags travel with the levels | `company-flags-valid` |
| Rule 14, route 2 conversion | none: conversion is a tool's act (ERM B4), not a field of the record |
| Required frontmatter, `name` and `title` | `company-name-present` |
| Required frontmatter, `status` | `company-status-enum` |
| State machine, `active` | `company-active-has-anchor` |

### Versions (1.0, AC15 of f01569bcd334)

1.0 declares `compatible_capsule_versions: ['0.1']`: a record stamped `capsule_version: '0.1'` passes check-one's CAPSULE-VERSION against this capsule and is still checked for its required sections (f015f273c38c). **0.1 compatibility is retained by this adoption.** Every rule 1.0 makes stricter, with its grade for a 0.1 record and for a new (1.0) record: A2, a principal required from `active` (0.1 WARN, 1.0 ERROR); A5, at most one `self` and no people list (0.1 WARN, 1.0 ERROR). The WARN-grade rules (the street-address shape, collisions, anchors, unresolved sources, a confirmed item whose source does not resolve) are WARN for both. **The ratchet:** any later tightening of a 0.1 grade is a separately approved migration change; neither a minor-version bump alone nor an assumed all-Studio census changes these grades.

### Known gaps

- `email_domain` needs no recorded source, so records written before the ruling on identifiers stay valid. A domain with no source is the weakest identifier in the record.
- A person's `affiliations.org` is a free string. It cannot yet point at a company record by uid, so "who works at this company" is derived by matching names and aliases. The cure is an `org_uid` field on the person affiliation item, an amendment of the person capsule that is not part of this adoption.

## §Template (v1.0 companion scaffold, template 1.1; contract at [b933eafb](../../vault/files/b933eafb.md))

The single mint and verifier scaffold is the visible companion [company.template.md](templates/company.template.md), hash-bound in this capsule's frontmatter. It births at the only legal value `status: proposed`, with `principal: null` (1.0, A2, f01569bcd334: the birth value is null, not a required placeholder; the principal is named when the company is promoted), and requires `Who` and `Sources`: a surviving `<!-- REQUIRED: -->` is a deterministic INCOMPLETE. The fenced copy below is the reference rendering; the companion is the one the mint reads.

*Stamped by `mint file --type company`; `<<MINT:*>>` tokens only.*

~~~markdown
---
uid: '<<MINT:uid>>'
type: company
title: "<<MINT:title>>"
name: "<<MINT:title>>"           # the canonical name as the company writes it; change it only to correct it
status: proposed                 # birth value. proposed | active | archived
state: active
principal: null                  # null at birth; from status active on, the uid of the person record that answers for this company in this Studio, never this record's own uid
aliases: []                      # other forms of the name: a short form, a former name, "Inc." and "Ltd." variants
not_to_be_confused_with: []      # names of different companies that could be mistaken for this one
identifiers: {}                  # any identifier: email_domain (a bare domain) needs no source; every other key needs identifier_sources
identifier_sources: {}           # {key: {issuer, source, as_of}} for each identifier except email_domain
roles: []                        # {role, level, source, as_of}; role is self | investor | customer | prospect | partner | vendor | competitor | other
facts: []                        # {text, level, source, as_of, note}; level is confirmed | sourced | unverified
relationship_owners: []          # {rank, owner, level, declared_by, declared_on, source}; rank is ultimate | second
member_of:
  - "2d5f9b04" # <!-- OPTIONAL: replace with the owning project; the Studio inbox is the fallback -->
extraction_scope: argo-private   # records about companies are private by default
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
<!-- REQUIRED: one or two sentences: what this company is and why it matters to this Studio's work -->

## Sources
<!-- REQUIRED: a link to each record the facts above come from; every fact carries a source uid -->
~~~

**Leg rules:** `status: proposed` is the only birth value; `identifiers` is empty at birth because a key is a fact that needs a source; `principal` is null at birth and named when the company is promoted to `active` (1.0, A2), so a minted company passes every ERROR check of this type and stays INCOMPLETE only until its `Who` and `Sources` are written.

## Inheritance

Extends `entity` (1e9c3f7a), as `agent`, `vault-entity` and `person` do, and through it `core.capsule` (ee814120). The `entity` rules for composite subtypes apply: the record names a principal that is not itself (Rule 2) and its subtype is immutable (Rule 7). The entity rule that lets a composite hold `members` is deliberately not used here: a company's people are derived (Governance Rule 8). Governed by the capsule-of-capsules (38c63381), whose rule for a type about people or companies (its v1.2 amendment, f01569bcd334 A12) this capsule's check 10 meets. Pattern exemplar: `person` (91c88f58ba2d), the sibling this one repeats.

## Changelog

| Version | Date | Change | Author |
|---------|------|--------|--------|
| 1.1 | 2026-10-09 | Keep original evidence in `source` and optional principal confirmation in `confirmed_source` on existing fact, affiliation/role and owner items; check 8 selects an explicit confirmation without fallback on invalid data. Source-only 1.0 records remain compatible. Decision f0152d3afe1e; lock words recorded at approval. | metis-g153 / argus-a214 |
| 1.0 | 2026-10-06 | **Adopted into argo-os ship scope** under Mike-locked dev-spec `f01569bcd334` (ERM B2). Amendments, additive at ERROR grade for a 0.1 record: A1 portable; A2 principal null while proposed, required from active; A3 a flagged owner is history; A4 anchors and current-only, symmetric collisions; A5 the capsule and its checks agree, with the rule table and `company-no-people-list`; A8 the confirming principal is the Studio's human principal; A10 the shared privacy scan with a WARN-tier street-address shape and no email exception; A11 a malformed record is a finding; A13 route 2 replaces the change-type-in-place sentence. `compatible_capsule_versions: ['0.1']` (f015f273c38c). The 18 checks run in `lib/company_checks.py`, called by tropo-validate and tropo-check-one. Template 1.1: principal null at birth. Status draft until Mike locks it here (AC15). | argus-a209 |
| 0.1 | 2026-10-03 | Initial proposal, from the ERM pilot. Schema, state machine, template and fifteen checks. Status draft; awaits the principal's lock. Reference verifier: `company_verify.py` (in the record kit). | cosmo-c24 |
| 0.1 (revised) | 2026-10-04 | Revised, still a draft, for the Argo crew's design response (f015258c603c): Studio-prefixed filename; any identifier with `identifier_sources` (Rule 12, check 9) and a collision warning (check 16); Truth Levels flags (Rule 13, check 17); a structural phone and email check (check 10, `contact_scan.py`); route 2 conversion (Rule 14) with `supersedes`. Seventeen checks. | cosmo-c24 |

---

*company capsule | v1.1, confirmation amendment locked by Mike 2026-10-09; v1.0 adopted 2026-10-06 under f01569bcd334, locked by Mike 2026-10-07 at B2's landing | UID 91c82d1e4d8c | drafted by Cosmo C24 at MindBridge origin cca66f3, finished, tested and shipped by the Argo-OS crew*
