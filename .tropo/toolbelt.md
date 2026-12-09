---
uid: toolbelt
name: toolbelt
type: catalog
kind: belt
generated_at: 2026-12-09
generated_by: generate-capability-catalogs.py
extraction_scope: ship
---

# Tropo Toolbelt

*The Studio's systems, its 32 core tools by the moment you reach for them, and the crew. Generated from each tool's own `belt:` frontmatter; do not hand-edit.*

## Systems

| System | What it is | Where it lives | Enter with |
|---|---|---|---|
| Vault and index | every governed record, one home each, indexed | `vault/files/, vault/00-index.jsonl` | `tropo-vault-search.py` |
| Event bus | messages between agents; main is the bus | `vault/events/` | `tropo-emit-event.py` |
| Work model | tasks, specs, decisions, working lists, the roadmap | `vault/files/, vault/lists/` | `tropo-list.py` |
| Boot and lineage | who you are, which generation, this boot's run | `agents/<slug>/lineage.jsonl, playbook-runs/` | `tropo-boot-run.py` |
| Memory | what each agent and the Studio keep across generations | `agents/<slug>/.tropo-capsule/memory/, .tropo-studio/memory/` | `vault/skills/tropo-memory-write.md` |
| Verification and landing | checks that can fail, controls, scoped commits | `vault/tools/tests/` | `tropo-verify.py` |
| Releases | what ships, placed on the roadmap | `vault/files/` | `tropo-roadmap.py` |
| Session agents | sa.* classes dispatched for one bounded job | `agents/sa/` | `agents/sa/commission-quickref.md` |
| Studio-ops | maintenance loops and Studio health, read every boot | `vault/studio-ops/` | `tropo-studio-status.py` |

## Boot and recover

- `python3 vault/tools/tropo-boot-identity.py (soul --agent <slug> [--terse] [--no-journal] | orientation [--record] | audit --agent <slug>) [--json]` — Reach for this at Group 2 of every boot to resolve your soul and record the step (soul --agent <slug>, or --terse for the disposition line only), a...
- `python3 vault/tools/tropo-boot-read-report.py` — Run begin before declared boot reads and report before the greeting, with the same explicit window token; unsupported harnesses report unobservable. No Claude observer: `--harness codex` (or gemini, unknown) reports unobservable and claims no read.
- `python3 vault/tools/tropo-boot-run.py open --agent <slug> --generation <gen>` — Reach for this at every boot for the run's bookkeeping - open after born, sync at Group 2 (it runs tropo-sync and journals each attempt), one miles...
- `python3 vault/tools/tropo-compact-continue.py --agent <slug>` — Reach for this the moment a session was compacted or its context opens with a summary of its own earlier part. Same generation: never `born`.
- `python3 vault/tools/tropo-orient.py (--task <uid> | --boot) --as <slug> [--generation <gen>] [--packet] [--bounded] [--json]` — Reach for this before you scope, design or rule on a governed piece of work you did not author (--task <uid> --as <you>), and at Group 2 of every b...
- `python3 vault/tools/tropo-precompact-snapshot.py` — Called by the PreCompact hook wired in .claude/settings.json, once per compaction, for both manual (/compact, /clear) and automatic (context-limit)...
- `python3 vault/tools/tropo-preflight.py` — First command on any new machine, and the first thing to run when a tool dies on an import.
- `python3 vault/tools/tropo-scan-import-state.py --output-dir <dir>` — Boot-time shallow scanner for orphan/anomaly detection.
- `python3 vault/tools/tropo-studio-status.py --as <slug> [--no-emit] [--board full]` — Reach for this at every boot (Group 3) and whenever you need the Studio's health, overdue loops, crew on deck or your own open-work count.

## Find and read

- `python3 vault/tools/tropo-people.py check '<name>' --json` — Reach for this before you talk to or about someone the Studio has records on: to find out who a name really is (a guess is said to be a guess), who...
- `python3 vault/tools/tropo-query-events.py` — Query historical event log with advanced filtering.
- `python3 vault/tools/tropo-rebuild-index.py [--apply] [--reconcile] [--allow-index-shrink] [--only UID] [--vault-path PATH]` — Reach for this any time you've added/removed/amended a vault entry's frontmatter and need the index + project-tree to reflect it.
- `python3 vault/tools/tropo-scope.py (--existing <uid> | --new task --title "<t>" --author <you>) --as <you>` — Reach for this before substantive authoring to retrieve current source-bound context for existing work, or to mint a task, design-brief or dev-spec...
- `python3 vault/tools/tropo-vault-search.py "<query>"` — The lookup verb. `--include-archive` adds archived history.

