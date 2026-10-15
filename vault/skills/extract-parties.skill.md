---
skill: extract-parties
name: extract-parties
type: how-to
purpose: Read a dossier already in the Studio and draft people, companies, interactions and tasks from it as a manifest the principal reviews; drafts only, never confirmed
when: A principal hands you a dossier, meeting notes or a pasted thread that is already a governed record in the Studio and asks who is in it, to pull the people out of it, or to draft records from it.
mode: inline
params:
  - source-uid
uid: f0153ac16e50
status: active
owner: talos
created: 2026-10-10
created_by: talos-t116
modified: 2026-10-10
modified_by: talos-t116
governed_by: a7c3f489
capsule_version: '1.5'
extraction_scope: ship
schema_version: 2
trigger_description: 'Reach for this when you are asked to draft person, company, interaction or task records from a source that is already in the Studio. The tool reads the mechanical part exactly (ids, dated lines, header, attendee and speaker lines); you draft the rest as a manifest; plan validates it whole; the principal reviews the plan; apply writes drafts only; verify checks the records. Nothing it writes is confirmed.'
tags:
  - extraction
  - drafts
  - principal-review
refs:
  - f0151e47e6f6
  - f015b763dae8
---

# extract-parties: from a dossier to reviewed drafts

Use this when a principal gives you a dossier, meeting notes or a pasted thread that is already a governed record in the Studio, and wants the people, companies, meetings and commitments in it drafted as records. You read it exactly, draft a manifest, and let a person decide. Everything you write is a draft: a person or company is born `proposed`, an interaction `unverified`, a task `new`, all private. Raising any of that is the principal's act, never yours.

## What is mechanical, and what needs judgment

**Mechanical (the tool does it, exactly as written, and infers nothing):** `read` returns the directory ids and references (never case-folded), the dated timeline lines (a month stays a month, an undated line stays undated), and the header, attendee, author and speaker lines, each with its character offsets. It resolves no name and links no record.

**Judgment (yours, drafted in the manifest, and reviewed):** who is who; a role, a relationship, an affiliation; whether a participant is a group; which line is a commitment; what a fact is worth; whether two names are one person. When the source does not say, you do not say. Put your doubt in the entry's `review` note (it is never written to a record).

## Steps

1. **Read the source.** `python3 vault/tools/tropo-extract-parties.py read <source-uid>`. The source must be a governed record (a working copy, or an imported or extracted text through its governed record). A path or a name is not a source.
2. **Draft the manifest** (YAML): `batch` (run id, your executive name, scope private, and `principal` when you draft any task: the human principal who reviews it), `sources`, `parties` (people and companies), `interactions`, `tasks`. Give each entry a `key`; refer to an entry of the same manifest as `@<key>`, to an existing record by its uid. A participant is written as the name the source gives. Write a link to an existing record only when the people tool's resolver answers MATCH; leave the rest for the plan to list.
3. **Plan it.** `python3 vault/tools/tropo-extract-parties.py plan <manifest>`. The plan validates the whole manifest before anything is written and lists every refusal, each naming its entry and key. A valid plan prints what apply will create, each participant's resolution (a MAYBE, an AMBIGUOUS name or a NONE is left unlinked, kept and listed with its candidates), how many tasks are asked of the principal, and the mint order. Correct each refusal and plan again.
4. **Hand the plan to the principal.** Show the plan and the unresolved list. Do not apply on your own word: the principal reviews it.
5. **Apply, when the principal has said so.** `python3 vault/tools/tropo-extract-parties.py apply <manifest>`. It plans again, births each record through the typed minter, and writes a receipt under the run id. A failed run undoes only what it can prove it wrote; run the same manifest again to resume.
6. **Verify.** `python3 vault/tools/tropo-extract-parties.py verify <run>`. It reads the receipt and the snapshot stored in it, checks each record field by field, and prints how many entries it covered. A coverage of zero is a refusal, never a pass.

## What is never written

- Nothing here confirms, merges or guesses. A draft never claims more than `unverified`; no `confirmed_by`, `confirmed_on` or `confirmed_source`; no status above `proposed`; no scope other than private.
- A source marked a summary is never marked `sourced`.
- A fact, a role or a task text is never a third party's phone number or email address: the shared contact scan refuses it at plan time, naming the field. Do not copy contact details from a source.
- A pronoun is written only as a quote that appears byte for byte in the source.
- A task is asked of the entity its entry names or, when it names none, of the principal. It has no owner unless the manifest names one, and never takes one from who spoke. It is never created without its source.
- A name that is not a MATCH is never linked to a record by a guess. Duplicates are the principal's to merge (`tropo-curate.py duplicates`, then `merge`), and the principal's to confirm (`confirm`).

## Success

`verify` prints `VERIFIED` and a covered count equal to the number of entries you drafted; the plan's unresolved list, kept in the receipt, has been shown to the principal; and nothing in the Studio claims more than a draft. If `verify` refuses, it names the entry, the record and the field: correct the cause with the principal, never by editing a receipt.
