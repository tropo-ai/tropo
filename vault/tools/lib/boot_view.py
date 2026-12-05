"""lib/boot_view.py: the boot view, one file a booting agent reads instead of six
(f01592f200c8, Agent Lifecycle v4 slice 1, step 3).

The view says, in order: Identity (Charter, Soul and Boot-Extension, verbatim and
once), the predecessor's Letter (verbatim), Next work (the working position, assigned
and owned work, unanswered requests), Operations this boot (the birth, each journaled
operation's final outcome), Memory (the agent surface, and the studio index at its
current tier), the Toolbelt, what was Omitted and where it lives, and the Sources read.

A PROJECTION, NEVER A SECOND CAPTURE. Next work comes from the packet the boot already
built, through `bounded_boot_view`, with the same caps and the same stated cuts; the
other sections read their named files. It RECORDS NOTHING: no run journal, lineage,
list, event or record write (identity comes through boot_identity.identity_texts, the
non-recording path). The caller writes the view file and the delivery record.

NOTHING LEAVES SILENTLY. Every withheld part is in Omitted (path, bytes, reason, how to
read it), computed here, never a hand list. Every file read is in Sources (path, sha256
prefix, bytes, and one of found, found-empty, absent, unreadable). A section whose
source is missing or unreadable degrades ALONE and names the path to read instead.

IT FITS THE READER WITHOUT LOSING A BYTE. Parts are at most PART_MAX_LINES lines and
PART_MAX_BYTES bytes, split at section boundaries; a section larger than a part is
chunked at line boundaries inside itself (every byte kept, listed in
continued_sections); a single line longer than a part cannot be placed, so its section
degrades to a pointer (the file and the line in that file, and the bytes) and the rest
stay complete; the dropped section is listed in Omitted. Nothing is cut.

VERBATIM MEANS BYTE FOR BYTE. A line is what ends at "\\n", and only there: text is
never split with str.splitlines(), which also breaks at \\r, \\x0b, \\x0c, \\x1c-\\x1e,
\\x85, U+2028 and U+2029, so rejoining with "\\n" would rewrite those bytes (a CRLF file
would lose every \\r). Trailing newlines are kept as they are; a verbatim text that lacks
a final newline gets exactly one added, so the view's next line starts on its own. Each
verbatim text is therefore a substring of the view's text. Part ranges count "\\n" lines.

Deterministic: no build time, no request id. Two builds over the same sources are
byte-identical; the delivery record carries the build's time and digest.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = "tropo-boot-view/1"
PART_MAX_LINES = 1800
PART_MAX_BYTES = 72000
SECTIONS = ("Identity", "Letter", "Next work", "Operations", "Memory", "Toolbelt", "Omitted", "Sources")
REQUIRED = ("Identity", "Letter", "Next work", "Operations", "Memory", "Toolbelt")
TOOLBELT = ".tropo/toolbelt.md"
#: What a boot read before this slice. A stub view (the builder failed) names it, so an
#: agent with no view still knows exactly what to read.
PRE_SLICE_READS = (
    ".tropo/boot-fast-path.md",
    "vault/agents/{agent_uid}.md",
    ".tropo/boot-digest.md",
    ".tropo/orientation.md",
    "docs/tropo-studio-map.md",
    "agents/{slug}/.tropo-capsule/memory/agent-memory.md",
    ".tropo-studio/memory/memory-current.md",
    "00-crew-brief.md",
    "agents/{slug}/transfers/<predecessor-generation>.md",
)


def view_path(root: Path, agent: str) -> Path:
    return Path(root) / "agents" / agent / ".tropo-capsule" / "boot-view.md"


@dataclass
class Section:
    name: str
    outcome: str                  # one line: its source and outcome
    body: str = ""                # verbatim content
    degraded: bool = False
    fallback: str = ""            # what to read when degraded
    source: str = ""              # the file the body is verbatim from, when it is one file
    #: (Studio-relative path, label, the verbatim text placed from it), in order: where the
    #: long-line pointer finds the file and line, and what Omitted lists if the section is dropped.
    pieces: List[Tuple[str, str, str]] = field(default_factory=list)
    read: str = ""                # for a section built rather than copied: how to read it at its source


@dataclass
class View:
    text: str
    status: str
    degraded_sections: List[str]
    parts: List[List[int]]
    continued_sections: List[str]
    sources: Dict[str, Dict[str, Any]]      # Studio-relative path -> {status, sha256, bytes}
    omitted: List[Dict[str, Any]]


class _Reader:
    """Reads Studio files and remembers each one for the Sources table."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.sources: Dict[str, Dict[str, Any]] = {}
        self.texts: Dict[str, str] = {}     # each readable file's text, for the long-line pointer

    def read(self, rel: str) -> Tuple[str, Optional[str]]:
        path = self.root / rel
        if not path.exists():
            self.sources[rel] = dict(status="absent", sha256=None, bytes=0)
            return "absent", None
        try:
            raw = path.read_bytes()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            self.sources[rel] = dict(status="unreadable", sha256=None, bytes=0, reason=str(error)[:200])
            return "unreadable", None
        status = "found" if text.strip() else "found-empty"
        self.sources[rel] = dict(status=status, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
        self.texts[rel] = text
        return status, text


def _rel(root: Path, path) -> str:
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return str(path)


def _lines(text: str) -> List[str]:
    """`text`'s lines, split at "\\n" ONLY (never str.splitlines(): see the module docstring).
    A final "\\n" ends the last line; it does not open an empty one."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def _lines_kept(text: str) -> List[str]:
    """`text`'s lines with their "\\n" kept, split at "\\n" only; "".join() gives `text` back."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def _verbatim(text: str) -> str:
    """A verbatim text as a section places it: unchanged, byte for byte, with exactly one "\\n"
    added when it lacks a final one."""
    return text if text.endswith("\n") else text + "\n"


# --------------------------------------------------------------------------- sections

def _identity(reader: _Reader, agent: str, omitted: list) -> Section:
    from lib import boot_identity
    texts = boot_identity.identity_texts(reader.root, agent)
    for rel in sorted({s.source for s in texts.sections} | ({texts.activation_file} if texts.activation_file else set())):
        reader.read(rel)
    if not texts.sections:
        tried = "; ".join("{}: {}".format(s, w) for s, w in texts.tried) or "nothing tried"
        return Section("Identity", "identity: {} (shape {}); tried: {}".format(texts.status, texts.shape, tried),
                       degraded=True, fallback=texts.activation_file or "agents/{}/".format(agent))
    out, pieces = [], []
    for s in texts.sections:
        out.append("### {}\n".format(s.name))
        out.append("*{} — {}{}*\n".format(s.source, s.heading, "; " + s.note if s.note else ""))
        out.append(_verbatim(s.text))
        pieces.append((s.source, s.name, s.text))
    for note in texts.absent:
        out.append("*absent: {}*\n".format(note))
    for w in texts.withheld:
        omitted.append(dict(path=w["source"], part=w["part"], bytes=w["bytes"], reason=w["reason"],
                            read=w["read"]))
    names = ", ".join(s.name for s in texts.sections)
    outcome = "identity: {} (shape {}); delivered {}{}".format(
        texts.status, texts.shape, names, "; the Soul redirects, stated below" if texts.soul_redirect else "")
    return Section("Identity", outcome, "\n".join(out), pieces=pieces)


def _letter(reader: _Reader, agent: str, letter: Optional[dict]) -> Section:
    letter = letter or {}
    status = letter.get("status")
    if status == "no-predecessor":
        return Section("Letter", "letter: no-predecessor (a first generation has no letter)")
    if status != "available":
        reason = letter.get("reason") or "the packet carries no letter resolution"
        return Section("Letter", "letter: unavailable: {}".format(reason), degraded=True,
                       fallback="agents/{}/transfers/".format(agent))
    rel = letter["path"]
    state, text = reader.read(rel)
    if text is None:
        return Section("Letter", "letter: {} at {} ({})".format(state, rel, letter.get("basis")),
                       degraded=True, fallback=rel)
    now = reader.sources[rel]["sha256"]
    if now != letter.get("sha256"):
        outcome = ("letter: STALE: {} changed after the packet resolved it (packet sha256 {}, now {}); "
                   "printed as it is now".format(rel, str(letter.get("sha256"))[:12], now[:12]))
    else:
        outcome = "letter: available at {} (sha256 {}, {})".format(rel, now[:12], letter.get("basis"))
    return Section("Letter", outcome, _verbatim(text), source=rel, pieces=[(rel, "letter", text)])


def _block_outcome(rows: list, total: Optional[int], inventory_status: Optional[str],
                   reason: Optional[str]) -> str:
    if inventory_status == "unavailable":
        return "unavailable: {}".format(reason or "the inventory could not be captured")
    if rows:
        cut = " (showing {} of {}; the rest are in Omitted)".format(len(rows), total) \
            if total is not None and total > len(rows) else ""
        return "found: {}{}".format(total if total is not None else len(rows), cut)
    return "found-empty"


def _next_work(root: Path, agent: str, generation: str, packet: dict, omitted: list) -> Section:
    from lib import orient_boot_current as obc
    bounded = obc.bounded_boot_view(root, packet)
    boot = bounded["evidence"]["current_boot"]
    counts = bounded["view"]["current_boot"]
    cuts = bounded["view"]["omitted"]
    full = "python3 vault/tools/tropo-orient.py --boot --as {} --generation {} --packet".format(agent, generation)
    activity = bounded["evidence"]["activity"]
    cut_at = (activity.get("window") or {}).get("text_chars") or 500
    out = ["*Row text and event content are cut at {} characters by the bounded view; the full text is in "
           "the record, and in the full packet (`{}`).*\n".format(cut_at, full)]

    wp = boot.get("working_position") or {}
    outcome = wp.get("outcome") or "absent"
    if outcome == "found" and not wp.get("rows"):
        outcome = "found-empty"
    out.append("### Working position\n")
    out.append("*{}: {}{}*\n".format(wp.get("uid") or "no working list", outcome,
                                       ": " + wp["reason"] if wp.get("reason") else ""))
    if wp.get("recent_ids"):
        # f0155821f22d: say why the order is not the rank order, or the list reads as if rank had put these rows first.
        more = int(wp.get("recent_count") or 0) - len(wp["recent_ids"])
        out.append("*The {} row(s) written since {} (this generation and its predecessor) come first, newest first; "
                   "the rest follow in the list's own order.{}*\n".format(
                       len(wp["recent_ids"]), wp.get("recent_since"),
                       " {} MORE row(s) written since then are cut by the cap: read the whole list.".format(more) if more > 0 else ""))
    for row in wp.get("rows") or []:
        rec = row.get("record") if isinstance(row.get("record"), dict) else None
        tail = " (record {}: {}, {})".format(row.get("item_record"), rec.get("status"), rec.get("title")) \
            if rec and row.get("item_record") else ""
        out.append("- {} [{}] {}{}".format(row.get("item_id"), row.get("item_status") or "open",
                                            row.get("item_text") or "", tail))
    if wp.get("cut"):
        out.append("\n*{}*".format(wp["cut"]))
        omitted.append(dict(path="vault/lists/{}.jsonl".format(wp.get("uid")), part="working-list rows over the cap",
                            bytes=None, reason="{} row(s) over the boot cap".format(wp.get("omitted")),
                            read="python3 vault/tools/tropo-list.py show {}".format(wp.get("uid"))))
    if row_fields := wp.get("row_fields_withheld"):
        omitted.append(dict(path="vault/lists/{}.jsonl".format(wp.get("uid")), part="working-list row fields",
                            bytes=None, reason="fields not shown: " + ", ".join(row_fields), read=full))

    inv_status = counts.get("inventory_status")
    reason = "; ".join(str(d) for d in (boot.get("diagnostics") or [])[:3])
    for title, key, total_key in (("Assigned work (what you must build)", "assigned_work", "assigned_work_total"),
                                  ("Open work you own (requested by you)", "open_work", "open_work_total")):
        rows = boot.get(key) or []
        out.append("\n### {}\n".format(title))
        out.append("*{}*\n".format(_block_outcome(rows, counts.get(total_key), inv_status, reason)))
        if inv_status != "unavailable":
            for row in rows:
                out.append("- {} {}/{}: {}".format(row.get("uid"), row.get("type"), row.get("status"), row.get("title")))
        cut = cuts.get(key + "_rows") or 0
        if cut:
            omitted.append(dict(path="(boot packet)", part=key + " rows over the cap", bytes=None,
                                reason="{} row(s) over the boot cap".format(cut), read=full))

    addressed = set((activity.get("window") or {}).get("addressed_uids") or [])
    pending = activity.get("pending") or []
    mine = [e for e in pending if e.get("subject") in addressed]
    out.append("\n### Unanswered requests addressed to you\n")
    if activity.get("status") in ("unavailable", "error"):
        out.append("*unavailable: {}*".format(activity.get("reason") or activity.get("status")))
    else:
        out.append("*{}*\n".format("found: {}".format(len(mine)) if mine else "found-empty"))
        for e in mine:
            content = e.get("content") if isinstance(e.get("content"), dict) else {}
            out.append("- {} {} from {}: {}".format(str(e.get("time", ""))[:16], e.get("event_id"), e.get("sender"),
                                                     content.get("headline") or content.get("body") or ""))
        if len(pending) > len(mine):
            omitted.append(dict(path="(boot packet)", part="unanswered requests about your work, addressed to others",
                                bytes=None, reason="{} request(s) not addressed to you".format(len(pending) - len(mine)),
                                read=full))
    # The bounded view's recent events (answered or informational, since the predecessor's
    # birth) are not printed here, and its activity_events count already subtracts them as
    # shown (orient_boot_current.bounded_boot_view), so they are counted back in here.
    recent = activity.get("recent") or []
    if recent:
        omitted.append(dict(path="(boot packet)", part="recent activity addressed to you or about your work",
                            bytes=None, reason="{} recent event(s) not shown".format(len(recent)), read=full))
    if cuts.get("activity_events"):
        omitted.append(dict(path="(boot packet)", part="activity outside the boot window", bytes=None,
                            reason="{} event(s): {}".format(cuts["activity_events"], cuts.get("activity_events_meaning")),
                            read=full))
    degraded = inv_status == "unavailable" or outcome in ("unavailable", "unreadable")
    return Section("Next work", "next work: working position {}, inventory {}".format(outcome, inv_status),
                   "\n".join(out) + "\n", degraded=degraded,
                   fallback=full if degraded else "", source="(boot packet)", read=full)


def _operations(reader: _Reader, agent: str, generation: str, activation_run: Optional[str]) -> Section:
    """The birth and each journaled operation's final outcome. It degrades, alone, naming the
    file to read, when the lineage is missing or unreadable, when a NAMED run's journal is
    missing or unreadable (an invalid UTF-8 byte included), or when a non-blank journal row
    does not parse as a JSON object: skipping that row could make an earlier attempt read as
    the final outcome, so the count of such rows is said. A born line simply absent from a
    readable lineage is stated, not degraded; no run named is stated, not degraded."""
    out, unread = [], []
    lineage_rel = "agents/{}/lineage.jsonl".format(agent)
    state, text = reader.read(lineage_rel)
    births = []
    for line in _lines(text or ""):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("t") == "born" and row.get("gen") == generation:
            births.append(row)
    if births:
        b = births[-1]
        notes = b.get("notes")
        out.append("- birth: {} at {} by {}, sleeve {}; notes: {}".format(
            b.get("gen"), b.get("at"), b.get("by"), b.get("model") or "unrecorded",
            "; ".join(notes) if notes else "none recorded"))
    elif text is None:
        unread.append(lineage_rel)
        out.append("- birth: unknown: {} is {}".format(lineage_rel, state))
    else:
        out.append("- birth: unknown (no born line for {} in {})".format(generation, lineage_rel))
    rows, read_from, journal_whole = [], [lineage_rel], False
    if activation_run:
        run_rel = "{}/run.jsonl".format(activation_run.rstrip("/"))
        read_from.append(run_rel)
        state, run = reader.read(run_rel)
        if run is None:
            unread.append(run_rel)
            out.append("- run journal: {} at {}, so no operation outcome can be read".format(state, run_rel))
        else:
            malformed = 0
            for line in _lines(run):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    row = None
                if not isinstance(row, dict):
                    malformed += 1
                    continue
                if row.get("event") == "operation_outcome":
                    rows.append(row)
            if malformed:
                unread.append(run_rel)
                out.append("- run journal: {} row(s) of {} did not parse as a JSON object, so an outcome below "
                           "may not be the final one".format(malformed, run_rel))
            journal_whole = not malformed
    else:
        out.append("- run journal: unknown (no activation run named)")
    by_op: Dict[str, List[dict]] = {}
    for row in rows:
        by_op.setdefault(str(row.get("operation")), []).append(row)
    if journal_whole and not by_op:
        out.append("- sync: not journaled in this run")
    for op in sorted(by_op):
        attempts = sorted(by_op[op], key=lambda r: r.get("attempt") or 0)
        final = attempts[-1]
        detail = ""
        if final.get("outcome") == "behind-not-integrated":
            detail = "; overlapping: {}; origin holds {} for you".format(
                ", ".join(final.get("overlapping_paths") or []) or "none (diverged)",
                final.get("origin_bus_for_agent") if final.get("origin_bus_for_agent") is not None else "an unknown count")
        out.append("- {}: {} at attempt {} (exit {}){}".format(op, final.get("outcome") or "unknown",
                                                              final.get("attempt"), final.get("exit"), detail))
        for earlier in attempts[:-1]:
            out.append("  - attempt {}: {} (exit {}): {}".format(earlier.get("attempt"), earlier.get("outcome") or "unknown",
                                                                 earlier.get("exit"), str(earlier.get("detail") or "")[:200]))
    return Section("Operations", "operations: birth {}, {} journaled operation(s)".format(
        "found" if births else "unknown", len(by_op)), "\n".join(out) + "\n",
        degraded=bool(unread),
        fallback=" and ".join(unread), read=" and ".join(read_from))


def _studio_current_tier(text: str) -> Tuple[str, List[Tuple[str, int, str]]]:
    """(the Top-of-Mind tier, verbatim, from its heading to the next level-2 heading;
    every other level-2 part as (heading, line, raw)). Frontmatter and the title stay out.
    Lines end at "\\n" only, so a separator such as U+2028 inside a line never opens a heading."""
    lines = _lines_kept(text)
    heads = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
    top = next((i for i in heads if "top-of-mind" in ln_norm(lines[i])), None)
    if top is None:
        return "", []
    end = next((i for i in heads if i > top), len(lines))
    rest = []
    for n, i in enumerate(heads):
        if i == top:
            continue
        stop = heads[n + 1] if n + 1 < len(heads) else len(lines)
        rest.append((lines[i].strip(), i + 1, "".join(lines[i:stop])))
    first = heads[0] if heads else len(lines)
    if "".join(lines[:first]).strip():
        rest.insert(0, ("(frontmatter and title)", 1, "".join(lines[:first])))
    return "".join(lines[top:end]), rest


def ln_norm(line: str) -> str:
    return re.sub(r"[^a-z]+", "-", line.lower())


def _memory(reader: _Reader, agent: str, omitted: list) -> Section:
    from lib import memory_surfaces
    out, degraded, fallback, pieces = [], False, "", []
    agent_rel = _rel(reader.root, memory_surfaces.agent_index(reader.root, agent))
    state, text = reader.read(agent_rel)
    out.append("### Agent memory\n")
    out.append("*{}: {}*\n".format(agent_rel, state))
    if text is None:
        degraded, fallback = True, agent_rel
    elif text.strip():
        out.append(_verbatim(text))
        pieces.append((agent_rel, "agent memory", text))
    studio_rel = _rel(reader.root, memory_surfaces.studio_index(reader.root))
    state, text = reader.read(studio_rel)
    out.append("### Studio memory: current tier\n")
    if text is None:
        out.append("*{}: {}*\n".format(studio_rel, state))
        degraded, fallback = True, fallback or studio_rel
    else:
        tier, rest = _studio_current_tier(text)
        if not tier:
            out.append("*{}: {}; no Top-of-Mind heading, so nothing is shown and the whole file is in Omitted*\n"
                       .format(studio_rel, state))
            omitted.append(dict(path=studio_rel, part="(whole file)", bytes=len(text.encode("utf-8")),
                                reason="no Top-of-Mind tier to show", read=studio_rel))
            degraded, fallback = True, fallback or studio_rel
        else:
            out.append("*{}: {}, Top-of-Mind tier verbatim*\n".format(studio_rel, state))
            out.append(_verbatim(tier))
            pieces.append((studio_rel, "studio memory Top-of-Mind tier", tier))
        for heading, line, raw in rest:
            omitted.append(dict(path=studio_rel, part=heading, bytes=len(raw.encode("utf-8")),
                                reason="read on need: not the current tier",
                                read="{} line {}".format(studio_rel, line)))
    return Section("Memory", "memory: agent surface and studio current tier", "\n".join(out), degraded, fallback,
                   pieces=pieces)


def _toolbelt(reader: _Reader) -> Section:
    state, text = reader.read(TOOLBELT)
    if text is None or not text.strip():
        return Section("Toolbelt", "toolbelt: {} at {}".format(state, TOOLBELT), degraded=True,
                       fallback="python3 vault/tools/tropo-generate-capability-catalogs.py --apply, then " + TOOLBELT)
    return Section("Toolbelt", "toolbelt: {} at {} (sha256 {})".format(
        state, TOOLBELT, reader.sources[TOOLBELT]["sha256"][:12]), _verbatim(text), source=TOOLBELT,
        pieces=[(TOOLBELT, "toolbelt", text)])


def _omitted(omitted: list) -> Section:
    if not omitted:
        return Section("Omitted", "omitted: nothing")
    out = ["| Path | Part | Bytes | Why | How to read it |", "|---|---|---|---|---|"]
    for o in omitted:
        out.append("| {} | {} | {} | {} | `{}` |".format(o["path"], o["part"],
                                                       o["bytes"] if o["bytes"] is not None else "-",
                                                       o["reason"], o["read"]))
    return Section("Omitted", "omitted: {} item(s), computed by the builder".format(len(omitted)), "\n".join(out) + "\n")


def _sources(sources: Dict[str, Dict[str, Any]]) -> Section:
    out = ["| Path | sha256 | Bytes | Status |", "|---|---|---|---|"]
    for rel in sorted(sources):
        s = sources[rel]
        out.append("| {} | {} | {} | {} |".format(rel, (s.get("sha256") or "-")[:12], s.get("bytes", 0), s["status"]))
    return Section("Sources", "sources: {} file(s) read".format(len(sources)), "\n".join(out) + "\n")


# --------------------------------------------------------------------------- assembly

#: The line that opens each section. Verbatim content carries its own `## ` headings
#: (an agent's Boot-Extension has dozens), so a reader finds the view's sections by this.
SECTION_MARK = "<!-- tropo-boot-view section: {} -->"
SECTION_HEAD_LINES = 5


def _section_lines(section: Section) -> List[str]:
    head = [SECTION_MARK.format(section.name), "## {}".format(section.name), "",
            "*{}{}*".format(section.outcome, "; DEGRADED: read {}".format(section.fallback) if section.degraded else ""),
            ""]
    assert len(head) == SECTION_HEAD_LINES
    body = _lines(section.body) if section.body else []
    return head + body + [""]


def sections_of(text: str) -> Dict[str, str]:
    """The view's sections by name, each from its marker line to the next marker."""
    marks = [(m.start(), m.group(1)) for m in re.finditer(r"^<!-- tropo-boot-view section: (.+?) -->$", text, re.M)]
    return {name: text[start: (marks[n + 1][0] if n + 1 < len(marks) else len(text))]
            for n, (start, name) in enumerate(marks)}


def _too_long(lines: List[str]) -> bool:
    return any(len((ln + "\n").encode("utf-8")) > PART_MAX_BYTES for ln in lines)


def _locate(section: Section, line: str, reader: Optional[_Reader]) -> Optional[Tuple[int, str, int]]:
    """(piece index, path, 1-based line in that file) of the file line holding `line`: the first
    of the section's pieces that holds it, searched in its file from where the piece starts there.
    None when no piece holds it (a section built rather than copied) or no reader was given."""
    if reader is None:
        return None
    for index, (path, _label, text) in enumerate(section.pieces):
        whole = reader.texts.get(path)
        if whole is None or line not in text:
            continue
        at = whole.find(line, max(whole.find(text), 0))
        if at < 0:
            at = whole.find(line)
        if at >= 0:
            return index, path, whole.count("\n", 0, at) + 1
    return None


def _pointer(section: Section, lines: List[str], offset: int,
             reader: Optional[_Reader] = None) -> Tuple[Section, Optional[Tuple[int, str, int]], int, int]:
    """A section with a line too long to place: degrade it to a pointer (path, line number, byte
    length), never cut it. With a reader, the path and line are those of the FILE a piece of the
    section was copied from; a section built rather than copied (Next work) names its body line
    and the command that reads it at its source. Returns (pointer, where it was found or None,
    the line's bytes, its line in the section body)."""
    longest = max(range(len(lines)), key=lambda i: len(lines[i].encode("utf-8")))
    size, body_line = len(lines[longest].encode("utf-8")), longest + 1 - offset
    found = _locate(section, lines[longest], reader)
    if found:
        where, fallback = "line {} of {}".format(found[2], found[1]), found[1]
    elif section.read:
        where = "line {} of this section's body, built from {}; read it with `{}`".format(
            body_line, section.source or "its sources", section.read)
        fallback = section.read
    elif section.source:
        where, fallback = "line {} of {}".format(body_line, section.source), section.source
    else:
        where = "line {} of this section's body".format(body_line)
        fallback = section.fallback or "the source named in Sources"
    body = ("*This section holds a single line of {} bytes ({}), longer than one part ({} bytes) can carry, so it "
            "is not placed here: read it at its source.*\n").format(size, where, PART_MAX_BYTES)
    if reader is not None:
        body += "\n*Everything this section would have placed is listed in Omitted, with where to read it.*\n"
    return (Section(section.name, section.outcome, body, degraded=True, fallback=fallback, source=section.source),
            found, size, body_line)


def _place(section: Section, reader: _Reader, omitted: list) -> Section:
    """Decide, BEFORE Omitted is built, whether a section can be placed. One holding a single line
    longer than a part becomes a pointer here, and everything it would have placed is listed in
    Omitted (path, bytes, how to read it), so the dropped section is never missing from that list."""
    lines = _section_lines(section)
    if not _too_long(lines):
        return section
    pointer, found, size, body_line = _pointer(section, lines, SECTION_HEAD_LINES, reader)
    why = "a single line longer than one part ({} bytes): the section is a pointer".format(PART_MAX_BYTES)
    for index, (path, label, text) in enumerate(section.pieces):
        if found and found[0] == index:
            part = "{} section, not placed: line {} is a single line of {} bytes ({})".format(
                section.name, found[2], size, label)
            read = "{} line {}".format(path, found[2])
        else:
            part = "{} section, not placed with it ({})".format(section.name, label)
            whole = reader.texts.get(path) or ""
            at = whole.find(text) if text else -1
            read = "{} line {}".format(path, whole.count("\n", 0, at) + 1) if at >= 0 else path
        omitted.append(dict(path=path, part=part, bytes=len(text.encode("utf-8")), reason=why, read=read))
    if not found:
        omitted.append(dict(path=section.source or pointer.fallback,
                            part="{} section, not placed: line {} of its body is a single line of {} bytes".format(
                                section.name, body_line, size),
                            bytes=len(section.body.encode("utf-8")), reason=why, read=pointer.fallback))
    return pointer


def assemble(header_fields: dict, sections: List[Section]) -> Tuple[str, List[List[int]], List[str], List[str]]:
    """The view text with its parts. Returns (text, parts, continued_sections, degraded_sections)."""
    blocks: List[Tuple[Section, List[str]]] = []
    for s in sections:
        lines = _section_lines(s)
        if _too_long(lines):   # build() places its sections first; this guards any other caller
            s = _pointer(s, lines, SECTION_HEAD_LINES)[0]
            lines = _section_lines(s)
        blocks.append((s, lines))
    degraded = [s.name for s, _ in blocks if s.degraded]

    # Pack: the header is one fixed number of lines (parts and lists are one line each).
    def header(parts, continued):
        fields = dict(header_fields, status=("degraded" if degraded else "complete"),
                      degraded_sections=degraded, parts=parts, continued_sections=continued)
        out = ["---"] + ["{}: {}".format(k, json.dumps(v) if isinstance(v, list) else v) for k, v in fields.items()]
        return out + ["---", "", "# Boot view: {} {}".format(header_fields["agent"], header_fields["generation"]), ""]

    # The header's BYTES depend on the parts it lists, and the layout depends on the header's bytes (part one
    # holds the header). Packing, rendering the real header and packing again could flip between two layouts
    # for ever when a section ended within a few hundred bytes of the limit (task f0158ede5d84; seed 11
    # trial 464, two ordinary sections of 71,634 and 72,014 body bytes). So the layout is made ONCE, against a
    # header at its longest, and the real header, never longer, is written over it.
    #   * The header's line count never moves, so line positions do not depend on its bytes.
    #   * `continued_sections` is the sections too big for a part on their own (_pack's third branch), a fact
    #     about the section and not about the layout, so it needs no reserve.
    #   * `parts` is reserved as k entries, each written with the largest line number there could be, k being
    #     the part count the layout turns out to need. Packing is next-fit, so a longer header can only move a
    #     part's end earlier, never later: the part count is non-decreasing in k and bounded by the line
    #     count, and the loop stops at the first k that holds its own layout.
    continued = [s.name for s, lines in blocks if not _fits_a_part(lines)]
    top = len(header([[1, 1]], continued)) + sum(len(lines) for _s, lines in blocks)

    k = 1
    for _step in range(top + 2):
        head = header([[top, top]] * k, continued)
        lines_all, parts, packed_continued = _pack(head, blocks)
        if len(parts) <= k:
            break
        k = len(parts)
    else:
        raise RuntimeError("the view's parts did not settle")
    final = header(parts, packed_continued)
    if packed_continued != continued or len(final) != len(head) or \
            sum(len((ln + "\n").encode("utf-8")) for ln in final) > sum(len((ln + "\n").encode("utf-8")) for ln in head):
        raise RuntimeError("the view's header outgrew the reserve its layout was made against")
    lines_all[: len(head)] = final
    return "\n".join(lines_all) + "\n", parts, packed_continued, degraded


def _fits_a_part(lines: List[str]) -> bool:
    """True when a section of these lines fits a part on its own (else _pack chunks it)."""
    return len(lines) <= PART_MAX_LINES and sum(len((ln + "\n").encode("utf-8")) for ln in lines) <= PART_MAX_BYTES


def _pack(head: List[str], blocks: List[Tuple[Section, List[str]]]) -> Tuple[List[str], List[List[int]], List[str]]:
    """Lines and part ranges for a given header: whole sections per part where they fit, a
    section larger than a part chunked at line boundaries inside itself."""
    lines_all: List[str] = list(head)
    starts: List[int] = [0]      # index in lines_all where each part begins
    continued: List[str] = []
    part_start, part_bytes = 0, sum(len((ln + "\n").encode("utf-8")) for ln in head)
    for s, lines in blocks:
        size = sum(len((ln + "\n").encode("utf-8")) for ln in lines)
        cur_lines = len(lines_all) - part_start
        if cur_lines + len(lines) <= PART_MAX_LINES and part_bytes + size <= PART_MAX_BYTES:
            lines_all += lines
            part_bytes += size
            continue
        if len(lines) <= PART_MAX_LINES and size <= PART_MAX_BYTES:
            part_start = len(lines_all)
            starts.append(part_start)
            lines_all += lines
            part_bytes = size
            continue
        # A section larger than a part: chunk it at line boundaries, every byte kept.
        continued.append(s.name)
        for ln in lines:
            b = len((ln + "\n").encode("utf-8"))
            if len(lines_all) - part_start + 1 > PART_MAX_LINES or part_bytes + b > PART_MAX_BYTES:
                part_start = len(lines_all)
                starts.append(part_start)
                part_bytes = 0
            lines_all.append(ln)
            part_bytes += b
    ends = starts[1:] + [len(lines_all)]
    return lines_all, [[a + 1, b] for a, b in zip(starts, ends)], continued


def build(root, packet: dict, *, agent: str, generation: str, operation: str = "activate",
          activation_run: Optional[str] = None) -> View:
    """Build the view text from a boot packet (the dict form tropo-orient prints). Never writes."""
    root = Path(root).resolve()
    reader = _Reader(root)
    omitted: List[Dict[str, Any]] = []
    current = (packet.get("evidence") or {}).get("current_boot") or {}
    sections: List[Section] = []
    for name, make in (
        ("Identity", lambda: _identity(reader, agent, omitted)),
        ("Letter", lambda: _letter(reader, agent, current.get("letter"))),
        ("Next work", lambda: _next_work(root, agent, generation, packet, omitted)),
        ("Operations", lambda: _operations(reader, agent, generation, activation_run)),
        ("Memory", lambda: _memory(reader, agent, omitted)),
        ("Toolbelt", lambda: _toolbelt(reader)),
    ):
        try:
            sections.append(make())
        except Exception as error:  # noqa: BLE001  one section degrades; the others still build
            sections.append(Section(name, "{}: could not be built ({}: {})".format(
                name.lower(), type(error).__name__, str(error)[:200]), degraded=True,
                fallback="the pre-slice reads (python3 vault/tools/tropo-orient.py --boot --as {} --generation {} "
                         "--packet --bounded)".format(agent, generation)))
    sections = [_place(s, reader, omitted) for s in sections]
    sections.append(_omitted(omitted))
    sections.append(_sources(reader.sources))
    header = dict(schema=SCHEMA, operation=operation, agent=agent, generation=generation,
                  activation_run=activation_run or "unknown")
    text, parts, continued, degraded = assemble(header, sections)
    return View(text=text, status="degraded" if degraded else "complete", degraded_sections=degraded,
                parts=parts, continued_sections=continued, sources=reader.sources, omitted=omitted)


def stub(*, agent: str, generation: str, operation: str, activation_run: Optional[str], reason: str,
         agent_uid: Optional[str] = None) -> str:
    """The view written when the builder itself failed: status unavailable, the reason,
    and the full pre-slice read list, so the agent still knows exactly what to read."""
    reads = [r.format(slug=agent, agent_uid=agent_uid or "<agent_uid>") for r in PRE_SLICE_READS]
    body = ["# Boot view: {} {}: UNAVAILABLE".format(agent, generation), "",
            "The builder failed: {}".format(" ".join(str(reason).split())), "",
            "Read these instead, in order:"] + ["- " + r for r in reads]
    head = ["---", "schema: " + SCHEMA, "operation: " + operation, "agent: " + agent, "generation: " + generation,
            "activation_run: " + (activation_run or "unknown"), "status: unavailable",
            "degraded_sections: " + json.dumps(list(REQUIRED)), "PARTS", "continued_sections: []", "---", ""]
    head[head.index("PARTS")] = "parts: [[1, {}]]".format(len(head) + len(body))
    return "\n".join(head + body) + "\n"
