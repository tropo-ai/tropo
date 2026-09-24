#!/usr/bin/env bash
# CONTROL for f015578a82ba AC4b (metis-g145, 2026-09-23, under Mike's "1" on f0153dedb32b).
#
# The criterion's command builds a candidate box from the tested commit and runs the census on
# it. This control does the same, then plants ONE new mention of a deleted tool in a shipped file
# of the built box, and runs the census LAST so this script's exit status IS the census's.
# Expected: the census fails (exit 1) and names RELEASING.md. A census that stays green here is
# blind to the one thing it exists to catch; a reviewed-sites list that excuses a NEW mention is
# an allowlist, not a census.
#
# It writes only under a fresh mktemp directory and never touches the checkout, so it needs no
# throwaway-worktree guard. An aim failure (the box has no RELEASING.md to plant into) is a
# refusal, exit 9, not a fired control.
set -u
cd "$(dirname "$0")/../../.." || exit 2
O="$(mktemp -d)/c"
python3 vault/tools/tropo-build-candidate-box.py --out "$O" >/dev/null || { echo "CONTROL REFUSED: candidate box did not build"; exit 9; }
[ -f "$O/box/RELEASING.md" ] || { echo "CONTROL DID NOT APPLY: $O/box/RELEASING.md is absent, nothing to plant into"; exit 9; }
# The deleted tool's name is READ from the spec's DEPRECATED rows, never typed: this script
# ships in the box, so a literal name here would be a mention the census rightly catches
# (it did, at 4095e3b2b, on the first tropo-verify run).
T=$(python3 -c "import glob, yaml; d = yaml.safe_load(open(glob.glob('vault/files/*-f015578a82ba.md')[0]).read().split('---', 2)[1]); print(sorted(r['target'].rsplit('/', 1)[-1] for r in d['committed_substrate'] if r.get('change_class') == 'DEPRECATED')[0])") \
  && [ -n "$T" ] || { echo "CONTROL DID NOT APPLY: no DEPRECATED tool name read from the spec"; exit 9; }
printf '\nTo publish, run vault/tools/%s.\n' "$T" >> "$O/box/RELEASING.md"
# No aim-marker line on purpose. This control never touches the checkout, so it carries
# no throwaway-worktree guard, and f0152c17aaf0's partition is guard <=> aim. An aim line here
# (41beade05) broke that partition and vela-v84's drift check caught it the same hour.
exec python3 -B vault/tools/tests/ac4b_census_f015578a82ba.py "$O/box"
