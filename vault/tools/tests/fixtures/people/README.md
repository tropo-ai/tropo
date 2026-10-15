# The people tool's fixture corpus (dev-spec f01506d061f0)

Plain record files. A test copies a folder into the `vault/files/` of a scratch Studio (built from this tree by `support_f015e652f0dc.ScratchStudio`) and runs the Studio's own `tropo-rebuild-index.py --apply`, so the SQLite index the tool reads is always a **real index build**, never one written in the reader's own shape. Nobody, no company and no address here exists: every uid starts `fe`, every address uses the reserved `.example` domain, and the Microsoft-style person ids come from an invented namespace.

## Provenance

`world/fe01*`, `fe02*`, `fe03*` and `fe04*` are **ported from the reference people helper's synthetic fixture** that the spec's Current State names (its 16 parties, 20 interactions, 9 source notes and 5 tasks; the source Studio's commit `48b78db`). The port keeps every uid, name, alias, identifier, affiliation, fact, owner, participant, role, date, level, source and summary, and changes only what this Studio's types require:

- a party is a `person` (15) or a `company` (Halden Capital) record: `title` equals `name`, `status` and `state` are `active`, `principal` is the record's own uid (a company's is its declared ultimate owner, the Studio person who answers for it), owner items drop the denormalized owner name the capsule does not carry, and the reference's self flag is replaced by `principal_uid` naming the Studio's human principal (`fe0600000001`), as the ERM response's ruling on deriving the principal requires;
- every identifier gains its `identifier_sources` entry (issuer, source, date), which the reference did not record;
- an interaction gains `occurrence: occurred`; the reference's two invite-only meetings (`fe0200000011`, `fe0200000020`) carry no occurrence there and are read by it as not scheduled, so they stay `occurred` with the `invited` roles that say only an invitation is on record;
- a source note is a `note`; the principal's own statement (`fe0300000001`) carries `surfaced_by`;
- a task gains `requested_by` and `requested_of`;
- **every contact detail a source note held is redacted** (three directors' work addresses, one sender's address, one personal address and one mobile number): the Studio's contact-detail rule applies to fixtures. The reference's privacy traps (a personal address and number in a source dossier, and its negative-control record) are therefore planted at test time by the phase that tests them, never stored here.

