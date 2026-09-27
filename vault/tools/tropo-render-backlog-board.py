#!/usr/bin/env python3
"""
---
uid: f015da2cb660
title: render-backlog-board — Tool
name: render-backlog-board
type: tool
status: active
owner: vela
domain: "Render a feature-backlog board from an explicitly supplied verification seed and this Studio's current index."
spawnable_by:
  - all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-render-backlog-board.py --seed PATH [--out PATH] [--studio PATH]"
script_path: vault/tools/tropo-render-backlog-board.py
input:
  type: object
  required: [seed]
  properties:
    seed:
      type: string
      description: "Required verification-pass JSON; generated/provenance fields are displayed only when supplied."
    out:
      type: string
      description: "Output HTML (default: boards/backlog/current.html)."
destructive: false
audit_required: false
writes_scope:
  - boards/**
governance_category: reporting
description: "Rebuilds a feature-backlog board from two layers: a supplied verification seed's per-record verdicts and evidence, and the machine-local index's current record state. Optional generated/provenance fields retain the seed author's attribution; no verification pass is claimed without supplied provenance. An explicit --out selects another output path."
domain_tags:
  - board
  - backlog
  - record-of-truth
  - deterministic-render
trigger_description: "Reach for this whenever the feature-backlog record of truth is questioned, after any verification pass lands a new seed dataset, or on schedule at the recurring verification cadence. Never edit the board by hand — rerun this."
created: 2026-09-07
created_by: vela-v79
modified: 2026-09-09
modified_by: argus-a177
governed_by: 8dd772a0
member_of:
  - 8dd772a0
schema_version: 2
extraction_scope: argo-reference  # Ships by the explicit FILE row in b2e7d4a9.
refs:
  - 1419ef3f
  - 756a70a9
tags:
  - tool
  - cli
  - board
subsystem_hub:
  - 8dd772a0
---

A board that is rendered is true; a board that is maintained is a future apology.
"""

from __future__ import annotations

import argparse
import datetime
import os
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib.governed_path import UID_HEX_PATTERN  # noqa: E402

DEFAULT_OUT = "boards/backlog/current.html"
UID_RE = re.compile(rf"\b({UID_HEX_PATTERN})\b")
OPEN_STATES = {"active", "draft", "new", "design", "opened", "in-progress", ""}


def studio_root(explicit: str | None) -> Path:
    root = Path(explicit).resolve() if explicit else Path(__file__).resolve().parents[2]
    if not (root / "vault").is_dir():
        raise SystemExit(f"REFUSED: not a Studio root: {root}")
    return root


def load_index(root: Path) -> dict:
    """uid -> {type, status, state, title} from the machine-local index."""
    out: dict = {}
    index = root / "vault" / "00-index.jsonl"
    if not index.is_file():
        return out
    for line in index.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        uid = e.get("uid")
        if uid:
            out[str(uid)] = e
    return out


import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from lib.open_work import is_closed as _is_closed  # noqa: E402


def live_status(uid: str, index: dict) -> dict:
    e = index.get(uid)
    if e is None:
        return {"uid": uid, "live": "not-in-index", "detail": ""}
    status = str(e.get("status", "") or "").lower()
    state = str(e.get("state", "") or "").lower()
    title = str(e.get("title", "") or "")[:90]
    # One declared source (task f0154d5d9753). The private set that stood here
    # never consulted `state`, so an ARCHIVED record rendered "still open" on a
    # board the founder reads. It also missed cancelled/shipped/recycled.
    closed = _is_closed({"status": status, "state": state})
    return {
        "uid": uid,
        "live": ("CLOSED since the pass" if closed else "still open"),
        "detail": f"status={e.get('status','?')} state={e.get('state','?')} | {title}",
    }


def frontmatter_of(root: Path, uid: str) -> dict:
    """Best-effort frontmatter for a record uid, wherever it lives."""
    import os
    candidates = [root / "vault" / "files" / f"{uid}.md"]
    candidates += list((root / "vault" / "files").glob(f"*{uid}*.md"))
    candidates += list((root / "agents").rglob(f"*{uid}*.md"))
    seen = set()
    for c in candidates:
        if c in seen or not c.is_file():
            continue
        seen.add(c)
        text = c.read_text(encoding="utf-8", errors="replace")
        fm: dict = {"path": str(c.relative_to(root))}
        m = re.search(r"^title:\s*(.+)$", text, re.M)
        if m:
            fm["title"] = m.group(1).strip().strip("\"'")
        m = re.search(r"^type:\s*(\S+)", text, re.M)
        if m:
            fm["type"] = m.group(1)
        m = re.search(r"^created:\s*'?([0-9-]+)", text, re.M)
        if m:
            fm["created"] = m.group(1)
        m = re.search(r"^closed_at:\s*'?([0-9T:.-]+Z?)", text, re.M)
        if m:
            fm["closed"] = m.group(1)[:10]
        m = re.search(r"^status:\s*(\S+)", text, re.M)
        if m:
            fm["status"] = m.group(1)
        if "title" in fm or "path" in fm:
            return fm
    return {}


