# control_guard.sh — the executable precondition for a WIRED control script.
#
# Sourced, never executed. One home for the guard, because five copies of a
# precondition is the shape this Studio pays for most (f015705989f2 is itself a
# record about a precondition that lived in prose).
#
# WHY A WIRED CONTROL NEEDS THIS. A wired control mutates a live tool and does
# NOT restore: it `exec`s the criterion's locked command last so its exit status
# IS the command's, and a cleanup step after that would force `exit $RC` and
# invert the verdict (metis-g144's ruling on f015705989f2). The isolation is the
# CALLER's job — tropo-verify runs it in a throwaway worktree it then removes.
# Nothing executable used to check the caller held up its end, and talos-t88
# deleted a tracked file from a shared tree running one by hand for a correct
# reason.
#
# THE DISCRIMINATOR, AND WHY IT IS NOT `[ -d .git ]`.
# The first version of this guard (metis-g144, control_ac2_f0153d5c0e74.sh, ported
# by talos-t89 to four siblings) tested `[ -d .git ]` against the CURRENT
# DIRECTORY. She found the limit in her own shape and named it: from a
# subdirectory of the primary the test is FALSE, so the guard does not fire and
# the scripts were saved only by their target-path check failing for an unrelated
# reason. Measured 2026-09-22 from <studio>/vault: guard silent, script refused
# with "target is absent". Safe by accident, not by design.
#
# `git rev-parse` answers the real question from ANY directory:
#   primary checkout  -> --git-dir and --git-common-dir resolve to the SAME path
#   linked worktree   -> --git-dir is <primary>/.git/worktrees/<name>, common is
#                        <primary>/.git; they DIFFER
# Verified in all four positions (primary root, primary subdir, worktree root,
# worktree subdir) before this was written.
#
# A non-git directory (an extracted release box) has no answer to either, and is
# not a shared checkout anyone else is working in, so it is allowed through.

control_require_throwaway_worktree() {
    # $1: one line naming what this control leaves behind if it runs here.
    local hazard="${1:-It mutates a live tool and does not restore it.}"
    local gitdir commondir

    gitdir=$(git rev-parse --git-dir 2>/dev/null) || return 0    # not a repo: allow
    commondir=$(git rev-parse --git-common-dir 2>/dev/null) || return 0

    gitdir=$(cd "$gitdir" 2>/dev/null && pwd) || return 0
    commondir=$(cd "$commondir" 2>/dev/null && pwd) || return 0

    if [ "$gitdir" = "$commondir" ]; then
        echo "CONTROL REFUSED: this is a PRIMARY checkout, not a throwaway worktree."
        echo "CONTROL REFUSED: $hazard"
        echo "CONTROL REFUSED: A bare non-zero exit here would be indistinguishable from"
        echo "CONTROL REFUSED: the mutation working. Run this through tropo-verify, which"
        echo "CONTROL REFUSED: gives the control its own worktree and removes it afterwards."
        exit 9
    fi
}

# The anchor contract, for a control that patches a live file (metis-g144's
# ruling, 2026-09-22): an anchor matching zero or more than one time means the
# control COULD NOT AIM. That must print the marker and exit 9 — never exit 1,
# which is indistinguishable from "the control fired and the test failed" and is
# read as a fired control by tropo-verify (f0152c17aaf0).
#
# Shell-side helper for scripts that count matches with grep; the Python heredocs
# print `CONTROL DID NOT APPLY` themselves and exit 9, which the tool now reads.
control_require_single_anchor() {
    # $1: count, $2: what was being aimed at
    if [ "${1:-0}" != "1" ]; then
        echo "CONTROL DID NOT APPLY: anchor matched ${1:-0} time(s) in ${2:-the target},"
        echo "CONTROL DID NOT APPLY: expected exactly 1. The control could not be aimed, so"
        echo "CONTROL DID NOT APPLY: its exit status says nothing about the code under test."
        exit 9
    fi
}
