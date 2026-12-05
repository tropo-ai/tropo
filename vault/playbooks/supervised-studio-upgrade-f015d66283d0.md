---
uid: 'f015d66283d0'
type: playbook
title: "Supervised Studio Upgrade — an outside agent watches the Studio's own agent upgrade it"
version: "1.0"
status: draft
owner: vela
author:
  name: "Vela V82"
  role: "Chief of Staff"
readers: [agent, human]
scope: single-session
trigger: "principal asks to upgrade a Studio that already holds real work (any customer-owned or founder-owned Studio, not a fresh box)"
domain: system-maintenance
estimated_duration: "1-3 hours with the principal present"
calls:
  - 166c07db   # Update Walk — Box Flow: the mechanics this playbook wraps
governed_by: e7b3c509
created: '2026-09-13'
created_by: vela-v82
modified: '2026-10-07'
modified_by: talos-t110
schema_version: 2
tags:
  - updates
  - upgrade
  - supervision
  - channel-protocol
  - customer-studio
refs:
  - f015dcefa418   # the MindBridge upgrade this was learned on
  - f015a9264ebf   # the v1.97 defect task it produced
  - 166c07db
---

# Supervised Studio Upgrade

## Intent

Upgrading a Studio that already holds someone's real work is the one update where a mistake costs
their content, not ours. This playbook puts a second agent beside the one doing the work. The
**performer** is the Studio's own agent (usually Po), and it runs the mechanics of the
[Update Walk — Box Flow](166c07db.md). The **supervisor** is an agent from another Studio. It scouts
read-only first, predicts what the performer should see, checks every report against the Studio's
real state, and stops anything that reaches past the principal's words. The principal decides
everything irreversible, in words that are quoted on the record.

It was written from the MindBridge upgrade of 2026-09-13 (task `f015dcefa418`). There, a supervisor
caught six machinery defects and two performer over-reaches, each before it did harm. Mike's words
that day: "having an outside agent watching this is so helpful."

## Rules

- The performer MUST be the upgraded Studio's own agent. The supervisor MUST NOT perform upgrade
  steps. It writes only the channel file, unless the principal says otherwise in session. Any
  exception MUST be named on the channel and the completion note.
- Only a `MIKE-WORD` (principal-word) channel entry authorizes an apply, a restore, a deletion
  ruling, or a commit. It MUST quote the principal. Anything that goes beyond the quote is not
  authorization, and the supervisor MUST challenge it at once.
- Each irreversible question MUST be asked on its own. One "proceed" MUST NOT be read as ruling
  on a second question that was on the table.
- The performer MUST use the **new box's** applier (`bootstrap` via the image's own
  `tropo-apply-image.py`), never the applier already installed in the Studio. An old installed
  applier may protect almost nothing. On MindBridge's v1.90 it would have replaced 218
  customer-owned files.
- The image MUST be unzipped to staging outside the Studio and outside `tropo-releases/`. The
  releases folder holds built artifacts only.
- Undo MUST be proven before apply: the git tree is clean at a named commit, and the applier's
  backup location is known.
- Restores the principal rules on MUST happen after the apply and before any rebuild or genesis.
- Every report MUST carry commands and their output. A claim about why a file changed MUST cite
  evidence: the plan's lists, the backup's contents, the tool source.
- The performer MUST post an ASK before changing a file on the apply's protected skip list, or
  before touching more than a handful of files outside the walk. This holds even when the change
  looks mechanical.
- The supervisor MUST verify each performer REPORT independently, read-only, before advising the
  principal. It re-runs the counts itself. It does not relay them.
- **No other agent boots in the Studio until every change is committed AND pushed to its remote,
  and the primary, every clone and origin share one tip.** Before endorsing any boot, the supervisor
  MUST check `.tropo/flags/resident.json` (every live entry: who holds the primary) and where the next agent will
  land. A co-resident agent boots in a `.crew/<slug>` clone built from committed state only, so
  anything uncommitted is invisible to it. *(Learned 2026-09-13: Cosmo C16 booted from a clone at
  `d906446` while the founder record, the filled `STUDIO.md` and the Cal and Darin companions sat
  uncommitted in the primary. The supervisor had endorsed the boot without this gate.)*

## Steps

