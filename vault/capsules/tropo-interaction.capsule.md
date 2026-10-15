---
uid: '91c8b768f179'
type: capsule-definition
capsule_kind: instance-type
name: interaction
extends: core
title: "interaction - Capsule Definition"
version: '1.0'
supersedes_version: '0.1'
compatible_capsule_versions: ['0.1']
status: locked
locked_by: mike-maziarz
locked_at: '2026-10-07'
lock_note: "Mike verbatim, 2026-10-07, in Argus A211's session, answering A210's decision board item 2 (capsule locks for ERM B1, then B2): 'lock when you bring landing'. Argus read it back to him as his word given then for each landing, to be reported when done, and Mike answered 'okay, proceed'. Locked at B2's landing under the Mike-locked dev-spec f01569bcd334 (AC15), per Rule 1 of the capsule-of-capsules; the mint registry is regenerated in the same commit."
v1_0_amendment_note: "0.1 -> 1.0: adopted into argo-os ship scope under Mike-locked dev-spec f01569bcd334 (locked 2026-10-06), contract #6 of v1.103. Amendments, each additive at ERROR grade for a record stamped 0.1: A1 portable (owner argus, no other Studio's name, path, uid length or governance uid; the provenance is credit, not a dependency); A5 the capsule and its checks agree (occurrence and occurred required, a null date needs an occurred_note at ERROR, and four shape checks: title date first, a summary of one or two sentences, a scheduled record whose period has ended, with a table naming the checks that hold each rule); A6 what counts as two parties having discussed something is defined once, in vault/tools/lib/direct_contact.py, replacing the sentence that only an attended role answers it; A7 one party is never attended and invited on one record, an introduction's three roles are three distinct parties, and a party resolves through the current-and-archive union to a person or company and stays valid when it is archived or merged later; A8 confirmation is a human principal's act, read through the existing principal identity; A9 a commitment is an ordinary task that names the interaction and each party in its refs; A10 the street address is a WARN shape of the shared privacy scan, called with no email exception; A11 a malformed record is a finding. compatible_capsule_versions ['0.1'] so a 0.1 record passes check-one's CAPSULE-VERSION and is still checked for its sections (f015f273c38c). The 26 checks run in vault/tools/lib/interaction_checks.py, called by tropo-validate's interaction records section and tropo-check-one. Template 1.0 unchanged: it births the scaffold as the source drew it."
mint_mode: human
mint_template: vault/capsules/templates/interaction.template.md
mint_template_version: '1.0'
mint_template_sha256: e146619c4c4488814e89977df7f3292b569b01888aa9c874d1134717b9270e75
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
provenance_note: "Drafted by Cosmo C24 as drop 2 of the transfer to the Argo-OS crew: this capsule and its template at MindBridge origin cca66f3 (2026-10-04), the reference verifier interaction_verify.py at MindBridge origin 9307654, on Mike's word of 2026-10-03 ('proceed with your order of work'). Built from the ERM pilot (design brief 91c8b928fb65, a record of the source Studio): 26 real interaction records, checked against that verifier before the draft was finalized; one rule changed because a real record broke it (an introduction that others were copied on). Adopted by argo-os at 1.0 under f01569bcd334 (see v1_0_amendment_note) after Mike decided on 2026-10-05 that Argo completes it ('we should complete it'). These commits are credit; nothing here depends on them. The argo-os lock is Mike's (see lock_pending)."
---

# interaction - Capsule Definition v1.0 (locked by Mike, 2026-10-07)

**Relations**

| Relation | Target |
|---|---|
| Governed by | [capsule-definition (38c63381)](tropo-capsule-definition.capsule.md) |
| Extends | `core.capsule` (ee814120) |
| Siblings | [person (91c88f58ba2d)](tropo-person.capsule.md) and [company (91c82d1e4d8c)](tropo-company.capsule.md): the two kinds of party an interaction points at |
| Formalizes | the ERM design brief `91c8b928fb65` (decisions D1, D2, D6, D9, D10): an external reference, credited in `provenance_note`, not a record of this Studio |
| Adopted by | ERM B2, dev-spec `f01569bcd334` (1.0 in ship scope, amendments A1 and A5 to A11) |
| Direct contact | `vault/tools/lib/direct_contact.py`: what counts as two parties having discussed something, defined once (A6) |
| Companion | [interaction.template.md](templates/interaction.template.md), hash-bound above |