def rows_from_pool(pool: list, index: dict, root: Path = None) -> list:
    rows = []
    for entry in pool:
        text = entry if isinstance(entry, str) else json.dumps(entry)
        m = UID_RE.search(text)
        uid = m.group(1) if m else None
        live = live_status(uid, index) if uid else {
            "uid": None, "live": "unresolvable", "detail": "no uid in seed entry",
        }
        fm = frontmatter_of(root, uid) if (uid and root) else {}
        rows.append({"seed": text, "live": live, "uid": uid, "fm": fm})
    return rows


def section(title: str, note: str, rows: list, out_dir: str = ".", root_abs: Path = None) -> str:
    parts = [f"<section><h2>{html.escape(title)}</h2>"]
    if note:
        parts.append(f"<p class='note'>{html.escape(note)}</p>")
    # group rows by record type from frontmatter, then render one table per
    # group with dates and openable links (relative hrefs work from file://)
    groups: dict = {}
    for r in rows:
        rtype = (r.get("fm") or {}).get("type", "unknown")
        groups.setdefault(rtype, []).append(r)
    for rtype in sorted(groups):
        grows = sorted(
            groups[rtype],
            key=lambda r: (r.get("fm") or {}).get("created", "9999"),
        )
        parts.append(f"<h3 class='grouph'>{html.escape(rtype)} <span class='dim'>({len(grows)})</span></h3>")
        parts.append(
            "<table><tr><th>Record</th><th>Created</th><th>Closed</th>"
            "<th>Live state (derived at render)</th></tr>"
        )
        for r in grows:
            fm = r.get("fm") or {}
            uid = r.get("uid")
            href = fm.get("path")
            if href:
                href = os.path.relpath(str(root_abs / href), out_dir)
            title = fm.get("title") or r["seed"][:90]
            if href:
                cell = (f"<a href='{html.escape(href)}'>{html.escape(title)}</a>"
                        f"<br><span class='dim'>{uid or ''}</span>")
            else:
                cell = html.escape(title)
            live_cls = "closed" if r["live"]["live"].startswith("CLOSED") else "open"
            parts.append(
                f"<tr><td>{cell}</td>"
                f"<td class='dim'>{html.escape(fm.get('created','—'))}</td>"
                f"<td class='dim'>{html.escape(fm.get('closed','—'))}</td>"
                f"<td class='{live_cls}'>{html.escape(r['live']['live'])}"
                f"<br><span class='dim'>{html.escape(r['live']['detail'][:90])}</span></td></tr>"
            )
        parts.append("</table>")
    parts.append("</section>")
    return "\n".join(parts)