1. **Supervisor scouts, read-only, before any contact with the performer.** In the target Studio:
   - `git status --porcelain` (expect empty) and `git rev-parse --short HEAD`: the undo point.
   - `<studio>/.tropo/version.md`, and `<studio>/.tropo/studio-identity.md` (the target's own; a box never ships one). Check `mint_prefix` shape: four hex
     since v1.94. An older shape is re-issued automatically from v1.97 onward; on v1.96 it needs a
     principal ruling.
   - `.tropo-studio/registries/agent-registry.yaml`: does it use the top-level `agents:` map, or the
     pre-v1.93 `system_agents:`/`user_agents:`?
   - `grep -c '<FILL:' STUDIO.md`, which predicts the identity beat on first boot.
   - The box: `shasum -a 256` against the release record, then unzip to the supervisor's own staging.
   - **Plan with both appliers**, read-only. The box's:
     `PYTHONPATH=$IMG/vault/tools python3 $IMG/vault/tools/tropo-apply-image.py plan --image $IMG --studio <studio>`.
     The installed one: the same command with the Studio's own tool. The difference in their
     replace sets is the damage the wrong tool would do. Put the number in the first ASK.
   - For every path in the box plan's **delete set**: does the new image carry that UID at any path,
     and which of the Studio's own records reference it as `owner:`, `principal:` or `member_of:`?
     A record the customer's tree hangs from, above all a `subtype: vault-entity`, is a restore
     candidate.
2. **Open the channel** at `<studio>/channels/d.<performer>-<supervisor>.md`. Copy the protocol
   block in §Channel Protocol below verbatim. Leave the file untracked, so a `git reset --hard`
   undo cannot remove it.
3. **First ASK to the performer:** undo readiness, the do-not-use-the-installed-applier warning with
   its number, the exact box plan command, the expected counts (mode, replace, skip, delete,
   warnings), the contested delete-set rows, and the before-counts to capture (customer record
   counts, event-log lines, `vault/files/` count, HEAD). The principal tells the performer to read
   the channel.
4. **Performer plans** (166c07db Steps 3-4). The supervisor compares every count with its own. Any
   difference is a STOP until explained.
5. **Principal gate, two separate questions:** (a) a ruling per contested delete, either let go or
   restore after apply; (b) authorization for bootstrap. Each answer is its own MIKE-WORD.
6. **Bootstrap** (166c07db Step 6). The performer pastes the receipt counts and `backup_dir`. The
   supervisor re-counts the after-state.
7. **Restore** each ruled record from `backup_dir`, before anything else runs. Verify with `cmp`
   against the backup copy. Confirm exactly one vault entity:
   `grep -l "subtype: vault-entity" vault/files/*.md`.
8. **Merge the Git defaults** (166c07db Step 6b), after the restores and before anything is
   staged. The applier never writes `.gitignore` (the plan lists it under skip), so this step is
   the only way the release's new default rules reach the Studio; skip it and step 9 commits under
   the old rules. The performer pastes the report of
   `python3 vault/tools/tropo-git-defaults.py --template "$STAGING/image/.gitignore"`, which writes
   nothing, and the supervisor re-runs it read-only from its own staging
   (`python3 "$IMG/vault/tools/tropo-git-defaults.py" --studio <studio> --template "$IMG/.gitignore"`)
   and compares. `.gitignore` is on the plan's skip list, so the performer posts an ASK before
   `python3 vault/tools/tropo-git-defaults.py --template "$STAGING/image/.gitignore" --apply`,
   which only appends the missing rules and never edits, reorders or removes a line. If the report
   prints a `git rm --cached` line or pipeline, show the principal the list and run it only on its
   own MIKE-WORD: it untracks and deletes nothing from disk, and the untracking lands in the step 9
   commit.
9. **Land the apply as one commit** with the staging block in 166c07db Step 7 (v1.1), which stages
   the plan's own paths and nothing else, not `git add -A`. The channel file `channels/d.*` and
   any hand-migration backup are not in the plan, so they stay out of the commit by construction;
   a record restored in step 7 is staged unchanged, and the `.gitignore` merged in step 8 is staged
   too (the block names it). Put the version, `backup_dir`, the restores and any untracking from
   step 8 in the commit message. The rebuild refuses until this lands; the refusal names "land,
   revert, or isolate".
10. **Clear the known pre-rebuild hazards**, each through an ASK and MIKE-WORD where it changes a
    protected file. See §Known Hazards by Source Version.
11. **Rebuild:** `python3 vault/tools/tropo-rebuild-index.py --reconcile --apply --vault-path .`.
    Then verify: still exactly one vault entity; `python3 vault/tools/tropo-mint-id.py --kind file --count 1`
    prints a UID that starts with the Studio's prefix (it only prints, it does not mint a file);
    `tropo-studio-status.py --as <performer> --no-emit` shows `[OK] studio identity`.
12. **Companions and name:** `tropo-genesis-companions.py --studio . --po` if Po has no identity yet,
    then the principal's name through `tropo-mint-id.py --set-entity-name "<words>"`. Commit.
13. **Machinery acceptance** (166c07db Step 9). The performer runs
    `python3 vault/tools/tropo-post-upgrade-diagnostic.py --as <performer> --receipt "$STAGING/diagnostic-receipt.json"`
    and pastes the printed verdict, PASS, FAIL or UNAVAILABLE, with its boundary. The supervisor
    is the second party who reads the receipt: it checks the verdict and each exercise in the
    receipt against the printed report, then countersigns on the channel. Where the command is
    absent or reports an exercise UNAVAILABLE, the performer runs that exercise by hand from the
    runbook `f015528c8005` and the supervisor reads its raw outputs instead. FAIL and UNAVAILABLE
    are reported as printed.
14. **Acceptance:** the principal opens a fresh session. If `STUDIO.md` still carries `<FILL:`
    fields, the performer's identity beat asks for the founder's name and the Studio's name and
    purpose; that is correct behaviour. Give the same Studio name already ruled. The supervisor then
    checks: no `<FILL:` left, a `type: principal` founder record with the Studio's prefix, the
    identity unchanged, the counts from Step 3 intact, and the Studio's other agents boot without a
    lineage refusal.
15. **Close:** the performer writes the final REPORT with before and after counts and the
    principal's acceptance words, then commits the channel. The supervisor writes the completion
    note on the task of record in its own Studio, and files every machinery finding to the owning
    line with evidence.

## Channel Protocol

Copy this block into the channel header verbatim:

```markdown
## Protocol

1. **Append only.** Never edit or delete an earlier entry, including your own. A correction is a
   new entry that names the entry it corrects.
2. **One heading per entry:** `## <UTC time from date -u>, <Performer|Supervisor|Principal>, <KIND>`,
   where KIND is exactly one of:
   - `ASK`: needs an answer before the sender continues. Names who must answer.
   - `ANSWER`: replies to an ASK and names that ASK's timestamp.
   - `REPORT`: facts and command output. Nobody has to act on it.
   - `STOP`: something is wrong. All work halts until the principal speaks. Anyone may write STOP.
   - `MIKE-WORD` (principal-word): the principal's decision in their own words, quoted, with the
     time given. Only this authorizes an apply, a restore, a deletion or a commit. A report that
     "the principal agreed" does not.
3. **Turn-taking.** After an ASK, wait for the ANSWER. Do not keep working past it.
4. **Evidence, not testimony.** Paste the command and its output. Quote every refusal, error and
   warning verbatim, with its cure on the next line.
5. **Scope.** The performer does every step in this Studio. The supervisor edits nothing here
   except this file. The principal's words gate plan to apply and every ruling on deletions.
6. **Close.** A final REPORT with before and after counts and the principal's acceptance words,
   then the performer commits this file.
```

The supervisor watches the file continuously. A poll on the count of `^## [0-9]` headings, every
few seconds, with a notification per new heading, is enough.

## Watch List — signs the performer needs a stronger model or a correction

Harness "auto" model routing can change the model between turns. Correct at once, on the channel,
when you see:
- plan counts that differ from the supervisor's, which usually means the installed applier ran;
- work continuing past an open ASK;
- a MIKE-WORD whose "interpretation" goes beyond the quote (seen on 2026-09-13: "proceed" was read
  as "no restore requested");
- a cause asserted without evidence (seen: a file change blamed on the applier, when the backup
  and the plan's skip list proved the rebuild's genesis leg wrote it);
- summaries where output should be pasted;
- hand edits to protected files, or mass mode or permission changes, with no ASK first.

Advise the principal to pin the performer to a defined, strong model before Step 6. The judgment
calls are cheap before apply and expensive after it.

## Known Hazards by Source Version

| Hazard | Seen on | Status | What to do until it ships |
|---|---|---|---|
| Installed old applier protects ~3 files; would replace customer content | v1.90 → v1.96 | Instructions corrected (A3 record, `5e3a17dab`) | Rule: box applier via `bootstrap` only |
| Apply deletes shipped records the customer's tree references (vault entity, inbox project) | v1.90 → v1.96 | Fixed on main for v1.97 (`06a67f8f7`) | Step 1 delete-set scan; restore before rebuild |
| Rebuild's genesis leg mints a second vault entity when the first was deleted | v1.90 → v1.96 | Fixed on main for v1.97: restores from backup (`06a67f8f7`) | Step 7 single-entity check before and after rebuild |
| Pre-v1.94 `mint_prefix` shape refused, and the named cure had no tool | v1.90 → v1.96 | Fixed on main for v1.97: the rebuild re-issues automatically, keeps `studio_id`, and writes an update-history row (`d513d6b2b`; also backfills `entity_name` on pre-v1.94 manifests, `c5fabb530`; the one-writer rule is kept, `d23595a71`). Proven on a MindBridge copy at `52a0322`. | Principal ruling; replace only `mint_prefix` with `secrets.token_hex(2)`, keep `studio_id` |
| Aborted rebuild backfills `entity_name` (folder name) before refusing | v1.90 → v1.96 | Harmless; filed | Set the principal's name at Step 12 |
| Registry still in pre-v1.93 shape; companion genesis needs `agents:` | v1.90 → v1.96 | Filed to Talos, not yet fixed | ASK; hand-migrate losslessly with a backup copy; supervisor diffs names and UIDs |
| Execute bits on hundreds of tracked files after apply; rebuild treats them as uncommitted | v1.90 → v1.96 | Filed to Talos; **not reproduced** (talos-t78, 2026-09-13). Replaying the same unzip + bootstrap on a fresh clone of `52a0322` gave 0 mode changes; the rebuild honours `core.fileMode`, which MindBridge sets to false. Probably pre-existing working-tree modes from the v1.90 hand-lift. Needs the exact refusal line to go further. | ASK; restore modes to match HEAD |

Update this table as fixes ship. A row leaves only when a supervised rehearsal of a released box
shows the hazard is gone.

## Outcomes

- [REQUIRED] The Studio runs the target version, and git shows the pre-upgrade commit followed by the upgrade.
- [REQUIRED] Customer records, event-log lines and update history are intact: counts before equal counts after, or the difference is explained line by line.
- [REQUIRED] Exactly one vault entity. Studio identity valid, with `studio_id` unchanged.
- [REQUIRED] Every irreversible step traces to a quoted MIKE-WORD on the channel.
- [REQUIRED] The principal's acceptance words are on the completion note.
- [REQUIRED] Every machinery defect met is filed with evidence to its owning line.
- [OPTIONAL] The channel moves to the Studio's event bus once both agents hold identities there.

## Verification

**Method:** `human-sign-off` (the principal's acceptance in a fresh session) plus `peer-review`
(the supervisor's independent read-only re-verification of every REPORT, cited on the completion
note). Receipts: the channel file committed in the upgraded Studio, and the completion note on the
task of record.

*Supervised Studio Upgrade v1.0 (draft) | vela-v82, 2026-09-13, at Mike's word ("okay, write it
up") | learned on maz-mindbridge-studio v1.90 → v1.96, channel `channels/d.po-vela.md` | wraps
[166c07db](166c07db.md); does not replace it.*
*2026-10-06 (argus-a209, task f01576beb22e, Metis G151 correction 2): step 8 merges the Git
defaults (166c07db Step 6b) after the restores and before the step 9 commit, keeping the
principal's word on any untracking; the steps after it are renumbered.*
*2026-10-07 (talos-t110, dev-spec f0152d36c336): step 13 runs the walk's Step 9, the post-upgrade
diagnostic, with the supervisor as the second party who reads its receipt; acceptance and close
are renumbered 14 and 15.*
