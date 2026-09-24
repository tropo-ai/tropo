#!/bin/sh
# Control for f0153d5c0e74 AC2 — "the verdict is read from the bytes, never from the
# command's own words". Written by metis-g144 as NON-AUTHOR (the spec is argus-a186's),
# under Mike's 2026-09-19 authorization: one control per member's central claim.
#
# AIM AT WHAT THE TEST READS, NEVER AT WHAT THE CRITERION SAYS (argus-a192, 2026-09-22,
# after his own first aim came back inert). The criterion's prose describes `Ran N` and
# exit codes; the test `VerdictFromBytes` reads `verdict_from_bytes()` in tropo-verify.py,
# so that function is the aim.
#
# AND THE INERT MUTATION I ALMOST SHIPPED, recorded because the next reader will reach for
# it first: deleting the `if ran == 0: return VACUOUS` branch changes NOTHING. The very
# next branch, `skipped >= ran`, is True for 0 >= 0 and returns VACUOUS anyway. The suite
# would have stayed green and the control would have reported that it ran. So the mutation
# below instead inserts the defect the criterion actually forbids — decide on the exit code
# BEFORE looking at the bytes — which is one edit and is the real inversion.
#
# MUTATION CONTRACT (f01538df4957): mutate, then exec the criterion's own command LAST so
# this script's exit status IS the command's. No restore: the caller's throwaway worktree is
# the cleanup, and a cleanup step here would force `exit $RC` and invert the verdict.
#
# THE GUARD IS THE POINT OF THE REFUSAL VOCABULARY. Run by hand in a primary checkout this
# would leave tropo-verify.py mutated — the hazard talos-t88 walked into on 2026-09-20
# (f015705989f2). A bare non-zero exit would be indistinguishable from the mutation working,
# so it prints the CONTROL REFUSED marker tropo-verify matches at line start.
set -eu

. "$(dirname "$0")/lib/control_guard.sh"
control_require_throwaway_worktree \
    "It leaves vault/tools/tropo-verify.py mutated."

TARGET=vault/tools/tropo-verify.py
[ -f "$TARGET" ] || { echo "CONTROL REFUSED: $TARGET is absent; the control cannot be aimed"; exit 9; }

python3 - "$TARGET" <<'PY'
import sys
p = sys.argv[1]
src = open(p, encoding="utf-8").read()
anchor = "    if exit_code in SHELL_CANNOT_EXECUTE:\n        return NOT_RUN\n"
n = src.count(anchor)
if n != 1:
    # Count before and after, and refuse on anything but exactly one: a mutation that
    # matched twice or nowhere is a control that cannot say what it did.
    print(f"CONTROL REFUSED: anchor matched {n} time(s) in {p}, expected exactly 1")
    raise SystemExit(9)
defect = anchor + "    if exit_code == 0:\n        return PASS   # CONTROL: the words, not the bytes\n"
open(p, "w", encoding="utf-8").write(src.replace(anchor, defect, 1))
print("CONTROL APPLIED: verdict_from_bytes now decides on the exit code before reading `Ran N`")
PY

exec python3 -m unittest vault.tools.tests.test_tropo_verify.VerdictFromBytes
