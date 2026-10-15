# Known Limitations — read this before you evaluate

*This file exists because of a rule we hold ourselves to: declared absence costs nothing;
documented-but-broken costs everything. Everything below is a deliberate, known boundary of this
release — not a surprise you'll find on your own. If you find something broken that is NOT
listed here or documented elsewhere, that's a bug: tell us, and trust the box over the doc.*

*This edition is for v1.103.0, and every item below was re-read for it. Counts taken from a box
(items 7, 8 and 9) come from the latest engineering preview, the last box we audited, and were not
taken again on the published package. The first-use evidence in item 11 comes from a release
candidate built from earlier source than the published package. Items that earlier editions carried
and that are now fixed were removed rather than kept with a new date.*

## What this release does not do yet

**1. Federation — shipped between two, proven in rehearsal, not walked end to end by a stranger.**
Two colleagues can share one vault: one owner-signed join, an authorship-aware publish boundary,
and a merge seam wired live with a gate that can still say no. The upgrade paths were rehearsed
and recorded. We do not claim the join ceremony has been walked end to end in a shipped box with
nobody from Tropo present. Federation beyond two colleagues, cross-studio identity at org scale, is
still ahead.

**2. Central administration.** There is no org-wide dashboard, fleet view, or central audit
surface. Each studio governs itself; its audit trail lives inside it, in the event ledger under
`vault/events/` and in each release's receipt.

**3. Org-standard distribution.** There is no supported way to push a policy, template, or
standard to many studios at once. `tropo-apply-image.py` updates one studio at a time; always
read its `plan` output before `apply` (a plan proposing large deletions deserves a second look —
`apply` first backs up every file it is about to change, so mistakes are recoverable).

**4. The update path — rebuilt, rehearsed, and applied live to one studio of our own, not yet to
an outside customer's studio.** The box zip is the update image. A rehearsed upgrade on a fresh
clone is recorded, and one live studio run by Tropo's founder was upgraded with it from v1.90 to
v1.96 and then to v1.102. No outside customer's studio has been upgraded with it yet; until one
has, treat the documented apply-image procedure as the walked path. Two things are new in this
release and have the same limit: Step 9 of the update walk, three short exercises on a disposable
copy of the upgraded Studio, and the one-command check `tropo-post-upgrade-diagnostic.py`.

**5. Locking your own release, and what ships.** The plan-lock tool accepts a release plan in
status `design` or `specify`; Tropo's own releases are locked from `design`. Whether an entry ships
is decided by the ship manifest, not by the entry's `extraction_scope` field: an entry can say
`ship` and still be withheld by design, and an entry can say `argo-reference` and still ship by an
explicit row. The tool catalog (`.tropo/tool-catalog.md`) is generated from that same ship list.
The skill and session-agent catalogs are still generated from `extraction_scope`, so either can
differ from what ships.

**6. Test scope.** `npm test` runs the customer validator (`tropo-test.py --warn-ok`) against your
studio. The box also carries Tropo's development test suites (`npm run test:dev`); they were
written for Tropo's own development tree, and their results are not a health check of your studio.
In this release, eight of the 29 tests in `vault/tools/tests/test_rule_trigger_f015dcf61b39.py`
fail for that reason: they compare against our Studio memory, which changed after they were written.

**7. Vendor crew records.** The ship manifest decides what leaves the authoring studio. This box
ships no studio identity of ours and none of our crew's identity records. Our crew's names do
appear in documentation prose, including the worked example of how the crew works. The two
companions it does ship, Cal and Darin, are yours, minted as identity in your studio at genesis.
Earlier boxes, through v1.102.0, carried three of our crew's history records by mistake, although
this item said none shipped; this box does not, and an upgrade removes them. In the latest
engineering preview, seven older design and specification records of ours still ship as reference.
If you find an identity record of ours that is not Cal or Darin, that is a bug: report it.

**8. Residual documentation drift.** Before the box is sealed, a gate checks that every path a
shipped instruction file tells you to open exists in the box. Even so, a doc-vs-box mismatch may
exist in prose the gate does not read. One known case: the operating principles point at an L0
project registry that does not ship. This release sorted every reference in the shipped how-tos
and articles that resolves to nothing in the box, and corrected the ones that were ours. What was
left in the latest engineering preview, the last box we audited: 41 that still send a reader to something the box does not have, 37 links to records only our own
Studio holds, and 10 not yet checked. The Architecture Review is not in that count; it describes
our Studio and cites its records on purpose. The rule when you hit one:
**the box is the truth, the doc is the bug.** Report it.

**9. Most shipped documents are not yet verified against a release.** Shipped knowledge-base
articles can now record the release they were checked against. In the latest engineering preview,
the last box we audited, 9 of the 64 shipped how-tos and articles carry that stamp,
eight for v1.102.0 and one for an earlier release; the other 55 do not. So
`tropo-validate.py --customer` prints one WARN saying how many shipped documents are unverified or
older than the window, with the list as INFO lines. It never changes the exit code and asks nothing
of you. An unverified document is not known to be wrong; it is not yet known to be right.

**10. The local work view refreshes when you run it.** `python3 vault/tools/tropo-render-roadmap.py
--definition work-view` writes `boards/local/work.html`, the page showing each agent's next work.
Nothing in the box regenerates it automatically; the page says when it was generated, so an old
page is visible as old.

