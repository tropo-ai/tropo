#!/usr/bin/env python3
"""
---
uid: f01539c4d691
title: check-memory-freshness — Tool
name: check-memory-freshness
type: tool
status: active
owner: vela
domain: "Memory-surface freshness from LINEAGE truth: how many generations have started since each executive's memory surface was last folded. A skipped retirement ceremony cannot hide a stale surface, because retirement lines are not counted — only births are."
spawnable_by:
  - all-executives
  - fleet-ops
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-check-memory-freshness.py [--agent <slug>] [--json]"
script_path: vault/tools/tropo-check-memory-freshness.py
input:
  type: object
  properties:
    agent:
      type: string
      description: "One agent slug; omit to discover this Studio's memory-bearing agents."
    json:
      type: boolean
      description: "Machine-readable rows instead of the human table."
destructive: false
audit_required: false
writes_scope: []
governance_category: reporting
description: "f015fcaf29b9 item 8: the generations-since-last-fold freshness gate, derived from lineage.jsonl rather than fold history. Folding was gated entirely on clean retirement ceremonies happening — V76 (never formally retired) and V77 (retired, no fold) both skipped folds invisibly, and Orpheus's O36/O37 gap is the same shape. This tool counts BORN lines after the fold generation named in each capsule's memory-surface frontmatter (last_curated_generation:, written by the fold; a surface without it falls back to generation:, labelled approximate, because a sweep writes the live generation there — C7 f0151ea6799c), so the count is immune to missing or malformed retirement rows. Threshold mirrors the F5 gate: >=3 generations elapsed flags STALE. The unfolded-jsonl arm of F5 stays with the weekly curator; this is the generations arm, standalone, usable by the loop and by any boot."
domain_tags:
  - memory
  - freshness
  - lineage
  - fleet-ops
trigger_description: "Reach for this at the weekly memory-curation sweep, at boot when memory freshness is in question, or whenever a retirement ceremony was skipped or botched and you need to know whether the agent's memory surface went quietly stale."
created: 2026-09-07
created_by: vela-v79
modified: 2026-09-28
modified_by: talos-t97
governed_by: 8dd772a0
member_of:
  - 8dd772a0
schema_version: 2
extraction_scope: argo-reference  # Ships by the explicit FILE row in b2e7d4a9.
refs:
  - f015fcaf29b9
tags:
  - tool
  - cli
  - memory
  - freshness
subsystem_hub:
  - 8dd772a0
---

Count births, not ceremonies.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import memory_surfaces  # noqa: E402  — Phase 2 (f0153a6df07f) name resolution

STALE_THRESHOLD = 3  # mirrors the F5 gate's generations arm
# The byte ERROR bound the validator enforces. Its one home is lib.memory_surfaces
# (C7 f0151ea6799c AC7); the memory capsule states the pin range, not this number.
BYTE_CEILING = memory_surfaces.SURFACE_HARD_BYTES
BYTE_WARN_FLOOR = 2048  # O38's second axis: a surface that cannot accept its next pin
#                     is as stale as one never folded — it fails at validation, on
#                     someone else's commit (live-proven 2026-09-07 at 65 bytes clear)


def studio_root(explicit: str | None) -> Path:
    root = Path(explicit).resolve() if explicit else Path(__file__).resolve().parents[2]
    if not (root / "vault").is_dir():
        raise SystemExit(f"REFUSED: not a Studio root (no vault/): {root}")
    return root


def memory_agents(root: Path) -> list[str]:
    """Discover agent homes with a current or legacy memory surface in this Studio."""
    agents = root / "agents"
    if not agents.is_dir():
        return []
    return sorted(
        home.name for home in agents.iterdir()
        if home.is_dir() and memory_surfaces.agent_index(root, home.name).is_file()
    )


def entry_frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.startswith("---"):
        return {}
    try:
        block = text[3 : text.index("\n---", 3)]
    except ValueError:
        return {}
    fields: dict = {}
    for line in block.splitlines():
        m = re.match(r"^([A-Za-z0-9_]+):\s*(.*)$", line)
        if m:
            fields[m.group(1)] = _scalar(m.group(2))
    return fields


def _scalar(raw: str) -> str:
    """One frontmatter value, without its quotes or a trailing inline comment.

    `generation: T96  # folded after the close` is `T96`, not the whole line (C7
    AC5): until C7 the comment rode into the value, and the fold generation then
    matched no born row, so the surface read `unresolvable`. A quoted value keeps a
    `#` inside its quotes; YAML starts a comment only at a `#` after whitespace.
    """
    value = raw.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        if end > 0:
            return value[1:end]
    return re.split(r"\s+#", value, maxsplit=1)[0].strip().strip("\"'")


def fold_generation(fm: dict) -> tuple:
    """(generation, basis) of the surface's last fold.

    `last_curated_generation` is written by the fold itself. `generation` is not
    the fold's: a sweep that folds another agent's surface writes the LIVE
    generation there (the V84 sweep moved Metis's `generation` G143 -> G147 while
    the fold generation moved G143 -> G146). So a fallback to it is labelled
    approximate, never presented as the fold's generation (C7 AC5).
    """
    if fm.get("last_curated_generation"):
        return fm["last_curated_generation"], "last_curated_generation"
    if fm.get("generation"):
        return fm["generation"], "generation (approximate: no last_curated_generation)"
    return None, None


def born_generations(lineage: Path) -> list:
    born: list = []
    if not lineage.is_file():
        return born
    for line in lineage.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("t") == "born" and row.get("gen"):
            generation = str(row["gen"])
            # A first live activation claims the genesis placeholder by appending
            # another born row for the SAME generation. Count identities, not rows.
            if generation not in born:
                born.append(generation)
    return born


def check_agent(root: Path, slug: str) -> dict:
    # Phase 2 (f0153a6df07f): resolves memory.md, falls back to agent-memory.md.
    # The reported `surface` is whichever one actually resolved, so a stale
    # verdict names the file the reader must open — not a name from this source.
    memory = memory_surfaces.agent_index(root, slug)
    lineage = root / "agents" / slug / "lineage.jsonl"
    row = {
        "agent": slug,
        "surface": memory.relative_to(root).as_posix(),
        "folded_at_generation": None,
        "fold_generation_basis": None,
        "approximate": False,
        "live_generation": None,
        "generations_since_fold": None,
        "bytes": None,
        "bytes_remaining": None,
        "verdict": "no-capsule",
        "detail": "",
    }
    if not memory.is_file():
        row["detail"] = "no %s — nothing to be stale" % memory.name
        return row
    fm = entry_frontmatter(memory)
    row["folded_at_generation"], row["fold_generation_basis"] = fold_generation(fm)
    row["approximate"] = bool(row["fold_generation_basis"]) and row["fold_generation_basis"] != "last_curated_generation"
    born = born_generations(lineage)
    if not born:
        row["verdict"] = "unresolvable"
        row["detail"] = "lineage.jsonl carries no born rows; cannot count"
        return row
    row["live_generation"] = born[-1]
    row["bytes"] = memory.stat().st_size
    row["bytes_remaining"] = BYTE_CEILING - row["bytes"]
    if not row["folded_at_generation"]:
        row["verdict"] = "never-folded"
        row["detail"] = (
            "%s carries neither last_curated_generation: nor generation: — the "
            "surface has no fold record at all" % memory.name
        )
        return row
    fold_gen = str(row["folded_at_generation"])
    if fold_gen not in born:
        row["verdict"] = "unresolvable"
        row["detail"] = (
            "fold generation %s not found in lineage born rows (%s…%s); the "
            "entry and the lineage disagree on history"
            % (fold_gen, born[0], born[-1])
        ) + _approximate_note(row)
        return row
    # Births strictly after the fold generation: immune to missing retirement
    # rows by construction — a ceremony that never ran hides nothing.
    elapsed = len(born[born.index(fold_gen) + 1 :])
    row["generations_since_fold"] = elapsed
    byte_starved = row["bytes_remaining"] is not None and row["bytes_remaining"] < BYTE_WARN_FLOOR
    if byte_starved and elapsed >= STALE_THRESHOLD:
        row["verdict"] = "STALE"
        row["detail"] = (
            "%d generations since fold AND %d bytes below the %d ceiling — "
            "fold overdue on both axes"
            % (elapsed, row["bytes_remaining"], BYTE_CEILING)
        )
    elif byte_starved:
        row["verdict"] = "BYTE-TIGHT"
        row["detail"] = (
            "%d bytes remaining under the %d error ceiling — the next pin "
            "breaks validation on whoever commits it; fold before adding"
            % (row["bytes_remaining"], BYTE_CEILING)
        )
    elif elapsed >= STALE_THRESHOLD:
        row["verdict"] = "STALE"
        row["detail"] = (
            "%d generation(s) born since the last fold (%s -> %s) with no "
            "fold recorded — the F5 generations arm should have fired"
            % (elapsed, fold_gen, born[-1])
        )
    else:
        row["verdict"] = "ok"
        row["detail"] = "%d generation(s) since fold %s" % (elapsed, fold_gen)
    row["detail"] += _approximate_note(row)
    return row


def _approximate_note(row: dict) -> str:
    if not row.get("approximate"):
        return ""
    return (" [approximate: read from generation:, which a sweep writes as the live "
            "generation; no last_curated_generation: on this surface]")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Memory-surface freshness from lineage truth: generations born "
            "since each capsule's last fold. Births are counted, not "
            "ceremonies, so a skipped retirement cannot hide a stale surface "
            "(f015fcaf29b9 item 8)."
        )
    )
    parser.add_argument("--agent", default=None, help="one agent slug (default: discover memory-bearing agents)")
    parser.add_argument("--studio", default=None, help="studio root (default: auto)")
    parser.add_argument("--json", action="store_true", help="machine rows")
    args = parser.parse_args(argv)

    root = studio_root(args.studio)
    slugs = [args.agent] if args.agent else memory_agents(root)
    rows = [check_agent(root, slug) for slug in slugs]
    stale = [r for r in rows if r["verdict"] in ("STALE", "never-folded", "BYTE-TIGHT")]

    if args.json:
        print(json.dumps({"rows": rows, "stale_count": len(stale)}, indent=2))
    else:
        print("Memory-surface freshness (from lineage births, not ceremonies)")
        for r in rows:
            print(
                "  %-9s %-12s since-fold=%-4s bytes=%-6s %s"
                % (
                    r["agent"],
                    r["verdict"],
                    r["generations_since_fold"],
                    r.get("bytes"),
                    r["detail"],
                )
            )
        print(
            "%d of %d surface(s) past the fold-freshness gate"
            % (len(stale), len(rows))
        )
    return 1 if stale else 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
