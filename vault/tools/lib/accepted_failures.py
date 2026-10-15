"""accepted_failures — the one accepted-failures list (dev-spec f0153453e447).

A red counts as accepted only when ONE file names it, with a kind, a reason, an owner and (unless it
is undispositioned) a task. This module is the only code that opens that file: it loads and
validates it, matches one identity, reconciles a derived run against it, and applies the growth
rule to every write. `tropo-accepted-failures.py` is its command line; `suite_capture` classifies
against a copy the release capture archived, through `reconcile` and `parse` here.

    vault/tools/tests/accepted-failures.json   (LIST_REL; absent reads as the empty list)

THE INVARIANT. `ceiling.total == len(entries)` and `ceiling.undispositioned` == the number of
`undispositioned` entries. Every write here keeps both equal, so any inequality is a hand edit and
`validate` names it. The list shrinks freely and grows only by a named raise (`add` refuses without
`--by` and a `--reason` that contains the identity's key). Nothing verifies `--by`: a guard prevents
a mistake, it does not enforce security (studio memory 3285c707).

MATCHING is method-level and never suite-level. A failing identity (k, s) is accepted if and only if
the list has (k, None) or (k, s). An entry with subcase None accepts every subcase of its key; one
with a subcase accepts only that subcase and is for stable labels only.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

LIST_REL = "vault/tools/tests/accepted-failures.json"
#: `baseline.kind` in a release capture's summary: the record of the archived copy of this list.
RECORD_KIND = "accepted-failures"
SCHEMA = 1
KINDS = ("product", "stale-test", "setup", "load", "retire-pending", "undispositioned")
UNDISPOSITIONED = "undispositioned"
#: A non-green suite with no parsed failure gets one synthetic identity `<suite>::<STATUS>`. These two
#: statuses are never entries: an EMPTY suite is named on its own line in every run and dispositioned
#: elsewhere; an UNMEASURED suite means the run could not answer.
NEVER_LISTED = ("EMPTY", "UNMEASURED")
SYNTHETIC = ("RED", "ERROR", "TIMEOUT", "EMPTY", "UNMEASURED")
#: What `validate` refuses as an entry and `seed` skips. Beyond NEVER_LISTED, a suite that fails with no
#: NAMED test (a collection or import failure) has a synthetic `<suite>::RED` or `<suite>::ERROR` identity.
#: That is a defect to fix, never a red to accept: listing it would let a later failure BY NAME read as a
#: clearing, the change of character AC3 refuses for TIMEOUT. It stays `new` in every run (argus-a207's
#: ruling 5 on review 269; AC9 names method keys and TIMEOUT only). NEVER_LISTED keeps its own meaning in
#: `reconcile`: those two classify as `unknown`, these two as `new`.
NEVER_ENTRIES = NEVER_LISTED + ("RED", "ERROR")

_REQUIRED_TEXT = ("suite", "key", "kind", "reason", "owner", "since", "by")


class ListUnreadable(ValueError):
    """The list exists but cannot be read as JSON: check exits 2, and a capture reads every red unknown."""


class GrowthRefused(ValueError):
    """A write the growth rule refuses. The bytes on disk are unchanged."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha12(data: bytes) -> str:
    return digest(data)[:12]


def empty_list() -> dict:
    return {"schema": SCHEMA, "seed": None, "ceiling": {"total": 0, "undispositioned": 0}, "entries": []}


def dumps(doc: dict) -> bytes:
    """The one serialization: entries sorted by key then subcase, keys sorted, one trailing newline."""
    doc = dict(doc)
    doc["entries"] = sorted(doc.get("entries") or [], key=lambda e: (e.get("key") or "", e.get("subcase") or ""))
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8")


