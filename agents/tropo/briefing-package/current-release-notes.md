---
uid: f6a967fd
type: release
agent: tropo
title: Tropo Release Notes — v1.101.0
description: Current Tropo release notes for delivery through the release-liaison role. v1.101.0 records tool use, separates durable health findings, carries full-suite evidence with releases and closes records from verified publication.
release_version: v1.101.0
release_date: '2026-09-26'
last_delivered_version: null
audience: Studio user (whoever opened this Studio)
read_first_at: Group 2 boot (release-state awareness check)
delivered_at: Pattern 1 returning user OR Pattern 3 scheduled summary; suppressed if last_delivered_version matches
created: '2026-05-10'
created_by: argus-a55
modified: '2026-09-26'
modified_by: metis-g146
schema_version: 2
extraction_scope: ship
governance_class: kernel-managed
governed_by: 222873b9
member_of:
  - 03ccd072
tags:
  - tropo-release-notes
  - v1.101.0
  - kernel-managed
  - release-liaison-content
  - refreshed-each-release
subsystem_hub:
  - 99ed55fd
---

# Tropo-OS v1.101.0

This release makes tool use, health and release evidence visible in the Studio's own records.

- **Tool use is recorded** through correlated begin/end calls in append-only writer shards, with shared source records and honest coverage limits. Run `python3 vault/tools/tropo-drain-tool-telemetry.py report` to read the usage picture.
- **Health reports separate durable findings from live state and calendar effects.** Full output shows uncapped lists; the existing debt gate uses the durable component and preserves the last valid baseline when measurement is incomplete.
- **The complete suite evidence travels with each release candidate.** Verification and publication read the same retained results, including failures, skips and unknowns.
- **Verified publication completes its records.** Closeout is idempotent, works from portable receipt evidence and records timing and confirmation metrics without another publication.
- **The shared activation and recovery protocol directs each agent to its persistent working list,** keeping unfinished work, notes, dependencies and completed history across generations.

See the included CHANGELOG.md for the full change list.

## Carried limitations

- **One recovery defect is open.** When the recovery tool drains an agent's messages it marks them read but shows only a count. After a recovery, read recent events by id before trusting an empty inbox.
- **Orientation at boot can time out on a large Studio;** this remains open in v1.101.
- **About thirty tools carry no governed identity yet,** so they are missing from the tool catalog. They work; they are not yet listed.

Tool usage coverage and source attribution remain explicit, and the usage-led code review follows after a qualified telemetry week. These notes describe v1.101.0 functionality and the limits carried into it. The final package identity, verification results and public status come from the release receipt and accompanying evidence.

*Kernel-managed release-liaison content. For the installed version, read `.tropo/version.md`.*
