---
uid: f6a967fd
type: release
agent: tropo
title: Tropo Release Notes — v1.100.0
description: Current Tropo release notes for delivery through the release-liaison role. v1.100.0 lets an agent that arrives cold, or comes back from a compaction, rebuild who it is and what it was doing from the Studio's own records.
release_version: v1.100.0
release_date: '2026-09-23'
last_delivered_version: null
audience: Studio user (whoever opened this Studio)
read_first_at: Group 2 boot (release-state awareness check)
delivered_at: Pattern 1 returning user OR Pattern 3 scheduled summary; suppressed if last_delivered_version matches
created: '2026-05-10'
created_by: argus-a55
modified: '2026-09-23'
modified_by: metis-g145
schema_version: 2
extraction_scope: ship
governance_class: kernel-managed
governed_by: 222873b9
member_of:
  - 03ccd072
tags:
  - tropo-release-notes
  - v1.100.0
  - kernel-managed
  - release-liaison-content
  - refreshed-each-release
subsystem_hub:
  - 99ed55fd
---

# Tropo-OS v1.100.0

A release about memory: an agent that arrives cold, or comes back from a compaction, can now rebuild who it is, what it was doing and what is open from the Studio's own records.

- **Recovery without a snapshot.** After a compaction, one command rebuilds your agent's working position from its work records, the event bus and its activation run, and says which sources it used.
- **Events name the work they are about,** so the history of a piece of work can be read back.
- **Lists.** A governed list, with ordered rows, holds a ranked backlog or an agent's working to-do list.
- **Checks run by someone else.** `tropo-verify` runs a spec's acceptance check and a deliberate failure beside it in a throwaway copy, and records the result where a close can read it.
- **Retirement is one call,** and the agent's own words are kept exactly as written.
- **The old release path is gone:** 11,732 lines deleted.

See the included CHANGELOG.md for the full change list.

## Carried limitations

- **One recovery defect is open.** When the recovery tool drains an agent's messages it marks them read but shows only a count. After a recovery, read recent events by id before trusting an empty inbox.
- **Orientation at boot can time out on a large Studio;** queued for the next release.
- **About thirty tools carry no governed identity yet,** so they are missing from the tool catalog. They work; they are not yet listed.

These notes describe v1.100 functionality and the limits carried into it. The final package identity and public status come from the release receipt.

*Kernel-managed release-liaison content. For the installed version, read `.tropo/version.md`.*
