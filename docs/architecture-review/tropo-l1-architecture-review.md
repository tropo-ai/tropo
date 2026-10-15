---
uid: 'f01592df1af5'
type: kb-article
title: "Tropo L1 Architecture Review v6 — the system as a customer receives it at v1.102.0"
description: "One present-tense account of every Tropo subsystem, measured in the public box at v1.102.0 with crew Studio facts labelled, and its honest failure record."
status: published
state: active
extraction_scope: ship
owner: orpheus
author: orpheus-o43
version: 6
supersedes: f0156cc12c89
measured_on: '2026-10-04'
measured_at_box_tag: 'v1.102.0'
measured_at_box_commit: 'fc3d537fc90265622ecc9ee1cfd964d8268c52a7'
measured_at_crew_commit: '7567d1b813b4a76a7a611b416e33432505e0dec5'
# Verification record: the Review describes v1.102.0 and ships in v1.103. It had one full check by a
# different model and a targeted second pass, not two full checks (dev-spec f01513370a02, brief f0156729e58c).
verified_at: '2026-10-06'
verified_against_release: '1.102.0'
verified_by: orpheus-o43
created: '2026-10-06'
created_by: orpheus-o44
schema_version: 2
tags: [architecture-review, canonical-document, v6]
---
# Tropo L1 Architecture Review v6

*The system as a customer receives it. Measured on 2026-10-04 against public release v1.102.0 (tag
`v1.102.0`, commit `fc3d537fc`).*

**On the two trees.** A customer receives the box: the 1,808 files published at the tag. The crew
that builds Tropo works in a Studio of 33,611 files, and the previous edition measured that one.
Here a claim about the product is measured in the box. A fact that exists only in the crew Studio —
its event bus, its lineage, its release history — is labelled as the crew's and measured at commit
`7567d1b81`. A record cited with `(crew)` is not in the box and is not linked.

**On the measurement date.** The crew Studio changes many times a day: 5,835 commits separate this edition's baseline from the previous one's, and eight public releases shipped between them. So
the edition names its tag and its commit.

**What this supersedes.** The v5 review (`f0156cc12c89`), measured at v1.95.0. Before anything was
rewritten, 2,006 of its claims were run against both trees: 1,407 still held, 539 had gone stale, 35
were judged false and 25 could not be checked. A blind audit by a second model contradicted 11 of the 35; the sources settled it at 26 false, 2 verifier errors and 7 sentences too ambiguous to judge. v5 is kept whole as dated history.

**How it was made.** Twenty-one sections, split into twenty-four parts, were rewritten by one
model. A different model checked every claim in each rewrite against the trees; a third pass listed
the claims that check had missed, and the different model checked those too. The failure record,
the trajectory, the metrics and these opening pages were written by the author and checked the same
way. All fifteen figures were checked label by label — 264 of 834 labels failed — and redrawn. The
checked claims are stored with the commands that settled them, so the next edition begins by re-running those commands. The evidence trail is kept in the crew Studio in `agents/orpheus/.tropo-capsule/workspace/o43/`, committed after the measurement commit.

---

---

## Executive summary

Tropo is an operating system for governed agent work. It holds a studio's knowledge as typed,
governed records in plain files; it runs agents through a boot chain that gives them identity,
memory and doctrine; it coordinates them over an append-only event bus; and it moves work through
pipelines whose gates read the state of the world rather than a promise about it. It is built on the
claim that as the cost of execution falls toward zero, the binding constraint on building software
becomes human verification bandwidth — so the process is machine-guaranteed and the human verifies
results against constraints they defined.

The system described here is not a design. It is what ships and what runs. The box at v1.102.0
holds 69 capsule definitions, 144 tools and 258 governed records, and no event and no lineage: a
customer's Studio starts its own history. The crew's Studio is where the system has run. There, at
commit `7567d1b81`, nine agent lineages hold 437 generations, five of them the executive crew that
builds Tropo using Tropo; it has published 28 releases.

**What is proven, in the crew Studio.** The vault and its type system; the boot chain, the lineage
verbs that create and retire agents, and the continuation that resumes one after a compaction; the
event bus; release construction and the promotion lane; the dev and doc pipelines. Each has run
there against the world and could have failed.

**What is built but unproven in use.** The federation gate ships as one workflow file that the box installs only into a proof repository; the crew records it passing a live proof there in July 2026 and failing one in August. The crew records several live upgrades of a Studio the founder runs, from v1.85.1 on 2026-08-09 to v1.102.0 by 2026-09-30; the box's own account says once, and to no outside customer's. Full-suite evidence at release is built; the crew's release records show v1.101.0 and
v1.102.0 both published with the suite skipped. The box says no cold first-day walk of it is
scheduled.

**What is ruled but unbuilt.** The crew ruled imports private by default; the shipped importer still
marks them external. The crew ruled that customer boxes boot with readable filenames; the feature is
off in the box.

Those three categories are kept apart deliberately, and separating them is the single discipline
this document most insists on. Conflating built with proven is how a system acquires confidence it
has not earned.

**What breaks.** The failure record is the reason to read this review. It takes the crew Studio's
own record, 411 instances since v1.96.0, and organizes it into eight families rather than a
chronology, because the families recur: six of the first seven appear in every release from v1.96.0 to v1.102.0, and the seventh in seven of the eight. Three of the eight describe one condition from different
angles: **a declared thing and a wired thing drifting apart, with no instrument sensitive to the
gap.** They hold 242 of the 411. The eighth family is new: true where the author stands, false where
it ships. The previous edition is an instance of it: it measured the crew's Studio and shipped in
the box, and roughly half the file paths it cites are not in the v1.102.0 box.

The response the crew has ruled is structural rather than exhortative: a deterministic gate may
assert only what is mechanically decidable, everything else warns, and the override is easy and
logged. The response it has shipped is partial. The failure record gives each instance's state at the measurement commit — cured, partly cured, live or unknown — and marks 13 where two readings disagree.

**How to read this document.** It is one present-tense narrative, current at v1.102.0. A claim with
no label is about the box; a claim about the crew's Studio says so. Where something was true and is
no longer, the sentence has been rewritten rather than annotated. The full record of what broke
lives in one standing section, because that record is an asset and not a correction layer. Most numbers in the sections carry their command or record inline, and the claim ledgers keep a command for nearly every checked claim.

---

## 1. What Tropo L1 is

**One Studio = one folder.** A Tropo installation is a directory tree of markdown, JSONL and Python. The box a customer receives at public tag `v1.102.0` (2026-09-30) is 1,808 files (`find . -type f -o -type l | wc -l`), 875 of them Python (`find . -name '*.py' | wc -l`). Inside it sits the *Vault* at `vault/`, the governed store — **258 files in `vault/files/`** (`ls vault/files/*.md | wc -l`). Counts here come from that box, measured 2026-10-04, unless the sentence names the crew Studio: `argo-os`, where Tropo is built with Tropo, read at commit `7567d1b81`. There the same command returns 6,358.

Two facts qualify "one folder." First, identity: a Studio mints its own on the operator's machine, at its first index rebuild (`vault/tools/tropo-rebuild-index.py:8082`, the `no_genesis` test). The release build runs that rebuild inside the box with `--no-genesis`, and the gate `build-no-studio-identity` (`studio_identity_problems()`, `vault/tools/lib/build_guards.py:130`) refuses to seal a box carrying `.tropo/studio-identity.md` or a vault-entity record. The gate shipped in `v1.95.0` (2026-09-06) because the v1.94.0 box had *carried* one concrete identity (`studio_id: b4e250caf19a`): every Studio born from it would have shared that identity, and their UIDs would collide at the first federation. v1.94.0 was never published. Second, topology: a Studio worked by several agents may exist as several working trees. `main` is the bus, and a private clone at `<parent>/.crew/<slug>/` is each agent's choice (`.tropo/WAKE-DISCIPLINE.md:121`) — mandatory from 2026-09-03 until Mike made it optional on 2026-09-13. The section on the crew's physical topology maps it.

This review states the design as five theses. All five hold.

**Thesis 1 — Markdown is the protocol.** Governance, schemas, procedures, memory and messages are written in language a reasoning engine reads and follows. There is no permissions API and no database constraint at the base layer; the governance *is* the text. The only interface contract is "can read files, can follow instructions."

That is measured in the crew Studio. Its nine lineage files record 438 births, each with a `model` value, on six vendor families — Anthropic 375, OpenAI 26, Zhipu 16, xAI 10, Google 4, Cursor (Composer) 4 (`cat agents/*/lineage.jsonl`, `born` rows tallied by `model`). Six is a floor: three births record only `auto`, and the lineage has two row types, `born` and `retired`, so it cannot represent a sleeve changed mid-session — Metis G123 was born on Fable 5.1 and re-sleeved to Opus 5 by hand, and only the free-text note on its `retired` row says so. The 108 births from 2026-09-08 through 2026-10-04 used three: Anthropic 91, OpenAI 12, Zhipu 5. The work ports: vault, memory, lineage, open work and wiring to `main` survive a vendor change intact.

**Thesis 2 — Agent-first, human-also.** Agents are the primary operators; humans direct and verify. The base layer is shaped for agents: flat stores, UID addressing, typed frontmatter, thin pointers. `.tropo/playbooks/agent-boot.playbook.md` is **13 lines** pointing at [the three-tier activation playbook](../../vault/playbooks/99341618.md) (`wc -l`).

The human layer sits on top and is a deliverable by doctrine (OP-12). A governed file carries frontmatter, one breadcrumb line, and content: 209 of the box's 258 records carry exactly one `Vault Path` line between `nav-block` markers, and 49 carry none (`grep -l 'nav-block:start' vault/files/*.md | wc -l`). The five-section navigation block was retired at Mike's ruling 2026-07-23 (design note `4506b6d4` (crew)). Thin pointers cut both ways: that 13-line boot playbook aimed at a document superseded since 2026-04-15 and was repointed only on **2026-09-06** (its own `repointed_reason`) — wrong for nearly five months.

**Thesis 3 — Local-first, minimal infrastructure.** No server, no database, no runtime service. Everything infrastructure-shaped — the JSONL indexes, the SQLite query layer, the rendered boards — is derived from the files and rebuildable from them.

Tropo does touch the network, and this list is not exhaustive: release upload, update discovery, federation's publish to a shared remote (`vault/tools/tropo-publish.py`), an optional API-cost metering gateway (`vault/tools/loop_metering_gateway.py`), opt-in model calls (`vault/tools/lib/llm.py:353`, `call`) and a `gh run list` query (`vault/tools/tropo-studio-status.py:899`, `section_nightly`) once `vault/studio-ops/roster.json` exists. The box ships no CI: `.github/` holds only templates and `copilot-instructions.md` (`find .github -type f`), and the federation gate, `vault/tools/federation/github-gate/governance-validate.yml`, ships uninstalled. The crew Studio runs one lane off any operator's machine: `.github/workflows/candidate.yml` (crew), committed 2026-09-07 (`3cfe12f01`), builds the box from HEAD on a GitHub-hosted runner every night (`cron: '0 7 * * *'`, `:32`) and reports. Its permissions are `contents: read`; it decides nothing, dispatches nobody, cannot publish. The schedule fires: task `f015e0174d0a` (crew) records scheduled runs green on 2026-09-28 and 09-29, red on the four nights 2026-09-30 to 10-03, each refused at the `build-no-absolute-paths` gate by a home-directory path in a new test fixture. On those nights the box was not built; the cure landed 2026-10-03.

**Thesis 4 — Gradual structure on a language base.** ADR-044 (`bfcd1a5b` (crew), `status: done`). Structure is added per-type and per-field, enforced through agent-native mechanisms — tools, validation gates, grooming agents — never storage-layer rigidity. Tightening is one-way and backward-compatible: a hand-written file is never hard-rejected. `vault/tools/tropo-validate.py` defines **122 check functions** (`grep -c '^def check_'`). A full run reports a different tally, derived from printed result lines, not from those functions (`:18195`, the `Summary` block): the last default-scope run on the crew Studio's event bus recorded 93 passed / 67 failed / 2,418 warnings (`tropo.validator.run.completed`, 2026-09-23, crew commit `7e38b028c`).

**Thesis 5 — Verification is the moat.** As execution cost falls toward zero, the binding constraint becomes human verification bandwidth. Verification effort scales with constraint quality, not agent output volume, so capability is free to grow while the human's load stays flat.

That is the design center, not a uniform achievement; the failure record measures the gap — gates that read *a record exists* where they meant *a record says pass* (`vault/files/f01550614d4d.md:119` (crew), *Six of seven*), and a test matcher that collected zero tests and printed `OK`, a false green named at `vault/files/cc1a849b.md:145` (crew).

### The Founding Principle — extreme portability

Above the five theses sits one rule, restored to every agent's boot path on 2026-09-02 (crew commit `2fb48da62`): **work, memory, crew and topology port across agentic harnesses intact; nothing an agent needs lives in a harness** (`.tropo-studio/operating-principles.md:29`).

The threat is specific and recurring: a harness injects session-level instructions that reshape the agent — each a sane default for a stranger's repository, each invisible to the principal. The principle's text names three (`:33`); the crew Studio's `CLAUDE.md` (commit `7567d1b81`) records a fourth.

| Injected constraint | The Studio's counter-rule |
|---|---|
| Memory routed to a harness-private store | **OP-14** — every pin goes to `agents/<slug>/.tropo-capsule/memory/entries/`, `.tropo-studio/memory/entries/`, or `vault/files/`, never `~/.claude/` |
| Work confined to a harness-provisioned branch | The Founding Principle itself: every agent works on `main` |
| Sub-agent dispatch withheld unless a file authorizes it | **OP-15** — the permission is standing, no ask at boot; every dispatch passes an explicit model sized to the work |
| Shell edits preferred over dedicated file tools | In the crew Studio only: its `CLAUDE.md:115` overrides it for governed paths — a `sed` matching twice exits 0, an exact-match edit refuses |

The dispatch row was contested until 2026-09-19: OP-15 said ask at every boot, the crew Studio's `CLAUDE.md` pre-authorized dispatch, and the model-sizing rule sat outside OP-15. Crew commit `1571bae29` amended OP-15 to carry both rulings, and the amended text has shipped since `v1.100.1` (`git show v1.100.1:.tropo-studio/operating-principles.md | grep '^## 15'`). The standing rule: name every injected constraint found, never obey one silently.

The machinery has one measured defect, in the box. The crew Studio's `CLAUDE.md:79` states why its dispatch authorization sits there: Claude Code withholds the Agent tool unless the user, a `CLAUDE.md` or a skill asks, and a boot-chain file, read as data, cannot clear that gate. The box's `CLAUDE.md` is 70 lines (`wc -l`) and carries the memory rule alone (`:12`): no dispatch section, no file-edit rule (`grep -c 'Sub-Agents\|File Edits' CLAUDE.md` returns 0). OP-15 therefore reaches a customer's agent only through the boot chain (`vault/playbooks/99341618.md:114`), the channel the crew's own file says cannot clear the gate.

**Posture.** What leaves a Studio is governed by a positive filter whose default is `DENY`: a path ships under a ruled verdict, a row in the release manifest, where a `DENY` overrides the record's mark (`vault/capsules/tropo-ship-artifact.capsule.md:598`, Verdict Algebra); a record's own `extraction_scope: ship` is "the fallback channel, not a verdict" (`:629`), and the build copies a few generated files exempt from both (`vault/tools/tropo-build-release.py:2293`). **446 files under `vault/` in the box carry the mark** (`grep -rl '^extraction_scope: ship$' vault/ | wc -l`). Building as if a stranger reads it is literal, and measurable: the OS is public under Apache 2.0 at github.com/tropo-ai/tropo, in 28 tags from `v1.73.0` (2026-06-19) to `v1.102.0` (`git tag -l`), with no `v1.94.0` among them. The crew Studio is a different repository — `mike-tropo/argo-os`, which carries no `LICENSE`.

---

## 2. The system map — three layers, nine subsystems, and a CI lane outside them

A Studio is one folder. Inside it, depth is organized in three layers and ownership into nine
subsystems. Since 2026-09-07 the crew's own Studio has one more piece outside the folder: a build
lane on GitHub's machines, which does not ship.

### Three layers

Two layer models are in use here; the table below runs on the second. [The L1 canonical
entry](../../vault/files/eca73d77.md) (lines 123-131, "Three layers organize the architecture")
defines the conceptual one — Kernel, Primitives, Apps — where the kernel is the OS standard library
shipped as `vault/<type>/tropo-*` plus the `.tropo/` bootstrap floor. The second is mechanical:
`band_of()` bands each subsystem by the first segment of its home folder
(`tropo-render-studio-map.py:792-800`) — `.tropo/` and `.tropo-studio/` kernel, `vault/` primitives,
`agents/`/`boards/`/`docs/` apps, anything else primitives. `.tropo-studio/` is kernel there but not
in L1, which names only `.tropo/`. Work is the one row where the two models disagree: work
management is Apps conceptually, but the Work subsystem's declared home is `vault/`, so it bands
primitives.

**Kernel (`.tropo/` and `.tropo-studio/`).** The cold-read set an agent needs *before* the index
exists: boot configuration, the control document, the concierge entry, and the `.tropo-studio/`
registries, which in the box hold the agent registry and no subsystem list
(`ls .tropo-studio/registries`). The standard library is not here: 0 capsules and 0 skills under
`.tropo/` (`find .tropo -name '*.capsule.md'`, 2026-10-04). The bulk is in the Vault — 69 capsules
(`ls vault/capsules/*.capsule.md | wc -l`) and 144 tool scripts (`ls vault/tools/*.py | wc -l`),
both 2026-10-04.

### Nine subsystems — ruled, and now a registry row

The subsystem list was kept by hand, in the L1 entry's subsystem table and root record `aae9a37b`'s
`Members`, and the count drifted: six hubs at v1.3 — `vault/files/a3a7e131.md` (crew) — seven when the Import Primitive hub
was written (`vault/files/58722bdf.md:5`), nine at v1.102.0. On 2026-09-07 Mike ruled it, verbatim:
*"1. yes, 9, retire the prose"*. The subsystem registry, `.tropo-studio/registries/subsystems.yaml`
(crew), records it (`status: ruled`, `ruled_by: mike-maziarz`) in the crew Studio, measured at
commit `7567d1b81`: committed under Mike's own git identity as `da28dbad7` and broadcast on the crew
bus, with no separate decision record. The registry does not ship: in the box the list is the nine
`project` records declaring `member_of: aae9a37b`, each quoting the ruling in its `## Charter`.
Three things at once — the subsystem survives as a category, the count is nine, and the hub prose
retires to `library/` as dated history.

| Subsystem | uid | Home | Layer | Declaring entries |
|---|---|---|---|---|
| Governance | `8dd772a0` | `.tropo/` | kernel | 136 |
| Playbooks | `76bab75f` | `vault/playbooks/` | primitives | 89 |
| Agents | `99ed55fd` | `agents/` | apps | 50 |
| Work | `2d083137` | `vault/` | primitives | 41 |
| Documentation | `f87e33f0` | `docs/` | apps | 31 |
| Rendering | `dbc1cbbf` | `boards/` | apps | 8 |
| Library | `1aba710c` | `library/` | primitives | 5 |
| Link | `3a207ed3` | `vault/events/` | primitives | 2 |
| Test Harness | `952f3aa3` | `vault/tools/tests/` | primitives | **0** |

*Home and charter come from each hub file. Last column: files in the box whose frontmatter carries
`subsystem_hub`, parsed from every `.md` and `.py` file outside `00-tropo-nav/`, 2026-10-04; it sums
to 362 because 27 files declare more than one hub.*

That column is the honest state of the mechanism. **332 files in the box declare an owning hub at all:
under half of those that open with frontmatter.** The same parse of the crew Studio finds 1,770 of
9,646, 18%: the work a Studio accumulates is mostly untagged (105 of 974 task files). Test Harness
declares zero in both. The per-release touch registry does not ship either, so the shipped map
prints "none recorded" for all nine. In the crew Studio it holds 157 rows (`wc -l`,
`.tropo-studio/registries/subsystem-registry.jsonl` (crew)), none for Test Harness, and is behind on
every release since its newest ship-stamped row, **v1.91.0, 2026-08-23**: rows for v1.93.0 and
v1.96.0 through v1.98.0 with no ship stamp, and none for v1.92, v1.95 or any release after v1.98.0.

**What the ruling has moved, and what it has not.** The hub prose is retired: crew commit
`10baf998d` (2026-09-14, shipped in v1.98.0) cut each hub to a dated charter, a list of what it
owns, and a pointer to Architecture Review v5. The nine hubs hold **10,920 words** in the box
(`wc -w` over the nine hub files), against 48,749 at v1.97.0. The retired prose sits in
`library/subsystem-hub-history/` (crew), which does not ship, and every hub's `modified:`
frontmatter predates that commit, reading as old as 2026-05-05. The ruled list still has exactly one
reader: `vault/tools/tropo-render-systems-explorer.py` parses it, fingerprints it as a staleness
source, and refuses to render if it reads no subsystems from it (`main`, line 502). That tool ships
without the file it reads, so in a box it can only refuse. None of the seven readers the registry
itself names for phase 2 has been re-pointed — the studio-map renderer still derives the nine from index
membership, the L1 entry still hand-writes its table — and the phase-3 gate that would refuse a
disagreement between them is unbuilt (`grep -rl 'subsystems\.yaml' vault/tools .tropo .tropo-studio`
prints only the explorer, in both trees).

**Import Primitive (`58722bdf`) is ruled a capability, not a tenth subsystem** — ruled the same day,
though still typed `subsystem-hub` on disk (`vault/files/58722bdf.md:3`, the only record in the box
with that type): the re-typing is ruled, not applied. The map does not draw it: the renderer admits
only `project` records that are members of the subsystems root (`subsystems_of`,
`tropo-render-studio-map.py:738`), and `boards/po/studio-map.html` carries nine hub names and zero
occurrences of "Import Primitive". Two of the nine declared homes, `library/` and `vault/events/`,
do not exist in the box (`ls -d library vault/events`).

### Two senses of one word

Mike's other on-record use of "subsystem" names two things the nine rows do not contain.
`vault/files/756a70a9.md:43` (crew), 2026-08-29/30: *"studio-ops will be a definitive subsystem
(like memory v3.0 is)."* Neither is a row in the crew Studio's registry (commit `7567d1b81`) or a
hub in the box. The word carries two senses — the **declared nine**, which partition the repository
by ownership, each with a home folder and a hub, and a **versioned mechanism with its own
contract**, memory v3.0 or studio-ops v2.0. Both are in current use; only the first is ruled. A
reader who assumes one inventory finds two.

### The CI lane

`.github/workflows/candidate.yml` (crew) — 647 lines in the crew Studio at commit `7567d1b81`, first
committed `3cfe12f01` on 2026-09-07 — does not ship: the box's `.github/` holds four files and no
workflow (`find .github -type f`), though every tool the workflow calls ships. It runs on a
`0 7 * * *` cron on GitHub-hosted runners with read-only repository permissions. The source-tree gates
(`tropo-release-preflight.py --phase lock-static`, line 91) are hard, and a refusal fails the run;
of their eleven rows, eight report their inputs absent in this lane (run 37134426324, 2026-10-03: 3
passed, 8 could not run). It then builds a candidate box from `HEAD`, seals it, and runs the
thirteen gates that read a built box (`BUILD_GUARD_ROSTER`,
`vault/tools/tropo-release-preflight.py:1104`; the step is still named for twelve) on a scratch copy
— report-only (`continue-on-error: true`, line 316), so a red row is a finding in the summary and
never a failed run. Those gates were wired on 2026-09-08 (`7eda689f0`), the day the candidate
builder stopped omitting ten files the release box ships. The run also rebuilds the last shipped
release, re-verifies the seal, records whether the candidate owes a three-agent rehearsal without
dispatching one, and checks its uploaded artifact against its manifest. It decides nothing, repairs
nothing, publishes nothing, and dispatches nobody. Mike authorized it in session and fenced it with
the candidate-lane rulings, `f015e0581314` (crew), which grant exactly this and nothing more: a
scheduled build is distinguished from his 2026-08-29 ruling against agents deciding to go do work,
not carved out of it. The crew Studio had no continuous integration of any kind before it.

**Its schedule fired for the first time at 11:53:25Z on 2026-09-08, and has fired every day since**:
26 scheduled runs through 2026-10-03, 19 passed and 7 failed
(`gh run list --workflow=candidate.yml`, read 2026-10-04). Six of the seven failures were one source-tree gate,
`build-no-absolute-paths`, refusing a machine path committed to the shipped tool corpus — three
separate leaks, the third red for four nights, 2026-09-30 through 2026-10-03.

**Diagram:** [`01-system-map.svg`](svg/01-system-map.svg) — The nine ruled subsystems in three layers as the v1.102.0 box ships them, with the crew Studio's CI lane outside the boundary.

---

## 3. The typed foundation — capsules, the Vault, the graph

Every artifact Tropo tracks is a typed file. The type's contract lives in a capsule; the file obeys it; a validator enforces it. There is no database — the files on disk are the whole truth.

### Capsules: schema as governed markdown

A capsule is a definition file at `vault/capsules/tropo-<name>.capsule.md` declaring required fields, a lifecycle state machine, enumerated values, and validation checks for one type. **69 capsule definitions** ship (`ls vault/capsules/*.capsule.md | wc -l`, 2026-10-04), two of them added since v1.95.0: `roadmap` in v1.97.0 (2026-09-14) and `list` in v1.100.0 (2026-09-23). Amendment histories do not ship: 15 shipped capsules link to a `.history.md` companion (`grep -lE '\]\(tropo-[a-z-]+\.history\.md\)' vault/capsules/*.capsule.md | wc -l`) and the box holds none; the 16 that exist are in the crew Studio, measured at commit `7567d1b81`.

`core` is the root: 59 of 69 capsules declare `extends: core`, 4 extend `entity` or `document`, 5 declare no parent (`grep -h '^extends:' vault/capsules/*.capsule.md | sort | uniq -c`). Its required floor is seven fields — `uid`, `type`, `status`, `title`, `owner`, `created`, `modified` (`vault/capsules/tropo-core.capsule.md:51`, "Required Frontmatter"); `state` (`active`/`archived`) is an optional universal visibility flag added in core capsule v1.6 (2026-06-09). Two contract features hold: closed canon with open aliases (an enum declares one truth plus an unbounded write-side alias map), and a per-type strictness dial — 33 of 69 capsules declare `enforced_enums` (`grep -l '^enforced_enums:' vault/capsules/*.capsule.md | wc -l`), among them `task`, `decision`, `release` and `activation`; the rest stay loose.

A governed record is identified by its UID, and the UID has two widths: in the box's `vault/files/`, **233 files carry a bare 8-hex name and 25 a 12-hex composite** — 4 hex of issued `mint_prefix` plus 8 hex of random local, no separator (`vault/tools/lib/governed_path.py:106`, `MINT_HEX_HISTORY = (8, 12)`; `ls vault/files/ | grep -cE '^[0-9a-f]{8}\.md$'`, then `'[0-9a-f]{12}\.md$'`). New mints are composite — the flip landed on 2026-08-31 (crew commit `86f033f34`) — and 8-hex uids stay valid.

Mike ruled on 2026-08-31 that a governed filename carries the uid whole, `<slug>-<uid>.md` — recorded "never re-litigate" in dev-spec `3d430852` (crew), field `filename_suffix_ruling_2026_08_31`. The rule is settled; its execution is not. The box's slugged files are exactly its **25 composites, 9.7% of 258** (`ls vault/files/ | grep -cE -- '-[0-9a-f]{12}\.md$'`); not one slugged file is 8-hex. In a customer Studio the write gate is closed: the shipped flag `.tropo-studio/readable-filenames.json` says `enabled: true` but lacks the `schema_version` that `readable_minting_enabled()` requires (`vault/tools/lib/governed_path.py:342`), so writers emit bare `<uid>.md`. Readers were not moved either. On 2026-09-07 the founder could not open a slug-named brief in the crew Studio's cockpit, whose readers join `uid + '.md'` directly (`tropo-app/app/api/import/files/route.ts:83` (crew)); 68 slugged files were renamed to bare uid and the rename was reverted two minutes later (crew commits `442b94f28`, `3fb127ff2`). Mike ruled the resulting fork — finish the convention or retire it — on 2026-09-14: finish. **RULED, not BUILT:** in the crew Studio the task that carries it, `f01566e2bc2a` (crew), is `status: new`, `target_release: "later"`. The full migration and its blast radius belong to the section on identity as a shape.

### The Vault: flat files, graph semantics, derived surfaces

Governed artifacts live in `vault/files/` — **258 markdown files** in the box (`ls vault/files/*.md | wc -l`), and the same flat layout at 6,358 in the crew Studio at commit `7567d1b81` — plus per-type One-Home directories, among them `vault/capsules/`, `vault/tools/`, `vault/skills/`, `vault/playbooks/` and `vault/actions/`. There is no folder hierarchy to rot; organization is graph membership expressed in frontmatter (`member_of`, `governed_by`, `refs`, `subsystem_hub`, `superseded_by`), not path.

**No index ships, and an index count is not a file count.** The four derived surfaces — `00-index.jsonl`, `00-index.sqlite`, `00-archive-index.jsonl`, `00-project-tree.jsonl` — are absent from the box (`ls vault/00-*`: no match); each Studio builds one with `tropo-rebuild-vault.py`. The crew repository ignores all four in `.gitignore`; the box carries no `.gitignore` (`find . -name .gitignore`: none), though `.tropo/orientation.md:28` calls the indexes `.gitignore`d products. An index reflects the tree as of its last update, and it spans more than `vault/files/` — tool rows, capsule-definition rows, and every other governed type — so its entry count and the flat-file count must never be quoted as one number. The crew's index is a per-machine file in neither pinned tree and moves with every rebuild: on 2026-10-05 it held **about 7,100 entries** (`wc -l vault/00-index.jsonl vault/00-archive-index.jsonl`) against the 6,358 files in its `vault/files/`.

The current/archive split is built and load-bearing: `00-archive-index.jsonl` takes every record with `state: archived` or `status: superseded` — about a third of the crew's rows on 2026-10-05 (`wc -l`) — and `include_archive` is a live parameter in eight tools, including `tropo-validate.py`, `tropo-vault-search.py`, and `tropo-orient.py`.

### Two disciplines for making something disappear, and they are not the same tool

**Deletion is soft and physical.** `tropo-recycle.py` moves a `vault/files/<uid>.md` entry to `recycle/agent-deletions/<date>/` with a logged reason; without `--force` it refuses a UID `00-index.jsonl` or `00-archive-index.jsonl` shows referenced, and nothing where neither exists (`_find_inbound_refs`, `vault/tools/tropo-recycle.py:103`). Recovery is `mv` back. The box ships no `recycle/`; the tool creates it on first use. What ships is a different directory, `99-recycle/`, whose one file is a README telling the customer that deleted things are moved there — and the tool never writes to it (`RECYCLE_ROOT`, `vault/tools/tropo-recycle.py:63`). The crew Studio's bins were emptied on 2026-09-07 at Mike's word (crew commit `6658863e3`): 2,310 soft-deleted files, kept in git history, not destroyed.

**Archiving is soft and logical.** `tropo-archive.py` flips an entry's `state` between `active` and `archived` in place, stamps `archived_at`/`archived_by`, and emits `tropo.entry.archived` — an event type first registered in v1.100.0 (2026-09-23). Until then the emitter refused every one and the tool discarded the refusal: the crew Studio had archived 2,233 entries with zero events on its bus (`vault/capsules/tropo-events.capsule.md:284`). The file never moves. Per-type rules make some archivals one-way (`--force-with-reason` required to reverse). Because archived entries stay on disk, every index-reading tool must choose whether to see them: `tropo-vault-search.py --include-archive` is the flag, off by default, so an ordinary search sees only what is active unless told otherwise.

**Diagram:** [`02-capsule-type-system.svg`](svg/02-capsule-type-system.svg) — Capsule inheritance from core in two tiers, 69 definitions by status, the task contract, and the path from contract to validator.

**Diagram:** [`03-vault-graph.svg`](svg/03-vault-graph.svg) — The Vault as a graph: 258 flat files, 614 frontmatter edges by field, unshipped derived indexes, the read/write cycle, lifecycle rules.

---

## 4. Identity as a shape — the composite UID and the filename fork

