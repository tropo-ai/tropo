# The extraction and curation fixture corpus (dev-spec f0151e47e6f6)

Plain record files. A test copies a folder into the `vault/files/` of a scratch Studio (built from this tree by `support_f015e652f0dc.ScratchStudio`) and runs the Studio's own `tropo-rebuild-index.py --apply`, so the index the tools read is always a real index build.

## Provenance

**Invented.** Every name, organization, place and identifier here was made up for these tests, modelled on the shapes the ERM pilot met (shared directory ids written in another case, an accented spelling, a short form held as an alias, a merged duplicate, a summary standing in for a meeting) and on none of its content. Every uid starts `fc`. No address or phone number is stored: the one contact detail the card test needs is planted at test time and never written here. A Studio's real-data cases are that Studio's to run; this corpus does not stand in for them.

Every file states `extraction_scope: ship`, as the people fixtures do (task `f015c3ff724e`): this tree is copied into the shipped box, and the build refuses a packed record that states a private scope. What the tools write in a Studio (a statement note) is private by default; these fixtures are not records of any Studio.

## `curation/` (stage 1: AC6 to AC9)

| Records | What they test |
|---|---|
| `fc0600000001` Wren Ashdown | the human principal (`principal_class: human`, `name` and `slug_aliases` as a principal record carries them) |
| `fc0100000001` Wren Ashdown | the principal's person record, linked by `principal_uid`: the principal pair, never a merge candidate and never merged |
| `fc0600000002` Quill | an agent principal: its slug is refused by the principal-act gate |
| `fc0600000003` Ilse Marrow | a second human principal: a note she surfaced does not cover Wren's confirmation |
| `fc0100000002` Pell Ostrander | a contact (no `principal_uid`): refused as an actor; a live record to confirm |
| `fc0100000010`, `fc0100000011` | two people sharing `directory_id`, written in another case |
| `fc0100000012`, `fc0100000013` | equal names once folded (Mirela Szabo, Mirela Szábo) |
| `fc0100000014`, `fc0100000015` | an alias each, equal once folded |
| `fc0100000016`, `fc0100000017` | the second record's alias is the first record's name |
| `fc0100000018`, `fc0100000019` | the first record's alias is the second record's name |
| `fc0100000020`, `fc0100000021` | merge pair M1 (Sabine Okoro into Sabine Okoro-Ellis): a shared `crm_id`, facts, an affiliation and an owner on the duplicate, no namesake |
| `fc0100000030`, `fc0100000031`, `fc0100000032` | merge pair M2 (Lior Brandvik into Lior Brandvik-Stahl), and an unrelated Lior Brandvik |
| `fc0100000040`, `fc0100000041` | a record archived in error (no survivor) and a live near-namesake |
| `fc0100000050`, `fc0100000051` | a pair already merged as the curation tool installs it |
| `fc0100000060` Ottoline Fairweather | the card subject: every weakness kind (unverified, summary-basis, uncited, undated), a contested and a retracted statement, a strong line |
| `fc0200000001`, `fc0200000002` | two companies sharing `registry_no` |
| `fc0300000001` | Wren's statement (`surfaced_by` names her principal record) |
| `fc0300000002`, `fc0300000003` | working notes and a dossier summary, neither surfaced by a principal |
| `fc0300000004` | the agent's own note (`surfaced_by` names Quill) |
| `fc0300000005` | Ilse's statement |
| `fc0300000006` | Wren's statement about the summary meeting (`refs` names it, so it covers it) |
| `fc0700000001` | an email recorded against the M1 duplicate's uid, kept after the merge |
| `fc0700000002` | a meeting known only from a summary (`basis: summary`), with two participants no record holds: Rosalind Vey, and "Ottoline", a possible match of Ottoline Fairweather that the queue names and never links |

`fc0100000060` is deliberately not a valid person record: its `facts[2]` has no `source` (the uncited line), which the person checks name.

## `conversion/` (stage 2: AC10 and AC11)

Unlike `curation/`, this folder is laid out as Studio paths: the test copies the whole tree into the root of a scratch Studio (`vault/files/`, `agents/`, `boards/`, `docs/`, `data/`, `vault/events/`, `vault/lists/`), builds the index once and makes the Studio a git repository with one commit, so route 2 meets references at every depth and on every surface it promises. Uids start `fc08`. No contact detail is stored: the one phone number a refusal needs is planted in a manifest at test time.

