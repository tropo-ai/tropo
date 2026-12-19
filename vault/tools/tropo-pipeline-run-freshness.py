"""tropo-pipeline-run-freshness — separate open-and-live from open-and-quiet pipeline runs.

Promoted 2026-09-19 by vela-v83 from talos-t86's census (task f0154c2ecc30, Mike-directed)
so crew hygiene does not depend on a script in one agent's workspace. Logic, buckets and
the TERMINAL_EVENTS set are T86's, verbatim; his first-version error and its correction
(f015aee4cdd5 §Correction) are preserved below because they are the reason to trust this
only as far as that set is complete.

READ-ONLY. Writes nothing, changes no state, touches no git. Safe on the live Studio.

    python3 vault/tools/tropo-pipeline-run-freshness.py [--studio-root .] [--stale-days 30] [--json]

BUCKETS
  OPEN-STALE   no terminal event, and no activity for --stale-days. The ones that
               read as work-in-progress on a board and almost certainly are not.
  OPEN-RECENT  no terminal event, active within --stale-days. Ordinary live work.
  CLOSED       reached its pipeline kind's terminal event. Nothing to do.

WHAT THIS DOES NOT DO: close, archive, repair, retrofit, delete, or judge whether a run
should have closed. Run journals are append-only history; the graph contract
(f015053eb8c7 §384) forbids fabricated retrospective authority. Disposition is per-run
judgement for each run's owner (task f0154c2ecc30 names this explicitly).

THE TERMINAL_EVENTS SET IS THE WHOLE CORRECTNESS: the census's first version knew only
the dev pipeline's `dev_closed` and applied it to every kind, so test-, doc- and release-
runs were counted unclosed by construction, and that wrong answer was reported and filed
before it was caught (f015aee4cdd5 §Correction). If a new pipeline kind ships, add its
terminal event to TERMINAL_EVENTS or its runs will read as permanently open.
"""
from __future__ import annotations

import sys as _sys, os as _os
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__))))

import argparse
import datetime
import json
import sys
from pathlib import Path

#: The canonical dev-close receipt kind, imported rather than spelled. A literal
#: copy lived here from this tool's promotion until 2026-09-19 (talos-t87), which
#: is precisely the defect `test_close_receipt_one_source_ac4.py` exists to refuse
#: — it was RED, naming this file, and it was right. The lesson in the comment
#: immediately below was already written; the copy above it was added anyway.
from lib.close_receipt import CANONICAL_RECEIPT_KIND  # noqa: E402

#: Every pipeline kind's own terminal event. This set is the whole correctness of
#: this script — see the module docstring.
from lib.terminal_events import TERMINAL_EVENTS  # noqa: E402 — one home for "has this run ended?" (talos-t86, d1811bb1f);
                                               # a hardcoded copy here went stale within an hour of promotion — the
                                               # single-source lesson this registry exists to teach.



def scan(journal: Path) -> dict:
    closed, last_ts, first_ts, torn, events = False, None, None, 0, 0
    for line in journal.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except Exception:
            torn += 1          # a torn tail is real; never silently an absence
            continue
        events += 1
        data = ev.get("data") or {}
        if ev.get("ts"):
            first_ts = first_ts or ev["ts"]
            last_ts = ev["ts"]
        if ev.get("event") in TERMINAL_EVENTS or data.get("receipt_kind") == CANONICAL_RECEIPT_KIND:
            closed = True
    return {"run": journal.parent.name, "closed": closed, "events": events,
            "first_event": first_ts, "last_event": last_ts, "torn_lines": torn}


def age_days(ts: str | None, today: datetime.date) -> int | None:
    if not ts:
        return None
    try:
        return (today - datetime.date(*map(int, ts[:10].split("-")))).days
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--studio-root", default=".")
    ap.add_argument("--stale-days", type=int, default=30,
                    help="quiet for longer than this and an open run is STALE (default 30)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    root = Path(args.studio_root).resolve()
    if not (root / "vault").is_dir():
        print(f"not a Studio (no vault/ folder): {root}", file=sys.stderr)
        return 2
    # A Studio that has never run a pipeline has no folder yet. That is an answer, not an error
    # (f015244d3be6): an error here made every startup status of such a Studio say UNAVAILABLE.
    runs_dir = root / "vault" / "pipeline-runs"

    today = datetime.datetime.now(datetime.timezone.utc).date()
    rows = []
    for j in sorted(runs_dir.glob("*/run.jsonl")):
        r = scan(j)
        a = age_days(r["last_event"], today)
        r["age_days"] = a
        if r["closed"]:
            r["bucket"] = "CLOSED"
        elif a is None or a > args.stale_days:
            r["bucket"] = "OPEN-STALE"
        else:
            r["bucket"] = "OPEN-RECENT"
        rows.append(r)

    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    if not rows:
        print(f"no pipeline runs under {runs_dir}")
        return 0

    counts = {b: sum(1 for r in rows if r["bucket"] == b)
              for b in ("OPEN-STALE", "OPEN-RECENT", "CLOSED")}
    print(f"pipeline run journals under {runs_dir}: {len(rows)}")
    print(f"stale threshold: no activity for more than {args.stale_days} days\n")
    for b, n in counts.items():
        print(f"  {b:12} {n:4}")

    stale = sorted((r for r in rows if r["bucket"] == "OPEN-STALE"),
                   key=lambda r: r["last_event"] or "")
    if stale:
        print(f"\nThe {len(stale)} open and quiet (oldest first):\n")
        for r in stale:
            print(f"  {str(r['age_days']):>5}d quiet  {r['last_event'] or '?':21}  "
                  f"{r['run']:48}  {r['events']} events")

    torn = [r for r in rows if r["torn_lines"]]
    if torn:
        print(f"\n  note: {len(torn)} journal(s) carry unparseable line(s) — counted as "
              "neither present nor absent:")
        for r in torn:
            print(f"    {r['run']}  ({r['torn_lines']} line(s))")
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
