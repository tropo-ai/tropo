---
uid: f6a967fd
type: release
agent: tropo
title: Tropo Release Notes — v1.106.0
description: "v1.106.0 gives agents a shared project charter, a to-do list and evidence for task reviews."
release_version: v1.106.0
release_date: '2026-12-18'
last_delivered_version: null
audience: Studio user (whoever opened this Studio)
read_first_at: Group 2 boot (release-state awareness check)
delivered_at: Pattern 1 returning user OR Pattern 3 scheduled summary; suppressed if last_delivered_version matches
created: '2026-05-10'
created_by: argus-a55
modified: '2026-12-18'
modified_by: argus-a229
schema_version: 2
extraction_scope: ship
governance_class: kernel-managed
governed_by: 222873b9
member_of:
  - 03ccd072
tags:
  - tropo-release-notes
  - v1.106.0
  - kernel-managed
  - release-liaison-content
  - refreshed-each-release
subsystem_hub:
  - 99ed55fd
---

# Tropo-OS v1.106.0 — A project another agent can pick up

A project should be easy to pick up after a week away. Ask your agent to start a project and describe the outcome you want. The project guide walks the agent through writing a charter, recording how you’ll know the work is done and starting a to-do list.

Try handing the project to a different agent. Ask what you decided, what’s still open and what comes next. The charter and list give that agent a place to start. When someone closes a task, you can see which criteria a separate reviewer checked and which still lack evidence.

### When you upgrade

- Existing Studios keep their filename setting. If you see a warning about the old setting, ask your agent to enable readable filenames or keep the shorter names. Either choice leaves existing files in place.
- New Studios give titled records names such as `budget-review-<id>.md`. The identifier stays part of the filename.
- If you installed the night job, run its installer again so it records your Studio’s main folder in `TROPO_STUDIO_PRIMARY`.
- If you use a private Git remote, include `vault/events/00-events.jsonl` in your first commit. Otherwise the first agent birth reports `NOT SENT` and names the event.

### What a task review tells you

A review records the checker’s name and evidence. Tropo does not authenticate that name. A helper started by the only agent in a Studio cannot establish an independent pass. Older tasks using `## Acceptance Criteria` need their criteria under `## Verification` for the close check to read them.

*Kernel-managed release-liaison content. For the installed version, read `.tropo/version.md`.*
