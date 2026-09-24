#!/usr/bin/env python3
"""AC4b as a command a tool can run — the shipped-box census (f0153dedb32b).

    python3 -B vault/tools/tests/ac4b_census_f015578a82ba.py <built-box-path>

AC4b's declared behaviour: *no shipped surface and no generated catalog names a
deleted tool, excluding recorded history (the frozen test fixtures that are copies
of real run journals) and the records the pipeline-records rule leaves for Tier C
(declared retired in lib/release_bindings.RETIRED_EXECUTORS).*

Its verify.command was the prose `grep -rn "<deleted-tool>" on the BUILT box, plus
a control term known to be present`, which tropo-verify reads as `prose only`, so
the criterion could never earn a receipt. Mike ruled option 1 on 2026-09-23 12:02Z,
verbatim "1": rewrite both checks as commands a tool can run.

NOTHING HERE IS TYPED THAT CAN BE READ.
  * the six deleted tool names come from the spec's own committed_substrate
    DEPRECATED rows, via the AC4 census's `deleted_tools()` — IMPORTED, not
    re-implemented, because one fact with two readers is this release's own
    defect and AC4 already owns that reader.
  * the Tier-C exclusions come from lib/release_bindings.RETIRED_EXECUTORS, which
    is where the criterion says they are declared.
  * the fixture exclusion comes from the AC4 census's FIXTURE_DIRS.

THE CONTROL IS BUILT IN, because a census that finds nothing is indistinguishable
from a census that is broken — the failure this whole release exists to remove,
and the one I shipped myself this morning in an inert control. A term known to be
present in any real box must be found. If the control term is missing, the census
did not read the box and the run FAILS rather than reporting a clean sweep.

EXIT 0 only when the control term was found AND no shipped surface names a
deleted tool. Exit 1 on a real hit. Exit 2 when the census could not run — which
is never a pass.

argus-a192, 2026-09-23, under Mike's "1". Scored by metis-g145 as non-author;
neither the Argus line nor T89 may score it, both being the deletion's builders.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]

#: THE CONTROL, and it is a PATH, not merely a term. An earlier cut asserted only
#: that the string "tropo-build-release.py" appeared somewhere. I then ran the
#: census against a SUBDIRECTORY of a box by mistake — 196 files instead of 1,608 —
#: and the control passed, because that subtree happened to contain the term. A
#: control that a fragment of the box satisfies proves the walker read SOMETHING,
#: not that it read the BOX, and under-reporting is the whole failure mode here.
#: Requiring the term at its known path makes a subtree fail: a box that does not
#: carry vault/tools/tropo-build-release.py is not a box.
CONTROL_TERM = "tropo-build-release.py"
CONTROL_PATH = "vault/tools/tropo-build-release.py"

#: Text files worth reading in a box. A deleted tool's NAME is the subject, so
#: binaries and archives cannot carry the defect this criterion is about.
TEXT_SUFFIXES = {".py", ".md", ".json", ".jsonl", ".yaml", ".yml", ".txt",
                 ".html", ".sh", ".toml", ".cfg", ".ini"}


def _load_ac4_census():
    """The AC4 census module, imported for its readers — never re-implemented."""
    path = ROOT / "vault" / "tools" / "tests" / "test_deletion_census_f015578a82ba.py"
    spec = importlib.util.spec_from_file_location("_ac4_census", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _retired_executor_uids() -> set:
    """Tier-C records the criterion excludes, read from where it says they live."""
    sys.path.insert(0, str(ROOT / "vault" / "tools"))
    from lib.release_bindings import RETIRED_EXECUTORS
    return set(RETIRED_EXECUTORS)


#: The line-content hash, verified against metis-g145's disposition rather than
#: guessed: the line exactly as splitlines() yields it, sha256, first 16 hex.
#: Measured across all 51 of her rows — raw and rstrip both match 51/51, strip
#: matches only 41/51, so a stripped hash would have silently mismatched ten sites
#: and left the census red on reviewed ground.
def line_key(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()[:16]


def reviewed_sites(spec_path: Path) -> dict:
    """The non-author's dispositioned sites, read from the SPEC — never a workspace.

    THE LIST'S HOME IS THE POINT. metis-g145's disposition was authored in
    agents/metis/.tropo-capsule/workspace/g145/, which is the per-generation
    workspace agents tidy away — the same defect as f01586a26b64, where a governed
    gesture's guard existed only as workspace copies that then diverged. A criterion
    whose verdict depends on a file under .tropo-capsule/ is a gate with an
    evaporating allowlist, so the list lives on the spec as governed substrate and
    this reads it by key.

    Keyed by (path, line-content hash) rather than by line number: a reviewed site
    whose CONTENT changes gets a new hash, falls off the list, and goes red — which
    re-asks the question exactly when the text changed, and is the fail-safe
    direction.
    """
    fm = yaml.safe_load(spec_path.read_text(encoding="utf-8").split("---", 2)[1]) or {}
    rows = [r for r in (fm.get("ac4b_reviewed_sites") or []) if isinstance(r, dict)]
    keyed = {(str(r.get("path")), str(r.get("line_sha256"))): r for r in rows}
    # ROWS COLLAPSE TO KEYS AND THAT MUST BE VISIBLE. One line naming two deleted
    # tools produces two census hits and needs only ONE disposition, so N rows
    # legitimately become fewer keys. Reported rather than left to look like rows
    # were dropped — a silent count change is the shape I have spent today filing.
    return keyed, len(rows)


def census(box: Path, reviewed: dict) -> tuple:
    ac4 = _load_ac4_census()
    tools = ac4.deleted_tools()
    fixture_dirs = tuple(getattr(ac4, "FIXTURE_DIRS", ("vault/tools/tests/fixtures/",)))
    retired = _retired_executor_uids()
    if not tools:
        raise SystemExit("CENSUS DID NOT RUN: the spec declares no DEPRECATED tools; "
                         "the name source is broken, which is not a clean sweep (exit 2)")

    patterns = {t: re.compile(re.escape(t)) for t in tools}
    hits, control_seen, scanned = [], False, 0
    matched_reviewed = set()

    for path in sorted(box.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        rel = path.relative_to(box).as_posix()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        scanned += 1
        if rel == CONTROL_PATH and CONTROL_TERM in text:
            control_seen = True
        if any(rel.startswith(d) for d in fixture_dirs):
            continue                      # recorded history, the criterion's own exclusion
        if any(uid in rel for uid in retired):
            continue                      # Tier C, declared retired in RETIRED_EXECUTORS
        lines = text.splitlines()
        for tool, rx in patterns.items():
            for m in rx.finditer(text):
                n = text.count("\n", 0, m.start()) + 1
                key = (rel, line_key(lines[n - 1])) if n - 1 < len(lines) else (rel, "")
                if key in reviewed:
                    matched_reviewed.add(key)   # dispositioned by the non-author
                    continue
                hits.append((rel, n, tool))
    return tools, hits, control_seen, scanned, matched_reviewed


def main() -> int:
    ap = argparse.ArgumentParser(description="AC4b shipped-box census.")
    ap.add_argument("box", help="path to the BUILT box root")
    ap.add_argument("--spec", default=None,
                    help="the dev-spec carrying ac4b_reviewed_sites. Defaults to "
                         "f015578a82ba on disk; override to score a candidate revision.")
    args = ap.parse_args()
    box = Path(args.box).resolve()
    if not box.is_dir():
        print(f"CENSUS DID NOT RUN: {box} is not a directory (exit 2)", file=sys.stderr)
        return 2
    spec_path = (Path(args.spec) if args.spec else
                 Path(_load_ac4_census().SPEC))
    if not spec_path.is_file():
        print(f"CENSUS DID NOT RUN: no spec at {spec_path} (exit 2)", file=sys.stderr)
        return 2
    reviewed, declared_rows = reviewed_sites(spec_path)

    tools, hits, control_seen, scanned, matched = census(box, reviewed)
    print(f"box                : {box}")
    print(f"files scanned      : {scanned}")
    print(f"deleted tools (read from the spec, {len(tools)}): {', '.join(tools)}")

    # THE CONTROL, checked BEFORE the verdict: a census that scanned nothing, or
    # read the wrong tree, reports a clean sweep that means nothing.
    if not control_seen:
        print(f"\nCONTROL FAILED: {CONTROL_PATH!r} was not found among {scanned} "
              f"scanned file(s). Every real box carries it, so either this is not a box "
              f"root (a subtree will scan happily and under-report) or the walker did "
              f"not reach shipped content. Either way its silence about deleted tools "
              f"proves nothing. NOT a clean sweep (exit 2).", file=sys.stderr)
        return 2
    print(f"control            : {CONTROL_PATH} FOUND — this is a box root, not a subtree")

    collapsed = declared_rows - len(reviewed)
    print(f"reviewed sites     : {declared_rows} row(s) on {spec_path.name} -> "
          f"{len(reviewed)} unique (path, line) key(s)"
          + (f" ({collapsed} row(s) share a line with another tool name)" if collapsed else "")
          + f"; {len(matched)} matched in this box")
    stale = sorted(k for k in reviewed if k not in matched)
    if stale:
        print(f"  NOTE: {len(stale)} reviewed site(s) matched NOTHING here — the text "
              f"moved or the box differs. Reported, never silent; re-disposition them "
              f"rather than trusting the list:")
        for rel, sha in stale[:10]:
            print(f"    - {rel} [{sha}]")

    if hits:
        print(f"\nAC4b FAILS: {len(hits)} shipped surface(s) name a deleted tool and are "
              f"NOT on the reviewed-sites list:")
        for rel, line, tool in hits:
            print(f"  {rel}:{line}  names {tool}")
        return 1

    print("\nAC4b PASSES: every mention of a deleted tool is either excluded by the "
          "criterion's own text (fixtures, RETIRED_EXECUTORS) or dispositioned on the "
          "reviewed-sites list by a non-author. A NEW mention anywhere goes red.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
