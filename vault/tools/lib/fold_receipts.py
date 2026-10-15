"""fold_receipts.py: the one reader of an agent's folds.jsonl (dev-spec f0154b0493ed, step B).

tropo-memory-fold.py writes and recovers folds. tropo-check-memory-freshness.py (the weekly backstop) and
tropo-studio-status.py (the curator row) read the same receipts to say whether a fold is stalled. In review 289
(finding 3) two readers of one fact disagreed: the fold tool refused a receipt whose state it did not know, while
the freshness tool counted any state outside its own list as settled, so an operator's hand-appended line cleared
the debt in one tool and broke every gesture of the other. The state names, the shape of a receipt and the rule for
what is debt live here, once. Standard library only: the freshness tool ships by itself and must not need the fold
tool's own module.
"""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from pathlib import Path

RECEIPTS_NAME = "folds.jsonl"
TERMINAL = ("published", "superseded", "unknown")
STATES = ("begun", "publishing") + TERMINAL
#: A fold in one of these states is fold debt (the backstop's reading). Nothing clears `unknown`: A209 withdrew that
#: finding (review 289 finding 2) as a build item, so it stays terminal and debt until a person says otherwise.
DEBT_STATES = ("begun", "publishing", "unknown")
FOLD_RE = re.compile(r"fold:(?P<slug>[a-z][a-z0-9_-]*):(?P<gen>[A-Za-z]+[0-9]+):(?P<seq>[1-9][0-9]*)")


class ReceiptsUnreadable(Exception):
    """The receipt file cannot be read as fold receipts. Whoever reads it says so and acts on nothing."""


def parse(data: bytes, label: str = RECEIPTS_NAME) -> list:
    """Every receipt in the file's bytes, in order. Raises ReceiptsUnreadable for a last line without its newline,
    a line that is not JSON, and a line that is not a receipt (a state outside STATES, or no fold id)."""
    if data and not data.endswith(b"\n"):
        raise ReceiptsUnreadable(f"{label}: the last line is incomplete; a person decides")
    rows = []
    for number, raw in enumerate(data.split(b"\n")[:-1] if data else [], 1):
        if not raw.strip():
            continue
        try:
            row = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ReceiptsUnreadable(f"{label}: line {number} does not parse; a person decides")
        if (not isinstance(row, dict) or row.get("state") not in STATES
                or not FOLD_RE.fullmatch(str(row.get("fold", "")))):
            raise ReceiptsUnreadable(f"{label}: line {number} is not a fold receipt")
        rows.append(row)
    return rows


def read(path) -> list:
    """The receipts at `path`; none when the file is absent. Raises ReceiptsUnreadable when it cannot be read."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise ReceiptsUnreadable(f"{path.name}: cannot be read ({exc})")
    return parse(data, path.name)


def folds_of(rows: list) -> "OrderedDict":
    """Each fold's recorded state (its last line) and the receipts that matter, in first-seen order."""
    table: OrderedDict = OrderedDict()
    for row in rows:
        f = table.get(row["fold"])
        if f is None:
            f = table[row["fold"]] = {"fold": row["fold"], "state": None, "begun": None, "first_publishing": None,
                                      "publishing": None, "published": None, "superseded": None}
        f["state"] = row["state"]
        if row["state"] == "begun" and f["begun"] is None:
            f["begun"] = row
        elif row["state"] == "publishing":
            if f["first_publishing"] is None:
                f["first_publishing"] = row
            f["publishing"] = row
        elif row["state"] == "published":
            f["published"] = row
        elif row["state"] == "superseded":
            f["superseded"] = row
    return table


def debt(table) -> list:
    """The folds that are fold debt: the last receipt is begun, publishing or unknown."""
    return [f for f in table.values() if f["state"] in DEBT_STATES]
