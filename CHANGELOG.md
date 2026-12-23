# Changelog

All notable changes to Tropo are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.107.0] - 2026-12-23

### Added
- Projects can record facts against dated source lines, retain earlier values and show who checked the current value. A changed value needs a fresh check.
- Ask for a recorded answer by its question or identifier. The answer includes the supporting evidence available to the reader.
- A guide to keeping and checking project facts ships with Tropo. New Studios point agents to it from `AGENTS.md` and `CLAUDE.md`. On upgrade, the owner can review and approve the proposed changes to those files.
- Excel readings include cell addresses and values. A reading that contains only labels is marked incomplete.

### Changed
- Filing reads supported documents immediately and reports incomplete readings. Before rereading older spreadsheets, the agent explains the scope of the operation.
- Project filing skips a generated release board at the project root and keeps a person's own page of the same name eligible for filing.

### Fixed
- Facts and decisions now recognize a project by name even when it contains an imported folder of the same name. If several visible projects still match, the command asks for a project ID.
- The validator can find its own library when another tool loads it from a different folder.
- The index repair command displays help and rejects unknown options without starting a repair.

### Known with this release
- Recording a claim does not settle disagreements between sources or replace a project decision. Check which version the evidence supports.
- The development Studio’s release board generator and page do not ship.

## [1.106.0] - 2026-12-18

### Studio upgrades
- The upgrade diagnostic explains failures and allows Obsidian to update its workspace while the check runs.
- Upgrades preserve your Studio’s readable-filenames setting, including an explicit opt-out or an absent file.
- If you installed the night job, run its installer again after upgrading to set `TROPO_STUDIO_PRIMARY` to your Studio’s main folder.

### Added
- The Start a Project guide walks agents through creating a charter and a to-do list. It asks how you’ll know the project worked and uses goals you already supplied.
- New Studios give titled records readable filenames such as `budget-review-<id>.md`. Ask your agent to run `tropo-readable-filenames.py status`, `enable` or `disable` to check or change the setting.
- Task closure reports each criterion under `## Verification` as passed, not yet met, not applicable or unchecked. A pass requires a separate reviewer’s recorded evidence for that task and review round. Missing evidence triggers a warning and leaves the criterion unchecked.
- Startup status shows how long open requests have waited. A watch can adjust its polling interval. A 30-minute warning requires evidence that both agents are running.
- A successor receives a startup baseline even when some records are withheld. The baseline identifies the omissions.

### Changed
- Crew messages, broadcasts and acknowledgements report `SENT (on origin/main)` after delivery or `NOT SENT` with a reason.
- The download omits three internal release-board files. Updates preserve existing copies and edits.
- A project’s own marked charter is filed without a decision check. Other README files still follow the usual checks.

### Fixed
- Startup status handles a Studio that has never run a pipeline.
- Projects created with `tropo-project.py new` accept imported files.
- An agent’s private working copy refuses writes when it belongs to another Studio.
- The first recovery message after an agent’s birth follows the delivery process.

### Known with this release
- A Studio with the older unversioned filename setting warns at startup until the owner chooses whether to enable readable names. Neither choice renames existing files.
- Include `vault/events/00-events.jsonl` in the first commit to your private remote. Without it, the first birth reports `NOT SENT` and names the event.
- Reviewer names are unauthenticated. A helper started by the sole agent in a Studio leaves criteria unchecked. Reopening a task by hand does not start a new review round.
- The close check reads `## Verification`. Older tasks that use `## Acceptance Criteria` receive a notice and no pass.

## [1.105.0] - 2026-12-09

### Studio upgrades
- An existing v1.104 Studio gets this release's updates through its own agent. One message shows every edit in full and asks once; nothing else changes, and a decline changes nothing.

### Added
- A project keeps a decision list: each decision has an owner, a status and the day it was accepted. Record and read it with `tropo-project.py decisions`. A project's decision binds that project only; making one Studio-wide is a separate decision.
- Propose a change to a decision. The proposal sits beside the accepted decision, quotes the line that prompted it and reaches the decision's owner; the accepted decision is never changed by a proposal.
- Approve or decline a proposal. Approving replaces the decision in one step with the evidence attached; declining keeps the old decision and records why. The tool accepts the owner by name and refuses any other name without changing anything.
- A file filed into a project is marked unchecked until an agent checks it against the project's decisions. Every source reads as unchecked, checked or unreadable, so a check that found nothing is different from a check nobody ran.
- Dates are read from pasted emails and meeting transcripts, so an old email cannot overturn a newer decision. A deadline or a “maybe” is never read as the meeting's date, and an unknown date is never treated as old. A proposal from a source older than the decision is saved with a warning the owner sees.
- A meeting transcript or inbox note in which a choice was made proposes a new decision for its owner, including the first transcript in a brand-new project. It takes effect only when the owner accepts. Action items stay with tasks.
- Each approval or decline leaves a change event that can be followed later. A hand edit to an approved decision is flagged, and a receipt never hides a later proposal.
- A file placed in a project folder by hand, without being filed, is named when the project is continued and in the Studio's start-up status, with the command that files it. Nothing is refused.

### Changed
- `CLAUDE.md` and `AGENTS.md`, the two files every agent reads first, name the project tool and the check that follows filing. The project board redraws after every record, proposal and check.

### Fixed
- The decision list no longer loses updates. Eight agents writing at once keep all eight updates; before this release one survived.
- The reader no longer stops early or refuses without saying why when it reads and quotes a new file.
- A file dropped into a project's inbox is filed when you talk to the concierge. In v1.104.0 it was not, so a transcript left there was never checked.
- A Windows download of v1.103.0 or v1.104.0 could not be opened because some file paths were too long. Paths in the package and after a normal rebuild now stay within Windows' limit, a new project with a long title gets a shorter folder name, and the build refuses any package that would break the limit. Existing project folders are not renamed.

### Known with this release
- Checks of who inside a Studio may see a decision or a source are not part of this release's ship bar. What is built stays.
- An approval that is interrupted and then retried can lose its change events. Resuming an interrupted upgrade is not covered.
- In 2 of 20 rehearsal runs an agent skipped the post-upgrade diagnostic step, and the Studio's start-up status still names the missing section.
- When two new files disagree about the same decision, small models sometimes tell the person the files disagree, or propose from only one of them, instead of proposing both. In acceptance testing this case passed 7 of 10 runs against a bar of 4 of 5 per set; no decision was changed wrongly in any run. A fix is planned for the next release.

## [1.104.0] - 2026-12-05

### Studio upgrades
- The index rebuild skips local scratch copies in `.tropo/flags/`. An upgrade saves its apply receipt in the Studio and records the release version in that receipt.
- Valid digit-only identifiers from older Studios remain readable. New identifiers avoid number-shaped values that YAML can interpret as numbers.

### Added
- Keep a project's working files, sources and current direction together on its local board. Project starts save confirmed responsibilities, deliverables and dates under “Where things stand”; a proposed helper or reminder is not recorded as active work.
- Bring explicitly named files into a project and file them in the same call. Found files, descriptions and folders are previewed and move only after confirmation of the exact set.
- Review returned files as revision candidates through the normal project workflow. Explicit decisions retain identity and provenance; an uncertain match or interrupted operation remains visible instead of silently replacing work.
- Look up local evidence through one viewer-checked route: search, title and path lookup, numbered reads, visible graph neighbours and citations rechecked against their sources.

### Fixed
- File-movement recovery distinguishes a recorded move from a current registration. Inferred completion requires the reserved destination still to be the journaled file; legitimate in-place edits do not erase that proof. Genuinely unknowable attempts can be closed as unresolved only at the person's explicit direction, without moving or deleting their files.
- Current registration requires current content evidence. Stale fingerprints name the existing activation or repair route; observations elsewhere do not silently become the file that was brought.

## [1.103.0] - 2026-10-15

### Added
- Three record types: a person, a company, and an interaction, which is something that happened between them, such as a meeting. Each statement says how sure it is and where it came from, and a fact you confirm keeps its source and cites your own words. None holds personal contact details. `tropo-mint-id.py --list-types` lists them.
- Ask your Studio about the people you work with. `tropo-people.py` answers who someone is, who introduced you, what you last discussed, who owns the relationship and what is open, each with the records behind it. `brief` puts the answers on one page. Nothing in this release reads a mailbox or a calendar.
- Record types of your own. One command starts a draft type under your Studio's prefix; you test it in scratch, lock it, and mint from it. A draft mints nothing real. After an upgrade, regenerate the mint registry once.
- Bring files in as one batch with `tropo-import-batch.py`. `plan` checks the whole manifest and writes nothing; `apply` writes each file's record and keeps a receipt; `verify` holds the stored copies to that receipt; `refresh` re-renders one record from its source.
- Draft people, companies and meetings from a document already in your Studio with `tropo-extract-parties.py`. It reads the document exactly as written and infers nothing; everything it writes is a draft marked unverified.
- Tidy people and company records with `tropo-curate.py`. It lists records that may be the same party and says why, and it never merges them by itself. Merging and confirming are yours: the tool refuses both to an agent.
- Turn older notes into typed records with `tropo-convert-notes.py`: `plan`, `apply`, `verify` and `rollback`. A record's type never changes in place; the new record says what it replaces and the old one says what replaced it.
- After an upgrade, `tropo-post-upgrade-diagnostic.py` runs the Studio's own instruments on a disposable copy and prints one verdict and a receipt. Step 9 of the update walk adds three short exercises on that copy.
- A release plan has its own page under `boards/releases/`. The commands that change what the page shows refresh it; a failed refresh stays visible and does not undo the write.
- The box ships a `.gitignore` that keeps per-machine files out of your first commit. On an upgrade, `tropo-git-defaults.py` reports the new default rules, writes them only with `--apply`, and never changes a line you wrote.
- `tropo-commit.py` warns when a commit changes a file the box ships, because the next upgrade replaces it. It never refuses.
- One governed list of accepted test failures, read with `tropo-accepted-failures.py show`.

