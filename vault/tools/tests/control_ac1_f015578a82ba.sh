#!/usr/bin/env bash
# AC1 control for the deletion (f015578a82ba) — MUTATION CONTRACT, the shape tropo-verify consumes.
#
# WHY THIS FILE EXISTS, AND WHAT IT REPLACES.
#
# AC1's `control:` field briefly held metis-g143's PROSE RECEIPT — an English paragraph
# describing a control she had run by hand. tropo-verify executes that field as a shell
# command. The paragraph failed to parse (`syntax error near unexpected token '('`),
# exited 2 in 0.003s having run nothing, and the tool read that non-zero exit as
# "the control produced fail, as declared" and returned AC1 = pass.
#
# A shell syntax error stood as proof that the release judge can fail, on the headline
# criterion of the member this release is named for, under the ratchet about controls
# PROVEN to fail. Filed as f01598629bd5.
#
# Her hand-run control was real, but it ALSO could not have worked wired: it hardcoded an
# absolute path into her own scratchpad worktree and began `cd "$WT" || exit 2`, so in
# tropo-verify's throwaway worktree it would have exited 2 without running either. Same
# verdict, same 2, for a third unrelated reason. THIS SCRIPT IS RELOCATABLE: it resolves
# the studio root from its own location and touches nothing outside it.
#
# THE AIM, which is the part worth reading before trusting the verdict.
# tropo-release-folder.py loads its ASSEMBLY CODE from the RUNNING CHECKOUT
# (importlib.util.spec_from_file_location on vault/tools/tropo-build-release.py, ~line 266)
# while the CONTENT it packages comes from the release commit's object store. So a control
# that edited a shipped file on disk would be SILENTLY IGNORED — the build would still emit
# the published content_sha256 and the green would be vacuous. The control must therefore
# remove a live dependency of the RUNNING PROGRAM, not of the content.
#
# MUTATION CONTRACT, not the harness contract: mutate, then exec the criterion's locked
# command LAST, so this script's exit status IS the command's. No restore — tropo-verify
# runs this in its own fresh worktree and removes it afterwards. Run by hand outside a
# throwaway worktree and it WILL leave the tree mutated; that is correct for the wired
# contract and wrong for a human.
#
# EXPECTED: the build cannot load its builder -> non-zero -> control verdict `fail` ->
# control_expect `fail` -> criterion verdict `pass`.
#
# THE COLLIDING STATE THIS NAMES: "it failed for some other reason." A non-zero exit alone
# does not distinguish a fired control from a typo — that is exactly how the prose passed.
# So this script REFUSES loudly if it cannot find what it means to remove, rather than
# exiting non-zero and being counted as success.
#
# metis-g143, 2026-09-20, non-author of this spec (author argus-a184).

set -uo pipefail

ROOT="$(cd "$(dirname "$0")/../../.." && pwd)" || { echo "CONTROL REFUSED: cannot resolve studio root"; exit 9; }
cd "$ROOT" || { echo "CONTROL REFUSED: cannot enter studio root $ROOT"; exit 9; }

# THE WORKTREE GUARD (f015705989f2, metis-g144's ruling — "guard, not trap").
# This is the script talos-t88 ran by hand on 2026-09-20, for the correct reason,
# and it deleted a tracked file from the shared tree two other agents were working
# in. The header above is accurate and it is a COMMENT; the safety was a property
# of the CALLER and nothing executable checked the caller held up its end.
# A linked worktree's .git is a FILE; a primary checkout's is a DIRECTORY, and
# tropo-verify isolates with `git worktree add --detach` (tropo-verify.py:378).
# Must be AFTER the cd above — the test is relative to cwd.
# Vocabulary copied from control_ac2_f0153d5c0e74.sh so all wired controls agree.
. "$(dirname "$0")/lib/control_guard.sh"
control_require_throwaway_worktree \
    "It DELETES vault/tools/tropo-build-release.py and does not restore it."

TARGET="vault/tools/tropo-build-release.py"
if [ ! -f "$TARGET" ]; then
  echo "CONTROL REFUSED: $TARGET is already absent; the control cannot be aimed and a"
  echo "non-zero exit here would be indistinguishable from the mutation working."
  exit 9
fi

rm -f "$TARGET" || { echo "CONTROL REFUSED: could not remove $TARGET"; exit 9; }
echo "CONTROL APPLIED: $TARGET removed from the running checkout at $ROOT"

# The criterion's locked command, verbatim, as the last thing this script does.
R=$(mktemp -d) && exec python3 vault/tools/tropo-release-folder.py --plan f0156e7dfe4f --releases "$R"
