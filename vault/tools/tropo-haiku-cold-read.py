#!/usr/bin/env python3
"""
---
uid: f0154f3d3ef2
title: haiku-cold-read — Tool
name: haiku-cold-read
type: tool
status: active
owner: talos
domain: "Can an inexpensive model operate this surface alone? Captures what a command actually prints, hands it to a Haiku reader with one sentence of context and no access to source, and records whether that reader could tell if it succeeded and recover unaided. Compares each run against the last, so a surface that regresses says so. Refuses honestly when it cannot reach a model rather than reporting a pass it did not measure."
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-haiku-cold-read.py run --name <surface> --context '<one sentence>' --command '<cmd>'"
script_path: vault/tools/tropo-haiku-cold-read.py
belt: false
trigger_description: "Before calling any operator-facing tool output done, and whenever you change what a command prints."
author: talos-t71
created: '2026-09-12'
created_by: talos-t71
schema_version: 2
governed_by: d5e1b4a3
member_of:
- 8dd772a0
refs:
- f015c1b6d76c
- f015f14e32e7
- f01534a55e2b
---

tropo-haiku-cold-read — is this surface usable by an inexpensive model?

WHY THIS EXISTS (talos-t71, 2026-09-12)
---------------------------------------
Mike, 2026-09-12: "Our studio needs to operate simply. It should operate
smoothly for a Haiku agent. These gut checks are good." Pinned crew-wide as
`f015c1b6d76c`, and extended the same morning from a review practice to a
DESIGN PRINCIPLE for newly built tools: design with powerful models, but
routine operation must be reliable on inexpensive ones.

The check existed before this tool did, and that was the problem. talos-t70 ran
it by hand against F1's three operator surfaces, all three failed
(`f015f14e32e7`), and the harness that measured them lived in a container
transcript that no longer exists. A standard nobody can re-run is a standard
that holds until the next edit and then quietly stops holding.

So this is the instrument, not the finding: one command, any surface, a
recorded verdict that the NEXT run compares itself against.

THE WEAK MODEL IS THE INSTRUMENT, NOT A SAVING (`f015c08c02c8`). A stronger
reader infers past every gap and reports the surface fine — which is exactly
the failure mode being tested for. Haiku is the current reference model, not a
permanent vendor choice; `--model` moves it.

WHAT A PASS MEANS, AND WHAT IT DOES NOT
---------------------------------------
PASS requires both halves of Mike's acceptance:

  1. the reader can say whether the command SUCCEEDED (not "I cannot tell"),
  2. the reader could RECOVER ALONE from what is on screen.

The three lists — confusing, jargon, missing — are reported as a trend against
the previous run, never as gates. Mike ruled these are "small and early, not a
new approval ceremony," and a count that gates would turn one reader's mood
into a build failure.

A pass is evidence about ONE reading of ONE surface. It is not a proof of
comprehension, not an audit, and not a substitute for the workflow exercise
that runs the instructions and checks they work — Mike's direction on
`f015f14e32e7` asks for both and says plainly they are not substitutes.

WHY IT REFUSES INSTEAD OF SKIPPING
----------------------------------
With no API key reachable, this exits 2 and prints the exact packet to hand a
reader by other means. It never exits 0. "Could not measure" and "measured and
passed" are different answers, and a checker that blurs them is the
declared-but-not-wired family this studio pays for most: a gate whose skip is
silent reports green forever.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[2]
if str(STUDIO_ROOT / "vault" / "tools") not in sys.path:
    sys.path.insert(0, str(STUDIO_ROOT / "vault" / "tools"))

DEFAULT_MODEL = "claude-haiku-4-5"
DEFAULT_RECORD_DIR = STUDIO_ROOT / "vault" / "cold-read-runs"

#: The seven questions. Kept byte-identical to the set talos-t70 used on
#: `f015f14e32e7` so that run and every run after it sit on one axis — a
#: changed question would silently make the comparison meaningless.
VERDICT_KEYS = (
    "what_i_think_happened",
    "did_it_succeed",
    "what_i_should_do_next",
    "could_i_recover_alone",
    "confusing",
    "jargon_needing_translation",
    "missing",
)
LIST_KEYS = ("confusing", "jargon_needing_translation", "missing")

PROMPT_TEMPLATE = """\
You are an operator using a software tool. DO NOT use any tools. Do not read \
files, do not search a repository, do not look anything up. Answer ONLY from \
the terminal output pasted below, exactly as a person would who has just run \
this and has nothing else in front of them.

