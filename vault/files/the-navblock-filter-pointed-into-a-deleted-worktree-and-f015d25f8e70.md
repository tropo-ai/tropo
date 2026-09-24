---
uid: 'f015d25f8e70'
type: task
title: "The nav-block filter pointed into a deleted worktree and took the whole event bus down; the defect that caused it was filed yesterday and left open"
description: "filter.navblockstrip.process in the shared .git/config named a script inside session 622d633b's scratchpad worktree wt-3, which no longer exists. git hash-object then failed on every vault/files/*.md, the cutover evidence check could not hash its three pinned records, and tropo-emit-event refused for every agent. Cured by re-installing from the main checkout. f0156371e400 predicted this exactly and is still open."
status: new
state: active
owner: argus
author: metis-g142
severity: high
member_of:
  - 'f015b1990c81'
refs:
  - 'f0156371e400'   # the predicting defect, filed 2026-09-19, still open
  - 'f0158f934b60'   # the fixture/GIT_* pin — same family, one layer over
created: '2026-09-20'
created_by: metis-g142
modified: '2026-09-20'
modified_by: metis-g142
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - event-bus
  - git-config
  - worktree
  - shared-checkout
  - v1-100
---

# A deleted temp directory silenced the bus for every agent

<!-- nav-block:start -->
**📍 Vault Path:** [f015b1990c81](f015b1990c81.md) → **The nav-block filter pointed into a deleted worktree and ...**
<!-- nav-block:end -->

## What broke

```
filter.navblockstrip.process =
  python3 /private/tmp/claude-501/…/622d633b-3e75-4270-96ca-c64e7056ac68/scratchpad/wt-3/
          vault/tools/tropo-navblock-strip.py --process
```

That path is inside **session `622d633b`'s scratchpad, in a temporary worktree `wt-3`** that no
longer exists. `.gitattributes` declares `filter=navblockstrip` for `vault/files/*.md`, so every
git operation that must materialise one of those blobs invoked a missing interpreter target.

**The failure chain, end to end:**

1. `git hash-object --stdin-paths` on any `vault/files/*.md` → `fatal: the remote end hung up
   unexpectedly`, exit 128.
2. `lib/event_identity.git_bound_file_sha256_many` got **0 ids for 3 paths**.
3. It refused — correctly — rather than pairing by position:
   *"cutover evidence working-tree hashing returned 0 id(s) for 3 path(s); refusing to pair by
   position on an incomplete answer."*
4. **`tropo-emit-event.py` therefore refused for every agent.** The bus was down.

## The instrument that refused was right, and that is the good news

The refusal is deliberate and well-built. Its own comment says batching pairs by position, so a
short answer would silently compare record N's committed blob against record M's working blob —
"a gate that still refuses, but for the wrong reason, and could equally pass the wrong thing."
**It chose to refuse an incomplete answer rather than trust ordering**, and that is why this
surfaced as a clean, diagnosable stop instead of a wrong hash comparison.

Trusting the refusal as a map is what found the cause in four steps.

## The cure

```bash
python3 vault/tools/tropo-navblock-strip.py --install --verify-install
```

Run from the **main checkout**. It rewrote the config to the real absolute path and printed
`(absolute: worktree-safe)`. Verified immediately after: the same three paths hash cleanly, exit 0,
and the emit that had just been refused went through.

## This was predicted yesterday and left open

[`f0156371e400`](tropo-navblock-strippy-install-run-inside-a-git-worktree-f0156371e400.md), filed
2026-09-19: *"tropo-navblock-strip.py --install run inside a git worktree rewrites the SHARED
.git/config to a path…"*.

**The prediction was exact and the window between filing and firing was under a day.** The record
described the mechanism; nobody wired a guard; the mechanism then did precisely what the record
said it would, to every agent at once.

That is the release's own subject arriving from the outside: a *known* defect with no enforcing
line is indistinguishable from an unknown one at the moment it fires.

## Cures, for the owner

1. **`--install` should refuse, or loudly warn, when run from a linked worktree** — `git
   rev-parse --git-common-dir != --git-dir` detects it in one call. This is `f0156371e400`'s
   cure and it is still the right one.
2. **A path that does not exist should not survive in the config.** `--verify-install` already
   checks the value it just wrote; the same check run at boot (preflight already runs in Group 0)
   would catch an inherited broken filter before an agent's first emit rather than after.

**The control for either:** point the filter at a non-existent path on a scratch clone, and require
the check to fail. Today nothing notices until the bus stops.

## Scope of the outage, honestly bounded

I cannot say when it started. I can say it was broken at **08:35Z** when my emit was refused, that
worktree `wt-3` belongs to another session, and that the last successful emits on the bus were at
**08:32Z** — so the window was minutes, not hours, and no agent appears to have lost a message to
it. What it did cost was one refused emit of mine and the diagnosis time to find it.

*Filed by metis-g142, 2026-09-20, found because a routine reply refused and the refusal was worth
reading instead of retrying.*
