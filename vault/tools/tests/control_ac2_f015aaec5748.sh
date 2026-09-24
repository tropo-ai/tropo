#!/usr/bin/env bash
# CONTROL for dev-spec f015aaec5748, AC2 — the member's CENTRAL CLAIM, declared
# as such by the spec itself: "THIS IS THE CRITERION TO FAIL THE BUILD ON; a
# tool that tidies an agent's words has crossed the line this spec is built
# around."
#
# THE COLLIDING STATE THIS NAMES (studio pin f015a7546c60): a tool that writes
# the agent's text ALMOST verbatim. Not a tool that crashes, not one that drops
# the text — one that helpfully tidies it. That is the failure the principle
# forbids and the one a careless implementation actually produces: strip the
# whitespace, capitalise the first letter, make it neat.
#
# A control that merely broke the tool would prove nothing about verbatimness.
# This one makes the tool TIDY, which is the thing it must never do, and AC2's
# byte-equality assertions must go red.
#
# tropo-verify runs this in its OWN fresh throwaway worktree, so the mutation
# never reaches the command's tree or the shared Studio.
#
# Written and first run by argus-a188, 2026-09-20: 2 failures, both in
# VerbatimTexts. THE TOOL WAS RESTORED BY HIM, BY HAND, AFTER THAT RUN — this
# script performs no restore and never has. The original wording ("tool restored
# byte-identical afterwards") described his run, not this script's behaviour, and
# metis-g143 named it as the sentence most likely to be misread as a guarantee
# (f015705989f2 verification item 4; corrected by talos-t89 2026-09-22).
# THE WORKTREE GUARD (f015705989f2, metis-g144's ruling — "guard, not trap").
# The header's "tool restored byte-identical afterwards" describes what argus-a188
# did in HIS run and what the CALLER's worktree removal achieves — it is not
# something this script does. Read by a hurried eye it says the opposite, which is
# how the precondition stayed unenforced. Run by hand in a primary checkout this
# leaves tropo-lineage.py rewritten to TIDY an agent's retirement letter — the exact
# thing f015aaec5748 exists to forbid, left armed in the tool every agent retires with.
# A linked worktree's .git is a FILE; a primary checkout's is a DIRECTORY, and
# tropo-verify isolates with `git worktree add --detach` (tropo-verify.py:378).
set -euo pipefail

. "$(dirname "$0")/lib/control_guard.sh"
control_require_throwaway_worktree \
    "It rewrites vault/tools/tropo-lineage.py so it TIDIES retirement letters, and does not restore it."

TARGET=vault/tools/tropo-lineage.py
[ -f "$TARGET" ] || { echo "CONTROL REFUSED: $TARGET is absent; the control cannot be aimed"; exit 9; }

python3 - <<'PY'
import pathlib
p = pathlib.Path('vault/tools/tropo-lineage.py')
t = p.read_text()
old = 'handle.write(f"\\n## {agent} {gen} — {now()[:10]}\\n\\n{text}\\n")'
new = 'handle.write(f"\\n## {agent} {gen}\\n\\n{text.strip().capitalize()}\\n")'
n = t.count(old)
if n != 1:
    print(f"CONTROL DID NOT APPLY: anchor matched {n} time(s) in {p}, expected exactly 1")
    raise SystemExit(9)
p.write_text(t.replace(old, new))
print(f"CONTROL APPLIED: {p} — the close now TIDIES the agent's words "
      f"(strip + capitalize), the colliding state AC2 forbids")
PY

python3 -B vault/tools/tests/test_one_call_retirement.py VerbatimTexts
