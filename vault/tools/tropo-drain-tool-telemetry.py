#!/usr/bin/env python3
"""
---
uid: f0150dcfd69b
name: tropo-drain-tool-telemetry
title: "Tool usage report (tropo-drain-tool-telemetry.py report): which tools were called, how they ended, by whom (tool-call log and telemetry)"
type: tool
status: active
owner: argus
domain: "Tool usage report: which Studio tools were called, how each call ended, by whom and on which machines; also seals local telemetry shards."
trigger_description: "Reach for this to see tool usage. `python3 vault/tools/tropo-drain-tool-telemetry.py report` reads the tool-call log under .tropo-studio/tool-log/ and prints which tools were called in a window (default the last 7 days), how each call ended, by whom and on which machines, and says out loud what it could not attribute. Add --json for the machine record, or --since/--until for a window. `coverage` checks that every top-level tool records its calls. The remaining flags seal, retain and recover the local telemetry shards."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-drain-tool-telemetry.py report [--json] [--since YYYY-MM-DD] [--until YYYY-MM-DD]"
script_path: vault/tools/tropo-drain-tool-telemetry.py
input:
  type: object
  properties:
    subcommand: {type: string, enum: [report, coverage], description: "report: tool usage from the tool-call log; coverage: which top-level tools record their calls"}
    json: {type: boolean, description: "print the machine-readable record"}
    since: {type: string, description: "UTC start, YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ (default 7 days ago)"}
    until: {type: string, description: "UTC end, same forms (default now)"}
output:
  type: object
  properties:
    status: {type: string, enum: [reported, error]}
    exit_code: {type: integer, description: "0 reported; coverage exits 1 when any top-level script is unwrapped"}
governance_category: read
spawnable_by:
  - all-executives
  - all-companions
created: 2026-09-26
created_by: argus-a196
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
extraction_scope: ship
schema_version: 2
---

tropo-drain-tool-telemetry — sealed local shards for tool telemetry (3f38521a AC7).

The durability lane for black-box recorder records. This tool NEVER touches
canonical events: telemetry shards live under the gitignored
``.tropo-studio/telemetry/`` tree, partitioned by segment, sealed with
content-hash manifests, and rotated only after every registered consumer
has checkpointed them. Active shards are never pruned; the canonical event
plane is never edited; crash recovery preserves the valid prefix of a torn
active shard.

Two gestures on purpose (the extractor's pattern): observed tools enqueue
in memory through ``lib/tool_telemetry.py`` and keep moving; sealing,
retention, and recovery happen here, off the observed thread. The pilot
choke points hand their drained records to this module at safe boundaries.

Two read-only subcommands answer questions about the TOOL-CALL LOG (dev-spec
f0159d2e3913), a separate append-only lane under ``.tropo-studio/tool-log/``:
``coverage`` (is every top-level script's main guard wrapped?) and ``report``
(which tools were called, how they ended, by whom, on which machines, in a
window). Neither reads or writes the typed store above.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import sys
from pathlib import Path

_STUDIO_DEFAULT = Path(__file__).resolve().parents[2]
TELEMETRY_REL = Path(".tropo-studio") / "telemetry"
CANONICAL_EVENTS_REL = Path("vault") / "events"
DEFAULT_MAX_SEALED_BYTES = 64 * 1024 * 1024

EVENT_TYPE = "tropo.tool.telemetry.recorded"


class ShardIntegrityError(RuntimeError):
    """A sealed shard no longer matches its hash-bound manifest."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def _envelope(record: dict) -> dict:
    """CloudEvents-compatible envelope; the record itself rides in `data`."""
    return {
        "specversion": "1.0",
        "type": EVENT_TYPE,
        "source": f"/tools/{record['tool_uid']}",
        "id": f"{record['invocation_uid']}:{record['outcome']}:{record['attempt']}",
        "time": record["event_time_utc"],
        "data": record,
    }