def render(root: Path, seed_path: Path, out_path: Path) -> dict:
    seed = json.loads(seed_path.read_text(encoding="utf-8", errors="replace"))
    index = load_index(root)
    generated = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%SZ"
    )

    counts = seed.get("verdict_counts", {})
    built_rows = rows_from_pool(seed.get("already_built_close_these", []), index, root)
    stale_rows = rows_from_pool(seed.get("stale_retire_these", []), index, root)
    programs = seed.get("coherent_programs", [])
    challenges = seed.get("challenges", [])
    withdrawn = seed.get("RANKING_WITHDRAWN", "")

    still_open_built = sum(
        1 for r in built_rows if r["live"]["live"] == "still open"
    )
    closed_built = sum(1 for r in built_rows if r["live"]["live"].startswith("CLOSED"))
    unresolved_built = len(built_rows) - still_open_built - closed_built

    out_dir = str(out_path.parent)
    page = ["""<!doctype html><html><head><meta charset='utf-8'>
<title>Feature backlog — the record of truth</title>
<style>
 body{font-family:-apple-system,Helvetica,sans-serif;margin:2rem;color:#1a1a1a;}
 h1{margin-bottom:0.2rem;} .meta{color:#666;margin-bottom:1.5rem;}
 .note{color:#444;background:#f5f5f0;padding:0.5rem 0.8rem;border-left:3px solid #888;}
 table{border-collapse:collapse;width:100%;margin:0.6rem 0 1.6rem;}
 td,th{border:1px solid #ccc;padding:0.4rem 0.6rem;vertical-align:top;font-size:0.86rem;}
 th{background:#efefe8;text-align:left;}
 .closed td:nth-child(2){color:#0a7a2f;} .open td:nth-child(2){color:#a05a00;}
 .dim{color:#888;font-size:0.78rem;}
 .withdrawn{background:#fdf0f0;border-left:3px solid #b33;}
 section{margin-bottom:2rem;}
 li{margin:0.3rem 0;}
</style></head><body>"""]
    seed_link = html.escape(os.path.relpath(seed_path, out_path.parent), quote=True)
    page.append(
        f"<h1>Feature backlog — the record of truth</h1>"
        f"<p class='meta'>Rendered {generated} by "
        f"<code>tropo-render-backlog-board.py</code> from "
        f"<a href='{seed_link}'>the supplied verification seed</a> + live index state. "
        f"This board is RENDERED — rerun the tool to refresh it.</p>"
    )
    supplied_provenance = [
        (key, seed[key]) for key in ("generated", "provenance") if seed.get(key)
    ]
    if supplied_provenance:
        provenance_text = " · ".join(
            f"{key}: " + (value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
            for key, value in supplied_provenance
        )
        page.append(f"<p class='meta'>Seed provenance (supplied): {html.escape(provenance_text)}</p>")
    else:
        page.append("<p class='meta'>No seed provenance supplied.</p>")
    page.append(
        f"<p class='note'><b>Verdict counts (seed pass):</b> "
        + " · ".join(f"{html.escape(str(k))}: {v}" for k, v in counts.items())
        + f" · population: {seed.get('population', '?')}. "
        + f"<b>Live delta since the pass:</b> of {len(built_rows)} already-built rows, "
        + f"{closed_built} closed, {still_open_built} still open, {unresolved_built} unresolved.</p>"
    )
    # Overview from frontmatter: pool counts, date ranges, today's closes.
    dates_created = sorted(
        (r.get("fm") or {}).get("created") for r in built_rows + stale_rows
        if (r.get("fm") or {}).get("created")
    )
    closed_today = [r for r in built_rows if (r.get("fm") or {}).get("closed")]
    page.append(
        "<section><h2>Overview</h2>"
        f"<table><tr><th>Pool</th><th>Count</th><th>Span (created)</th></tr>"
        f"<tr><td>Already built (close these)</td><td>{len(built_rows)}</td>"
        f"<td class='dim'>{dates_created[0] if dates_created else '—'} → "
        f"{dates_created[-1] if dates_created else '—'}</td></tr>"
        f"<tr><td>Stale (retire these)</td><td>{len(stale_rows)}</td>"
        f"<td class='dim'>see pool below</td></tr>"
        + "".join(
            f"<tr><td>{html.escape(str(k))}</td><td>{v}</td><td class='dim'>counted, per-record evidence in source pass</td></tr>"
            for k, v in counts.items() if k not in ("ALREADY-BUILT", "STALE")
        )
        + "</table>"
        + (f"<p><b>Closed by the sweep:</b> {len(closed_today)} of {len(built_rows)} "
           f"already-built records carry a close date. "
           + (", ".join(
               f"<a href='{html.escape(os.path.relpath(str(root / (r.get('fm') or {}).get('path','.')), out_dir))}'>{r.get('uid')}</a> ({(r.get('fm') or {}).get('closed')})"
               for r in closed_today[:3])) + "…</p>" if closed_today else "")
        + "</section>"
    )
    if withdrawn:
        page.append(
            f"<p class='withdrawn'><b>RANKING WITHDRAWN:</b> {html.escape(withdrawn)} "
            f"Carried verbatim by instruction: the per-record verdicts stand; the "
            f"ordering does not ship.</p>"
        )
    page.append(
        section(
            f"Already built — close these ({len(built_rows)})",
            "The expensive question ('has this already been built?') was answered by "
            "the pass with per-record evidence; live closure state is derived at "
            "render time from the index.",
            built_rows,
            out_dir,
            root,
        )
    )
    page.append(
        section(
            f"Stale — retire these ({len(stale_rows)})",
            "Superseded or moot per the pass; recycle, never delete.",
            stale_rows,
            out_dir,
            root,
        )
    )
    page.append(
        "<section><h2>Coherent programs</h2><ul>"
        + "".join(f"<li>{html.escape(str(p)[:400])}</li>" for p in programs)
        + "</ul></section>"
    )
    page.append(
        "<section><h2>Adversarial reviews of the pass</h2><ul>"
        + "".join(
            f"<li>{html.escape(json.dumps(c)[:500])}</li>" for c in challenges
        )
        + "</ul></section>"
    )
    page.append(
        "<section><h2>What this render does not carry</h2>"
        "<ul>"
        "<li>Verdict categories supplied only as counts have no per-record rows "
        "in this render; consult the source pass for their evidence.</li>"
        "<li>New records created after the pass are not discovered by this render; "
        "the population definition belongs to the next pass.</li>"
        "<li>Live state reads the machine-local index; state assertions read source "
        "frontmatter (studio doctrine) — rows here are FINDs, not ASSERTs.</li>"
        "</ul></section>"
    )
    if seed.get("backlog_health"):
        page.append(
            "<section><h2>Backlog health (the pass's own reading)</h2>"
            f"<p>{html.escape(str(seed['backlog_health']))}</p></section>"
        )
    page.append("</body></html>")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(page), encoding="utf-8")
    return {
        "out": str(out_path),
        "built_rows": len(built_rows),
        "stale_rows": len(stale_rows),
        "built_still_open": still_open_built,
        "built_closed_since_pass": closed_built,
    }


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Render the feature-backlog record-of-truth board from a verified "
            "seed pass + live index state. Never hand-maintained."
        )
    )
    parser.add_argument("--seed", required=True, help="verification-pass JSON (required)")
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--studio", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = studio_root(args.studio)
    seed_path = root / args.seed
    if not seed_path.is_file():
        raise SystemExit(f"REFUSED: seed dataset not found: {seed_path}")
    result = render(root, seed_path, root / args.out)
    print(json.dumps(result, indent=2) if args.json else json.dumps(result))
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