**Scope, and where the files come from.** The 146 formerly private records here state `extraction_scope: ship`; the five principal-registry records (`fe0600000001` in `world/`, `registry-none/`, `registry-two/` and `registry-archived/`, and `fe0600000002` in `world/`) state no scope, and the four `profiles/` files carry no front matter. This tree is copied into every shipped box (the build copies `vault/tools` wholesale) and the build refuses any packed record that states a private scope, so a fixture that states `argo-private` stops the box from building; the first corpus did, and the nightly candidate build refused on 8 October 2026 until the 146 files said `ship` (task `f015c3ff724e`; `test_people_fixtures_packable_f015c3ff724e.py` asks the build's own reader and fails naming any that regress). The corpus was produced by one-time builder scripts that read the reference Studio's files and were never committed, so there is no generator to re-run: **these files are the source**, and a change to a fixture is a change to the file.

The generated `world/` passes the shipped person, company and interaction check families (`lib/person_checks`, `lib/company_checks`, `lib/interaction_checks`) with no ERROR; their WARNs are the deliberate cases below.

## The world (ported)

Northfield is a small software company. **Priya Anand** (`fe0100000001`), its Chief Product Officer, is the principal: her person record names the founder principal `fe0600000001`. **Halden Capital** (`fe0100000003`) owns Northfield and holds two of the five board seats; Odile Marsh is the ultimate owner of that relationship and Tomas Reyes the second. Wen Castellanos (also written "Wen Castelanos"), Ingrid Soderberg, Bram Okafor, Lucia Fenn and Hamid Aziz are the directors. Corin Vasquez introduced Ferdinand Lowe to Odile, who passed him on to Priya. Marisol Quade never met the principal. Gerrit Valdez is an advisor ("Garrit Valdez" is the principal's misspelling); Garrit Vandenberg is a different person. Jules Fagerlund is a colleague; a different "Jules", Jules Fagerberg, appears in a meeting with no record (`fe0200000019`): **the record-less namesake of the `Jules` pair control**. Rosa Pellegrini, Kemal Arslan, Hanna Keller and Ola Brandvold are named in interactions and have no record.

## The extensions (behaviours the reference left untested)

| Record | What it tests |
|---|---|
| `fe0600000001` | the human principal, in the shape `tropo-mint-id.py`'s founder registration writes (minted in a scratch Studio, uid replaced by a fixture uid) |
| `fe0600000002`, `fe0500000052` Rook Halvorsen | an agent principal, and a contact whose `principal_uid` names it: never the human principal |
| `fe0500000001` José García | an accented name (`Jose Garcia` must find it) and an identifier key outside the two 0.1 keys (`crm_id`) |
| `fe0500000002` 李明, `fe0500000003` 王芳 | two unrelated non-Latin names, each with a Latin alias |
| `fe0500000004` Ada Lindqvist | a `Last, First` query (`Lindqvist, Ada`) |
| `fe0500000005` Mara Quist, `fe0500000006` Mara Kvist | a shared identifier held as a list on one side and in another case (`DIR-7781`, `dir-7781`) |
| `fe0500000007` Nils Berg, `fe0500000008` Nils Bergh | a shared work address written in another case |
| `fe0500000010` Tilde Brandt, `fe0500000011` Tilde Brand | a merge as the curation tool installs it: the duplicate archived with `merged_into`, its name and aliases added to the survivor's aliases, its identifier left on the duplicate |
| `fe0500000012`, `fe0500000013`, `fe0500000014` | a merged duplicate (Ines Moreau) whose name an unrelated current person also carries |
| `fe0500000020`, `fe0500000021`, `fe0500000022` | a two-hop merge chain (Pell into Pelle into Per) |
| `fe0500000030`, `fe0500000031` | a merge cycle (Cato Lind and Cato Linde name each other) |
| `fe0500000040` Ruth Okonkwo | archived in error, no survivor |
| `fe0500000041`, `fe0500000042` Sven Aalto | a record with `superseded_by` whose `state` stayed `active`, and its successor |
| `fe0500000050` Oda Brekke | an identifier (`chat_handle: oda.brekke`) that folds to her own name: the basis must be the identifier |
| `fe0500000051` Hedda Strand | an identifier value equal to another record's uid: the uid step comes first |
| `fe0500000060` Northfield | a company with the `self` role |
| `fe0700000001`, `fe0700000002` | interactions recorded against the merged duplicate and against its survivor |
| `fe0700000003` | a meeting set for a future date (`occurrence: scheduled`) |
| `fe0300000010` | the note the extension records cite |
| file names | the extensions use slug-prefixed names (`<slug>-<uid>.md`), the ported records bare `<uid>.md`, and the non-Latin names `<uid>.md` (no slug): both resolve through `lib/governed_path` |

## The principal registry variants

Each is its own small Studio (the bootstrap's genesis records plus these files):

- `world/`: the principal registered, one person record names it;
- `registry-none/`: the principal registered, no person record names it;
- `registry-two/`: two person records name it (`Priya Anand` and `P. Anand`);
- `registry-archived/`: the principal registered, its current person record, and an archived duplicate (`fe0500000071`, merged into it) whose `principal_uid` still names the principal: never counted or named as the principal (Talos T110's MR6);
- `registry-seed-only/`: no human principal at all; a person names the shipped seed `4b6e2c8a`, which the test copies in from this tree's `vault/files/` so the seed is the real shipped record.

## The answers layer (phase 2: AC5 to AC8)

`answers/` (44 files) is copied ON TOP of `world/` into one more Studio, so `world/` and phase 1's claims about it stay as they were. World plus answers passes the shipped person, company and interaction check families with no ERROR (43, 4 and 44 records checked).

| Record | What it tests |
|---|---|
| `fe0800000001` Leif Sandberg, `fe0900000001`, `fe0900000006` | AC5: introduced to two other people, never to the principal (the answer says whom) |
| `fe0800000002` Mira Holt, `fe0900000002`, `fe0900000003` | AC5: introduced to Lucia, then by Odile to the principal: Lucia is not Odile, a gap, never joined |
| `fe0800000003` Noor Haddad, `fe0900000004`, `fe0900000005` | AC5: two introductions to the principal, one undated: two chains, oldest first, the undated last |
| `fe0800000004` Oskar Brenn | AC5: only copied (cc) on someone else's introduction: no introduction of him |
| ported `fe0200000001`, `fe0200000002` (Ferdinand Lowe), `fe0200000009` (Marisol Quade) | AC5: the reference's two-step chain and a single step |
| `fe0800000010` Elin Varga, `fe0900000010` to `fe0900000013` | AC6: direct in both directions, and copied on in both directions; AC7: owners on a person, one contested, written second-rank first so the ranking is the answer's and not the file's |
| `fe0800000011` Saga Lindholm, `fe0900000014` | AC6: only a meeting set for a later date |
| `fe0800000012` Tove Rasmussen, `fe0900000015`, `fe0900000016` | AC6: one day, two emails whose `occurred_time` order disagrees with their uid order |
| `fe0800000013` Uma Bergstrand, `fe0900000017`, `fe0900000018` | AC6: a month-only meeting beside a day inside that month |
| `fe0800000014` Vik Dahlgren, `fe0900000019`, `fe0900000020` | AC6: a month against a later month |
| `fe0800000015` Wim Faber, `fe0900000021` to `fe0900000024` | AC6: A = 2026-03-02, B = 2026-03, C = 2026-03-29, and an undated D |
| `fe0800000030` Tidewater Capital | AC7: a handover (the old ultimate owner flagged superseded), a contested second owner |
| `fe0800000031` Lakeshore Ventures, `fe0800000020` Petra Ilves | AC7: a retracted ultimate owner beside the current one, and a departed second owner (every affiliation former) |
| `fe0400000006` to `fe0400000012` | AC8: a whole-word name match (`Ask Priya Anders ...`), a substring that is not a word (`Priyanka`, `Odilette`), a status a capsule variant marks terminal (`accepted`), a linked company task, a closed task whose state is still active, a guess by an alias of five letters (`Brief Odile ...`), an alias shorter than five letters that must not match (`Call Wen ...`), and `fe0400000013`, a **HAND-EDITED record** that deliberately breaks the task capsule's pairing law (`state: archived` with `status: new`; no real writer produces it, and its own Intent says so) so the rule "its state is active" is tested on its own |
| `fe0400000015` | AC8 (Talos T110's ruling 4): a task whose `refs` name the merged duplicate Tilde Brand (`fe0500000011`): never Tilde Brandt's own; brought in, labelled `recorded_against` the archived party, only with `include_archived` |

## The unresolved queue (phase 3: AC13)

`queue/` (4 interactions) is copied on top of `world/` and `answers/` into its own Studio. `profiles/` is not a record folder: the tool reads it only when `--profiles <dir>` names it (the reference's profiles folder, ported; a stub profile is a profile file with no content).

| File | What it tests |
|---|---|
| `fe0910000001` | the name Kemal Arslan spelled a second way (`kemal arslan`): one entry, both spellings; a `group: true` participant (`The Okafor family`): never listed |
| `fe0910000002` | `Ruth Okonkwo` (an archived record) and `Tilde Brand` (a merged duplicate) without a party: they resolve, never listed; `Bergstrand`, a unique partial name of Uma Bergstrand: listed with her as a possible match, never merged |
| `fe0910000001` to `fe0910000004` (Dagny Holm, Edda Lund) | the ranking: Dagny sits in three interactions from one source, Edda in two from two sources, so a queue ranked by interactions first would put Dagny above Edda |
| `profiles/ola-brandvold.md` (empty) | a stub for a name already in the queue: the same entry, with the stub named (the reference's `ola.md`, renamed to its full slug so it keys to the person's folded name rather than a first-name guess) |
| `profiles/rosalind-pike.md` (empty) | a stub alone: an entry with no interaction, ranked last |
| `profiles/gerrit-valdez.md` (empty) | a stub for a name that has a record: never listed |
| `profiles/priya-anand.md` (`Notes.`) | a profile with content: not a stub |

Two names tied on counts are the world's own: Hanna Keller, Jules Fagerberg and Ola Brandvold each sit in one interaction from one source, ordered by folded name.

## What a chain step is (phase 4: AC5, Argus A212's ruling, evt 2486)

`chains/` (10 files) is copied on top of `world/` into its own Studio. Every record was **born through the real minter** (`tropo-mint-id.py`, in a scratch Studio), filled, and given a fixture uid (the precedent of `fe0600000001`); the scratch Studio's `member_of` (its own inbox project, which does not exist here) was dropped, as no fixture record carries one. The ruling: every counted step introduces X; "(or the next link)" names X at each link.

| Records | What they test |
|---|---|
| `fe0a00000001` Dana Okoye, `fe0a00000002` Alex Varnum, `fe0a00000003` Vesna Kolar; `fe0b00000001`, `fe0b00000002` | **Fixture A**, the admissible two-step chain: Dana introduces Vesna to Alex (2026-03-01, sourced, primary), then Alex introduces Vesna to the principal (2026-04-10, unverified, summary). The answer is that chain, oldest first, no gap |
| `fe0a00000011` Dana Pryce, `fe0a00000012` Alex Moen, `fe0a00000013` Rafe Halloran; `fe0b00000011`, `fe0b00000012` | **Fixture B**, Metis's case, a NEGATIVE fixture: Dana introduces the PRINCIPAL to Alex, then Alex introduces Rafe to the principal. The answer is one step; Dana's introduction is neither in the chain nor a gap, and nothing names Dana |

## The briefing (phase 4: AC9, Talos T110's rulings)

`brief/` (2 files, born through the real minter as `chains/` was) is copied on top of `world/` into the `brief` Studio. The world already holds the reference's board case: Northfield's five directors (Wen Castellanos, Ingrid Soderberg, Bram Okafor, Lucia Fenn, Hamid Aziz), each seat on the holder's own record (the company capsule's rule 8), the two Halden seats carrying `represents: Halden Capital (inference, Unverified)`, printed exactly as recorded.

| Record | What it tests |
|---|---|
| `fe0a00000031` Ilse Dunmore | a board seat ("Board member") at "Northfeld", which resolves to no company record (the resolver can only call it close to Northfield): never silently left off a board, always named under what is not known |
| `fe0b20000001` | AC12's "a level note": Ilse's email to the principal carries the interaction capsule's `level_note` (what the level covers and what it does not), which rides with the statement into the object and the text |

## AC12's coverage

`CorpusAndPortability` holds the map (`COVERAGE` in the test file): each behaviour AC12 lists, the fixtures that carry it (a stored record by folder and uid, a profile by file, or a record built at run time by the builder that makes it) and the test that asserts it. The reference's 21 cases and its negative control are ported there as facts on the answer objects (`test_the_reference_cases`); the scale generator and its measurement live there too (`--measure-scale`, never run by the suite).

The `brief-planted` Studio adds three records built from parts at run time, never stored: a direct email from Wen Castellanos whose summary holds a phone (the briefing must refuse, naming that record and field); the reference's dossier note `fe0300000008` with the personal address and mobile it held (the reference's AC20: they never reach a briefing, because no answer reads a note); and Tor Ekberg, a legal record (the person check families pass it) whose observer seat's `represents` string says it was inferred: printed exactly as recorded, never parsed into a label (Metis's settlement, relayed by Talos T110).

## A known limit of the name fold (pinned, not a guarantee)

Names are compared folded: NFKD, case folding, and the nonspacing and enclosing combining marks dropped, as AC2 says ("drop combining marks for comparison only"). Some scripts carry meaning in nonspacing marks, so two different names that differ only there compare EQUAL: an Indic **virama** (अन्ना and अनना fold together) and a Thai **tone mark** (แม่ and แม fold together). The resolver can then answer MATCH where the names differ. Spacing marks (the Indic vowel signs) are kept. `IdentityResolvesWithItsBasis.test_a_known_limit_virama_and_thai_tone_marks_fold_together` pins this behaviour; if the fold changes, that test and this paragraph change with it.

Two things are built by the tests at run time, never stored: a record written after the index is built (so it is not in the index), and a record edited after the index is built (so the index is stale for it).