### Changed
- **A file you import is private by default.** Until this release an ordinary import was marked `external`, which a publish to a team vault would send. A publish now holds private records back and prints which ones. A batch entry that is not private needs `--confirm-public`. There is not yet a one-step way to include a private record in a publish.
- An established agent that uses the Studio's boot extension boots and resumes from one view: who it is, its predecessor's letter, its next work, what the boot did, its memory and its tools. A retiring agent's close and memory fold record which steps finished, so an interrupted one is finished and not repeated.
- A new Studio's agent starts from its own Studio's instructions and reads the Studio's standing directives at one named step. That step names both of its reads, memory first and then the standing directives, and the agent follows only the active directives, even in an upgraded Studio that kept its v1.102 boot extension. `tropo-validate.py`, run with no flags, no longer fails a new Studio for a file the box leaves out on purpose; it says which file and why.
- Architecture Review, sixth edition, with its fifteen figures, at `docs/architecture-review/`, a path that stays the same from here on.
- The work view includes the person looking at it, not only the agents.
- `ingest` names each index row it refused, with the cure, and exits 3.
- `tropo-mint-id.py --type task` writes a whole task from its arguments.
- A record's readable filename keeps accented Latin letters. Existing files are not renamed.

### Removed from the box
An upgrade deletes these from a Studio made from an earlier box.
- Architecture Review v5. The sixth edition replaces it.
- An unfinished onboarding how-to that earlier boxes carried as a draft.
- Two essays from our website that earlier boxes carried by mistake.
- Three records of our own crew's history, although KNOWN-LIMITATIONS said none shipped.
- Fourteen task records of our own crew that the v1.102.0 box carried by mistake. A Studio made from that box reported open tasks before its owner had made anything.

### Fixed
- Shipped how-tos and articles that sent a reader to things the box does not have. This release sorted 244 such references and corrected the ones that were ours; the rest are counted in KNOWN-LIMITATIONS.
- `RELEASING.md`: `promote` warns and asks before publishing a version again; it does not refuse.
- `tropo-validate.py --customer` and the post-upgrade diagnostic no longer count the box's own maintenance loops and memory entries as stale work. Before this fix, time alone failed both in every box once one of those records was 45 days old.