*An interaction record says what happened between parties, on what date, who took part and how we know they did, how sure we are, and where the account comes from. It is not an entity: it has no principal and no members. It holds no contact details and no open items, and last contact and "who introduced whom" are worked out from these records, never stored.*

---

## Intent

Record dated things that happened between people and companies (an email, a meeting, a call, an introduction), each pointing at its source, so that "what did we last discuss", "who introduced me to this person" and "have we ever met" are answered from records and not from reading prose.

**Why this earns being a type and not a field on a note.** The ERM pilot ran 26 of these as ordinary notes with extra fields. Three things were checked only by a helper script and a hand-run audit. **Who took part and how we know:** an invitee list proves an invitation and not attendance, a calendar entry for next week proves nothing happened, and a participant list is only useful when each name says which of these it is. **When:** a date may be unknown, and a record with no date has to say why instead of guessing. **How sure:** the level of one account of one event, with the principal's own words behind anything marked confirmed. A mistyped role or a missing date was silent.

**What it is not.** It is not a task: what is still open lives on a task that names the party. It is not a briefing: a briefing is rendered on request and never stored. It is not a copy of the source: the source holds the email or the transcript, and this record holds a short summary and a pointer.

**Why it extends `core` and not `entity`.** An interaction is an event, not an actor, so it has no principal, no members and no subtype. `note` and `task` extend `core` for the same reason.

## Required Frontmatter

In addition to `core`.

| Field | Constraint |
|---|---|
| `uid` | the uid as minted via the ADR-050 chokepoint (`tropo-mint-id.py`); never a hand-coded length |
| `type` | `interaction` (literal) |
| `title` | the date first, then what happened; at most 160 characters (a title that does not start with a date is a WARN; 1.0, A5, f01569bcd334) |
| `status` | enum: `active` / `archived` |
| `state` | enum: `active` / `archived`; `archived` exactly when `status` is `archived` |
| `interaction_type` | enum: `email` / `meeting` / `call` / `conversation` / `introduction` / `message` / `mention` |
| `occurrence` | enum: `occurred` / `scheduled`; the template's birth value is `occurred`; required (1.0, A5: a record without it is an ERROR, a WARN for a 0.1 record) |
| `occurred` | the date as `YYYY-MM-DD`, a month as `YYYY-MM` or a year as `YYYY` (a partial date stays partial and is never turned into a first day), or `null` when no date is known (then `occurred_note` says why); required (1.0, A5) |
| `participants` | array of participant items; at least one |
| `source` | a map: `uid` (the record the account comes from), `where` (the place in it), `basis` (`primary` or `summary`) |
| `level` | enum: `confirmed` / `sourced` / `unverified` |
| `summary` | one or two sentences saying what happened; never a contact detail (a longer summary is a WARN; 1.0, A5) |
| `created` / `created_by` / `modified` / `modified_by` | provenance |
| `schema_version` / `capsule_version` / `governed_by` | per core |

**Participant item.** `party` (the uid of a `person` or `company` record, or `null` when there is no record yet), `name` (as the source gives it), `role`. Optional: `group: true` for a named group that is not one party (`party` is then null). A party resolves through the current-and-archive context: a person or company archived or merged after the interaction was recorded is still that party, the original reference is never rewritten, the archived or merged state stays visible through the record it points at (its `merged_into`), and nothing infers a new encounter with a survivor. A party that resolves to a record of any other type is refused (1.0, A7, f01569bcd334).

**Roles, by kind of interaction.** A role says what the participant was in the thing, and for a meeting or call it also says how we know.

| `interaction_type` | Allowed roles | Must include |
|---|---|---|
| `email` | `author`, `recipient`, `cc`, `bcc`, `mentioned` | `author` |
| `message` (a chat or direct message) | `author`, `recipient`, `mentioned` | `author` |
| `meeting`, `call`, `conversation` | `attended`, `invited`, `mentioned` | nothing |
| `introduction` | `introducer`, `introduced`, `introduced_to`, `recipient`, `cc`, `bcc`, `mentioned` | `introducer`, `introduced`, `introduced_to` |
| `mention` | `author`, `mentioned` | nothing |

