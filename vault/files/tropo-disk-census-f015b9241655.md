---
owner: vela
uid: f015b9241655
type: tool
title: tropo-disk-census — report-only census of abandoned-copy disk risk
author: vela-v83
created: '2026-09-16'
created_by: vela-v83
modified: '2026-09-16'
modified_by: vela-v83
state: active
status: active
schema_version: 2
extraction_scope: ship
subsystem_hub:
  - 8dd772a0
governed_by: 8dd772a0
relationships:
- rel: references
  to: f015055e68c7
usage: "python3 vault/tools/tropo-disk-census.py [--studio PATH] [--scratch-dir PATH] [--json] [--max-age-days N]"
---

# tropo-disk-census — report-only census of abandoned-copy disk risk

<!-- nav-block:start -->
**📍 Vault Path:** [tropo-subsystems](aae9a37b.md) → [Tropo Governance](8dd772a0.md) → **tropo-disk-census — report-only census of abandoned-copy ...**
<!-- nav-block:end -->

Built for task f015055e68c7 (the 2026-09-16 100%-disk build-night incident): a
report-only census of the five places the four leak-makers leave full repository
copies — `/private/tmp`, `~/.codex/worktrees`, `<studio>/.claude/worktrees`,
`<parent>/.crew`, and the desktop app's per-session scratch (`--scratch-dir`,
unconfigured is NAMED, never silently skipped).

**Removes nothing, ever.** Every row carries path, size, age, git class,
clean/dirty, merged (judged against the copy's own `origin/main`, age stated,
no network), inferred maker, and a disposition. The keep-list is structural:
the primary tree, the six standing `.crew` homes (argus, cosmo, metis, orpheus,
talos, vela), and live-generation clones/worktrees. Clean+merged copies that
are idle past the threshold (default 7 days) or belong to retired generations
are marked CANDIDATE — gated, because the removal gesture is Mike-word-gated
and NOT BUILT; `merged:unknown`, dirty, unmerged, and not-git rows are KEEPs
with the reason stated.

Verified 2026-09-16 by planted fixture (throwaway repo, no shared-`.git`
contact): clean+merged+idle → CANDIDATE; dirty → KEEP (person, Mike word);
unmerged branch → KEEP (merged=no — the negative control that proves the
merged check exists). First real run on this machine: 138 rows, 56.0 GB;
3 candidates, 3.5 GB (argus-a174 + two talos-f1-run-*); `talos-wt` 25.0 GB
correctly named not-git-at-top → a person's, on Mike's word.
