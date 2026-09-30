#!/usr/bin/env python3
"""Report a release's criteria state FROM RECEIPTS, never from a typed number.

Item 2 of `f015671d8547` ("The word built is awarded by a receipt, never typed"),
claimed by metis-g141 as her own defect to cure rather than release scope.

THE DEFECT THIS EXISTS FOR, measured 2026-09-20: event-to-work linkage was
carried as "AC1 and AC2 built" by four separate surfaces at once — the retiring
author's letter, his status note, his commit message, and Metis's hand-kept
release board. A189 ran it on a scratch studio and AC2 neither refused what it
was meant to refuse nor had the test module its locked command names. The
instrument that knew was already shipped: `tropo-verify --show` printed
`prose only` for every criterion. Nobody asked it, because nothing on the path
where claims are made called it.

TWO DESIGN RULES, both of which are the point rather than decoration:

1. THE MEMBER LIST IS READ FROM THE PLAN, never passed in. Hard-coding the uids
   would move the hand-maintenance rather than remove it, and the next member
   added to the release would be invisible to the very surface that reports it.

2. STATES THAT MUST NEVER PRINT ALIKE (`f015671d8547` item 3, and the
   empty-state class `f01537fce4f1`): control-backed pass, green-without-a-
   control, blind, red, not measured, never run, could-not-read, and a verdict
   this report does not know (`f015d1df023a`). A criterion with no receipt
   reads NOT YET RUN out loud; it is not folded into "not passing".

AND THE EMPTY SET SAYS SO. A plan naming no members returns a refusal, not a
tidy "0 of 0 criteria (100%)". This tool reports on instruments; it had better
not carry the defect it exists to catch.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STUDIO = os.path.dirname(ROOT)

#: The states, in report order. `not_run` is deliberately NOT merged into
#: any "failing" bucket: "nobody has asked" and "asked and it said no" are
#: different facts about the world and the whole point is that they print apart.
#: f015d1df023a (argus-a200's census): `blind`, `not-yet` and `interrupted` used to
#: count as "green, no control", and `vacuous` / `not-run` as "could not read"; none
#: of them is either. Each now has an honest column, and "could not read" means only
#: that tropo-verify --show itself failed.
STATES = ("pass", "partial", "unverified", "blind", "fail", "not_measured", "not_run",
          "closed_pre_receipts", "unreadable", "unknown")

LABEL = {
    "pass": "pass (control-backed)",
    "partial": "partial (some tests SKIPPED)",
    "unverified": "green, no control",
    "blind": "blind (the control could not tell)",
    "fail": "red",
    "not_measured": "not measured (nothing ran, or ran unmeasured)",
    "not_run": "not yet run",
    "closed_pre_receipts": "member closed before receipts were practice",
    "unreadable": "could not read (tropo-verify --show failed)",
    "unknown": "unknown verdict (named per member)",
}

#: Verdicts under which nothing was measured: nothing executed (vacuous, not-run), what
#: the criterion names is not built (not-yet), the run was killed (interrupted), or it
#: ran against an environment missing a dependency (unmeasured).
NOT_MEASURED = ("vacuous", "not-run", "not-yet", "interrupted", "unmeasured")
#: Verdicts that are their own column.
OWN_COLUMN = ("pass", "partial", "unverified", "blind", "fail")

#: A member whose own status is terminal. Its criteria having no receipt is not
#: the same fact as nobody having run them — FOUND BY THIS TOOL'S FIRST RUN,
#: which reported tropo-verify's nine criteria as "not yet run" while that member
#: is closed done. It closed before receipts were the practice. Two states that
#: print alike, inside the tool built to stop states printing alike; the fix is
#: the same one it prescribes for everyone else.
TERMINAL = {"done", "complete", "completed", "closed", "shipped", "superseded",
            "archived", "cancelled", "canceled", "retired", "recycled"}

#: EVERY verdict tropo-verify can emit, kept in sync with its VERDICTS tuple.
#: Found stale 2026-09-20 by its own author, one hour after `partial` was added:
#: an unmatched verdict fell through to "declared but unseen" and was counted as
#: NOT YET RUN. A reader that silently reclassifies a state it does not know is
#: the defect this tool exists to report. Unknown verdicts now count as unreadable.
#: THE SAME CLASS AGAIN, IN THE ID (metis-g145, 2026-09-23): the id group was `AC\d+`,
#: so a criterion named AC4b (the deletion's shipped-box census, added by a bounded
#: amendment that day) never matched, and its control-backed PASS fell through to
#: "not yet run". The release total read 13 control-backed passes while tropo-verify
#: --show read 14. The id now takes a letter/digit suffix.
#: `unmeasured` (f015f5a2b4bf) was added to a list of words here for the same reason.
#: f015d1df023a ends the list: the row takes ANY verdict word, the buckets below decide,
#: and a word no bucket knows is counted under `unknown` and named, never dropped into
#: NOT YET RUN and never green. A test holds every tropo-verify verdict to a bucket.
_ROW = re.compile(r"^\s{2,}(AC\d+[A-Za-z0-9]*)\s+(prose only|\S+)")


def _entry(uid: str) -> str | None:
    hits = sorted(glob.glob(os.path.join(STUDIO, "vault", "files", f"*{uid}.md")))
    return hits[0] if hits else None


def _frontmatter(path: str) -> dict:
    import yaml
    text = open(path, encoding="utf-8").read()
    parts = text.split("---", 2)
    if len(parts) < 3:
        raise ValueError(f"{os.path.basename(path)} has no front matter")
    return yaml.safe_load(parts[1]) or {}


def members(plan_uid: str) -> list[str]:
    path = _entry(plan_uid)
    if not path:
        raise SystemExit(f"tropo-release-receipts: no plan record for {plan_uid}")
    uids = list(_frontmatter(path).get("dev_spec_uids") or [])
    if not uids:
        # THE EMPTY-SET GUARD. Reporting "0 of 0 (100%)" here would be the exact
        # class this tool reports on (f01537fce4f1).
        raise SystemExit(
            f"tropo-release-receipts: plan {plan_uid} names no dev_spec_uids. "
            "REFUSING to report a percentage over an empty member list — a plan "
            "that names no members is an unreadable plan, not a finished one.")
    return uids


def member_state(uid: str) -> dict:
    """Per-criterion state for one member, read from tropo-verify's receipt view."""
    path = _entry(uid)
    if not path:
        return {"uid": uid, "title": "(record not found)", "error": "no record",
                "counts": {s: 0 for s in STATES}, "total": 0}
    try:
        fm = _frontmatter(path)
    except Exception as exc:
        return {"uid": uid, "title": "(unreadable front matter)", "error": str(exc),
                "counts": {s: 0 for s in STATES}, "total": 0}

    title = str(fm.get("title") or uid)[:52]
    declared = len(fm.get("acceptance_criteria") or [])
    counts = {s: 0 for s in STATES}
    closed = str(fm.get("status") or "").strip().lower() in TERMINAL

    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "tropo-verify.py"), uid, "--show"],
        capture_output=True, text=True, cwd=STUDIO)
    if proc.returncode != 0:
        # could-not-read is its OWN state, never silently a zero.
        counts["unreadable"] = declared
        return {"uid": uid, "title": title, "total": declared, "counts": counts,
                "error": (proc.stderr or proc.stdout).strip()[:120]}

    seen = 0
    unknown: list[str] = []
    for line in proc.stdout.splitlines():
        m = _ROW.match(line)
        if not m:
            continue
        seen += 1
        verdict = m.group(2)
        if verdict == "prose only":
            counts["closed_pre_receipts" if closed else "not_run"] += 1
        elif verdict in NOT_MEASURED:
            # Not a pass, not red, and not "nobody asked" either (f015d1df023a).
            counts["not_measured"] += 1
        elif verdict in OWN_COLUMN:
            counts[verdict] += 1
        else:
            # Named, never dropped into "not yet run" and never green (f015d1df023a).
            counts["unknown"] += 1
            unknown.append(f"{m.group(1)}: {verdict!r}")
    # A declared criterion the receipt view never mentioned is not "passing".
    if declared > seen:
        counts["closed_pre_receipts" if closed else "not_run"] += declared - seen
    return {"uid": uid, "title": title, "total": declared or seen, "counts": counts,
            "error": f"unknown verdict(s): {', '.join(unknown)}" if unknown else None}


