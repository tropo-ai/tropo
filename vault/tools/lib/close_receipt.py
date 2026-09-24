"""The canonical dev-close receipt: one name, one reader.

Graph contract `f015053eb8c7` AC4 — *"Both close producers reuse one canonical
receipt"* — and finding `f015d02b8a7e`.

## Why this module exists

Before it, one fact — *what a canonical close receipt is, and that there must be
exactly one per run* — lived in three places:

| site | role | before |
|---|---|---|
| `tropo-close-dev.py` | producer (native close) | hardcoded the literal; carried the only uniqueness guard, **inline** |
| `9e7003b1.py` | producer (runtime weld) | hardcoded the literal; no guard |
| `tropo-lock-release-plan.py` | consumer | defined `CANONICAL_RECEIPT_KIND`, used only there |

So the constant was owned by the *reader*, both *writers* spelled it out
independently, and the uniqueness rule existed in exactly one of the two
producers with no way for the other to call it. Change the receipt kind and two
producers must be found from memory; change the rule and only one has it.

**This module is the one declared source.** The constant lives here; the reader
that answers *"does a canonical receipt already exist in this run folder"* lives
here; both producers and the consumer import it.

## What this module deliberately does NOT do

It does not add a uniqueness *guard* to the runtime producer. Per argus-a185's
split ruling on `f015d02b8a7e`: the shared constant and shared reader are correct
under either answer to the reachability question, but **wiring a guard into the
runtime producer waits until the runtime harness proves a second close is
reachable at all.** A guard on an unreachable path is dead code that looks like
protection — a declared primitive with no demonstrated caller, added by a cure
written to remove exactly that.

talos-t85, 2026-09-19.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Optional

#: The receipt kind the release fan-in consumes. One spelling, one home.
CANONICAL_RECEIPT_KIND = "canonical-dev-close"

#: The journal event a close receipt is carried on.
CLOSE_EVENT = "dev_closed"

#: The journal file inside a pipeline run folder.
RUN_JOURNAL_NAME = "run.jsonl"


def iter_close_events(journal_lines: Iterable[str]) -> Iterable[dict]:
    """Yield parsed `dev_closed` events from raw journal lines.

    Unparseable lines are skipped rather than raising: a journal is append-only
    and a torn final write must not make an existing receipt unreadable. That is
    the behaviour `tropo-close-dev.py` already had; it is preserved here rather
    than tightened, because tightening it would change close semantics under the
    guise of extracting a helper.
    """
    for line in journal_lines:
        if f'"{CLOSE_EVENT}"' not in line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("event") != CLOSE_EVENT:
            continue
        yield event


def find_canonical_receipt(run_folder: Path) -> Optional[dict]:
    """The canonical close receipt in this run folder, or None.

    Returns the LAST matching event, which is what the native closer has always
    done — a journal that somehow carries more than one is reporting the defect
    the fan-in's exactly-one rule exists to catch, and the newest is the one a
    reader would act on. Absence of the journal is absence of a receipt, never
    an error: a run that has not closed has nothing to find.
    """
    journal = Path(run_folder) / RUN_JOURNAL_NAME
    if not journal.is_file():
        return None
    try:
        lines = journal.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    found: Optional[dict] = None
    for event in iter_close_events(lines):
        data = event.get("data") or {}
        if isinstance(data, dict) and data.get("receipt_kind") == CANONICAL_RECEIPT_KIND:
            found = event
    return found


def receipt_tested_sha(receipt: Optional[dict]) -> Optional[Any]:
    """The commit a receipt attests, or None. Accepts either recorded spelling.

    `tested_commit_sha` and `tested_sha` are both written today, by the same
    producers, into the same receipt. Readers should not have to know that.
    """
    if not receipt:
        return None
    data = receipt.get("data") or {}
    if not isinstance(data, dict):
        return None
    return data.get("tested_commit_sha") or data.get("tested_sha")
