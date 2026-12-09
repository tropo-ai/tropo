---
uid: f6a967fd
type: release
agent: tropo
title: Tropo Release Notes — v1.105.0
description: "v1.105.0 keeps decisions current: new information is checked against a project's decisions, and the decision's owner approves any change."
release_version: v1.105.0
release_date: '2026-12-09'
last_delivered_version: null
audience: Studio user (whoever opened this Studio)
read_first_at: Group 2 boot (release-state awareness check)
delivered_at: Pattern 1 returning user OR Pattern 3 scheduled summary; suppressed if last_delivered_version matches
created: '2026-05-10'
created_by: argus-a55
modified: '2026-12-09'
modified_by: metis-g161
schema_version: 2
extraction_scope: ship
governance_class: kernel-managed
governed_by: 222873b9
member_of:
  - 03ccd072
tags:
  - tropo-release-notes
  - v1.105.0
  - kernel-managed
  - release-liaison-content
  - refreshed-each-release
subsystem_hub:
  - 99ed55fd
---

# Tropo-OS v1.105.0 — Keep Decisions Current

When new information reaches a project, Tropo shows which decision it affects, quotes the line that matters, and asks the decision's owner to approve a change. Nothing changes until that person says yes.

- **See what has been checked.** A file you bring into a project shows as unchecked, checked or unreadable. A file that changes nothing is marked checked, so “nothing changed” never looks like “nobody looked.”
- **A proposal is not a change.** The proposed change sits beside the decision with the line that prompted it. The decision stays in force until its owner decides.
- **The owner decides, by name.** Approving replaces the decision in one step and keeps the evidence attached. Declining keeps the old decision and records why. A wrong name is refused and nothing changes.
- **Old news stays quiet.** The date of a pasted email or transcript is read, so an old email cannot overturn a newer decision. A proposal from a source older than the decision carries a warning.
- **Transcripts can propose new decisions.** A meeting transcript where a choice was made proposes a new decision for its owner, quoting that moment. Action items stay with tasks.

Several agents can write to a project's decision list at once without losing an update. A transcript dropped in a project's inbox is filed when you next talk to Po, and a file placed in a project folder by hand is named with the command that files it. An existing v1.104 Studio gets this release's updates through its own agent, which shows every edit in full, asks once and changes nothing else.

*Kernel-managed release-liaison content. For the installed version, read `.tropo/version.md`.*
