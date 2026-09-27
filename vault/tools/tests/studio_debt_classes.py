#!/usr/bin/env python3
"""Split a `tropo-validate` run into named classes, so a delta can be itemized.

talos-t40, 2026-08-09, velocity item 3 of the v1.86 retrospective.

WHAT THIS FIXES. The debt ratchet printed one number. When it refused, it said
"studio debt UP 5, from 504 to 509" and told the reader to go run the validator
and find the five themselves — roughly 2,000 lines of output and about an hour
of archaeology on release night. A gate that knows something is wrong and will
not say what makes the human redo the work the machine already did.

THE CLASS KEY IS THE VALIDATOR'S OWN SECTION HEADING. `tropo-validate` already
prints `--- Name ---` before every check, so the grouping is not invented here:
it is the tool's existing structure, read back. That matters for curation — the
list a human maintains is a list of names they have already seen in the output,
not a taxonomy this file made up.

WHY CLASSES AND NOT JUST A TOTAL. Mike, during the v1.86 stage, verbatim:
"I honestly do not care if there is an open file in an inbox. This is an example
of overkill for doing a vault rebuild." A single total cannot express that. It
makes an inbox-hygiene finding and a UID collision the same event, so the only
way to stop being blocked by the one you do not care about is to raise the
ceiling for the one you do.
"""

from __future__ import annotations

import re
from typing import Iterable

#: `--- Section Name ---`, the heading tropo-validate prints before each check.
SECTION_RE = re.compile(r"^-{3}\s+(.*?)\s+-{3}\s*$")

#: A finding line. Severity in brackets, optionally indented under its check.
FINDING_RE = re.compile(r"^(\s*)\[(FAIL|ERROR|WARN|INFO|PASS)\]\s*(.*)$")

#: Severities that count as debt. WARN and INFO are reported but never gate:
#: the ratchet has always measured `failed`, and widening what counts while
#: changing how it is grouped would make one change look like the other.
DEBT_SEVERITIES = frozenset({"FAIL", "ERROR"})

#: A section name can carry a version tag that churns ("v1.68 S2", a UID). The
#: stable part is the prose before the first parenthesis, which is what a human
#: curating the list would recognise and type.
def class_key(section: str) -> str:
    """The durable half of a section heading.

    `Inbox Transition Protocol (v1.68 S2; 344607e4; HARD=...)` becomes
    `Inbox Transition Protocol`. Without this, curating a class would pin it to
    a version tag and the entry would silently stop matching at the next bump —
    the stale-constant shape this studio keeps paying for (velocity item 4).
    """
    head = section.split("(", 1)[0]
    return " ".join(head.split()).rstrip(" -;:") or section.strip()


def classify(output: str) -> dict[str, int]:
    """Count debt findings per class across a whole validator run.

    Lines before the first heading are attributed to `(preamble)` rather than
    dropped: a finding with nowhere to go is exactly the one that would slip
    through a per-class gate unnoticed.
    """
    counts: dict[str, int] = {}
    section = "(preamble)"
    for line in output.splitlines():
        heading = SECTION_RE.match(line)
        if heading:
            section = class_key(heading.group(1))
            continue
        finding = FINDING_RE.match(line)
        if finding and finding.group(2) in DEBT_SEVERITIES:
            counts[section] = counts.get(section, 0) + 1
    return counts


def findings_for(output: str, wanted: Iterable[str]) -> dict[str, list[str]]:
    """The actual finding lines for named classes — the itemized half."""
    want = set(wanted)
    out: dict[str, list[str]] = {name: [] for name in want}
    section = "(preamble)"
    for line in output.splitlines():
        heading = SECTION_RE.match(line)
        if heading:
            section = class_key(heading.group(1))
            continue
        finding = FINDING_RE.match(line)
        if finding and finding.group(2) in DEBT_SEVERITIES and section in want:
            out[section].append(line.strip())
    return out


def delta(baseline: dict[str, int], current: dict[str, int]) -> dict[str, tuple[int, int]]:
    """Every class whose count moved, as {class: (was, now)}.

    Includes classes absent from either side, because a class that DISAPPEARS is
    as interesting as one that grows: a check that stopped running reports zero
    findings and looks like progress.
    """
    moved: dict[str, tuple[int, int]] = {}
    for name in sorted(set(baseline) | set(current)):
        was, now = baseline.get(name, 0), current.get(name, 0)
        if was != now:
            moved[name] = (was, now)
    return moved


# ---------------------------------------------------------------------------
# Durable and live, counted apart (dev-spec f0152564d217). Mike, 2026-09-20: "when
# will the 136 ever be fixed or permanently overriden? Validators with that many
# warnings become white noise." The one number summed findings about committed
# records with findings about this machine or an in-flight write, so noise moved
# it and could stop a build; and it counted printed lines, so a class past a print
# cap could register neither a cure nor growth. The meaning of a class lives HERE,
# once, keyed by class_key() of the validator's real heading. Every table is read
# at call time, never copied at import. Unknown classes are durable.
# ---------------------------------------------------------------------------

