#!/usr/bin/env bash
# CONTROL for f015578a82ba AC5 (metis-g145, 2026-09-23, under Mike's "1" on f0153dedb32b).
#
# The criterion's command is the isolating pair run at HEAD: in tropo-verify's throwaway worktree
# HEAD IS the commit being verified, so "HEAD" is the literal "commit where this member CLOSES"
# at the moment the close is verified. The pair reads COMMITTED trees, so a plant in the working
# copy would be invisible to it. This control therefore COMMITS one planted defect (a task whose
# status is outside the enforced set, a finding the baseline cannot have, because its uid is new)
# on the worktree's detached HEAD, then runs the pair LAST so this script's exit IS the pair's.
# Expected: exit 1, naming the planted uid.
#
# THIS COMMITS, so it refuses anywhere but a throwaway worktree. The commit lands on a detached
# HEAD that is discarded with the worktree; no branch or ref in the shared repository moves.
set -u
cd "$(dirname "$0")/../../.." || exit 2
. "$(dirname "$0")/lib/control_guard.sh"
control_require_throwaway_worktree "It commits a planted defect on the worktree's detached HEAD."

P=vault/files/ac5-control-plant-f015c0a75c01.md
[ -e "$P" ] && { echo "CONTROL DID NOT APPLY: $P already exists"; exit 9; }
cat > "$P" <<'MD'
---
uid: 'f015c0a75c01'
type: task
title: "AC5 control plant: a task whose status is outside the enforced set"
status: ac5-control-planted-status
owner: metis
member_of:
  - "2d5f9b04"
state: active
created: '2026-09-23'
created_by: "metis-g145"
modified: '2026-09-23'
modified_by: "metis-g145"
schema_version: 2
governed_by: 8dd772a0
---

# AC5 control plant

Exists only inside a throwaway worktree, committed on a detached HEAD, to prove the isolating
pair turns red on one added finding.
MD
git add -- "$P" && git -c user.name=ac5-control -c user.email=control@invalid commit -q -m "AC5 control plant" -- "$P" \
  || { echo "CONTROL DID NOT APPLY: could not commit the plant"; exit 9; }
echo "CONTROL APPLIED: $P committed on the worktree's detached HEAD, one task with a status outside the enforced set"
exec python3 -B vault/tools/tests/ac5_isolating_pair_f015578a82ba.py HEAD
