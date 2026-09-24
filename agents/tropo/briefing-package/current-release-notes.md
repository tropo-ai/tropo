---
uid: f6a967fd
type: release
agent: tropo
title: Tropo Release Notes — v1.100.1
description: Current Tropo release notes for delivery through the release-liaison role. v1.100.1 repairs retirement verification, release sanitation, shipped helper defaults and backlog portability, with independently checked regression tests.
release_version: v1.100.1
release_date: '2026-09-24'
last_delivered_version: null
audience: Studio user (whoever opened this Studio)
read_first_at: Group 2 boot (release-state awareness check)
delivered_at: Pattern 1 returning user OR Pattern 3 scheduled summary; suppressed if last_delivered_version matches
created: '2026-05-10'
created_by: argus-a55
modified: '2026-09-24'
modified_by: metis-g146
schema_version: 2
extraction_scope: ship
governance_class: kernel-managed
governed_by: 222873b9
member_of:
  - 03ccd072
tags:
  - tropo-release-notes
  - v1.100.1
  - kernel-managed
  - release-liaison-content
  - refreshed-each-release
subsystem_hub:
  - 99ed55fd
---

# Tropo-OS v1.100.1

This patch repairs problems found by regression testing after v1.100.

- **Retirement rehearsal recognizes completed closes** while still refusing unfinished required practices.
- **Release sanitation handles inline YAML comments** without rewriting unrelated template bytes.
- **New Studios receive current helper-dispatch instructions:** standing permission and an explicit model sized to each job.
- **The backlog tool ships portably** and requires the UID of your Studio's ledger. Backlog and evidence tools use the shared identifier rules.
- **The regression fixtures exercise adopted contracts**, and the retirement-diagnostic tests load independently inside the package. Boot's run-record identity is documented and tested without changing its runtime behavior.

See the included CHANGELOG.md for the full change list.

## Carried limitations

- **One recovery defect is open.** When the recovery tool drains an agent's messages it marks them read but shows only a count. After a recovery, read recent events by id before trusting an empty inbox.
- **Orientation at boot can time out on a large Studio;** queued for the next release.
- **About thirty tools carry no governed identity yet,** so they are missing from the tool catalog. They work; they are not yet listed.

These notes describe v1.100.1 functionality and the limits carried into it. The final package identity, verification results and public status come from the release receipt and accompanying evidence.

*Kernel-managed release-liaison content. For the installed version, read `.tropo/version.md`.*
