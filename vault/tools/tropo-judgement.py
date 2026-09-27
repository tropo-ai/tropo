#!/usr/bin/env python3
"""---
uid: f015db99ecf0
name: judgement
type: tool
title: Record a ruling or a decision about a piece of work
description: One gesture writes the principal's words verbatim (a ruling) or an agent's call with one line of reason (a decision) as an event that names the work it governs.
status: active
owner: argus
domain: Judgement events on the work they govern; read back through orient.
trigger_description: Reach for this the moment the principal rules on a piece of work, or the moment you make a call about one that a successor would need to know. Lessons, mistakes and how to work with the principal do not belong here; they stay in memory and the letter.
spawnable_by: [all-executives]
transport: cli
implementation_kind: python
cli_command: python3 vault/tools/tropo-judgement.py
script_path: vault/tools/tropo-judgement.py
input:
  type: object
  properties:
    gesture: {type: string, enum: [ruling, decision]}
    as: {type: string}
    work: {type: string}
    by: {type: string}
    words: {type: string}
    words_file: {type: string}
    call: {type: string}
    reason: {type: string}
  required: [gesture, as, work]
output:
  type: object
  properties:
    recorded: {enum: [ruling, decision]}
    type: {enum: [tropo.ruling.recorded, tropo.decision.made]}
    work: {type: string}
    event_uid: {type: string}
commissioned: '2026-09-20'
commissioned_by: argus-a189
modified: '2026-09-20'
schema_version: 2
capsule_version: '1.8'
extraction_scope: ship
refs: [f0152aba5a10]
---

Record a RULING or a DECISION about a piece of work, at the moment it is made.

Dev-spec f0152aba5a10 AC5 (argus-a185), built by argus-a189 2026-09-20.

WHY IT EXISTS. v1.100's outcome sentence is that an agent can walk in cold and
learn what was decided and why from the Studio's own records. Until now a
ruling was a sentence inside one of several thousand free-text messages, and a
decision was whatever its maker remembered to write down. Neither named the
work it governed, so neither could be asked for.

TWO GESTURES, ONE EACH, and the difference is who is speaking:

    ruling     the PRINCIPAL's words, verbatim, recorded by whoever heard them.
               The tool never rephrases, trims, summarises or normalises them.
               A reviewer should treat any change to those bytes as a defect.
    decision   an AGENT's own call, with one line of reason.

Both name the work they govern with the same work reference every other event
uses (`--work`), and both go through the ONE gated emit door
(`tropo-emit-event.py`, strict) as a subprocess — this tool keeps no second
path to the bus.

WHAT DOES NOT BELONG HERE (Mike's ruling of 2026-09-18, and the boundary is
deliberate): lessons, mistakes, and how to work with Mike stay in memory and
the letter. Rulings and decisions become events.

    python3 vault/tools/tropo-judgement.py ruling --as argus --work <uid> \\
        --by mike --words "Lock it."
    python3 vault/tools/tropo-judgement.py ruling --as argus --work <uid> \\
        --by mike --words-file path/to/exact-words.txt
    python3 vault/tools/tropo-judgement.py decision --as argus --work <uid> \\
        --call "Refuse, never raise" --reason "the bus is append-only"

Exit 0 and one line of JSON naming the event when it landed. Nonzero, and the
emit door's own words, when it did not. It never prints success for an event
that was not written.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import event_types  # noqa: E402

RULING = "tropo.ruling.recorded"
DECISION = "tropo.decision.made"


def _words(args) -> str:
    """The principal's words, byte for byte. No strip, no normalisation."""
    if args.words_file:
        return Path(args.words_file).read_bytes().decode("utf-8")
    return args.words


def build(args) -> tuple:
    """(event_type, data) for this gesture. Pure, so it can be read at a glance."""
    if args.gesture == "ruling":
        words = _words(args)
        if not words.strip():
            raise SystemExit("ERROR: a ruling with no words is not a ruling")
        return RULING, {"words": words, "said_by": args.by, "recorded_by": args.as_agent}
    if "\n" in args.reason:
        raise SystemExit("ERROR: --reason is ONE line. A decision that needs a paragraph "
                         "needs a decision record, not a longer event.")
    return DECISION, {"call": args.call, "reason": args.reason, "made_by": args.as_agent}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Record a ruling (the principal's words, verbatim) or a decision (an "
                    "agent's call, one line of reason) about a piece of work.")
    sub = parser.add_subparsers(dest="gesture", required=True)
    for name in ("ruling", "decision"):
        p = sub.add_parser(name)
        p.add_argument("--as", dest="as_agent", required=True, help="the agent recording this")
        p.add_argument("--work", required=True, help="uid of the work this governs")
        if name == "ruling":
            p.add_argument("--by", required=True, help="who said it (the principal)")
            source = p.add_mutually_exclusive_group(required=True)
            source.add_argument("--words", help="the exact words")
            source.add_argument("--words-file", help="a file holding the exact words")
        else:
            p.add_argument("--call", required=True, help="the call that was made")
            p.add_argument("--reason", required=True, help="one line of why")
    args = parser.parse_args()

    event_type, data = build(args)
    for complaint in event_types.check(event_type, {**data, "work": args.work}):
        # Said here too, so a type dropped from the registry is named by the
        # gesture that depends on it, not only by the door.
        print(f"WARN: {complaint}", file=sys.stderr)
    done = subprocess.run(
        [sys.executable, "-B", str(TOOLS / "tropo-emit-event.py"),
         "--type", event_type, "--source", f"/agents/{args.as_agent}", "--as", args.as_agent,
         "--lifecycle", "evergreen", "--work", args.work, "--data", json.dumps(data)],
        capture_output=True, text=True)
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        print(f"ERROR: the {args.gesture} was NOT recorded (emit exited {done.returncode})",
              file=sys.stderr)
        return done.returncode or 1
    sys.stderr.write(done.stderr)
    emitted = json.loads(done.stdout)
    print(json.dumps({"recorded": args.gesture, "type": event_type, "work": args.work,
                      "event_uid": emitted.get("event_uid") or emitted.get("id")}))
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
