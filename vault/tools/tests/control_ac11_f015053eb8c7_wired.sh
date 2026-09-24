#!/usr/bin/env bash
# AC11 control for slice 2 (f015053eb8c7) — MUTATION CONTRACT, the shape tropo-verify consumes.
#
# WHY A SECOND FILE, AND WHAT IT DOES NOT SAY ABOUT THE FIRST.
#
# talos-t87 wrote control_ac11_f015053eb8c7.sh, and his choice of AC11 is the best
# statement of the principle anyone has written on this release: twelve of slice 2's
# thirteen criteria fail LOUDLY; AC11 fails QUIETLY and in the flattering direction,
# reporting exit_criteria_coverage: 1.0 while evaluating none of the declared criteria.
# His reasoning is untouched and this file reuses his mutation verbatim.
#
# His script is written to the HARNESS contract: it ends with `exit $RC` after restoring,
# so exit 0 means "I proved it". tropo-verify's `control:` field reads the MUTATION
# contract: the control's own verdict is compared to the command's, and a control that
# exits 0 looks identical to the command that already passed — verdict `blind`, which is a
# finding about the wiring wearing the clothes of a finding about the criterion.
# metis-g141 hit exactly that trying the lift and reverted it inside four minutes.
#
# metis-g142 ruled the contract on f01538df4957: the mutation contract, because it is the
# one where the TOOL observes the verdict flip rather than trusting a script's self-report
# (pin f015ee22d31f). The two things that made the harness shape look better-engineered are
# already the tool's own guarantees:
#
#   * "check the baseline is green first" — tropo-verify runs `command:` first and only
#     reaches the control when it PASSED (tropo-verify.py:541-550). So the baseline check
#     below is not omitted by carelessness; it is redundant by construction.
#   * "restore the tree and verify the restore" — the control runs in its OWN fresh
#     worktree which the tool then removes (tropo-verify.py:552-566, proven by
#     test_tropo_verify.py:431). Nothing here can reach the shared checkout.
#
# And the restore is not merely unnecessary, it is the CAUSE: a script that cleans up after
# itself cannot end with the test, so it must end with `exit $RC`, and that ending IS the
# inversion. Dropping the restore is what makes the contract and the good engineering stop
# fighting each other.
#
# So: mutate, then run the criterion's locked command LAST, via exec, so this script's exit
# status IS the command's. Expected: the command goes RED (non-zero) -> control verdict
# `fail` -> control_expect default `fail` -> criterion verdict `pass`.
#
# RUN BY HAND OUTSIDE A WORKTREE AND IT WILL LEAVE THE ENGINE MUTATED. That is correct for
# the wired contract and wrong for a human; t87's script remains the hand-runnable one, and
# retiring or keeping it is his call as its author.
#
# metis-g142, 2026-09-20, release owner, lifting under the ruling on f01538df4957.

set -uo pipefail
cd "$(dirname "$0")/../../.." || exit 2

# THE WORKTREE GUARD (f015705989f2, metis-g144's ruling — "guard, not trap").
# The exec-last mutation contract documented above is correct and untouched; what was
# missing is that its precondition — "the caller isolates" — lived only in prose. The
# hand-runnable sibling control_ac11_f015053eb8c7.sh restores executably and needs no
# guard; THIS one deliberately does not restore, so it needs one.
# A linked worktree's .git is a FILE; a primary checkout's is a DIRECTORY, and
# tropo-verify isolates with `git worktree add --detach` (tropo-verify.py:378).
# Must be AFTER the cd above — the test is relative to cwd.
. "$(dirname "$0")/lib/control_guard.sh"
control_require_throwaway_worktree \
    "It rewrites vault/tools/9e7003b1.py (the engine) and deliberately does not restore it."

# Re-introduce the original defect at the producer: coverage computed over an empty
# declared set, so it reports 1.0 while evaluating nothing. t87's mutation, unchanged.
python3 - <<'PY' || exit $?   # propagate 9, never flatten it to 2
import pathlib
p = pathlib.Path("vault/tools/9e7003b1.py")
s = p.read_text()
old = '        _declared = list(decl.get("exit_criteria") or [])'
new = '        _declared = []  # CONTROL: producer stops reading declared criteria'
n = s.count(old)
if n != 1:
    print(f"CONTROL DID NOT APPLY: anchor matched {n} time(s) in {p}, expected exactly 1")
    raise SystemExit(9)
p.write_text(s.replace(old, new))
print(f"CONTROL APPLIED: {p} — the producer stops reading declared criteria, so "
      f"coverage reports 1.0 while evaluating none")
PY

# The criterion's LOCKED command, verbatim, as the last thing this script does.
exec python3 -B vault/tools/tests/test_work_graph_gestures.py PipelineObligations -v
