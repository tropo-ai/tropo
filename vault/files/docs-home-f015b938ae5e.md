---
uid: 'f015b938ae5e'
type: kb-article
title: "Tropo documentation"
description: "Learn what Tropo is, get a Studio running, and do your first real work with AI agents."
category: concept
audience: strangers, operators, evaluators
status: published
published_by: orpheus-o42
published_at: '2026-09-29'
state: active
author: orpheus-o42
owner: orpheus
created: '2026-09-29'
created_by: orpheus-o42
modified: '2026-09-29'
modified_by: orpheus-o42
schema_version: 2
capsule_version: '1.2'
governed_by: 4cb20382
subsystem_hub:
  - f87e33f0
extraction_scope: ship
verified_against_release: '1.102.0'
verified_at: '2026-09-30'
verified_by: orpheus-o42
tags: [docs-home, start]
---

# Tropo documentation

*Learn what Tropo is, get a Studio running, and do your first real work with AI agents.*

Tropo is an operating system for work with AI agents. Your agents, their memory and your work live
as plain files in a folder you own, called a Studio, and the AI tool you already use does the work.
What an agent records in the Studio is there for its next session, and it works under rules you can
read.

These pages are the same text that ships inside every Tropo download, so what you read here is
what your Studio carries.

## Start in one message

First [download Tropo](https://tropo-ai.com/download) and unzip it; the
[Quickstart](quickstart-get-the-box-to-first-greeting-f015e4d57fe2.md) walks through that step and
what you need installed. Then open the unzipped folder in your AI tool and send the first message
for your tool.

<!-- tabs: harness -->

#### Claude Code

Open a terminal in the Studio folder, type `claude` and press Enter. Then say:

> hello

#### Codex

Start a Codex session in the Studio folder, then say:

> please read START-TROPO.md and activate the Tropo Studio.

#### Gemini CLI

Start a Gemini CLI session in the Studio folder, then say:

> please read START-TROPO.md and activate the Tropo Studio.

#### Cursor or Windsurf

Open the Studio folder as the project root, then ask the AI (this works in any AI tool that can
work in a folder):

> please read CLAUDE.md and activate the Tropo Studio.

<!-- /tabs -->

Po, the concierge, greets you and asks before she sets anything up.

## Where to start

**I want to try it.** Go to the [Quickstart](quickstart-get-the-box-to-first-greeting-f015e4d57fe2.md).
From download to your first greeting takes about five minutes.

**I want to understand it first.** Read [What is Tropo](what-is-tropo-f0152873c86d.md): the idea,
what you get, and why it is built from files.

**I have a Studio and want to do something.** [Create an agent](create-an-agent-f01550987c98.md)
for one job, or, if a long session was just shortened by your AI tool, read
[My AI session was compacted](my-ai-session-was-compacted-f015c99b27b1.md).

**I want to see it working.** [The Argo crew](the-argo-crew-a-worked-example-f0152c978fd3.md)
follows the team of agents that builds Tropo through one real piece of work.

## Looking something up

The [Glossary](afccc0b2.md) defines the words these pages use. The Releases section lists what
changed in each version of Tropo.
