"""lib/studio_memory_tier.py: the one renderer of studio memory's current tier (f015dcf61b39,
Agent Lifecycle v4 slice 1b).

The tier is the `## Top-of-Mind` section of the studio memory index (located by
memory_surfaces.studio_index, never a literal name). Its MEMBERSHIP AND ORDER are its own rows: one
`- ` line each, the row's first markdown link naming its target. Rendering never adds, drops or
reorders a row; that is `add` and `drop`, each a separate, ratified act.

A ROW'S TEXT comes from its target entry's `rule:` field (one line, or a list of up to three, one per
trigger) when the entry has one: `- <first rule> · <the row's own link>`, then each further rule as an
indented line of the same row. Any other row keeps its text byte for byte and is reported with its
reason: no rule, an unresolvable target, or an external target (a work record, not a memory entry).
Rendering is byte-stable: render, check, render again changes nothing.

Writers call this and nothing else: the memory-write skill (studio scope: write the entry's rule:,
then `tropo-memory-tier.py add <uid>`), the curator's vault-scope pass (`render`, never a rebuild from
`tier: current`, which would drop 32 of today's 45 rows), and the validator's check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import yaml

from lib import fast_yaml, governed_path

TIER_HEADING = re.compile(r"^## Top-of-Mind\b")
DROPPED_HEADING = "### Dropped from the current tier"
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
RULE_MAX = 3
RULE_CHARS = 280


@dataclass
class Row:
    text: str                      # the row's line, without its newline, continuation lines included
    link: Optional[str] = None     # the row's first markdown link, verbatim: [label](target)
    target: Optional[str] = None   # the link's target path as written
    uid: Optional[str] = None
    kind: str = "unresolvable"     # entry | external | unresolvable


@dataclass
class Tier:
    before: str                    # everything up to the first row (the heading and any note under it)
    rows: List[Row]
    seps: List[str]                # what follows each row, verbatim: the blank lines between rows, and after
                                   # the last row whatever ends the tier (notes, the dropped list)
    after: str                     # from the next level-2 heading to the end
    warnings: List[str] = field(default_factory=list)


def _row(line: str) -> Row:
    row = Row(text=line)
    m = LINK.search(line)
    if not m:
        return row
    row.link, row.target = m.group(0), m.group(2)
    stem = Path(row.target).stem
    uid = re.search(r"([0-9a-f]{12}|[0-9a-f]{8})$", stem)
    row.uid = uid.group(1) if uid else stem
    row.kind = "entry" if row.target.startswith("entries/") else "external"
    return row


def parse(text: str) -> Tier:
    lines = text.splitlines(keepends=True)
    top = next((i for i, ln in enumerate(lines) if TIER_HEADING.match(ln)), None)
    if top is None:
        raise ValueError("no `## Top-of-Mind` heading: the studio memory index has no current tier")
    end = next((i for i in range(top + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    # Rows live above the dropped list, if the tier has one; its lines are history, not rows.
    stop = next((i for i in range(top + 1, end) if lines[i].startswith(DROPPED_HEADING)), end)
    rows: List[Row] = []
    seps: List[str] = []
    i = top + 1
    while i < stop and not lines[i].startswith("- "):     # a note between heading and first row stays
        i += 1
    before = "".join(lines[:i])
    while i < stop and lines[i].startswith("- "):
        j = i + 1
        while j < stop and lines[j].startswith("  ") and lines[j].strip():   # a rule's further lines
            j += 1
        rows.append(_row("".join(lines[i:j]).rstrip("\n")))
        # What follows the row up to the next row, verbatim (blank lines); after the last row, the rest
        # of the tier, dropped list included. The row itself never carries its final newline.
        k = j
        while k < stop and not lines[k].startswith("- "):
            k += 1
        if k >= stop:
            k = end
        seps.append("\n" + "".join(lines[j:k]))
        i = k
    return Tier(before=before, rows=rows, seps=seps, after="".join(lines[end:]))


def _front(path: Path) -> Optional[dict]:
    """The entry's front matter as a mapping, or None when it cannot be read as one (callers that must say
    why call entry_rules)."""
    try:
        split = governed_path.split_frontmatter(path.read_text(encoding="utf-8"))
        front = fast_yaml.safe_load(split.body) if split else None
    except (OSError, governed_path.FrontmatterTooLong, yaml.YAMLError):
        return None
    return front if isinstance(front, dict) else None


def entry_title(root: Path, uid: str) -> str:
    """The title a new row's link carries: the entry's `title:` (else `name:`) as YAML reads it, else its uid.
    One reader with entry_rules, so a title with an escaped quote is the title and not its backslash."""
    front = _front(Path(root) / ".tropo-studio" / "memory" / "entries" / f"{uid}.md") or {}
    for key in ("title", "name"):
        value = front.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return uid


def entry_rules(root: Path, uid: str) -> Tuple[Optional[List[str]], str]:
    """(rule lines, why none). The entry's `rule:` scalar or list, at most three lines.

    The front matter is read as YAML, by the Studio's own fence rule and loader, so a rule is the string
    its quoting says it is: an escaped quote is one character, and its length is its parsed length. A
    regex that strips the outer quotes leaves the backslash of every escape in the text, which showed as
    a literal backslash-quote in eight rendered rows and refused a 279-character rule as 281."""
    path = Path(root) / ".tropo-studio" / "memory" / "entries" / f"{uid}.md"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None, f"entry {uid} unresolvable"
    try:
        split = governed_path.split_frontmatter(text)
    except governed_path.FrontmatterTooLong:
        return None, f"entry {uid} has front matter with no closing fence in reach"
    if split is None:
        return None, f"entry {uid} has no front matter"
    try:
        front = fast_yaml.safe_load(split.body)
    except yaml.YAMLError as exc:
        reason = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        return None, f"entry {uid} front matter does not parse as YAML ({reason}); write rule: as a double-quoted string"
    if not isinstance(front, dict) or front.get("rule") is None:
        return None, f"entry {uid} has no rule"
    value = front["rule"]
    rules = [value] if isinstance(value, str) else value
    shape = (isinstance(rules, list) and 1 <= len(rules) <= RULE_MAX
             and all(isinstance(r, str) and r.strip() and "\n" not in r.strip() and len(r.strip()) <= RULE_CHARS
                     for r in rules))
    if not shape:
        return None, f"entry {uid} has a rule outside the shape (1 to {RULE_MAX} lines, {RULE_CHARS} chars each)"
    return [r.strip() for r in rules], ""


def render_row(root: Path, row: Row) -> Tuple[str, Optional[str]]:
    """(row text, warning or None)."""
    if row.kind == "external":
        return row.text, f"row {row.uid}: an external target keeps its text"
    if row.kind != "entry" or not row.uid:
        return row.text, "a row with no resolvable target keeps its text"
    rules, why = entry_rules(root, row.uid)
    if not rules:
        return row.text, f"row {row.uid}: {why}; it keeps its text"
    return "\n".join(["- {} · {}".format(rules[0], row.link)] + ["  - " + r for r in rules[1:]]), None


def render(root: Path, text: str) -> Tuple[str, List[str]]:
    """(the index with its tier rendered, warnings). Everything outside the tier's rows is untouched."""
    tier = parse(text)
    out, warnings = [tier.before], []
    for row, sep in zip(tier.rows, tier.seps):
        rendered, warning = render_row(root, row)
        out.append(rendered + sep)
        if warning:
            warnings.append(warning)
    return "".join(out) + tier.after, warnings