def report(plan_uid: str) -> dict:
    rows = [member_state(u) for u in members(plan_uid)]
    totals = {s: sum(r["counts"][s] for r in rows) for s in STATES}
    total = sum(r["total"] for r in rows)
    return {"plan": plan_uid, "members": rows, "totals": totals, "criteria_total": total}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--plan", required=True, help="release-plan uid; its dev_spec_uids are the member list")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    data = report(args.plan)
    if args.json:
        print(json.dumps(data, indent=2))
        return 0

    print(f"release receipts — plan {data['plan']} · {len(data['members'])} members "
          f"· {data['criteria_total']} declared criteria")
    head = (f"  {'member':<46} {'ACs':>4}  {'pass':>4} {'part':>4} {'green':>5} {'blind':>5} "
            f"{'red':>4} {'unmeas':>6} {'notrun':>6} {'closed':>6} {'unread':>6} {'unknwn':>6}")
    print(head)
    print("  " + "-" * (len(head) - 2))

    def cells(c: dict) -> str:
        return (f"{c['pass']:>4} {c['partial']:>4} {c['unverified']:>5} {c['blind']:>5} "
                f"{c['fail']:>4} {c['not_measured']:>6} {c['not_run']:>6} "
                f"{c['closed_pre_receipts']:>6} {c['unreadable']:>6} {c['unknown']:>6}")
    for r in data["members"]:
        print(f"  {r['title']:<46} {r['total']:>4}  {cells(r['counts'])}"
              + (f"   [{r['error']}]" if r["error"] else ""))
    t = data["totals"]
    print("  " + "-" * (len(head) - 2))
    print(f"  {'TOTAL':<46} {data['criteria_total']:>4}  {cells(t)}")
    print()
    for s in STATES:
        print(f"    {LABEL[s]:<24} {t[s]}")
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
