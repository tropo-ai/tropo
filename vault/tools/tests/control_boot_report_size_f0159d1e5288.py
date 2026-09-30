#!/usr/bin/env python3
"""The control for f0159d1e5288's failed-delivery half, as one re-runnable command.

    python3 -B vault/tools/tests/control_boot_report_size_f0159d1e5288.py

WHY IT EXISTS. vela-v84 verified the byte-count half from bytes on a real Studio
(22,997,492 bytes taken out of the printed line, the pointer actionable) and left
the other half explicitly open:

    "Failed-delivery half: NOT YET VERIFIED — my control recovered instead of
     failing. With a deliberately bogus window-id the delivery printed
     'status': 'recovered', 'recovery_attempted': true — the bounded recovery
     absorbed my fake token. Producing a genuine FAILED delivery needs a failure
     that outlives recovery. Remaining: begin-tokened run (next Claude-harness
     boot can) + a failed-delivery control that survives recovery (AUTHOR TO
     DEFINE THE HONEST TRIGGER)."

This is the author's half: the honest trigger, defined and made runnable.

THE TRIGGER, and why it is honest rather than fabricated. A bogus WINDOW token is
absorbed by the bounded recovery, correctly — that is the fast-path's
one-bounded-recovery rule doing its job, so it can never produce a failed
delivery. What does is a generation with NO RECORDED BIRTH: `ensure_boot_delivery`
raises, the caller's `except` returns `status: unavailable`, and — the part that
matters — `recovery_attempted: false`. Recovery does not absorb it because there
is nothing to recover TO. It is a real condition with a real message, not a
sabotaged input.

WHAT IT ASSERTS, which is the record's third Verification bullet verbatim:
"with the orient delivery deliberately failed, the report still prints the failure
diagnostic verbatim and does not print a success line."

    1. the delivery status is `unavailable`, not `recovered`
    2. recovery_attempted is false — the failure outlived recovery
    3. the reason is printed verbatim and names the missing generation
    4. NO success line is printed
    5. the whole report stays small — the fix removes a payload on the failure
       path too, not only the happy one

SINCE C4 f01591b39b87 the report has no recovery at all: every delivery result
has recovery_attempted false and names a rerun command, so check 1 and check 2
below keep their assertions and lose their recovery framing. The trigger stays
honest for the same reason it was: a generation with no recorded birth has no
record to compare.

It reads only; it writes nothing and touches no governed substrate.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
REPORT = "vault/tools/tropo-boot-read-report.py"

#: A generation that has never been born. Deliberately far past the live line so
#: it cannot collide with a real one as the lineage grows.
DEAD_GENERATION = "T99999"
AGENT = "talos"

#: The record's criterion for the printed report.
SIZE_CEILING = 16 * 1024


def run_report(*extra):
    proc = subprocess.run(
        [sys.executable, REPORT, "--agent", AGENT, "--harness", "claude", *extra],
        cwd=str(REPO), capture_output=True, text=True)
    return proc.stdout + proc.stderr


def main() -> int:
    checks, failures = [], []

    out = run_report("--generation", DEAD_GENERATION)
    line = next((l for l in out.splitlines() if l.startswith("Orient delivery:")), None)
    if line is None:
        print("CONTROL REFUSED: no 'Orient delivery:' line in the report; there is "
              "nothing to judge and a pass here would be invented.", file=sys.stderr)
        print(out[-800:], file=sys.stderr)
        return 2

    delivery = json.loads(line[len("Orient delivery:"):].strip())

    def check(name, ok, detail=""):
        checks.append((name, ok, detail))
        if not ok:
            failures.append(f"{name}: {detail}")

    # C4 f01591b39b87 (named changes): the report no longer recovers at all, so the
    # two checks below lose their recovery framing and keep their assertions. The
    # first asserted "'unavailable', not 'recovered'"; 'recovered' no longer exists.
    # The second asserted the failure OUTLIVED recovery; now recovery_attempted is
    # false on every path, and the check says that instead.
    check("delivery status is 'unavailable'",
          delivery.get("status") == "unavailable",
          f"got {delivery.get('status')!r}")
    check("recovery_attempted is false (the report never builds a packet since C4)",
          delivery.get("recovery_attempted") is False,
          f"got recovery_attempted={delivery.get('recovery_attempted')!r}")
    check("the reason is printed verbatim and names the missing generation",
          DEAD_GENERATION in str(delivery.get("reason") or ""),
          f"reason={str(delivery.get('reason'))[:120]!r}")
    check("no success line is printed",
          not re.search(r"\bdelivered\b|\"status\": \"delivered\"", out),
          "the report claimed a delivery it did not make")
    check(f"the printed report stays under {SIZE_CEILING} bytes on the FAILURE path",
          len(out.encode()) < SIZE_CEILING,
          f"{len(out.encode())} bytes")

    # MUST-NOT-BREAK: the same report on a REAL generation must not be called a
    # failure. A control that reds every run would satisfy every check above.
    good = run_report("--generation", "T88")
    good_line = next((l for l in good.splitlines() if l.startswith("Orient delivery:")), None)
    # MUST-NOT-BREAK, ASSERTED ON THE REASON AND NOT THE STATUS — and the first
    # draft of this leg got that wrong, which is the lesson. It asserted that a
    # real generation never reports `unavailable`, and it FAILED: on 2026-09-20
    # the live generation's delivery timed out after 30s on the full packet, so
    # the status was `unavailable` for a completely different cause. One status,
    # two states — the family this Studio pays for most — inside the control
    # written to catch it. Filed separately; the leg now names the CAUSE it owns.
    good_reason = ""
    if good_line:
        good_reason = str(json.loads(good_line[len("Orient delivery:"):].strip()).get("reason") or "")
    check("must-not-break: a REAL generation is not called a missing birth",
          "no recorded birth" not in good_reason,
          f"a live generation produced this control's own trigger reason: {good_reason[:110]!r}")

    width = max(len(n) for n, _, _ in checks)
    print()
    for name, ok, detail in checks:
        print(f"  [{'ok' if ok else 'FAIL'}] {name:{width}}  {'' if ok else detail}")
    print()
    print(f"printed report on the failure path: {len(out.encode())} bytes")
    print(f"delivery line: {line[:160]}")
    print()

    if failures:
        print("CONTROL FAILED:", file=sys.stderr)
        for f in failures:
            print("  " + f, file=sys.stderr)
        return 2
    print("CONTROL HOLDS: a genuinely failed delivery is reported as unavailable, "
          "its reason prints verbatim, no success line appears, and the report "
          "stays small on the failure path too.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
