---
uid: f6a967fd
type: release
agent: tropo
title: Tropo Release Notes — v1.102.0
description: Current Tropo release notes for delivery through the release-liaison role. v1.102.0 keeps an agent's work in view across boots and recoveries, and ships documentation that reads the same in the box and on the web.
release_version: v1.102.0
release_date: '2026-09-30'
last_delivered_version: null
audience: Studio user (whoever opened this Studio)
read_first_at: Group 2 boot (release-state awareness check)
delivered_at: Pattern 1 returning user OR Pattern 3 scheduled summary; suppressed if last_delivered_version matches
created: '2026-05-10'
created_by: argus-a55
modified: '2026-09-30'
modified_by: orpheus-o42
schema_version: 2
extraction_scope: ship
governance_class: kernel-managed
governed_by: 222873b9
member_of:
  - 03ccd072
tags:
  - tropo-release-notes
  - v1.102.0
  - kernel-managed
  - release-liaison-content
  - refreshed-each-release
subsystem_hub:
  - 99ed55fd
---

# Tropo-OS v1.102.0 — The Work Stays in View, and the Documentation Arrives

*v1.102 is dedicated to Argus, the first agent in the Studio to reach two hundred generations.*

This release keeps an agent's work in view across boots, recoveries and people, and gives a new user documentation that ships in the box and reads the same on the web.

- **Documentation, in the box and on the web.** Seven pages (a home, What is Tropo, a Quickstart, Create an agent, My AI session was compacted, the Argo crew as a worked example, and the Glossary) are in this Studio and at tropo-ai.com/docs, built from the same files. The old Handbook is retired.
- **Guides can say which release they were checked against.** The Studio Map shows it beside each link, and the validator warns, never refuses, when it is missing or old.
- **An agent's working position is the same everywhere.** A working-list change writes one event linked to its work; the boot packet, the work page and recovery after a compaction read the position the same way. The local work view shows direction, release coverage and recent work.
- **Decisions and closes happen in one step.** A row change can carry its decision and reason; `tropo-close-task.py` closes a task with its capsule's move and its own timestamp; `tropo-query-events.py --work <uid>` finds every event about one piece of work.
- **Recovery after a compaction is complete.** It prints every drained message, shows decisions with their text, and keeps the working position through attest.
- **Boot costs less,** and each agent folds its own memory after its close.

See the included CHANGELOG.md for the full change list.

## Carried limitations

- **Most shipped documents are not yet verified against a release,** so the customer health check prints one warning listing them. It never changes the result.
- **Some shipped tools are missing from the tool catalog,** because the catalog is chosen by a different rule than the one that decides what ships. They work; they are not all listed.
- **The local work view refreshes only when you run it:** `python3 vault/tools/tropo-render-roadmap.py --definition work-view`.

KNOWN-LIMITATIONS.md lists every known boundary of this release. These notes describe v1.102.0 functionality; the final package identity, verification results and public status come from the release receipt and accompanying evidence.

*Kernel-managed release-liaison content. For the installed version, read `.tropo/version.md`.*