`attended` means a transcript or the principal says the person took part. `invited` means only an invitee list says so. They are different claims, and one party never holds both on one record (1.0, A7).

**What counts as two parties having discussed something** is defined once, in `vault/tools/lib/direct_contact.py`, as `direct_contact(interaction, party_a, party_b)` (1.0, A6, f01569bcd334, following Mike's ruling of 2026-10-03 that a direct email counts and a cc does not; it replaces the 0.1 sentence that gave the answer to the attended role alone). It is true when both parties `attended` one meeting, call or conversation, or when one is `author` and the other `recipient` of one email or message, in either direction. It is false when either party is only `cc`, `bcc`, `invited` or `mentioned` (a cc is shown separately as "copied on"), when one party took part and the other did not, and for a scheduled, archived or retracted record. For "what did we last discuss" the caller supplies the principal's own party uid as one of the two; a caller that cannot supply it is refused, never answered with a guess.

## Optional Frontmatter

| Field | Purpose |
|---|---|
| `occurred_time` | a time or a range, as a string |
| `occurred_note` | why the date is what it is, or why it is missing |
| `level_note` | what the level covers and what it does not |
| `confirmed_by` / `confirmed_on` / `confirmed_source` | **required when `level: confirmed`**: who confirmed it (a human principal of this Studio, or a person whose `principal_uid` names one; 1.0, A8), the date, and the uid of the record that holds their words |
| `flags` / `flag_note` | the Truth Levels flags on the account as a whole: a non-empty list from `contested`, `superseded` and `retracted`, and a string saying why. A flagged interaction is kept, never deleted |
| `supersedes` | the uid of the pilot note or earlier record this one replaces. Written by the converter (route 2). The replaced record carries `superseded_by` in return |
| `description` | one line for search and listings |
| `member_of` | the owning project; the Studio inbox is the fallback |
| `tags` / `refs` | per core; `refs` usually lists the participants and the source |
| `extraction_scope` | defaults to `argo-private`: records about interactions are private by default |
| `created_by_activation_uid` | per core |

## State Machine

```
active -> archived
```

| State | Meaning |
|---|---|
| `active` | **The only legal birth value.** The record stands. A scheduled interaction is `active` with `occurrence: scheduled`; when it happens, the record is amended in place (`occurrence: occurred`, the date, the roles). |
| `archived` | Recorded in error, or a duplicate of another record. Terminal. Nothing is deleted. Say why in the body. |

## Governance Rules

1. **One thing, one record, one source.** An interaction points at the record that holds the account. It carries a short summary and never a third party's whole message or transcript.
2. **A participant says how we know.** `attended`, `invited`, `author`, `recipient`, `cc`, `bcc` and `mentioned` are different facts. Never promote one to another.
3. **Scheduled is not occurred.** A thing that has not happened is `occurrence: scheduled`, and no participant in it is `attended`. An interaction marked `occurred` is dated no later than today. A scheduled record whose period has ended is a WARN until it is amended to say what happened (1.0, A5, f01569bcd334).
4. **A missing date is stated, and a partial date stays partial.** `occurred: null` needs an `occurred_note` saying why (an ERROR since 1.0, A5; a WARN for a 0.1 record). Never guess a date, and never turn `2026-03` into March 1st: a month is a month and a year is a year. Whether an interaction that occurred is in the future is judged by the first day of its period, and whether a scheduled one is past, by the last day (1.0, A5): a month is compared as a month in every comparison.
5. **The level belongs to the account.** `unverified` by default. `sourced` when the account is a dated primary record held in the Studio and nothing held contradicts it; a summary of items the Studio does not hold stays `unverified`. `confirmed` only when the principal said it in their own words and `confirmed_source` points at the record that keeps them. An agent never marks its own claim confirmed. Since 1.0 (A8, f01569bcd334) `confirmed_by` resolves, through the existing principal identity, to a human principal of this Studio (a `principal` record with `principal_class: human`) or to a person record whose `principal_uid` names one; a person with no such link is a contact, not an authority, and the agent that created the record, any agent and any unresolved actor are refused. The legacy 0.1 value, a founder slug in `confirmed_by`, is read through the principal registry (the active principal records and their `slug_aliases`); a slug that does not resolve is a WARN for a 0.1 record and an ERROR for a new one. No new human gate is added: this is the principal-confirmation rule already set.
6. **Parties are records, or a named gap.** A participant's `party` is a `person` or `company` record. A name with no record yet is `party: null` and is a queue for the unresolved, not a defect. A named group has no party. A party resolves through the current-and-archive context, so a party archived or merged later stays valid history, and a record of any other type is refused (1.0, A7, f01569bcd334).
7. **An introduction has three roles.** Who introduced (`introducer`), who was introduced (`introduced`), and to whom (`introduced_to`). They are three distinct parties: one party never fills two of them (1.0, A7). A chain is several records, followed by query.
8. **No contact details, ever.** No email address and no phone number appears anywhere in the record. The check is the shared privacy rule, `vault/tools/lib/personal_contact.py`, called with no email exception (1.0, A10, f01569bcd334): an email address anywhere and a phone number in an unambiguous shape (a leading `+` and country code, or a national grouping with separators) are ERRORs; a meeting id, a ticket number, a Unix timestamp or a page range is at most a WARN (a bare run of 7 to 15 digits that is not phone-shaped); and **a street address is a WARN shape check: a number, a street word and a place**, never a claim that a thing is an address. The source holds them.
9. **Open items are tasks.** A commitment found in an interaction becomes a task that names the party. This record never holds an action item. The convention (1.0, A9, f01569bcd334): a task made from a commitment lists the interaction uid and each party uid in its `refs`. The task capsule gains no field, and no interaction field points at a task.
10. **Derived views are never stored.** Last contact, "what did we last discuss", "who introduced me to X" and a briefing are computed from these records on request. What counts as having discussed something is the one function named under Roles above (A6).
11. **Nothing is deleted.** A record made in error is archived. Removal goes through the recycle discipline.
12. **Flags travel with the level.** An account that is contested, superseded or retracted keeps its level and gains a flag, with a note. Nothing is deleted (Rule 11).
13. **A pilot note converts by route 2.** A record's type does not change in place (core Rule 4). The converter mints a new interaction record, supersedes the note (`state: archived`, `superseded_by`), re-points every reference to the new uid, and checks the mapping. Convert the companies first, so each participant points at the new company record. No converter ships with this adoption; route 2 tooling is ERM B4's (1.0).

## Validation Checks

Each check is named, and each carries its grade. The generic instance verifier (`check-one`) grades the four generic checks (placeholder survival, sections present, stray mint token, body readable). The checks below are specific to this type. Since 1.0 they run in the OS: `vault/tools/lib/interaction_checks.py`, entry `run_all_interaction_checks(vault, only=None)`, called by `tropo-validate.py`'s "interaction records" section (customer mode included) and by `tropo-check-one.py`'s DISPATCHER row for `interaction`. Mint runs only the generic template tier. The source kit's reference verifier is credited in the Changelog; nothing runs it. A rule 1.0 makes stricter is a WARN for a record stamped `capsule_version: '0.1'` and an ERROR for a new one (see Versions below).

1. `interaction-type-literal` (ERROR): `type` is `interaction`, and the record carries its `uid` (1.0, A11).
2. `interaction-status-enum` (ERROR): `status` is `active` or `archived`, and `state` is `archived` exactly when `status` is `archived`.
3. `interaction-title-present` (ERROR): `title` is present and at most 160 characters.
4. `interaction-kind-enum` (ERROR): `interaction_type` is in the enum.
5. `interaction-occurrence-valid` (ERROR, a WARN for a 0.1 record when a key is missing): `occurrence` and `occurred` are present (1.0, A5); `occurrence` is in the enum, `occurred` is a real `YYYY-MM-DD` date, a real `YYYY-MM` month, a `YYYY` year or null, and `occurred_time`, when present, is a string.
6. `interaction-undated-explained` (ERROR, a WARN for a 0.1 record): an `occurred` of null has an `occurred_note` (1.0, A5: it was a WARN).
7. `interaction-future-not-occurred` (ERROR): an interaction marked `occurred` has a date whose period begins no later than today. A month or year that is under way is allowed.
8. `interaction-scheduled-no-attendance` (ERROR): a `scheduled` interaction has no participant with the role `attended`.
9. `interaction-participants-valid` (ERROR): `participants` is a list (1.0, A11) of at least one participant; each is a map with a name, a `party` key (a uid or null) and a role in the enum; `group` is true or absent, and a group has `party: null`.
10. `interaction-roles-fit-type` (ERROR): each role is one the kind allows (the table above).
11. `interaction-required-roles` (ERROR): the kind's required roles are all present.
12. `interaction-parties-resolve` (WARN): a participant's `party` is not null and resolves, through the current-and-archive union (1.0, A7). A null `party` on a non-group participant is reported here as the unresolved queue.
13. `interaction-party-kind` (ERROR, a WARN for a 0.1 record): a `party` that resolves names a `person` or a `company`, current or archived; a record of any other type is refused (1.0, A7).
14. `interaction-source-valid` (ERROR): `source` is a map (1.0, A11) with `uid`, `where` and a `basis` of `primary` or `summary`.
15. `interaction-source-resolves` (WARN): `source.uid` names a record that exists in the Studio.
16. `interaction-level-valid` (ERROR): `level` is in the enum and `summary` is present.
17. `interaction-confirmed-complete` (ERROR): a `confirmed` interaction has `confirmed_by`, a `confirmed_on` date and a `confirmed_source`.
18. `interaction-confirmed-cites-principal` (WARN): the `confirmed_source` record carries `surfaced_by`, which is where the principal's own words are kept; a `confirmed_source` that does not resolve is a WARN too (1.0, A8; the source verifier was silent there).
19. `interaction-summary-not-sourced` (WARN): `level: sourced` is not paired with `basis: summary`.
20. `interaction-no-personal-contact` (ERROR, with a WARN tier): the shared scan of `vault/tools/lib/personal_contact.py`, called with no email exception (Rule 8; 1.0, A10): an email address anywhere and a phone number in an unambiguous shape are ERRORs; a bare run of digits that is not phone-shaped and a street-address shape (a number, a street word and a place) are WARNs.
21. `interaction-flags-valid` (ERROR): a `flags` list is non-empty and drawn from `contested`, `superseded` and `retracted`; a `flag_note` is a string.
22. `interaction-title-date-first` (WARN): `title` starts with a date, a month or a year (`YYYY-MM-DD`, `YYYY-MM`, `YYYY`) (1.0, A5).
23. `interaction-summary-short` (WARN): `summary` is one or two sentences (1.0, A5).
24. `interaction-scheduled-not-past` (WARN): a `scheduled` interaction's period has not ended before today; a month is past only when the whole month is (Rule 3; 1.0, A5).
25. `interaction-parties-distinct` (ERROR, a WARN for a 0.1 record): no party holds both `attended` and `invited`, and an introduction's `introducer`, `introduced` and `introduced_to` are three distinct parties (Rules 2 and 7; 1.0, A7).
26. `interaction-confirmed-by-principal` (ERROR, a WARN for a 0.1 record): at level `confirmed`, `confirmed_by` resolves, through the principal identity, to a human principal of this Studio or to a person whose `principal_uid` names one; the creating agent, any agent, a contact and an unresolved actor are refused (Rule 5; 1.0, A8).

### Rules and the checks that hold them (1.0, A5, f01569bcd334)

Every rule above and every structural field names the checks that hold it, or says why none can. `CapsulesAndChecksAgree` (the test of f01569bcd334) reads this table: a rule naming a check the library lacks, or a check no row names, fails it.

| Rule | Held by |
|---|---|
| Rule 1, one thing, one record, one source | `interaction-source-valid`, `interaction-source-resolves` |
| Rule 2, a participant says how we know | `interaction-roles-fit-type`, `interaction-parties-distinct` |
| Rule 3, scheduled is not occurred | `interaction-scheduled-no-attendance`, `interaction-future-not-occurred`, `interaction-scheduled-not-past` |
| Rule 4, a missing date is stated, a partial date stays partial | `interaction-occurrence-valid`, `interaction-undated-explained` |
| Rule 5, the level belongs to the account | `interaction-level-valid`, `interaction-summary-not-sourced`, `interaction-confirmed-complete`, `interaction-confirmed-cites-principal`, `interaction-confirmed-by-principal` |
| Rule 6, parties are records, or a named gap | `interaction-parties-resolve`, `interaction-party-kind` |
| Rule 7, an introduction has three roles | `interaction-required-roles`, `interaction-parties-distinct` |
| Rule 8, no contact details | `interaction-no-personal-contact` |
| Rule 9, open items are tasks | none: the commitment convention lives in a task's `refs`, which tropo-check-one checks as a task |
| Rule 10, derived views are never stored | none: a derived view is never a record |
| Rule 11, nothing is deleted | `interaction-status-enum` |
| Rule 12, flags travel with the level | `interaction-flags-valid` |
| Rule 13, route 2 conversion | none: conversion is a tool's act (ERM B4), not a field of the record |
| Required frontmatter, `type` and `uid` | `interaction-type-literal` |
| Required frontmatter, `title` | `interaction-title-present`, `interaction-title-date-first` |
| Required frontmatter, `interaction_type` | `interaction-kind-enum` |
| Required frontmatter, `participants` | `interaction-participants-valid` |
| Required frontmatter, `summary` | `interaction-summary-short` |

### Versions (1.0, AC15 of f01569bcd334)

1.0 declares `compatible_capsule_versions: ['0.1']`: a record stamped `capsule_version: '0.1'` passes check-one's CAPSULE-VERSION against this capsule and is still checked for its required sections (f015f273c38c). **0.1 compatibility is retained by this adoption.** Every rule 1.0 makes stricter, with its grade for a 0.1 record and for a new (1.0) record: A5, `occurrence` and `occurred` required and a null date's `occurred_note` (0.1 WARN, 1.0 ERROR); A7, a party both attended and invited, introduction roles that are not distinct, a party of the wrong type (0.1 WARN, 1.0 ERROR); A8, an unlinked or agent confirmer and a legacy confirmer slug that does not resolve (0.1 WARN, 1.0 ERROR). The WARN-grade rules (title date first, summary length, a scheduled record whose period has ended, the street-address shape, unresolved sources and parties, a confirmed_source that does not resolve) are WARN for both. **The ratchet:** any later tightening of a 0.1 grade is a separately approved migration change; neither a minor-version bump alone nor an assumed all-Studio census changes these grades.

### Known gaps

- A duplicate interaction (the same email recorded twice) is archived by hand. There is no `merged_into` field and no duplicate check in v1.0.
- Recurring meetings are not modelled: each occurrence is its own record.
- Check 13 resolves a party by uid only. A participant who is the same person as a record, under a different name, is a matching question for the person capsule's aliases and is not checked here.
- There is no time-zone rule and `occurred_time` is a free string, so nothing may order two same-day interactions by `occurred_time` (f01569bcd334, Risks).

## §Template (v1.0 companion scaffold, template 1.0; contract at [b933eafb](../../vault/files/b933eafb.md))

The single mint and verifier scaffold is the visible companion [interaction.template.md](templates/interaction.template.md), hash-bound in this capsule's frontmatter. It births at the only legal value `status: active`, with `occurrence: occurred` and `level: unverified`. Everything an author must supply (the kind, the date, a participant, the source, the summary) is a required placeholder, so a minted record stays INCOMPLETE until it says what happened, and the type's checks name each unfilled field: `interaction_type`, `occurred`, `participants` and `source` (1.0, f01569bcd334 AC1; the summary's placeholder is check-one's generic finding). The fenced copy below is the reference rendering; the companion is the one the mint reads.

*Stamped by `mint file --type interaction`; `<<MINT:*>>` tokens only.*

~~~markdown
---
uid: '<<MINT:uid>>'
type: interaction
title: "<<MINT:title>>"          # the date first, then what happened: "2026-08-14 Ada introduces Bob to Cleo"
status: active                   # birth value. active | archived
state: active
interaction_type: "<!-- REQUIRED: email | meeting | call | conversation | introduction | message | mention -->"
occurrence: occurred             # occurred | scheduled. A meeting that has not happened yet is scheduled
occurred: "<!-- REQUIRED: the date as YYYY-MM-DD, a month as YYYY-MM or a year as YYYY (a partial date stays partial), or null with an occurred_note when no date is known -->"
participants:                    # {party, name, role, group}; party is a person or company uid, or null when there is no record yet
  - party: null
    name: "<!-- REQUIRED: the name as the source gives it -->"
    role: "<!-- REQUIRED: author | recipient | cc | bcc | attended | invited | mentioned | introducer | introduced | introduced_to -->"
source:
  uid: "<!-- REQUIRED: the uid of the record this comes from -->"
  where: "<!-- REQUIRED: the place in it: a heading, a line, a timestamp -->"
  basis: "<!-- REQUIRED: primary (the thing itself) | summary (someone's account of it) -->"
level: unverified                # confirmed | sourced | unverified. Unverified is the default
summary: "<!-- REQUIRED: one or two sentences: what happened -->"
member_of:
  - "2d5f9b04" # <!-- OPTIONAL: replace with the owning project; the Studio inbox is the fallback -->
extraction_scope: argo-private   # records about interactions are private by default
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

## What happened
<!-- REQUIRED: the summary in a few sentences. It matches the summary field and holds no contact detail -->

## Sources
<!-- REQUIRED: a link to the record named in source.uid, and to each participant's record -->
~~~

**Leg rules:** `status: active` is the only birth value; `level: unverified` is the default so a minted record never claims more than it has earned; every value an author must supply is a required placeholder, because a wrong default (a guessed date, a guessed kind) would be silent. No other state exists, and none is introduced for a scaffold (1.0, AC1).

## Inheritance

Extends `core.capsule` (ee814120). It is an event, not an entity, so no `entity` rule applies. Governed by the capsule-of-capsules (38c63381), whose rule for a type about people or companies (its v1.2 amendment, f01569bcd334 A12) this capsule's check 20 meets. Pattern exemplars: `note` and `task`, the other `core` instance types, and `person` and `company`, the parties it points at.

## Changelog

| Version | Date | Change | Author |
|---------|------|--------|--------|
| 1.0 | 2026-10-06 | **Adopted into argo-os ship scope** under Mike-locked dev-spec `f01569bcd334` (ERM B2). Amendments, additive at ERROR grade for a 0.1 record: A1 portable; A5 the capsule and its checks agree (occurrence and occurred required, the occurred_note at ERROR, title date first, summary length, a scheduled record that has passed, and the rule table); A6 direct contact defined once in `lib/direct_contact.py`; A7 participants make sense and history stays valid; A8 confirmation is a human principal's act; A9 the commitment-to-task convention; A10 the shared privacy scan with a WARN-tier street-address shape and no email exception; A11 a malformed record is a finding. `compatible_capsule_versions: ['0.1']` (f015f273c38c). The 26 checks run in `lib/interaction_checks.py`, called by tropo-validate and tropo-check-one. Template 1.0 unchanged. Status draft until Mike locks it here (AC15). | argus-a209 |
| 0.1 | 2026-10-03 | Initial proposal, from the ERM pilot. Schema, state machine, template and twenty checks. One rule changed after running the 26 real pilot records through the verifier: an introduction may carry `recipient`, `cc` and `bcc`. Status draft; awaits the principal's lock. Reference verifier: `interaction_verify.py` (in the record kit). | cosmo-c24 |
| 0.1 (revised) | 2026-10-04 | Revised, still a draft, for the Argo crew's design response (f015258c603c): Studio-prefixed filename; partial dates (Rule 4, checks 5 and 7); Truth Levels flags (Rule 12, check 21); a structural phone and email check (check 20, `contact_scan.py`); route 2 conversion (Rule 13) with `supersedes`. Twenty-one checks. | cosmo-c24 |

---

*interaction capsule | v1.0, adopted 2026-10-06 under f01569bcd334, locked by Mike 2026-10-07 at B2's landing | UID 91c8b768f179 | drafted by Cosmo C24 at MindBridge origin cca66f3, finished, tested and shipped by the Argo-OS crew*
