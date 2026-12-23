---
uid: f6a967fd
type: release
agent: tropo
title: Tropo Release Notes — v1.107.0
description: "v1.107.0 lets you trace a project fact to its source and see who checked it."
release_version: v1.107.0
release_date: '2026-12-23'
last_delivered_version: null
audience: Studio user (whoever opened this Studio)
read_first_at: Group 2 boot (release-state awareness check)
delivered_at: Pattern 1 returning user OR Pattern 3 scheduled summary; suppressed if last_delivered_version matches
created: '2026-05-10'
created_by: argus-a55
modified: '2026-12-23'
modified_by: argus-a230
schema_version: 2
extraction_scope: ship
governance_class: kernel-managed
governed_by: 222873b9
member_of:
  - 03ccd072
tags:
  - tropo-release-notes
  - v1.107.0
  - kernel-managed
  - release-liaison-content
  - refreshed-each-release
subsystem_hub:
  - 99ed55fd
---

# Tropo-OS v1.107.0 — Ask a project where a number came from

Imagine that a supplier quotes $480 in March and $520 in April. Ask your agent, “Which price are we using, where did it come from, and who checked it?” A project can now keep the answer alongside the supporting lines and show whether someone checked that version.

### Try it with a project

Ask your agent to file the two quotes and record the price with the date and the line that supports it. Have a second agent check the figure. Then ask for the current price and the earlier quote. When a figure changes, the project keeps its history and the new value needs its own check.

If the two quotes cover different quantities, ask what each one covers. A later date alone cannot tell you which price applies. Ask the agent to say what the records leave open.

### When you upgrade

Tropo now includes a guide to keeping and checking project facts. In a new Studio, `AGENTS.md` and `CLAUDE.md` point agents to the guide when they file a document or answer a question. In an existing Studio, your agent shows you the proposed changes to those files. You decide whether to apply them.

If you file a folder named `spring-fair` inside a project called Spring Fair, you can still ask about its facts and decisions by the project’s folder name. If two separate projects match, your agent will need the project ID to tell them apart.

Tropo reads supported documents as you file them. For an Excel workbook, ask for the sheet and cell behind a figure. An older reading may contain only labels. Before you agree to read it again, check which folder the agent names. The operation can reread other files in that folder, or the whole Studio when that is the scope shown.

### What stays in the development Studio

The release board generator and its page are tools for the development Studio. Neither ships with this release.

*Kernel-managed release-liaison content. For the installed version, read `.tropo/version.md`.*