## Create and change records

- `python3 vault/tools/tropo-archive.py <uid> --reason <reason>` — Flip entry state active↔archived with provenance and event.
- `python3 vault/tools/tropo-list.py new --title "<t>" --as <agent> [--kind working]` — Reach for this to keep your working list and any other shared rows the graph cannot hold: a queue, a ledger, a checklist.
- `python3 vault/tools/tropo-mint-id.py` — Mint a bare collision-checked identifier, list human typed bindings, or atomically birth a registry-bound human artifact.
- `python3 vault/tools/tropo-project.py --help` — Create a project, bring named files, preview and confirm inferred files, or return to its board. Use new or bring with --named; use --inferred then --confirm for found files. Follow vault/playbooks/57a87001.md.
- `python3 vault/tools/tropo-recycle.py <uid>` — Soft-delete governed entries (mv to recycle/).

## Talk to the crew

- `python3 vault/tools/tropo-check-events.py --as <name>` — Drain your event log (directed + broadcasts; cannot miss a reply_required).
- `python3 vault/tools/tropo-emit-event.py --as <name> --work <uid> ...` — Emit a CloudEvent (message/broadcast/completion). `--work` names the record the event is about.
- `python3 vault/tools/tropo-sync.py --as <slug> [--drain] [--no-refresh] [--origin-bus] [--json]` — Reach for this whenever this checkout must be current with origin and your bus read, in any harness - at boot (through tropo-boot-run.py sync), on...
- `python3 vault/tools/tropo-watch.py --as <slug> [--generation <GEN>] [--interval SECONDS] [--max DURATION] [--flash | --broadcasts] [--once --since REF] [--git-timeout SECONDS] [--studio PATH]` — Reach for this when a collaborator may answer you this session and you want to be woken when they do: after you send a question, while a peer revie...

## Verify and land

- `python3 vault/tools/tropo-check-identifiers.py` — Run before writing an identifier into a commit message, a spec, or a governed record — and over a range of commits to audit what has already been c...
- `python3 vault/tools/tropo-check-one.py <uid> [--capsule <name>] [--vault-path <path>] [--quiet]` — Reach for this after you create or change one governed record, to run its type's capsule checks on that record alone by uid; exit 0 is PASS and 1 i... A type's rules: `vault/capsules/tropo-<type>.capsule.md`. A locked spec's criterion changes only by `tropo-bounded-amend.py <before> <after> <anchor> --allow ACn --note <why>`.
- `python3 vault/tools/tropo-commit.py -m "<message>" [-m "<paragraph>"] [--push] [--dry-run] [--landed-deletion <path>] -- <path> [<path> ...]` — Reach for this every time you commit in a Studio tree another agent may be working in, which is every shared primary.
- `python3 vault/tools/tropo-smoke.py` — Run after any retirement, after any commit that touches vault/tools/, and any time the studio feels wrong but the validator says it is fine.
- `python3 vault/tools/tropo-validate.py` — Comprehensive read-only audit of vault structural health.
- `python3 vault/tools/tropo-verify.py <dev-spec-uid> --criterion <ACn> --as <agent>` — Reach for this when you verify someone else's locked dev-spec - it runs one acceptance criterion's command as the non-author in a throwaway worktre...

## Close and release

- `python3 vault/tools/tropo-roadmap.py {add|move|set|remove|horizon|show|board} [--as ACTOR] [--no-render]` — Reach for this whenever work needs to be placed, moved, resized or taken off a release. Shipping procedure: RELEASING.md at the Studio root.
- `python3 vault/tools/tropo-scratch.py --agent <slug> [--json] [--no-size] [--studio PATH]` — Reach for this before you write a retirement letter, before you ask whether scratch can be removed, or whenever you need to know what disk space yo...

## Retire

- `python3 vault/tools/tropo-lineage.py` — Reach for this to retire when the principal ends your session (retire --agent <slug> --letter <file>), to be born at a cold activation (born; the f...

## Crew

*Every agent with a party UID, running or not. Session: `live` while its generation runs, `between sessions (<generation> retired <date>)` after it retires; either way it is crew and addressable by event at its party UID. An archived entry is withdrawn and not listed. A dated retirement does not establish that a successor is coming or that the agent has returned; whether an agent has been withdrawn is in `00-crew-brief.md`.*

| Agent | Role | Party UID | Session |
|---|---|---|---|
| (no crew agent) | | | |

---

*Anything not here? → `python3 vault/tools/tropo-vault-search.py <query>`*

*Tropo Toolbelt | 2026-12-09 | v2 (f01592f200c8)*
