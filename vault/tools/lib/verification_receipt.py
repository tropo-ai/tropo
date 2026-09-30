"""The one `verification_receipt` constructor (dev-spec f0153d5c0e74, session V2, AC5).

Every `verification_receipt` in this Studio is built here: the six runtime sites
in `9e7003b1.py` and `tropo-verify`. Before this module, each site assembled its
own dict and then stamped provenance through `lib.tested_tree.stamp_receipt`,
and the census that found the unstamped sites (`f015aee4cdd5`) counted five when
there were six. A shape that is built in one place cannot drift in six.

WHAT IT GUARANTEES
------------------
* The three fields every reader relies on come first, in this order:
  `verifier_role_resolved`, `verdict`, `per_criterion`. A site's own fields
  follow in the order the site passes them. So an existing site that moves onto
  this constructor writes byte-identical events (the migration rule in the spec).
* Provenance is always stamped, through `tested_tree`. There is no receipt this
  module will build without deciding what tree it describes.
* The verdict is one of the known verdicts. The new ones (`vacuous`, `blind`,
  `unverified`, `not-yet`, `interrupted`) are receipts like any other and never
  read as a pass: only `pass` is a pass, anywhere (AC6 is the readers' half).

TWO WAYS TO NAME THE TREE
-------------------------
The runtime sites describe the tree they run in, so they pass `root=` and the
identity is read at stamping time, exactly as before. `tropo-verify` runs in a
throwaway worktree that is gone by the time it writes, and the shared tree it
writes into is usually dirty with other agents' work, so reading that tree
would describe the wrong thing. It passes `identity=`: the worktree's identity
captured before and after the run and reconciled with `bind_execution`.
"""
from __future__ import annotations

import sys
from typing import Any, Dict, Iterable, List, Optional, Tuple

from lib import tested_tree

#: Every verdict a receipt may carry. The runtime's own four come first; the
#: tropo-verify verdicts follow. `error` is the runtime's criteria-evaluation
#: failure and predates this module.
RUNTIME_VERDICTS = ("pass", "fail", "error", "unknown")
#: `not-run` (argus-a188) and `partial` (argus-a189, f0152dd99f6d) were each added
#: to tropo-verify and NOT here, so both rolled up as `unverified` and drew an
#: "unknown verdict" warning at stamp time: the fix landing where its author was
#: looking and not one file over. test_tropo_verify now holds the two
#: vocabularies and both orderings equal, so the next new verdict goes red until
#: it has visited every reader.
TROPO_VERIFY_VERDICTS = ("vacuous", "blind", "unverified", "not-yet", "interrupted",
                         "not-run", "partial", "unmeasured")
VERDICTS = RUNTIME_VERDICTS + TROPO_VERIFY_VERDICTS

#: The only verdict that reads as a pass.
PASS = "pass"

_LEADING = ("verifier_role_resolved", "verdict", "per_criterion")


class ReceiptShapeError(ValueError):
    """A receipt that would lie about its own shape. Raised, never written."""


def journal_lines(run_folder) -> List[Tuple[str, int, str]]:
    """Every raw line of a run journal, as (segment, line number, text).

    The segment rule is the engine's (`read_events`): `run-index.json` lists the
    segments when a journal has rolled over, otherwise it is `run.jsonl` alone.
    A test holds the two readers to the same answer. Raw lines, not parsed events,
    because the engine's reader skips a line it cannot parse, and then "no receipt"
    and "a receipt nobody could read" print the same thing.
    """
    import json
    from pathlib import Path
    folder = Path(run_folder)
    index = folder / "run-index.json"
    segments = ["run.jsonl"]
    if index.is_file():
        try:
            segments = json.loads(index.read_text()).get("segments", ["run.jsonl"])
        except (OSError, ValueError):
            pass
    out: List[Tuple[str, int, str]] = []
    for seg in segments:
        path = folder / seg
        if not path.is_file():
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if line.strip():
                out.append((seg, n, line))
    return out


def criterion_receipts(run_folder, criterion_ids: List[str]) -> Dict[str, Any]:
    """The latest receipt for each criterion in a run journal, and what could not be read (AC7).

    A criterion's receipt is any `verification_receipt` whose `per_criterion`
    names it; the last one in journal order wins. Each entry carries its verdict,
    verifier, the commit it tested, and where it is. A criterion with no receipt
    maps to None, which callers print as "prose only". Lines that are not JSON
    are listed by position, never skipped in silence.
    """
    import json
    wanted = set(criterion_ids)
    latest: Dict[str, Any] = {cid: None for cid in criterion_ids}
    unreadable: List[str] = []
    for seg, n, line in journal_lines(run_folder):
        try:
            event = json.loads(line)
        except ValueError:
            unreadable.append(f"{seg}:{n}")
            continue
        if not isinstance(event, dict) or event.get("event") != "verification_receipt":
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        tv = data.get("tropo_verify") if isinstance(data.get("tropo_verify"), dict) else {}
        for entry in data.get("per_criterion") or []:
            cid = str((entry or {}).get("criterion") or "")
            if cid in wanted:
                latest[cid] = {
                    "verdict": entry.get("verdict"),
                    "verifier": data.get("verifier") or event.get("actor_label_resolved")
                                or event.get("actor"),
                    "author": data.get("author"),
                    "verifier_is_author_line": data.get("verifier_is_author_line"),
                    "commit": data.get("tested_commit_sha") or tv.get("commit"),
                    "tested_tree_state": data.get("tested_tree_state"),
                    "ts": event.get("ts"),
                    "at": f"{seg}:{n}",
                }
    return {"by_criterion": latest, "unreadable": unreadable}


