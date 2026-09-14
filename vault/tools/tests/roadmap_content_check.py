#!/usr/bin/env python3
"""AC8: the first roadmap and the canon agree, and the board is discoverable.

  python3 vault/tools/tests/roadmap_content_check.py

R1 development contract `f015bc9a82a5`, AC8: "The first roadmap and canonical
teaching agree with Mike's approved work model and the board is discoverable."

This reads the ACTUAL definition, canon, navigation and roadmap records. It
does not assert against a fixture, because the thing under test is whether the
Studio's real content says what the approved work model says.

It reports per-check rather than at the first failure, and it never repairs
anything. Several checks cover the Metis adoption lane, which is a different
owner's work: a FAIL here is usually a true statement that a lane is not
finished, not a defect in this script. Saying so plainly is the point --
"pretending an unperformed check was all-clear" is the failure this whole
contract exists to end.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))

from lib import roadmap as R  # noqa: E402

#: Mike's ruled horizon for the first roadmap (contract §6).
APPROVED_HORIZON = ("1.97.0", "1.98.0", "later")

#: The canon that teaches the work model. Contract §6: "Most work never needs
#: all five stages; keep the no-ceremony frame explicit."
CANON_UID = "2d4f8c91"

#: The generated board. Contract §5: output is boards/roadmap.html.
GENERATED_BOARD = "boards/roadmap.html"

STUDIO_MAP = "docs/tropo-studio-map.md"


class Result:
    def __init__(self):
        self.rows = []

    def add(self, name, ok, detail, owner="talos"):
        self.rows.append({"check": name, "ok": bool(ok),
                          "detail": detail, "owner": owner})

    @property
    def failed(self):
        return [r for r in self.rows if not r["ok"]]


def check_roadmap(root: Path, out: Result) -> R.Roadmap | None:
    selection = R.select_active_roadmap(root)
    if not selection.has_roadmap:
        out.add("a first roadmap exists", False,
                "no active roadmap in this Studio", owner="metis")
        return None
    roadmap = selection.roadmap
    out.add("a first roadmap exists", True, f"{roadmap.uid} — {roadmap.title}",
            owner="metis")

    declared = [e.normalized for e in R.sorted_horizon(roadmap.releases)]
    matches = declared == list(APPROVED_HORIZON)
    out.add("horizon matches the approved 1.97.0 / 1.98.0 / later", matches,
            f"declared: {declared}", owner="metis")

    # "No invented placements": every row must point at a record that exists.
    unresolved = [row.record for row in roadmap.rows
                  if R.resolve_record(row.record, root) is None]
    out.add("every placement points at a real record", not unresolved,
            f"{len(roadmap.rows)} rows, {len(unresolved)} unresolved"
            + (f": {unresolved[:5]}" if unresolved else ""), owner="metis")

    # Tier/size decisions preserved, not blanked.
    typed = [r for r in roadmap.rows if r.tier in R.TIERS]
    out.add("every row carries a legal tier", len(typed) == len(roadmap.rows),
            f"{len(typed)}/{len(roadmap.rows)} rows tiered core|extended",
            owner="metis")
    return roadmap


def check_canon(root: Path, out: Result) -> None:
    path = R.resolve_record(CANON_UID, root)
    if path is None:
        out.add("the work-model canon exists", False,
                f"{CANON_UID} does not resolve", owner="metis")
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    out.add("the work-model canon exists", True, str(path.relative_to(root)),
            owner="metis")

    # The no-ceremony frame, in whatever words it is written.
    unforced = re.search(
        r"(never needs?|not every|most work|do(es)? not need).{0,80}(five|all five|every stage)",
        text, re.I | re.S)
    out.add("the canon teaches that stages are UNFORCED", bool(unforced),
            (unforced.group(0)[:110].replace("\n", " ") if unforced
             else "no sentence says most work does not need all five stages"),
            owner="metis")

    mentions_roadmap = "roadmap" in text.casefold()
    out.add("the canon mentions the roadmap stage", mentions_roadmap,
            "roadmap named in the canon" if mentions_roadmap else "not mentioned",
            owner="metis")


def check_board_discoverable(root: Path, out: Result) -> None:
    board = root / GENERATED_BOARD
    out.add("the generated board exists", board.is_file(),
            f"{GENERATED_BOARD}" + (f" ({board.stat().st_size} bytes)"
                                    if board.is_file() else " — absent"))

    smap = root / STUDIO_MAP
    if not smap.is_file():
        out.add("the board is discoverable from the Studio Map", False,
                f"{STUDIO_MAP} not found")
        return
    map_text = smap.read_text(encoding="utf-8", errors="replace")
    linked = GENERATED_BOARD in map_text or "roadmap.html" in map_text
    out.add("the board is discoverable from the Studio Map", linked,
            "the Map links the generated board" if linked else
            f"the Map does not link {GENERATED_BOARD}; a reader is pointed "
            f"at a hand-maintained board instead")


def check_board_links(root: Path, out: Result) -> None:
    board = root / GENERATED_BOARD
    if not board.is_file():
        out.add("every board link resolves", False, "no board to check")
        return
    page = board.read_text(encoding="utf-8", errors="replace")
    hrefs = re.findall(r"href='([^']+)'", page)
    relative = [h for h in hrefs if not h.startswith(("http", "#", "mailto:"))]
    broken = [h for h in relative if not (board.parent / h).exists()]
    out.add("every board link resolves", not broken,
            f"{len(relative)} relative links, {len(broken)} broken"
            + (f": {broken[:4]}" if broken else ""))


def check_definition(root: Path, out: Result) -> None:
    """Section order and titles come from the definition, not the renderer."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_content_check_renderer", TOOLS / "tropo-render-roadmap.py")
    renderer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(renderer)

    definition, origin = renderer.load_definition(root)
    sections = definition.get("sections") or []
    roles = [renderer.role_of(s) for s in sections]
    expected = [renderer.ROLE_HORIZON, renderer.ROLE_PLACED,
                renderer.ROLE_UNGROOMED, renderer.ROLE_OFFROAD]
    out.add("the board definition resolves", bool(sections), origin)
    out.add("named section order is horizon, placed, ungroomed, off-road",
            roles == expected, f"roles in order: {roles}")
    unknown = [s.get("title") for s, r in zip(sections, roles)
               if r == renderer.ROLE_UNKNOWN]
    out.add("no section has an unrecognised (query, render, columns) tuple",
            not unknown, f"unrecognised: {unknown}" if unknown else "all four known")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="AC8: the first roadmap, the canon and board discoverability.")
    parser.add_argument("--studio-root", default=None)
    args = parser.parse_args(argv)
    root = Path(args.studio_root).resolve() if args.studio_root else ROOT

    out = Result()
    check_roadmap(root, out)
    check_canon(root, out)
    check_definition(root, out)
    check_board_discoverable(root, out)
    check_board_links(root, out)

    width = max(len(r["check"]) for r in out.rows)
    print(f"AC8 — roadmap content and discoverability  ({root})\n")
    for row in out.rows:
        mark = "ok  " if row["ok"] else "FAIL"
        print(f"  [{mark}] {row['check']:<{width}}  {row['detail']}")

    print()
    if not out.failed:
        print(f"AC8: PASS ({len(out.rows)}/{len(out.rows)})")
        return 0

    mine = [r for r in out.failed if r["owner"] == "talos"]
    theirs = [r for r in out.failed if r["owner"] != "talos"]
    print(f"AC8: FAIL ({len(out.rows) - len(out.failed)}/{len(out.rows)} passed)")
    if theirs:
        print(f"  {len(theirs)} of these belong to the Metis adoption lane, not the "
              f"runtime — a true statement that the lane is unfinished:")
        for row in theirs:
            print(f"    - {row['check']}")
    if mine:
        print(f"  {len(mine)} belong to the runtime lane:")
        for row in mine:
            print(f"    - {row['check']}: {row['detail']}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
