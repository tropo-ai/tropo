---
uid: '<<MINT:uid>>'
type: release-board
title: "<<MINT:title>>"
owner: <<MINT:author>>
status: draft                # draft (scope not approved) | approved | shipped | stopped
release: "<!-- REQUIRED: the release this board tracks, e.g. v1.106 -->"
page_path: "<!-- REQUIRED: projects/<release-folder>/release-board.html, the rendered page Mike opens -->"
member_of:
  - "<!-- REQUIRED: uid of the release's project; a release is a project -->"
# release_plan: ''           # OPTIONAL: the release-plan uid, once one exists
# decision_list: ''          # OPTIONAL: the project's decision-list uid, once one exists
# approved_at: ''            # when status becomes approved
# approval_evidence: ''      # where Mike's scope approval is recorded: <list uid>#<row id>, a decision record uid, or a bus event id
# scope_baseline: ''         # the scope revision he approved: a release-plan version or the board's History row
# ship_evidence: ''          # when shipped: the publication record and where the ship decision is recorded
# stop_evidence: ''          # when stopped: where the stop decision is recorded
state: active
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

<!--
THIS RECORD IS THE SOURCE; THE PAGE IS DERIVED. Write the human parts here in plain
English, then render the page at page_path with the refresh-the-release-board skill.
Status lines name the record they come from and are read from it, never copied from
memory. Times are written in US Eastern for Mike, with UTC beside them.
-->

## Promise
<!-- REQUIRED: the headline (four to eight words) and one or two sentences on what the release lets a person do that they cannot today -->

## Recommendation
<!-- REQUIRED: the release owner's recommendation in one short paragraph, and one guard line: the next checkpoint and what happens if it is missed -->

## Decisions
<!-- REQUIRED: the decisions this release needs from Mike, in the order they come, one bullet each:
- Decided, <date>: <the decision>. Mike's words, verbatim, with the time in ET.
- Open, <when it is needed>: <the question>. Lean: <the owner's recommendation and why, one sentence>.
- Later, <date>: Ship it. The publish decision is Mike's.
The project's decision list, found through the project record, is the source; name it in decision_list:. A private ruling gets a permission-safe summary and a restricted reference instead of a quote. A board never broadens a project decision. -->

## The moment it earns the release
<!-- REQUIRED: one everyday example from running a company, with invented names. Four parts:
What the project says today / What arrives / What the release does / And when nothing should happen.
Avoid examples from Tropo's own machinery; a stranger should recognise the situation at once. -->

## Starting point
<!-- REQUIRED: three bullets: what already works (the shipped release), what is missing, what is broken underneath. Each names its evidence. -->

## Where this came from
<!-- REQUIRED: two or three short paragraphs, honestly: who set the direction, where the idea came from, what the backlog contributes. Say so plainly when the idea did not come from the backlog. -->

## The work
<!-- REQUIRED: one block per piece of work, numbered:
### NN. <title, as an outcome>
- Lane and order: <lane, start first / after NN> · Estimate: <days, and who estimated>
- Why: <one or two sentences>
- The result we should see: <an observable outcome>
- Status: <from the record, with the date read>
- Owners: Spec <who> · Build <who> · Independent check <who>
- Conditions for done: <bullets>
- Records: <uids> -->

## How we'll prove it
<!-- REQUIRED: three groups (it should speak up / it should stay quiet / it should stay safe), each with its cases and its bar; then how we know the test can fail (the control) and the honest limit of the claim -->

## Calendar
<!-- REQUIRED: three phases with dates and an exit line each; every date names who set it and whether it is a goal or a commitment; the checkpoint rule (for example: the date moves, the bar stays) -->

## Scope calls
<!-- REQUIRED: what is not in this release, each with one line of reason; the tradeoff in one sentence -->

## Done means
<!-- REQUIRED: three observable statements a person could check, and one line on who decides to ship -->

## Records
<!-- REQUIRED: the records behind the board, one bullet each: <uid> · <readable name> · <part of this release? which piece> -->

## History
<!-- REQUIRED: append-only, newest first; one row per material change:
| When (ET, with UTC) | Who (agent and generation) | What changed | -->