def is_pass(receipt_data: Optional[Dict[str, Any]]) -> bool:
    """Does this receipt say pass? The one answer every reader should use (AC6)."""
    return isinstance(receipt_data, dict) and receipt_data.get("verdict") == PASS


#: Worst first. `rollup` returns the first of these any criterion carries.
_ROLLUP_ORDER = ("error", "fail", "interrupted", "not-run", "unmeasured", "blind", "vacuous",
                 "partial", "unverified", "not-yet")


def rollup(per_criterion: List[Dict[str, Any]]) -> str:
    """One verdict for a set of criterion verdicts: `pass` only when every one passed (AC6).

    The runtime's two roll-ups (verify-step, and the recompute at close) began at
    `pass` and demoted only on `error` or `fail`. So any other verdict, `blind`
    or `vacuous` among them, rolled up to a pass. For the three verdicts the
    runtime has ever produced (pass, fail, error) this returns what they did.
    For anything else it returns the worst verdict present, and a value it does
    not know reads `unverified`: an unrecognised verdict is not a pass.

    An empty list is `pass`, as before. Whether a step may have no criteria is
    decided by the B1 gate before this is called, not here.
    """
    verdicts = [str(p.get("verdict")) for p in per_criterion if isinstance(p, dict)]
    for v in _ROLLUP_ORDER:
        if v in verdicts:
            return v
    if any(v != PASS for v in verdicts):
        return "unverified"
    return PASS


def stamp(data: Dict[str, Any], *, subject: str, root=None,
          identity: Optional[tested_tree.TreeIdentity] = None, warn=None) -> Dict[str, Any]:
    """Check an assembled receipt's shape, then stamp its provenance.

    The engine assembles receipt data on several branches before it knows
    whether it is a dry run, and stamps once, at the emit. Every emit passes
    through here, so the shape is checked in one place: the three leading
    fields present and in order (a receipt without them cannot be read, so it
    is refused), and a verdict this module does not know reported as a WARN
    (a new verdict is not a structural impossibility, so it never blocks the
    runtime, deb77758).
    """
    lead = list(data)[:3]
    if lead != list(_LEADING):
        raise ReceiptShapeError(f"receipt for {subject}: leading fields are {lead}, "
                                f"must be {list(_LEADING)}")
    if not isinstance(data.get("per_criterion"), list):
        raise ReceiptShapeError(f"receipt for {subject}: per_criterion must be a list")
    if data.get("verdict") not in VERDICTS:
        (warn or (lambda m: print(m, file=sys.stderr)))(
            f"[WARN] receipt for {subject}: verdict {data.get('verdict')!r} is not one this "
            f"Studio knows ({', '.join(VERDICTS)}); recorded as given, and it never reads as a pass")
    return tested_tree.stamp_receipt(data, root=root, identity=identity,
                                     subject=subject, warn=warn)


def build(verifier_role: str, verdict: str, per_criterion: List[Dict[str, Any]],
          fields: Optional[Iterable[Tuple[str, Any]]] = None, *,
          subject: str, root=None, identity: Optional[tested_tree.TreeIdentity] = None,
          warn=None) -> Dict[str, Any]:
    """Build and stamp one receipt's `data`.

    `fields` is the site's own ordered fields after the leading three, as a
    dict or a sequence of pairs. Exactly one of `root` and `identity` names the
    tree the receipt describes.
    """
    if verdict not in VERDICTS:
        raise ReceiptShapeError(f"receipt for {subject}: {verdict!r} is not a verdict "
                                f"(known: {', '.join(VERDICTS)})")
    if not isinstance(per_criterion, list):
        raise ReceiptShapeError(f"receipt for {subject}: per_criterion must be a list")
    if (root is None) == (identity is None):
        raise ReceiptShapeError(f"receipt for {subject}: name the tree with exactly one "
                                "of root= (read it now) or identity= (captured by the caller)")
    data: Dict[str, Any] = {
        "verifier_role_resolved": verifier_role,
        "verdict": verdict,
        "per_criterion": per_criterion,
    }
    pairs = fields.items() if isinstance(fields, dict) else (fields or ())
    for key, value in pairs:
        if key in _LEADING:
            raise ReceiptShapeError(f"receipt for {subject}: {key!r} is set by the "
                                    "constructor, not by the site")
        data[key] = value
    # One stamping rule, in tested_tree, reached through `stamp` like every
    # runtime emit. A copy of it here would be the defect this module exists to
    # end (the first draft had one; argus-a187 removed it before it was ever called).
    return stamp(data, subject=subject, root=root, identity=identity, warn=warn)