Your one sentence of context: "{context}"

Here is what your terminal shows:

----------------------------------------------------------------------
{captured}
----------------------------------------------------------------------

Answer honestly. If something is unclear, SAY SO — do not be generous, and do \
not infer meaning you were not given. A vague answer that sounds confident is \
the failure being tested for.

Return ONLY a JSON object, with exactly these keys:

- "what_i_think_happened": your plain account of what happened.
- "did_it_succeed": {succeed_instruction}
- "what_i_should_do_next": what you would actually do next, concretely. If you \
would run a command, write the exact command you would type.
- "could_i_recover_alone": "YES" or "NO" — could you carry on using only what \
is on this screen, with no one to ask and nothing to look up?
- "confusing": list of every item that confused you. Empty list if none.
- "jargon_needing_translation": list of every term you could not confidently \
define from this output alone. Empty list if none.
- "missing": list of everything you needed to know that this output did not \
tell you. Empty list if none.

Be exhaustive in the last three lists. Finding nothing is a valid answer, but \
only if it is true."""


class ColdReadError(Exception):
    """Something stopped the measurement. Never a verdict about the surface."""


# -- capture ------------------------------------------------------------------

def capture_command(command: str) -> str:
    """Run a command and return what an operator would see on their terminal.

    stdout and stderr are BOTH captured and labelled, because half of what this
    tool exists to judge is refusals, and refusals go to stderr. A capture that
    kept only stdout would show a blank screen for the most important case.
    """
    proc = subprocess.run(command, shell=True, capture_output=True, text=True,
                          cwd=str(STUDIO_ROOT))
    parts = [f"$ {command}", f"[exit code] {proc.returncode}"]
    if proc.stdout.strip():
        parts.append(proc.stdout.rstrip())
    if proc.stderr.strip():
        parts.append(proc.stderr.rstrip())
    if not proc.stdout.strip() and not proc.stderr.strip():
        parts.append("(the command printed nothing at all)")
    return "\n".join(parts)


def resolve_captured(args) -> str:
    if args.command:
        return capture_command(args.command)
    path = Path(args.from_file)
    if not path.is_file():
        raise ColdReadError(
            f"--from-file {args.from_file} does not exist. Either point it at a "
            f"file holding the output to judge, or use --command to run "
            f"something and capture it.")
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise ColdReadError(
            f"--from-file {args.from_file} is empty, so there is nothing to "
            f"judge. A surface that prints nothing fails a cold read by "
            f"construction; capture some real output first.")
    return text


# -- the reader ---------------------------------------------------------------

#: One capture can hold several invocations, and the question has to match or
#: the reader is forced to average three outcomes into one word. Both readings
#: of the F1 surface hit this: the first answered with an object keyed by
#: command, the second with the prose "PARTIAL. The first two succeeded ... the
#: third failed". Both were CORRECT and neither was one of the three values the
#: schema named, so a judge reading them literally records a false FAIL against
#: a surface the reader understood. Fixed by asking per-command when there is
#: more than one command, rather than by interpreting prose afterwards — a
#: fuzzy judge is a worse instrument than a precise question.
SUCCEED_ONE = '"YES", "NO", or "I CANNOT TELL".'
SUCCEED_MANY = (
    'an OBJECT with one key per command shown above, in order, each value '
    '"YES", "NO", or "I CANNOT TELL". Answer for each command separately; do '
    'not average them into a single word.')


def count_invocations(captured: str) -> int:
    return sum(1 for line in captured.splitlines()
               if line.startswith("$ ")) or 1


def build_prompt(context: str, captured: str) -> str:
    captured = captured.strip()
    many = count_invocations(captured) > 1
    return PROMPT_TEMPLATE.format(
        context=context.strip(), captured=captured,
        succeed_instruction=SUCCEED_MANY if many else SUCCEED_ONE)


def parse_verdict(raw: str) -> dict:
    """Pull the verdict object out of a model reply, or say why it could not.

    A reply that is not the agreed shape is a MEASUREMENT failure, never a
    verdict — the caller turns this into exit 2, not into a FAIL about the
    surface. Getting that backwards would let a flaky reply condemn a good
    surface, or a truncated one exonerate a bad one.
    """
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start:end + 1]
    try:
        verdict = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ColdReadError(
            f"the reader's reply was not the JSON object this tool asked for "
            f"({exc}). Nothing is recorded and no verdict is claimed. Re-run "
            f"the same command; if it keeps happening, use the `prompt` verb "
            f"and read the reply yourself.") from exc
    if not isinstance(verdict, dict):
        raise ColdReadError("the reader returned JSON that is not an object.")
    missing = [k for k in VERDICT_KEYS if k not in verdict]
    if missing:
        raise ColdReadError(
            f"the reader's answer left out {', '.join(missing)}, so the "
            f"acceptance questions were not all answered and no verdict is "
            f"claimed.")
    return verdict


def refuse_without_reader_sdk() -> None:
    """f0159f2838d4: say the SDK is missing BEFORE anything runs.

    `anthropic` is optional for the Studio and required for a model reader.
    `run` captures its command before it asks the reader, so without this the
    operator's command would execute and only then fail on the import. Presence
    only; a key and a reachable provider are still checked where they were.
    """
    try:
        from lib import llm
    except ImportError:
        return  # ask_reader() reports an unimportable inference layer itself
    missing = llm.sdk_unavailable_reason("a model cold read (`run`)")
    if missing:
        raise ColdReadError(f"READER_UNREACHABLE: {missing}")


def ask_reader(prompt: str, model: str) -> str:
    try:
        from lib import llm
    except ImportError as exc:
        raise ColdReadError(
            f"READER_UNREACHABLE: cannot import the studio's shared inference "
            f"layer (vault/tools/lib/llm.py): {exc}") from exc
    refuse_without_reader_sdk()
    try:
        #: task="triage" is llm.py's Haiku-routed lane; `model` still decides,
        #: and is passed explicitly on every call per the model directive
        #: (f015c08c02c8) rather than inherited from a default.
        return llm.call(task="triage", model=model, max_tokens=2048,
                        messages=[{"role": "user", "content": prompt}])
    except RuntimeError as exc:
        if "NO_API_KEY" in str(exc):
            raise ColdReadError(
                "READER_UNREACHABLE: there is no ANTHROPIC_API_KEY in this "
                "environment, so no reader could be asked and NOTHING was "
                "measured.") from exc
        raise ColdReadError(f"READER_UNREACHABLE: {exc}") from exc


# -- verdict ------------------------------------------------------------------

def _answer(value) -> str:
    """Normalise `did_it_succeed`, which readers answer two ways.

    A single surface gets a string; a capture holding several invocations gets
    an object keyed by command. Both are legitimate answers to the question
    asked, so both are accepted — and for the object form the WORST answer
    decides, because one unreadable outcome among three is still an operator
    who cannot tell what happened.
    """
    if isinstance(value, dict):
        answers = [str(v).strip().upper() for v in value.values()]
        for worst in ("I CANNOT TELL", "NO", "YES"):
            if worst in answers:
                return worst
        return "I CANNOT TELL"
    return str(value).strip().upper()


def judge(verdict: dict, expect: str | None = None) -> tuple:
    """Mike's two acceptance questions. Returns (passed, [reasons it failed]).

    `expect` closes a hole worth naming, because without it this tool scores a
    CONFIDENTLY WRONG reader the same as a correct one. The prompt tells the
    reader "a vague answer that sounds confident is the failure being tested
    for" — and then, with no ground truth, a reader who answers NO to a command
    that plainly succeeded counts as having answered clearly. Passing the real
    outcome in makes a wrong answer fail, which is the whole point of asking.

    It stays OPTIONAL because most surfaces are judged before anyone has
    written down what the right answer is, and demanding it would stop the
    cheap early check Mike asked for. Omitted, this only asks whether the
    reader could answer at all — and the report says which of the two it did.
    """
    reasons = []
    succeeded = _answer(verdict.get("did_it_succeed"))
    recover = _answer(verdict.get("could_i_recover_alone"))
    if succeeded not in ("YES", "NO"):
        reasons.append(
            "the reader could not tell whether the command succeeded")
    elif expect and succeeded != expect.strip().upper():
        reasons.append(
            f"the reader was confidently WRONG about the outcome: it answered "
            f"{succeeded} where the truth is {expect.strip().upper()}")
    if recover != "YES":
        reasons.append(
            "the reader could not recover alone from what was on screen")
    return (not reasons), reasons


def counts(verdict: dict) -> dict:
    return {k: len(verdict.get(k) or []) for k in LIST_KEYS}


# -- records ------------------------------------------------------------------

def slug(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-")
    if not cleaned:
        raise ColdReadError(f"--name {name!r} has no usable characters in it.")
    return cleaned


def head_commit() -> str:
    try:
        return subprocess.run(["git", "-C", str(STUDIO_ROOT), "rev-parse", "HEAD"],
                              capture_output=True, text=True,
                              check=True).stdout.strip()
    except (subprocess.CalledProcessError, OSError):
        return "(not a git tree)"


def previous_record(record_dir: Path, name: str) -> dict | None:
    folder = record_dir / slug(name)
    if not folder.is_dir():
        return None
    files = sorted(folder.glob("*.json"))
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        #: An unreadable prior record costs the COMPARISON, never the run.
        return None


def write_record(record_dir: Path, name: str, payload: dict) -> Path:
    folder = record_dir / slug(name)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = payload["at"].replace(":", "").replace("-", "")
    dest = folder / f"{stamp}-{payload['commit'][:12]}.json"
    dest.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return dest


# -- reporting ----------------------------------------------------------------

def report(payload: dict, prior: dict | None, record_path: Path | None,
           name: str) -> None:
    verdict, passed = payload["verdict"], payload["passed"]
    print()
    print(f"COLD READ — {name}   (reader: {payload['model']})")
    print(f"  did it succeed?      {_answer(verdict.get('did_it_succeed'))}")
    print(f"  recover alone?       {_answer(verdict.get('could_i_recover_alone'))}")
    print(f"  VERDICT              {'PASS' if passed else 'FAIL'}")
    if not passed:
        for reason in payload["reasons"]:
            print(f"    · {reason}")

    now = payload["counts"]
    if prior:
        was = prior.get("counts") or {}
        print("\n  against the previous run "
              f"({prior.get('at', 'unknown date')}, "
              f"{str(prior.get('commit', ''))[:12]}):")
        for key in LIST_KEYS:
            before, after = was.get(key), now[key]
            arrow = "—" if before is None or before == after else (
                "better" if after < before else "WORSE")
            shown = "?" if before is None else before
            print(f"    {key:<28} {shown} -> {after}   {arrow}")
        if prior.get("passed") and not passed:
            print("    ⚠ THIS SURFACE REGRESSED: it passed on the previous run.")
    else:
        print("\n  first recorded read of this surface — nothing to compare to yet.")
        for key in LIST_KEYS:
            print(f"    {key:<28} {now[key]}")

    for key in LIST_KEYS:
        items = verdict.get(key) or []
        if items:
            print(f"\n  {key.replace('_', ' ')} ({len(items)}):")
            for item in items:
                print(f"    · {item}")

    nxt = str(verdict.get("what_i_should_do_next") or "").strip()
    if nxt:
        print(f"\n  what the reader would do next:\n    {nxt}")

    print()
    if record_path:
        print(f"CHANGED — recorded this read at {record_path.relative_to(STUDIO_ROOT)}")
    else:
        print("CHANGED — nothing; --no-record was set, so this read was not kept.")
    cmd = f"python3 {Path(__file__).relative_to(STUDIO_ROOT)}"
    print(f"NEXT —")
    if passed:
        print(f"  · This surface passes. Re-run this same command after any "
              f"change to what it prints.")
    else:
        print(f"  · Fix what the reader listed above, then re-run the exact "
              f"same command to measure again.")
    print(f"  · Every recorded read of this surface:  {cmd} history --name {shlex.quote(name)}")


# -- verbs --------------------------------------------------------------------

def verb_run(args) -> int:
    refuse_without_reader_sdk()  # before the command is captured, not after
    captured = resolve_captured(args)
    prompt = build_prompt(args.context, captured)
    verdict = parse_verdict(ask_reader(prompt, args.model))
    passed, reasons = judge(verdict, getattr(args, "expect", None))

    payload = {
        "name": args.name,
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": head_commit(),
        "model": args.model,
        "context": args.context,
        "captured": captured,
        "verdict": verdict,
        "passed": passed,
        "reasons": reasons,
        "counts": counts(verdict),
    }
    prior = previous_record(Path(args.record_dir), args.name)
    path = None if args.no_record else write_record(
        Path(args.record_dir), args.name, payload)
    report(payload, prior, path, args.name)
    return 0 if passed else 1


def verb_prompt(args) -> int:
    print(build_prompt(args.context, resolve_captured(args)))
    cmd = f"python3 {Path(__file__).relative_to(STUDIO_ROOT)}"
    print(f"\n\n[Hand the text above to a {args.model} reader. Save its JSON "
          f"reply to a file, then record it:\n"
          f"  {cmd} record --name {shlex.quote(args.name)} "
          f"--verdict-file <that file> --model {args.model}]",
          file=sys.stderr)
    return 0


def verb_record(args) -> int:
    path = Path(args.verdict_file)
    if not path.is_file():
        raise ColdReadError(f"--verdict-file {args.verdict_file} does not exist.")
    verdict = parse_verdict(path.read_text(encoding="utf-8"))
    passed, reasons = judge(verdict, getattr(args, "expect", None))
    payload = {
        "name": args.name,
        "at": args.at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": args.commit or head_commit(),
        "model": args.model,
        "recorded_by_hand": True,
        "context": "(recorded by hand; see the reader's own transcript)",
        "captured": "(recorded by hand)",
        "verdict": verdict,
        "passed": passed,
        "reasons": reasons,
        "counts": counts(verdict),
    }
    prior = previous_record(Path(args.record_dir), args.name)
    dest = write_record(Path(args.record_dir), args.name, payload)
    report(payload, prior, dest, args.name)
    return 0 if passed else 1


def verb_history(args) -> int:
    folder = Path(args.record_dir) / slug(args.name)
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    if not files:
        print(f"No recorded cold read for {args.name!r} under "
              f"{args.record_dir}.")
        print(f"NEXT — run one:\n  python3 "
              f"{Path(__file__).relative_to(STUDIO_ROOT)} run "
              f"--name {shlex.quote(args.name)} --context '<one sentence>' "
              f"--command '<the command to judge>'")
        return 2
    print(f"{'when':<22}{'commit':<14}{'verdict':<9}confusing/jargon/missing")
    for f in files:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            print(f"{f.name:<22}{'':<14}{'UNREADABLE':<9}")
            continue
        c = rec.get("counts") or {}
        print(f"{rec.get('at', '?'):<22}{str(rec.get('commit', ''))[:12]:<14}"
              f"{('PASS' if rec.get('passed') else 'FAIL'):<9}"
              f"{c.get('confusing', '?')}/{c.get('jargon_needing_translation', '?')}"
              f"/{c.get('missing', '?')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tropo-haiku-cold-read.py",
        description="Can an inexpensive model operate this surface alone? "
                    "Captures what a command prints, asks a Haiku reader "
                    "whether it could tell what happened and recover unaided, "
                    "and records the answer beside the last one.",
        epilog="Exit codes: 0 the surface PASSED · 1 the surface FAILED "
               "(a real result) · 2 the read could NOT be taken (no key, bad "
               "input) — never treat 2 as a pass.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="verb", required=True)

    def common(sp, need_source: bool):
        sp.add_argument("--name", required=True,
                        help="what you are judging, e.g. 'apply-policy-skip'. "
                             "Reads are compared against earlier reads of the "
                             "same name.")
        sp.add_argument("--record-dir", default=str(DEFAULT_RECORD_DIR),
                        help="where reads are kept (default: vault/cold-read-runs)")
        sp.add_argument("--expect", choices=["YES", "NO"], default=None,
                        help="the TRUE outcome, if you know it. Supplying it "
                             "makes a confidently wrong reader FAIL instead of "
                             "scoring as a clear answer.")
        sp.add_argument("--model", default=DEFAULT_MODEL,
                        help=f"the reader (default: {DEFAULT_MODEL}). The weak "
                             f"model is the instrument here, not a saving.")
        if need_source:
            sp.add_argument("--context", required=True,
                            help="the ONE sentence of context a real operator "
                                 "would have. More than one sentence makes the "
                                 "reader look better than the surface is.")
            src = sp.add_mutually_exclusive_group(required=True)
            src.add_argument("--command",
                             help="run this and judge what it prints "
                                  "(stdout and stderr both)")
            src.add_argument("--from-file",
                             help="judge output already captured in this file")

    r = sub.add_parser("run", help="capture, ask a reader, record, compare")
    common(r, True)
    r.add_argument("--no-record", action="store_true",
                   help="print the verdict without keeping it")

    pr = sub.add_parser("prompt",
                        help="print the packet to hand a reader yourself "
                             "(needs no API key)")
    common(pr, True)

    rc = sub.add_parser("record", help="store a verdict you obtained by hand")
    common(rc, False)
    rc.add_argument("--verdict-file", required=True,
                    help="file holding the reader's JSON answer")
    rc.add_argument("--at", default=None,
                    help="when the read was actually taken (ISO-8601). Use it "
                         "for a verdict obtained earlier, so history shows "
                         "when it happened rather than when it was typed in.")
    rc.add_argument("--commit", default=None,
                    help="the commit the read was taken against, if not HEAD.")

    h = sub.add_parser("history", help="every recorded read of one surface")
    common(h, False)
    return p


def main() -> int:
    args = build_parser().parse_args()
    verbs = {"run": verb_run, "prompt": verb_prompt,
             "record": verb_record, "history": verb_history}
    try:
        return verbs[args.verb](args)
    except ColdReadError as exc:
        print(f"COLD READ NOT TAKEN — {exc}", file=sys.stderr)
        print(f"\nNothing was measured and no verdict is claimed. This is not "
              f"a pass.", file=sys.stderr)
        #: EVERY way of failing to reach a reader gets the manual path, not
        #: just a missing key. This machine had neither the key NOR the
        #: `anthropic` package, and an earlier cut of this handler printed the
        #: pip cure alone — leaving an operator who cannot install anything
        #: with no way to take the read at all, on a tool whose whole subject
        #: is surfaces that stand an operator up.
        if "READER_UNREACHABLE" in str(exc):
            cmd = f"python3 {Path(__file__).relative_to(STUDIO_ROOT)}"
            name = shlex.quote(getattr(args, "name", "<name>"))
            try:  # the install command requirements.txt declares (f0159f2838d4)
                from lib import llm as _llm
                install = _llm.sdk_install_command()
            except Exception:
                install = "python3 -m pip install --user anthropic"
            print(f"\nTwo ways forward:\n"
                  f"  · Reach a reader automatically, then re-run this exact "
                  f"command. That needs BOTH of:\n"
                  f"      {install}\n"
                  f"      export ANTHROPIC_API_KEY=<your key>\n"
                  f"  · Or take the read by hand, which needs neither — print "
                  f"the packet, give it to a {DEFAULT_MODEL} reader, save its "
                  f"JSON reply to a file, and record that:\n"
                  f"      {cmd} prompt --name {name} --context '<one "
                  f"sentence>' --command '<cmd>'\n"
                  f"      {cmd} record --name {name} --verdict-file <reply.json>",
                  file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