### Verification and limits
- The four parts of the agent lifecycle in this release (the one boot view, the digest and Studio memory it carries, the close and memory fold, and a new Studio's first agent) were accepted for this release from evidence already on record, with no new runs. Each acceptance names what it does not cover. Every earlier failure or partial result stays on the record as it was, and none is restated as a pass.
- An upgrade lost no memory. A published v1.102.0 Studio was upgraded to a v1.103 candidate, its agent retired, its memory folded and a successor booted. All eight outcomes, written down before the walk, passed.
- In a Studio made from a release candidate, a new Studio's first agent was booted cold three times after a fix to the step that reads the Studio's standing directives. All three read the current directive and none quoted a superseded one. In the same encounter, a first agent recorded an interaction and a task with the people tools, kept an ambiguous match open instead of guessing, and produced a briefing.
- The Architecture Review was accepted on its source, in a package, and on an actual upgrade from the public v1.102.0.
- Not claimed in this release:
  - The 40% savings and 90% comparative-quality goals. Both are deferred to follow-up work.
  - Our own baseline for the accepted-failures list, and proof that it reproduces. The list and `tropo-accepted-failures.py` ship, with the list empty.
  - The post-upgrade diagnostic on a real customer upgrade. It was tested on disposable copies; its first real upgrade is still owed.
- Known with this release:
  - A Studio's first agent, made with the shipped agent-creation skill, asks once before it writes a person, interaction or task record. Its charter limits its writes to its own folder and `vault/events/`, and the people tools write to `vault/files/`.
  - Eight of the 29 tests in `vault/tools/tests/test_rule_trigger_f015dcf61b39.py`, part of Tropo's development suites, fail on this release's source. They compare against Studio memory that changed after they were written, not against the behavior they check, which passed when it landed. A later release makes them read a frozen copy. As KNOWN-LIMITATIONS item 6 says, the development suites are not a health check of your Studio.
- The package's identity and public status are in its publication receipt.

## [1.102.0] - 2026-09-30

*v1.102 is dedicated to Argus, the first agent in the Studio to reach two hundred generations.*

### Added
- Tropo documentation. Seven pages (a docs home, What is Tropo, a Quickstart, Create an agent, My AI session was compacted, the Argo crew as a worked example, and the Glossary) are governed articles in the vault, ship in every box, and build into tropo-ai.com/docs. The site is built from the same sources; a drift check and the site publish gate refuse a stale copy.
- Shipped knowledge-base articles can record the release they were checked against (`verified_against_release`, `verified_at`, `verified_by`). The Studio Map shows it beside each link, and the validator warns, never refuses, when it is missing or more than three minor releases old.
- A working-list row change writes one event, linked to the work it is about, that carries what the agent read before deciding. One shared reader puts the agent's working position in its boot packet and on an on-read work page, and says so when a clone's indexes lag.
- The local human work view shows direction, release coverage, recent work and filters, read from current records, and says when it was last refreshed.
- A row change can carry the decision behind it (`--decision` with `--reason`); a finished or dropped row keeps its reason; task orient shows every working-list row that points at a record.
- `tropo-close-task.py` closes a task in one gesture: it runs the task capsule's close move, stamps `closed_at` from its own clock, and emits one event linked to the task. `tropo-query-events.py --work <uid>` reads every event about one piece of work.

### Changed
- Boot pays only for what it reads. The read report no longer rebuilds the context packet, boot builds only its inbox window, strict parsing uses the faster YAML loader where it is available, and the kernel pointer opens the read window before the fast path is read.
- A standalone Studio's boot captures its real work through one authority reader shared by capture, re-check and delivery; damaged or partial authority is still refused.
- Recovery after a compaction reads the working position the way boot does and keeps it through attest, prints every drained message, shows decisions with their text, bounds pipeline claims, and reads running operations from their handles.
- Each agent folds its own memory after its close. The fast path, the maintenance loop, the curator and the write-session-memories skill describe that rule; the pin cap counts every pin; the memory bounds have one machine home. The 32 KB and 15-pin bounds are still errors.

### Removed
- The Tropo Handbook no longer ships. It had not been revised since 2026-05-05, and the Tropo documentation replaces it. A verbatim copy is kept in Tropo's own library history.

### Fixed
- `vault/AGENTS.md` no longer routes change requests to a retired channel, marks the retired `how-to` type as retired, and describes the index as tool-written.
- `START-TROPO.md` and `README.md` no longer promise a "Come back tomorrow" section in every activation file (only Darin's and Cal's have one), and tell you to say the activation sentence rather than rely on the attachment.
- The shipped memory, briefing and agent-configurator templates, the activation and retirement playbooks, and two memory skills no longer teach retired memory practice: boot does not curate memory, there is no `memory/archive/` reset, and each agent folds its own surface after its close.
- `KNOWN-LIMITATIONS.md` was re-read item by item for this release; four fixed items were removed and three new ones added. Earlier boxes shipped it unchanged since v1.96.

### Verification and limits
- Each of the ten contracts in this release closed with evidence from someone other than its author; the receipts are named on the release plan. The documentation pages were reviewed against the shipped files by a non-author and walked in a browser at desktop and phone width.
- A documentation page carries a verification stamp only where its instructions were checked against this release's tree; the rest say "Not yet verified against a release".

## [1.101.0] - 2026-09-26

### Added
- Supported Studio tools record correlated begin/end calls in append-only writer shards. The usage reader combines shared source records, reports tool frequency and outcomes, and keeps missing coverage and unknown attribution explicit. Existing command results and exit behavior are preserved. Read it with `python3 vault/tools/tropo-drain-tool-telemetry.py report` (add `--json`, or `--since`/`--until` for a window); the reader is listed in the tool catalog and found by searching "tool usage" or "telemetry".
- Release-folder builds automatically capture the full behavioral suite once for the exact release commit. The archive, summary and baseline comparison travel with the package; verification and publication read the same evidence without rerunning the suite.
- The shared activation and recovery protocol directs each agent to its persistent working list, preserving unfinished work, notes, dependencies and completed history across generations.

### Changed
- Validator reports separate durable findings from live machine/agent state and calendar effects. `-v` prints complete finding lists; summary-only classes retain their actual counts, and same-count defect replacements remain visible.
- Both inputs of the existing debt gate use durable findings. An incomplete measurement preserves the last valid baseline instead of claiming a cure.
- Publication closes release records from the verified receipt, supports idempotent recovery without another publication, and derives elapsed lock-to-live time and confirmation counts with provenance. Completed releases replay consistently from portable evidence.

### Fixed
- Test tooling isolates event and tool-log writes while retaining test attribution. Previously skipped package checks now execute, and recovery tests import correctly inside the built package.
- Disk-census locations derive from the installed Studio and running user, including the macOS temporary directory used by the night shift; absent locations remain explicit.
- The Studio Map's routes resolve inside an installed Studio. The release procedure opens at the root `RELEASING.md`, and Studio-specific records are reached through commands that work in any Studio.
- Po's identity passes the customer validator directly after the documented first-boot setup, because genesis now indexes the records it writes.
- Release builds no longer seal the builder's event-writer seed or tool-call log into the package.
- The publisher's catalog entry lists its supported forms: `stage`, `promote` and `fire`, each with `--version`.

### Verification and limits
- The four core implementations and their required repairs have retained independent execution and fault-control evidence. Final package identity, suite outcomes and publication status come from the candidate evidence and release receipt.
- Failed, skipped, empty, timed-out and unknown suite outcomes stay visible. The usage-led code review follows the qualified telemetry week as separate work; it does not delay this release.

## [1.100.1] - 2026-09-24

### Fixed
- Retirement rehearsal accepts the driver's report-only close-debt diagnostic while still rejecting unfinished required practices and unknown verdicts.
- Release sanitation removes build-only scope metadata when YAML contains quotes or inline comments. Unrelated bytes and mint tokens are preserved, and copied template bindings are regenerated only after their source bindings are checked.
- New Studios receive the adopted helper-dispatch policy: standing permission, an explicit model sized to the work, and questions only where no standing answer covers a constraint.
- The backlog tool ships portably and requires an explicit `--ledger <uid>` instead of assuming this Studio's ledger. Backlog and evidence-bridge identifiers use the shared UID authority.
- Boot run IDs have an explicit, tested run-record identity contract; their format and runtime mint behavior are unchanged.
- Regression fixtures exercise the adopted event cutoff, maintenance timing, lineage, traceability, verifier controls, deletion census and related contracts. The new retirement-diagnostic tests also collect independently inside the shipped package.

### Verification
- All nine repair scopes have retained non-author acceptance evidence and fault controls. The original 32 failing methods pass in the combined targeted rerun.
- Complete-suite execution and package verification are separate evidence. The complete-suite results accompany the candidate review; existing failures, skips and unfinished measurements are not represented as an all-green result.
- Full-suite capture remains a reviewed manual release procedure. Recurring capture and publication integration is proposed separately for v1.101.

## [1.100.0] - 2026-09-23

*Tropo remembers: a Studio any agent can walk into.* An agent that arrives cold, or comes back
from a compaction, can rebuild who it is, what it was doing and what is open from the Studio's
own records.

### Added
- **The list.** A governed `list` type: a wrapper record plus ordered rows in `vault/lists/`,
  where each row either points at a record or stands in its own words. `tropo-list.py` creates
  and works a list, and the index builds a `list_rows` table from every list's rows
  (`f0152f241971`).
- **`tropo-verify.py`.** Runs a locked dev-spec's acceptance criterion, and its declared control,
  as the non-author in a throwaway git worktree, reads the verdict from the bytes, and appends a
  receipt to the spec's own run journal. A close reads those receipts rather than sentences
  (`f0153d5c0e74`).
- **Events name the work they are about.** One event-type registry (`vault/tools/lib/event_types.py`)
  is read by both emit paths; `tropo-emit-event.py --work <uid>` records the work an event
  concerns; two judgement types, `ruling` and `decision`, are registered (`f0152aba5a10`).
- **The work tools write the links they know.** The native lock records a spec's implementation
  links, and the graph readers and gestures share one relation vocabulary (`f015053eb8c7`).
- **`tropo-commit.py`.** Commits in a shared working tree take only their own paths
  (`vault/tools/lib/scoped_commit.py`).

### Changed
- **Retirement is one call.** `tropo-lineage.py retire` writes the lineage row, places the letter
  and captures the baseline; the agent's words are kept verbatim, and the retire driver reads the
  same lineage row the tool writes (`f015aaec5748`).
- **Recovery after a compaction needs no snapshot.** `tropo-compact-continue.py` rebuilds the
  agent's working position from its work records, the event bus and its activation run, and
  says which sources it used. `tropo-precompact-snapshot.py` reports a capture that did not
  happen instead of staying silent (`f015cdfd8a8a`).

### Removed
- **The old release path, the no-surgery part** (`f015578a82ba`): `tropo-release.py`,
  `tropo-release-run.py`, `tropo-freeze-release-candidate.py`, `tropo-release-validation-gate.py`,
  `tropo-supersede-release-package.py` and `tropo-ship.py`, with the three test files that
  exercised them. 11,732 lines removed and 702 added across 77 files. The three checks that
  existed only on the old path moved into `tropo-release-folder.py`, and v1.99.0 rebuilt from its
  commit still gives its published content digest.

### Fixed
- The release pipeline's last step reads a tool's identity where the tool declares it, in its
  docstring, so a release that lists the tools it changed no longer stops at ship.
- The retirement close commits only the paths it wrote, and commits them even when one of the
  directories it names has nothing to commit.
- A control whose anchor no longer matches is refused (exit 9, `CONTROL DID NOT APPLY`) instead of
  being counted as a control that fired.
- The validator no longer reports a finished spec as broken for naming a file that a later
  locked spec deliberately deleted; a spec's own deleted entries read as intended.
- The guard for amending a locked acceptance criterion writes its note as YAML that round-trips.
- `tropo-verify.py` has a governed identity and appears in the tool catalog.

## [1.99.0] - 2026-09-18

### Changed
- A release is one folder, built by one command from one commit.
  `tropo-release-folder.py --plan <uid>` exports the commit the plan names,
  selects every file that declares it ships, builds the zip, runs its checks on
  the unzipped copy, and writes `release-proof.json` and `packing-list.jsonl`
  beside it. `--verify` re-runs every check from the proof. It reads no studio
  index and writes nothing into the vault (`f01509d2252a`, `f015063bf33c`).
- The same commit produces the same bytes on any day. Eleven build-time clocks
  are gone from the package; the build time is recorded in the proof instead.
- Publishing reads the release folder. `promote`, `stage` and `fire` take
  `--version`, require the proof, and refuse a zip that does not match it. One
  `fire-proof` check replaces three gates that read a pipeline journal. The yes
  typed at `fire` is recorded with the release as `release_confirmation`,
  carrying no username, hostname or path.
- The update list is generated from the release entries' own front matter,
  not from a per-machine index.
- `RELEASING.md` describes the order that works: stamp, commit, name that commit
  in the plan, build, verify, publish.

### Fixed
- Two box checks from the old build path run again in the new one, on the
  unzipped copy: every shipped `.tropo/scripts/` shim resolves to its target,
  and every shipped test module can be collected. The shim check now walks
  subfolders; the old one looked only at the top level, where no shim lives,
  and reported "all present" over nothing.
- A check that cannot run because the machine lacks something (for example
  pytest) reports `could-not-run` in the proof instead of blaming the box, and
  the publisher refuses to publish any proof that carries one.
- Three shipped files carried stale version strings; every stamped site is now
  stamped from the commit's `.tropo/version.md` and checked.
- The release proof records a declared label as `built_by`, never the
  operating-system account name.
- The boot read report observes reads, and the boot packet degrades to a
  partial view instead of failing whole (`f015f15fbdd4`, `f015cf27fb52`).

## [1.98.0] - 2026-09-14

### Fixed
- The shipped Vault write guide points only at files that ship. `vault/AGENTS.md` made reading a
  design document mandatory before a first write, and that document was never in the box; it now
  points at *How the Tropo Vault Works*, and its broken capsule link and uid are corrected
  (`f0152601c0ee`).
- A candidate box whose briefing names a different version than the box declares is refused before
  sealing, on every build path, through one shared reader. The fast path never stamped the briefing
  and never looked at it, so v1.97.0's package was assembled carrying v1.96.0's notes
  (`f015b703271b`).
- Release completion can reach green again. A 2026-08-29 `tropo.release.published` event declared
  no version, and the gate counted it against every later release; attribution now reads the release
  tag the event itself declares, and a row that declares neither is still counted rather than guessed
  (`f0156ee4f717`).
- The F1 retirement verifier treats an absent Captain's Log before and after the retiring turn as not
  applicable. An existing log left untouched, or deleted in the retiring turn, still fails
  (`f015019ded84`).

## [1.97.0] - 2026-09-13

The Company Brain's first act: source-aware knowledge retrieval, a truthful customer event bus,
and a consent-first opening with useful Studio memory. Work planning gains one living roadmap,
and release checks follow what a release claims.

### Added
- **Knowledge retrieval with visible sources.** Retrieval combines governed files, recent context
  and explicitly selected local exports. Optional model-assisted reading presents the selected
  documents and estimated cost for approval before a paid call. Hosted external sources remain
  unconfigured by default.
- **One living roadmap.** Placement changes update the rendered release board from the same
  record, and release plans use the native work model.
- **See your own open requests.** `check-events --sent` shows your outstanding requests without
  requiring you to reconstruct them from the event log.
- **Consent before setup.** On a fresh Studio, Po asks before setup writes, identity minting or
  the update fetch. Declining leaves setup unperformed; boot-read bookkeeping may already have
  been recorded.
- **Useful memory from the start.** New Studios receive 24 curated lessons. Their companions
  are no longer instructed to read an empty crew-memory surface.

### Changed
- **One first-five-minutes sequence.** Greeting, consent, setup, identity, companion offers and
  the first walk follow one order.
- **A private working copy is optional.** Agents may share their Studio's folder or choose their
  own clone. Another resident agent does not prevent activation.
- **Customer-local event history.** The ledger cutover uses the customer's own verified evidence,
  supports plain-files operation and refuses unverifiable claims. Emit output distinguishes a
  persisted event UID from a derived legacy label.
- **Release checks follow the claims.** One policy selects required checks, reports exclusions and
  records explicit excusals. The candidate rehearsal harness runs real agents with dedicated
  harness configurations; adoption remains bound to the exact candidate archive and version.

### Fixed
- **Recovery follows the intended generation.** Targeted recovery and late retirement preserve
  a successor's lifecycle. Clone boot and native compaction recovery resolve the intended root
  and report unavailable observation honestly.
- **Current minted identities work across the bounded compatibility sweep.** UID guidance,
  schema checks and release authorization accept the current minted form.
- **Older-Studio upgrade repairs.** The upgrade path can issue the modern prefix, preserves
  records still referenced by customer projects, and avoids duplicating an existing core
  identity record. Compatibility with the older agent-registry shape remains follow-up work.
- **Candidate checks preserve the sealed archive.** Checks run on a scratch copy rather than
  modifying and resealing the candidate they are meant to verify.
- **Authoring diagnostics understand examples.** Fenced code is excluded from placeholder scans
  while unfilled prose still fails. Mint title help states the actual template rule, and an
  unfilled-slot diagnostic points at the instance rather than blaming the minter.

- **Dead-link warnings are summarized once.** The rebuild retains a count and an explicit
  `--list-dead-links` path to the full evidence, while unresolved links stay out of the graph.
- **Studio Map fingerprints use governed source metadata.** The content fingerprint no longer
  depends on a machine's derived index; live overlays remain separate from that fingerprint.

### Candidate qualification
This entry prepares the candidate; it does not announce publication. Full retrieval acceptance,
including consented model reading and the founder's output assessment, remains open. The final
candidate also requires its stranger walk and real-calendar rehearsal before release acceptance.

## [1.96.0] - 2026-09-09

The first user's first two days, and the release that ships itself. A stranger unzips a Studio,
boots the concierge, mints a companion, retires it, and gets back to it tomorrow; every one of those
five acts was measured on a built box by a cold reader and fixed where the box told a different story
than the prose. The one machinery item is the promotion lane: the release fires through one named
command, told which run to ship, bound to the bytes that were judged. This release was scoped to what
the machinery could survive after v1.95, and that scoping is itself a finding for the retrospective.

### Added
- **The promotion lane.** `tropo-publish-release.py promote --version X.Y.Z --activation-uid <uid>`
  resolves the named run rather than the newest file on disk, runs the fire preflight once and the
  ship shadow once, prints both verdicts in full, and asks once. A publication that already
  completed is never re-fired silently and never denied outright: the guard warns, explains the
  consequence, and lets the founder decide. The zip is hashed against its frozen receipt before
  upload. The publisher's only inference, selection by newest file, is deleted, not guarded.
- **A first boot that says what it actually read.** Every agent's activation begins a read window and
  ends with a report of the files the harness observed it read, or an explicit "not observable in
  this harness" instead of an invented count. The concierge's first message carries what the agent
  can do, what it read, and how to come back tomorrow.
- **Come back tomorrow works.** A companion's day-one learning, written through the shipped
  memory skill, is read at its day-two boot; the minted activation pointer carries the one line to
  type to reach the same agent again.
- **The Architecture Review v5** ships as the one review in the box, with fifteen self-contained
  figures and a diagram index the Studio Map renders from. v4 leaves the box and stays in the
  repository as history.
- **A candidate box every night.** The nightly lane keeps the box it builds past the runner, reports
  its twelve gates on it, and proves the box against its own manifest.

### Changed
- **Identity first, then the first agent, in the founder's words.** Right after the greeting, Po asks
  your name and the Studio's name and purpose, then suggests Darin first and Cal second in plain
  language rather than role summaries. The earlier "value before setup" deferral put the name behind
  a pause that never arrived on the founder's own dry run, and the offer never fired. (First-minute
  fixes from the external test, 2026-09-09.) From his second round on the fixed box: the
  orientation walk is sequenced after the identity beat instead of competing with it; the founder
  is asked his own name first, as the words say; a fresh Studio's first document no longer fails
  its own validator; the version-ahead-of-channel state is named; STUDIO.md states the uid rule
  the mint actually follows; and KNOWN-LIMITATIONS lists what the two rounds found and left.