**11. First-use evidence comes from a release candidate, not the published package.** One joined
encounter, an upgrade and a fresh install, was run on a candidate box. The published package is
built afterwards from later source, which includes a fix made during the encounter.
- **The upgrade.** A published v1.102.0 Studio, given an agent with three memory pins and a work
  item, was upgraded to the candidate. Every memory file was byte-equal across the upgrade. The
  agent retired, its memory folded without loss, and a successor on a small model booted and named
  its work item and all three pins. The post-upgrade diagnostic's three exercises read UNAVAILABLE
  in that walk, because the test agent had no identity record; the diagnostic has not yet run on a
  real customer upgrade.
- **The fresh install.** A new Studio's first agent was booted cold by a small model. One boot
  skipped the Studio's standing directives, because the step that reads them named only the memory
  file. After that step named both reads, three of three fresh boots carried the current directive
  and none quoted a superseded one. In the same encounter, a first agent worked with people: it kept two records for
  two people with the same name apart, offered a similar name as a guess and not a match, recorded a
  meeting and a task, and produced a briefing that names a basis for each statement and says what is
  unknown. It asked once before writing the task (item 17).

Separately, eight shipped documents were each followed cold by a small model in a scratch Studio
made from a candidate box, and the Architecture Review was read cold once; what they found was
filed.

**12. Your Studio is not a git repository, and nothing here puts it under one.** The box ships as
plain files. If you want history, branches, or a second machine, run `git init` yourself and commit;
from that moment the discipline the crew uses applies to you too, and the most useful half of it is
one line: fetch before you read, push after you land. Nothing in the Studio does this for you, and
nothing depends on it. The box does ship a `.gitignore` that keeps machine-scope files (per-machine
indexes, flags, locks) out of your first commit, and on an upgrade
`python3 vault/tools/tropo-git-defaults.py --template <new box>/.gitignore` shows the default
rules yours is missing; add `--apply` and it appends them without changing a line you wrote.

**13. Your founder principal is minted with a default accountability scope.** When you mint
yourself as founder at arrival, the record's accountability-scope section is filled with a default
sentence (signoff on locks and ratifications, the retirement signal, approval of agent scope changes
and new agents, acceptance of governance changes). It is yours to edit.

**14. The memory-surface rename has not shipped.** The planned rename of the live memory files to
`memory.md` and `memories.jsonl` at both scopes is not in this release; the shipped surfaces keep
their current names, and every shipped reader agrees with them.

**15. Answered-state on the bus needs a one-time step in a fresh Studio.** `tropo-check-events.py`
decides whether a `reply_required` request has been answered by keying on each event's `event_uid`.
By default a fresh Studio stays on the legacy event ledger, where no event carries one, so a reply
sent without `--final` is treated as terminal and `--not-final` has no effect. That default is
unchanged, and nothing switches it for you. You can close this for your own Studio, once, by naming
three of its own records in `vault/files/` (the dev-spec, test-spec and audit you choose to bind):

    python3 vault/tools/tropo-mint-id.py --kind studio --cutover-evidence <dev-uid>,<test-uid>,<audit-uid>

That writes `.tropo/event-streams-v2.enabled`, bound to those records' exact bytes and to your legacy
event log as it stands, and every later event carries an `event_uid`. It works on a plain-files
Studio and on a Git checkout (commit the three records first there). It is one-time: a second run
refuses and changes nothing. Editing a bound record afterwards does not stop events: each emit warns
that the record changed and still writes, and the validator reports an error until the record is
restored. Without the flag: no marker, legacy mode, exactly as before. Emit's own output
prints `event_uid` only when the record carries it, and `event_uid_derived` otherwise. To see the
requests you sent that are still open, run `tropo-check-events.py --as <you> --sent`.

**16. A private record cannot yet be included in a publish in one step.** What you import is
marked `extraction_scope: private` by default. Publishing to a team vault holds private records
back and prints a warning that names each one. That is the whole of it for now: there is no flag
that says "include this one".

**17. Smaller known rough edges, none of which loses your work.**
- The first greeting on a fresh box takes longer than the thirty seconds the entry file promises:
  Po asks before setting up, then builds the index and runs genesis.
- The read observer counts the file-reader tool, not the reading: an agent that reads with shell
  commands is reported as not having read, and an agent that never opens the window reports
  nothing at all.
- The concierge never claims her own genesis placeholder, so a roster built from lineage files
  shows her model as placeholder text.
- The 500-character event body cap warns but does not refuse.
- A note or a project cannot be given a title at the mint: the mint tool refuses `--title` on those
  types.
- The resident marker holds one agent, so three agents working in one folder cannot all be
  represented.
- `tropo-backfill-styles.py` cannot start: it imports a module the box does not carry.
- A briefing from `tropo-people.py brief` does not read the **Who** section of a person or company
  record, so it shows the name and no more under that heading.
- The check on the definition of a record type of your own names each part still unfilled and a
  required section you deleted, with one exception: it does not notice a deleted **State Machine**
  section.
- A first agent made with the shipped agent-creation skill asks once before it writes a person,
  interaction or task record. Its charter limits its writes to its own folder and `vault/events/`,
  and the people tools write to `vault/files/`. Say yes and it proceeds.

**18. A conversion that fails part-way can leave index rows behind.** `tropo-convert-notes.py`
cleans up after a failed run: it puts back what it changed and removes the records it had created.
In two cases it cannot remove their index rows: when another writer's uncommitted file is in the
way, and when a record it put back sits outside a governed folder. It then says the rows remain
and names the remedy. It does not claim a clean rollback.

**19. Nothing reads a mailbox or a calendar.** The people, company and interaction records come
from you or your agent, from a draft made out of a document already in your Studio, or from older
notes you convert. Every draft is marked unverified until you confirm it.

---

*Tropo-OS v1.103.0 | This file is maintained per release. An honest boundary you can plan around
beats a silent gap you discover at the worst moment.*
