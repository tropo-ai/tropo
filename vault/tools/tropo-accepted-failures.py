#!/usr/bin/env python3
"""tropo-accepted-failures — the one accepted-failures list (dev-spec f0153453e447).

A red counts as accepted only when the list names it, with a kind, a reason, an owner and a task.
Everything else in a run is new, whatever main or the last release did. The list is
vault/tools/tests/accepted-failures.json; this is its command line, and lib/accepted_failures.py is
its one reader and writer.

    check [--filter X] [--include-environmental] [--include-slow] [--from-archive DIR] [--save-observed DIR]
        Observe a run of the committed runner on this tree (or read an observed archive), then say in
        one line which reds are accepted, which are new and which listed reds have cleared.
          exit 0  tests executed, no new identity, no list defect
          exit 1  new identities, or a list defect: each named
          exit 2  usage, an unreadable list, or a runner that differs from its committed source
          exit 3  the run could not answer: observer incomplete, any UNMEASURED suite, or zero tests
                  executed (a run that executed nothing never exits 0)
        Flags default to the runner's own defaults, so an everyday gate does not pay for --include-slow
        (test_release_folder alone takes about 17 minutes). The seed and the release capture pass both.
        --save-observed keeps the observed archive, which is what `seed --from` reads.
    seed --from OBSERVED_DIR --by WHO --reason TEXT
        Every current red as an undispositioned, method-level entry. Refuses a non-empty list.
    set KEY [--subcase S] --kind K --reason TEXT --owner WHO --task UID [--by WHO]
    add KEY [--subcase S] --kind K --reason TEXT --owner WHO --task UID --by WHO
        Refuses (exit 2, file unchanged) unless --by is given and --reason contains KEY.
    remove KEY [--subcase S] --reason TEXT
    show [--json]

An absent list is the empty list. Every write validates the list first, so a hand-edited ceiling is
refused, not quietly repaired. Nothing verifies --by: a guard prevents a mistake, it does not enforce
security. The list keeps no change history; git is the history.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import accepted_failures as af  # noqa: E402
from lib import suite_capture as sc  # noqa: E402
from lib import tropo_roots as _roots  # noqa: E402  (resolves from THIS copy's location)

ROOT = Path(_roots.STUDIO_ROOT)
LIST_PATH = ROOT / af.LIST_REL


def _say(text, stream=None):
    print(text, file=stream or sys.stdout)


def _fail(text):
    _say("accepted-failures: ERROR — " + text, sys.stderr)
    return 2


def _today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def _load(need_valid=False):
    """(doc, bytes) or an exit code. A write path needs a valid list: a hand-edited ceiling is named."""
    try:
        doc, data = af.read(LIST_PATH)
    except af.ListUnreadable as exc:
        return _fail(str(exc))
    if need_valid:
        problems = af.validate(doc)
        if problems:
            _say(f"accepted-failures: LIST DEFECT — {af.problems_text(problems)}")   # the one spelling (AC5)
            for extra in problems[3:]:
                _say(f"  list defect: {extra}")
            _say("nothing was written; fix the list (git shows what changed) and run the command again")
            return 1
    return doc, data


def _identity(args):
    return args.key, args.subcase


def _write(doc):
    try:
        af.write(LIST_PATH, doc)
    except af.GrowthRefused as exc:
        return _fail(str(exc))
    total, undisp = af.counts(doc)
    _say(f"accepted-failures: written — {total} entries, {undisp} undispositioned")
    return 0


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------

def _observe(args):
    """The derived run and nothing else: a directory the observer wrote, then derive() over it."""
    options = []
    if args.filter:
        options += ["--filter", args.filter]
    if args.include_environmental:
        options.append("--include-environmental")
    if args.include_slow:
        options.append("--include-slow")
    options.append("--json")
    keep = Path(args.save_observed) if args.save_observed else None
    with tempfile.TemporaryDirectory(prefix="accepted-failures-check-") as tmp:
        target = keep or Path(tmp) / "observed"
        # The same scrub the release capture gives its run: no inherited GIT_*, PYTHONPATH or nesting marker.
        with sc._run_environment(os.urandom(8).hex()):
            sc.observe_runner(ROOT / sc.RUNNER_REL, target, options)
        return sc.derive(target)


def cmd_check(args):
    loaded = _load()
    if isinstance(loaded, int):
        return loaded
    doc, data = loaded
    problems = af.validate(doc)
    if problems:
        result = af.outcome({"suites": {}}, doc, af.sha12(data))
        _say("\n".join(result["lines"]))
        return result["exit"]
    try:
        if args.from_archive:
            derived = sc.derive(args.from_archive)
        else:
            derived = _observe(args)
    except json.JSONDecodeError as exc:
        # BEFORE ValueError, which it is a subclass of: one clause used to hide two causes (review 269
        # finding 4). A corrupt archive says so here; observe_runner's own refusal keeps its own words.
        return _fail(f"the observed archive is not readable JSON ({exc.msg}, line {exc.lineno}): "
                     f"a corrupt archive, not a runner that differs from its committed source")
    except ValueError as exc:
        return _fail(str(exc))  # the observer's own refusal, e.g. a runner that differs from its committed source
    except (OSError, KeyError, TypeError) as exc:
        return _fail(f"the observed run could not be read: {type(exc).__name__}: {exc}")
    result = af.outcome(derived, doc, af.sha12(data))
    _say("\n".join(result["lines"]))
    return result["exit"]


# ---------------------------------------------------------------------------
# seed, set, add, remove, show
# ---------------------------------------------------------------------------

def cmd_seed(args):
    loaded = _load(need_valid=True)
    if isinstance(loaded, int):
        return loaded
    doc, _data = loaded
    observed = Path(args.from_dir)
    try:
        derived = sc.derive(observed)
        manifest = json.loads((observed / "manifest.json").read_text(encoding="utf-8"))
        manifest_sha = af.digest((observed / "manifest.json").read_bytes())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return _fail(f"cannot read the observed archive {observed}: {type(exc).__name__}: {exc}")
    # A seed from a run that could not answer would under-list, and every missed red would read new.
    reasons = []
    if not derived.get("observer_complete") or derived.get("observer_errors"):
        reasons.append("observer archive incomplete")
    if any(s["status"] == "UNMEASURED" for s in derived["suites"].values()):
        reasons.append("an UNMEASURED suite")
    if af.executed_tests(derived["suites"]) == 0:
        reasons.append("zero tests executed")
    if reasons:
        _say("accepted-failures: CANNOT SEED — " + "; ".join(reasons))
        return 3
    try:
        seeded = af.seed(doc, derived, by=args.by, reason=args.reason, at=_now(),
                         commit=manifest.get("source_commit") or "", manifest_sha256=manifest_sha)
    except af.GrowthRefused as exc:
        return _fail(str(exc))
    status = _write(seeded)
    if status == 0:
        _say(f"accepted-failures: seed recorded — {seeded['seed']['count']} entries at "
             f"{(seeded['seed']['commit'] or '?')[:12]}, all undispositioned")
    return status


def _reject(exc):
    return _fail(str(exc))


def cmd_add(args):
    loaded = _load(need_valid=True)
    if isinstance(loaded, int):
        return loaded
    doc, _data = loaded
    try:
        grown = af.add(doc, key=args.key, subcase=args.subcase, kind=args.kind, reason=args.reason,
                       owner=args.owner, task=args.task, by=args.by, since=_today())
    except af.GrowthRefused as exc:
        return _reject(exc)
    return _write(grown)


def cmd_set(args):
    loaded = _load(need_valid=True)
    if isinstance(loaded, int):
        return loaded
    doc, _data = loaded
    try:
        changed = af.set_entry(doc, key=args.key, subcase=args.subcase, kind=args.kind, reason=args.reason,
                               owner=args.owner, task=args.task, by=args.by)
    except af.GrowthRefused as exc:
        return _reject(exc)
    return _write(changed)


def cmd_remove(args):
    loaded = _load(need_valid=True)
    if isinstance(loaded, int):
        return loaded
    doc, _data = loaded
    try:
        shrunk = af.remove(doc, key=args.key, subcase=args.subcase)
    except af.GrowthRefused as exc:
        return _reject(exc)
    return _write(shrunk)


def cmd_show(args):
    loaded = _load()
    if isinstance(loaded, int):
        return loaded
    doc, data = loaded
    if args.json:
        _say(json.dumps(doc, indent=1, sort_keys=True))
        return 0
    total, undisp = af.counts(doc)
    seed = doc.get("seed")
    _say(f"accepted-failures: {af.sha12(data)} ({total} entries, {undisp} undispositioned)"
         + (f"; seed {seed.get('count')} at {(seed.get('commit') or '?')[:12]} by {seed.get('by')}" if seed else "; not seeded"))
    for problem in af.validate(doc):
        _say(f"  list defect: {problem}")
    for entry in doc.get("entries") or []:
        _say(f"  {af.label(entry.get('key', '?'), entry.get('subcase'))} | {entry.get('kind')} | "
             f"{entry.get('owner')} | {entry.get('task') or '-'} | {entry.get('reason')}")
    return 0


def _parser():
    p = argparse.ArgumentParser(prog="tropo-accepted-failures.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--list", metavar="PATH",
                   help="a list file other than this Studio's own (for fixtures); the default is " + af.LIST_REL)
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check", help="which reds are accepted, new, or cleared")
    c.add_argument("--filter", help="substring match on suite filename (the runner's own)")
    c.add_argument("--include-environmental", action="store_true")
    c.add_argument("--include-slow", action="store_true")
    c.add_argument("--from-archive", metavar="DIR", help="an observed archive instead of a fresh run")
    c.add_argument("--save-observed", metavar="DIR", help="keep the observed archive here (must not exist)")
    c.set_defaults(fn=cmd_check)
    s = sub.add_parser("seed", help="every current red as undispositioned, from an observed archive")
    s.add_argument("--from", dest="from_dir", required=True, metavar="OBSERVED_DIR")
    s.add_argument("--by", required=True)
    s.add_argument("--reason", required=True)
    s.set_defaults(fn=cmd_seed)
    for name, fn, growth in (("add", cmd_add, True), ("set", cmd_set, False)):
        a = sub.add_parser(name, help="add a named raise" if growth else "disposition an entry")
        a.add_argument("key")
        a.add_argument("--subcase")
        a.add_argument("--kind", required=True, choices=[k for k in af.KINDS if k != af.UNDISPOSITIONED])
        a.add_argument("--reason", required=True)
        a.add_argument("--owner", required=True)
        a.add_argument("--task", required=True)
        a.add_argument("--by", required=growth)
        a.set_defaults(fn=fn)
    r = sub.add_parser("remove", help="remove an entry (the list shrinks freely)")
    r.add_argument("key")
    r.add_argument("--subcase")
    r.add_argument("--reason", required=True)
    r.set_defaults(fn=cmd_remove)
    w = sub.add_parser("show", help="print the list")
    w.add_argument("--json", action="store_true")
    w.set_defaults(fn=cmd_show)
    return p


def main(argv=None):
    global LIST_PATH
    args = _parser().parse_args(argv)
    if args.list:
        LIST_PATH = Path(args.list)
    return args.fn(args)


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