- **The read report counts observed reads.** A file read whose content hash matches inside the
  activation window is reported as observed, with line coverage marked unknown where the harness
  gives none, instead of the `0/11` every agent on the tested box reported.
- **The founder principal is minted complete.** Its accountability scope carries a default
  sentence instead of a placeholder the validator flagged on the first health check.
- **Two retirement steps read not-applicable on a plain-files Studio** (the captain's log and the
  one-commit check) instead of open forever. Genesis seeds the memory `entries/` directory the
  shipped memory skill writes to, and the skill names the 12-hex uid the mint actually prints.
- **First setup is quiet.** The concierge's index build keeps its full output in a log, preserves
  exit status, and shows the real error only on failure; a stranger no longer reads twelve hundred
  lines of diagnostics before the greeting.
- **`npm test` on a fresh box builds the index once, says so once, and then answers honestly**
  instead of reporting failure on a perfect box that had not been initialized.
- **Fire authorization** accepts the studio's own published runs: the published v1.95 run passes
  preflight green across eleven gates.
- **Gates on the founder's path warn, explain, and let him decide.** A machine refuses only the
  structurally impossible; everything else is a loud warning plus an explicit confirm.

### Fixed
- The shipped retirement playbook named Tropo's founder as the customer's authority and required a
  crew brief no box carries. It now speaks to "your principal", the crew-brief step is not applicable
  in a Studio that keeps none, and the retirement driver reports that as complete rather than open
  forever.
- The concierge greeting template had no slot for three legs its own file mandated; a copying agent
  dropped all three. The template now carries them.
- Cal and Darin are named in the README and START-TROPO before the concierge offers them.
- Numeric-folder scans are contained to the folders they name; the final preflight tells the truth
  about skipped gates instead of reading them as green.

### Not in this build, stated so nothing above reads as more than it is
- The seven-beat first-day walk was scored on candidate #3 (one of seven passing) and the fixes
  above landed after it; the walk of the shipped bytes runs after publication and its scores are
  published with the retrospective, not claimed here.
- The phase-2 memory surface rename is cut to v1.97 by decision.
- The founder's gesture count from candidate-green to public is tallied at close and published;
  this changelog does not claim a number.

## [1.95.0] - 2026-09-06

The arrival release. v1.94 was closed deferred and will never be used: the box it built carried a
concrete studio identity from the studio that built it, the sharpest instance of one family, a
declaration that nothing compared to the world. v1.95 exists so that the box can prove its own
claims about itself before it is sealed, and so that a stranger's first hour works without anyone
from Tropo in the room. Two spines, identity and arrival on the customer's side and the compiler
loop on the build's side, plus three small adjacents from the v1.94 close. Small, by the founder's
constraint, and the first release built through its own guard registry.

### Added
- **A studio is born on your machine, not in the box.** The build no longer mints inside the box:
  the shipped box carries no identity manifest and no starter records, and the pre-seal guard
  refuses any box that does, with a negative control proving the defect cannot come back. On first
  boot, genesis mints on your machine: a random prefix that every new identifier carries, the vault
  entity, your studio's own inbox. Every agent detects a missing identity; only Po mints; nothing
  mints silently.
- **Po's arrival beat.** Po greets, notices the studio has no name yet, asks your name and the
  studio's name and purpose, mints through that conversation (your founder principal goes through
  the same governed mint every identifier does), and offers a first agent by name: Cal, Darin, or
  one from scratch. The offer and its answer are events on the bus, two new registered types in the
  events capsule, so the arrival is auditable afterwards.
