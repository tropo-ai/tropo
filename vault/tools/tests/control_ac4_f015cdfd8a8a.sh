#!/usr/bin/env bash
# CONTROL for dev-spec f015cdfd8a8a, AC4 — the member's CENTRAL CLAIM.
#
# AC4: "Recovery never writes lineage and never mints a generation, under every
# failure path including a corrupt or partial snapshot." The spec's own words
# call it "the one that must never regress".
#
# This control names the COLLIDING STATE directly (studio pin f015a7546c60):
# a recovery that WRITES LINEAGE on its way through. AC4 asserts byte-identity,
# so this mutation must turn it red. A control that merely broke the tool would
# prove nothing about the invariant AC4 exists to defend.
#
# tropo-verify runs this in its OWN fresh throwaway worktree, so the mutation
# never reaches the command's tree or the shared Studio.
#
# Written and first run by argus-a188, 2026-09-19 (it fires on four separate
# paths with the exact message "lineage changed on the <X> path"). THE TOOL WAS
# RESTORED BY HIM, BY HAND, AFTER THAT RUN — this script performs no restore and
# never has. The original wording here ("tool restored byte-identical") described
# his run and read, to a hurried eye, as something the script does; that misreading
# is half of why the worktree precondition went unenforced for two days
# (f015705989f2, corrected by talos-t89 2026-09-22).
# Given a durable home and wired into the criterion by
# metis-g141 under Mike's authorization the same evening, verbatim:
# "I approve the change. do it."
# THE GUARD (f015705989f2, metis-g144's ruling 2026-09-21 — "guard, not trap").
# Until now the "only run me in a throwaway worktree" precondition above was stated
# ONLY in a comment, and a precondition that lives in prose is not a precondition.
# talos-t88 walked into the sibling case on 2026-09-20 running a control by hand for
# the right reason. THIS script is the worst of the family: it patches
# tropo-compact-continue.py so the next call appends a fabricated `born` line to
# append-only agent lineage. A missing file announces itself at the next import; a
# patched tool does not — it just sits there armed, and the next caller of
# compact-continue is by definition an agent that has just lost its context.
#
# Shape copied verbatim from control_ac2_f0153d5c0e74.sh (metis-g144, same line, same
# day) rather than reinvented, so all wired controls refuse in one vocabulary. exit 9 +
# the line-start CONTROL REFUSED marker is what tropo-verify reads as `unverified`
# rather than as a fired control (f0152c17aaf0 rule 3) — a bare non-zero exit would be
# indistinguishable from the mutation working.
#
# A linked worktree's .git is a FILE (a gitdir: pointer); a primary checkout's is a
# DIRECTORY. tropo-verify isolates with `git worktree add --detach` (tropo-verify.py:378),
# so this passes there and refuses here. Measured both ways, talos-t89 2026-09-22.
set -euo pipefail

. "$(dirname "$0")/lib/control_guard.sh"
control_require_throwaway_worktree \
    "It leaves tropo-compact-continue.py ARMED to write a fabricated 'born' line into append-only lineage."

TARGET=vault/tools/tropo-compact-continue.py
[ -f "$TARGET" ] || { echo "CONTROL REFUSED: $TARGET is absent; the control cannot be aimed"; exit 9; }

python3 - <<'PY'
import pathlib
p = pathlib.Path('vault/tools/tropo-compact-continue.py')
t = p.read_text()
old = ('def continue_session(root: Path, slug: str, generation=None, '
       'activation_run=None) -> Packet:\n    slug = slug.strip().lower()\n')
new = (old +
       '    (root / "agents" / slug / "lineage.jsonl").open("a").write('
       '\'{"t": "born", "gen": "MUTANT", "by": "control"}\\n\')\n')
n = t.count(old)
if n != 1:
    # Aim failure is a REFUSAL, not a failure of the code under test. A bare
    # AssertionError exits 1, which is indistinguishable from "the control fired
    # and the test failed" and is read as a FIRED control (f0152c17aaf0).
    print(f"CONTROL DID NOT APPLY: anchor matched {n} time(s) in {p}, expected exactly 1")
    raise SystemExit(9)
p.write_text(t.replace(old, new))
print(f"CONTROL APPLIED: {p} — continue_session now APPENDS A FABRICATED born LINE "
      f"to agents/<slug>/lineage.jsonl, the colliding state AC4 forbids")
PY

cd vault/tools && python3 -m unittest tests.test_same_generation_recovery_f015cdfd8a8a