class TelemetryDrainer:
    """Disk state machine for the telemetry lane.

    Layout (all gitignored):
      .tropo-studio/telemetry/active/active.<segment>.jsonl   — mutable
      .tropo-studio/telemetry/shards/<name>.jsonl             — sealed
      .tropo-studio/telemetry/shards/<name>.manifest.json     — hash-bound
      .tropo-studio/telemetry/checkpoints/<consumer>.json     — vectors
    """

    def __init__(self, studio_root: Path, *,
                 max_sealed_bytes: int = DEFAULT_MAX_SEALED_BYTES) -> None:
        self.studio_root = Path(studio_root)
        # TROPO_TELEMETRY_ROOT is the stand-in directory that receives every
        # telemetry write in a test (E4); the typed store writes directly into it.
        _override = os.environ.get("TROPO_TELEMETRY_ROOT")
        self.base = Path(_override) if _override else self.studio_root / TELEMETRY_REL
        self.active_dir = self.base / "active"
        self.shards_dir = self.base / "shards"
        self.checkpoints_dir = self.base / "checkpoints"
        self.max_sealed_bytes = max_sealed_bytes

    # -- ingest -----------------------------------------------------------

    def ingest(self, records: list[dict]) -> int:
        """Append drained records to per-segment active shards."""
        if not records:
            return 0
        self.active_dir.mkdir(parents=True, exist_ok=True)
        written = 0
        by_segment: dict[str, list[dict]] = {}
        for record in records:
            by_segment.setdefault(record["segment"], []).append(record)
        for segment, group in sorted(by_segment.items()):
            active = self.active_dir / f"active.{segment}.jsonl"
            with active.open("a", encoding="utf-8") as handle:
                for record in group:
                    handle.write(json.dumps(_envelope(record)) + "\n")
                    written += 1
        return written

    # -- sealing ----------------------------------------------------------

    def seal_all(self) -> list[dict]:
        """Seal every non-empty active shard under a content-hash manifest."""
        if not self.active_dir.is_dir():
            return []
        self.shards_dir.mkdir(parents=True, exist_ok=True)
        manifests: list[dict] = []
        for active in sorted(self.active_dir.glob("active.*.jsonl")):
            raw = active.read_bytes()
            if not raw.strip():
                active.unlink()
                continue
            segment = active.stem.split(".", 1)[1]
            digest = sha256_hex(raw)
            shard_name = f"telemetry-{segment}-{digest[:12]}.jsonl"
            shard_path = self.shards_dir / shard_name
            shard_path.write_bytes(raw)
            manifest = {
                "shard": shard_name,
                "segment": segment,
                "record_count": len(raw.decode("utf-8").strip().splitlines()),
                "bytes": len(raw),
                "sha256": digest,
                "sealed_utc": _now_utc(),
                "event_type": EVENT_TYPE,
            }
            (self.shards_dir / f"{shard_name}.manifest.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            manifests.append(manifest)
            active.unlink()  # rotation: the sealed copy replaces the active one
        return manifests

    def verify_sealed(self, manifest: dict) -> None:
        shard_path = self.shards_dir / manifest["shard"]
        digest = sha256_hex(shard_path.read_bytes())
        if digest != manifest["sha256"]:
            raise ShardIntegrityError(
                f"{manifest['shard']} content hash {digest} != manifest "
                f"{manifest['sha256']}: sealed shards are immutable")

    # -- consumers + retention --------------------------------------------

    def register_consumer(self, name: str) -> None:
        self.checkpoints_dir.mkdir(parents=True, exist_ok=True)
        path = self.checkpoints_dir / f"{name}.json"
        if not path.exists():
            path.write_text(json.dumps({"shards": []}) + "\n",
                            encoding="utf-8")

    def _consumers(self) -> dict[str, set[str]]:
        consumers: dict[str, set[str]] = {}
        if not self.checkpoints_dir.is_dir():
            return consumers
        for path in sorted(self.checkpoints_dir.glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            consumers[path.stem] = set(payload.get("shards") or [])
        return consumers

    def checkpoint_consumer(self, name: str, shard_hashes: list[str]) -> None:
        """Record a consumer's sealed-shard coverage. ['*'] = all current."""
        hashes = set(shard_hashes)
        if "*" in hashes:
            hashes.discard("*")
            hashes.update(
                json.loads(m.read_text(encoding="utf-8"))["sha256"]
                for m in self._manifests()
            )
        self.checkpoints_dir.mkdir(parents=True, exist_ok=True)
        (self.checkpoints_dir / f"{name}.json").write_text(
            json.dumps({"shards": sorted(hashes)}) + "\n", encoding="utf-8")

    def _manifests(self) -> list[Path]:
        if not self.shards_dir.is_dir():
            return []
        return sorted(self.shards_dir.glob("*.manifest.json"))

    def apply_retention(self) -> list[str]:
        """Rotate sealed shards that EVERY registered consumer checkpointed.

        Never touches active shards; never edits canonical events. Bounds
        total sealed bytes by rotating oldest-first within the eligible set.
        """
        consumers = self._consumers()
        removed: list[str] = []
        candidates: list[tuple[str, int, Path, Path]] = []
        for manifest_path in self._manifests():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            shard_path = self.shards_dir / manifest["shard"]
            if not shard_path.is_file():
                manifest_path.unlink()  # orphan manifest from an interrupted rotation
                continue
            if not consumers or not all(
                    manifest["sha256"] in covered for covered in consumers.values()
            ):
                # No registered consumers, or one has not checkpointed: the
                # shard is unmined evidence and stays. Rotation requires
                # positive coverage from every registered consumer — an empty
                # consumer set is not "all clear", it is "nobody has read
                # this yet".
                continue
            candidates.append(
                (manifest["shard"], manifest["bytes"], shard_path, manifest_path))
        total = sum(size for _, size, _, _ in candidates)
        for shard_name, size, shard_path, manifest_path in sorted(candidates):
            shard_path.unlink()
            manifest_path.unlink()
            removed.append(shard_name)
            total -= size
            if total <= self.max_sealed_bytes:
                break
        return removed



    # -- viewer-safe query composition (AC4) -------------------------------

    def read_records(self, *, viewer_segments: list[str]) -> dict:
        """Snapshot-safe read of SEALED telemetry through a viewer filter.

        Safety properties, each load-bearing:
          - only sealed shards with verifiable manifests are read (mining
            never observes a mutable active shard);
          - the segment filter applies BEFORE anything is counted, ordered,
            or returned — a viewer sees no existence/count/timing signal of
            segments outside its own;
          - the projection carries no global sequence and no cross-segment
            ordering: records arrive in per-shard file order, unsequenced;
          - an unknown-segment shard answers no query, under any filter,
            including one that names it.
        """
        order = ["public", "argo-reference", "argo-private"]
        allowed = {s for s in viewer_segments if s in order}
        records: list[dict] = []
        shards_read = 0
        windows: list[str] = []
        if not self.shards_dir.is_dir():
            return {"records": records,
                    "coverage": {"shards_read": 0, "windows": windows}}
        for manifest_path in sorted(self.shards_dir.glob("*.manifest.json")):
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            segment = manifest.get("segment")
            # Unknown segments and segments outside the viewer's allowlist
            # are excluded by the SAME derivation in `allowed` — one guard,
            # not two (a redundant twin survived its own mutation probe).
            if segment not in allowed:
                continue  # filtered BEFORE counting: no side channel
            shard_path = self.shards_dir / manifest["shard"]
            if not shard_path.is_file():
                continue
            raw = shard_path.read_bytes()
            if sha256_hex(raw) != manifest["sha256"]:
                continue  # integrity failure: skip, never serve
            shards_read += 1
            if manifest.get("sealed_utc"):
                windows.append(manifest["sealed_utc"][:10])
            for line in raw.decode("utf-8").strip().splitlines():
                envelope = json.loads(line)
                records.append({
                    "type": envelope.get("type"),
                    "source": envelope.get("source"),
                    "time": envelope.get("time"),
                    "data": envelope.get("data"),
                    "durability": "telemetry-local",
                })
        return {"records": records,
                "coverage": {"shards_read": shards_read, "windows": windows}}

    # -- crash recovery -----------------------------------------------------

    def recover(self) -> int:
        """Truncate torn trailing writes on active shards; drop orphan
        manifests whose shard never landed. Returns torn lines dropped."""
        dropped = 0
        if self.active_dir.is_dir():
            for active in sorted(self.active_dir.glob("*.jsonl")):
                text = active.read_text(encoding="utf-8")
                lines = text.split("\n")
                # A clean shard ends with a newline; anything after the last
                # parseable line is a torn write.
                good_end = 0
                for index, line in enumerate(lines):
                    if not line:
                        if index == len(lines) - 1:
                            good_end = index
                        continue
                    try:
                        json.loads(line)
                        good_end = index + 1
                    except json.JSONDecodeError:
                        break
                prefix = "\n".join(lines[:good_end])
                if prefix and not prefix.endswith("\n"):
                    prefix += "\n"
                if prefix != text:
                    before = len([l for l in text.strip().splitlines() if l])
                    after = len([l for l in prefix.strip().splitlines() if l])
                    dropped += before - after
                    active.write_text(prefix, encoding="utf-8")
        if self.shards_dir.is_dir():
            for manifest_path in self._manifests():
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if not (self.shards_dir / manifest["shard"]).is_file():
                    manifest_path.unlink()
        return dropped


def read_records(studio_root: Path, *, viewer_segments: list[str]) -> dict:
    """Viewer-safe sealed-shard read for the query surface (AC4)."""
    return TelemetryDrainer(Path(studio_root)).read_records(
        viewer_segments=viewer_segments)


# -- coverage and report over the tool-call log (dev-spec f0159d2e3913) ---------
#
# coverage: is every top-level script's __main__ guard wrapped in lib/tool_run?
#   It reads the SAME live classifier the codemod uses (lib/guard_codemod), so the
#   two can never disagree about what "wrapped" means.
# report: the union of every machine's shards in this tree, deduped on call id, with
#   the agent joined at read time from session lines on (harness, session id). It
#   never reads lineage, resident markers or the machine-local binding journal.

#: What the log cannot see, named so a tool absent from a report is never read as
#: unused without these caveats in the same output.
UNSUPPORTED_SURFACES = [
    {"surface": "in-process calls",
     "detail": "library imports and direct function calls never pass a __main__ guard"},
    {"surface": "guardless modules",
     "detail": "the named exceptions have no __main__ guard and write nothing"},
    {"surface": "codex agent identity",
     "detail": "no Codex binding writer exists; Codex calls read agent unknown, harness codex"},
    {"surface": "unsynced machines",
     "detail": "a machine's lines appear only after tropo-commit.py or the retirement close "
               "carries them and this tree pulls; an absent machine may simply not have synced"},
    {"surface": "inherited sessions",
     "detail": "sub-agents and workflow agents inherit their session's variables, so their "
               "calls are attributed to that session's agent"},
]


def _lib(name: str):
    tools = str(Path(__file__).resolve().parent)
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import importlib
    return importlib.import_module(f"lib.{name}")


def coverage(studio_root: Path) -> dict:
    """Static main-guard coverage of every top-level script under ``studio_root``.

    Accounts for every script as wrapped, a named exception, or UNWRAPPED (named, with
    the reason). When the committed guard manifest is present, any script whose live
    status differs from it is drift, also named. The manifest is the frozen v1.101
    migration record (f015b667013a): a WRAPPED script it does not list was born after
    it and is listed as ``born_wrapped``, never drift; nothing registers it.
    """
    gc = _lib("guard_codemod")
    root = Path(studio_root).resolve()
    rows = gc.live_census(root)
    wrapped = [r["path"] for r in rows if r["status"] == "wrapped"]
    named = [r["path"] for r in rows if r["status"] == "named-exception"]
    unwrapped = []
    for r in rows:
        if r["status"] in ("wrapped", "named-exception"):
            continue
        reason = r.get("detail") or (
            "no __main__ guard and not a named exception" if r.get("live_dialect") == gc.NOGUARD
            else f"guard is {r.get('live_dialect')} with no tool_run call")
        unwrapped.append({"path": r["path"], "reason": reason})
    # A wrapped guard that cannot run without lib/ beside it (Argus A195 ruling 6).
    non_degrading = [r["path"] for r in rows if r["status"] == "wrapped" and not r.get("degrades")]
    missing_named = sorted(n for n in gc.NAMED_EXCEPTIONS
                           if not any(r["name"] == n and r["status"] == "named-exception" for r in rows))
    manifest_path = root / gc.MANIFEST_REL
    manifest = {"path": gc.MANIFEST_REL.as_posix(), "present": manifest_path.is_file(), "drift": [],
                "born_wrapped": []}
    if manifest["present"]:
        try:
            declared = {s["path"]: s["status"] for s in
                        json.loads(manifest_path.read_text(encoding="utf-8"))["scripts"]}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            declared = None
            manifest["drift"].append({"path": manifest["path"], "declared": "unreadable",
                                      "live": f"{type(exc).__name__}"})
        if declared is not None:
            live = {r["path"]: r["status"] for r in rows}
            for path in sorted(set(declared) | set(live)):
                if path not in declared and live[path] == "wrapped":
                    manifest["born_wrapped"].append(path)
                elif declared.get(path) != live.get(path):
                    manifest["drift"].append({"path": path, "declared": declared.get(path),
                                              "live": live.get(path)})
    return {
        "schema": "tropo-tool-coverage/1",
        "population": gc.POPULATION_GLOB,
        "total": len(rows),
        "wrapped": len(wrapped),
        "named_exceptions": named,
        "unwrapped": unwrapped,
        "missing_named_exceptions": missing_named,
        "non_degrading": non_degrading,
        "accounted": len(wrapped) + len(named) + len(unwrapped) == len(rows),
        "manifest": manifest,
        "covered": not unwrapped and not missing_named and not manifest["drift"] and not non_degrading,
        "unsupported_surfaces": UNSUPPORTED_SURFACES,
        "scripts": [{"path": r["path"], "status": r["status"],
                     "wrapped_kind": r.get("wrapped_kind")} for r in rows],
    }


def _percentile(values: list, pct: int):
    """Nearest-rank percentile (integer pct, so no float rounding); None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-pct * len(ordered) // 100))     # ceil(pct * n / 100)
    return ordered[min(rank, len(ordered)) - 1]


_STAMP = "%Y-%m-%dT%H:%M:%SZ"


def _window(since, until) -> tuple:
    """UTC bounds as line-comparable stamps. A bare date means that whole day;
    the default is the last 7 days."""
    def stamp(value, end):
        if len(value) == 10:
            value += "T23:59:59Z" if end else "T00:00:00Z"
        _dt.datetime.strptime(value, _STAMP)        # refuses anything else
        return value
    now = _dt.datetime.now(_dt.timezone.utc)
    until = stamp(until, True) if until else now.strftime(_STAMP)
    since = stamp(since, False) if since else (now - _dt.timedelta(days=7)).strftime(_STAMP)
    return since, until


def _tool_uid(tools_dir: Path, name: str, gp):
    """The script's declared governed uid (frontmatter `uid:`, else a uid-named file), or None."""
    import re
    try:
        head = (tools_dir / name).read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return None
    found = re.search(r"^uid:\s*['\"]?([0-9a-f]+)['\"]?\s*$", head, re.M)
    for candidate in ((found.group(1),) if found else ()) + (Path(name).stem,):
        if gp.is_governed_uid_shape(candidate):
            return candidate
    return None


def _count(calls: list, key: str) -> dict:
    out: dict = {}
    for call in calls:
        out[call[key]] = out.get(call[key], 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def _tally(calls: list) -> dict:
    ms = [c["ms"] for c in calls if c["ms"] is not None]
    # `reasons` counts only the calls whose end line names one (tool_run.set_reason; the first
    # user is a refused full index rebuild, f015c532bd56 item 4): a call with none is not "none".
    return {"count": len(calls), "outcomes": _count(calls, "outcome"),
            "reasons": _count([c for c in calls if c.get("reason")], "reason"),
            "origins": _count(calls, "origin"), "agents": _count(calls, "agent"),
            "harnesses": _count(calls, "harness"),
            "duration_ms": {"p50": _percentile(ms, 50), "p95": _percentile(ms, 95)}}


def report(studio_root: Path, *, expect_hosts=(), since=None, until=None) -> dict:
    """Tool calls in the window, from every machine's shards in this tree. Read-only."""
    tl, gc, gp = _lib("tool_log"), _lib("guard_codemod"), _lib("governed_path")
    root = Path(studio_root).resolve()
    since, until = _window(since, until)
    log = tl.read_log(tl.log_root(root))
    # Calls are counted from the begin lines tool_log.read_log returns, which it has
    # already deduped on call id: counting them again through a dict here would hide
    # a broken dedupe instead of counting on it (T11).
    begins, ends, bindings, seen = [], {}, {}, {}
    for line in log["lines"]:
        row, machine = line["row"], line["machine"]
        if since <= row["at"] <= until:
            span = seen.setdefault(machine, [row["at"], row["at"]])
            span[0], span[1] = min(span[0], row["at"]), max(span[1], row["at"])
        if row["k"] == "begin":
            begins.append(line)
        elif row["k"] == "end":
            ends[row["i"]] = row
        elif row["sess"]:
            bindings.setdefault((row["harness"], row["sess"]), set()).add(
                (row["agent"], row["generation"]))
    calls = []
    for line in begins:
        row = line["row"]
        call_id = row["i"]
        if not since <= row["at"] <= until:
            continue
        end = ends.get(call_id)
        found = bindings.get((row["harness"], row["sess"])) if row["sess"] else None
        calls.append({
            "i": call_id, "tool": row["tool"], "machine": line["machine"], "at": row["at"],
            "outcome": end["out"] if end else (
                "open-at-last-sync" if call_id in log["last_ids"] else "no-end-observed"),
            "origin": row["origin"], "harness": row["harness"], "sess": row["sess"],
            "agent": ("unknown" if not found else "ambiguous" if len(found) > 1
                      else " ".join(next(iter(found)))),
            "ms": end["ms"] if end else None,
            "reason": end.get("reason") if end else None,
            "bindings": sorted(" ".join(b) for b in found or ())})
    by_tool: dict = {}
    for call in calls:
        by_tool.setdefault(call["tool"], []).append(call)
    tools = {}
    for name in sorted(by_tool, key=lambda n: (-len(by_tool[n]), n)):
        tools[name] = {**_tally(by_tool[name]), "tool_uid": _tool_uid(root / "vault" / "tools", name, gp)}
    machines = {}
    for machine in sorted({c["machine"] for c in calls}):
        mine = [c for c in calls if c["machine"] == machine]
        machines[machine] = {"calls": len(mine), "agents": _count(mine, "agent"),
                             "tools": _count(mine, "tool")}
    groups: dict = {}
    for call in calls:
        if call["agent"] in ("unknown", "ambiguous"):
            key = (call["agent"], call["harness"], call["sess"])
            groups.setdefault(key, {"harness": call["harness"], "sess": call["sess"],
                                    "bindings": call["bindings"], "calls": 0})["calls"] += 1
    expected = sorted(set(expect_hosts))
    given = bool(expected)
    return {
        "schema": "tropo-tool-log-report/1",
        "root": str(tl.log_root(root)),
        "window": {"since": since, "until": until},
        "calls": len(calls),
        **{k: v for k, v in _tally(calls).items() if k != "count"},
        "tools": tools,
        "never_invoked": sorted(r["name"] for r in gc.live_census(root)
                                if r["status"] == "wrapped" and r["name"] not in tools),
        "no_end_observed": [{k: c[k] for k in ("tool", "i", "machine", "at")}
                            for c in calls if c["outcome"] == "no-end-observed"],
        "open_at_last_sync": [{k: c[k] for k in ("tool", "i", "machine", "at")}
                              for c in calls if c["outcome"] == "open-at-last-sync"],
        "attribution": {
            "unknown": [v for (a, _h, _s), v in sorted(groups.items(), key=str) if a == "unknown"],
            "ambiguous": [v for (a, _h, _s), v in sorted(groups.items(), key=str) if a == "ambiguous"],
            "rule": "joined at read time on (harness, session id) from session lines in any shard",
        },
        "machines": machines,
        "sources": {
            "population_given": given,
            "observed": {m: {"first": s[0], "last": s[1]} for m, s in sorted(seen.items())},
            "expected": ({m: ({"first": seen[m][0], "last": seen[m][1]} if m in seen else None)
                          for m in expected} if given else None),
            "expected_but_unobserved": [m for m in expected if m not in seen] if given else None,
            "observed_not_expected": sorted(m for m in seen if m not in expected) if given else None,
            "note": ("coverage is stated against the expected machines passed with --expect-host"
                     if given else "no source population was given (--expect-host); machines are "
                     "listed as observed only and no coverage is claimed"),
        },
        "lines": log["stats"],
        "unsupported_surfaces": UNSUPPORTED_SURFACES,
    }


def _print_coverage(result: dict) -> None:
    names = ", ".join(Path(p).name for p in result["named_exceptions"]) or "none"
    print(f"coverage: {result['wrapped']}/{result['total']} top-level scripts wrapped; "
          f"{len(result['named_exceptions'])} named exceptions ({names}); "
          f"{len(result['unwrapped'])} unwrapped")
    manifest = result["manifest"]
    print(f"manifest {manifest['path']}: " + (
        "absent" if not manifest["present"] else
        ("current" if not manifest["drift"] else f"{len(manifest['drift'])} drifted"))
        + (f"; {len(manifest['born_wrapped'])} born after it, wrapped" if manifest.get("born_wrapped") else ""))
    for path in manifest.get("born_wrapped", []):
        print(f"BORN {path}: wrapped at birth; not in the v1.101 record, which stays frozen")
    for row in result["unwrapped"]:
        print(f"UNWRAPPED {row['path']}: {row['reason']}")
    for name in result["missing_named_exceptions"]:
        print(f"MISSING named exception {name}")
    for path in result["non_degrading"]:
        print(f"NON-DEGRADING {path}: fails without lib/ beside it")
    for row in manifest["drift"]:
        print(f"DRIFT {row['path']}: manifest {row['declared']}, live {row['live']}")


def _fmt(counts: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in counts.items()) or "-"


def _print_report(r: dict) -> None:
    w, d, lines = r["window"], r["duration_ms"], r["lines"]
    print(f"tool-call log  {r['root']}  window {w['since']} .. {w['until']}")
    print(f"calls: {r['calls']}; outcomes: {_fmt(r['outcomes'])}; p50 {d['p50']} ms, p95 {d['p95']} ms")
    if r["reasons"]:
        print(f"reasons the tools named: {_fmt(r['reasons'])}")
    print(f"origins: {_fmt(r['origins'])}; harnesses: {_fmt(r['harnesses'])}")
    print(f"agents: {_fmt(r['agents'])}")
    print(f"lines: {lines['lines']} in {lines['shards']} shard(s); {lines['duplicates']} duplicate(s), "
          f"{lines['partial_tail']} partial tail(s), {lines['unreadable']} unreadable")
    print("\ntools, by calls:")
    for name, t in r["tools"].items():
        td = t["duration_ms"]
        print(f"  {name:44s} {t['count']:>5}  {_fmt(t['outcomes'])}; agents: {_fmt(t['agents'])}; "
              f"p50 {td['p50']} ms, p95 {td['p95']} ms"
              + (f"; reasons: {_fmt(t['reasons'])}" if t["reasons"] else ""))
    print(f"\nnever invoked in the window: {len(r['never_invoked'])} wrapped tool(s)")
    for name in r["never_invoked"]:
        print(f"  {name}")
    for label in ("unknown", "ambiguous"):
        for g in r["attribution"][label]:
            print(f"attribution {label}: harness {g['harness']} session {g['sess']}: {g['calls']} call(s)")
    s = r["sources"]
    for m, span in s["observed"].items():
        print(f"machine {m}: first {span['first']}, last {span['last']}")
    if s["population_given"]:
        print("expected but unobserved: " + (", ".join(s["expected_but_unobserved"]) or "none"))
        print("observed but not expected: " + (", ".join(s["observed_not_expected"]) or "none"))
    print(s["note"])
    print("unsupported surfaces:")
    for surface in r["unsupported_surfaces"]:
        print(f"  - {surface['surface']}: {surface['detail']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Seal, verify, and retain local tool-telemetry shards; "
                    "report tool-guard coverage and tool-call log usage.")
    parser.add_argument("--studio-root", default=str(_STUDIO_DEFAULT))
    parser.add_argument("--recover", action="store_true",
                        help="repair torn active shards and orphan manifests")
    parser.add_argument("--seal", action="store_true",
                        help="seal all active shards under hash manifests")
    parser.add_argument("--checkpoint", metavar="CONSUMER",
                        help="checkpoint CONSUMER against every sealed shard")
    parser.add_argument("--retention", action="store_true",
                        help="rotate fully-checkpointed sealed shards")
    # Subcommands are OPTIONAL, so every flags-only invocation parses exactly as before.
    sub = parser.add_subparsers(dest="command", metavar="{coverage,report}")
    cov = sub.add_parser("coverage", help="main-guard coverage of every top-level script "
                                          "(exit 1 if any is unwrapped)")
    cov.add_argument("--json", action="store_true", help="machine-readable record")
    cov.add_argument("--studio-root", default=argparse.SUPPRESS)
    rep = sub.add_parser("report", help="tool calls from the tool-call log, all machines")
    rep.add_argument("--json", action="store_true", help="machine-readable record")
    rep.add_argument("--studio-root", default=argparse.SUPPRESS)
    rep.add_argument("--since", help="UTC start, YYYY-MM-DD or YYYY-MM-DDTHH:MM:SSZ (default: 7 days ago)")
    rep.add_argument("--until", help="UTC end, same forms (default: now)")
    rep.add_argument("--expect-host", action="append", default=[], metavar="MACHINE",
                     help="a machine id expected to have lines; listed as expected but "
                          "unobserved when it has none in the window")
    args = parser.parse_args(argv)
    if args.command == "coverage":
        result = coverage(Path(args.studio_root))
        print(json.dumps(result, indent=1)) if args.json else _print_coverage(result)
        return 0 if result["covered"] else 1
    if args.command == "report":
        try:
            result = report(Path(args.studio_root), expect_hosts=args.expect_host,
                            since=args.since, until=args.until)
        except ValueError as exc:
            parser.error(f"--since/--until: {exc}")
        print(json.dumps(result, indent=1)) if args.json else _print_report(result)
        return 0

    drainer = TelemetryDrainer(Path(args.studio_root))
    if args.recover:
        print(f"recovery: dropped {drainer.recover()} torn line(s)")
    if args.seal:
        for manifest in drainer.seal_all():
            print(f"sealed {manifest['shard']} "
                  f"({manifest['record_count']} records, {manifest['bytes']} B)")
    if args.checkpoint:
        drainer.checkpoint_consumer(args.checkpoint, ["*"])
        print(f"checkpointed {args.checkpoint} against all sealed shards")
    if args.retention:
        removed = drainer.apply_retention()
        print(f"retention rotated {len(removed)} shard(s)"
              + (f": {', '.join(removed)}" if removed else ""))
    if not (args.recover or args.seal or args.checkpoint or args.retention):
        parser.print_help()
        return 1
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