| File | What it tests |
|---|---|
| `vault/files/ada-quillfeather-fc0800000001.md` | an older note about a person, converted to a `person` (a note is superseded by `state` and `superseded_by`); cited as evidence by Tamsin's fact |
| `agents/wren/notes/brackwater-salvage-fc0800000002.md` | an older note about a company, kept in an agent's subfolder, converted to a `company` |
| `vault/files/corin-vell-fc0800000003.md` | a typed person re-minted by route 2 (superseded by `status` and `state` together); the people tool sees him before and after |
| `vault/files/2026-09-12-corin-and-tamsin-at-the-quay-fc0800000010.md` | an interaction whose participant names Corin: an ordinary mutable reference |
| `vault/files/tamsin-oake-fc0800000020.md` | a current person whose fact's `source` cites the Ada note: an evidence reference, retained byte for byte |
| `vault/files/harbour-survey-spec-fc0800000030.md` | a locked spec naming the Ada note: a locked carrier, retained byte for byte |
| `vault/files/call-ada-about-the-survey-fc0800000040.md` | a task whose `refs` names the Ada note: the ordinary mutable reference of the three-reference fixture |
| `agents/wren/notes/wren-journal-fc0800000050.md` | a governed note in a subfolder: a nested `refs` list and two body links |
| `vault/files/wren-statement-fc0800000070.md` | the principal's statement (`surfaced_by`): an evidence record, whose content keeps citing what it cited |
| `vault/files/fc0800000080.md` | the human principal |
| `vault/files/odile-brask-fc0800000090.md`, `vault/files/odile-brask-note-fc0800000091.md` | a current person and a note of the same name: converting the note collides |
| `vault/files/superseded-note-fc0800000092.md` | a note already superseded: converting it again is refused |
| `vault/files/archive-2025/old-roster.md` | a plain file in a subfolder of `vault/files` (no index edge names it) |
| `boards/harbour/weekly.md` | board prose and a link (no index edge names them) |
| `docs/harbour/deep/overview.md` | a nested docs page with no frontmatter |
| `data/harbour/crew-map.yaml` | a nested, non-markdown text file whose nested YAML list names a party |
| `vault/events/survey-events.jsonl` | an append-only event stream: a protected carrier, retained |
| `vault/lists/fc0800000060.jsonl` | a list's rows: a protected carrier, retained |

## `extraction/` (stage 3: AC1 to AC3, AC12; leg 1)

Laid out as Studio paths, like `conversion/`: the test copies `vault/files/` and `external/` into the root of a scratch Studio before its one index build. `cache/` and `manifests/` are not copied: `cache/` holds the text an extraction cache would hold, planted at test time beside a planted stand-in for the Office file it came from (the corpus stores no binary), and `manifests/` holds drafted manifests. Uids start `fc09`. No address or phone number is stored. Every name, place, directory id and reference here is invented; the shapes are the ones the ERM pilot met (directory ids written in another case, `Last, First` calendar names, pasted threads with nested quotes, times on one day, partial dates) and none of its content. `read`'s line rules are written from these files and from nothing else (ruling 2 of `f015084d94a3`).

The source records carry the fields `read` and the Studio's body reader (`lib/orient_stage_c.StudioBodyReader`) use: `type`, a working copy's `derived_from`, an external artifact's `source_path`. They are not complete records of their capsules (no folder project, no hashes, no sizes): `read` does not check a source's capsule, and nothing here claims they would pass one.

| File | What it carries |
|---|---|
| `vault/files/dami-okafor-fc0901000001.md` | a person whose directory id the dossiers write in upper case and the stub profile in lower case; named `Okafor, Dami` (`Last, First`) everywhere |
| `vault/files/marguerite-lysle-fc0901000002.md` | a person the dossiers spell `Lisle`: close to the record, never the same name |
| `vault/files/ines-calloway-fc0901000003.md`, `vault/files/ines-calloway-fc0901000004.md` | two people with one name: a name alone cannot choose between them |
| `vault/files/saltmarsh-survey-dossier-fc0902000001.md` | a working copy: an `Author:` line; a date outside the timeline (`Prepared:`); an accented word before the first id (offsets are characters, not bytes); a sentence that asserts facts as settled (AC1's dossier: a draft still claims nothing above `unverified`); a signature that quotes a person's pronouns, `(she/her)` (the one way a draft states pronouns); directory ids in a list; a timeline with two times on one day, a month, a year and two undated lines; a pasted thread whose top message has a direct `To:` beside a `Cc:` that holds a `Last, First` name and a group marked `(group)`, a quoted reply (`> `) and a reply quoted inside it (`> > `), each with ids and references |
| `vault/files/quay-meeting-dossier-fc0902000002.md` | a working copy: a date in its heading; `Organizer:` and `Attendees:` with `Last, First` names and the group; transcript speaker lines with three times on one day; a timeline with two times on one day and an undated line; a forwarded note quoted with `>>`, in which the party copied on the saltmarsh thread is the direct recipient, and whose `Cc:` names one person twice (each occurrence has its own offsets) |
| `vault/files/profile-stub-okafor-fc0902000003.md` | a stub profile: one directory id in lower case, no timeline and no header line |
| `vault/files/pier-walk-summary-fc0902000004.md` | a summary written afterwards from memory: an `Author:` line and one month-dated line; the source the negative manifest marks sourced |
| `vault/files/*-docx-fc0902000011.md` to `-fc0902000014.md` | the external-artifact projections the four working copies derive from; their Office files are never stored and nothing is cached, so reading one is refused by the reader (`EXTRACT_CACHE_UNSYNCED`) |
| `vault/files/harbour-call-notes-txt-fc0902000005.md`, `external/harbour-call-notes.txt` | an imported text file, read through its governed record (`imported-text`): attendees, speaker lines and a timeline; its projection body holds a decoy reference that `read` must never report |
| `vault/files/missing-call-notes-txt-fc0902000006.md` | an imported text file that is gone: refused by the reader (`SOURCE_TEXT_UNAVAILABLE`), never answered from the projection body |
| `vault/files/quay-minutes-docx-fc0902000007.md`, `cache/quay-minutes.txt` | an Office file whose extracted text is cached and current (both planted at test time): read through its governed record (`extracted-cache`); a decoy in the projection body |
| `vault/files/pier-minutes-docx-fc0902000008.md` | an Office file whose cached text came from an earlier revision (planted at test time): refused as stale (`EXTRACT_CACHE_UNSYNCED`) |
| `manifests/summary-marked-sourced.yaml` | a negative: an interaction drafted from the summary above, marked `sourced` with `basis: summary` (AC1 refuses it; leg 1's phase B) |