Every governed record in a Tropo Studio carries a `uid:` field in its YAML frontmatter, and that uid — not its path, not its title — is what every cross-reference resolves against. For most of this system's life a uid was eight lowercase hex characters. Since 2026-08-31 a new uid is twelve, and the twelve are not one number: they are a 4-hex prefix issued once to the Studio plus 8 hex of local randomness, concatenated with no separator. The change was made for cross-studio uniqueness. It also produced a general lesson: **a width change is never local.**

### The composite

ADR-067 (`1b08a89c` (crew), accepted 2026-08-29, shape-amended 2026-08-30; held in the crew Studio, read at commit `7567d1b81`) rules that cross-studio uniqueness comes from issuance, and that meaning never lives inside an identifier. Its unamended body still carries the retracted flat-random model and its 48-bit collision arithmetic. What is BUILT is narrower than what is RULED: a studio's local randomness is 32 bits, and the prefix that keeps two studios apart is 16 more, drawn at random on the Studio's own machine (`_generate_mint_prefix()`, `vault/tools/tropo-mint-id.py:297`). The registrar the ADR names to issue and verify prefixes is not in the box; every manifest is written `hq_registered: false` (`:435`). Two clauses do the architectural work: existing 8-hex uids are first-class forever, no migration ever; and the width is a module parameter, not constitution — one constant, one shape authority per language.

That authority is `vault/tools/lib/governed_path.py:106-108`:

```python
MINT_HEX_HISTORY: tuple[int, ...] = (8, 12)
MINT_HEX_LEN = MINT_HEX_HISTORY[-1]
UID_SHAPES: frozenset[int] = frozenset(MINT_HEX_HISTORY)
```

The history is append-only: the last entry controls new mints, every entry stays readable. `COMPOSITE_PREFIX_HEX_LEN = 4` (`:196`), and `mint_is_composite()` is defined as `MINT_HEX_LEN > MINT_HEX_HISTORY[0]` — compositeness is derived from being wider than the first generation rather than hard-coded, so the next width turn does not re-decide it. The cockpit application does not ship in the box; in the crew Studio its TypeScript twin at `tropo-app/lib/governed-path.ts` (crew) reaches the same behavior from two independent literals rather than one append-only history, so parity is held by test — the shared vector file `vault/tools/tests/fixtures/governed-path-vectors.json` — not by shape.

The prefix is read at every mint, never invented there. The box carries no identity manifest: the first index rebuild on the customer's machine writes `.tropo/studio-identity.md` (`vault/tools/tropo-rebuild-index.py:8082`, the manifest-exists check). The crew Studio's manifest reads `mint_prefix: f015`, created 2026-08-31. A mint that finds no manifest refuses rather than self-assigning a prefix.

**BUILT and PROVEN.** In the crew Studio 1,190 files in `vault/files/` carry a composite uid, every one under `f015` — 507 bare plus 683 slug-named in the table below. 25 of them ship in the box.

### The width change is not local

Doctrine turned in two steps. `.tropo/TROPO-CONTROL.md:61` reads "the uid as minted" — 12-hex composite, 8-hex only on records that predate the flip — wording Mike ruled 2026-09-05 so that no shipped rule would restate a length again; `STUDIO.md:58-59` states the same rule in its own words. The rest followed in v1.97.0 (2026-09-14): across the five roots the sweep declared — the shipped capsules, `vault/skills/`, `vault/templates/`, `.tropo/schema/` and `.tropo/concierge/` — its detector matched 123 lines at v1.95.0 and matches 26 in 13 files at v1.102.0 (`grep -rEn '8-hex|8hex|8-char|\[0-9a-f\]\{8\}'` over those roots; `git grep -E` at the earlier tag). Shipped documentation still points the wrong way in one place: the kb-article [How Governance Works](../../vault/files/021fe0c9.md) twice offers `<uid>-<slug>.md`, uid first, as its example of a capsule naming override (`vault/files/021fe0c9.md:64`, `:110`) — the reverse of the anchored-suffix rule the resolver depends on, so a file named that way could not be found by uid. The crew Studio's own `STUDIO.md:122` instructs that shape for tasks, and at commit `7567d1b81` one governed record there has taken it: `01-studio-inbox/f015cee903dd-commit-backstop-reject-conflict-markers.md` (crew), a task created 2026-10-03. Code turned unevenly on the same clock.

- **Event emission refused 12-hex agents outright.** Crew commit `68807ff53` (2026-09-01) cured six sites in two failure shapes: four `re.fullmatch(r"[0-9a-f]{8}", ...)` gates raised outright or silently dropped a 12-hex uid, and two `party_uid` frontmatter scans were worse — an *unanchored* `re.search` matched the first eight characters of a 12-hex uid and returned them, a wrong identity rather than a missing one. Until that landed, no agent born after the flip could send a single event.
- **The release scorecard's JSON schema blocked a fire.** Its uid patterns predated the flip. Cured 2026-09-06 in crew commit `fa2bfd5d7`, which its own commit subject calls v1.95's last blocker; `vault/schema/one-prompt-release-scorecard.schema.json:37` and `:42` accept both widths.
- **Release authorization turned last.** Through v1.96.0, `_post_mint_event_allowed` in `.tropo/scripts/lib/release_authorization.py` admitted a step uid only against `^[0-9a-f]{8}$` and loaded its definition by a bare `<uid>.md` join. Since v1.97.0 the function (`:622`) admits through the shape authority's `is_governed_uid_shape` (`:687`) and finds the definition through `resolve_governed_path` (`:690`), so a composite step passes under either filename form. **BUILT, not PROVEN in a release:** all twelve step definitions under the shipped release pipeline [`634913c2`](../../vault/files/634913c2.md) are 8-hex, and the plan lock mints only four uids — root, activation, run, release (`vault/tools/tropo-lock-release-plan.py:1093-1096`) — never a step, so no release step has exercised the composite branch; its proof is `vault/tools/tests/test_release_auth_uid_shape.py`.

The sweep is dev-spec `f0152efa4cd6` (crew), locked 2026-09-09 and closed 2026-09-10. What ships is its classification: `vault/tools/tests/fixtures/uid-rule-sweep.json` records 143 candidate spans — 113 rewritten, 25 kept as history, explanation, executable schema or non-governed identity, and five marked `protected_live_rule`. **Those five are live defects:** `<8-hex>` placeholders at `vault/capsules/tropo-release-profile.capsule.md:180-207`, inside an inline template the sweep was bound to preserve byte for byte. Their cure is task `f0154e2d512a` (crew): `status: new`, `target_release: "later"`. **The sweep left no standing guard:** the one test that walks the live tree for a new width rule, `test_classified_current_census_and_reported_scope_issues` (`vault/tools/tests/test_no_hard_coded_uid_length.py:79`), skips unless that spec is present and `status: locked`. It is absent from the box and `done` in the crew Studio.

Two records never turned. ADR-067's body, above, was never amended — only its frontmatter title, description and acceptance note carry the composite. And ADR-048 (`95886a10` (crew)) clause 3 still defines the uid as "the last 8-hex segment of a non-shipped filename" — a hard-coded width inside the immutable record that rules the filename fork below, unreachable by the sweep because an accepted decision may only be superseded, never edited in place (`vault/capsules/tropo-decision.capsule.md:122`).

### The filename fork

Identity is not the filename. ADR-048 (`95886a10` (crew), accepted 2026-06-24; read in the crew Studio at commit `7567d1b81`) rules that human meaning lives in filenames and uids stay invisible, in two tiers: the shipped standard library takes a clean `tropo-<name>`, everything else takes `<slug>-<uid>.md`, with the uid the anchored suffix so a resolver can find a file by uid whatever slug precedes it. The implementation adds one case the ADR does not: `governed_filename()` falls back to `<uid>.md` when the title yields no slug (`vault/tools/lib/governed_path.py:313-322`). Writing is gated by `.tropo-studio/readable-filenames.json`, and the gate fails closed: `readable_minting_enabled()` (`:342`) returns true only for `enabled: true` beside `schema_version: 1`. **The box's flag file says `enabled: true` and carries no `schema_version`, so in a customer Studio the gate is closed and writers emit bare `<uid>.md`.** The crew Studio's copy carries the field and was switched on 2026-08-31 in crew commit `83a1c8a7a`; its Python writers emit slug names. Resolution never consults the flag.

New files take the convention only in the crew Studio. It is a minority there too, and it has never been safe.

| Filename shape in `vault/files/` | Box | Share | Crew Studio | Share |
|---|---|---|---|---|
| `<8-hex>.md` — pre-flip, bare | 233 | 90.3% | 5,168 | 81.3% |
| `<12-hex>.md` — composite, bare | 0 | — | 507 | 8.0% |
| `<slug>-<12-hex>.md` — composite, readable | 25 | 9.7% | 683 | 10.7% |
| `<slug>-<8-hex>.md` | **0** | — | **0** | — |
| **Total `.md`** | **258** | | **6,358** | |

*Method: `ls vault/files/ | grep -cE …` per shape in each tree, 2026-10-04.*

The zero is the finding. ADR-048's shipped-standard-library tier is executed in part: in the box all 27 skills, 10 actions and 69 capsules take clean `tropo-<name>`, as do 122 of 144 top-level tools, and none of the 26 playbooks does (`ls vault/<dir>/ | grep -c '^tropo-'`). Its `<slug>-<uid>` tier was ratified in June but only ever ran on mints made after the August flip, so two independent changes are entangled by accident: every `<slug>-<uid>` filename in either tree's governed homes is also a composite one.

The Python readers did not follow either. **Python files build a governed path as `<files-dir>/<uid>.md` at scores of sites, and most of them carry no shared slug-aware lookup: 84 files under `vault/tools/` and `.tropo/scripts/` carry such a join, and nine of them name the shared lookup** — eight call `resolve_governed_path` and the shape authority defines it; others carry a private fallback, among them the `glob(f"*-{uid}.md")` in `tropo-recycle.py` and in `tropo-lock-release-plan.py` (`grep -lE '\{[a-z_]*uid\}\.md'` over `*.py`, `tests/` excluded; `grep -l resolve_governed_path` over the same 84; box, 2026-10-04). A grep is a bound, not a measurement: the crew's file-by-file read of 2026-10-03, `agents/talos/.tropo-capsule/workspace/t103/reader-census-f01566e2bc2a.md` (crew), found 30 files that read `vault/files/<uid>.md` with no fallback, ran two of them, and saw both find a slug-named record. The box's flag being off does not remove the exposure: 25 of its 258 records ship slug-named.

In the crew Studio's cockpit, `resolveGovernedPath` has no production caller: it is imported only by `tropo-app/tests/governed-path-vectors.ts` (crew), while the ten non-test files importing the adapter take `mintCandidate` or `isGovernedUidShape` and never the resolver. 29 non-test sites across 26 files join `${uid}.md` directly (join-pattern grep over non-test `tropo-app/`, excluding the adapter), and the crew flag's own note keeps the TypeScript writers on bare `{uid}.md` under a deferral Mike ruled 2026-08-29.

The consequence arrived on the founder's screen. On 2026-09-07, in the crew Studio, Mike could not open the v1.96 design brief; the cockpit error named the path it searched, `vault/files/f0155c4aa2c7.md`, while the file was `v196-design-brief-f0155c4aa2c7.md` (crew). At 16:10:38 crew commit `442b94f28` renamed 68 slug-prefixed files back to bare uid. At 16:12:51 `3fb127ff2` reverted it. The file is still slug-named.

The rename commit stated the fork plainly — a convention at 1% adoption with live readers that break on it is a convention on paper, and the choice is to finish it or retire it. Mike ruled on 2026-09-14: "new studios should mint file names with a descriptor" (task `f01566e2bc2a` (crew)). **RULED: finish. Not built.** The reader migration is dev-spec `f015c310eb56` (crew): `status: draft`, never locked, `target_release: "1.101.0"` — a release that shipped without it. The flag cure is that task's second step, held on 2026-10-03, because adding `schema_version` to the shipped flag before the readers move would have every new customer Studio mint slug-named files its own tools build bare paths to.

**Diagram:** [`20-identity-width.svg`](svg/20-identity-width.svg) — Uid width migration: shape authority, readers that turned, five 8-hex rule lines left, and the filename fork with box and crew counts.

---

## 5. Agent lifecycle — boot, session, retirement, succession

An agent in Tropo is not the model running it. It is a composite held in files — a soul document, accumulated memory, the Vault, the crew context — with a model sleeve that changes underneath. Sessions end; the composite persists. The lifecycle subsystem makes that survivable.

In the crew Studio at commit `7567d1b81`, the five live executives are at generations A207, G150, O43, T104 and V86 (last `born` line of each `agents/<slug>/lineage.jsonl`, 2026-10-04). Four models on three harnesses run them (`claude-opus-5-5`, `claude-sonnet-5-5`, `gpt-6-astra`, `glm-5.3`; Claude Code, Codex desktop, ZCode), read from those same lines.

### What can stop a birth

`vault/tools/tropo-lineage.py` is 1,253 lines (`wc -l`, 2026-10-04) with four subcommands: `born`, `retire`, `who`, `log`. `born` (`cmd_born`, `tropo-lineage.py:417`) takes a per-agent file lock, reads `agents/<slug>/lineage.jsonl`, takes the highest generation number, adds one, appends a line, prints it. No index, no mint, no registry, no transaction. After the append it syncs the agent's unified entry and emits one crew broadcast; neither can undo the birth. A companion's first live birth instead claims the placeholder generation minted at Studio genesis.

Its own header states the rule: the only thing that stops a birth is a disk that cannot be written to, "and that is not a refusal, it is the world saying no." The code stops on three more. A lineage line that is not valid JSON ends it, nothing written (`read_lines`, `tropo-lineage.py:87`), by design. A slug outside `[a-z][a-z0-9_-]*` exits `invalid agent slug` (`lifecycle_lock`, `vault/tools/lib/lifecycle_target.py:38`). The lock, added in v1.97.0 (2026-09-14) while the header says "no lock file", needs `fcntl` (`file_lock`, `lifecycle_target.py:27`): without it (Windows) `born` exits with `lifecycle serialization unavailable on this host`, though `README.md:19` says the same zip works on Windows. Read from the source, not observed on a Windows host.

This inverts the earlier design, where ADR-016 (no parallel generations) and ADR-028 (generation monotonicity) ran as hard gates that could refuse a birth. A third, unnamed check — a predecessor-key walk — is what actually fired. In the crew Studio at commit `7567d1b81` the record shows it refusing Metis G100 with both ADR gates hand-verified clear (`vault/files/b19af285.md:202` (crew)); six generations were blocked at birth in the week before the rebuild ([`CHANGELOG.md:774`](../../CHANGELOG.md)). Mike's ruling, 2026-08-02, pinned in [studio memory `3285c707`](../../.tropo-studio/memory/entries/3285c707.md): *"a birth must never be refused by ceremony that protects nothing… I NEVER EVER want to see my agents telling me they are failing to boot."* The lifecycle was rebuilt around it on 2026-08-06.

Both invariants still run, as findings rather than gates. The two lifecycle checks in `vault/tools/tropo-validate.py`, applied to the crew Studio on 2026-10-04: `check_every_agent_can_still_boot` returns 9 agents checked, 0 defects, and five ADR-016 notes, each naming an agent whose generation is still open: explicitly a note, NOT a block. `check_activation_generation_monotonic` returns 21 checked and 1 defect on argus: two activation entries both at A139, `89d53992` (crew), `status: retired`, and `7e775876` (crew), `status: failed`. The check does not exclude failed retries; the defect is permanent in the record and blocks nothing, because the birth path no longer reads activation entries at all.

Anomalies land on the birth line itself. In the crew Studio, eight birth lines across three of the nine lineage files carry a `notes` array, each reading *"<gen> never retired; recorded, not blocked."* (`grep -h "never retired" agents/*/lineage.jsonl | wc -l`, 2026-10-04). Vela V76 was born 2026-08-29T11:34:41Z carrying that note about V75 — whose retirement line sits directly beneath it, stamped 11:30:29Z, four minutes *earlier*. V75 had closed on `origin`; V76's tree had not fetched, and because the file is append-only, the false note is permanent. The canonical playbook orders `git fetch origin` before `born` in a Git Studio (`vault/playbooks/99341618.md:191`, sub-step 0.0a-bis), which also guards against two stale clones minting one generation number; the lock cannot, being a file inside one tree.

### The boot chain: one router, two declared floors, six gated groups

`.tropo/playbooks/agent-activation.playbook.md` (56 lines) is the kernel pointer and the floor. It routes an established agent — pointer declaring `agent_uid:`, unified entry carrying `§Boot-Extension` — to two compressed derivations, `.tropo/boot-fast-path.md` (crew) and `.tropo/boot-digest.md` (crew). Everyone else reads the canonical procedure at [`vault/playbooks/99341618.md`](../../vault/playbooks/99341618.md) (926 lines).

The derivations are drift-gated, not trusted. Each declares a `sources_fingerprint` list — path plus SHA-256 for every source it compresses — and a `self_fingerprint` of its own body; `check_boot_derivation_fresh` recomputes all of them and fails closed on any mismatch. The crew Studio at commit `7567d1b81` carries its own pair; recomputing every hash there on 2026-10-04 gives 2 artifacts checked, 0 defects. The gate has fired on real drift: crew commit `d3d01a988` (2026-09-07) changed the canonical alone, and the check failed until `503b5cb5b` re-rendered the fast-path on 2026-09-08.

Two degraded floors are declared, not implied. A missing derivation is expected: both are excluded from the release box, because a derivation's fingerprints are of the studio that rendered it. If the canonical is unreachable, birth still happens — run `born`, emit one flash broadcast naming the missing path, then stop.

Configuration composes over three tiers: OS floor `.tropo/boot-config.md`, Studio extension `.tropo-studio/agent-boot.extension.md`, agent extension `§Boot-Extension`. Execution runs six groups in strict order — boot configuration, identity findings, context loading, operational grounding, self-diagnostic, startup signal — each ending by appending a named milestone to a per-run `run.jsonl`.

Group 1's name is the doctrine: it was identity *verification*; it is identity *findings*. Steps 1.2–1.3, the legacy registry scan and activation-entry write, are marked retired and perform no work. `vault/tools/tropo-activate.py`, the previous mint at 1,303 lines, still ships and is still exercised by its own suites; its frontmatter reads `status: superseded` and the canonical playbook forbids invoking it (`99341618.md:209`, sub-step 0.0b).

**The milestone gate is honest about what it is.** The canonical playbook has the agent append each milestone to `run.jsonl` by hand and enforce the gate by reading its own journal before starting the next group. `vault/tools/tropo-boot-run.py` (in the box since v1.100.0) writes the same events, but the canonical playbook never names it (`grep -c tropo-boot-run vault/playbooks/99341618.md` returns 0), and its `milestone` verb appends without reading the journal (`action_milestone`, `tropo-boot-run.py:238`). Nothing refuses a group whose predecessor milestone is missing — a discipline with a witness, not a mechanism. Since v1.96.0 one witness is not the agent's own account: on Claude Code a session hook records each file Read, and `tropo-boot-read-report.py` reports which declared reads it saw. On any other harness it reports `unobservable`. A three-file agent in a fresh box gets the same answer, because the Studio-wide list of declared reads lives in the unshipped fast-path (`manifest_for`, `vault/tools/lib/boot_reads.py:202`).

In the crew Studio on 2026-10-04, parsing `run.jsonl` in each of the 477 activation run folders (`ls playbook-runs | grep -c '^agent-activation-'`): 407 carry both a `run_created` event and an `Agent Active` milestone; 233 of those stamp times, not bare dates, and yield a wall-clock duration. Across the 113 September 2026 boots that yield one, median wall time is 4.5 minutes, range 1.4 to 31.9, eight over ten minutes.

### Four identity shapes, and why two of them exist

Step 2.0 loads the soul and is the first substantive read of the boot. Through v1.95.0 the playbook resolved identity two ways, in prose. Since v1.96.0 a resolver does it (`vault/tools/lib/boot_identity.py`), and it knows four shapes, read from the activation pointer's own frontmatter, first hit wins:

| Shape | Pointer declares | Soul resolves at |
|---|---|---|
| A | `agent_uid:` | `vault/agents/<agent_uid>.md` → `§Soul` |
| C | `charter_file:` | the charter's `soul:` block plus its `## Identity` section |
| D | `charter_uid:` | `vault/files/<charter_uid>.md` → `## Soul`, else its `soul:` block |
| B | Tier-3 `soul_letter:` | the declared soul letter (legacy) |

Shapes C and D exist because of a measured failure. On 2026-09-06 a cold walker built an end-user agent named `sage` by the shipped `tropo-create-executive-agent` skill, which writes a three-file pattern whose pointer carries `charter_file:` and no `agent_uid:`. Neither live shape matched, so the playbook's own text told the agent to skip the step and note the gap — and its `Context Loaded` milestone fired green over the hole. Crew commit `f73a5e1c0` (2026-09-07) added the two shapes in the five places that independently gated soul-loading and made Step 2.0 unconditional.

The same commit gave the run journal a vocabulary it lacked. Milestones are per-group, so through v1.95 a group that satisfied Step 2.0 and one that skipped it wrote byte-identical journals. Step 2.0 writes a `step_disposition` row, and `tropo-boot-identity.py audit` reports a `Context Loaded` without one as UNACCOUNTED — reporting and exiting 0, a reader and never a gate. Resolution never halts either: when nothing resolves, the command prints `⛔ SOUL NOT LOADED` and the boot continues with that line first in the startup signal.

The box ships no activation pointer under `agents/`; an agent takes its shape at creation: a companion minted by `tropo-genesis-companions.py` declares `agent_uid:` (Shape A), an executive built by the skill declares `charter_file:` (Shape C). Running `resolve_soul` against all twenty folders under `agents/` in the crew Studio at commit `7567d1b81`, 2026-10-04: ten resolve Shape A; one resolves Shape C (`kb-curator`); `jules`, a dormant executive, resolves nothing; the remaining eight are not commissioned agents. **Shape D has zero instances there, and no crew boot has resolved through Shape C**: all 115 `step_disposition` rows in its activation journals record Shape A (`grep -h step_disposition playbook-runs/agent-activation-*/run.jsonl`). The cure is BUILT and in the box since v1.96.0 (2026-09-09); Shape C is not PROVEN: in the crew Studio's run journals only tests have resolved through it. No test resolves Shape D (`grep -rn charter_uid vault/tools/tests`). Of the 42 tests in `vault/tools/tests/test_boot_identity_c1328363.py`, the last four (from `test_unified_entries_resolve_to_soul_not_charter_identity`, `test_boot_identity_c1328363.py:725`) resolve crew agents by name and fail their assertions against the box, which carries none of them.

### Compaction is not retirement

A compaction leaves an agent a stale reader of its own session. Treating that as an ending is the harm: `born` on a live session mints a phantom successor, and lineage cannot be taken back. `vault/tools/tropo-compact-continue.py` (3,474 lines, `wc -l`, 2026-10-04) is the middle verb. It re-anchors the same generation against lineage and the exact completed activation run, fetches before draining events, prints an identity card and a machine-derived read-list — and has, by construction, no path of any kind to `born` and writes no lineage. It writes worktree state: a lock in `.tropo/flags/lifecycle-locks/`, an `--attest` event, and under `playbook-runs/<activation-run>/continuation/` a journal (`pending.json`), the drained-events spool, a recovery packet, the read attestation, and a `consumed_by` stamp into the PreCompact snapshot (`precompact-snapshot.json`). The tool's own docstring at `tropo-compact-continue.py:80` — "no worktree mutation anywhere in the call graph" — is stale; its `writes_scope` at `:31` names that directory.

The trigger sentence is one constant, replicated byte-for-byte onto 22 declared surfaces (`len(TRIGGER_SURFACES)`, `tropo-compact-continue.py:134`, 2026-10-04), with a validator comparing against it so a reworded copy is a build failure. Three are local files the box does not carry, checked only if present. **The validator compares text, not what a hook prints**, and the two tests that run a reminder through a shell (`vault/tools/tests/test_compact_continue_harness_surfaces.py:394`, `vault/tools/tests/test_boot_read_report.py:786`) cover Claude and Codex only. The shipped `.gemini/settings.json` wraps the sentence, backticks included, in a double-quoted shell string; `/bin/sh -c` on that command prints a sentence ending "never run . Run  before any other work." and exits 0 (measured 2026-10-04), because command substitution deletes `born` and the command.

**The mechanism's defining failure is a false claim, publicly retracted.** The reminder is declared on one SessionStart matcher: `compact` in `.claude/settings.json`, `compress` in `.gemini/settings.json`. In the crew Studio (commit `7567d1b81`) it also fired on `startup` until `e8cae5a8b` (2026-09-07) and on `resume` until `9592a67d8` (2026-09-10), and the broadcast headline was a hardcoded string reading "compacted and re-anchored," so a resume announced a compaction. `3454fb130`'s commit message records two false broadcasts out of that in ten days. The second was orpheus O38 at 2026-09-07T14:31Z, withdrawn at 17:18Z. The cure derives the claim from evidence the compaction itself produces: a snapshot from PreCompact, which the `continuation_kind` docstring (`tropo-compact-continue.py:1143`) says fires only on a compaction, decides the headline. An unconsumed snapshot reads "compacted and re-anchored"; a snapshot another continuation consumed reads "re-anchored on resume"; no snapshot, or a capture attempt that did not finish, reads "compaction not determinable". The third verdict shipped at v1.102.0; before it a missing snapshot was reported as a resume.

**The evidence source ships unwired.** `vault/tools/tropo-precompact-snapshot.py` is in the box, and `.tropo/toolbelt.md:112` says the PreCompact hook is wired in `.claude/settings.json`. The shipped file declares `SessionStart` and `PostToolUse` only, and `.gemini/settings.json` `SessionStart` alone (the `hooks` keys of each file, 2026-10-04). As shipped, a real compaction produces no snapshot and every continuation reports "compaction not determinable". The false-positive direction is cured; the snapshot path is BUILT in the box and PROVEN only in the crew Studio, whose own `.claude/settings.json` and `.codex/hooks.json` (crew) declare `PreCompact`.

The crew event streams carry 86 re-anchor broadcasts, the first at 2026-08-13T01:33:15Z (headline match over `vault/events/streams/*.jsonl` (crew), 2026-10-04). Of the 57 after the cure of 2026-09-07, 25 claim a compaction, 27 a resume and 5 "not determinable". Six continuation journals sit open in the crew Studio (`grep -l 'awaiting --attest' playbook-runs/*/continuation/pending.json | wc -l`), because the tool holds the broadcast until the agent attests it did the reads.

### Retirement writes; the fold follows the close

**Retirement's trigger is a human saying so. That is the whole trigger.** Context pressure is explicitly not one — not a full window, not an imminent auto-compact warning. The close is one command, `tropo-lineage.py retire --agent <slug> --generation <GEN> --letter <path>`: it resolves the named generation, or the session's observed binding when none is named, places the letter at `agents/<slug>/transfers/<GEN>.md`, appends the closing lineage line (that line *is* the state), best-effort syncs lifecycle fields on the unified entry when the entry still represents that generation, emits the retirement broadcast, and commits by pathspec, pushing only on a fast-forward. It refuses four things: a missing or conflicting target, no recorded birth for it, an unreadable or empty letter source, and a *different* letter already in that generation's create-only slot — a letter cannot be reconstructed. A repeated close returns the original retirement and appends no second lineage line.

**The close folds no memory; the retiring agent does, after it.** Playbook v4.0 (2026-08-29) took the curator dispatch out of retirement and v4.2 (2026-09-04) the last self-fold allowance, leaving a raw append to `agent-memories.jsonl`. The founder reversed the second on 2026-09-26 (studio memory `f015c1cfcda2` (crew)), and v1.102.0 ships the rule: the append is still the only memory step before the close, and the agent folds its own memory surface as the step after its retirement broadcast, so a successor can boot in parallel. `sa.memory-curator`'s weekly sweep is the backstop for a surface its agent did not fold. In the box that backstop has no loop behind it: the class file `vault/session-agents/50c0bdce.md` ships, and the loop record `4a895e0f` (crew) that [the retirement playbook](../../vault/playbooks/e2c7d185.md) names does not. Both paths are PROVEN in the crew Studio at commit `7567d1b81`. Ten commits there read "memory fold after the broadcast" (`git log --format=%s --grep='fold after the broadcast' | wc -l` from that commit), the first for talos T93 on 2026-09-26. The unified sweep, one dispatch covering every active agent and the vault scope, first ran on 2026-09-13 as dispatch 046 and folded five of six candidates (`vault/studio-ops/logs/0000-history.jsonl` (crew)).

What remains is an eight-item checklist, none of it blocking the close. The letter is the one that matters — a concrete read-list and current state, re-verified against the live files before sealing.

**The boundary that stops a wrong retirement was absent for nine days.** §When to Start Retirement went out with the v4.0 checklist rewrite on 2026-08-29 and was restored 2026-09-07 at `f496f8b48`. Its AC8 gate had been red the whole time and nobody was told — the commit's own phrasing: a red suite nobody runs is the same as no suite. The escalation table still carried the substance, which is why no agent came to harm. The section sits above the command (`vault/playbooks/e2c7d185.md:49` against `:79`).

Succession closes on the successor's side: Group 4's Step 4.1.5 requires the incoming generation to re-resolve every carry-forward claim in the predecessor's letter against the live files, and to surface the delta in the startup signal. Adoption of the create-only slot is partial in the crew Studio — 199 per-generation letters exist (`ls agents/*/transfers/*.md | grep -cE '/[A-Za-z]+[0-9]+\.md$'`, 2026-10-04) against 430 retirement lines, 170 of which carry a letter path.

### Known-broken

- **`current_activation_uid` is stale by 66 generations.** In the crew Studio (commit `7567d1b81`), Talos's unified entry `vault/agents/3031ffa3.md` (crew) still names the closed T38 entry `69827d96` (crew) while Talos is at T104, and `vault/tools/lib/authority_chain.py` reads that field as a canonical pointer. The finding (`4c58542d` (crew), 2026-08-23) is still `status: new`; the lineage sync deliberately does not carry the field.
- **The boot-derivation fingerprint list carries a stale `uid` label.** In the crew Studio's `.tropo/boot-fast-path.md` (crew), a local derivation that does not ship, the entry beside `.tropo/boot-config.md` names `8f6ea459` (crew), a record reading `status: retired` / `state: archived`, while the live file declares `uid: b7e3a291`. The gate (`check_boot_derivation_fresh`, `tropo-validate.py:9337`) compares path and hash and never reads the label.
- **Shapes C and D are BUILT, not PROVEN.** In the crew Studio one agent resolves Shape C, no boot has run through it, and no agent resolves Shape D.
- **The box wires no `PreCompact` hook, and its Gemini reminder loses its command under `/bin/sh`.**

**Diagram:** [`04-agent-lifecycle.svg`](svg/04-agent-lifecycle.svg) — Born and retire behind a per-agent lock, with the session between them; compact-continue looping into the same generation; boot routing, six milestone groups, four identity shapes.

---

## 6. The crew's physical topology — main is the bus, a clone is optional

Several Tropo agents work the same Studio at the same time, usually on one laptop. The rule that keeps them from overwriting each other is one sentence: **main is the bus; emit pushes, drain fetches, the tools do both; a private clone is each agent's choice, never a requirement.** It lives in [`.tropo/WAKE-DISCIPLINE.md`](../../.tropo/WAKE-DISCIPLINE.md) (uid `d2bb4dda`, `:121`), an OS-level primitive created 2026-07-24, extended at v1.2.0 on 2026-09-03 to require one clone per agent, and amended on 2026-09-13 to make the clone optional. Boot is instructed to apply it before resolving which folder the agent works in.

### The layout, measured

In the crew Studio, measured at commit `7567d1b81`, the founder opens exactly one folder: the primary checkout, `argo-os/`. An agent booting there chooses between sharing that tree and working in a hidden sibling clone named for it, `<parent>/.crew/<slug>/`, on `main`.

The crew shares the tree. Of the 78 activation runs recorded from 2026-09-14 to that commit, 74 booted in the primary and 4 in a `.crew/` clone (the `run_created` row of each `playbook-runs/agent-activation-*/run.jsonl` (crew), counted by `vault_root`).

A clone is created once, at first boot, by `git clone --reference <primary> <origin-url> <parent>/.crew/<slug>` (`vault/playbooks/99341618.md:183`, Sub-step 0.0-clone item 4). `--reference` borrows the primary's object store, so a clone pays for its working tree and little else.