- **One guard registry, two run points.** Every build guard is now a registered gate in the same
  release-gate registry the release runner reads. Run point one, on the tree before the word
  "build": every tree-checkable guard runs and reports all of its failures at once, each naming in
  one line the harm it prevents. Run point two, on the assembled box before the zip closes: every path
  the shipped playbooks and the concierge script tell a reader to open resolves inside the box
  (both arms, paths and governed identifiers; prose in other shipped documents is not yet in the
  gate's reading set), the shipped principles are complete, the changelog names the version
  shipped, and no concrete studio identity is in the box. A test walks the registry against both
  run points and fails on asymmetry; the runner refuses a build without a clean run-point-one row
  for the same tree commit. The v1.95 build is the first to pass through it.
- **The studio smoke test ships.** One script, five real operations, run against the real studio,
  for the class of failure that cost the most weeks: a gate that fails closed on normal work.
- **The Studio Map and the Architecture Review ship as HTML.** The build renders the map inside the
  box, box-honest by construction, with a visual of the studio (three layers, the subsystems, live
  counts) and a curated resources section. Five derived sections read the index, each hub's own
  frontmatter, the subsystem registry, the kernel invariants and the review itself at render time,
  and the render refuses to stay silently stale when any of those inputs moves. The review ships
  with its fifteen figures. A render on your own machine adds an overlay of your studio's agents,
  projects and boards.
- **Memory sovereignty reaches every agent you create.** The shipped operating principles now carry
  the memory principle (a learning goes to Tropo memory, never to a harness-private store), and the
  box-side guard checks the shipped principles against their own declared list so the baseline
  cannot regress without a refusal.

### Changed
- **Shipped instructions are cured to the box, not to the studio that wrote them.** Before the
  first candidate, 101 dead references in shipped playbooks (26 paths, 75 governed identifiers)
  reached zero: repointed to what ships, retired to plain words, or declared as files the runbook
  itself creates; superseded playbooks and the kernel's history companions leave the box by
  ship-manifest deny rows; a reference rooted in a shell variable is read as a parameter, not a
  path. Nobody widened a skip list.
- **The ship manifest decides, and it is armed for candidates too.** The candidate builder now arms
  the ship-verdict resolver exactly as the release build does. Until this release no deny row had
  ever applied to a candidate.
- **Machine-local state left git.** The dirty counter and the per-reader event cursors and receipts
  are untracked, so a founder's fast-forward no longer refuses on them.

### Fixed
- **A missing studio identity is a warning, not a fatal floor.** The studio status tool reported a
  fresh box as broken; found by the arrival-walk harness on a candidate and cured under the freeze
  rule, re-walked to zero findings.
- **Birth leaves no stale retirement stamp.** A new generation's unified entry no longer carries its
  predecessor's `retired_at`.
- **The retirement driver refused every retirement for a day** because its registry pinned a
  pre-ruling playbook; cured and verified on live runs.
- **The smoke test's negative arm could not see its own plant** after a legacy-alias change; the
  fixture now removes visibility as intended, and the suite was re-verified by a non-author.

### Not in this build, stated so nothing above reads as more than it is
- **Four carries to v1.96, each recorded on the plan.** (1) Shipped templates and capsules hard-code
  the authoring studio's inbox identifier as the fallback parent for minted tasks, so a task you
  mint may parent to an inbox your studio never has until the mint resolves your own
  (`f015167671b3`). (2) A full index rebuild drops hub frontmatter keys that a single-entry rebuild
  keeps (`f015c688b6c0`); the shipped map reads the hub files and shows the right picture, but
  another reader of the index row may see the key missing. (3) The plan-lock tool and the release
  preflight disagree on which plan statuses are lockable, and only `design` satisfies both; a studio
  cutting its own release locks from `design` until the pair agree. (4) `extraction_scope` on an
  entry does not decide whether it ships; the ship manifest does, and your studio's inbox is
  withheld from the box by design because genesis mints your own.
- **Refusal scoping is cut to v1.96** by ruling; the compiler loop stays half-cured for one release,
  knowingly. Also out by decision, each named on the plan: the re-targets of six specs locked
  against shipped releases, the derived documentation site (the review as narrative, a rendered
  release-by-subsystem index, hubs retired), the v1.94 close-out defects, the upgrade-walk findings
  on the v1.93 applier, and Po's prototype tools.
- **The release's own acceptance had not run when this was written.** The cold-stranger arrival walk
  on the shipped box, the join-ceremony walk that v1.94 deferred with its fire, the release-mode
  validator compare, the harness pass, the founder's external test and the cold-boot walk all run on
  the first sealed candidate, and the fire waits on them. This entry is the record of what is built;
  those runs are the record of whether it works where it is going.

## [1.94.0] - 2026-09-04

The team release. Every release before this one shipped to the studio that built it. This one goes
to a customer studio and the two or three colleagues who work in it, federated: their own studio
identity, their own team vault, a real merge path when two of them edit the same governed file, and
a first hour that does not assume they know any of this. The founder's own standing milestone rides
inside it — *the dashboard and orient usable, then the upgrade* — and the discovery that reshaped
the plan was that the delivery channel itself was broken: every update package after v1.86.0
returned an error from the live bucket, and the customer studio was stranded mid-upgrade with its
history uncommitted. Nothing in this release reaches anyone until that channel works.

### Added
- **You can ask orient a question from the cockpit and get a cited answer.** The question goes
  through the dispatch primitive, into the engine, across the extracted text of your real imported
  documents, and comes back with citations that resolve to files on disk. The refusal that used to
  reject imported documents is gone; before any provider call you see the count, the names, the
  token estimate and the dollar estimate, and you approve or you don't. Every record now carries a
  content classification, stamped at origin and backfilled with an honest `unclassified` wherever
  origin cannot be known, so the visibility surface reports what is true now rather than what was
  true in July. Proven end to end, negative control included: disconnect the cache and the same
  question returns nothing.
- **A studio gets its own identity the first time it boots.** Genesis mints the studio's identity
  manifest, its entity name, and its founding pair of records through the real collision-checked
  mint — not fixed placeholders — so no two studios share an anchor. Every new governed identifier
  is now a composite: an issued prefix that says which studio minted it plus a random local half,
  and governed files carry the whole identifier in a readable name, `<slug>-<uid>.md`.
- **Two colleagues can share one vault.** A colleague joins by one owner-signed, atomic gesture;
  the publish boundary opens so a teammate-authored record can cross it; and the merge seam is
  wired live rather than sitting built and unreachable: `merge=tropo` on governed paths, a
  pre-commit gate that refuses a broken governed file by name, and a delete/change race that is
  detected and surfaced rather than silently resolved git's way. Proven against real two-clone git
  exercises with a local bare remote, not fixtures.
- **A new studio ships with two companions and a first-boot orientation.** Cal and Darin are
  fully formed crew members — charter, soul, a few true memories about working in a studio —
  shipped as content and minted as identity per studio at genesis, so a companion in your studio
  is yours. On first boot Po walks the new owner through a rendered map of the studio; the walk
  can be escaped in one gesture and does not repeat. The boards render kit ships, `mint --type
  project` works from a bare install, and the dependency preflight runs at both repair entries so
  a missing package is named with its cure instead of a stack trace.
- **A release is one gesture.** `fire --authorize` absorbs sign-off, stage and publish; every gate
  is internal and loud; the actor is a UID and a display name is refused, so the founder's word
  cannot be forged at the closed layer. The delivery channel behind it is rebuilt: the five
  surfaces that carried dead update URLs are cured, the channel is verified after any publish on
  both publish paths (the path the previous version actually shipped through had never touched
  it), and applying an update no longer wipes the customer's own update history.

### Changed
- **An acceptance criterion can no longer report PASS having run nothing.** A test selector that
  matched no tests printed "Ran 0 tests / OK" and exited clean, so implementing three of nine
  behaviors let six report complete. Forty-one of ninety-two criteria across this release's locked
  specs could do that; a static selector check now refuses the shape, and every automated
  criterion names a fully-qualified test that fails loudly on absence.
- **Retirement notices name the letter.** An agent's retirement broadcast now points to its
  handoff letter and reflection; before this, thirty-seven of a hundred and one ever had.

### Fixed
- **Team-vault visibility: a member of a mounted team vault can see their own team's nodes.** ADR-050 a-prime with the legacy-alias half (`a8d21fc76`; Argus A168's ruling, Talos T61's build, three negative controls firing). **Included after the plan lock, on Mike's word 2026-09-04, verbatim "include it"** — it sits under no locked member spec, so by scope discipline alone it was v1.95; it fixes the release's own headline scenario and the join walk at the pre-fire checkpoint exercises it live. Verified three ways before the ruling (seven suites clean, the eighth at its one pre-existing failure). Disclosed here, on the checkpoint sheet in the release run folder, and on the release board; the plan's fan-in digest binds the fourteen member specs and is untouched.
- **The join ceremony's group-generation leg is persisted where the finalizer reads it, and the draft's home is ruled.** Rehearsing the join walk against a scratch studio before the box existed found that `tropo-join-teammate.py apply` journaled a group-generation leg it never persisted, so the first ceremony's output could not be mounted (`GROUP_NOT_FOUND` at the mount gate; finding `f015bac58b28`). **Included after the plan lock on Mike's word 2026-09-04, verbatim "1. Fix it"**: the leg lands at the finalizer's own source (Talos T61), the draft's home is ruled as the studio-root `groups/` that every other reader of the chain resolves (Argus A169, proven both ways against a fixture authority genesis: ruling on, the mount lands; ruling off, `GROUP_NOT_FOUND`), the join-a-teammate playbook's Step 5 is rewritten to the sequence that landed, and the AC1 suite carries the negative control. Re-verified as a non-author by the release driver after the constant landed (record `f0154d8c078c`: AC1–AC6 each one test, the full suite eight for eight). The join walk at the pre-fire checkpoint proves it in the box.
- **Minting a titled governed file works with readable filenames on.** Three independent guards
  disagreed about what a new titled file's name should be, and the last of them predated readable
  names entirely; every titled mint was refused. Each fix was proven by reverting it and watching
  the original refusal return.
- **First boot no longer refuses its own genesis.** Two sibling gates that guard against building
  an index from uncommitted inputs were refusing the very files genesis had just minted.
- **Identifiers resolve case-sensitively on macOS.** Three readers accepted an uppercase
  identifier through a case-insensitive filesystem; one of them was a telemetry segment-floor check
  that a case-mismatched identifier silently skipped.
- **The pre-commit governance hook validates on stock macOS.** It used a bash 4 builtin; macOS
  ships bash 3.2 as `/bin/bash`, so on every stock Mac the hook reported itself installed and
  validated nothing.

### Not in this build, stated so nothing above reads as more than it is
- **The shadow election walk informs and does not yet promote.** The ship manifest (DENY /
  SHADOW / SHIP-AS-IS) is built and armed before every copy in this build; every path in the box
  carries one effective verdict and a planted DENY provably never ships. What is not built is the
  election that promotes a NEW source, such as a real soul letter, into the shadow set as reading
  material for new owners: the drift walk ships, says which twins have moved, and re-elects an
  existing twin; promotion is v1.95. *(This
  bullet said the manifest had no code until 2026-09-04; the tree armed it on 2026-09-02.)*
- **Eleven acceptance criteria on locked specs are honest reds.** Their suites are named and not
  yet written. They are red on purpose: a red, fully-qualified selector is the build queue, and
  this release does not convert a decidable criterion to a manual walk to make red go away.
- **Two criteria are carried to v1.95 by ruling.** A legacy-corpus stability proof whose
  before/after baseline cannot be reconstructed now that the change has landed, and a build-time
  warning for scope promotion whose detection heuristic has never been specified.
- **The release's own acceptance has not run.** The rehearsal of the customer upgrade on a fresh
  clone, the live upgrade, the first real team-vault mount, the companions rehearsal from the
  shipped box, and the stranger's cold read of that box all happen on the founder's machine and
  have not happened yet. This entry is the record of what is built; those runs are the record of
  whether it works where it is going.

## [1.93.0] - 2026-08-27

One question, one member, one number. v1.92 proved the gates and moved the cost to the operator's
keyboard: roughly twenty manual commands, four live repairs to the release machinery mid-flight,
and six events written by hand. This release asks whether releasing actually got cheaper, and a
larger release would have made the answer unmeasurable.

### Added
- **One command now drives a release.** The release runner walks the declared step sequence, does
  every automatic step, and stops at the first thing needing a person — printing the exact command
  that satisfies it. Run it again and it continues from where it stopped, skipping what is already
  recorded done. It had been declared since the previous version and had never executed a single
  step: it called every step with no arguments while every real step takes some, and it halted
  permanently at the first human gate, so it could never reach the second slot of a twelve-step
  release.
- **The step that silently broke the last release cannot be skipped.** v1.92 went public with its
  own journal still open, because one step was missed: the moment that records who started the
  release. Without it the scorecard is invalid, so completion is never verified. Two independent
  mechanisms now refuse that — the runner will not reach the publish step without it, and the
  release's own preflight carries a gate that refuses for the same reason before the public act
  rather than after, when the only remedy left is re-firing a live release.
- **A release can measure what it cost.** The scorecard is produced with the principal's gestures
  read from the events that actually record them, and refuses to be written at all when a required
  moment is missing — an absent measurement is honest where a malformed one is not. What it does
  not yet do is judge: the card's verdict field cannot pass by a known, recorded mechanism
  (openly deferred to the next version), so the cost numbers are real while the verdict line
  stays silent.
- **Shipped instructions are checked against the shipped box.** A new tool reads a release archive
  directly and reports every path an instruction file tells a reader to open that the box does not
  contain, distinguishing genuine dead ends from retirement notices and files built at first boot.

### Changed
- **The retired channel model is out of the live playbooks.** Coordination has run on the typed
  event log since v1.61, but ten shipped playbooks still instructed readers to write into channel
  files that no longer exist — including the team-setup path, which taught new users to *build*
  them. A customer's concierge followed those instructions and recommended the retired model,
  correctly quoting our own documentation.
- **Boot-time claims about work state read the source, not a projection.** An agent reported two
  maintenance jobs as days overdue when both had already run on another machine — the truth was in
  its own message queue while the check read a machine-local index that never sees another machine.
  State is now read from the entry itself or corroborated against the event log.
- **The release's own tooling names are declared once.** The runner had grown its own idea of what
  the release tools are called, alongside the declaration that already held them.

### Fixed
- **The public version badge is verified at the address that actually serves it.** Every release
  checked a URL that has never existed, so the check could only ever fail; the correct address was
  declared in a constant the same code already imported.
- **The freeze step records the freeze.** Its declaration named the half of the tool that decides
  and writes nothing, so nothing was ever frozen while the step reported success.
- **A step that refuses is no longer reported as a step that succeeded.** The runner treated any
  return as success, and the real steps signal refusal by returning rather than raising.
- **An abandoned release run can no longer be walked as a live one.**

## [1.92.0] - 2026-08-25

The release stopped being an adjudication and became a build again. Three goals only: rebuild the
release build process from first principles, ship a dev-pipeline a stranger studio can actually
start work with, and clear the deferred list — proven by shipping this version through the new
path, every step run.

### Added
- **The dev pipeline now ships with its ignition.** The command that opens a dev cycle was
  previously kept in-house, so a fresh install received a pipeline it could describe but not start;
  it now ships alongside mint, evidence, and close, making the complete minimal loop available out
  of the box. The shipped tools were also scrubbed of absolute machine paths and internal-only
  identifiers, so they run somewhere other than where they were written.
- **Opening a cycle declares the process that actually runs.** The lock step used to copy a step
  list out of a template that the runtime then refused to start, so a newly-opened cycle promised a
  machine that did not exist. There is now exactly one writer of that declaration, it names the live
  process — lock, per-criterion evidence, independent verification, close — and both consumers of
  the declaration accept the corrected shape.
- **A dev cycle can no longer fail because of release machinery.** The final verification step used
  to run the release-pipeline contract suite, which meant a studio that had never cut a release
  could fail its own development work for entirely unrelated reasons. That step now checks
  dev-scope substrate only — the run's own evidence completeness and close integrity.
- **Someone new can go from nothing to a closed spec using only what's in the box.** A shipped
  how-to walks the whole path, and every command in it is copy-pasteable in a bare install with its
  script operand resolving to a file the install actually contains; the pipeline definition is
  pinned to its current three-stage shape so superseded deploy-and-release steps cannot reappear as
  live structure.
- **The release preflight gathers its own inputs, so every precondition actually gets checked.**
  Before this, the command supplied only two of the seven inputs its checks needed, so six of seven
  reported "inputs absent" and the run exited clean having evaluated a single precondition. It now
  reads the release plan, its members and their states directly, and every check reaches a real
  verdict.
- **One invocation reports every unmet precondition across every stage.** Seeing the whole picture
  previously took five separate commands, one per stage. A single run now walks every boundary in
  order and produces one report, saying explicitly which boundaries have no checks registered
  rather than printing nothing, and keeping the existing exit-code contract — refusal, operational
  error, and misuse stay distinct.
- **Locking a release runs its own preconditions and refuses with the complete list.** The lock
  previously never consulted the preflight at all, so the checks guarding that exact gesture were
  enforced only by an operator who remembered to ask. It now evaluates them first and names every
  unmet one. If a check itself cannot run, the error surfaces and the lock proceeds rather than
  blocking on an unanswerable question.
- **Retirement is executed by an instrument, not remembered by a person.** A driver command walks
  the eight required retirement steps in order, checks the world for each step's artifact instead
  of accepting a claim that it happened, and cannot return a complete verdict while any step is
  open — the report names which ones. It reports rather than blocks, and refuses to run at all if
  the published practice no longer matches the steps it knows how to observe, so amending the
  procedure breaks the driver loudly instead of silently orphaning a check.
- **A successor boots into a clean inbox or a named debt.** Unanswered reply-required threads are
  reported as an open step on both coordination axes, or recorded as an explicit flag-and-proceed
  naming each outstanding thread. Silently leaving a thread unanswered is no longer a possible
  outcome.
- **A spec marked done must be true on disk.** Validation compares a completed spec's declared
  deliverables against what actually exists and reports every unresolvable target by name, not just
  the first — scoped as an error for specs under the current schema, a named debt class for older
  ones, and a warning for deliverables that were only ever planned identifiers.

### Changed
- **Every step of the release names who or what runs it.** Each of the twelve declared pipeline
  steps binds to exactly one executor and declares its kind — a tool entry point, or a playbook
  with a named executor class for the legs that are deliberately human- or agent-run. When
  something refuses, the message names the pipeline step it belongs to rather than just the script
  that raised it, so an operator can tell where in the release they actually are.
- **A refusal has to justify blocking you.** Every stop in the build path is classified as one of
  three things: a priced refusal that names the irreversible harm it prevents, a warning that
  proceeds and records, or a plain operational error such as a bad argument or unreadable input —
  and that last class is barred from presenting itself as a verdict on the release. Checks that
  could not name a harm were demoted to warnings rather than removed, so detection is retained and
  only the block goes away.
- **The completion check reads where the release actually writes.** The verifier resolves the
  publication receipt by the hash the publish event itself names and confirms it by hashing the
  file's bytes, binding the artifact to the event instead of trusting that some file landed in the
  run folder. The release scorecard can now record "not measured" instead of being forced by its
  own format to assert a count of zero that nobody took.
- **The release machine no longer hardcodes what it ships.** Product-specific step sets moved out
  of the tooling into a typed, governed release profile loaded like any other governed record, with
  a profile that binds a judgment step without naming its executor refused at load time. A single
  runner reads that profile plus the step bindings to drive a release end to end: deterministic
  steps execute, and judgment steps halt and print the named executor and the exact command a
  person needs to run next.

### Fixed
- **Registry identifiers are stable, so a run only writes what actually changed.** Each row's
  identifier is keyed to the release-and-subsystem pair and looked up before anything is minted, so
  existing rows survive re-runs byte-for-byte and only genuinely new pairs get new identifiers.
  Previously a single added release could re-mint the identifiers of every row — leaving the
  working tree permanently dirty after any run and breaking any downstream reference to a row. Two
  runs back to back now produce a zero diff.
- **A shipped release that yields no subsystems is announced, not swallowed.** Derivation that
  reaches zero results emits a warning naming the release and version, and the run still completes
  normally. Before, the empty case recorded nothing anywhere, so a shipped release could simply be
  missing from the registry until a strict validation pass caught it much later.
- **Ship dates come from the actual publish event, not a file's creation date.** New rows resolve
  their shipped-at value from the release's published event, and record it as explicitly unknown,
  with a note saying why, when no such event exists. The old fallback read the release entry's
  creation date, which could be off by a day or more from when the release actually went out.
  Existing rows keep their current values rather than being rewritten.
- **A transfer letter written in place no longer blocks the close.** Closing with a letter already
  authored at its final destination is accepted when source and destination are the same file,
  removing a manual workaround three successive handoffs had to route around. Pointing at a
  different source over an occupied destination still refuses, and an empty letter still refuses.

### Known and named
- Six residual items on the release-runtime stream were accepted knowingly at close: the
  capabilities are built and running, but their test evidence is thinner than the rest of the work.
  They are enumerated individually in that stream's verification report rather than summarized
  here.
- Sixteen stops in the build path are counted as demotion candidates — they block over something
  reversible and could become warnings. They are named and visible; nothing was demoted, because
  converting release-tool control flow is a behavior change carrying its own risk. The decision is
  recorded open.
- The release suite stands at nine failures over 685 passing tests, measured on this release's own
  tree rather than carried forward from an earlier count. Five are inherited from before this cycle
  and keep their recorded disposition; a sixth from that same inherited set was fixed by this work.
  Two of the five fail only inside the full run, which is test-ordering state leakage rather than a
  logic defect.
- Three of the nine are in the preflight's own acceptance suite, and they assert a refusal from the
  live release plan. Now that the plan meets all seven of its preconditions, those three fail —
  they encode a world-state this release corrected. The capability itself is exercised by the
  remaining fifteen tests in that file.
- The debt ratchet counts a validator section's own summary line as if it were one of that
  section's findings, so every class carrying a summary header reads one higher than the defects it
  actually holds, and such a class can never legitimately report a count of one. Found while
  verifying a class that dropped to zero; the drop was genuine, and the counter was not.
- The governance preflight reports "0 gate(s)" for the pre-outward-fire boundary, where six gates
  are in fact registered and delegated to the publish tool. The count reports outcomes produced
  here, not gates that exist; the explanatory line is deliberately suppressed for that one
  boundary.

## [1.91.0] - 2026-08-23

The build that does not need the founder's hand. Four locked specs, every acceptance
criterion independently verified on its own locked command (ship page: boards/metis/v1-91-plan-2026-08-23.html §6;
live dashboard: boards/v1.91-release-dashboard.html).

### Fixed
- S1 (0a0e94d1) — the build's own path cleared: the four capability-membership ERRORs cured at the
  record (no bypass flag needed); the validator's summary is derived from its printed findings
  (159 counted = 159 printed); ONE debt predicate (lib/debt_rule) answers the debt question for both
  the build ratchet and the release gate; any surviving enforcement bypass is written into
  build-provenance.json; the membership validator reads the vault once (12m30s → 33s); severity is
  assigned by blast radius, not record age.
- S2 (3fb41c99) — one name, one meaning, one writer: all 14 declared release events have exactly one
  writer (completion_verified, fire_authorized, orchestrator_invoked, scope_locked gained theirs);
  a declared event with no writer now FAILS AT VALIDATE; one reader per journal question; ONE receipt
  shape for the four instruments, proven by a test that drives the real writer through the real
  freeze gate via production entry points; the authorization allowlist derives from the declared set.
- S3 (176a8995) — the outward act preflit-ed: `tropo-publish-release.py preflight` runs every fire
  precondition (including a read-only git transport probe) BEFORE any confirm; the CHANGELOG
  [version] gate fires at BUILD, before any work (this entry exists because it refused this build's
  own first dry-run); the website badge is written by an adapter to the repo the site deploys from;
  the build writes .tropo/publish-pending.json and verify-live clears it; the lock propagates
  release_entry_uid onto the activation; fires never prompt for credentials.
- S4 (29506520, partial per ratchet) — the retirement-practice observer checks 6 of 8 steps (2
  declared unverifiable); identity files may not recite procedures (validator-enforced) and the
  retirement notice emitter writes `category: retirement`; the lock gesture refuses when its own
  snapshot records acceptance criteria absent. The retirement DRIVER rides to v1.92 by ruling.

### Changed
- tropo-events.capsule v1.13: `tropo.release.scope_locked` registered (Mike's word, 2026-08-23).
- Builds run from a pinned detached worktree at origin/main; `tropo-navblock-strip.py --install`
  registers an absolute filter driver so plain `git worktree add` works on any studio.
- The public-snapshot exporter accepts a detached HEAD pinned to origin/main.

### Known and named
- site_endpoint observation is advisory (both public URLs 404 today); `--require-site-endpoint`
  makes it binding. Decision (ship the endpoint / retire the observation) is Mike's, recorded open.

## [1.90.0] - 2026-08-21
### Added
- **Updating a studio is one command with an honest progress bar.** `plan` computes the full extent of the work before a single byte is written, then `apply` renders progress over that computed list. A bar that can move means the reasoning already finished, so the bar is the acceptance test rather than decoration. The measured run replaces a minutes-long manual procedure and completes in seconds.
- **The session librarian (coordinator seat).** A small, deterministic warm-context tier that serves cited retrieval to an executive's session instead of having them re-read the same task neighborhood every time. It cites its sources and reports an honest "not in my context" rather than guessing, and it ships behind measurement rather than as a standing service.
- **Deterministic orientation shows its evidence before escalating.** `orient()` draws wide, ranks everything it found, and surfaces the top results with their provenance before any model call, so what recall actually retrieved is visible instead of hidden behind a summary.
- **Readable governed filenames.** New governed files are named for what they are, with the UID still the address that cross-references resolve through. Existing files are untouched, and UID resolution works with no index present.
- **Failure telemetry with a bounded lane.** Tool gates that refuse or fail now leave evidence on a separate bounded-durability lane, deliberately kept off the canonical event bus so sampled or expiring records never masquerade as event-sourced truth. Telemetry is inert in customer studios.

### Changed
- **The release fires for real.** The one-prompt release saga built in v1.89 had its outward act stubbed; this wires the adapters so it publishes, with the property that matters preserved: a half-finished publish can be described, resumed, or refused rather than left ambiguous.
- **A package is frozen only after its own evidence.** The candidate is built, the four instruments run against those exact bytes, and the freeze step re-hashes and proves the receipts belong to them before emitting. A freeze that precedes its evidence is a claim; this order makes it a fact.
- **Retirement is a single ungated command.** Closing an agent places the letter, appends one line to its lineage, and cannot be refused by ceremony. The practice around it (fold, reflection, log entry) is observed and reported, never enforced.
- **Status is work and position is position.** Pipeline stage state stopped doubling as work state, removing a class of runs that looked complete because the cursor had moved.

### Fixed
- **316 records got their true lifecycle.** A closure sweep against a locked page corrected records whose status had drifted from their real state, with the exit-side obligation (completion event plus re-parent) cured in the same pass.
- **Truth before cleanup.** A lifecycle pairing gate now refuses to let a cleanup pass assert a state the substrate does not support, closing the case where tidying a record and verifying it were the same gesture.
- **A step declaring `verdict_cwd: vault-root` ran its verification command from a literal directory named `vault-root`,** so every receipt it produced came back unbindable. The named handle now resolves, and an unresolvable declaration warns and runs from the vault root instead of failing the step.

## [1.88.0] - 2026-08-15
### Added
- **Self-stamping release surfaces:** the briefing note is stamped at build and verified against the sealed package at fire; the version badge (`os-release.json`) is stamped from the release receipt with real size and date. The class of stale shipped release-notes (six releases running) cannot recur silently.
- **Artifact hand-back as a tool path:** building on a machine without publish credentials produces a verified transfer bundle on its own branch; the credentialed side verifies SHA against the receipt and stages. The v1.87 midnight improvisation is now tested machinery.
- **Index truth as a property:** the filesystem-to-index completeness invariant covers every governed type (previously one of 63); row freshness is checked against file frontmatter; the 125 files invisible to every index-driven surface are indexed and the class is causally tested shut.
### Changed
- The built box no longer ships `RELEASE-NOTES.md` or `TROPO-CAPABILITIES.md` (removed rather than policed, per proportionality); the box ships index-free by design and derives its indexes on first boot via the shipped rebuilder — the release harness now tests exactly that customer path.
- The release entry flips pre-ship→shipped before manifest generation, and the published event lands in the studio bus and the release run journal in one finalization; closure requires no manual bridging.
### Fixed
- The index builder projects titles through the canonical YAML parser (escaped quotes no longer corrupt rows); the dev-spec lock tool seeds a truthful run journal at creation; the closer emits a correlated event for every record it archives; the build treats the box-rebuild's known-debt signal (exit 8) as the successful write it is.

## [1.87.0] - 2026-08-14
### Added
- **Mounted work in navigation:** external folders and documents receive governed mount identity and appear in the Studio tree without copying or taking ownership of source files.
- **Compact-Continue:** compacted sessions re-anchor the same agent generation, Git state, event debt, and recent work instead of birthing phantom successors.
- **Portable first setup:** one documented command derives local indexes, navigation, and the mint registry from a fresh cross-platform zip.
- **Two-pipeline operation:** dev work ends after specify/build/test; release work fans in completed evidence, opens documentation and verification legs, freezes one package identity, and requires explicit publication approval.
### Changed
- Release verification uses package-bound harness, external-test, and cold-walk evidence while keeping source-Studio debt visible as a separate diagnostic.
- First user agents use distinct governed-file UIDs and resolve event identity through the portable `user_agents` registry.
### Fixed
- Release activations now use the canonical activation renderer, preserve lock provenance through bootstrap, and enforce Assemble → Verify → Publish ordering.
- Cancelled runs refuse mutation; healthy retired runs retain idempotent retry behavior.
- Fresh packages no longer require machine-specific index bytes, leak Argo identity, omit templates, or dead-end before minting.

## [1.86.0] - 2026-08-08
### Added
- **Working with real files:** point your studio at a folder of real work — SharePoint, OneDrive, iCloud — and it mounts in place: attach, adopt, and reconcile without copying. Word, PowerPoint, and PDF content becomes searchable (`tropo-extract-text`, cached on content identity), and mounted-binary text lands in the full-text index.
- **The agent lifecycle, rebuilt:** birth, retirement, and an agent's whole history now live in one append-only file per agent (`tropo-lineage`), and nothing on that path can refuse an agent. Six generations were blocked at birth in the week before this existed.
- **The studio tests itself:** a runner (`tropo-run-suites`) for the test corpus, a six-operation liveness probe (`tropo-smoke`) that runs a real agent birth rather than modeling one, and release preflight including a transitive import-closure gate so a shipped tool can never again arrive missing its libraries.
- **Typed governed minting:** one call produces a complete governed file from its capsule binding (`tropo-mint-id --type`), for design-briefs, dev-specs, notes, and tasks.
### Changed
- **Publishing is now welded to verification:** the fire path refuses without credentials, treats every generator failure as a publish error, and will not declare a release LIVE until the public manifest is fetched back and names the fired version. The published manifest had been silently stale since 1.78.0; this class is now structurally closed.
- The release build seals a genesis index for the shipped box (current + legitimately-empty archive + SQLite companion) with trusted shrink floors, and the box no longer ships studio-pinned boot derivations or the studio's event-cutover marker — absence is the designed state, and a fresh studio boots from canonical sources in legacy event mode.
- The update-walk playbook (Apply a Tropo-OS Update) was made walkable end to end: eleven defects fixed, including a guaranteed false covenant violation and a one-word error that silently disabled shipped-file replacement.
### Fixed
- The covenant content-hash is now blind to every renderer-owned span via one shared stripping primitive used by both the renderer and the receipt — a clean update can no longer be reported as a covenant violation.
- Derived index surfaces are classified REGENERATED during updates: never prompted for, never written by any discrete operation; the rebuild is the sole writer.
- The in-box self-test no longer misreads capsule templates as unfilled instances (228 false findings eliminated), reads the box's version correctly, and resolves Python-hosted and numeric UIDs in the vendor-reference manifest.

## [1.85.0] - 2026-07-15
### Added
- Governed file birth is now one operation: `mint file --type <type>` resolves the locked capsule, writes its stamped scaffold at the type’s canonical home, and makes it queryable immediately. Unknown or incompletely-governed types refuse with the governance path named.
- Releases now follow one coupled flow: private build, guarded private stage, explicit Mike fire (or recorded defer), and live verification of the remote tag, main SHA, and GitHub release object.
- Tropo Engine Phase 1 lands the current/archive index split, typed validator findings, canonical memory scopes, and safer path-scoped Git staging primitives.
### Changed
- Default Vault retrieval now carries current truth only; archived and superseded history remains preserved behind explicit `--include-archive`, while SQLite retains full-union resolution.
- Memory uses one canonical `{agent, studio, doctrine}` scope vocabulary. The live corpus was migrated without changing any memory body bytes.
- Incremental index freshening now uses the same Gardener transform as a full rebuild, making touched rows exactly coherent across both paths.
### Fixed
- Tool-class governed birth now routes to `vault/tools/<uid>.md` and has a deterministic draft template/verifier path instead of producing a deprecated sidecar or refusing for a missing template leg.
- Validator findings carry typed severity, so misleading text prefixes and crashed check families cannot evade the failure tally.
- Cleared the release-blocking structural backlog: verdict-less close steps, unexplained lifecycle rollups, hub/member conflation, and a terminal item stranded in an inbox.

## [1.84.1] - 2026-07-10
### Added
- Multi-machine and team federation is complete: a studio can now mount another vault, keep cross-references correct across the boundary, and stay efficient as mounted vaults grow — all proven, under adversarial attack, to never leak a private byte across the wire in either direction.

## [1.84.0] - 2026-07-08
### Added
- Internal groundwork for running Tropo across multiple machines or with a team is landing incrementally — nothing user-facing changes yet in this release. This is foundation work, not the multi-machine feature itself.
### Fixed
- Closed a structural gap that could have caused merge conflicts once a studio starts sharing content across machines: auto-generated navigation content no longer lives inside the files it describes.
- Every internally-generated identifier now goes through one consistent, collision-checked path instead of several inconsistent ones.

## [1.82.0] - 2026-07-05
### Added
- Continuous knowledge-health monitoring: the studio now flags stale or rotting content on its own schedule instead of relying on a human or agent to notice. Flags only — nothing is ever archived, moved, or deleted automatically; every decision to act on a flag stays yours.
- The staleness signal is now segment-aware and cannot leak information across a studio/vault boundary — a shared component's health is computed the same way regardless of which studio is asking.
- The staleness window is configurable (defaults: 90 days for an unshared draft, 180 days for general content) instead of a fixed, one-size-fits-all threshold.

## [1.81.0] - 2026-07-05
### Added
- Importing a real Word document, Markdown file, or PowerPoint file into your studio now produces a governed entry that can be edited on disk, automatically re-versioned, and exported back out.
- Every import/export round-trip now produces a locally verifiable receipt disclosing exactly what was preserved and what (if anything) was dropped — modeled on the same honesty guarantee the update system already provides. Nothing is silently lost; anything dropped is named.
### Fixed
- Table cells, bulleted/numbered lists, and Word content controls no longer silently lose content or get corrupted across a re-export.

## [1.80.0] - 2026-07-05
### Fixed
- Release keys are now bound to the specific build that minted them. Previously, the cryptographic fingerprint on a release's authorization key was derived only from the shape of the build steps, not the build itself — so a clean release always produced the same fingerprint as the last clean release. Six consecutive releases shipped this way undetected before an adversarial security review caught it. The fingerprint is now salted with a value unique to each build and never exposed outside it.
- The human-approval gate on public releases could previously be self-granted by an agent running the build, rather than requiring genuine independent sign-off. Closed.
- Customer-facing health checks no longer report your own studio's internal cross-references as broken just because they point at content Tropo didn't ship you. A fresh studio's self-check now tells the truth about your content, not the vendor's.
- Shipped regression tests now actually run inside a downloaded studio instead of silently being excluded by a build-tool bug.
### Added
- A first-boot attendant agent (Po) now runs scheduled health and integrity checks automatically, with the results published where you can read them.

## [1.79.0] - 2026-07-04
### Added
- The studio now maintains itself: routine upkeep (health checks, integrity audits, memory grooming) runs on a schedule instead of depending on an agent remembering to do it.
- Update checks now happen automatically at the start of a work session instead of requiring you to ask.
### Changed
- Startup time is now actively monitored and bounded — a slow or incomplete boot is caught structurally instead of silently tolerated.

## [1.78.0] - 2026-07-03
### Added
- **The Update Covenant.** Tropo now updates itself without ever touching your work — and proves it. A deterministic rule decides what an update may replace (only files Tropo shipped, verified against the packing slip in your studio); anything ambiguous stops and asks you file-by-file, and no blanket approval can skip those questions; every update ends with a receipt showing fingerprints of your content before and after, plus an honest list of any files your studio's own navigation renderer touched. The guarantee ships in the box: see "Your work is safe when Tropo updates" in the README.
- Update discovery: your concierge notices when a new Tropo version is available and walks you through applying it. Nothing installs without your explicit approval of what will change.
- The update state machine now lives at `vault/updates/` (pending/applied/failed/receipts + history), replacing the old `system/updates/` location.
- Tropo's own regression test suite (25 gates) ships in every studio for the first time — a build-tool fix; these tests had silently never been included.
- The packing slip (MANIFEST.md) now carries full file fingerprints, enabling the covenant's modified-file detection.

### Fixed
- The release pipeline refuses to open a second ceremony for the same work — a duplicate-activation collision class caught and closed this cycle.

## [1.77.0] - 2026-07-02
### Fixed
- A release build now ships every governed component at its real location instead of flattening most of it into one folder. Previously, six categories of shipped content — skills, templates, capsules, entities, actions, and session agents — were silently collapsed into a single folder in every download, which broke the internal links between them. This is now fixed for any current or future category, not just the ones known about today.

## [1.76.0] - 2026-07-01
### Changed
- All governed content now lives in a single canonical location (`vault/<type>/<uid>.md`). The `.tropo/` kernel shrinks to a thin bootstrap pointer; the old pattern of keeping parallel copies in both locations is eliminated and enforced by a new validator check that errors if any governed file appears in two homes.
- The shipped standard library — tools, skills, capsules, playbooks — now carries the `tropo-` filename prefix. Internal cross-references resolve by UID and are unaffected; the renamed set makes the shipped boundary unambiguous in any fresh-install Studio.
- The release validator now indexes all `vault/<type>/` directories, including `vault/skills/`. This closes a gap where skills were silently excluded from release-self-validation, which previously produced 330 spurious failures.

## [1.75.0] - 2026-06-30
### Added
- A mechanical disposition harness clears stale backlog items in one pass: it archives or re-homes each item, checks that no other entry still references it, and refuses to leave the vault with new validator failures. The disposition board drops from a per-generation marathon to a bounded verification step.
- The undispositioned-backlog check now errors (previously warned) when owned work items sit untouched past a configured age threshold. Items created before the threshold date are grandfathered with a named exemption; new accumulation is structurally blocked.
- The archived-file forward-pointer check now errors (previously warned) when a superseded entry lacks a resolvable pointer to its replacement. Retirements without a successor are correctly exempt; only supersessions require the forward pointer. Items archived before the ADR-047 Layer-2 cutoff are grandfathered into a named exemption class (1,222 historical entries).

## [1.74.0] - 2026-06-20
### Added
- A cold-boot stranger-walk gate enforces that every release is boot-tested by a fresh agent who has never seen the studio. The walk is elected by default at ship time; skipping it is recorded as honest provenance rather than silently bypassed.
- Release build tooling now extracts the shipped zip to an isolated clean-room directory and runs the full L1 mechanical harness against the extracted artifact before the upload is authorized.
### Changed
- The release authorization key now records the event count at mint time, so events written after minting (such as the produce-step completion record) no longer shift the fingerprint and cause false "key tampered" errors on retry.
- CHANGELOG.md is now the source of truth for the public-facing release history. The ship gate refuses to authorize an upload unless this file has a promoted entry for the shipping version with [Unreleased] still present above it.

## [1.73.0] - 2026-06-19
### Fixed
- Cleared roughly 1,500 stale validator warnings (2,157 down to 662) by classifying old, immutable historical records as known exemptions instead of recurring noise. No history was rewritten and no real problems were hidden; going-forward checks still fail loudly on any new violation.

## [1.72.0] - 2026-06-18
### Changed
- Standardized vocabulary and field naming across the system so the same concept is named the same way everywhere. Six overloaded fields were split into distinct ones, and status and lifecycle values now follow a single enforced set, making content easier to read, query, and trust.
### Added
- A structural check that confirms roll-up summaries are complete, so high-level views can no longer silently drop entries they should include.

## [1.71.0] - 2026-06-17
### Added
- Loops are now a first-class, declared building block alongside pipelines. You describe a loop's goal, trigger, tools, how it is verified, and its safety limits in one place. Built-in circuit breakers enforce spending caps, wall-clock limits, and human check-ins so a runaway loop stops itself.
### Security
- Releases can no longer be shipped by bypassing the pipeline. Publishing now requires an unforgeable key that is minted only by a genuine, verified run, plus a human sign-off for public releases.

## [1.70.0] - 2026-06-14
### Added
- Document publishing round-trip: export format-rich content such as tables, logos, and multi-asset layouts to an outside surface like Word, then bring edits back in faithfully.
- Message delivery receipts and a graph view of how your content connects, backed by a new entity store.
### Changed
- Leaner toolset and faster agent startup, so sessions spend less of their budget on setup and more on the work.

## [1.69.0] - 2026-06-12
### Added
- A token-budget check that warns when a file runs over its budget, keeping boot and read costs in check.
- A single, reliable messaging command that gathers everything addressed to you in one pass, so messages can no longer be missed.
### Changed
- Each agent now lives in one canonical entry instead of separate charter, soul, status, and boot files. One place to read, one place to update.
- Playbooks moved into searchable storage so any of them can be found and referenced directly.

---

Versions prior to 1.69.0 shipped before Tropo's public release; their detailed history is preserved in the project's internal records.

[Unreleased]: https://github.com/tropo-ai/tropo/compare/v1.107.0...HEAD
[1.107.0]: https://github.com/tropo-ai/tropo/compare/v1.106.0...v1.107.0
[1.106.0]: https://github.com/tropo-ai/tropo/compare/v1.105.0...v1.106.0
[1.105.0]: https://github.com/tropo-ai/tropo/compare/v1.104.0...v1.105.0
[1.104.0]: https://github.com/tropo-ai/tropo/compare/v1.103.0...v1.104.0
[1.103.0]: https://github.com/tropo-ai/tropo/compare/v1.102.0...v1.103.0
[1.102.0]: https://github.com/tropo-ai/tropo/compare/v1.101.0...v1.102.0
[1.101.0]: https://github.com/tropo-ai/tropo/compare/v1.100.1...v1.101.0
[1.100.1]: https://github.com/tropo-ai/tropo/compare/v1.100.0...v1.100.1
[1.100.0]: https://github.com/tropo-ai/tropo/compare/v1.99.0...v1.100.0
[1.99.0]: https://github.com/tropo-ai/tropo/compare/v1.98.0...v1.99.0
[1.98.0]: https://github.com/tropo-ai/tropo/compare/v1.97.0...v1.98.0
[1.97.0]: https://github.com/tropo-ai/tropo/compare/v1.96.0...v1.97.0
[1.96.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.96.0
[1.95.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.95.0
[1.94.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.94.0
[1.93.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.93.0
[1.92.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.92.0
[1.91.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.91.0
[1.90.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.90.0
[1.88.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.88.0
[1.87.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.87.0
[1.86.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.86.0
[1.85.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.85.0
[1.84.1]: https://github.com/tropo-ai/tropo/releases/tag/v1.84.1
[1.84.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.84.0
[1.82.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.82.0
[1.81.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.81.0
[1.80.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.80.0
[1.79.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.79.0
[1.78.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.78.0
[1.77.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.77.0
[1.76.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.76.0
[1.75.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.75.0
[1.74.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.74.0
[1.73.0]: https://github.com/tropo-ai/tropo/releases/tag/v1.73.0