#: Classes that describe THIS machine or an in-flight write, not a committed record.
LIVE_CLASSES: dict[str, str] = {
    "Mint Provenance Fail-Loud Floor":
        "index visibility: a mint-governed file 'invisible to every index-driven "
        "surface' is invisible to THIS machine's derived index until it is rebuilt",
    "Nav-Block Git Filter Installed":
        "the nav-block filter is wired in each clone's own .git/config, which git "
        "never shares; the finding describes a checkout, not the record",
    "Agent-Memory Surface Bound Gate":
        "a memory surface over its byte bound is usually mid-write; the next fold "
        "or curation moves it, and no commit decides it",
    "Working-Copy Index-Sync":
        "compares a derived per-machine surface (the working-copy index) with the "
        "sources; a fresh rebuild on this machine changes it",
    "Projection Index-Sync":
        "compares derived per-machine projections with the index; a local rebuild "
        "changes it",
    "Folder-Mirror Index-Sync":
        "compares a machine-local folder mirror with the index; a local rebuild "
        "changes it",
    "Blocked-Task Parity":
        "compares derived per-machine blocked-task state with the records; a local "
        "rebuild changes it",
}

#: Classes that grow with the calendar and no commit.
CLOCK_CLASSES: dict[str, str] = {
    "Undispositioned-Stale Backlog":
        "check_undispositioned_backlog ages records against date.today(): the count "
        "grows overnight with no change to any file",
}

#: Summary-only classes: the count is the number the summary line states, not 1.
#: Each entry is (regex whose one group is the count, a literal of tropo-validate.py's
#: source that the line is built from), so a reworded summary fails a test instead
#: of silently counting 1.
DECLARED_TOTALS: dict[str, tuple[str, str]] = {
    "Spec Coverage Pairing":
        (r"; (\d+) pairing defect\(s\) detected", "pairing defect(s) detected"),
    "test-spec.capsule v1.2 §Validation Checks":
        (r"; (\d+) strict defect\(s\)", "strict defect(s)"),
    "meta_status M1/M2":
        (r"^\[FAIL\] M2: (\d+) \S+ entries resolve to lifecycle-N/A",
         "entries resolve to lifecycle-N/A"),
    "Archived/Superseded Forward-Pointer Invariant":
        (r"; (\d+) missing/broken forward-pointer\(s\)", "missing/broken forward-pointer(s)"),
    "Undispositioned-Stale Backlog":
        (r"; (\d+) post-\S+ undispositioned-stale", "undispositioned-stale"),
}

#: Where a CRASHED line is counted: never its own section, whose count it would fake.
CRASHED = "(crashed)"


def _sections(output: str) -> list[tuple[str, list[tuple[str, bool]]]]:
    """[(class_key, [(stripped failure line, is_detail), ...]), ...] in run order.

    A detail line is an INDENTED [FAIL]/[ERROR] line; a summary line is not indented.
    A section appears even when it printed no failure line, so a cure (heading
    present, nothing failing) can never be mistaken for a vanished check.
    """
    sections: list[tuple[str, list[tuple[str, bool]]]] = [("(preamble)", [])]
    for line in output.splitlines():
        heading = SECTION_RE.match(line)
        if heading:
            sections.append((class_key(heading.group(1)), []))
            continue
        finding = FINDING_RE.match(line)
        if finding and finding.group(2) in DEBT_SEVERITIES:
            sections[-1][1].append((line.strip(), bool(finding.group(1))))
    return sections


def class_counts(output: str) -> dict[str, int]:
    """THE one counting rule (Metis evt 701), used by every new count.

    Per section: its detail failure lines when it has any (a summary plus 15 details
    counts 15); otherwise each failure summary line counts its DECLARED_TOTALS value
    when declared and matched, else 1; a section seen with no failure line counts 0.
    A line containing CRASHED is counted under (crashed), never its section.
    """
    counts: dict[str, int] = {}
    for key, lines in _sections(output):
        crashed = [text for text, _ in lines if "CRASHED" in text]
        if crashed:
            counts[CRASHED] = counts.get(CRASHED, 0) + len(crashed)
        lines = [(text, detail) for text, detail in lines if "CRASHED" not in text]
        details = [text for text, detail in lines if detail]
        if details:
            n = len(details)
        else:
            declared = DECLARED_TOTALS.get(key)
            n = 0
            for text, _ in lines:
                m = re.search(declared[0], text) if declared else None
                n += int(m.group(1)) if m else 1
        counts[key] = counts.get(key, 0) + n
    if not counts.get("(preamble)"):
        counts.pop("(preamble)", None)  # not a section; kept only when it holds findings
    return counts