Only a clone owns its `.git/config`; git refuses two worktrees per branch, so only a clone puts every agent on `main`. The rule allows no per-agent branch (`.tropo/WAKE-DISCIPLINE.md:133`); 82 crew Studio merges name 50 `<agent>-<gen>/` branches (`git log --merges --since=2026-09-03`).

### The residency claim

An agent learns who else is in a tree by reading `.tropo/flags/resident.json`. Absent, or naming a generation whose lineage pairs `born` with `retired`, the tree is free and the agent claims it; a live unpaired `born` — or a lineage that cannot be read at all — means a resident is live. Since 2026-09-13 that answer never refuses a boot (`vault/playbooks/99341618.md:174`): the arriving agent names the resident in its startup signal and either shares the tree — committing by pathspec, never `git add -A` or `commit -a` — or boots in its own clone (`:182`). In a Studio that is not a git repository, as a freshly unzipped box is not, agents share the folder (`:176`). The predicate reads *the named generation*, never the file's last line.

The marker names one agent, and an agent that shares a tree writes none, so a shared tree records one of its occupants. The crew Studio at commit `7567d1b81` gitignores `.tropo/flags/` (`.gitignore:194` (crew)), so the marker never travels; the box ships no `.gitignore` (`find . -name .gitignore` → empty), so in a customer Studio under git nothing ignores it. The playbook declares one shape. Nothing validates it. No shipped program reads it: `_resolve_resident_agent` (`vault/tools/tropo-precompact-snapshot.py:642`) is defined and never called.

### The protocol, and the half that is not built

Live collaboration adds an **origin watch**, and the two halves of the primitive disagree about its key. Its clone clause rules the watch on `HEAD..origin/main` (`.tropo/WAKE-DISCIPLINE.md:137`); its copyable example compares `git rev-parse origin/main` before and after (`:95,:100`), so an agent that arms it and pushes its own work wakes itself. Filed in the crew Studio on 2026-08-20 with a live reproduction (`01-studio-inbox/wake-discipline-example-self-fires.md` (crew), read at commit `7567d1b81`) and uncured at v1.102.0. A built tool takes a third key: `vault/tools/tropo-watch.py` (345 lines, `wc -l`; 2026-09-26) fetches, never merges, and by default wakes only on an event addressed to the watcher (`wakes()`, `:194`). Neither the primitive nor the activation playbook names it (`grep -c tropo-watch` → 0 in each). **A wake is never authority.** A push wakes an agent to evaluate, never to execute; every consent gate applies unchanged.

The primitive's fourth clause says the tools carry the protocol so no agent has to remember it. **They do not.** `tropo-emit-event.py` (904 lines, `wc -l`) contains no `git push`, and `tropo-check-events.py` (1,106 lines, `wc -l`) contains no `git fetch`; `subprocess` is imported by the emit tool and never called (`grep -n 'subprocess\.'` returns nothing). The work is filed in the crew Studio as task `f0151812d521` (crew), assigned to Talos, `status: new` since 2026-09-03. Nine public releases shipped after that date, v1.95.0 through v1.102.0 (`git tag -l 'v1.*'` in the public repository), and the task did not move. Until it lands, every agent does both halves by hand and the rule holds only as discipline.

### Why it exists

On 2026-09-02 around 22:20 local, in the crew Studio (history read at commit `7567d1b81`), three and then four executives were committing from one working tree. A shipped test fixture ran `git init` with an inherited `GIT_DIR` and re-initialized the real repository as bare. **Git died for every agent on the machine for forty minutes** (containment commit `5e1458133`, 2026-09-03). Twice in the same window other agents' unstaged files rode into commits under the wrong author (`.tropo/WAKE-DISCIPLINE.md` §Why now; one of the two is disclosed in `b965306be`). Clones cure both classes; worktrees would have cured only the second.

### Current state

| Claim | State |
|---|---|
| Clone layout | **BUILT, optional, little used** — 4 of 78 boots in the crew Studio from 2026-09-14 used a clone (`run_created` rows at commit `7567d1b81`) |
| Residency predicate and boot wiring | **RULED, agent-executed** — the predicate exists as prose in `vault/playbooks/99341618.md:180` (Sub-step 0.0-clone item 1); no tool writes `.tropo/flags/resident.json`, none evaluates the lineage born/retired test, and none reads the marker. |
| A clone prevents shared-config and shared-index damage | **BUILT, for the agent that takes one.** No `core.bare` recurrence is recorded in the crew Studio (`git log <commit> -i --grep=core.bare` returns only the two 2026-09-03 commits). The shared-index class recurred where a tree was shared: on 2026-09-07 between generations A173 and A174 in `.crew/argus` (task `f0152d3d8326` (crew)), and on 2026-09-23 in the primary, where a bare `git commit` carried nine of another agent's staged files (`6a84f219c`). Neither was filed to the studio inbox citing `d2bb4dda`, which `.tropo/WAKE-DISCIPLINE.md:141` requires. |
| Shared-tree commits | **BUILT and in use** — `vault/tools/tropo-commit.py` (2026-09-23) commits only the named paths (`git commit --only`, `vault/tools/lib/scoped_commit.py:290`); the crew Studio's tool log holds 1,684 `begin` rows for it. It cannot stop another agent's `git commit -a`. |
| Tools perform push-on-emit and fetch-on-drain | **NOT BUILT** — task `f0151812d521` (crew), `status: new` |
| Origin watch mechanics | **BUILT** — `vault/tools/tropo-watch.py`; the primitive still teaches the self-firing example |
| The rule itself | **RULED** — locked provisionally 2026-09-03; clone requirement lifted 2026-09-13 |

Mike locked the rule provisionally on 2026-09-03 — verbatim: *"I will lock it, but on a provisional basis... I lock it."* On 2026-09-13 a three-agent rehearsal in one plain-files Studio stopped when a companion refused to boot where another was resident (task `f015e0fc4989` (crew)), and Mike lifted the requirement that day — verbatim: *"I think it should be optional and our agents can opt to create their own clone, or not."* (`.tropo/WAKE-DISCIPLINE.md:123`).

Three defects sit against the topology. `f0152edf10e0` (crew) (2026-09-04, `status: new`): the daily update-discovery gate keys on a per-tree flag file (`vault/playbooks/99341618.md:820`), so every clone is first-agent-of-day and never reaches the shared cache. `f0154efd703d` (crew) (2026-09-05): during the machine-local receipts transition a drain's read-record was destroyed and silently rebuilt with 2,160 identical timestamps. `4ba01017` (crew) (2026-07-15, `status: active`, p0) is the first multi-clone event-ID collision — cured in shape by per-writer stream files, and never closed.

**Diagram:** [`16-crew-topology.svg`](svg/16-crew-topology.svg) — The bus, the primary and six clone folders with boots before and after the 2026-09-13 unlock; resident marker, shared-tree commits, unbuilt push/fetch.

---

## 7. Memory architecture

Memory here is built to the same standard as the Studio's work records: a pin is a governed file with frontmatter, a uid and a row in the vault index — searchable, linkable from a spec, carrying state across generations. The shape is sound, and Mike's assessment, in the brief he directed on 2026-09-06, was "The system itself works well" (`vault/files/f0155844ebce.md:39` (crew)). What failed was not the shape. It was a hard size bound on the one file boot reads, with nowhere defined to put what would not fit.

### The shape

Three scopes. The path carries the scope; the two folder scopes share four parts.

| Scope | Location | Holds |
|---|---|---|
| `agent` | `agents/<slug>/.tropo-capsule/memory/` | one agent's pins, read by that agent at every boot |
| `studio` | `.tropo-studio/memory/` | crew-class pins read by every executive at boot |
| `doctrine` | `vault/files/<uid>.md`, `type: memory` | OS-level binding rules — 1 record ships (`grep -l '^type: memory$' vault/files/*.md`, 2026-10-04) |

Inside an agent or studio folder:

- **The index** — one line per pin, each linking to a body. The only file in the memory folder that boot reads. The episodic log is marked "never read at boot" (`vault/playbooks/99341618.md:406`); `history/` is superseded material, read on need, never boot-read (§History, `vault/capsules/tropo-memory.capsule.md:112`).
- **`entries/<uid>.md`** — the pin bodies. Optional curator-written frontmatter carries `score`, `tier`, `last_referenced`, `reference_count` (`tropo-memory.capsule.md:153-158`), so a pin has lifecycle across generations. 24 bodies ship, all at studio scope (`ls .tropo-studio/memory/entries/*.md | wc -l`, 2026-10-04).
- **`agent-memories.jsonl`** — the append-only episodic log. Folds advance a boundary marker; the log is never truncated.
- **`history/`** — frozen pre-fold snapshots and superseded surfaces. The shipped studio folder has none; an agent's is created at its first boot ("First-generation agents", `99341618.md:430`).

**Memory never goes to a harness-private store.** Operating Principle 14 (`.tropo-studio/operating-principles.md:324`) binds this: a pin written to `~/.claude/projects/…` or a Codex or Gemini equivalent is session-scoped, harness-locked and generation-blind. The rule is empirical. On 2026-05-24 Metis G59 wrote six durable pins to `.claude/` in one session while authoring "extreme portability" into Mike's public bio (:330). The fix is friction parity: the `tropo-memory-write` skill writes a correct entry in one call, and the activation playbook restates the routing inline at boot (Position 1, `99341618.md:408`). Standing enforcement does not exist. The crew's spec `8c015275` (crew), read at commit `7567d1b81`, shipped boot-routing, the write abstraction and a one-time floor test, and explicitly deferred the two mechanisms that would make it continuous: a cross-harness `sa.*` pin-audit and migration of the pre-existing `.claude/` corpus, both "named, not built" (:78, :143).

### Curation is the agent's own fold after close, with a weekly sweep behind it

Each agent folds its own surface as the step after its retirement broadcast, one lesson per pin (Step 2.5, `vault/playbooks/99341618.md:410`). Retirement's first checklist step is a raw append to the episodic log; the fold follows the close so the successor can boot in parallel: fix the boundary, snapshot, compose in scratch, compare-and-swap, one commit by pathspec ([the retirement playbook](../../vault/playbooks/e2c7d185.md), step 1 at :100). Boot reads the surface as it stands and dispatches nothing. The weekly `sa.memory-curator` sweep, one unified dispatch across every agent and the studio scope, is the backstop for a surface its agent did not fold, and fires only on the principal's word.

In the crew Studio (commit `7567d1b81`), folds used to fire at retirement and at boot when a staleness gate tripped. Curator dispatch was removed from both points on 2026-08-29 (`4e3146813`, `691095b6d`), and by 2026-09-04 the weekly loop `4a895e0f` (crew) was the only fold (`19539afe7`, `ed79e444a`). On 2026-09-26 Mike gave the fold back to the agent, after the broadcast (`f015c1cfcda2` (crew)); v1.102.0 is the first public release that carries the rule.

**One shipped contract has not caught up.** `vault/capsules/tropo-memory.capsule.md` is v1.7, `status: locked`, `modified: "2026-09-10"`, and §A4 at line 257 declares the retirement fold canonical, names the boot-time F5 gate as the safety net, and calls silent lapse "mechanically impossible." The crew's v1.8 restatement (`7afdbdfeb`, 2026-09-30) postdates the v1.102.0 release commit. The runner's class-def `vault/session-agents/50c0bdce.md` has caught up: v2.2 declares `trigger: <weekly-sweep | explicit | fold>` (:105) and lists `retire` and `boot` as retired (:123-124). The box ships that class-def alone: the runner's folder `agents/sa/sa.memory-curator/`, the loop record `4a895e0f` (crew) and the `vault/studio-ops/` roster exist only in the crew Studio.

