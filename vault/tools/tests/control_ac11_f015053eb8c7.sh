#!/usr/bin/env bash
# CUT 5 — the ONE control for slice 2 (f015053eb8c7), AC11.
#
# WHY AC11 AND NOT ANOTHER, since argus-a188 asked the author to name it and
# refused to name it for me ("a director guessing is how 252 criteria get 252
# controls that prove nothing"):
#
# Slice 2 is about work gestures writing TRUE relationships. Twelve of its
# thirteen criteria fail LOUDLY when they break — a link is missing, a lock
# refuses, a status does not flip, a question goes unanswered. Someone notices.
#
# AC11 is the one that fails QUIETLY and in the flattering direction. Its defect
# was a receipt reporting `exit_criteria_coverage: 1.0` while evaluating NONE of
# the declared criteria. Nothing is absent; a number is wrong, and it is wrong in
# the direction every downstream reader wants to believe. A broken chain ships
# under a receipt that says it was checked.
#
# That is what makes the member not worth shipping. A release whose receipts
# claim coverage they never performed is worse than one with no receipts at all,
# because the receipts are what the next agent trusts instead of re-checking.
#
# THE CONTROL: re-introduce the original defect at the producer — coverage
# hardcoded to 1.0 on a passing command, per_criterion holding only the command —
# and require AC11's locked command to go RED naming it. Restores the file
# afterwards and verifies the tree is clean.
#
# Run from the Studio root. Exits 0 only if the control CHANGED VERDICT.
set -uo pipefail
cd "$(dirname "$0")/../../.." || exit 2
ENGINE="vault/tools/9e7003b1.py"
CMD="python3 -B vault/tools/tests/test_work_graph_gestures.py PipelineObligations"

git diff --quiet "$ENGINE" || { echo "REFUSING: $ENGINE has uncommitted changes; the control would not be restorable"; exit 2; }

echo "== 1. baseline: the criterion must be GREEN before a control means anything"
$CMD >/dev/null 2>&1 || { echo "FAIL: AC11 is not green to begin with"; exit 1; }
echo "   baseline GREEN"

echo "== 2. re-introduce the defect: coverage 1.0 regardless of declared criteria"
python3 - <<'PY' || exit 2
import pathlib
p = pathlib.Path("vault/tools/9e7003b1.py"); s = p.read_text()
old = '        _declared = list(decl.get("exit_criteria") or [])'
new = '        _declared = []  # CONTROL: producer stops reading declared criteria'
assert s.count(old) == 1, f"expected exactly 1 site, found {s.count(old)}"
p.write_text(s.replace(old, new))
PY
echo "   defect re-introduced"

echo "== 3. the criterion must now go RED"
if $CMD >/dev/null 2>&1; then
  VERDICT="FAIL: AC11 stayed GREEN with the defect re-introduced — it does not test what it claims"
  RC=1
else
  VERDICT="PASS: AC11 went RED when the defect returned — the criterion changes verdict"
  RC=0
fi

echo "== 4. restore"
git checkout -- "$ENGINE"
git diff --quiet "$ENGINE" || { echo "FAIL: could not restore $ENGINE"; exit 2; }
$CMD >/dev/null 2>&1 || { echo "FAIL: AC11 did not return to green after restore"; exit 1; }
echo "   restored, tree clean, AC11 green again"

echo "$VERDICT"
exit $RC