def sections_seen(output: str) -> set[str]:
    """Every class_key whose heading appears in the run, including sections with zero findings."""
    return {key for key, _ in _sections(output)[1:]}


def crashed_sections(output: str) -> set[str]:
    """Every class_key whose section contains a CRASHED line."""
    return {key for key, lines in _sections(output) if any("CRASHED" in text for text, _ in lines)}


def _kind(key: str) -> str:
    if key == CRASHED:
        return "crashed"
    if key in LIVE_CLASSES:
        return "live"
    if key in CLOCK_CLASSES:
        return "clock"
    return "durable"


def durable_counts(output: str) -> dict[str, int]:
    """class_counts restricted to durable classes: not LIVE, not CLOCK, not (crashed).
    Every durable section seen with nothing failing is reported as 0 (a cure)."""
    return {key: n for key, n in class_counts(output).items() if _kind(key) == "durable"}


def durable_total(output: str) -> int:
    """The number the build's ratchet gates on: the sum of durable_counts(output)."""
    return sum(durable_counts(output).values())


def kind_totals(output: str) -> dict[str, int]:
    """{'durable': n, 'live': n, 'clock': n, 'crashed': n} from the same class_counts."""
    totals = {"durable": 0, "live": 0, "clock": 0, "crashed": 0}
    for key, n in class_counts(output).items():
        totals[_kind(key)] += n
    return totals


def durable_findings(output: str, root=None) -> dict[str, list[str]]:
    """Each durable class's complete finding lines (a -v run gives complete lists).

    A finding's identity is its stripped line: its record uid or path, and its cause.
    A summary-only class's identity is its summary line. `root` is the tree validated:
    a path inside it is made relative, because a few checks print absolute paths, and an
    identity that moved with the checkout would read as a cure plus a new defect (and
    would write this machine's layout into a tracked file).
    """
    prefix = str(root).rstrip("/") + "/" if root else None
    found: dict[str, list[str]] = {}
    for key, lines in _sections(output):
        if _kind(key) != "durable" or (key == "(preamble)" and not lines):
            continue
        lines = [(text, detail) for text, detail in lines if "CRASHED" not in text]
        details = [text for text, detail in lines if detail]
        chosen = details or [text for text, _ in lines]
        found.setdefault(key, []).extend(text.replace(prefix, "") if prefix else text for text in chosen)
    return found


def durable_delta(baseline_findings: dict[str, list[str]],
                  current_findings: dict[str, list[str]]) -> dict[str, tuple[list[str], list[str]]]:
    """Per durable class, the findings that came IN and went OUT: {class: (in, out)}.

    Named even when the count is unchanged, because a cure and a new defect in one
    class are two events, not zero. Only classes where something moved appear.
    """
    moved: dict[str, tuple[list[str], list[str]]] = {}
    for key in sorted(set(baseline_findings) | set(current_findings)):
        was, now = set(baseline_findings.get(key, [])), set(current_findings.get(key, []))
        came, went = sorted(now - was), sorted(was - now)
        if came or went:
            moved[key] = (came, went)
    return moved


def debt_line(output: str, baseline: dict | None = None, verbose: bool = True, root=None) -> str:
    """The one line tropo-validate prints under its unchanged Summary (f0152564d217).

    Durable, live, clock and crashed come from the same class_counts; the ceiling and the
    identity moves come from the baseline record, when one applies to the tree validated.
    Identity moves are named only under -v, where every class's list is complete. The
    line carries no bracket tag, so no reader of finding lines can count it.
    """
    kinds = kind_totals(output)
    classes = sum(1 for n in durable_counts(output).values() if n)
    ceiling = (baseline or {}).get("durable")
    if ceiling is None:
        where = "no durable ceiling recorded for this tree"
    else:
        diff = kinds["durable"] - int(ceiling)
        where = f"ceiling {ceiling}: " + ("unchanged" if diff == 0 else f"{'up' if diff > 0 else 'down'} {abs(diff)}")
    recorded = (baseline or {}).get("durable_findings")
    if verbose and isinstance(recorded, dict):
        for key, (came, went) in durable_delta(recorded, durable_findings(output, root)).items():
            where += f"; {key}: {len(came)} in, {len(went)} out"
    how = ("counted with -v" if verbose else
           "counted without -v: capped sections undercount, run with -v for the full count")
    return (f"Debt: durable {kinds['durable']} in {classes} class{'' if classes == 1 else 'es'} ({where}), "
            f"live {kinds['live']}, clock {kinds['clock']}, crashed {kinds['crashed']} — {how}")