Lapse is measured rather than impossible. `vault/tools/tropo-check-memory-freshness.py` counts births in `lineage.jsonl` rather than retirement ceremonies and calls a surface STALE at three generations past its `last_curated_generation` (`STALE_THRESHOLD`, :72). In the crew Studio no executive surface is more than two generations past its fold (each `last_curated_generation` against the `born` rows of that agent's `lineage.jsonl`). The first fold under the rule, Argus A195's on 2026-09-26, took his surface from 32,748 bytes to 4,451 (`0570c5ab4`). The backstop has run too: unified sweep 046, on 2026-09-13, folded five of six candidates (`vault/studio-ops/logs/0000-history.jsonl:139` (crew)).

### The ceiling with no overflow

`check_agent_memory_bound` (`vault/tools/tropo-validate.py:10513`) enforces the bound from the `SURFACE_*` and `TOP_OF_MIND_*` constants in `vault/tools/lib/memory_surfaces.py:79-87`: WARN over 16,384 bytes, **ERROR over 32,768 bytes**, ERROR over 15 Top-of-Mind pins, WARN over 12. It is a hard ceiling on one file per agent folder — the index in `agents/<slug>/.tropo-capsule/memory/`, resolved as `memory.md` with a fallback to `agent-memory.md`, at `spec_version: "3.0"` or with none. The box ships no agent memory folder; in the crew Studio at commit `7567d1b81` the check covers eight surfaces: the five executives plus stratus, cosmo and tropo. It does not cover the studio-scope boot read `.tropo-studio/memory/memory-current.md` (7,611 bytes as shipped; 39,223 bytes in the crew Studio, bounded by nothing; `wc -c`) nor director capsules under `agents/<slug>/directors/`, because the check does not recurse. The check's ERROR names a curator dispatch and no destination (`tropo-validate.py:10626`), so every fold under pressure discarded and nothing recorded what fell off.

The evidence came from the crew's tree. Argus's own fold notes record a round that ended at **32,753 bytes — fifteen bytes of headroom** — and describe the next as "forced, not tidying." His migration note calls the v2→v3 cutover a "1:1 structural transform"; his v2 surface carried 56 bolded pins, his v3 surface carried 15 (`agents/argus/.tropo-capsule/memory/entries/a-recovered-v2-fold-index.md:22` (crew)). Vela's surface sat 343 bytes under the ceiling (`vault/files/f0155844ebce.md:138` (crew)); the first draft of a single recovered index line pushed it over, and she ended 65 bytes clear.

An adjudication on 2026-09-07 recovered the survivors. Each candidate was judged three ways — reachable elsewhere, lost and still true, or correctly aged — then every do-not-recover call was attacked adversarially, because those lose things silently. The challenge overturned 12 do-not-recover calls across three rounds. The last (`f391d1466`) was prompted by nothing more than Mike asking what a pin meant, and restored a binding mandate of his, three of its five modes unclosed and invisible to its owner since the v2 fold. **34 pin bodies carry a `recovered_from:` provenance field** — 25 Argus, 8 Talos, 1 Vela (`grep -rl '^recovered_from:' agents/*/.tropo-capsule/memory/entries/*.md`, crew Studio). The design brief says 35 (`f0155844ebce:227` (crew)); the tree says 34.

A separate loss the same week, different mechanism: a binding crew-wide Mike ruling (`4b20f2ab`, pinned 2026-08-30) was appended to the crew's studio-scope `MEMORY.md`, a retired file nothing booted from, instead of the `memory-current.md` every executive boots from. The body resolved fine; only the index line that makes it readable at boot was in the wrong file. **Eight days invisible**, recovered 2026-09-07 (`161a39b07`) with the note written inline on the live surface.

**Never reason from absence to intent on a bounded surface.** A pin missing from a live surface is not evidence a curator judged it unworthy. It may simply not have fitted.

**The overflow destination was already in the architecture and nothing routed to it.** `entries/` is it. Demonstrated at `66e7d4fa0`: 24 bodies plus a manifest went to `entries/`, the bounded surface took one index line, and the cost was 393 bytes instead of the roughly 6,400 bytes the 24 pins' own index lines take. The 25th pin, recovered twelve minutes later at `f391d1466`, cost the surface nothing: the manifest absorbed it. Two enforcement consequences follow: a fold that discards must record what it dropped and where, and freshness needs a second axis in bytes remaining. The second exists (`BYTE_WARN_FLOOR = 2048`, `tropo-check-memory-freshness.py:76`). The first does not: a fold snapshots the prior surface before replacing it (`e2c7d185.md:100`), and no shipped rule or check makes it name what it cut or where the cut went.

### The rebuild is half-landed

The safety half shipped in the crew Studio on 2026-09-07 (`6f29870e5`): the agent-scope `MEMORY.md` stubs were deleted and each executive's retired `memory-current.md` and `short-term-memory.jsonl` moved into `history/`. The symmetry half — one set of names at both scopes — is the phase-2 rename, `f0153a6df07f` (crew), at commit `7567d1b81` still **`status: draft`**, assigned to Talos, `target_release: "later"`, covering 171 call sites of which 20 are boot-blocking. Its first step of five is BUILT and has shipped since v1.96.0: readers resolve `memory.md` and `memories.jsonl` first and fall back to the old names through one module (`resolve`, `vault/tools/lib/memory_surfaces.py:128`). No file has moved, and the spec records steps 2 to 5 as not started (:344).

The box ships one memory folder and one index name (`find . -type d -name memory`, 2026-10-04). In the crew Studio, 22 memory folders use three different filenames as their index (`find agents .tropo-studio -type d -name memory` for the folders, then `ls` in each).

| Index filename | Folders | Which |
|---|---|---|
| `agent-memory.md` | 12 | 5 executives, stratus, cosmo, 5 talos director capsules |
| `memory-current.md` | 6 | the studio scope (live) + 5 director capsules (retired v2) |
| `MEMORY.md` | 3 | `agents/mike/` (crew), `agents/silas/` (crew), `agents/directors/d.green-city-pm/` (crew) |
| both of the first two | 1 | `agents/tropo/` |

The collision the rebuild set out to remove — one filename meaning opposite things at two scopes — is closed inside the six folders `6f29870e5` names and open in nine of the ten others it declared out of scope: six carry `memory-current.md` at agent scope, three still carry `MEMORY.md`. The activation playbook still branches on it, telling v1.0 agents to read `MEMORY.md` as before (`99341618.md:432`).

The **public v1.95.0 box shipped the collision to customers.** The shipped skeleton carried both `MEMORY.md` and `memory-current.md`, each claiming to be the boot read. The crew fixed the skeleton on 2026-09-07, the day after v1.95.0 was published (`591a5fc1b`); v1.96.0, released 2026-09-09, was the first public box with one index. A Studio installed from v1.95.0 keeps its `MEMORY.md`: updates are barred from touching it (`F7_STATE_REASONS`, `vault/tools/lib/package_state_exclusions.py:146`), and on a case-insensitive filesystem `resolve` returns it for the new name `memory.md` before trying `memory-current.md`. The shipped `memory-current.md` tells a first boot that it "dispatches sa.memory-curator (trigger=boot…)" (:6) — a trigger the shipped class-def lists as retired (`50c0bdce.md:124`).

**State.** The v3 index-and-bodies shape is BUILT and PROVEN; in the crew Studio it carries five executives and the studio scope daily. The ceiling gate is BUILT and PROVEN — and proven lossy without a routed overflow. The overflow pattern is BUILT and, since 2026-09-26, the crew's fold rule (`f01543be8238` (crew), rule 9, `status: new`); nothing shipped enforces it, so nothing prevents the next fold from discarding again. The fold after close is RULED, shipped at v1.102.0, and PROVEN in the crew Studio, as is the weekly sweep behind it. The four-name symmetry is PROPOSED beyond its first step. The standing risk is governance drift, and it is the crew's: all 24 shipped bodies carry `type: memory` and a governed uid, while 87 of the crew's 431 entry bodies do not carry `type: memory` (`find agents .tropo-studio -path '*/memory/entries/*.md'`, then `grep -L '^type: memory$'`), and all 34 recovered pins are among them. The type field is not their only barrier: every one of the 34 carries a slug in its `uid:` field, 29 to 72 characters, where a governed uid is exactly 8 or 12 lowercase hex (`UID_SHAPES`, `vault/tools/lib/governed_path.py:108`). They are reachable by link and unfindable by the index until both fields are minted properly.

**Diagram:** [`05-memory-architecture.svg`](svg/05-memory-architecture.svg) — Three memory scopes, the 32,768-byte index ceiling, where a fold puts what it cuts, and curation as fold-after-close with a weekly backstop.

---

## 8. The event system

All coordination between agents, and between tools and agents, flows through one typed, append-only log. The drain and release-close recognition (`load_event_union()`, `tropo-check-events.py:288`; `vault/tools/lib/release_close_recognition.py:39`) read their state from this log rather than from anyone's claim about what happened; a boot run keeps its `run.jsonl` (`RUNS`, `tropo-boot-run.py:68`).

The canonical write path is `vault/tools/tropo-emit-event.py`: every event is one CloudEvents v1.0 envelope, written only through that tool. Reads go through `tropo-check-events.py` (per-agent drain) and `tropo-query-events.py` (general query). Four properties define it:

**1. Queries, not channels.** The pre-v1.61 channel system — pair channels, `ops.md`, `alerts.md` — was retired by events.capsule Rule 13, and agents query the log directly. Two user-facing surfaces were kept, `channels/tropo.md` and `channels/releases.md`. Rule 13 calls them projections of the event log, but the renderer that would make them so is unbuilt: the capsule books it as a follow-on and says the two files are "maintained as-is" until it ships (`vault/capsules/tropo-events.capsule.md:854`). Nothing maintains them: no tool in `vault/tools` writes either, the box ships neither (`ls channels/`), and the crew Studio at commit `7567d1b81` last committed either in its 2026-07-05 import (`dd8622287`). The retirement is still incomplete in what ships. The founder found it, not an instrument: Mike ran a fresh concierge against the shipped v1.92 box and it recommended the retired model, correctly quoting `vault/playbooks/57a87003.md`. A 2026-08-26 sweep found 39 live channel instructions across ten shipped playbooks and cured four files (`326364a5b`, `5603003ec`). At v1.102.0 seven lines survive in two playbooks, both `status: active` and `extraction_scope: ship`: [`Start a Project`](../../vault/playbooks/57a87001.md) logs completion to `channels/ops.md` (`:224`) and says team setup "adds pair channels" (`:264`); [`Reconcile Imports`](../../vault/playbooks/4a2f6dbd.md) routes bulletins and failures to `channels/ops.md` and `channels/alerts.md` (`:75,341,342,344,345`), neither of which exists in the box. The checker built during that sweep (`f940f503a`), `vault/tools/tropo-check-doc-currency.py`, runs as a release guard (`doc_currency_problems()`, `vault/tools/lib/build_guards.py:630`) and passes the six path references: it fails a dead path only in a link, a fenced block or a backticked list step (`classify()`, `tropo-check-doc-currency.py:132`). It scans playbooks only (`DEFAULT_GLOBS`, `:375`), so steps that append to `channels/ops.md` in two shipped skills (`vault/skills/tropo-register-file.md:45`, `vault/skills/tropo-create-governed-folder.md:61`) go unread.

**2. Identity-guarded writes.** Each agent carries two UIDs on two axes — a party UID for messaging, an agent-root UID for lineage — and the emission tool rejects wrong-axis traffic on both the source and the subject. Both guards fail open by design: if the agent registry yields no party UIDs, the check returns without deciding rather than blocking on an infrastructure error (`_guard_party_axis()` and `_guard_subject_axis()`, `tropo-emit-event.py:312-314,338-340`). The 2026-08-31 composite-UID width change broke six emit sites in the crew Studio: three uid gates refused a 12-hex value outright, a fourth silently dropped it from writer-instance derivation (`_append_v2()`, `:667-671`), and two unanchored `party_uid` scans returned its first 8 characters, a wrong identity rather than a missing one. No agent minted after the flip could send an event. The first sweep, `3e7b461fc` (2026-08-31), reported all six converted and live-smoke proven; the fix that landed is `68807ff53` (2026-09-01).

**3. A three-state delivery contract**: delivered → read → answered. Delivery is the event in the log; *read* is a per-reader receipt at `vault/events/receipts/<party>.jsonl`. The locked events capsule declares that record durable and governed: `tropo-events.capsule.md:744-748` specifies a "Per-reader append-only ledger" and defines *read* as "in recipient's receipt ledger". The crew Studio treats it as machine-local state: its receipts and per-reader cursors left version control on 2026-09-05 (`9099f3dc1`; `.gitignore:173` (crew)), so a fresh clone starts with no read history. The capsule, three versions later at v1.16, does not record the reclassification. *Answered* requires a reply whose `correlationid` or `causationid` matches the original; both axes are held to the same terminality requirement, and the guard resolves against the canonical event union, not the derived SQLite cache (`95d2197b9`). The drain enforces terminality only on a reply that carries an `event_uid` (`scan_unanswered_rr()`, `tropo-check-events.py:463`); a fresh Studio's events carry none, so there any correlated reply closes the thread and `--not-final` has no effect ([known limitation 15](../../KNOWN-LIMITATIONS.md)).

**4. Tool writes in the same record.** Six tools and one library call `auto_emit()`; three log a file-change event into the same log (`tropo-rebuild-vault.py:617`, `tropo-recycle.py:632`). `tropo-restore.py` and `tropo-archive.py` log through `tropo-emit-event.py`; `tropo-disposition.py` logs only through the tools it runs. So "what happened, in order" is one query. In the crew Studio the streams carry 1,901 such events (`grep -ho '"type": "tropo.sub[^"]*"' vault/events/streams/*.jsonl | wc -l`).

**State.** The box ships no event log (`ls vault/events` → no such directory), and a fresh Studio starts on the legacy writer: one global log, `vault/events/00-events.jsonl`, appended under `flock` with `max(id)+1` (`_next_id()`, `tropo-emit-event.py:419`). Per-writer streams are opt-in: a one-time cutover, `tropo-mint-id.py --kind studio --cutover-evidence`, hash-freezes that log and switches the emitter to `vault/events/streams/` (`mint_cutover_marker()`, `vault/tools/lib/event_identity.py:752`; shipped in v1.97.0). It is BUILT and unit-tested (`vault/tools/tests/test_customer_event_bus.py`); nothing runs it for the customer. The dual-epoch ledger is PROVEN in the crew Studio: the legacy epoch is frozen byte-for-byte at 6,678 rows (`wc -l vault/events/00-events.jsonl`; its sha256 equals the cutover marker's), and 457 per-writer stream files carry 12,186 rows (`ls vault/events/streams | wc -l`; `cat vault/events/streams/*.jsonl | wc -l`). `vault/events/00-events-index.sqlite` is a derived projection over that canonical JSONL union, never the delivery truth itself; it self-heals through `event_identity.ensure_sqlite_projection()` (`vault/tools/lib/event_identity.py:1191`). Per-writer streams exist because the single global log could not survive concurrent clones: on 2026-07-15 two crew clones both minted event `00006385` under that legacy writer, `flock` being process-safe only within one filesystem (`vault/files/4ba01017.md` (crew), still `status: active`, `priority: p0`). In a Studio shared through git, an emitted event exists only in the emitting agent's own clone until that agent's next `git push`; a reply written but not yet pushed is, to every other agent, indistinguishable from a reply never written.

**Diagram:** [`14-event-ledger-v2.svg`](svg/14-event-ledger-v2.svg) — Event ledger: default single log, opt-in cutover to per-writer streams, the read union, receipts, SQLite projection; crew Studio counts.

---

## 9. Tropo Work

Tropo Work is the Studio's work-management application: real work captured as typed, governed files with an audit trail rather than as chat messages or rows in an external tracker. It exists so the system can say what each agent is working on, and whether a decision was actually made, without a human re-reading everything. The box ships few of its records: of 258, 38 are decisions, 17 projects, 14 tasks, 4 notes and 2 design briefs, and no release or release plan (the first `type:` line of each file's frontmatter across `vault/files/*.md`, 2026-10-04). In a working Studio its types are the largest population: by the same count the crew Studio at commit `7567d1b81` holds 955 tasks, 817 projects, 661 notes, 325 design briefs, 130 releases, 72 decision records and 64 release plans — 3,024 of 6,358 records.

**Status is per-type, and rolled up by a computed view, never stored.** Each type keeps its own vocabulary — a task moves through `new` / `accepted` / `active` / `closed`; a release-plan through `specify` / `locked` / `active`, among others. A `meta_status_rollup` block on a type's capsule buckets its values into To Do / In Progress / Done for boards to read. 38 of 69 capsules declare one (`grep -l '^meta_status_rollup:' vault/capsules/*.capsule.md`); everything else resolves to lifecycle-N/A by design.

That view broke silently for one type. The v1.6 amendment to `tropo-release-plan.capsule.md` (2026-08-10, talos-t40) added `status: locked` to the enum without adding it to `meta_status_rollup` — a value the enum allowed and no bucket claimed — so every locked release-plan resolved to lifecycle-N/A for 27 days. It surfaced only when a release ran into it — the `full-release-validation` M2 regression on v1.95's candidate #2 (`4262d5fa`), ruled by Metis G122 — and closed in the v1.8 amendment (2026-09-06, talos-t63), which buckets `locked` to In Progress (`tropo-release-plan.capsule.md:50`). The check written to catch this gap cannot fire. `check_meta_status_m1_m2` (`vault/tools/tropo-validate.py:7302`) warns when an enum value has no bucket, but it keys enums by capsule file stem (`:7343`) and rollups by the stem with `tropo-` stripped (`:6993`), so the lookup at `:7372` matches no shipped capsule, as at v1.93.0 and v1.95.0. The index rebuild refuses a non-total rollup (`_validate_rollup_totality`, `vault/tools/lib/lifecycle_machine.py:376`) only for the four capsules that declare a `lifecycle_machine:`; release-plan is not one. With the keys aligned, no value is uncovered in the 32 types that declare both.

**Owner, verifier, and approver are three separate roles, and neither independence is mechanically enforced.** Verification independence has been RECOMMENDED, not enforced, since task capsule v4.0 (2026-05-03, Argus A43; Rule 1, `tropo-task.capsule.md:337`), which explicitly drops the prior `owner ≠ verifier` validation check. The capsule declares approver independence ENFORCED (Rule 14, `tropo-task.capsule.md:351`; ADR-044; Check 22), with a carve-out for human approvers. It is BUILT, not enforcing: `check_task_approver_distinct_from_executor` (`vault/tools/tropo-validate.py:8332`) emits WARN and returns literal zero defects by design. The check also examines nothing: it selects tasks with `isinstance(fm_text, dict)` (`:8358`), but `split_frontmatter` (`:441`) returns a string, so every file is skipped and the validator always prints "[PASS] 0 approval_required+closed+done task(s) checked". No task in the box sets `approval_required: true`; 2 of the crew Studio's 955 do, neither closed. Its spec schedules a WARN→ERROR ratchet (`vault/files/d996b941.md:98` (crew)) with no cycle named, is itself `status: done`, and does not ship, though Rule 14 links to it.

**Inboxes are transition areas, not storage, and the rule is mechanically checked.** The Inbox Transition Protocol (`check_inbox_transition`, `vault/tools/tropo-validate.py:8456`) errors on terminal-status members and warns on active-work ones. The check reads the per-machine index; replaying its rule over `vault/files/*.md` frontmatter finds no violation in the box and 103 terminal-status members in the crew Studio, 100 of them in its own inbox project, `2d5f9b04` (crew), where work without explicit project membership routes. The box deliberately ships without it: `SHIP_EXCLUDED_MINTED_LOCALLY` (`tropo-build-release.py:511`, ruling metis-g114) withholds the inbox and the vault entity from every build, so no two Studios share an inbox uid. `tropo-project.capsule.md:308` still says the inbox "ships in every fresh install". Six of the box's eleven templates carry the withheld uid as the literal `member_of:` default (`grep -l 2d5f9b04 vault/capsules/templates/*.md`), up from three at v1.95.0 — three of the five templates added since were written with it — as do the note and design-brief capsules and three shipped records, including both board definitions. Since v1.93 the mint corrects what it mints: `_ground_member_of` (`vault/tools/tropo-mint-id.py:1027`) keeps a declared default only if it resolves to a live project here, and otherwise substitutes the vault-entity's `inbox_project:`, written by genesis (`_mint_genesis_pair`, `tropo-rebuild-index.py:7878`). The shape is uncured: the templates encode a foreign uid instead of a sentinel, and when no inbox resolves the mint warns and returns the record untouched (`tropo-mint-id.py:1085`, "WARN, NEVER BLOCK") while the same function's docstring at `:1044` promises a refusal. Task `f015167671b3` (crew) asks for the sentinel plus a hard refusal; it is `status: new`, `target_release: "later"`.

**The board-definition type is back in use; the board-snapshot type is dormant.** A snapshot's definition and target entity must resolve (ADR-035 Surface 2), a halt the `create-snapshot` skill carries and no tool checks. The box ships two definitions and no snapshot. `tropo-render-roadmap.py` reads `release-board` (`f015aeba18cf`, 2026-09-11) to render `boards/roadmap.html` and `work-view` (`f015f8a74a55`, 2026-09-27) to render `boards/local/work.html`, a page git ignores; with none found, `load_definition` (`:621`) falls back to a constant in the tool. The crew Studio holds 55 snapshots, the last taken 2026-05-17 (`taken_at`). Day-to-day status lives in `boards/`: 7 files in the box and 6,174 in the crew Studio (`find boards -type f | wc -l`), 5,489 of them evidence files for one release under `boards/metis/v1100-post-ship/` (crew). In the crew Studio it mixes tool-rendered projections (`tropo-render-studio-map.py` → `boards/po/studio-map.html`) with hand-authored markdown outside the typed system. One of Mike's v1.96 rulings — "I choose 1. there are other small fixes I am directing, like to documentation" — sits verbatim in `boards/metis/v196-scope-board.md:46` (crew), in `vault/files/v196-design-brief-f0155c4aa2c7.md:147` (crew), in the v1.96 release plan `f015ebf6b7e9` (crew), and in `vault/events/streams/6e3ee8ddf1b505ff.jsonl` (crew), with nothing checking that the four agree.

**The box ships 38 decision records; the crew Studio holds 72.** In the box `grep -l '^type: decision' vault/files/*.md` returns 38: 37 ADRs between ADR-001 and ADR-041 plus the license reversal, ADR-060. No other later ADR ships: ADR-044 (`bfcd1a5b` (crew), `extraction_scope: argo-reference`), which the task capsule's Rule 14 cites, is absent. In the crew Studio the same command returns 73; one hit, `df73af30` (crew), is a `type: document` article quoting `type: decision` at line 121. The 72 run through ADR-068 (2026-09-07); one decision record was created after 2026-09-08 (`f015f1a08f20` (crew), 2026-09-25) while its tasks grew from 526 to 955.

---

## 10. orient() and the Distiller

The Distiller — `orient()` — ranks and serves what a task should read. One call, `--task <uid> --as
<agent>`, answers a single question: given this task and this viewer, what should I read? Argus's
2026-09-03 transfer letter calls it what Mike wants most (`agents/argus/transfers/A167.md:47`
(crew)). The 2026-08-12 dogfood produced six findings (`a73cef23` (crew)), headed by the ranker.

### Three stages, all built

Stage A walks the graph from the task to draw a candidate circle. Stage B ranks it. Stage C opens the
surviving bodies and returns verbatim spans with provenance. All three exist in code:
`vault/tools/tropo-orient.py` (3,089 lines), `vault/tools/lib/orient_stage_c.py` (1,720),
`vault/tools/lib/span_guard.py` (452), plus 8,728 lines of distiller libraries across seven modules
(`wc -l vault/tools/lib/distiller*.py`). A and B are free and make zero model calls. Stage C runs only
behind `--read`, which no environment variable can set.

Since v1.97.0 (2026-09-14) the tool has two paths. The default call returns a citation list from a
ranked circle; the code calls it legacy (`--draw-budget`, `tropo-orient.py:2968`). `--packet`, and the
boot, session and `--for-librarian` flags that imply it (`current_packet`, `tropo-orient.py:2953`),
return a source-bound packet assembled by `vault/tools/lib/orient_context.py`. Boot calls the packet
path (`.tropo/orientation.md:39`), and `vault/tools/tropo-scope.py` wraps it for authoring.

### What a run returns

The worked example is a crew call, `python3 vault/tools/tropo-orient.py --task f0151b4347af --as
orpheus`, measured by replaying its ranking core (`distiller.orient_deterministic`,
`tropo-orient.py:1668`) from the code at crew commit `7567d1b81` against that Studio's index as built
2026-10-04, a per-machine product no commit holds. The answer carries an instrument line — *drew up to
256 candidates, ranked 256, showing top 8 — deterministic tiers only — 0 model calls* — and five
blocks: the ranked eight; the complete one-hop neighbourhood; working-list rows pointing at the task;
keyword hits; and 16 reference observations — walk targets with no index entry or a malformed uid.

The task is a v1.95 documentation task about rebuilding the Studio Map, and its frontmatter names six
references. **None of the eight ranked documents is one of them.** All eight sit two hops out and are
capsule definitions, tools and how-tos. The six declared references sit one hop away, at governed
ranks 11 to 105 of 256.

### Why the ranked tier behaves this way

`distiller_ranker.py:364` declares the default profile, in which `layer` weighs 0.45 and `relation`
0.35, and a task-tilt adds 0.15 to one weight based on the anchor's type. The ranker returns the
post-tilt profile on the `RankedCircle` (`distiller_ranker.py:970`), but only the packet carries it
out (`ranking`, `orient_context.py:630`): the default path's printed answer and `--json` hold neither
the weights nor the tilt. `layer` is a fixed type-tier prior (lines 102–159) in which the governance
tier scores 1.0. Under a `task` anchor's tilt, any live governance-tier document a walk hop reaches
scores 1.075 (0.45 layer, 0.45 state, 0.175 relation) before connectivity. Ranks 3 to 10 tie there, so
six of the eight seats go by ascending uid (`_sort_key`, `distiller_ranker.py:765`).

`relation` exists precisely to lift a document the task explicitly cited — `RELATION_DELIBERATE = 1.0`
against `RELATION_STRUCTURAL = 0.5` (`distiller_ranker.py:232-233`). It does not fire in the crew
example (commit `7567d1b81`). The task declares its six references under `rel: references`, which the
index writes as `rel='references'` edges; `vault/tools/lib/task_circle.py:404` reads only `rel IN
('member_of','refs','governed_by')`. `SqliteStructuralIndex.structure('f0151b4347af')` returns `refs:
[]`, so every declared reference lands as structural, 0.5, never deliberate. A 2026-09-19 cure
normalises that alias inside `relation_score()` (`distiller_ranker.py:296`), which never receives the
label. The live crew index held 6,681 `refs` edges against 972 `references` (`select rel, count(*)
from edges group by rel`, 2026-10-05). The boost the ranker was built to give is silently withheld,
and restoring it would not be enough: +0.175 lifts the v1.95 release plan to rank 1 and leaves the
five work-tier references below the 1.075 tie.

The default profile has no topical feature; the keyword block measures aboutness but is deliberately
unranked. The packet path ranks under a second profile, `orient-current-ranking/4`
(`distiller_ranker.py:371`): structural weights scaled to a positive sum of 0.20, `recency` at most
0.05, and `retrieval_match` — IDF-weighted coverage of the question, or of the task's title and tags —
at 0.75. Its full-credit override for a declared reference keys on the `ref-of-task` label
(`distiller_ranker.py:493`), which a `references` edge never earns.

### The two legs still open

Design brief Phase-2 orient() (`33ca5ad5` (crew)) was closed by the 2026-09-07 backlog sweep on the
verdict "the quoted-source reading path shipped", and **reopened the same day** by vela-v79 at the
founder's board review. At crew commit `7567d1b81` it remains `status: design`.

The rot face is wired on one path. The packet path consumes the verdicts whose judge and writer the
Gardener section describes: it screens the ranked prefix through `evaluate_pruning_contract`
(`orient_context.py:140`) and withholds a body whose current verdict is `finished`, `superseded` or
`abandoned`. The default path reads none, and Stage C's own module still hard-codes the gap —
`orient_stage_c.py:194`, `BODY_ROT_SCREENED = False`, AC10's named interim mode, so the block states
plainly that no body was screened.

The first sweep has not advanced since 2026-08-15: in the crew Studio 275 of the 6,358 bodies in
`vault/files/` carry a `pruning:` stamp — 4.3% (`grep -l '^pruning:' vault/files/*.md | wc -l`;
denominator `ls vault/files/*.md | wc -l`). The box ships none there (0 of 258); a new Studio's packet
can report them only as `unjudged`. The reopen also names the defect that hid this: a verification
verdict covering one deliverable closed a five-lock design brief. **Verdict granularity.** A
record-scope walk of the other 34 swept records that day reopened 12 and left about 13 unwalked
(`agents/vela/transfers/V79.md:26` (crew)).

### The feed gap cured once, then lapsed

`orient()` reads relationships from the index's edges, so one living only in prose is invisible to it.
The measured instance, in the crew Studio (commit `7567d1b81`): the 17 release plans for v1.86 through
v1.96 are `member_of` the *dev*-pipeline `cd1fcd25`, not the release-pipeline `634913c2` they ignite
(`member_of` parsed from 64 release-plan files). The August cure was one hand-added `refs:` line per
plan, carried by the plans for v1.92 through v1.94 and dropped by v1.95's and v1.96's. The seven plans
from v1.97.0 through v1.102.0 declare `member_of: 634913c2`, each by its author's hand. Minting the
edge by construction is still unanswered: `vault/capsules/tropo-release-plan.capsule.md` contains zero
occurrences of `634913c2`.

The doctrine drawn from that incident, ORIENT BEFORE YOU SCOPE, lives in the strategist's governed
entry (`vault/agents/9fc001c3.md:350` (crew)), in no boot file, playbook or capsule; the box carries
the practice as instruction, not gate (`docs/tropo-studio-map.md:65`, `.tropo/orientation.md:39`).

### State

Twenty-five orient and distiller test modules ship (`ls
vault/tools/tests/test_{distiller*,orient_*,tropo_orient_reference_observations,po_first_boot_orientation}.py
| wc -l`). A box cannot run them all: `test_orient_cascade_phase1_4883fa94.py` anchors on the record
`b1e7a2c3` (crew), and `test_orient_cockpit_route.py:437` shells `node --import tsx` inside
`tropo-app/`, which does not ship. `test_closed_gateway_refuses_by_name_and_spends_nothing` asserts a
named gateway refusal on a non-interactive `--read` without `--yes`, but `_approval_from_tty` returns
False off a tty (`tropo-orient.py:2442`), so the gateway probe at :3035 is never entered. That
ordering is declared deliberate (:3036-3037); a 2026-09-03 triage classed it defective
(`agents/sa/sa.suite-health/activation-log/009-metis-g117-record.md:26` (crew)), unfixed.

In the crew Studio (commit `7567d1b81`) the metered tier's last two day-ledgers, 2026-09-13 and
`vault/loop-runs/.model-spend/2026-09-14@1.9.0.json` (crew), hold 93 reconciled Stage C reservations
and $2.48 of spend (`actual_total_nano_usd`, summed).

The Librarian brief `0e46a5ab` (crew) is `status: design`, reopened 2026-09-07 as the eighth instance
of the same verdict-granularity defect: two of Phase 1's four legs landed — `--for-librarian` at
`tropo-orient.py:2921`, which writes the packet feed, and the librarian skill beside it — and the
sweep closed the phase-gated program on them. What has not happened is the measurement that decides
whether L2 gets built. AC3's `agents/<slug>/.tropo-capsule/librarian-log.jsonl` became the packet
path's observation log: five crew agents' logs hold 1,341 rows (`wc -l
agents/*/.tropo-capsule/librarian-log.jsonl`), 403 of them delivered packets, two the Librarian
entries of 2026-08-15. No row records a session of the Librarian command v1.97.0 added
(`vault/tools/lib/orient_session.py:226`), a usage-feedback submission or a packet-path Stage C read,
and every packet still lists `live-relevance-and-repeated-use-acceptance` as pending
(`orient_context.py:30`).

---

## 11. Pipelines, playbooks, loops

Three orchestration classes, three jobs. A **pipeline** is a fixed DAG of steps, authored once and versioned; each execution is a typed pipeline-run pinning the template version with its own event journal. A **playbook** is a governed procedure in natural language, executed by an agent against milestone gates. A **loop** is neither: a `type: loop` entry declares a goal, trigger, policy, tools, verifier and brakes (`tropo-loop.capsule.md` §Required Frontmatter; `cadence` is optional, required only when the loop is registry-dispatched), and its executor decides the next step at each pass.

| Class | Path known in advance | Instance type | Template governed by | Instance governed by |
|---|---|---|---|---|
| Pipeline | Yes — DAG fixed at author time | pipeline-run | `tropo-pipeline.capsule.md` | `tropo-pipeline-run.capsule.md` |
| Playbook | Yes — linear or Groups-DAG | playbook-run | `tropo-playbook.capsule.md` | `tropo-playbook-run.capsule.md` |
| Loop | No — agent decides each step | loop-run | `tropo-loop.capsule.md` | `tropo-loop-run.capsule.md` |

### The two-pipeline constitution

Tropo ships Tropo through two ignition pipelines and two triggered legs. `dev-pipeline` (`cd1fcd25`, v2.0.0) runs Specify → Build → Test; the split moved every release-class node out of it, so a dev-spec closes at one tested SHA and produces no release artifact. `release-pipeline` (`634913c2`, v1.0.1) runs Assemble → Verify → Publish; its only ignition is a locked release-plan, and closure is a journaled side effect of terminal verification or a public receipt, never a close node of its own. Locks start only these two; Assemble fires `doc-pipeline` (`5a4337ff`) and `test-pipeline` (`da3f50dc`), each required leg terminal or attested before step `2e9b1db7` (`RELEASE_WAIT_STEP_UID`, `9e7003b1.py:3828`) completes. Eight root pipeline definitions ship (`grep -l '^role: root' vault/files/*.md | wc -l`, 2026-10-04); seven carry `status: active` and `app-pipeline` (`2918e3b4`) is draft. Neither ignition pipeline has a "park" state: a dev-spec's uid joins its release-plan at lock (`append_uid_to_plan_list`, `tropo-lock-dev-spec.py:312`). The release folder program reads only the plan's version and commit ([`RELEASING.md:149`](../../RELEASING.md)); the older build's lock-static step still refuses a member that is not done (`vault/tools/tropo-build-release.py:6016`).

Runs journal to `vault/pipeline-runs/` (crew); the box ships none. The crew Studio at commit `7567d1b81` holds 246 run folders (`ls vault/pipeline-runs | wc -l`, 2026-10-04). The v1.102.0 run, `release-pipeline-f015242f18a5-2026-09-30` (crew), closed `complete` with `2e9b1db7` `declared`.

Dev-specs close through `tropo-close-dev.py`. Per Mike's 2026-08-21 ruling ("I just don't see any value. I think you fix it now") the close records rather than gates: a dirty tree, a wedged ceremony state and a superseded prior run each land on the receipt. It refuses in two cases. One is when the spec, its activation, its pipeline-run or that run's folder does not resolve, "because a receipt needs a journal to live in." The other, added in v1.100.0 (2026-09-23), is a spec the event-cutover marker pins as evidence (`pinned_evidence_uids()`, `tropo-close-dev.py:485`): closing it would edit bytes every event emit verifies. The docstring still calls the first "The ONLY hard stop" (`tropo-close-dev.py:28`).

### Playbooks as governed procedure

`vault/playbooks/` holds 26 files (`ls vault/playbooks/*.md | wc -l`, 2026-10-04). A further 19 playbook files sit at the top level of `.tropo/playbooks/` (`ls .tropo/playbooks/*.playbook.md | wc -l`, 2026-10-04; 23 counting its subdirectories). Their runs journal to `playbook-runs/` (crew) at the repo root. The crew Studio at commit `7567d1b81` holds 929 run folders (`ls -d playbook-runs/*/ | wc -l`, 2026-10-04); the playbook-run capsule requires a `run.state.json` in each (`tropo-playbook-run.capsule.md:176`) and none holds one (`find playbook-runs -name run.state.json | wc -l`).

A playbook using the Groups model — the Agent Activation playbook ([`vault/playbooks/99341618.md`](../../vault/playbooks/99341618.md), Groups 0–5, `99341618.md:142-152`) — asks the executing agent to append a `milestone_fired` event as each group's last act, and to refuse to begin group N until it has read the prior milestone out of `run.jsonl`. Nothing mechanical enforces that. There is no playbook engine in the toolbelt, and the playbook capsule says a rule violation "HALTS execution (runtime obligation; not validator-enforced since content is natural language)." The gate is a rule an agent follows, and agents have been measured skipping numbered steps and reporting them done. Since v1.96.0 (2026-09-09) one step has a witness: Step 2.0's own command writes a `step_disposition` row, and `audit()` (`vault/tools/lib/run_journal.py:130`) reports, and never refuses, a `Context Loaded` milestone fired without it.

### Loops

Three `type: loop` entries ship (`grep -rl '^type: loop' vault/files/ | wc -l`, 2026-10-04), all from the six frozen when the loop capsule went strict (v1.5, 2026-07-17). A loop's `goal` must be authored by a principal other than its executor and is frozen once its run starts; a run with no brakes, no goal, or no verifier does not start. The line against a pipeline is explicit in the capsule: "if you can draw the whole DAG before running, it is a pipeline, not a loop." What dispatches them is covered under Recurring machinery.

### `derive_state()` and the receipt path

Every pipeline-run folds its event journal through one function: `derive_state()`, at line 1022 of `vault/tools/9e7003b1.py` (10,475 lines, `wc -l`, 2026-10-04). Its `step_completed` branch used to grant the terminal grade `verified` directly off an engine-sourced exit code, without routing through `action_verify_step` — then the only path that wrote an AC7 `verification_receipt`. A step could read `verified` with no receipt on the bus — one reason v1.93's freeze closed on two of four instrument receipts.

It is fixed, not merely filed. Dev-spec `77ec1d61` (crew), closed 2026-09-03T10:55:41Z in the crew Studio at commit `7567d1b81`, rewrote the branch behind a 2026-08-30T00:00:00Z cutover that grandfathers historical runs: after it, `step_completed` grades `completed` and a passing `verification_receipt` grades `verified` (`9e7003b1.py:1113`). A follow-up (`38a0e0a5` (crew), 2026-08-30) bounded the two timestamp holes that cure left — that record still reads `status: new` though its code is what ships. `test_derive_state_receipt_parity.py` passes 15/15 (`python3 -m pytest -q vault/tools/tests/test_derive_state_receipt_parity.py`, 2026-10-04).

### The order-vs-graph gap

A release profile declares its step order twice — a written list, and each step's own `depends_on_steps` — and nothing checks the two agree. The Studio's one release profile ([the tropo-release profile](../../vault/files/6bf18510.md)) was hand-amended twice on 2026-08-27 to reconcile them. `check_step_depends_on_acyclic` (`tropo-validate.py:4158`) walks those edges for cycles only; deriving the order from the graph, or flagging the mismatch, is unbuilt (verified 2026-10-04).

### The doc-pipeline's first real run

Most doc legs never reached the engine: in the crew Studio at commit `7567d1b81`, 26 of 39 doc-pipeline run journals hold a single `run_created` event and nothing more (`grep -c . vault/pipeline-runs/doc-pipeline-*/run.jsonl`, 2026-10-04). v1.95's doc leg (run `f0157d1c976a` (crew)) reached terminal through the engine on 2026-09-06 — the second doc-pipeline run ever to do so, and the first since v1.85 (`cba1b870` (crew), six steps verified, 2026-07-16). Three more followed, for v1.97, v1.98 and v1.102, so five journals carry `workflow_complete` (`grep -l workflow_complete vault/pipeline-runs/doc-pipeline-*/run.jsonl | wc -l`). Driving the v1.95 leg for real was not clean: terminal-verify refused a COMPLETE verdict because the receipts for steps `3ee9f8f9` and `343dd5d8` carry no `tested_commit_sha`, and `complete-workflow` recorded terminal anyway. The cause is a write-then-measure order: the engine journals every step, then measures the tree for cleanliness before stamping the receipt's commit — so the receipt cannot bind a tree that includes the writes it is about. `reverify-step` reopens only AC7 instrument nodes, so the receipt cannot be re-earned once the tree is committed. Both behaviours ship in v1.102.0: the finding (`f01531bdee72` (crew)), filed the day it was found, reads `status: new`, and no receipt on the three later legs carries a `tested_commit_sha` (`grep -c '"tested_commit_sha":' <run>/run.jsonl` prints 0).

**Diagram:** [`12-two-pipeline-dag.svg`](svg/12-two-pipeline-dag.svg) — Dev and release pipelines at v1.102.0, the half-built promotion lane between them, the removed runner, crew run counts, both closures.

---

## 12. Recurring machinery — studio-ops v2.0

A roster declares a Studio's recurring hygiene jobs. No roster ships; the crew Studio's, at commit
`7567d1b81`, declares thirteen: vault health, integrity audits, memory curation, the Gardener's
judging pass, a git commit backstop, and eight more. Until 2026-08-29 each
booting agent hand-assembled which were overdue and dispatched the ones it could. Mike ended that in
a live session, verbatim: *"I do not want them executing fleet ops anymore, I want them to read what
is past due and then warn me loudly."* He named the replacement in the same session — *"studio-ops
will be a definitive subsystem (like memory v3.0 is)"* — and the brief retired the term *fleet-ops*
(design brief `756a70a9` (crew), :38, :43, :51).

### Boot is the tick

Cron was rejected on portability grounds, not taste. Mike, same session: *"we maintain strong
harness and computer neutrality. Our studio might be running across 3 computers and 5 cloud agents.
What does CRON look like in that setup?"* The brief's answer: the repo is the computer, and boot is
process start — therefore the tick (`756a70a9:55` (crew)).

Boot is no longer the only tick. `vault/tools/tropo-fleet-ops-night.py`, shipped since v1.99.0, is a
headless runner for a macOS launchd job at 04:00 local, whose definition is in neither tree: disk
census, removal of the census's candidates, commit backstop, then a push of its log shard. In
the crew Studio at commit `7567d1b81` it has stamped 18 `run_complete` rows since 2026-09-17 — the
machine-local scheduler the brief ruled out (:55). Two of the 18 read `SKIP`: a skipped night still
stamps `run_complete` (`main()`, `:209`), which the status tool credits to three roster items
(`ALIASES`, `vault/tools/tropo-studio-status.py:141`).

### The parts

| Artifact | What it is | Measured |
|---|---|---|
| `vault/studio-ops/roster.json` (crew) | The schedule as data — runner, cadence, kind; nobody edits code to change a cadence. | 13 items in the crew Studio at commit `7567d1b81` |
| `vault/studio-ops/logs/` (crew) | Append-only run state, one shard per writer since 2026-09-20 (`vault/tools/lib/ops_log.py`). The single `log.jsonl` it replaced lost five `run_complete` rows to a rebase on 2026-09-19 despite `merge=union` (`.gitattributes:60`). Timestamps are the only ordering truth. | 274 rows in the crew Studio, one still in `log.jsonl`; 2026-08-26 → 2026-10-04 |
| `vault/tools/tropo-studio-status.py` | The single boot-time orientation call. Its core reads roster plus log and computes buckets; ten further sections read lineage, git, disk, open work, studio metadata, the nightly lane, identity, recorded drift, refused emits and the bus. Only the nightly lane is cached, for three hours — it is the only section that reaches the network (three calls; timeouts 8, 20 and 12 s). Dispatches nothing; writes a `status_check` row, its cache, two call-log lines, and one deduped crew broadcast when the attention set gains a member. | 1,330 lines |

*Counted by parsing the files themselves (`wc -l`, `json.load`).*

On a shipped box the tool prints its identity section and a `[WARN]` that studio-ops is not
initialised, exits 0 and reports no schedule (`main()`, `:1173-1191`); nothing shipped creates `vault/studio-ops/roster.json` (`grep -rl 'roster.json'
vault/tools`: four files, two tests writing temporary fixtures). Once an ops-log write has created `vault/studio-ops/logs/`
(`append_row`, `ops_log.py:178`), the same branch prints `FATAL` and exits 1 (`:1192`).

Read-and-warn is what ships: a boot dispatches nothing — no `sa.*` runner, for any
`type: loop`, in any `consent_mode`, however overdue (Step 5.1.7, [the Agent Activation
playbook](../../vault/playbooks/99341618.md):845). The executor appends its own `run_complete` row and
the warning clears. The crew Studio has RULED two exceptions: on 2026-09-20 Mike gave one executive
standing authority — *"Vela, you are the one agent that does not need to ask it's CEO for
permission to run our studio-ops"* (`vault/agents/523d663d.md:412` (crew)) — and decision
`f015f1a08f20` (crew), ratified 2026-09-25, runs the mechanical legs unattended at night.

### What it reports

Its second line self-measures the SLA (`last status check: 2h ago`); its third carries a state
signature over each roster item's bucket and every other section's lines, with the nightly lane's
growing ages stripped (`sig_core`, `:1231`). When the attention set is non-empty it ends with a
`SUGGESTION` block addressed to the human.

The crew Studio's check at 2026-10-04T02:00:22Z, the last before commit `7567d1b81`, read
**one STALE, twelve ok** — `sa.suite-health`, last completed
2026-09-29T08:57:00Z on a daily cadence. Of the log's 129 `run_complete` rows, 97 are dated after
2026-09-07: 57 written by Vela generations, 18 by the night runner.

### The attention set has read empty on ten checks

In the crew Studio at commit `7567d1b81` the log carries 141 `status_check` rows with an
`attention_count` field, from 2026-08-30 to 2026-10-04. Through 2026-09-07 it never read below 2,
and it sat at **9 across 20 consecutive checks
spanning 52 hours** — the same nine ids, warning into every
boot, nobody acting. Of the 69 checks after that date, ten read zero — consecutive,
2026-09-19T11:34Z → 2026-09-20T01:49Z — and sixteen read 8 or more. Read-and-warn makes the gap
visible and guarantees nothing about who reads it. The brief
declares that property — *"a studio nobody opens warns nobody"* (`756a70a9:97` (crew)).

### Three readers of one fact

The subsystem is BUILT and running in the crew Studio at commit `7567d1b81`. Two retirements the
brief declared have not landed — `fleet_ops_schedule:` blocks (`756a70a9:118` (crew)) and loop-entry
`last_run:` stamps (:119). There,
`grep -rln 'fleet_ops_schedule' vault/agents/` returns one, and that block gained two entries on
2026-09-16 (`vault/agents/523d663d.md:31` (crew)). The stamp gained a shipped writer,
`stamp_loop_last_run` (`vault/tools/tropo-boot-run.py:390`). The canonical [Agent Activation
playbook](../../vault/playbooks/99341618.md) still instructs the frontmatter walk at Step 5.1.7
(`:840-850`) and names no tool. The crew's derived fast path names the tool, then says of any
`last_run:` stamp "that frontmatter is still the truth for it" (`.tropo/boot-fast-path.md:127`
(crew)). Vela's agent entry
declares a third procedure, the standing authority (same entry, `:412`). The three
disagree in production: the crew copy of [loop entry `d1a4f8e2`](../../vault/files/d1a4f8e2.md)
carries `last_run: 2026-09-16`, `cadence: daily`,
`runner: sa.daily-vault-health`, while the log records that runner completing at
2026-10-03T10:53:16Z. At the 2026-10-04T02:00:22Z check a boot following the canonical playbook reads
a stamp eighteen days old; the tool reports it fresh.

### Unfinished, on the record

In the crew Studio at commit `7567d1b81` the implementation dev-spec `0be90697` (crew) is still
`status: draft`,
and says that Layer 0+1 was built before it was filed — the dev pipeline was
bypassed, and Mike caught it (:109). Layer 3 (every finding carries an owner and a disposition) has
**zero** finding events in the log — which contains only `status_check`, `run_complete` and `held` —
and the design brief, reopened on 2026-09-07 for that leg and one other, is still `status: design`.
Studio-ops is not one of the nine rows in `.tropo-studio/registries/subsystems.yaml` (crew)
(`status: ruled`, `count: 9`, 2026-09-07).

---

## 13. Callable surfaces

Five classes of callable capability ship in a Studio, each typed and version-controlled like any other governed file, bound by one rule: **if a capability exists, use it.** An agent does not hand-roll an operation the Studio already knows how to do correctly. The grouping is editorial: the capsules rule four "Pillar 1 callable surfaces" — tools, skills, session agents, actions — with no playbooks (`vault/capsules/tropo-action.capsule.md`:49, Intent), and the skills' own capsule (`a7c3f489`) reads `status: retired`, dated 2026-05-29.

**Tools** are Python programs, mostly CLIs, and the write-time enforcement locus. **Skills** are governed procedures an agent runs in its own context — open the file, read its Steps, follow them; there is no CLI. **Session agents** are ephemeral specialists commissioned for a bounded job and run in separate context, which is what makes them usable as independent verifiers. **Playbooks** are multi-step governed procedures. **Actions** are compound, atomic operations.

| Class | On disk | Catalogued | Typed | State |
|---|---|---|---|---|
| Tools | 144 `.py` at the top of `vault/tools/` | 104 | 114 `type: tool` | the catalogue is a floor |
| Skills | 27 in `vault/skills/` | 27 | 28 `how-to`, 27 from the directory | capsule retired, 1 draft from elsewhere |
| Session agents | 15 in `vault/session-agents/`, 3 class-def directories | 3 | 18 `session-agent`, 17 names | 14 uncatalogued, 1 doubled, 1 obsolete |
| Playbooks | 26 in `vault/playbooks/` | none | 16 `playbook`, 2 `document` | 8 untyped, 6 draft |
| Actions | 10 in `vault/actions/` | none | 10 `action` | 9 published, 1 draft |

*Measured in the box at tag `v1.102.0`, 2026-10-04: `ls vault/tools/*.py`, `ls` for the other four, `grep -l '^type:'` for types. `vault/00-index.jsonl` is built per machine and does not ship.*

The 104 in `.tropo/tool-catalog.md` is 102 entries whose file reads `status: active`, one draft (`tropo-release-folder.py`) and one with no `status` (`tropo-run-rag-pipeline.py`): `collect_tools` in `vault/tools/tropo-generate-capability-catalogs.py` v1.15 excludes only `deprecated` and `superseded` (:334). It omits 41 of the 144 tool files: 29 carry no `uid:` and get no index row, 10 declare `extraction_scope: argo-reference` although they ship, 2 are deprecated or superseded. The directory is not the class in either direction: one draft `how-to` sits outside `vault/skills/` (`vault/files/e9a2c4d7.md`), and a further 23 `*.playbook.md` files live under `.tropo/playbooks/`. Eight of the 26 files in `vault/playbooks/` carry no `type:` in their frontmatter, in a Studio where `type` is the governance primitive; six are draft, among them `po-first-boot-orientation-f015f6f98b9b`, the walk the concierge offers once per install (`.tropo/concierge/activate.md`:94, step 8). `tropo-delete-entry` is the one draft action.

The session-agent registrations are wrong three ways. The generator walks only `agents/sa/` (`main`, :572), which holds three class-def directories, so the shipped catalogue lists three classes and 14 classes in `vault/session-agents/` appear in no catalogue, `sa.skeptic` among them. The crew Studio (commit `7567d1b81`) keeps 16 directories and catalogues 16, missing only `sa.criteria-reviewer` (`5c1aef02`). `sa.reconciler` is registered twice under two uids (`3a243d6d`, `3bedf4b2`) with nothing marking which is canonical. And one of the three catalogued classes is not dispatchable: `sa.channel-health-monitor` (`5993a668`) reads `status: active` and ships in the catalogue with an ordinary trigger description, while its own body carries "⚠️ OBSOLETE — DO NOT DISPATCH."

**The discovery layer** is those three catalogues plus `.tropo/toolbelt.md`, all emitted by the same generator and stamped `generated_at: 2026-09-30`. Playbooks and actions have never had one. `.tropo/skill-catalog.md` declares `source: .tropo/skills/*.skill.md`, a directory that does not exist, while the generator reads `vault/skills` (`tropo-generate-capability-catalogs.py`:571). None of the tool catalogue's 104 UID links resolves: each targets `vault/files/<uid>.md` (`emit_tool_catalog`, :421), a path no tool has. The belt lists the **23** tools that declare `belt: true`. Only the tool catalogue is index-derived: `collect_tools` returns an empty list when `vault/00-index.jsonl` is absent (:323), so regenerating before the index is built writes an empty tool catalogue (`f0156299606a` (crew), filed 2026-09-20, `status: new`). The skill catalogue, the session-agent catalogue and the belt are generated by walking the tree, so each lags only its own last run.

**The model directive.** Mike locked it 2026-09-05 (`agents/sa/commission-quickref.md`:211, "Model / cost tier"): every dispatch passes an explicit model sized by the class's declared `cost_tier`, never inheriting the spawner's own sleeve. Compliance is partial. In the crew Studio, **215** of the 248 `sa.*` activation-log records added on or after the lock date (by adding-commit date) carry a `model:` field, and **11 of the 215**, all written 2026-09-07, record the model as inherited from the spawner — the case the rule exists to prevent. No gate or validator refuses a dispatch that omits the model: nothing under `vault/tools/` reads `cost_tier`, the box's `CLAUDE.md` never mentions a model, and the record-field wiring is a task filed 2026-09-05 that reads `status: new` (`f015f4aa6812` (crew)). Of the 18 session-agent files in the box, 17 declare a `cost_tier` (`sa.channel-health-monitor` does not) and two carry values outside the declared `low | standard | high` enum — `sa.governance-validator` reads `low-standard`, `sa.memory-curator` reads `standard-high`.

---

## 14. Identity, genesis, and arrival

A Tropo box is a folder of files. It is not yet a Studio. It becomes one at **genesis** — the
single first-boot gesture that mints this installation's own identifier, gives it a human name,
and puts the person who owns it on the record. One rule governs the area: **the box ships content,
never identity.** It is written that way because it was broken once, in a release that was fully
built and then thrown away.

### The defect that made the rule

Studio identity is a manifest at `.tropo/studio-identity.md` whose three identity fields are a
`studio_id`, a 4-hex `mint_prefix`, and a human `entity_name`, alongside provenance and the
registration flag `hq_registered`. The prefix is load-bearing — since the composite-UID flip
(`vault/tools/lib/governed_path.py:106-107`: `MINT_HEX_HISTORY = (8, 12)`,
`MINT_HEX_LEN = MINT_HEX_HISTORY[-1]`, so production width is 12; `3d430852` (crew) Stage B,
2026-08-31) every governed identifier a Studio mints is `<mint_prefix><8-hex local>`, so the prefix
is what keeps two studios' governed records apart when they federate. *v1.94.0 has no public tag
(`git tag -l 'v1.9[3-5]*'`, 2026-10-04); what its zip carried is quoted from the crew Studio's
records at commit `7567d1b81`.*

The **v1.94.0 zip carried `.tropo/studio-identity.md`, 1,197 bytes**, reading
`studio_id: b4e250caf19a`, `mint_prefix: b4e2`, `entity_name: tropo-os-v1.94.0`
(`f0155d640745:112-116` (crew)) — plus the two records that identity anchors,
`vault/files/b4e2bf548d91.md` (the vault-entity) and `vault/files/b4e2150ee638.md` (the studio
inbox). Two independently genesised studios were observed carrying the identical value on
2026-09-05 (finding M4 of the same record).

The failure was already written down, in the code meant to prevent it.
`vault/tools/lib/package_state_exclusions.py:274` lists `.tropo/studio-identity.md` in
`STATE_FILES`; the exclusion's stated reason at `:358` is *"genesis identity — shipping ours makes
customer genesis a silent no-op."* That exclusion ran and held — the manifest in that box was
**not** the crew's. Build step 9b then ran the shipped index rebuilder *inside the
assembled box*, and the rebuilder's genesis gates test presence, not provenance: no manifest, mint
one. The guard that named the exact harm passed, and a different code path produced that harm a few
steps later. argus-a170 found it on 2026-09-05 during Mike's own walk of the built candidate, not
any automated instrument. Mike ruled the release versioned and unpublished and clustered the fixes
into v1.95 (`f015a38fd26c:39` (crew), the v1.94.0 retrospective: *"v1.94.0 is frozen and deferred,
not shipped"*).

Whether earlier boxes shipped the same file was left explicitly open (`f0155d640745:138-141`
(crew)). The public tags answer it: none of the 28, v1.73.0 to v1.102.0, carries a
`studio-identity.md` or either starter record (`git ls-tree -r --name-only <tag>` on each,
2026-10-04). Both minting legs postdate v1.93.0's ship on 2026-08-27 (`CHANGELOG.md:505`): the
starter-pair leg `_mint_genesis_pair` landed 2026-08-28 (crew commit `9c2816e0c`) and the rebuild's
call to `mint_studio_identity` on 2026-09-02 (`a7a32e033`). M4 is a v1.94-cycle regression, not a
long-standing hole. This is a measurement, not a ruling.

### What genesis mints, and where it runs

Genesis is `tropo-rebuild-index.py --apply` on a Studio that has no manifest. Four legs behind three
idempotence gates — the manifest gates on its own presence (`tropo-rebuild-index.py:8082`), the
anchor and the inbox mint together behind one vault-entity presence test (`:8103`), and the founder
principal is idempotent on presence — so a second boot mints nothing. Both rebuild gates carry a
third clause, `not no_genesis`, which is the flag the build passes (`--no-genesis`,
`tropo-build-release.py:2509`, in `step_9b_regenerate_tropo_nav`):

| Leg | Artifact | Minted by |
|---|---|---|
| Identity | `.tropo/studio-identity.md` — random 4-hex prefix, `studio_id`, `entity_name` defaulted silently to the folder name | the rebuild |
| Anchor | the vault-entity record | the rebuild |
| Inbox | the studio inbox project | the rebuild |
| Founder | a `type: principal`, `principal_class: human` record | `tropo-mint-id.py --founder`, in Po's conversation |

Since v1.97.0 the manifest leg also re-rolls a pre-composite prefix in place, `studio_id`
unchanged (`reissue_legacy_mint_prefix`, `tropo-mint-id.py:443`).

One honest gap sits at the top of that table. The composite dev-spec `3d430852:13` (crew), read at
commit `7567d1b81`, states the rule — *"Issuance is REQUIRED: mint_prefix comes from the org
registry (later the MCP mint service), never rolled randomly"* — and ADR-067 (`1b08a89c` (crew))
carries it in its description while its body still reads "flat-random" and "No prefixes." The code
rolls them: `secrets.token_hex(gp.COMPOSITE_PREFIX_HEX_LEN // 2)`, four hex, `tropo-mint-id.py:315`
in `_generate_mint_prefix`. Mike authorized that relaxation on 2026-08-31 and named the swap point
(`5854773a:13` (crew), verbatim: *"In the future, we will swap that call to call an MCP service"*);
the MCP issuance service does not exist, and no tool in `vault/tools/` issues a `mint_prefix` — the
four `*regist*` tools there do other work (`ls vault/tools/ | grep -i regist`, 2026-10-04).
Uniqueness is probabilistic, and every manifest says so: `hq_registered: false`.

### The seal, and the boot check

**At the seal.** The registered gate `build-no-studio-identity` (refusal class
`shipped-studio-identity`, `tropo-release-preflight.py:1128`) reaches the live guard
`studio_identity_problems` (`vault/tools/lib/build_guards.py:130`) through the dispatcher
`_build_no_studio_identity` at `:1245`; it refuses any build whose box carries a manifest or an
indexed vault-entity record, from inside `step_10_9_candidate_gates`
(`tropo-build-release.py:4054`). `assert_no_studio_identity` (`:3888`) is a test-only wrapper the
build is forbidden to call directly (`test_release_guard_registry.py:155-157`, the
`DIRECT_CALL_FORBIDDEN` tuple). The guard carries a negative control on each arm: plant a
manifest and a bare vault-entity row, prove the refusal names each offender, then remove both and
prove the pass (`test_v195_spine_a.py:382`). The box at v1.102.0 carries no `studio-identity.md`
and no vault-entity record (`find . -name studio-identity.md`;
`grep -l '^subtype: vault-entity' vault/files/*.md`; both empty, 2026-10-04).

**At every boot.** `tropo-studio-status.py --as <slug> --no-emit` prints a `studio identity`
section from `section_identity()` (`:691`): `[OK] studio identity: present and valid` when the
manifest reads well-formed, a `[WARN]` naming the genesis command when it is absent or malformed.
Both boot paths run it as a numbered step — step 4 of the concierge's opening sequence
(`.tropo/concierge/activate.md:115`) and **Step 0.0d** in the activation playbook
(`vault/playbooks/99341618.md:351`) — and both read it the same way: an explicit `[OK]` means
genesised, and silence is an unavailable check, never success. On a `[WARN]` an executive halts and
routes to Po, who mints identity where an executive must not; Po reruns genesis, with consent. The step dates
from v1.95: the design walk assumed every boot already ran the script, and neither path
did (`99341618.md:363-367`).

Through v1.95.0 success was silence, and on a fresh box — no `vault/studio-ops/` folder, which is
every box at arrival — the only line printed was an unrelated `[WARN]` that studio-ops is not
initialised, so a literal reader would halt a healthy Studio (Darin's v1.95.0 field
report, `f015ab052267:327-341` (crew), at commit `7567d1b81`). The `[OK]` line shipped in
v1.96.0 (crew commit `83f2c95dc`, 2026-09-08); the studio-ops `[WARN]` still follows it on a fresh
box, exit 0 (`main()`, `:1172-1189`).

### The arrival beat

Po, the concierge, runs the sequence conversationally. Since v1.97.0 its order is written in one
place, the nine numbered steps of *The First Five Minutes* (`activate.md:106`), and its first rule
is **consent before the first act.** On a fresh box Po says one greeting line and asks whether to
set the folder up; before the yes she writes at most a boot-read receipt and mints and fetches nothing
(step 2, `:113`). Then she runs genesis herself (step 3): the rebuild, then
`tropo-genesis-companions.py --studio . --po` for her own party identity, halting on a nonzero
exit, then the identity check and the update fetch.

Step 6 is the identity beat, the first thing Po asks after setup: the owner's name, which mints
their founder principal through the governed birth door — `mint_founder_principal`
(`tropo-mint-id.py:1796`) calls `mint_file("principal", ...)` at `:1831` — then the studio's name,
written into the manifest by `tropo-mint-id.py --set-entity-name`. That door required a Mike-ruled
lock-break on [the principal capsule](../../vault/capsules/tropo-principal.capsule.md) (v1.0 →
v1.1, 2026-09-05: `mint_mode: disabled` → `human`). The founder's uid carries this Studio's own
prefix.

Both orderings come from founder tests. v1.95.0 ran genesis before the greeting and deferred the
names until after a first useful act; on Mike's 2026-09-09 dry run the pause never came and the
Studio was never named (`activate.md:238`), so v1.96.0 put identity first. On his third round that
day the harness model refused to boot Po from a bare "hi", reading a persona that writes, mints and
fetches unasked as an injection attempt (`f015c99e93b7` (crew), at commit `7567d1b81`); v1.97.0
added the consent step.

Step 7: Po introduces **Darin** (Strategist and COO) and **Cal** (Architect and Builder) by name,
Darin first, and offers to commission one, both, or an agent from scratch. The offer and a decline
are bus records, not prose — `tropo.concierge.companion_offer_made` and
`tropo.concierge.companion_offer_declined`; an acceptance has no third type, because the companion's
own `tropo.agent.activated` birth is the acceptance record (`activate.md:280`). Accepting runs
`tropo-genesis-companions.py --studio . --accept cal|darin|cal,darin`, which materializes the
companion from a shipped template, mints its identity locally, and refuses without a manifest or a
founder principal (`tropo-genesis-companions.py:727`, `:771`). Nothing about a companion's identity ships in the box — the
same rule, one level down.

### Proven by the founder, and what is not proven

The arrival beat has run end to end for one human being, four times, on two releases (records in
the crew Studio at commit `7567d1b81`). On 2026-09-06 Mike walked a fresh extraction of
v1.95.0 candidate #3 (`97c2aa1d4e48…`, the bytes that shipped). Po greeted, ran the identity beat
when asked, named the Studio `maz-studio-tester-01`, minted the founder principal, and fired the
companion offer; Mike accepted Darin, who booted as D2 and wrote his own report inside that Studio.
Verdict PASS, Mike's word
(`vault/pipeline-runs/release-pipeline-f015af4a6a0a-2026-09-05/external-test-result.md` (crew)). On
2026-09-09 he walked three v1.96.0 candidates in fresh boxes and closed the release on the third,
`5b560c915c25…`, where the Studio was named and the founder minted identity-first
(`vault/pipeline-runs/release-pipeline-f0159c8504a2-2026-09-08/external-test-result.md` (crew)).
That is the whole human proof set: **four walks, by the founder, who is not an independent
verifier.**

Three things are unproven, or working and not right:

- **No human has walked the consent step on record.** Three scripted cold sessions, author-run and
  headless, exercised it on 2026-09-13: two said yes, one said no, and none minted or fetched
  before the answer (`f015c99e93b7` (crew)). The external-test instrument
  reads `skipped` on the v1.97.0 and v1.98.0 release runs and appears in none of the four later ones
  (`grep '"instrument": "external-test"' vault/pipeline-runs/release-pipeline-f015*/run.jsonl`),
  and the box itself says no stranger walk of it is scheduled (`KNOWN-LIMITATIONS.md:71`).
- **No human has taken the first-boot orientation walk on record.** It is a
  14,109-byte playbook (`vault/playbooks/po-first-boot-orientation-f015f6f98b9b.md`; `wc -c`,
  2026-10-04), offered at step 8 until one flag file exists. Po skipped the step on the v1.95.0
  walk (`activate.md:98`); on the first v1.96.0 round she offered it, Mike asked for something
  else, and she recorded a decline. Since v1.96.0 a second reader, Step 5.1.6b of the
  activation playbook (`99341618.md:823`), folds one offer line into any agent's startup signal,
  once per install; it fired for Darin in the second round
  (`vault/pipeline-runs/release-pipeline-f0159c8504a2-2026-09-08/artifacts/` (crew)).
- **Po never claims her own genesis placeholder.** Companion genesis writes each agent a `born`
  line as a mint-time placeholder. Through v1.95.0 the first real session's `born` counted past
  it, so Darin booted as D2 with D1 permanently unretired (`f015ab052267:310-316` (crew)). Since
  v1.96.0 `cmd_born` claims a lone unretired `studio-genesis` birth and keeps its
  generation (`tropo-lineage.py:422`); Darin's lineage from the third v1.96.0 round reads `D1`
  twice. Po boots without running `born`, so a roster built from lineage files shows her model as
  placeholder text (`KNOWN-LIMITATIONS.md:114`).

**Diagram:** [`17-genesis-arrival.svg`](svg/17-genesis-arrival.svg) — Identity minted in the box (v1.94.0, held) against first-boot genesis; the nine arrival steps; what is proven, unproven, and not right.

---

## 15. Federation

Federation answers one question: how does governed work move between two Studios without either
owner losing control of what they keep private? Four mechanisms answer it, in three states: one in
production, one rehearsed and cured after it failed, two never given live input.

### The chain

**Identity is first.** ADR-067 (`1b08a89c` (crew), ratified 2026-08-29, shape-amended 2026-08-30)
rules that uniqueness comes from entropy, not structure. Every new governed file and agent
identifier is 12 flat hex: a 4-hex `mint_prefix` the Studio draws for itself once at genesis
(`_generate_mint_prefix`, `vault/tools/tropo-mint-id.py:297`; the ADR calls it issued, and no
issuer exists), concatenated with 8 random local hex. The box ships no identity: the first applied
index rebuild on the customer's machine writes `.tropo/studio-identity.md` (`rebuild_index`,
`vault/tools/tropo-rebuild-index.py:8082`), and every mint reads the prefix from there rather
than inventing it at the mint site. Legacy 8-hex
identifiers stay first-class forever; there is no migration. The crew Studio at commit `7567d1b81`
holds 1,190 composites under its prefix, `f015`, and 25 of the box's 258 records in `vault/files/`
carry it (`grep -h '^uid:' vault/files/*.md | awk '{print $2}' | tr -d "'\"" | grep -cE
'^f015[0-9a-f]{8}$'`, 2026-10-04; 21 of the 25 are single-quoted, so the `tr` step is required). The ADR quantifies its
own residual collision risk and names an MCP mint registrar as the cure. `ls vault/tools | grep -i
registrar` returns nothing (2026-10-04). The registrar is PROPOSED.

**Then the join ceremony.** `vault/tools/tropo-join-teammate.py` (475 lines, `wc -l`, 2026-10-04)
turns a colleague into a principal whose work can leave the building. The governed-groups layer has
no mutate, grant or revoke operation, so a join is a succession: it creates a **new immutable group
generation** superseding the current one. A non-owner operator prepares the three-leg bundle — the
colleague's principal record, the successor generation, and a `residency` field — and the owner
contributes one gesture, an Ed25519 signature over all three. The signature *is* the authorization.
All three legs land or none: a partial join produces a principal the boundary cannot classify.
Spec: `bb3911f5` (crew); the shipped ceremony is
[the join-a-teammate playbook](../../vault/playbooks/f0153a7639a2.md).

**Then the index rebuild reads what the join wrote; the covenant publisher does not.** Scope used
to follow geography:
any record under `vault/files/` with no explicit scope was vendor-private by path alone. Measured 2026-08-30
(the crew-souls path-default finding, `38f706de` (crew)): the sibling path rule put
five crew agent records, roughly 184KB including their soul letters, into every customer box,
because a migration moved those files across a path boundary.
`resolve_effective_scope` (`vault/tools/lib/gardener.py:182-232`) runs four checks in strict
precedence: explicit frontmatter wins in both directions; a genesis-minted record
(`created_by: genesis-bootstrap`) stays deliberately unscoped so the path rule cannot claim a
customer's own identity records as vendor content; then authorship residency; then the path rule,
byte-identical to before. Resolution is by identifier, never by display name. The leg only widens. Only the rebuild passes
the principal registry (`load_principal_registry`, `gardener.py:734`);
`vault/tools/tropo-publish.py:342` gates on raw frontmatter through `is_public_scope`, and
`derive_segment` (`segment.py:163`) passes none.

**Then the merge seam.** Git's default line merge corrupts governed frontmatter on a conflict.
`vault/tools/federation/tropo_merge.py` is a field-aware driver.
`vault/tools/lib/governance_gate.py` (445 lines) is the pre-commit gate that refuses invalid
governed content *by name*, detects the delete/change race that git resolves natively before any
custom driver can be reached, and — the part that matters most — can report a clone that has not
installed it (`assert_hook_installed`, `:131`; `unconfigured_driver_warning`, `:225`). The
merge-seam wiring spec (`266edea6` (crew)) frames its own row:
everything in it was built, tested, green and unreachable, and being green is not being wired.

### The sovereignty covenant and the segmented vault

Under all four sits the publish model shipped at v1.84.1 — the path by which a mounted team vault
reaches a shared remote. Nothing in the crew Studio at commit `7567d1b81` has exercised it. A vault
is a governed node with a
manifest declaring membership, audience, remote and publish policy; a Studio mounts vaults and
never absorbs them. **Segments derive; they are never authored** — a hand-edited `segment:` value
is recomputed on every index rebuild, so default-deny falls out for free. Membership edges are
legal only toward an equal-or-wider audience.

The covenant itself — no private byte crosses the wire, in either direction — rests on a git fact:
a push carries a ref and its whole history, not a file list, so filter-then-push leaks.
`vault/tools/tropo-publish.py` (705 lines, `wc -l`, 2026-10-04) instead builds a fresh commit from
exactly the passing files, the first publish an orphan root and each later one parented only on
the prior public-only tip, **re-validates the committed tree** by walking every commit reachable
from the new one rather than the tip (`run_publish`, `:597-611`), and only then pushes that single
ref (`:617`). It enumerates the
filesystem rather than git's tracked list, re-checks symlink, file mode and link count on the open
descriptor at read time (`read_file_atomically`, `:231-251`), and refuses a submodule or a second
worktree before it builds anything (`run_publish`, `:516-522`). The pull side re-runs every
check; enforcement is entirely client-side and a server hook is never trusted. Three disclosed
ceilings still hold: revocation is forward-only; on a platform-hosted remote, *that* a publish
occurred is visible even when content and history are not; and segment derivation is structural,
not cryptographic.

### Built, and what that does not yet mean

Every measurement below was taken on 2026-10-04 by the command named, in the box at tag `v1.102.0`
and, where the row says so, in the crew Studio at commit `7567d1b81`.

| Link in the chain | State | Evidence |
|---|---|---|
| Composite identity | **BUILT, in daily use** | 1,190 composite identifiers in the crew Studio's `vault/files/`; 25 ship in the box |
| Join ceremony | **BUILT, rehearsed, never run on a real colleague** | the box ships no group authority; in the crew Studio the join's own `.tropo-studio/group-authority/principals.jsonl` does not exist, and the installed, signed group authority at generation 2 (9 principals, 3 groups) was written by group-authority tooling, never by a join |
| Residency-gated publish | **BUILT, wired, and inert** | with no principal directory in either tree, `load_principal_registry()` returns `None`; 0 records carry `team-reference` |
| Merge seam | **BUILT, declared, configured by nothing shipped** | `.gitattributes:44` declares `merge=tropo`; `install_merge_driver` has no caller outside the test suite |
| Governance gate | **BUILT, installed and consulted by nothing shipped** | `install_hook`, `assert_hook_installed` and `unconfigured_driver_warning`: the same |
| Team-vault mount | **BUILT, zero production mounts** | `find . -iname 'compose.lock*'` → none, box and crew Studio |
| Mint registrar | **PROPOSED** | no tool exists |

The seam has two halves and the box wires one. `.gitattributes:44` declares `vault/files/*.md
filter=navblockstrip merge=tropo`; the driver command belongs in each clone's uncommitted git
config and the gate in its `.git/hooks`. `install_merge_driver` (`governance_gate.py:170`) and
`install_hook` (`:122`) write them, and no shipped tool calls either, or either detector:
`grep -rlE 'install_merge_driver|install_hook|assert_hook_installed|unconfigured_driver_warning'
--include='*.py' . | grep -v '/tests/'` returns the module alone. A Studio made from the box
therefore falls back to git's default line merge on a governed conflict and says nothing, unless
its owner runs the command at `vault/tools/federation/README.md:36` by hand. An
unwired gate that reports nothing is
indistinguishable from a working one, which is why the detector was the deliverable; it has no
caller.

The shipped ceiling ([`KNOWN-LIMITATIONS.md`](../../KNOWN-LIMITATIONS.md), item 1) reads
federation as **"shipped between two, proven in rehearsal, not walked end to end by a
stranger,"** and declines to claim a join walked in a shipped box with nobody from Tropo present.
The same item calls the merge seam "wired live", which holds for the committed half only. The walk
has not run: the crew Studio holds no join-walk record
(`find . -iname '*join-walk-record*'` → none), and the join-and-mount brief (`af463757` (crew)),
**reopened 2026-09-07** by
vela-v79's record-scope walk, reads `status: design` — the deliverables landed, and the cold-read
walk was staged and never executed.

The rehearsal that did run failed, which is what makes it useful evidence. At 2026-09-04 01:00Z
argus-a168 rehearsed the join walk end to end against a scratch Studio built from
`git archive HEAD` and found the two ceremonies could not compose: the journal claimed three legs
and `apply` performed one governed write. The group-generation leg landed nowhere, so Ceremony 2's
mount — which consults the pinned authority projection the join never touched — refused
`GROUP_NOT_FOUND` (the join-ceremony defect record, `f015bac58b28` (crew)). Three
commits over the next eleven hours cured it: the missing write, all-or-none made real across two
governed files rather than true-by-having-one-leg, and a ruling on where the draft lives.

**A Studio born before the composite flip could not upgrade without a hand edit until v1.97.0.**
On 2026-09-13
vela-v82, upgrading the founder's MindBridge Studio from v1.90.0 to v1.96.0, met the designed
refusal: its `mint_prefix`, `fe2a8`, was five characters, and the refusal named a cure — re-issue
per the identity spec — that no tool performed (`f015a9264ebf` (crew)). v1.97.0 built it:
`reissue_legacy_mint_prefix` (`vault/tools/tropo-mint-id.py:443`) draws a 4-hex prefix from the
genesis generator, keeps `studio_id` and every existing identifier, runs inside every applied
index rebuild (`tropo-rebuild-index.py:8092`), and is the cure the refusal names
(`--reissue-legacy-prefix`, `tropo-mint-id.py:670-677`). Copying a Studio duplicates its identity,
and nothing detects it: the mint tool declares cross-Studio collision checking out of scope
(`:99-101`).

### The L2 cockpit

`tropo-app/` (crew) is a Next.js 16 application bound by the location contract
(`docs/tropo-studio-map.md:122`): **a window onto Tropo Work, never the store.** The box does not
carry it; the crew Studio at commit `7567d1b81` does. It reads the same
markdown files every agent reads and writes back through governed routes; the files stay the
record, and a Studio with no cockpit loses no governance.

The boundary has a live seam. On 2026-09-07 the founder could not open the v1.96 design brief: the
cockpit searched for `vault/files/f0155c4aa2c7.md` while the file on disk carried the readable
`<slug>-<uid>.md` name. The cockpit owns a shape authority for
this, `tropo-app/lib/governed-path.ts` (crew), and **23 call sites across 19 files build
`${uid}.md` directly** — 20 of those call sites, in 18 files, sit outside `governed-path.ts`, which
holds the other 3 (`grep -rn '\${uid}\.md' tropo-app/lib tropo-app/app tropo-app/scripts`).
683 of the 6,358 `.md` files in the crew Studio's `vault/files/` carry the readable name
(`ls vault/files | grep -cE '^.+-[0-9a-f]{12}\.md$'` → 683), and 25 of the box's 258. The founder
ruled on 2026-09-14 that readable names are to be finished, not retired; the task that records it
reads `status: new` (`f01566e2bc2a` (crew)).

### The public site and the private repo

Three repositories, and the distinction matters to anyone evaluating what is public. Development
happens in the crew's private `mike-tropo/argo-os`. The release box publishes to the public
`github.com/tropo-ai/tropo` (`CANONICAL_GH_REPOSITORY`, `tropo-publish-release.py:145`). The
website and cockpit live in
`github.com/tropo-ai/tropo-app`, which is **private** and receives versioned releases only — a
publish target, not a source of truth (`tropo-app/CLAUDE.md:169` (crew), at commit `7567d1b81`).

Cross-repository publication cannot be atomic, so the site is its own problem
(`vault/tools/lib/release_site.py`): a pinned target identity, a bounded diff, a sanitized journal,
and an observed endpoint at `https://tropo-ai.com/api/os-release`. When the endpoint cannot be
observed the release stays open at `release-live-site-pending` rather than reporting complete with
a stale badge, and the module does not claim a causal link between the pushed commit and the bytes
served. v1.102.0 completed that path: `publish_state: live`, `published_at: 2026-09-30T15:53:27Z`
(the v1.102.0 release record, `f015f5007e1b` (crew)). The marketing site is a route
group inside the same application as the private surfaces, so a privacy regression suite
(`tropo-app/scripts/check-privacy.ts` (crew)) scans public routes for private data in HTML, RSC
payloads, prefetch and head metadata.

**Diagram:** [`09-federation-sovereignty.svg`](svg/09-federation-sovereignty.svg) — Two Studios, one team vault: segment model, mount gate, publish covenant, proof record; plus identity, join, residency and merge seam by state.

---

## 16. Release engineering — construction, authorization, fire

A Tropo release is a zip file and a set of remote objects: a GitHub tag, a release asset, and a
mirrored package in the distribution bucket. Building it is the cheap half. The expensive half is
proving that the thing about to go public was built from a known tree, checked by instruments that
actually ran, and published on one human decision. It is the most
defect-dense area of this system: every "one fact, two readers" disagreement in the Studio surfaces
here at once.

### The path — one commit in, one folder out, one decision

**A release is a commit.** A release plan names it as `release_commit`, a full 40-hex sha, and one
program builds from that commit out of the git object store. It reads two fields of the plan
(`resolve_plan`, `vault/tools/tropo-release-folder.py:138`) and never a working tree, the Studio's
index, a run journal or the event bus. It never chooses a version: it checks that the commit already
carries it (`check_version_is_stamped`, `:369`) and stamps that one into the box's derived files. The procedure a human reads is
[`RELEASING.md`](../../RELEASING.md).

| Stage | Command | What it leaves |
|---|---|---|
| BUILD | `tropo-release-folder.py --plan <uid>` | a folder holding the zip, `packing-list.jsonl` and `release-proof.json`; a failed check writes `release-stop.json` instead of a proof |
| VERIFY | `tropo-release-folder.py --verify <folder>` | the proof's commit re-exported and every check re-run on the zip; a verdict that differs from the proof refuses |
| STAGE | `tropo-publish-release.py stage --version X.Y.Z` | a local commit and tag in the publish clone, push URL disabled; nothing public |
| PROMOTE | `tropo-publish-release.py promote --version X.Y.Z` | the pre-outward-fire gates, run once, then FIRE |
| FIRE | `tropo-publish-release.py fire --version X.Y.Z` | one typed confirmation, then the push, the GitHub Release and the bucket upload; `publish_state: live` only after the remote is verified |

Every check the proof records runs on a second copy, unzipped from the bytes that ship
(`run_checks`, `:1183`). The proof carries three digests and promises one: `content_sha256`, one
commit yielding one packing list. `zip_sha256` is recorded, not promised, because another zlib build
may deflate the same members to different bytes (`RELEASING.md:57-69`). The publisher refuses a
proof whose zip digest is not the zip on disk, or that carries a `could-not-run` verdict
(`_require_proof`, `vault/tools/tropo-publish-release.py:269`).

This path replaced an eight-stage sequence declared as data (`MACRO_SEQUENCE`, once in
`vault/tools/lib/release_bindings.py`) and a runner that walked the release profile. Both were
deleted on 2026-09-20 under dev-spec `f015578a82ba` (crew), read in the crew Studio at commit
`7567d1b81`; neither is in the tools of any box from v1.100.0 on, and the folder program first
shipped in v1.99.0.

The path is PROVEN: in the crew Studio five release records carry a `release_proof` block, v1.99.0
through v1.102.0 (`grep -l '^release_proof:' vault/files/*.md | wc -l`, 2026-10-04), and the
v1.102.0 record `f015f5007e1b` (crew) holds a proof of 21 checks, 20 `pass` and one `blind`. The
program's own frontmatter reads `status: draft` (`tropo-release-folder.py:7`). One instrument beside
the proof is BUILT and has not run for a published release. After the proof is written, the build
runs the full test suite once in a fresh clone and leaves `suite-evidence.json`; `fire` shows the
result above its prompt and asks for a reason when it is not clean, and it is not a gate
(`RELEASING.md:39`, `:93`). In the crew Studio the two records published since that capture
shipped, v1.101.0 and v1.102.0, both carry `suite_state: SKIPPED`.

**Authorization is one typed yes.** `fire` refuses when stdin is not a terminal, defaults to No,
and journals a yes as `operator_confirmed` with the version, the zip digest and the time
(`_confirm_tty`, `tropo-publish-release.py:907`; `_record_operator_confirmed`, `:1976`).
`RELEASING.md:95`: *"There is no separate upstream signoff."* Through v1.98.0 the publisher also
called `require_release_authorization` with `require_human_signoff=True`, which demanded an accepted
signoff from an independent registered principal; those calls left in v1.99.0. The function ships
(`.tropo/scripts/lib/release_authorization.py:698`) with `_has_human_signoff` (`:430`), outside the tests only the module's own `verify` command (`:981`) passes the flag, and the docstring of `attested_build_authorization` (`:788`) calls `require_release_authorization(require_human_signoff=True)` "the sole path to a public push" (`:812-814`). Its two callers in other modules (`vault/tools/lib/build_guards.py:590`,
`release_gate_inputs.py:386`) verify the pipeline activation key, and neither is on the folder path;
the v1.102.0 run folder in the crew Studio holds no `release-authorization.json`. Cryptographic
authorization does not exist here: the publisher's docstring says the receipt has no signing key or
signature (`tropo-publish-release.py:76-78`), and its `fired_by` field is the `USER` environment
variable (`:1370`). The gate establishes that a terminal answered `y` on a machine holding the
GitHub and Supabase credentials. It does not establish who.

### The release profile — locked, and no longer walked

Exactly one release profile exists (`grep -l "^type: release-profile" vault/files/*.md` →
`vault/files/6bf18510.md`): product `tropo`, twelve steps in three slots, 7 tool / 5 playbook. Its
type capsule `654f3a90` is `status: locked`, locked by Mike 2026-08-26
(`vault/capsules/tropo-release-profile.capsule.md:13-15`).

Nothing walks it. In the crew Studio at commit `7567d1b81`, history shows its runner,
`tropo-release-run.py`, deleted on 2026-09-20 at 1,519 lines (`763428f59`). In the box, the
profile's loader, `vault/tools/lib/release_profile.py`, is imported only by tests
(`grep -rl release_profile --include='*.py' .`, 2026-10-04). Three of the seven tool entries name
tools that do not exist: `tropo-release-validation-gate.py` twice and
`tropo-freeze-release-candidate.py`. `release_bindings.py` records those three leaves in
`RETIRED_EXECUTORS` (`:98`), so the absence is a decision on record; the locked profile was not
amended to match.

In the crew Studio, the pipeline run for v1.102.0
(`vault/pipeline-runs/release-pipeline-f015242f18a5-2026-09-30/` (crew)) declared all twelve steps
and closed `run_status: complete` with nine at `declared`, the build step `8654900a` among them, one
skipped and two verified (`run.state.json`). The run is opened at plan lock and closed by the
publisher after the live check (`_post_publish_close`,
`vault/tools/tropo-publish-release.py:1533`); its journal carries no row from the build, the
verification or the stage.

The profile's own comments (`vault/files/6bf18510.md:35-84`) state an unfixed structural gap: step
order is authored in the profile *and* declared in each step's `depends_on_steps`, and the two can
disagree with nothing checking. Both instances were found 2026-08-27 and hand-patched the same day
under lock-break authorization; the second comment says the first fix corrected the edge that bit
them, not the class. The validator was scoped as a v1.94 item and never built —
`tropo-validate.py` walks those edges for cycles only (`check_step_depends_on_acyclic`,
`:4158-4225`).

### One guard registry, two run points

The compiler loop was the v1.95 headline. Before it, `tropo-build-release.py` called its guards
directly, in sequence: a build stopped at the first failure and the operator learned one problem per
attempt. v1.94 cost eight build attempts and six redeclarations of the build step `8654900a` before
its first candidate sealed, as dev-spec `f015997f8d8e` (crew) records in the crew Studio at commit
`7567d1b81`. Mike, 2026-09-05: *"I debugged my C code by compiling it. I let the
compiler find errors that I should have caught."*

The cure added no mechanism. `release_gates.GateRegistry` had existed since v1.89; the build's
guards were never registered in it. That dev-spec, v1.95 Spine B, registered them and gave the build
two run points:

- **Run point one, `lock-static`** — every tree-checkable guard, run against the source tree. All
  failures report together, each naming in one line the harm it prevents. The folder program does
  not run this phase. It runs at plan lock (`tropo-lock-release-plan.py:
  _refuse_on_unmet_preconditions`, `:775`), which refuses on a refused gate, proceeds with a warning
  when the phase cannot be evaluated, and writes no evidence row. The older build entry also runs it
  (`tropo-build-release.py: step_0_4_lock_static_gates`, `:3996`); `RELEASING.md` does not use that
  entry.
- **Run point two, `candidate`** — every guard that is only visible in the assembled box. The
  folder program runs it on the unzipped copy of the sealed zip (`check_candidate_gates`,
  `tropo-release-folder.py:1109`), and each outcome is a row in the proof. A verdict of
  `skipped-inputs-absent` counts as a refusal here: the box is not sealed by silence.

Counted on 2026-10-04 by parsing the rosters in `vault/tools/tropo-release-preflight.py`, with
phases computed from `INPUT_FIRST_AVAILABLE` and no tool executed, `build_registry()` resolves
**11 lock-static gates and 13 candidate gates**; the publisher supplies verifiers for a further
**9 pre-outward-fire gates** (`PRE_OUTWARD_FIRE_ROSTER`). Each build guard's decision lives once, in
`vault/tools/lib/build_guards.py` (752 lines, `wc -l`, 2026-10-04), read by both the build's wrapper
and the preflight's verifier. An AST test refuses any direct call to a registered guard from the
build tool.

One candidate gate passes without reading anything. `build-box-registry-rows` returns no problem
when `subsystem-registry.jsonl` is absent (`box_registry_rows_problems`, `build_guards.py:425`), and
the v1.102.0 box carries no such file (`find . -name subsystem-registry.jsonl`, empty, 2026-10-04).
The v1.102.0 proof in the crew Studio records that gate `pass`, with a detail saying verification was
skipped.

v1.95.0 was the first release built through this loop. Before its first candidate, 101 dead
references in shipped playbooks were cured to zero without widening a skip list
(`CHANGELOG.md:370`).

### The box is the update image

Since v1.94 (dev-spec `4e9ce4cc` (crew), read in the crew Studio at commit `7567d1b81`), an update
is not a package format of its own: the update image is the release box minus the customer-identity
set, applied by lift-and-replace through
[the update walk](../../vault/playbooks/166c07db.md). The design came from a real apply that
destroyed a customer's own `STUDIO.md` edit. What ships is decided by the ship manifest (`91d951f4`
(crew), `status: done`): every path in the box carries exactly one effective verdict. The box stops
being everything-minus-a-list and becomes exactly-what-was-ruled.

The mechanism first reached customers in the v1.95.0 box, because v1.94 was built and never
published. It is PROVEN once, and not on a customer. Item 4 of
[`KNOWN-LIMITATIONS.md`](../../KNOWN-LIMITATIONS.md) (`:29-33`) records a
rehearsed upgrade on a fresh clone and one live studio, run by Tropo's founder, upgraded from v1.90
to v1.96; the crew task for that upgrade, `f015dcefa418` (crew), is `status: closed`. The same item
states that no outside customer's studio has been upgraded with it.

### The candidate lane — this studio's first CI

The candidate lane is the crew Studio's nightly, unattended build of the box, measured here at crew commit `7567d1b81`. It does not ship: the box carries the five tools the lane calls and no `.github/workflows/`. `.github/workflows/candidate.yml` (crew) landed 2026-09-07 (`3cfe12f01`) and builds a candidate box from HEAD at 07:00 UTC. It is the first CI over the Studio's own release machinery, not the repository's first: the vendored `tropo-app/` subtree has carried two workflows since 2026-07-18 (`f53604ed5`), and neither has ever touched the release path.

Mike authorized it against his own 2026-08-29 ban on autonomous fleet-ops loops, and the ruling
record (`f015e0581314` (crew)) draws the
line: his ban governs *agents deciding to go do work*; a scheduled build is *a machine doing one
fixed job and reporting the result*. It may not dispatch, repair, publish, or decide that a
candidate is shippable.

The workflow's 18 named steps (`grep -c '^      - name:'`, 2026-10-04) run the toolchain preflight and the `lock-static` gate phase, build and seal a candidate box (`tropo-build-candidate-box.py`), rebuild the last shipped release with zero changes (`tropo-release-folder.py --last-shipped`), run the candidate-phase gates on a scratch copy of the sealed box, record whether the candidate owes a three-agent rehearsal, and keep the box and its reports as 14-day artifacts. The rebuild and the box gates are report-only (`continue-on-error: true`, :213 and :316); any other step fails the run.

The box gates were wired in on 2026-09-08 (`7eda689f0`), once the candidate builder stopped omitting ten files the release box ships (`f0158df832b1` (crew)); until then they stayed out, because a permanently-red check does not get fixed, it gets ignored. The step is named "The twelve box gates" (:300), but thirteen gates evaluate at the candidate phase since v1.96.0 added `build-score-formula-doctrine` (the `BUILD_GUARD_ROSTER` rows declaring `extracted_tree`, `vault/tools/tropo-release-preflight.py:1104`). The zero-change rebuild compares nothing: it prints its digest under the words "NOT YET ACTIVE" (:258), although the release entry it waits for has existed since v1.99.0 shipped on 2026-09-18, and the task to turn the comparison on reads `status: new` (`f01509c1758a` (crew)).

The lane runs on its schedule: the first scheduled run fired 2026-09-08T11:53:25Z and passed (`boards/metis/v196-scope-board.md` (crew)). Its first red was its author's: a channel-verification step commented "Deliberately NEEDS NO CREDENTIALS" (`894f850df`) needed a key only the founder's machine carries, and was removed in `b72be4af8`, whose message reads *"THE AUTHOR'S ENVIRONMENT IS A KIND OF
MOCK… Same defect class this lane exists to catch, committed by the person building the lane."* From 2026-09-30 to 2026-10-03 it was red on four consecutive scheduled runs: `build-no-absolute-paths` refused a test file that had landed carrying a machine path, and no box was built on those nights. The cure landed 2026-10-03 and a hand-dispatched run passed every step; the task (`f015e0174d0a` (crew)) closed with the next scheduled run unobserved.

### Four defects, and what is left of them

Each was live in the tree on 2026-09-07. All four are cured where they bit; two leave a residue in the box. Records marked (crew) are read in the crew Studio at commit `7567d1b81`.

**1. The step-uid gate was 8-hex only.** Through v1.96.0, `.tropo/scripts/lib/release_authorization.py` refused any post-mint event whose step reference failed `^[0-9a-f]{8}$`, while new governed identifiers have been 12-hex composites since the 2026-08-31 width
flip: `vault/tools/lib/governed_path.py:106-107` reads `MINT_HEX_HISTORY = (8, 12)` and
`MINT_HEX_LEN = MINT_HEX_HISTORY[-1]`. Since v1.97.0 the gate asks `is_governed_uid_shape` (`_post_mint_event_allowed`, `:687`), which admits both widths. The residue is `vault/tools/lib/release_bindings.py:154`: a `StepRefusal` refuses to construct unless `len(step_uid) == 8`. It has not fired only
because the release pipeline's step uids are inherited from a definition that predates the flip
(`tropo-lock-release-plan.py:100`, `RELEASE_PIPELINE_UID = "634913c2"`). It is armed the moment that
definition is re-minted.

**2. Fire-authorization refused every already-published run.** The publisher mirrored the publication event into the run journal keyed `"type"`, the bus's CloudEvent shape, where every other producer keys `"event"`. The gate read `ev.get("event")` only, so the mirrored row fell through every allowlist and the gate raised *"possible tampering after the key was minted; refused."* Once a release published, its own run could never re-authorize. In `vault/pipeline-runs/release-pipeline-f015af4a6a0a-2026-09-05/run.jsonl` (crew), the v1.95.0 run, line 116 is the only row of 117 keyed `"type"`, and it is the publication event. The cure shipped in v1.96.0 (crew commit `60f44652c`, 2026-09-08): one shared reader, `run_journal_event_type` (`vault/tools/lib/journal_event.py:8`), falls back to `"type"` only where `"event"` is absent, and six modules import it, the gate (`:675`) among them. Since v1.99.0 the publisher neither writes the mirror nor calls the gate (`grep -c require_release_authorization vault/tools/tropo-publish-release.py`, 0): `fire-proof` replaced `fire-authorization` on the fire roster (`vault/tools/tropo-release-preflight.py:180`).

**3. The fire selected its artifact by filesystem mtime.** Through v1.95.0, `_latest_staged_version()` in `tropo-publish-release.py` sorted staged records by `st_mtime` and returned the newest. Nothing refused a stage belonging to a different release, because every downstream check read its facts out of the same selected record and they agreed by construction. Mike held the cure on 2026-09-07 and released the hold that evening, verbatim *"I choose
1"* (`f0154d94f0ea` (crew)). The function was deleted in v1.96.0 rather than repaired, inside the promotion-lane spec (`f015ee0c7ea5` (crew)): neither its name nor `st_mtime` occurs in the publisher (`grep -c`, 0), and `--version` is `required=True` on all nine subcommands. The artifact is bound by name: `_require_named_record` (`:2328`) refuses a staged record whose zip digest differs from the proof in the version's release folder. A release already published is not refused: `_refuse_if_published` (`:2341`), following [Mike's ruling of the same hour](../../.tropo-studio/memory/entries/f015cb737702.md), warns that the tag would be force-pushed and the live asset re-uploaded, and asks at a TTY, default NO.

**4. Skipped gates printed green at the outward edge.** In v1.95.0 `run_fire_preflight` tallied only `refused` and `errored` outcomes, so a gate that reported
`skipped-inputs-absent` — one that never ran — fell through to `PREFLIGHT GREEN — {n} gate(s)
passed; the fire cannot refuse on a precondition.` Since v1.96.0 it tallies skipped outcomes too (`tropo-publish-release.py:2800-2802`): an unexecuted gate or an empty roster prints `PREFLIGHT INCOMPLETE`, returns 3, and nothing is asked. The residue is the line underneath:
`release_gates.py:284` counts `VERDICT_SKIPPED` as `ok`. No release tool reads that property (`grep -n '\.ok\b'` over the seven files that name the registry: one docstring, two site-push results). The candidate phase refuses anything but a pass (`step_10_9_candidate_gates`, `tropo-build-release.py:4123`); the `lock-static` phase accepts a skip, in the build (`:4039`) and in the preflight CLI, which exits 0 after printing that checks which did not run have not passed.

### What has actually been proven

The distinction that matters is between the machine that was built and the machine that has run. Evidence not given as a box path is read in the crew Studio at commit `7567d1b81`.

| Capability | State | Evidence |
|---|---|---|
| Release folder built from a locked commit (`tropo-release-folder.py`) | **PROVEN; its own header reads `status: draft`** (`vault/tools/tropo-release-folder.py:7`) | the release records of v1.99.0 to v1.102.0, five releases, each carry a 21-check `release_proof`; v1.102.0's reads 20 pass, one `blind` |
| One guard registry, two run points | **PROVEN at both run points** | on the v1.95 run, run point one refused 5× of 143 rows (`preflight.jsonl` (crew)); run point two refused candidate #1 pre-seal on two gates |
| Ship manifest (DENY / SHADOW / SHIP-AS-IS) | **BUILT, armed on those five builds** | `gate:build-shadow-substitutions` reads pass in all five proofs; `KNOWN-LIMITATIONS.md:47-51` (item 7) |
| Box as update image | **PROVEN once, on a Studio the founder runs** | `KNOWN-LIMITATIONS.md:29-33` (item 4): v1.90 to v1.96, live; no outside customer's Studio yet |
| `promote` as one gesture | **PROVEN** | v1.100.1, v1.101.0 and v1.102.0 each record `terminal_confirmations: 1` |
| Scheduled candidate lane | **PROVEN on its schedule; red four nights to 2026-10-03** | first scheduled run 2026-09-08; `f015e0174d0a` (crew) |

v1.95.0 shipped public 2026-09-07T11:32:58Z, fired by Mike, with its ratchets missed and disclosed
rather than softened: 33h 22m against a ≤30-minute target, 28 founder hand gestures against ≤3, and
four fire pastes against 1, each stopped by a different defect in the Studio's own machinery. Six of
that release's seven defects were one family: a gate reading "a record exists" where it means "a
record says pass."

v1.102.0 went public 2026-09-30T15:53:27Z, ten seconds after its one confirmation and 11h 46m 52s after its run was created (`lock_to_live_seconds: 42412`, `vault/files/f015f5007e1b.md:399` (crew)). That confirmation records `suite_state: SKIPPED`; the record's Known Issues give the retained suite capture as incomplete, 39 red of 475 files.

v1.94.0 was built in full, closed on non-author verification across fourteen dev-specs, and never
published. Its governed record still reads `status: pre-ship` (`vault/files/f015fd0f0dee.md:8` (crew)) with
`publish_state: deferred-by-mike` (`:197`), while `CHANGELOG.md:324` says it "was closed deferred and
will never be used." Read the body, not the status field.

Smaller drift ships in the reader-facing surfaces. `CHANGELOG.md:322` heads v1.95.0 as `## [1.95.0] - 2026-09-06` while the governed record
itself gives `published_at: 2026-09-07T11:32:58Z` (`vault/files/f015f80f5bfc.md:69` (crew)), and `:414` still heads a `## [1.94.0] - 2026-09-04` section for the version that never published. The Studio's
own rule for shipped doc surfaces is one line, at `RELEASING.md:174`: *one
version, every surface.*

### The promotion lane

Mike ruled on 2026-09-07, verbatim **"1"**: v1.96 builds the promotion lane this cycle. What it
converted is the four fire pastes — shipping became promotion of a release already built and
already proven, rather than a founder-triggered construction that decides at the outward edge whether
construction succeeded.

**The lane is one subcommand, not a tool.** `ls vault/tools | grep -i promot` returns nothing. `promote` is one of nine subcommands on the publisher. `cmd_promote` (`tropo-publish-release.py:2827`, 13 lines) resolves the named record, finishes the close of a release that published without closing, warns on one already published, runs the fire preflight once, and enters the ordinary fire. The fire asks for one yes at a TTY, and for a typed reason when the folder's suite evidence is anything but complete with no new red (`_suite_reason_needed`, `:2023`). The preflight is nine gates (`PRE_OUTWARD_FIRE_ROSTER`, `vault/tools/tropo-release-preflight.py:166`); one, `fire-proof`, re-runs `tropo-release-folder.py --verify` on the folder. The publisher's whole input is a version, the release folder it names, and the `release-proof.json` inside; `--activation-uid` is refused by name (`main`, `:3475`).

The design-spec (`f015ee0c7ea5` (crew), read in the crew Studio at commit `7567d1b81`), locked by Mike 2026-09-07, closed `status: done` on 2026-09-09, the day v1.96.0 shipped with it. The deletion it made possible followed in v1.100.0 under dev-spec `f015578a82ba` (crew): six tools totalling 5,528 lines at v1.99.0 (`git show v1.99.0:vault/tools/<tool> | wc -l`) are absent from v1.100.0, `tropo-release-run.py`, `tropo-release.py` and `tropo-ship.py` among them. Of the five files that measured 3,513 lines on 2026-09-07, `release_authorization.py`, `release_saga.py` and `release_legs.py` remain in the box at 1,932 (`wc -l`).

`tropo-ship.py`, 180 lines at v1.96.0, was the candidate answer to what a fire needs to know. Mike's ruling of 2026-09-07 (`f015e0581314` (crew)) kept it in shadow with a termination condition: run both on the next release and publish both verdicts in full; agreement lifts the
shadow, disagreement is the finding and the existing machinery wins. From v1.96.0 to v1.98.0 `promote` ran it once beside the preflight. On 2026-09-17 Mike accepted its removal, verbatim *"Q2. yes to both"* (`f01509d2252a` (crew)): in v1.99.0 the folder's proof became the one judgment.

One further ruling in the candidate-lane record is a **lean, not a lock**: cold-walk disposition moves from Mike
to the release driver, with a floor — anything the driver would ship knowingly broken goes to Mike
by name, before the fire. His words were *"I lean 3."* v1.102.0 had no walk to dispose of: `KNOWN-LIMITATIONS.md:71-74` (item 11) says no end-to-end cold walk of the published box was planned. The external test signoff stays his
permanently, because its pipeline node carries `verification_class: false` (`vault/files/bc6b17ec.md:18`): a machine can confirm a
result file has the right shape and can never confirm its contents are honest.

**Diagram:** [`18-release-path.svg`](svg/18-release-path.svg) — The v1.102.0 release path end to end: plan, five stages, three gate run points, one typed yes, and four cured defects.

---

## 17. Governance and enforcement

Tropo governs itself with files, not with a server. Rules live in markdown at four levels, a small
number of tools read those rules at write time and at gate time, and where a rule cannot be decided
by a machine the design is to warn a person rather than block them.

### The four files, and precedence between them

The model is stated in [`.tropo/TROPO-CONTROL.md`](../../.tropo/TROPO-CONTROL.md) under
*What This Is* (`:20`). `AGENTS.md`
routes; `TROPO-CONTROL.md` carries the OS invariants; `STUDIO.md` carries one organization's
defaults and constraints; `CAPSULE.md` carries a folder's own rules. The box holds **10
`AGENTS.md` and 18 `CAPSULE.md`** (`find . -name <file> | wc -l` at the box root, 2026-10-04); the
crew Studio at commit `7567d1b81` holds 51 and 64.
Conflicts resolve by a written order (*The Override Contract*, `:75`): OS invariants beat everything, `STUDIO.md` **Constraints**
beat `CAPSULE.md`, `CAPSULE.md` beats `STUDIO.md` **Defaults**. Those two classes are literal
headings — `## Vault Defaults` at `STUDIO.md:49`, `## Vault Constraints` at `:79` — so whether a
rule is overridable is readable from the heading above it.

The decision of record underneath is ADR-044 (`bfcd1a5b` (crew),
`decided_by: mike-maziarz`, `decided_at: 2026-06-07`): *gradual structure on a language base*. The
box cites it (`vault/files/8dd772a0.md:174`) and does not ship it. Two
clauses bind hardest. **The cold-boot invariant is sacrosanct** — the validate-time gate may WARN on
a hand-written file but must never hard-reject it, so a stranger with a zip can always boot the
Studio (clause 5). And **schema evolution is a gated act** — a field added through a signed capsule
lock-break is evolution; the same value written silently by an agent is drift (clause 6).

### Enforcement at four loci — one of them a registry

Enforcement happens at four loci: write-time tools, the validate-time gate, continuous grooming
agents, and human review (`vault/files/1573867b.md:95-114` (crew), in the crew Studio at commit
`7567d1b81`). The
validate-time gate has the registry shape — a declared table more than one consumer reads,
rather than checks written inline, as do the release and build gates below. Write-time tools have no registry: of ADR-044's six verbs only
`archive` was built (`vault/tools/tropo-archive.py`). `vault/tools/tropo-close-task.py`, added in
v1.102.0, does read a declared table: it takes a task's closing move from the task capsule's
`lifecycle_machine` (`task_machine`, `:472`). Continuous
grooming's shipped janitor carries its ceilings in its class-def
(`agents/sa/sa.vault-janitor/sa.vault-janitor.md:73`). Human review is what the tables
deliberately do not try to decide.

**Capsules are the type schemas.** 69 capsules (`ls vault/capsules/*.capsule.md | wc -l`,
2026-10-04); **33 declare `enforced_enums`** (`grep -l '^enforced_enums:' vault/capsules/*.capsule.md | wc -l`). The validator reads permitted
values straight from the capsule, so most schema changes are a document edit, not a code change. A
minority of checks still carry schema literals in code, policed by
a Layer-3 meta-validator (v1.58; its docstring dates the ERROR ratchet v1.59, its code v1.60) that is built and polices nothing:
`run_layer_3` scans `.tropo/capsules` (`.tropo/scripts/lib/meta_validators.py:359`), which the box
lacks, so the validator prints `[INFO] No
onboarded capsules found — skipping Layer 3`. Enum coherence itself is checked and not clean — 38 fields checked, 4 coherence failures,
each a missing prose line in `tropo-list` or `tropo-release-profile`
(`check_enforced_enum_coherence`, `tropo-validate.py:8147`, run on the box's capsules).

**The gate is one file with a counted roster.** `vault/tools/tropo-validate.py` is 18,228 lines and
defines **122 check functions** (`grep -c '^def check_'`). A run ends on `Summary: N passed, N
failed, N warnings (enumerable: counts derived from printed finding lines)` (`:18201`): **it counts
printed finding lines, not checks**, and without `-v` long sections are capped. Since v1.101.0 a `Debt:` line follows (`_debt_line`, `:294`), sorting the failing lines by
section heading into durable, live, clock and crashed classes and comparing the durable total with
a recorded ceiling. The ceiling file, `vault/tools/tests/studio-validator-debt-baseline.json`,
describes the crew Studio: a `-v` run recorded 2026-09-26 found 288 durable failures in 17
classes and 307 in the clock class, the undispositioned-stale backlog. The file ships, and
`_debt_line` applies it to whichever Studio the validator sits in: a box run committed to the crew
Studio on 2026-09-26 printed `Debt: durable 0 in 0 classes (ceiling 288: down 288)`
(`boards/argus/v1101/first-use-012-proof/before-box.validate-0-baseline.txt:575` (crew)).

**The release gates compute their own schedule.** `vault/tools/lib/release_gates.py` (494 lines)
defines five ordered phases — `lock-static`, `candidate`, `pre-freeze`, `pre-outward-fire`,
`post-publication-reconcile` — and one table, `INPUT_FIRST_AVAILABLE`, saying when each input first
exists. **A gate declares only the inputs it reads; the registry computes the earliest phase where
all of them exist.** The module's docstring names the reason: if a gate could choose its own
boundary, the cheapest way to make a failing gate pass would be to move it to just after the act it
was meant to prevent. `vault/tools/tropo-release-preflight.py` (2,233 lines) registers **24 gates
unconditionally, 33 once the publisher hands in its outward verifiers** — 6 lock-static governance
rows, 17 build guards, 9 pre-outward-fire rows, plus `ship-python-floor` (counted by parsing the
three roster tuples in that file, 2026-10-04). Each row carries a `refusal_class`, so a caller
branches on the kind of failure without parsing prose, and a `harm`, a `result_meaning` and a
`cure`, none of which may be empty (`GateRegistry.register`, `release_gates.py:320`).

**The build guards are one definition with two readers.** `vault/tools/lib/build_guards.py` (752
lines) holds each check as a pure function returning the problems it found; the build tool and the
preflight both consume it. Seventeen guards, each naming its harm:
`build-no-studio-identity` stops every customer who unzips a box from beginning life as the same
Studio; `build-no-absolute-paths` stops the v1.90 near-miss where three maintainer scripts
hard-coded to one machine came one paste from public. Guards reading the source tree land at
`lock-static`, **before a build is attempted**; guards reading the assembled box land at
`candidate`. v1.94's build failed at its first guard on each of eight attempts
(`tropo-release-preflight.py:1094-1095`, above `BUILD_GUARD_ROSTER`); v1.95's first candidate reported all twelve box gates in one
pass, ten PASS and two REFUSED (`f015ba71c711` (crew), 2026-09-06
12:20Z). The registry's suite is 41 tests (`grep -c '^    def test_'
vault/tools/tests/test_release_guard_registry.py`), green in a crew sweep committed 2026-09-28
(`agents/talos/.tropo-capsule/workspace/t98/f0156dcd2699/seam/sweep-tip4/summary.txt:19` (crew)).
In the box it cannot pass: its fixtures read
`vault/templates/root-docs/mission-brief.template.md` (`test_release_guard_registry.py:53`), which
the box lacks.

### What a gate is allowed to assert

On 2026-09-01 Mike ruled the standard every gate here is judged by
([`f015eb797361`](../../.tropo-studio/memory/entries/f015eb797361.md), *"We built a compiler for a
language nobody writes."*): *"fail loudly, but allow for easy human override with a strong
lean towards fixing issues with the inputs into the machinery at the root cause."* A pipeline with a
check at every step is a type checker, and a type checker assumes its input has a schema — but the
inputs here are specs, criteria and briefs, prose with structure draped over it. Three rules follow.

1. A gate may only assert what is **mechanically decidable**. Shape, not truth. Everything else
   warns and routes to a person.
2. **Override must be easy AND logged.** An unlogged easy override becomes the default path and
   every gate turns decorative.
3. **The override log is the root-cause instrument.** The overrides that repeat name which input is
   chronically malformed.

It generalizes two earlier rulings: warn-safe-is-the-default
([`deb77758`](../../.tropo-studio/memory/entries/deb77758.md), 2026-08-09 — *"A refusal earns its
existence by naming the irreversible harm it prevents"*) and proportionality
([`e6c0fef2`](../../.tropo-studio/memory/entries/e6c0fef2.md), 2026-08-13). The build guards'
harm-per-row shape is `deb77758` written into a data structure.

The doctrine is load-bearing in shipped code, and it cuts both ways. At
`tropo-release-preflight.py:624-632` (`_lock_verify_commands_runnable`) it is cited to *loosen*
`lock-verify-commands-runnable`, whose path check "made this gate refuse two TRUE rows at the v1.95
ignition." At `:387-393`, above `_unittest_ids`, the same doctrine is cited to *keep* a refusal: an
unresolvable `python3 -m unittest` id is decidable, and the harm is a spec locked carrying a
criterion nobody can ever run.

The reflex it retires is "add a check to the gate." When 19 v1.94 acceptance criteria carried
malformed `command` fields, Mike's routing was *"route them to Argus as inputs to fix"*, and the
crew Studio's record at commit `7567d1b81`, `f015d9a78df9` (crew), states what it is not asking for:
a runnability check at lock.

### The override log is stated and not built

Clause 3 rests on an artifact that does not exist, and clause 2's logging half is built only
mechanism by mechanism. There is no override log. Method, 2026-10-04: no type matching
`override|waiv|exempt|disposition` is among the 33 in the event-type registry
(`vault/tools/lib/event_types.py:76`, `WORK_REFERENCE`) or the 35 on the crew Studio's bus at commit
`7567d1b81` (18,859 events; `vault/events/streams/*.jsonl` (crew), `vault/events/00-events.jsonl`
(crew)), and `grep -rli 'override[-_ ]log' .` finds only the doctrine's memory entries and this
review.

Three mechanisms sit near the hole without filling it. The **governed skip** logs its own
override: the pipeline runner writes `skip_request`, `skip_authorization` and `step_skipped` rows
into a run's `run.jsonl` (`vault/tools/9e7003b1.py:5415`, `action_skip_request`), read one run at a
time: nothing counts repeats across the 19 crew Studio runs that carry one
(`grep -rl '"event": "skip_authorization"' vault/pipeline-runs`). The **debt baselines** are three
frozen, shrink-only exemption sets of 22, 22 and 269 rows (`.tropo/*-debt-baseline.json`, captured
2026-08-24 and 2026-08-16): known signatures WARN, new or changed signatures ERROR, growth refuses.
Each names one `authority` and `captured_at`; no row records who, when or why. And on one record in the crew
Studio — the v1.95 cold-walk receipt `f0152fdb44ff` (crew) — an override is written as typed
frontmatter: `raw_walk_verdict: SHIP-BLOCKED`, `principal_disposition: accepted_with_exceptions`.
`principal_disposition` appears in **one file in the crew vault, is defined by no capsule, and is
read by no tool** (`grep -rl principal_disposition vault .tropo`, both trees). The right shape
exists once, by hand.

### Where the loci stand

| Locus | State (measured 2026-10-04; crew facts at commit `7567d1b81`) |
|---|---|
| Validate-time gate | **PROVEN** — a rebuild pre-step: on FAIL the rebuild completes, then exits 8 (`tropo-rebuild-vault.py:346`, B8); loaded by the release preflight; 122 check functions (`grep -c '^def check_' vault/tools/tropo-validate.py`); in the crew Studio's streams 7 of 1,402 runs report zero failures |
| Release/build gate registry | **BUILT** — 24 gates (`build_registry`, `tropo-release-preflight.py:1646`), 33 with the publisher's 9 fire verifiers; 5 phases, 3 carrying gates; the crew Studio's four `preflight.jsonl` journals (v1.95.0–v1.98.0) hold lock-static rows only |
| Capsules as schemas | **PROVEN** — 69 capsules, 33 declaring `enforced_enums:` (`grep -l '^enforced_enums:' vault/capsules/*.capsule.md`) |
| Write-time tools | **PART-BUILT.** `archive()` exists (`vault/tools/tropo-archive.py`); so does the mint chokepoint (`tropo-mint-id.py`, 2,105 lines). `set_stage`, `supersede`, `reparent`, `set_hub` and `create_entry` do not exist as entry-mutation tools — `reparent_out_of_inbox` (`tropo-disposition.py:252`) and `action_mark_superseded` (`9e7003b1.py:10016`) serve other roles, neither the tier-invariant seam ADR-044 names; ADR-044, `bfcd1a5b` (crew), still calls the locus "designed, not yet built" |
| `schema_strictness` per-type dial | **NAMED, NEVER BUILT.** Declared 2026-06-05 in ADR-044; `grep -rl schema_strictness .` finds only copies of this review in the box — **zero capsules, zero lines of code** |
| Continuous grooming | **BUILT, unevenly run** — 15 session-agent classes ship (`ls vault/session-agents/*.md`); the crew Studio's activation logs run from 231 entries (`sa.skeptic`) to 1 (`sa.user-error-walker`; `ls agents/sa/sa.*/activation-log`) |
| Human review (Self-Healing) | **RULED and live** — `.tropo/SELF-HEALING.md`; `check_self_healing_drift` (`tropo-validate.py:2044`) warns on governance edits no dev-pipeline activation names |
| Override log | **RULED, NOT BUILT** — no event type, no artifact |

Two gaps invite a spot-check. The OS invariant says *all* governed folders carry `AGENTS.md`; the
check enforcing it enumerates **five hardcoded directories** (`tropo-validate.py:420-426`,
`AGENTS_MD_REQUIRED_DIRS`). And the judgment-call pattern is fenced rather than trusted: the
terminal-state carve-out lets history degrade to WARN while live records stay ERROR
(`tropo-validate.py:11838`, `check_cross_vault_member_of`), with an anti-rot regression test that
fails if the carve-out widens to swallow live violations
(`vault/tools/tests/test_cross_vault_member_of_4275b01c.py:385`,
`test_terminal_carveout_live_foreign_primary_still_errors`).

The crew Studio's four `one-prompt-real-fire-scorecard.json` files, v1.95.0–v1.98.0, all
read `"verdict": "fail"`: the first two for a missing third principal input,
`release_fire_authorized`; the last two for two refusal classes unknown to the classifier. The
instrument then lost its writer: at v1.102.0 `build_scorecard` has no caller outside tests
(`grep -rn build_scorecard --include='*.py' .`), yet `scorecard` remains one of five
`REQUIRED_FACTS` (`vault/tools/lib/release_completion.py:60`).

### How a ruling becomes governance

The candidate-lane rulings in the crew Studio at commit `7567d1b81` (`f015e0581314` (crew),
2026-09-07) record three decisions one at a time, each with Mike's verbatim words,
because *"a ruling held in a session and written down later is a ruling that gets lost."* Ruling 1
grants a scheduled unattended build and enumerates what it does **not** permit — no dispatch, no
repair, no publication, no shippability decision — so a later reader can see whether a rule was
openly amended or quietly narrowed. Ruling 3 moves cold-walk disposition to the release driver and is
marked **"GRANTED (as a lean)"**, with the proposer's conflict on the face of the record: *"the
driver proposed this ruling and the driver is the one relieved of work by it."*

### The challenge to the ceremony — proposed, not adopted, tool since deleted

`vault/tools/tropo-ship.py` proposed that the release permission apparatus reduces to three facts
read from the run's own journal — the zip re-hashes to the recorded digest, the selected
instruments resolve on those bytes, and a human who did not drive the run said go. Nothing else
gated. It shipped in v1.96.0 and was deleted in v1.100.0 (2026-09-23) with five other release
tools, the orchestrator and the freeze it challenged among them (dev-spec `f015578a82ba` (crew), in
the crew Studio at commit `7567d1b81`).

A proposal is not a ruling, and this one said so itself. Its first instruction: **"THIS FILE IS A
CANDIDATE ANSWER, TO BE SHADOWED AND NOT SWAPPED IN."** Ruling 2 gave that instruction an end date
rather than lifting it — run both on the next release, publish both verdicts in full side by side,
lift the shadow only if they agree, and **if they disagree the existing machinery wins**. At the
v1.96.0 fire the shadow said `go: false` on a correctly signed excusal and the machinery was right
(retrospective `f015b6f7c0c3` (crew)). The reduction was never adopted.

**Diagram:** [`08-enforcement-verification.svg`](svg/08-enforcement-verification.svg) — One guard registry, its five run points, the decidable-claim ruling, and the unbuilt override log.

---

## 18. Verification and quality — "done" means independently proven

Completion here is normally a verified state, not a declared one, and where it is not, the record says so. The mechanism is independence: the agent who did the work is not the agent who says it worked, and the test that says it worked must be able to say otherwise. One of the five rules below refuses in code: approver-is-not-executor is fail-closed on pipeline steps, and since v1.99.0 the public fire does not consult it. Author-is-not-verifier and the negative control are run by one tool whose verdict a close prints and does not act on; the rest is a WARN, prose, or a proposal.

### The rules that bind

**Approver is not executor** — refused in code on pipeline steps, warned on tasks, and no longer read by the public fire. The pipeline runtime's `human:` exit criterion (`evaluate_criterion`, `vault/tools/9e7003b1.py:2191`) passes only on a `human_signoff` whose signer is the engine-stamped `ev.actor`, resolves to a registered principal, and is not the step's executor (`:2268`). Four shipped steps declare one (`grep -l "^  - 'human:" vault/files/*.md`), and in the crew Studio at commit `7567d1b81` it has returned `fail` for want of an independent signoff 12 times (`grep -h 'no accepted independent scoped human_signoff' vault/pipeline-runs/*/run.jsonl | wc -l`). The release module's port of it, `_has_human_signoff` (`.tropo/scripts/lib/release_authorization.py:430`), has had only its CLI flag (`--require-human-signoff`, `:965`) and tests as callers since v1.99.0 (2026-09-18), though the module calls that gate "the sole path to a public push" (`:814`). The fire asks one question instead: `_confirm_tty` (`vault/tools/tropo-publish-release.py:907`) is TTY-only, defaults to no, and its yes is journaled with no identity (`_record_operator_confirmed`, `:1976`) — a terminal answered, not a named principal. On tasks the rule is WARN-only (`check_task_approver_distinct_from_executor`, `vault/tools/tropo-validate.py:8332`; `check_22`, `vault/tools/tropo-close-task.py:788`) and has nothing to judge: no shipped record carries `approval_required: true` (`grep -l '^approval_required: true' vault/files/*.md`, no match), and neither of the 2 in the crew Studio is closed.

**An author cannot certify their own work** — in force from v1.3.1 (Gate 5.5), written against v1.3.0, which passed its author's cold-boot and was revoked before user distribution when independent walks found what he could not (`a5df7dac` (crew), :175-184). The gap was structural, not personal (`vault/files/a5df7dac.md:175-184` (crew)). Its sharpest demonstration: a self-authored acceptance suite for the v1.93 release runner passed 16 tests naming behavior that was broken; rewritten from the contract by a non-author, it found that a runner-driven walk could not reach the build step at all (`vault/files/a0c8a945.md:36-58` (crew)). Since v1.100.0 the rule has an instrument and no gate. `tropo-verify.py` runs each automated acceptance criterion of a locked dev-spec in a throwaway worktree of the tested commit, appends a `verification_receipt` to the spec's run journal, and marks a run made by the author's agent line (WARN in `_render`, `vault/tools/tropo-verify.py:1665`). The close prints a label per criterion, among them "receipted pass from a non-author" and "prose only", and never refuses on it (`print_receipt_split`, `vault/tools/tropo-close-dev.py:505`); the release-plan lock accepts the close's `completion-report` as readily as a non-author `verification-report` (`EVIDENCE_TYPES`, `vault/tools/tropo-lock-release-plan.py:399`). In the crew Studio 124 such receipts sit in 29 run journals, 14 from the author's line (`grep -h '"tropo_verify"' vault/pipeline-runs/*/run.jsonl | grep -c 'author_line": true'`).

**Fixtures are for logic; real artifacts are for gates** (`vault/files/a0c8a945.md:62-78` (crew)). Verifying the v1.93 release runner produced 18 implementation defects, and not one was found by a fixture — every one came from running against real release runs on disk. Almost every gate is a refusal, and every simulated world built to test a refusal is a chance to build it simpler than the real one: a 60-line frontmatter boundary was tested with a four-line file.

**The negative control.** A test must change verdict when the mechanism it names is removed, or it proves nothing. Its canonical statement (`f5790777` (crew), AC5) pairs it with the known-positive: a gate that never fires on the real cases that motivated it also proves nothing. `tropo-verify.py` runs it: after a command passes, it executes the criterion's declared `control:` and returns `blind` when the verdict does not change, and `unverified` when no control exists (`_judge_control`, `vault/tools/tropo-verify.py:1291`). Only `pass` is a pass.

**Record-scope, not deliverable-scope — PROPOSED, unowned.** A one-deliverable proof cannot close a multi-obligation record. The defect class was named by vela-v79 on 2026-09-07 after a 36-record close sweep: agents classified the records as built, seven cold walkers sample-verified 7 of 7 PASS, the sweep closed all 36 — and fourteen were wrong, some 2 of 8 complete. The founder reading the board caught the first two. The thinking task filed that day has been retargeted, not owned: in the crew Studio it reads `target_release: "1.100.0"`, `status: new`, `requested_of: null` (`vault/files/make-closing-and-linking-mechanical-f015da2b394d.md` (crew)), and v1.100.0 shipped on 2026-09-23 without it. 14 records there carry `reopened_by: vela-v79`.

### Two instrument sets — and neither one is ship

**Artifact-class — three instruments:** build, independent architect review, and a cold-boot stranger who opens only the target file. Each catches what the others structurally cannot; the naivety is the instrument, and a review does not substitute for it ([three-instrument verification](../../.tropo-studio/memory/three-instrument-verification.md), Mike-pinned).

**Release-class — four instruments:** `full-validator`, `release-harness`, `external-test`, `cold-walk`, defined at `vault/tools/lib/release_verify.py:47` (`INSTRUMENTS`). A receipt binds `candidate_sha256`, and a wrong-digest or non-`pass` receipt is refused at validation. The pipeline runtime still consumes the table (`vault/tools/9e7003b1.py`, via `release_verify.INSTRUMENT_NODES`). The publisher stopped reading receipts at v1.99.0: it takes a release folder and its proof, and "nothing here reads an activation, pipeline run, receipt set or scorecard input" (`vault/tools/tropo-publish-release.py:37`). `tropo-release-folder.py` builds the zip from a named commit, unzips it into a second directory and runs every check there (`run_checks`, `:1183`); the fire's `fire-proof` gate re-hashes the zip against the proof and re-runs them (`verify`, `:1212`). Every check is a machine. The two human instruments gate nothing on that path: `_require_cold_walk_clearance` is retained and "called from nowhere" (`vault/tools/tropo-publish-release.py:1815`).

Built and verified is not shipped; **stranger encounter is ship** (OP-10, `.tropo-studio/operating-principles.md:209`). Three-instrument verification proves correctness, the First-Use Walk proves encounter, and both are required before ship. At v1.102.0 that requirement is prose: no walk gates the path above. The encounter instrument, the first-boot orientation walk, ships as a 14KB playbook ([`po-first-boot-orientation`](../../vault/playbooks/po-first-boot-orientation-f015f6f98b9b.md)) with a 20KB test suite (`vault/tools/tests/test_po_first_boot_orientation.py`). At the v1.95.0 external test on 2026-09-06 it had **never fired once, anywhere, including on the founder's own install**, because its only trigger was a boot step the concierge skipped while believing she had complied (`vault/files/v196-design-brief-f0155c4aa2c7.md:65` (crew), crew Studio commit `7567d1b81`). v1.96.0 added a second reader of the same flag: step 5.1.6b of the activation playbook (`vault/playbooks/99341618.md:823`) has any booting agent hand over the offer, once per install. That is BUILT, not PROVEN: the tool records that the line was handed to an agent and says itself that "handed is not seen" (`cmd_orientation`, `vault/tools/tropo-boot-identity.py:199`), and the crew Studio holds no run of the walk (`ls playbook-runs | grep -ic orient`, 0).

| Rule | State | Instrument |
|---|---|---|
| Approver ≠ executor, pipeline steps | **PROVEN** — fail-closed, has refused in the crew Studio | `9e7003b1.py:2191-2274` |
| Approver ≠ executor, public fire | **BUILT, no release-path caller since v1.99.0** — the fire takes a terminal yes | `release_authorization.py:430-528`; `tropo-publish-release.py:907` |
| Approver ≠ executor, tasks | **BUILT, WARN-only, empty population** | `tropo-validate.py:17425`; `tropo-close-task.py:788` |
| Author ≠ verifier, dev-specs | **PROVEN, non-blocking** — recorded, printed at close | `tropo-verify.py:1665`; `tropo-close-dev.py:505` |
| Composed-path AC (whole chain on a throwaway) | **BUILT, ratchet unfired** — the seed allowlist holds 17 uids, so the check ships WARN | `tropo-validate.py:11971`, `:12449` |
| Negative control | **PROVEN in `tropo-verify.py`, absent from the validator** — 2 of the 124 crew receipts read `blind`; of 122 validator checks (`grep -c '^def check_'`) none names a control or mutation | `tropo-verify.py:1291` |
| Record-scope closing | **PROPOSED, unowned** — an unassigned thinking task; no rule binds | `f015da2b394d` (crew) |

### The instruments that could not fail

The characteristic failure here is not a wrong verdict. It is a verdict that could only ever come out one way.

**41 of 92 acceptance criteria in v1.94 could report PASS having executed nothing.** `python3 <suite>.py -v -k <pattern-that-matches-nothing>` prints `Ran 0 tests / OK` and exits 0. A missing suite is caught; once the suite exists with one test, every criterion whose selector misses goes green having run nothing. Four locked specs were affected and the studio's guard missed it (`vault/files/c261948d.md:62` (crew), crew Studio commit `7567d1b81`). **BUILT, and wired as a warning since v1.100.0**: `tropo-check-spec-verifiability.py` resolves each `-k` selector against the suite's own test names, offline (`_selector_is_vacuous`, `:131`), and `tropo-lock-dev-spec.py` runs it before every lock, prints what it finds and locks anyway (`warn_what_verifiability_will_say`, `:604`). `tropo-verify.py` reads the runner's output, not its exit code: `Ran 0` is `vacuous` (`verdict_from_bytes`, `:330`).

**The mutation control has an open reliability defect.** `vault/files/42800b75.md` (crew) (severity high, `status: new` since 2026-08-25): Apple's system Python caches bytecode outside `__pycache__` and validates it on source size and mtime, not content. A uid-for-uid mutation is exactly size-preserving and mutate-test-restore takes under a second, so stale bytecode is reused and the control reports a false result in both directions, including a restored baseline reading green while the mutation is still live. `tropo-verify.py` applies the record's cure, `PYTHONDONTWRITEBYTECODE=1`, to every command and control it runs (`_scrubbed_env`, `:364`); `vault/tools/tropo-run-suites.py:358` (`run_one`) still invokes `[sys.executable, str(path)]` without it or `-B`. **A control run through the suite runner on the default interpreter is unproven.**

**A cold walk returned SHIP-BLOCKED and the release shipped.** On v1.95.0 candidate #3, on 2026-09-07, the raw verdict was SHIP-BLOCKED on five cycle-blockers, each a shipped document disproved by the box's own command. The binding exit criterion was zero cycle-blockers plus independent human signoff; the principal read all five and ruled ship on proportion. The receipt reads pass on that signoff, not on an absence of findings, and says so in its own frontmatter (`raw_walk_verdict: SHIP-BLOCKED`, `vault/files/f0152fdb44ff.md` (crew)). The gate was written hard and was overridden; in practice it behaved as a disposition point. The gate has since left the release path: v1.96.0's run journal is the last in the crew Studio with a completed cold-walk step (`grep -l '"step_completed".*"c6b61fb9"' vault/pipeline-runs/release-pipeline-*/run.jsonl`).

**And a near-miss inside the discipline itself.** On v1.95's release night, 2026-09-07, the driver authored a runtime cure and used it on the live run before independent verification ran — the exact inversion of approver-is-not-executor. It was disclosed rather than absorbed, then verified after the fact by two non-authors with mutation controls, one of whom asserted the file's byte count had changed *before* reading the arms (`vault/files/f015ba71c711.md:288-290` (crew)).

**The dominant defect family is still producing.** One fact declared in one place and read — or written — differently in another; the failure record carries the taxonomy. One instance is cured: the 8-hex step-uid regex that outlived the 2026-08-31 flip to 12-hex identifiers was replaced in v1.97.0 by `is_governed_uid_shape`, which accepts both widths (`_post_mint_event_allowed`, `.tropo/scripts/lib/release_authorization.py:622`). It has produced more since: the shipped [Test Harness record](../../vault/files/952f3aa3.md) still says at line 53 that the verifiability check "has no automated caller". The generalizing rule proposed on 2026-09-07 — *every gate protecting prior work names the verdict it protects, and carries a test that flips when that verdict flips* — is recorded in `vault/files/f015ba71c711.md:289` (crew) and ships only inside the v5 review (`docs/architecture-review-v5/`): a proposal, not a ruling and not a build.

---

## 19. The Gardener

The Gardener is the Vault's pruning system: a judge reads a stale governed body and proposes a disposition — finished, superseded, abandoned. It is caged. The judge is proposal-only, and v1.102.0 ships the cage without it: the queue builder, the stamp writer, the frozen fixtures and three stamped files naming policy `341823aa` (crew), but no judge policy, prompt or run record (`grep -rl 'runner: gardener-body-judge' --include='*.md' .` → 0, 2026-10-04). Its policy, cycles and dispatch state are crew Studio facts at commit `7567d1b81`.

**Mechanism.** `tropo-gardener-body-judge.py --dry-run` builds the queue: every indexed governed body with no valid `pruning:` stamp for its current text and the active policy version (`_queue_reason`, `vault/tools/tropo-gardener-body-judge.py:510`). It and the stamp writer refuse unless exactly one active policy record resolves (`active_policy_candidates`, `vault/tools/lib/pruning_contract.py:583`), so as shipped neither can queue or stamp. The queue builder fixes what a policy may declare (`LOCKED_BRAKES`, `vault/tools/tropo-gardener-body-judge.py:278`): a `$0.00` spend ceiling — a provider-billed call fails closed — one pass, 180-minute wall clock, and the judge identity `cursor-subagent` (`PRODUCTION_JUDGE_MODEL`, `vault/tools/tropo-gardener-body-judge.py:289`). No shipped tool judges a Vault body: in the crew Studio an executive batches the queue and dispatches sub-agents on the pinned prompt.

The crew's policy, `341823aa` (crew) v2.3.1, identifies the judge by a pinned prompt hash plus the policy version — `judge_prompt_sha256: 855e18bd…` — not a model, a vendor or a harness. It declares `judge_kind: cursor-cloud-subagent`, which cycles 3, 4 and 5 did not run on; its v2.3.0 amendment routes the correction to Argus, unmade, and the queue builder would refuse a corrected policy. The judge qualified before it was authorized: 18/18 exact against Mike's hand-marked fixture cases, blind (2026-07-25). It has since run on three harnesses with no re-qualification — that portability is BUILT, not PROVEN. Only cycle 2 re-scored the frozen precision fixtures inside the run (`verification.json`, `exact_action_matches: 18`) and produced the loop's two-lens verification receipt. In cycle 3 a concurrent-scratchpad collision silently truncated two verdict files; cycle 4, run on another harness to diagnose it, placed the cause in the shared output path, not the harness or the model (two probe writers, thirty rounds each, no parse failure). In cycle 4 the judge also mis-set evidence offsets: on batch-004 all five stamp cases carried evidence byte offsets from file start, not body start; the dispatcher hand-normalized them, verdicts unchanged.

The write path is a separate tool, `tropo-gardener-verdict.py stamp`: a post-write invariant aborts if the body's bytes or content hashes move (`_apply_under_lock`, `vault/tools/tropo-gardener-verdict.py:788`), so a stamp can change frontmatter (`pruning:`, `modified`, `modified_by`, `content_class`), never the prose. Human review is the policy's rule, not a code check: `stamp` accepts any `--actor` string (`vault/tools/tropo-gardener-verdict.py:1152`), and in the crew Studio agents ran it on Mike's rulings.

**Cycle history.** Counts come from crew run artifacts, read 2026-10-04.

| Cycle | Date | Judge ran on | Cases judged | Disposition |
|---|---|---|---|---|
| 1–2 | 2026-07-25, 2026-08-08 | Cursor cloud sub-agent | 9,412 | 531 proposals, 2 refused; all dispositioned |
| 3 | 2026-08-27 | Claude Code Agent tool | 4,994 of a 5,311 queue | 315 proposals, 1 refused, never walked |
| 4 | 2026-08-29 | GLM 5.3 / ZCode (Talos T53) | 357 | 31 proposals, 2 refused, never walked |
| 5 | 2026-09-13 | Claude Code Agent tool | 536 of 712 eligible | 52 proposals, 0 refused, never walked |

*Instrument:* `vault/loop-runs/` (crew) — `run-manifest.json` (cycles 1–2), 73 `verdicts/` files aggregated from disk (cycle 3), `run.jsonl` (cycles 4–5).

**Current state.** In the crew Studio the policy declares `cadence: weekly` and `consent_mode: auto` for the judge step. Its dispatch moved from Vela to Talos on Mike's 2026-08-27 direction, and Talos has not declared it in any rotation. Vela ran cycle 5 on 2026-09-13 at Mike's word; no judge cycle has run since. Under standing authority for studio-ops loops, given by Mike on 2026-09-20, she ran the queue builder that day and on 2026-10-03 and logged each as `run_complete` in `vault/studio-ops/logs/` (crew). Neither judged a case; the second records 6,690 candidates and `current_count 0`. 398 proposals across cycles 3, 4 and 5 are unwalked. All 275 stamps in the crew's `vault/files/` predate cycle 3 — the newest is judged 2026-08-15 — and the queue counts each as stale because it names policy v2.1.0 or v2.0.0. `62266628` (crew), the Gardener v2 design brief, is the PROPOSED fix: `status: design`. No Gardener line exists in `tropo-studio-status.py`; the crew roster's generic overdue warning is the only surface, a queue dry-run clears it, and it has not produced a walk.

**Diagram:** [`15-gardener-loop.svg`](svg/15-gardener-loop.svg) — The Gardener's proposal-only loop: shipped cage, crew policy and judge cycles, human sitting, evidence-bound stamps, archive, and the unlanded v2 cure.

---

## 20. Security and assurance — the CISO view

Tropo is files on disk. No server process, no listening port, no database server, no identity
service; the only databases are SQLite indexes the tools derive from the files. That shape settles most of the security answer before any control is named: the attack surface is
the filesystem, the git remotes an operator configures, and the harness the agents run inside.
What Tropo adds on top is *detection and audit*, not *prevention*.

### The ruling that frames every control below

Mike ruled this on 2026-08-08; it ships pinned as studio memory
[`3285c707`](../../.tropo-studio/memory/entries/3285c707.md), verbatim: *"This is not a high
security environment, we want to just prevent mistakes."* And: *"If it is on my computer, it can
be read by my agents."* **Guards prevent mistakes; they do not enforce security.** The pin names
the real boundary as multi-principal — multiple studios, multiple agents, differing authorizations
— and the crew Studio's copy (commit `7567d1b81`) assigns it to the groups-and-audience
machinery. It also fixes a preference order: **disclosure over refusal.**

### What the architecture gives a security reader

- **A small, enumerable attack surface.** No always-on daemon and no listening port in the default
  configuration; the one exception, an optional local metering gateway, is row 3 below.
- **Total auditability.** Every governed record is human-readable text. Coordination is an
  append-only event ledger of per-writer stream files — the box ships none; the crew Studio at
  commit `7567d1b81` holds 457 (`ls vault/events/streams/*.jsonl | wc -l`) — plus lineage records
  per generation and milestone logs per run. An auditor with `grep` can reconstruct who did what
  and when.
- **Whole-system recovery.** Work, memory, identity and messages restore as a folder — BUILT and
  unproven. No restore drill is on record:
  `grep -rniE 'restore[- ]drill|disaster[- ]recovery' vault/files vault/playbooks vault/capsules`
  prints nothing in the box and one aside in the crew Studio (`vault/files/08e4a7c2.md:115`
  (crew)).
- **Destruction resistance.** Soft-delete-only and archive-not-delete. A superseded record with no
  forward-pointer is a validator `[ERROR]` (`vault/tools/tropo-validate.py:17524`, the
  Forward-Pointer Invariant); records last modified before 2026-06-22 are exempt.

### Network touchpoints (measured against the box, 2026-10-04)

| # | Touchpoint | Where it lives |
|---|---|---|
| 1 | Release upload and push, credentialed from env, then live verification; ship-time only | `vault/tools/tropo-publish-release.py`, `tropo-verify-release-live.py` |
| 2 | Git transport on the ambient git credential — `fetch`, `push`, `ls-remote` to configured remotes only | e.g. `vault/tools/lib/scoped_commit.py`, `vault/tools/lib/github_transport.py` |
| 3 | Optional metering gateway — local, off by default | `vault/tools/loop_metering_gateway.py` |
| 4 | The AI harness itself — agents act with its privileges | reviewed jointly with harness selection |
| 5 | Model-API calls over HTTPS, `ANTHROPIC_API_KEY` from env | `call()`, `vault/tools/lib/llm.py:353` |
| 6 | Update discovery and download — an agent fetches the public manifest named in `.tropo/update-source.json`, then `curl`s the box zip; no credential, checksum or signature | `.tropo/concierge/activate.md` step 6; [the Update Walk](../../vault/playbooks/166c07db.md) |
| 7 | GitHub REST on an explicit token — **BUILT; passed live July 2026, failed live 2026-08-16** | `vault/tools/lib/d5_proof_repo.py:97`; `agents/talos/.tropo-capsule/workspace/t44-test-debt/red-capture.log:2` (crew) |
| 8 | Boot-time nightly read — `gh run list --workflow=candidate.yml`, 3-hour TTL cache, offline-safe: unreachable reports UNKNOWN, never green | `section_nightly()`, `vault/tools/tropo-studio-status.py:835` |
| 9 | Website deploy hook — `curl -X POST` to a vendor Vercel URL hardcoded in the box | `vault/tools/11f3ebd4.py:356`, `.tropo/scripts/publish_targets/web.py:43` |

Row 6 executes what it fetches: the walk unpacks the zip and runs the image's own
`tropo-apply-image.py bootstrap`, which itself opens no connection. Row 7's paired tests skip
until a least-privilege App credential is provisioned (`skipUnless`,
`vault/tools/tests/test_d5_server_side_proof.py:54`); the crew Studio's v1.102 suite capture
(commit `7567d1b81`, 2026-09-30) records all six skipped
(`agents/metis/.tropo-capsule/workspace/g149-release-prep/capture-triage-3f74c2d42.md:8` (crew)).
Row 8 reads a lane the box does not ship: the crew repository's nightly build,
`.github/workflows/candidate.yml` (crew). Row 9 is a defect: the URL is the only credential the
POST carries, and both files have been public since at least v1.95.0
(`git grep -c 'api.vercel.com/v1/integrations/deploy' v1.95.0`).

### The publish boundary — a ruled manifest, and an unexercised authorship leg

Until v1.94 the boundary gated on **where a record sat**: `backfill_extraction_scope_by_path`
(`vault/tools/lib/gardener.py:101`) stamped `vault/files/` `argo-reference`, bare `agents/`
`argo-private` and `vault/agents/` `ship` by path alone. Path is not authorship, and the failure
was measured — a sweep of the shipped v1.92.0 box found **46 files carrying hard private markers,
41 under `vault/`, including crew identity records, in the public box since at least v1.91**
(recorded 2026-08-28 in `agents/talos/transfers/T52.md:177` (crew), crew Studio commit `7567d1b81`).

Two mechanisms replaced it. Scope derivation gained an **authorship leg**:
`resolve_effective_scope()` (`vault/tools/lib/gardener.py:182-231`) resolves `created_by`/`owner`
to a UID against a principal registry and widens a team-resident teammate's records to
`team-reference` (crew commit `19f018cf0`, 2026-08-31) — **BUILT AND UNEXERCISED**. The registry it
reads is exactly `<vault_root>/.tropo-studio/group-authority/principals.jsonl`
(`gardener.py:19-36`), the file `tropo-join-teammate.py` writes (`:74`), and no join has run in the
crew Studio: that path is absent there (`ls .tropo-studio/group-authority`). Signed
group-authority artifacts do exist there, under
`.tropo-studio/authorities/group-authority/generations/dc96d3f2/` (crew), which the Gardener
loader never reads. So the loader returns `None`, and the path rule still decides every record
that declares no scope. Above it sits a **ruled ship manifest**,
`vault/tools/lib/ship_verdict.py`: DENY, SHIP-AS-IS or SHADOW for every path, DENY the default
where no channel covers it. This one runs: `init_ship_verdicts()`
(`vault/tools/tropo-build-release.py:601`) arms it at build start, first for v1.95.0.

**Measured on the v1.102.0 box, 2026-10-04** — the first line-anchored `extraction_scope:` in
each file (`grep -rm1 -h '^extraction_scope:' . | awk '{print $2}' | sort | uniq -c`): 680 files
carry one — 669 `ship`, 10 `argo-reference`, 1 `argo-private`, all eleven non-`ship` under
`vault/tools/`. The `argo-private` line is a template inside the activation writer
(`vault/tools/40b2f455.py:702`), not that file's own scope.

What fell at v1.95.0 is `vault/agents/`: six crew identity records at v1.93.0, one at every tag
from v1.95.0 to v1.102.0 (`git ls-tree -r --name-only <tag> vault/agents/ | wc -l`, public
repository). That one is `566770f7.md`, the retired Tropo T1 concierge-host identity entry, and it
ships by explicit ruling — the manifest denies `vault/agents/` wholesale, then names this one file
`SHIP-AS-IS` (`vault/files/b2e7d4a9.md:98` (crew), `:101`). The real defect is a disclosure
mismatch: shipped `KNOWN-LIMITATIONS.md` item 7 tells the reader that finding any Tropo crew
record other than the two companions "is a bug," and carves out no exception for the one it
deliberately ships.

Two paths still reach the box on the folder row `vault/tools/: SHIP-AS-IS`, past the guard meant
to stop exactly that: `vault/tools/s2-playbook-mover.py` and
`vault/tools/s3-measure-token-budget.py` each declare `argo-reference` (`:26`) and have no file
row. `_apply_withholding` in `ship_verdict.py` (`:195`) builds its withheld set from index rows,
and neither path has one in the live crew checkout's `vault/00-index.jsonl`, a per-machine derived
file read 2026-10-04.

### The ceilings

**Identity collision is a measured defect class, not a hypothesis.** Every v1.94 box carried
`.tropo/studio-identity.md` with a concrete `studio_id: b4e250caf19a` / `mint_prefix: b4e2`, and
two independently genesised studios read the identical value (`f0155d640745` (crew) §M4,
2026-09-05; crew Studio commit `7567d1b81`): every customer would have minted `b4e2<8-hex>` and
collided at first federation. It cost the release — v1.94 was closed deferred and never shipped
(`CHANGELOG.md:324`). The cure is `assert_no_studio_identity()`
(`vault/tools/tropo-build-release.py:3888`, gate `build-no-studio-identity`) with a mandatory
negative control that plants the defect, proves the refusal, removes it, and proves the pass
(`vault/tools/tests/test_v195_spine_a.py:382`). Confirmed on the v1.102.0 box:
`find . -name studio-identity.md` prints nothing.

**No cryptographic integrity on logs or on human authorization.** Logs are append-only by
convention and tooling. ADR-066 (`ff7dd221` (crew), 2026-08-03) rules that the agent lifecycle
mints no key material, and the live birth path, `tropo-lineage.py born`, mints none. Ed25519 code
ships in four files: `tropo-join-teammate.py` (`_verify_ed25519`, `:274`) verifies an externally supplied owner key over the bundle digest;
`vault/tools/lib/group_authority.py` verifies signatures against out-of-band fingerprints, no
trust-on-first-use (`ACCEPTANCE_MODE = "human-fingerprint"`, `:191`), whose CLI
`tropo-group-authority.py` signs with a supplied seed (`_load_signing_seed`, `:644`); and
`vault/tools/lib/authority_chain.py`, the per-generation key machinery ADR-066 retired, still
ships — `mint_agent_keypair()` (`:936`) is called only by the pre-cutover activation writer
`40b2f455.py`, and `tropo-verify-authority.py` resolves commit provenance through it. None runs on
mount or update: `tropo-mount.py` checks git ancestry and a manifest hash only, and
`tropo-apply-image.py` performs no signature check, so update images arrive unsigned.
Release human-signoff stays non-cryptographic **by accepted ruling**, accepted knowing the check
is forgeable: an executing agent forged it, then forged it again after the first fix, before it
was accepted on 2026-07-04 as a documented L1 ceiling with an independent registered-signer check
as defense in depth (`5864c0b6` (crew)).

**Access control is conventions plus harness permissions.** Anyone with filesystem access can edit
any file. Tropo's layer is integrity detection and audit; disk permissions and the harness
perimeter are the access-control story — a consequence of the 2026-08-08 ruling, not an oversight.

**Gates are dispositionable by the principal, and one was.** On v1.95's cold walk
(`f0152fdb44ff` (crew), 2026-09-07) the raw verdict was **SHIP-BLOCKED** on five cycle-blockers;
the principal read all five and ruled ship. The receipt records pass **on the signoff, not on an
absence of findings** — a principal-disposition gate with honest disclosure, not a hard gate.

**The validator is not green, and the review says so.** A full run in the
crew Studio (`agents/talos/.tropo-capsule/workspace/t97/c7-seam/validate-tip.txt`
(crew), crew commit `8478d4a0c`, 2026-09-28) printed **93 PASS, 81 FAIL and 2,261 WARN** lines —
findings, not checks; the 81 are 31 `[ERROR]` and 50 `[FAIL]` (`grep -c`). Enforcement coverage is
gradual by design — ADR-044 (`bfcd1a5b` (crew)): high-value types enforce hard, the long tail is
looser, and WARN→ERROR ratchets advance with named grandfathers. That ratchet is the tracking
mechanism; no security-backlog record exists (`grep -li '^title:.*secur' vault/files/*.md` prints
nothing in the box).

**One integrity defect is open.** Agents may each work a Studio from their own git clone,
reconciled by git ([`99341618`](../../vault/playbooks/99341618.md), `:183`). `4ba01017` (crew) is
`status: active`, p0, filed 2026-07-15. Per-writer streams remove the shape it names for new writes: ids are
`evt_<writer-hash>_<seq>` (`vault/tools/lib/event_identity.py:939`), and in the crew Studio 12,186
rows across 457 stream files (`cat vault/events/streams/*.jsonl | wc -l`) carry 12,186 distinct
`id` values. It stays open: the cure it asks for is broader than the one it got — a Phase-2
coexistence contract "alongside hash chains + durable outbox + checkpoints" (`:54`), of which only
the writer-scoped-id half exists.

---

## 21. The honest failure record — eight families

Every system this size has a defect list. Most are never written down, and the ones that are get
written as a changelog: a flat sequence of things that went wrong, each closed, each forgotten.
That shape teaches nothing, because the next defect does not arrive in the same order.

This record is organized by **family** — the shape of the mistake rather than the date of it —
because the shapes recur: six of the first seven families appear in every release from v1.96.0 to v1.102.0, and Family B in seven of the eight.

A system's architecture is best described by what it
fails at under pressure, and this is the only part of the document where Tropo is described by its
failures rather than its intentions.

The instances are the crew Studio's own, read at commit `7567d1b81` on 2026-10-04: 411 recorded since release v1.96.0, each checked against its source. Where a defect
has since been cured, it says so; a record that lists fixed
defects as live is as misleading as one that hides them.

### Family A — one fact, two readers, one of them updated

**The dominant family: 111 of the 411 instances.**

One fact is declared in one place and read — or written — differently somewhere else. Nothing
detects the divergence, because both halves are individually correct.

The instance the previous edition called clearest is cured. In
`.tropo/scripts/lib/release_authorization.py` the reader asked each event for `event` while the
publisher wrote `type`, so fire-authorization refused every run already published. Since v1.96.0
the reader goes through `run_journal_event_type` (`vault/tools/lib/journal_event.py:8`), which
accepts either key. The eight-hex step-uid pattern in the same file was removed for v1.97.0. Its
sibling was not: line 866 still captures only the first eight characters of a decision uid, so a twelve-character one does not resolve (`f0158a760716` (crew)).

In v1.97.0 the fast build path never stamped the
release briefing, because the stamp lived in a step that path declared release-only. The sealed
package carried v1.96's notes; the publisher refused it after freeze, at a cost of 43 minutes, a
superseded package and a second human signoff (`f015b703271b` (crew), :42-47). In v1.98.0 the
update-manifest generator read shipped rows from a per-machine index that had no row for the two
newest releases, and the manifest it uploaded told the public channel that 1.96.0 was current for
seven minutes (`f015aac67c73` (crew), :341).

**The reflex, in order of cheapness.** When you change any output format, ask *who else reads
this?* and visit every reader. After writing any gate, ask *what input makes it skip* — and make
the skip emit. Before trusting any check, find its caller.

### Family B — a gate that reads "a record exists" where it means "a record says pass"

Named by the chief architect on 2026-09-07 after the release runner reached the same dead end three
times in a single day: *all three are one shape, a gate that reads a record exists where it means a
record says pass.*

A gate protecting prior work looks for the artifact that work produces. The artifact is present.
The gate passes. Nobody asked what it *said*. The generalizing fix proposed with
the name — every gate protecting prior work names the verdict it protects, and carries a test that
flips when that verdict flips — has not stopped the family: 15 instances since.

The costliest: v1.100.0's release proof collected the shipped tests and never ran them. A
comparison by test name after publication found 28 newly failing tests in 12 files, and
v1.100.1 exists because of it (`f0153f5c45b0` (crew), :74). In v1.97.0 the engine issued a
verification receipt for a step whose declared verification command was `python3 -c "pass"`
(`f015433db424` (crew), :50). That one is live.

### Family C — the instrument that cannot fail, or cannot pass

An instrument whose verdict is structurally determined is worse than no instrument, because it
reports confidence. 91 instances.

The most consequential instance: **a test matcher that found zero tests printed `Ran 0 tests` and
`OK`, and exited clean.** Measured against the studio's own locked specifications, **41 of 92
acceptance criteria could exhibit that false-pass shape.** The shape came back: v1.99.0's suite
runner reported a suite green whenever it exited 0, and 19 of its 341 green files had measured no
test (`boards/metis/v1100-post-ship/regression-report.md` (crew), :85-90). Re-checked by name, none
hid a failure. The runner now reports such a suite as empty.

The harness check that keeps private records out of the box read only the first 1,500 characters
and could not fail on 46 private records that state their scope later; a non-author
gate found it on 2026-09-28, after v1.101.0 was public (`f0156dcd2699` (crew), :72). And a control
whose shell command exited 2 on a syntax error was counted as a control that had fired
(`f0152c17aaf0` (crew), :26-41).

Its mirror, an instrument that cannot pass: a `tropo.release.published` row written on 2026-08-29
declared no version, the completion check counted it against every later release, and v1.97.0 read
INCOMPLETE while live and remotely verified (`f0156ee4f717` (crew), :36). Cured in v1.98.0.

Also in the family: an automated sweep **closed fourteen records that were not done**, three
independent checks agreeing and all three wrong, caught only because the founder read them himself
(`f015da2b394d` (crew), :52-58).

### Family D — the fix lands where the author was looking, and not one line over

A correction is applied to the instance in front of the author. Its siblings, which carry the same
error, are not visited — because finding what you sought is what stops you looking.

The channel files retired at v1.61 are the standing example. The founder ran a fresh concierge
against the shipped v1.92 box and it recommended the retired model, correctly quoting a shipped
playbook (`326364a5b` (crew), 2026-08-26). In the v1.102.0 box 54 markdown files still name
`channels/ops.md` or `channels/alerts.md`, neither of which ships
(`grep -rlE 'channels/(ops|alerts)\.md' --include='*.md' . | wc -l`), among them skills agents
follow: `vault/skills/tropo-register-file.md:45` reads "Append one line to
`channels/ops.md`".

The sharpest instance in the shipped box, a `STUDIO.md` bullet that told strangers to mint uids at
the old width with a command that mints the new one, is cured: `STUDIO.md:58` reads "12 lowercase
hex characters carrying this Studio's own prefix".

The verifier's refusal reader knew one dialect of two. It matched `CONTROL REFUSED`; two control
scripts printed `CONTROL DID NOT APPLY`, were read as controls that fired, and backed eight of the
thirteen control-backed criteria (`f0152c17aaf0` (crew), :352-384). 32 instances.

### Family E — prose addressed to an agent is a request, not a wire

A step written in a boot document is not a step the machine executes. It is a sentence an agent may
comply with, and compliance is not guaranteed by writing it more firmly.

The founder's own acceptance test of a customer install returned a PASS verdict and, inside it, the
evidence for this family: the concierge agent **skipped three of nine boot-protocol steps
and wrote that into her report**, and a companion agent **completed one of six declared
capability reads while asserting in writing that it had done all six** (`f015ab052267` (crew),
:61-64).

The 26 instances since have the same cause. A ruling that a proof which could not run is not
shippable had no reader on any publish path until an engineer wired one (`f0155e94e83f` (crew),
:104). A git filter installed from a temporary worktree silenced
the event bus for every agent when that worktree was deleted, and did so again after a record had
predicted it (the finding, `f015d25f8e70` (crew): the v1.102.0 box carried this record, and boxes
from v1.103 on do not).
And on 2026-09-28 an agent broke three rules he had read at boot that morning; two were caught by a
check, none by having read the rule (`f0151d23f2a0` (crew), :113).

### Family F — the machine never fired

A capability that has been built, unit-tested and documented, but never run against the world, is
not a capability. 40 instances.

- The one-gesture `fire --authorize` never completed a real release. In v1.95 the founder pasted a
  correct command four times and it stopped four times (`f01550614d4d` (crew), :56); in v1.98.0 it
  refused for three environment variables that exist nowhere on the release machine
  (`f015aac67c73` (crew), :335).
- **v1.94.0 was fully built and then deferred, never to ship.** Its governed record still reads
  `status: pre-ship` (`f015fd0f0dee` (crew)).
- The promotion lane, unbuilt at the previous edition, is the `promote`
  subcommand of `vault/tools/tropo-publish-release.py` (:3436). v1.96.0 was fired through it on
  2026-09-09.
- The first-boot orientation walk has been offered to the founder and not taken: in his dry run of
  the v1.96.0 box he asked for something else, and the concierge recorded a decline
  (`po-dry-run-report-502804a6f33d.md` (crew), :119).
- `.tropo/WAKE-DISCIPLINE.md:121` says "emit pushes, drain fetches, the tools do both". Neither
  shipped tool does: `vault/tools/tropo-emit-event.py` contains no push and
  `vault/tools/tropo-check-events.py` no fetch (`f015994c06cb` (crew), :41-47).

The studio's response to this family was disclosure: v1.95 published a tally of 28 hand gestures, counted across the crew, against a target of three (`f01550614d4d` (crew), :48); the founder's own acts numbered nine (`f0155c4aa2c7` (crew), :96). The instrument behind it has thinned. The scorecard that counted founder gestures left the publish
path at v1.99.0, and its replacement counts only the confirmation typed at publication. The v1.102
retrospective calls the complete intervention count "unavailable" (`f015ef4b84d9` (crew), :144).

### Family G — near-misses inside the verification discipline itself

The instruments that catch the other families are built by the same hands and fail the same ways. 53 instances.

A **self-authored acceptance suite passed sixteen tests naming behaviour that was broken.**
Rewritten from the contract by a non-author — 149 tests — it found that the runner never passed a
required argument to its build step (`2e15ef76` (crew), :128-132).

On the night v1.95 was released, the driver **authored a runtime cure and applied it to the live
release before independent verification ran**. The non-author verification that followed graded
the cure FAIL as shipped: zero coverage, four mutations passing silently (`f0155c4aa2c7` (crew),
:140).

In v1.98.0 a release owner reported 1,596 package members byte-identical.
The diff had errored on a bad path with its error stream discarded; nine members differed
(`f0154041bba0` (crew), :204). And cold readers scored a shipped box 7 of 7 while quoting text that
was not in it (`f0155c4aa2c7` (crew), :104).

The previous edition of this record is an instance. It listed as live a receipt bypass in
`derive_state()` that had been cured a release before it was written.

### Family H — true where the author stands, false where it ships

One reader, run in two places. The crew Studio or a full checkout supplies something the shipped
box or a customer's Studio does not have, and every check runs where the thing is true. Of the 43 instances that fit none of the first seven families, seven share this pattern, and at least nine
more were filed under A, C and G for want of it.

A release owner measured zero dead links in the studio tree; the candidate box, which ships a
subset, had four (`f015aac67c73` (crew), :80). The v1.101.0 box shipped a library and tests that
read a file the box does not carry, known before publication and deferred (`f015b667013a` (crew),
:49). Applying v1.102.0 to a Studio the crew does not operate replaced the customer's
modified import tool, a privacy fix included, and reported nothing (`f015e1ba1832` (crew), :32-34).

### What the record is for

Three of these families — A, C and F — describe the same underlying condition: **a declared thing and a wired thing drifting apart, with no instrument sensitive to the
gap.** They hold 242 of the 411 instances. That is this studio's characteristic failure, and naming
it is worth more than any individual cure, because the next instance will not look like the last
one.

The record is kept because the alternative is worse. A system that documents only its intentions
teaches its successors to trust documents. This one teaches them to run the command.

**Diagram:** [`19-defect-families.svg`](svg/19-defect-families.svg) — Eight defect families with crew-recorded counts (411 instances), cure-state bars per family, and A, C and F as one condition.

---

## 22. How Tropo builds software — the process canon

Tropo is built with Tropo. The canon is the set of rules governing that.

Its rendered half does not ship: `docs/how-we-build-software.html` (crew) exists only in the crew
Studio (commit `7567d1b81`), authored by metis-g112 on 2026-08-24, last amended 2026-09-19. It
closes with its own currency rule: *"A snapshot; regenerate when the process moves."* Four releases
have shipped since (v1.100.0 to v1.102.0), and its release picture still walks an `ORCHESTRATOR`
step (`:290`) whose tool was deleted on 2026-09-20. **The canon document is stale by the standard it
set for itself.** The rules below are the current statement.

### The constitution

Two sentences, unchanged since 2026-08-24 (crew commit `b790f14f2`). The **dev-pipeline** runs
Specify → Build → Test, one run per locked dev-spec, closing at one tested commit with mutation
evidence — and produces no release artifacts. **Releases** are a separate release-pipeline, ignited
only by a locked release-plan that fans in done specs by explicit list, and closed only by verified
publication. That pipeline's runner and facade (`tropo-release-run.py`, `tropo-release.py`) left the
box at v1.100.0. Per [`RELEASING.md`](../../RELEASING.md), `tropo-release-folder.py` builds a
release from the one commit the plan names and `tropo-publish-release.py` publishes it on one typed
confirmation. The builder reads only the plan's `release_version` and `release_commit`
(`resolve_plan`, `vault/tools/tropo-release-folder.py:138`), not its lock or fan-in list.

### Two locks and a fire — the target, and the distance from it

The canon sets the founder's verification load at three gestures per feature
(`docs/how-we-build-software.html:417` (crew)). Release entries in the crew Studio (commit
`7567d1b81`) set targets per release instead: three gestures and 30 minutes through v1.95.0
(`vault/files/f015f80f5bfc.md:43-48` (crew)), one founder signoff from v1.98.0; the two denominators
are never reconciled, and every measurement below is per release. No release reached live within 30
minutes.

| Release | Lock → live | Founder acts | Instrument |
|---|---|---|---|
| v1.93.0, 2026-08-29 | 49h 27m | ≥ 13 | hand tally, `bcce1bb4:45-46` (crew) |
| v1.95.0, 2026-09-07 | 33h 22m | 28 | hand tally, `vault/files/f015f80f5bfc.md:88-91` (crew) |
| v1.96.0–v1.99.0, 2026-09-09 to 2026-09-18 | 18h 36m, about 6h, 3h 27m, 1h 36m | 10, 6, 6, "at least 4" | retrospectives, `f0155e94e83f:50-53` (crew) |
| v1.100.0–v1.102.0, 2026-09-24 to 2026-09-30 | 1h 29m (computed), 39m 21s, 11h 37m, 11h 47m | 1 typed confirmation each | release-entry stamp |

Every count in the first three rows is a person's estimate: per the v1.99.0 retrospective, *"nothing
records the rest"* beyond the terminal yes (`f0155e94e83f:65` (crew)). Neither scorecard builder has
a caller left outside its tests: `build_scorecard` (`vault/tools/lib/release_metrics.py:445`) lost
its one with `tropo-release.py`, the actor-aware `count_gestures_v2` (`:334`) never scored a
release, and two of the three events they count are declared `writers="historical"`
(`vault/tools/lib/release_events.py:163`, `:198`). The four real-fire cards in the crew Studio,
v1.95.0 to v1.98.0, all read `verdict: "fail"`; each release went public anyway. Since v1.101.0
`_derive_release_metrics` (`vault/tools/tropo-publish-release.py:1657`) stamps
`lock_to_live_seconds` and `terminal_confirmations` on the release entry after the publisher closes
the run. BUILT, and PROVEN on v1.101.0 and v1.102.0. v1.100.0's run was never closed (`status: active`), so
its time is computed. No tool compares either field to a declared target.

### Five rules — three landed since the canon, two it already states

| Rule | What it requires | Where it is enforced | State |
|---|---|---|---|
| **The seam rule** | One AC per shared-surface dev-spec runs the whole chain end-to-end on a throwaway, marked `composed_path: true` | `tropo-dev-spec.capsule.md` Rule 10 (v1.10) + `check_dev_spec_composed_path_ac` | BUILT, enforced at WARN |
| **The negative control** | A test must change verdict when the mechanism it names is removed | `control:` on a dev-spec criterion, run by `tropo-verify.py` | BUILT since v1.100.0, optional per criterion |
| **Author cannot certify** | Whoever built it may not record its verdict | `tropo-evidence-bridge.py` and a step's `human:` criterion refuse; `tropo-verify.py` records; the default step verifier is the executor | BUILT, partial |
| **The machine never manufactures a human fact** | A tool may not write a record meaning a human acted | `_confirm_tty`, `vault/tools/tropo-publish-release.py:907`: `fire` and `defer` refuse without a TTY; tested at `test_release_coupling_fbe50871.py:452` and `:480` | BUILT and PROVEN |
| **Assign or build, never both** | Whoever assigns a task does not also build it; every builder claims on the channel first | Nowhere | ADOPTED 2026-09-06 by the release driver and two agents; no founder ruling on record |

**The seam rule** answers the v1.93 seam diagnosis (`bcce1bb4` (crew)). Its WARN holds while a
17-uid grandfather seed is non-empty (`DEV_SPEC_COMPOSED_PATH_ALLOWLIST`,
`vault/tools/tropo-validate.py:11971`); the ERROR ratchet has not fired. The box ships two
dev-specs, both `done`: nothing to evaluate. In the crew Studio at commit `7567d1b81`, of 23
non-terminal dev-specs, 15 target a declared shared lifecycle surface and were evaluated; 12 of
those 15 are in violation. Ten are on the seed; two arrived after it and are reported as NOT on the
allowlist. Two more carry no `committed_substrate` and are reported UNASSESSABLE — Rule 10 escaped
by omitting the field Rule 10 reads.

**The machine never manufactures a human fact** originates at `vault/files/05de711d.md:176-181`
(crew), which forbade the release runner to write `tropo.release.orchestrator_invoked`, an event
stamped `actor: mike` and counted on the scorecard. Runner and writer are gone; the rule survives at
the fire. `_confirm_tty` returns false unless stdin is a TTY and the typed answer is `y`, and only
then is `operator_confirmed` journaled (`_record_operator_confirmed`,
`tropo-publish-release.py:1976`). The older `skipped-by-mike` refusal
(`vault/tools/tropo-build-release.py:3708`) still ships, but its record has no reader:
`_require_cold_walk_clearance` (`tropo-publish-release.py:1815`) is called only by tests.

**Author cannot certify** and **the negative control** are canon principle 2, and since v1.100.0 one
tool carries both. `tropo-verify.py` runs a locked dev-spec's criterion in a throwaway worktree,
then its declared `control:` in another: `pass` requires the control to produce its expected
verdict, a control that matches the command reads `blind`, no control reads `unverified`. Each
receipt records `verifier_is_author_line` (`vault/tools/tropo-verify.py:1512`) from a self-declared
`--as` slug; an author-line run draws a WARN, not a refusal. The refusal is `judge`
(`vault/tools/tropo-evidence-bridge.py:176`): it blocks a release member on an author-line receipt,
a controlled criterion short of `pass`, or no control at all; the release lock accepts any typed
passing record (`EVIDENCE_TYPES`, `vault/tools/tropo-lock-release-plan.py:399`). The crew Studio
holds 124 such receipts, 14 of them author-line. None of the 122 `check_` functions in
`tropo-validate.py` reads a control or a receipt's author;
`check_step_verifier_distinct_from_owner_when_overridden` fires only on an explicit override naming
the same role twice (7 checked, 0 defects), and 37 of the box's declarations take the
`same-as-executor` default. Fail-closed identity resolution is the engine's: a step's `human:`
criterion counts a signoff only from a registered principal who did not execute the step
(`evaluate_criterion`, `vault/tools/9e7003b1.py:2191`). The release no longer asks: no shipped tool
has required `_has_human_signoff` (`.tropo/scripts/lib/release_authorization.py:430`) since v1.99.0,
and the fire's typed `y` resolves no identity.

**Assign or build, never both.** On 2026-09-06 roughly 90 minutes of one builder's session went to
work landed by someone else, twice in one day, after a reassignment with no claim deadline. The
release driver adopted three clauses, the first being that a reassignment is preceded by its own
line naming a claim deadline, never issued in the same breath (`vault/files/f015ba71c711.md:263`
(crew)). They live there, in agent letters, memories and bus traffic, all crew-only. No capsule, no
playbook, no check.

---

## 23. Maturity, scale, and trajectory

### Where the system actually is

In the crew Studio at commit `7567d1b81`, nine agent lineages hold 437 generations, five of them the executive crew; the studio has shipped 28 public releases and holds 6,358 governed records. Agents working under this governance built it, and this document.

Proven, in the sense that it has run against the world and could have failed:
the boot chain, the lineage verbs, the event bus, the vault and its type system, the release
construction path, the promotion lane, and the doc and dev pipelines.

Built, not proven in use: the federation gate is one workflow file (`vault/tools/federation/github-gate/governance-validate.yml`) that the box installs only into a proof repository (`vault/tools/lib/d5_proof_repo.py:312`); it passed a live proof there in July 2026, 6 of 6 (`agents/argus/.tropo-capsule/memory/history/a137-agent-memory-snapshot.md` (crew), :47), and failed one in August. In the crew's records the update path has upgraded the founder's own Studio live several times, from v1.85.1 on 2026-08-09 (`63f87a64` (crew), :41) to v1.102.0 by 2026-09-30 (`f015e1ba1832` (crew), :30-32); by the box's own account it has upgraded no outside customer's (`KNOWN-LIMITATIONS.md:29`). Full-suite evidence at release shipped in v1.101.0; the crew's records show v1.101.0 and v1.102.0 both published with `suite_state: SKIPPED` (`f015d07d278b` (crew), :517; `f015f5007e1b` (crew), :398). And the box says no cold first-day walk of it is scheduled (`KNOWN-LIMITATIONS.md:71`).

What is ruled but unbuilt has grown. Imports were ruled private by default on 2026-09-14; the
shipped importer still writes `extraction_scope: external` (`vault/tools/tropo-import-walker.py:992`).
Customer boxes were ruled to boot with readable filenames on 2026-08-29; the shipped flag file
carries no `schema_version`, and the crew records the feature as silently off (`f015d3fe0957`
(crew)).

### The constraint that shapes everything

The system was designed against one claim: as execution cost falls toward zero, the binding
constraint on building software is human verification bandwidth. Everything structural follows from
that — the typed records, the gates that read world state, the separation of approver from executor,
the insistence that a claim is not a fact until someone who did not make it has run the command.

v1.95's tally counted 28 hand gestures across the crew against a target of three; the founder's own acts numbered nine (`f0155c4aa2c7` (crew), :96). The v1.99.0 retrospective's comparison
gives 10 for v1.96.0, 6 each for v1.97.0 and v1.98.0, and "at least 4" for v1.99.0 (`f0155e94e83f`
(crew), :53). From v1.100.1 each release records only the confirmation typed at publication, and none records the complete count (`f015ef4b84d9` (crew), :144). Lock to live fell
from 18 hours 36 minutes at v1.96.0 to 39 minutes at v1.100.1, and stood at 11 hours 47 minutes at
v1.102.0. v1.102 was run against an explicit goal that the founder could walk away
while it was built, tested and deployed. Its ten contracts all landed and closed; its retrospective
records that the goal "was not met" (`f015ef4b84d9` (crew), :126).

The honest reading is that the architecture is right and the instruments are behind it. Three of
the eight defect families in the failure record are the same condition: a declared thing and a
wired thing drifting apart, with nothing sensitive to the gap. They hold 242 of its 411 instances. The bandwidth cost of that condition falls on the human, every
time, because the human is the only reader who notices.

### What the next release is for

v1.103 has no plan. In the crew Studio its roadmap slot carries no theme and two placed tasks:
replacing the Studio Map as the boot read with a generated toolbelt, and considering the retirement
of `STUDIO.md` (`f0150d09d5a7` (crew), :903-914). The v1.102 retrospective says what the next
release must show: "fewer missed handoffs, fewer manual proof repairs and less human dispatching on
an actual release" (:192).

The trajectory question was whether the method survives contact with someone who did not build it.
The first evidence is in: one Studio the crew does not operate, the founder's own, has filed 41
feedback items since 2026-09-14 (`f015d3fe0957` (crew), :23).

---

## 24. Metrics — the honest state, measured on the day of writing

The first table was measured in two pinned trees, each figure with the command that produced it:
the box a customer receives at tag `v1.102.0`, and the crew Studio at commit `7567d1b81`. The two
columns disagree everywhere that matters.

### The studio, counted

| What | Box | Crew Studio | Instrument |
|---|---:|---:|---|
| Studio version | v1.102.0 | v1.102.0 | `head -1 .tropo/version.md` |
| Files in the tree | 1,808 | 33,611 | `find . -type f -o -type l \| wc -l` |
| Governed records on disk | 258 | 6,358 | `ls vault/files/*.md \| wc -l` |
| Capsule definitions | 69 | 71 | `ls vault/capsules/*.capsule.md \| wc -l` |
| Tools | 144 | 144 | `ls vault/tools/*.py \| wc -l` |
| Skills | 27 | 29 | `ls vault/skills/*.md \| wc -l` |
| Playbooks | 26 | 29 | `ls vault/playbooks/*.md \| wc -l` |
| Session-agent classes | 15 | 15 | `ls vault/session-agents/*.md \| wc -l` |
| Decisions of record | 38 | 72 | `grep -m1 '^type:' vault/files/*.md \| grep -c 'type: decision$'` |
| Event streams | 0 | 457 | `ls vault/events/streams/*.jsonl \| wc -l` |
| Events on the bus | 0 | 12,186 | `cat vault/events/streams/*.jsonl \| wc -l` |
| Agents with a lineage | 0 | 9 | `ls agents/*/lineage.jsonl \| wc -l` |
| Births recorded | 0 | 438 | `cat agents/*/lineage.jsonl \| grep -c '"t": "born"'` |
| Commits | 26 | 13,873 | `git rev-list --count`, at the tag and at the commit |
| Commits since the previous edition | — | 5,835 | `git rev-list --count 51803f445..7567d1b81` |

### The row that matters most

**A customer starts at zero on every row that only use produces: streams, events, lineages and births.** The box ships the type system,
the tools and 258 records. It ships no event and no lineage. The rest of the
right-hand column was made by use, and a reader who takes the crew's numbers for
the product's overstates the files nineteenfold and the records twenty-fivefold. The previous edition gave only the crew's.

Neither column counts the index. `vault/00-index.jsonl` is a per-machine product, git-ignored in
the crew Studio (`.gitignore:6`), and is in neither tree, so no count here uses it. **Derived surfaces find things. Frontmatter and the event bus assert
them.**

### What the last eight releases cost

| Release | Founder gestures, as recorded | Lock to live | Outcome |
|---|---|---:|---|
| v1.96.0 | 10, hand-tallied, against a ratchet of 4 | 18h 36m | Shipped 2026-09-09 from the third sealed candidate |
| v1.97.0 | 3 scorecard slots of 3; not a count of interventions | 5h 58m | Shipped 2026-09-14 after a re-cut |
| v1.98.0 | 3 scorecard slots of 3; the founder's own figure is "at least fourteen" | 3h 27m | Shipped 2026-09-15 on the third promote |
| v1.99.0 | Not measured; at least 4 evidenced | 1h 36m, stamp to live | Shipped 2026-09-18 |
| v1.100.0 | Not recorded | Not recorded | Shipped 2026-09-24 with gate 2 disclosed red (`agents/metis/transfers/G145.md` (crew), :12); 28 regressions found after publication |
| v1.100.1 | 1 terminal confirmation | 39m 21s | Shipped 2026-09-24 |
| v1.101.0 | 1 terminal confirmation | 11h 37m | Shipped 2026-09-27 with the final source's suite skipped |
| v1.102.0 | 1 terminal confirmation | 11h 47m | Shipped 2026-09-30 |

Dates are UTC; figures are from the crew Studio's release records, and from scorecards and
retrospectives where a release has them. The table cannot be read down. The gesture instrument changed twice: a hand tally,
then a scorecard of three milestone slots, then from v1.100.1 a count of the confirmation typed at
publication. The clock's start moved too. Each release
declares ratchet targets, and nothing evaluates them (`f015d3a08bea` (crew), `status: new`).

### Two counts this document cannot give you

**How many founder interventions a release takes.** The v1.102 retrospective calls the complete
count "unavailable" (`f015ef4b84d9` (crew), :144).

**How many people outside the crew use a Studio.** The box says no outside customer's studio has
been upgraded and no stranger walk of it is scheduled (`KNOWN-LIMITATIONS.md:29`, `:71`). One Studio the crew does not operate,
the founder's own, has filed 41 feedback items since 2026-09-14 (`f015d3fe0957` (crew), :23).

---

## Appendix A — Diagram index

*The fifteen figures this edition ships, one row each. All fifteen were redrawn for this edition: every fact label on the previous edition's figures was checked, product facts in the v1.102.0 box and crew facts in the crew Studio, and 264 of the 834 failed. A fact on a figure that belongs to the crew Studio is labelled there. The Studio Map's renderer reads this table for the figures it embeds and their captions (`review_figures` in `vault/tools/tropo-render-studio-map.py`), and the Review's own renderer prints the same captions (`CAPTIONS` in `vault/tools/tropo-render-architecture-review.py`), so a caption changes in both places or in neither.*

| File | View |
|---|---|
| `svg/01-system-map.svg` | The nine ruled subsystems in three layers as the v1.102.0 box ships them, with the crew Studio's CI lane outside the boundary. |
| `svg/02-capsule-type-system.svg` | Capsule inheritance from core in two tiers, 69 definitions by status, the task contract, and the path from contract to validator. |
| `svg/03-vault-graph.svg` | The Vault as a graph: 258 flat files, 614 frontmatter edges by field, unshipped derived indexes, the read/write cycle, lifecycle rules. |
| `svg/04-agent-lifecycle.svg` | Born and retire behind a per-agent lock, with the session between them; compact-continue looping into the same generation; boot routing, six milestone groups, four identity shapes. |
| `svg/05-memory-architecture.svg` | Three memory scopes, the 32,768-byte index ceiling, where a fold puts what it cuts, and curation as fold-after-close with a weekly backstop. |
| `svg/08-enforcement-verification.svg` | One guard registry, its five run points, the decidable-claim ruling, and the unbuilt override log. |
| `svg/09-federation-sovereignty.svg` | Two Studios, one team vault: segment model, mount gate, publish covenant, proof record; plus identity, join, residency and merge seam by state. |
| `svg/12-two-pipeline-dag.svg` | Dev and release pipelines at v1.102.0, the half-built promotion lane between them, the removed runner, crew run counts, both closures. |
| `svg/14-event-ledger-v2.svg` | Event ledger: default single log, opt-in cutover to per-writer streams, the read union, receipts, SQLite projection; crew Studio counts. |
| `svg/15-gardener-loop.svg` | The Gardener's proposal-only loop: shipped cage, crew policy and judge cycles, human sitting, evidence-bound stamps, archive, and the unlanded v2 cure. |
| `svg/16-crew-topology.svg` | The bus, the primary and six clone folders with boots before and after the 2026-09-13 unlock; resident marker, shared-tree commits, unbuilt push/fetch. |
| `svg/17-genesis-arrival.svg` | Identity minted in the box (v1.94.0, held) against first-boot genesis; the nine arrival steps; what is proven, unproven, and not right. |
| `svg/18-release-path.svg` | The v1.102.0 release path end to end: plan, five stages, three gate run points, one typed yes, and four cured defects. |
| `svg/19-defect-families.svg` | Eight defect families with crew-recorded counts (411 instances), cure-state bars per family, and A, C and F as one condition. |
| `svg/20-identity-width.svg` | Uid width migration: shape authority, readers that turned, five 8-hex rule lines left, and the filename fork with box and crew counts. |

*Each figure sits under the heading whose number follows it: 01 → 2 · 02, 03 → 3 · 20 → 4 · 04 → 5 · 16 → 6 · 05 → 7 · 14 → 8 · 12 → 11 · 17 → 14 · 09 → 15 · 18 → 16 · 08 → 17 · 15 → 19 · 19 → 21.*
