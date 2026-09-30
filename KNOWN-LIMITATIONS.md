# Known Limitations — read this before you evaluate

*This file exists because of a rule we hold ourselves to: declared absence costs nothing;
documented-but-broken costs everything. Everything below is a deliberate, known boundary of this
release — not a surprise you'll find on your own. If you find something broken that is NOT
listed here or documented elsewhere, that's a bug: tell us, and trust the box over the doc.*

*Every item below was re-read against the v1.102.0 tree before this edition shipped. Items that
earlier editions carried and that are now fixed were removed rather than kept with a new date.*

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
`apply` takes a full backup first, so mistakes are recoverable).

**4. The update path — rebuilt, rehearsed, and applied live once, not yet to an outside
customer's studio.** The box zip is the update image. A rehearsed upgrade on a fresh clone is
recorded, and one live studio run by Tropo's founder was upgraded with it from v1.90 to v1.96. No
outside customer's studio has been upgraded with it yet; until one has, treat the documented
apply-image procedure as the walked path.

**5. Locking your own release, and what ships.** The plan-lock tool accepts a release plan in
status `design` or `specify`; Tropo's own releases are locked from `design`. Whether an entry ships
is decided by the ship manifest, not by the entry's `extraction_scope` field: an entry can say
`ship` and still be withheld by design, and an entry can say `argo-reference` and still ship by an
explicit row. The tool catalog is still generated from `extraction_scope`, so at least one shipped
tool (`tropo-check-memory-freshness.py`) is missing from `.tropo/tool-catalog.md`, and the Studio
Map renderer has no catalog entry.

**6. Test scope.** `npm test` runs the customer validator (`tropo-test.py --warn-ok`) against your
studio. The box also carries Tropo's development test suites (`npm run test:dev`); they were
written for Tropo's own development tree, and their results are not a health check of your studio.

**7. Vendor crew records.** The ship manifest decides what leaves the authoring studio. This box
ships no studio identity of ours and none of our crew's identity records. Our crew's names do
appear in documentation prose, including the worked example of how the crew works. The two
companions it does ship, Cal and Darin, are yours, minted as identity in your studio at genesis.
If you find a record of ours that is not Cal or Darin, that is a bug: report it.

**8. Residual documentation drift.** Before the box is sealed, a gate checks that every path a
shipped instruction file tells you to open exists in the box. Even so, a doc-vs-box mismatch may
exist in prose the gate does not read. One known case: the operating principles point at an L0
project registry that does not ship. The rule when you hit one: **the box is the truth, the doc is
the bug.** Report it.

**9. Most shipped documents are not yet verified against a release.** Shipped knowledge-base
articles can now record the release they were checked against. In this box only the documents the
v1.102 documentation leg actually checked carry that stamp; the rest do not. So
`tropo-validate.py --customer` prints one WARN saying how many shipped documents are unverified or
older than the window, with the list as INFO lines. It never changes the exit code and asks nothing
of you. An unverified document is not known to be wrong; it is not yet known to be right.

**10. The local work view refreshes when you run it.** `python3 vault/tools/tropo-render-roadmap.py
--definition work-view` writes `boards/local/work.html`, the page showing each agent's next work.
Nothing in the box regenerates it automatically; the page says when it was generated, so an old
page is visible as old.

**11. No stranger walk of this box is scheduled.** Earlier releases scored a cold first-day walk
of a candidate box. This release's documentation pages were read by a non-author against the
shipped files and walked in a browser, but no end-to-end cold walk of the published box is
planned for this release.

**12. Your Studio is not a git repository, and nothing here puts it under one.** The box ships as
plain files. If you want history, branches, or a second machine, run `git init` yourself and commit;
from that moment the discipline the crew uses applies to you too, and the most useful half of it is
one line: fetch before you read, push after you land. Nothing in the Studio does this for you, and
nothing depends on it.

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
refuses and changes nothing, and editing a bound record afterwards stops event emission until the
record is restored. Without the flag: no marker, legacy mode, exactly as before. Emit's own output
prints `event_uid` only when the record carries it, and `event_uid_derived` otherwise. To see the
requests you sent that are still open, run `tropo-check-events.py --as <you> --sent`.

**16. Smaller known rough edges, none of which loses your work.**
- The first greeting on a fresh box takes longer than the thirty seconds the entry file promises:
  Po asks before setting up, then builds the index and runs genesis.
- The read observer counts the file-reader tool, not the reading: an agent that reads with shell
  commands is reported as not having read, and an agent that never opens the window reports
  nothing at all.
- The concierge never claims her own genesis placeholder, so a roster built from lineage files
  shows her model as placeholder text.
- The 500-character event body cap warns but does not refuse.
- The mint tool's help lists `--title` for note and project, but it still refuses `--title` on
  those types.
- The resident marker holds one agent, so three agents working in one folder cannot all be
  represented.

---

*Tropo-OS v1.102.0 | This file is maintained per release. An honest boundary you can plan around
beats a silent gap you discover at the worst moment.*