def parse(data: bytes) -> dict:
    """The list document in `data`, or ListUnreadable. Shape is `validate`'s job, not this one's."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ListUnreadable(f"the accepted-failures list is not readable JSON: {type(exc).__name__}: {exc}") from exc
    if not isinstance(doc, dict):
        raise ListUnreadable("the accepted-failures list is not a JSON object")
    return doc


def read(path) -> tuple:
    """(doc, bytes) for the list at `path`. An absent file is the empty list (a shipped Studio starts
    with no accepted failures: AC10), with empty bytes. An unreadable one raises ListUnreadable."""
    path = Path(path)
    if not path.exists():
        return empty_list(), dumps(empty_list())
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ListUnreadable(f"the accepted-failures list cannot be read: {type(exc).__name__}: {exc}") from exc
    return parse(data), data


def archive_bytes(path) -> tuple:
    """(bytes, present) for an archive: the file's own bytes, whatever they hold (a capture archives an
    unreadable or invalid list as it is, and its classification reads every red unknown), or the empty
    form when the file is absent (a shipped Studio starts with no accepted failures: AC10)."""
    path = Path(path)
    if not path.exists():
        return dumps(empty_list()), False
    return path.read_bytes(), True


def write(path, doc: dict) -> bytes:
    """Validate then write. A list that would not validate is never written, and the write is atomic: the
    bytes go to a sibling temp file and replace the list in one step, so an interrupted `seed` of a few
    hundred entries leaves the previous file whole, never a truncated one (review 269 finding 6)."""
    problems = validate(doc)
    if problems:
        raise GrowthRefused("refusing to write an invalid list: " + problems_text(problems))
    data = dumps(doc)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return data


def problems_text(problems) -> str:
    """The ONE spelling of a list's defects (AC5): the first three joined by '; ', and how many more there
    are. `check` prints it after 'LIST DEFECT — ' and the release capture records the same string, so
    'the same text' holds literally (review 269 finding 3)."""
    problems = list(problems)
    return "; ".join(problems[:3]) + (f" (and {len(problems) - 3} more)" if len(problems) > 3 else "")


def _blank(value) -> bool:
    return not isinstance(value, str) or not value.strip()


def validate(doc) -> list:
    """Every defect in `doc`, one line each; empty means valid. Each ceiling must EQUAL its count."""
    if not isinstance(doc, dict):
        return ["the list is not an object"]
    problems = []
    if doc.get("schema") != SCHEMA:
        problems.append(f"schema is {doc.get('schema')!r}, want {SCHEMA}")
    seed = doc.get("seed")
    if seed is not None and not isinstance(seed, dict):
        problems.append("seed is neither null nor an object")
    entries = doc.get("entries")
    if not isinstance(entries, list):
        problems.append("entries is not a list")
        entries = []
    seen = set()
    undispositioned = 0
    for i, entry in enumerate(entries):
        where = f"entry {i}"
        if not isinstance(entry, dict):
            problems.append(f"{where} is not an object")
            continue
        key = entry.get("key")
        where = f"entry {key!r}" if isinstance(key, str) and key else where
        for field in _REQUIRED_TEXT:
            if _blank(entry.get(field)):
                problems.append(f"{where}: {field} is missing")
        if entry.get("kind") not in KINDS and not _blank(entry.get("kind")):
            problems.append(f"{where}: kind {entry.get('kind')!r} is not one of {', '.join(KINDS)}")
        if entry.get("kind") == UNDISPOSITIONED:
            undispositioned += 1
        elif _blank(entry.get("task")):
            problems.append(f"{where}: task is missing (required unless undispositioned)")
        if entry.get("subcase") is not None and _blank(entry.get("subcase")):
            problems.append(f"{where}: subcase is neither null nor text")
        if isinstance(key, str) and key:
            tail = key.rsplit("::", 1)[-1]
            if tail in NEVER_LISTED:
                problems.append(f"{where}: an EMPTY or UNMEASURED suite is never an entry")
            elif tail in NEVER_ENTRIES:
                problems.append(f"{where}: a suite that fails with no named test (a collection or import "
                                f"failure) is a defect to fix, never an entry")
            if isinstance(entry.get("suite"), str) and key.split("::", 1)[0] != entry["suite"]:
                problems.append(f"{where}: key does not begin with its suite {entry['suite']!r}")
        pair = (key, entry.get("subcase"))
        if pair in seen:
            problems.append(f"{where}: duplicate (key, subcase)")
        seen.add(pair)
    ceiling = doc.get("ceiling")
    if not isinstance(ceiling, dict) or not all(type(ceiling.get(k)) is int for k in ("total", "undispositioned")):
        problems.append("ceiling is not {total, undispositioned} integers")
    else:
        if ceiling["total"] != len(entries):
            problems.append(f"ceiling.total is {ceiling['total']} but the list has {len(entries)} entries")
        if ceiling["undispositioned"] != undispositioned:
            problems.append(f"ceiling.undispositioned is {ceiling['undispositioned']} "
                            f"but the list has {undispositioned} undispositioned entries")
    return problems


def counts(doc: dict) -> tuple:
    """(entries, undispositioned) as the list states them, for the one-line headers."""
    entries = doc.get("entries") or []
    return len(entries), sum(1 for e in entries if e.get("kind") == UNDISPOSITIONED)


# ---------------------------------------------------------------------------
# Matching and reconciling
# ---------------------------------------------------------------------------

def label(key: str, subcase) -> str:
    """The one spelling of an identity in every line and every class list."""
    return key + (f" {subcase}" if subcase else "")


def status_of(key: str):
    """The synthetic status a `<suite>::<STATUS>` key names, or None for a method key."""
    tail = key.rsplit("::", 1)[-1]
    return tail if tail in SYNTHETIC else None


def is_accepted(index: set, key: str, subcase) -> bool:
    """(k, None) accepts every subcase of k; (k, s) accepts only s. Never suite-level, never a prefix."""
    return (key, None) in index or (key, subcase) in index


def measured_with_results(entry) -> bool:
    """True when the suite ran this time and produced something a listed identity can be judged
    against: green with tests executed, or RED or ERROR with at least one NAMED identity."""
    if not entry:
        return False
    if entry.get("status") == "green":
        executed = entry.get("executed")
        return (entry.get("tests") or 0 if executed is None else executed) > 0
    if entry.get("status") in ("RED", "ERROR"):
        return any(status_of(i["key"]) is None for i in entry.get("identities") or [])
    return False


def reconcile(suites: dict, doc: dict) -> dict:
    """Reconcile a derived run's suites (suite_capture.derive()["suites"]) against the list.

    accepted: failing identities that match an entry.  new: failing identities that match none.
    unknown: an EMPTY or UNMEASURED suite's own synthetic identity (never listed, never accepted).
    cleared: entries whose suite ran with measured results and whose identity did not fail. A
    synthetic TIMEOUT entry clears only when its suite is green with tests executed: a TIMEOUT that
    became an assertion failure is a change of character, not a clearing (AC3).
    Entries whose suite did not run, timed out, or was EMPTY or UNMEASURED are not reported.
    empty / unmeasured: the suites that ran with that status, each to be named on its own line."""
    entries = doc.get("entries") or []
    index = {(e["key"], e.get("subcase")) for e in entries}
    out = {"accepted": [], "new": [], "unknown": [], "cleared": [], "empty": [], "unmeasured": []}
    failing = {}
    for name, entry in sorted(suites.items()):
        if entry["status"] == "EMPTY":
            out["empty"].append(name)
        elif entry["status"] == "UNMEASURED":
            out["unmeasured"].append(name)
        if entry["status"] == "green":
            continue
        for ident in entry["identities"]:
            key, subcase = ident["key"], ident.get("subcase")
            failing.setdefault(key, set()).add(subcase)
            row = {"suite": name, "key": key, "subcase": subcase, "label": label(key, subcase),
                   "detail": ident.get("detail") or "", "synthetic": status_of(key)}
            if row["synthetic"] in NEVER_LISTED:
                out["unknown"].append(row)
            elif is_accepted(index, key, subcase):
                out["accepted"].append(row)
            else:
                out["new"].append(row)
    for entry in entries:
        suite = suites.get(entry["suite"])
        if not measured_with_results(suite):
            continue
        key, subcase = entry["key"], entry.get("subcase")
        if status_of(key) == "TIMEOUT":
            gone = suite["status"] == "green"
        else:
            seen = failing.get(key) or set()
            gone = not (seen if subcase is None else subcase in seen)
        if gone:
            out["cleared"].append({"suite": entry["suite"], "key": key, "subcase": subcase,
                                   "label": label(key, subcase), "kind": entry.get("kind"),
                                   "reason": entry.get("reason"), "task": entry.get("task")})
    return out


def stranded_timeouts(suites: dict, doc: dict) -> list:
    """Listed `<suite>::TIMEOUT` entries whose suite ran this time and now FAILS BY NAME.

    AC3 is canon (argus-a207's ruling 2 on review 269): such an entry is not cleared, because a TIMEOUT
    that became an assertion failure is a change of character. Nothing else retires it, so `check` names
    it on a line of its own, with the way out, instead of leaving it silently listed forever. Kept OUT of
    `reconcile`'s result on purpose: the capture builds its journal keys from that result's classes, and
    this is a display line, not a class."""
    rows = []
    for item in doc.get("entries") or []:
        if status_of(item["key"]) != "TIMEOUT":
            continue
        ran = suites.get(item["suite"])
        if ran and ran.get("status") in ("RED", "ERROR") and measured_with_results(ran):
            rows.append(item)
    return rows


def executed_tests(suites: dict) -> int:
    """Tests that actually executed across the run: the native count when a suite printed one, else the
    runner's own count. A suite that reported tests and skipped all of them contributes zero."""
    total = 0
    for entry in suites.values():
        executed = entry.get("executed")
        total += (entry.get("tests") or 0) if executed is None else executed
    return total


def outcome(derived: dict, doc: dict, list_sha12: str) -> dict:
    """The verdict on a derived run: {"exit", "lines"}. AC6's four outcomes by exit code and first line.

      0  tests executed, no new identity, no list defect.
      1  new identities or a list defect, each named.
      3  the run could not answer: observer incomplete, any UNMEASURED suite, or zero tests executed.
    (2, a usage error or an unreadable list, is decided before a run exists.) A run that executed
    nothing never exits 0. EMPTY suites are never listed; each is named on its own line."""
    defects = validate(doc)
    if defects:
        return {"exit": 1, "lines": [f"accepted-failures: LIST DEFECT — {problems_text(defects)}"]
                + [f"  list defect: {d}" for d in defects[3:]]}
    suites = derived["suites"]
    got = reconcile(suites, doc)
    total, undisp = counts(doc)
    ran = executed_tests(suites)
    head = (f"accepted-failures: {list_sha12} ({total} entries, {undisp} undispositioned) — "
            f"{len(suites)} suites ran, {ran} tests executed: {len(got['accepted'])} accepted, "
            f"{len(got['new'])} new, {len(got['cleared'])} cleared")
    body = []
    for row in got["new"]:
        mark = f" ({row['synthetic']})" if row["synthetic"] else ""
        body.append(f"  new: {row['label']}{mark}")
    for row in got["cleared"]:
        body.append(f"  cleared: {row['label']} (was {row['kind']}, task {row['task'] or 'none'})")
    for row in stranded_timeouts(suites, doc):
        body.append(f"  stranded: {row['key']} (listed {row['kind']}, task {row['task'] or 'none'}) — its suite "
                    f"now fails by name, which is not a clearing; remove or re-list it")
    for name in got["empty"]:
        body.append(f"  EMPTY: {name}")
    for row in got["accepted"]:
        listed = next((e for e in doc["entries"] if e["key"] == row["key"]
                       and e.get("subcase") in (None, row["subcase"])), None)
        shown = (row["detail"] or "no detail")[:160]
        why = f"listed {listed['kind']}: {listed['reason']}" if listed else "listed"
        mark = f" ({row['synthetic']})" if row["synthetic"] else ""
        body.append(f"  accepted: {row['label']}{mark} — {why} | now: {shown}")
    reasons = []
    if not derived.get("observer_complete") or derived.get("observer_errors"):
        reasons.append("observer archive incomplete: " + "; ".join((derived.get("observer_errors") or ["declared incomplete"])[:3]))
    if got["unmeasured"]:
        reasons.append("UNMEASURED: " + ", ".join(got["unmeasured"]))
    if ran == 0:
        reasons.append("zero tests executed across the run")
    if reasons:
        return {"exit": 3, "lines": ["accepted-failures: CANNOT ANSWER — " + "; ".join(reasons), head] + body}
    return {"exit": 1 if got["new"] else 0, "lines": [head] + body}


# ---------------------------------------------------------------------------
# Writes: every one keeps the invariant, and none but `seed` creates an undispositioned entry
# ---------------------------------------------------------------------------

def _find(doc: dict, key: str, subcase):
    return next((e for e in doc["entries"] if e["key"] == key and e.get("subcase") == subcase), None)


def _rebuilt(doc: dict) -> dict:
    """`doc` with both ceilings recomputed from the entries: the invariant, restored by construction."""
    doc = dict(doc)
    doc["entries"] = sorted(doc["entries"], key=lambda e: (e["key"], e.get("subcase") or ""))
    doc["ceiling"] = {"total": len(doc["entries"]),
                      "undispositioned": sum(1 for e in doc["entries"] if e["kind"] == UNDISPOSITIONED)}
    return doc


def add(doc: dict, *, key: str, subcase, kind: str, reason: str, owner: str, task: str, by: str, since: str) -> dict:
    """A named raise: refuses (GrowthRefused) unless `by` is given and `reason` contains the key, and
    refuses an `undispositioned` entry, which only `seed` may create. Raises ceiling.total by one."""
    if _blank(by):
        raise GrowthRefused("add needs --by: the list grows only by a named raise")
    if _blank(reason) or key not in reason:
        raise GrowthRefused(f"add needs a --reason that names the identity {key!r}")
    if kind == UNDISPOSITIONED:
        raise GrowthRefused("only seed creates an undispositioned entry")
    if _find(doc, key, subcase) is not None:
        raise GrowthRefused(f"{label(key, subcase)} is already listed")
    entry = {"suite": key.split("::", 1)[0], "key": key, "subcase": subcase, "kind": kind, "reason": reason,
             "owner": owner, "task": task, "since": since, "by": by}
    return _rebuilt({**doc, "entries": list(doc["entries"]) + [entry]})


def set_entry(doc: dict, *, key: str, subcase, kind: str, reason: str, owner: str, task: str, by=None) -> dict:
    """Disposition an entry. `kind` cannot be undispositioned; from undispositioned it lowers that ceiling."""
    if kind == UNDISPOSITIONED:
        raise GrowthRefused("set cannot make an entry undispositioned")
    entry = _find(doc, key, subcase)
    if entry is None:
        raise GrowthRefused(f"{label(key, subcase)} is not listed")
    changed = dict(entry, kind=kind, reason=reason, owner=owner, task=task)
    if by:
        changed["by"] = by
    return _rebuilt({**doc, "entries": [changed if e is entry else e for e in doc["entries"]]})


def remove(doc: dict, *, key: str, subcase) -> dict:
    entry = _find(doc, key, subcase)
    if entry is None:
        raise GrowthRefused(f"{label(key, subcase)} is not listed")
    return _rebuilt({**doc, "entries": [e for e in doc["entries"] if e is not entry]})


def seed(doc: dict, derived: dict, *, by: str, reason: str, at: str, commit: str, manifest_sha256: str,
         owner: str = "unassigned", since: str = None) -> dict:
    """Every current red as `undispositioned`, method-level (subcase None): one entry per failing key,
    including one per synthetic TIMEOUT identity. EMPTY and UNMEASURED suites are not entered, and neither
    is a suite that fails with no named test (`<suite>::RED` or `::ERROR`: a defect to fix, never an entry).
    Refuses a non-empty list, and records the seed (count, commit, observed manifest digest)."""
    if doc.get("entries") or doc.get("seed"):
        raise GrowthRefused("seed refuses a non-empty list")
    if _blank(by) or _blank(reason):
        raise GrowthRefused("seed needs --by and --reason")
    keys = {}
    for name, suite in sorted(derived["suites"].items()):
        if suite["status"] == "green":
            continue
        for ident in suite["identities"]:
            if status_of(ident["key"]) in NEVER_ENTRIES:
                continue
            keys.setdefault(ident["key"], name)
    entries = [{"suite": name, "key": key, "subcase": None, "kind": UNDISPOSITIONED, "reason": reason,
                "owner": owner, "task": None, "since": since or at[:10], "by": by}
               for key, name in sorted(keys.items())]
    out = _rebuilt({**doc, "entries": entries})
    out["seed"] = {"at": at, "by": by, "count": len(entries), "commit": commit, "manifest_sha256": manifest_sha256}
    return out
