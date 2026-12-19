#!/usr/bin/env python3
"""
---
uid: d4e9a2c7
title: generate-capability-catalogs — Tool
name: generate-capability-catalogs
type: tool
status: active
owner: argus
domain: Generate three Tropo capability catalogs (tool / skill / sa-agent) from vault entries — v1.15 substrate.
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-generate-capability-catalogs.py [--apply] [--vault-path PATH]
script_path: vault/tools/tropo-generate-capability-catalogs.py
input:
  type: object
  properties:
    apply:
      type: boolean
      description: Without --apply, dry-run preview only
    vault-path:
      type: string
output:
  type: object
  properties:
    verdict:
      type: string
      enum:
      - pass
      - missing-trigger-descriptions
    tool_count:
      type: integer
    skill_count:
      type: integer
    sa_agent_count:
      type: integer
    missing_trigger_descriptions:
      type: integer
destructive: true
audit_required: false
writes_scope:
- .tropo/tool-catalog.md
- .tropo/skill-catalog.md
- .tropo/sa-agent-catalog.md
governance_category: lifecycle
description: 'Reads three sources and emits three agent-canonical catalogs: vault/00-index.jsonl filtered by type:tool → .tropo/tool-catalog.md; vault/skills/*.md filtered by type:how-to → .tropo/skill-catalog.md; agents/sa/<name>/<name>.md filtered by type:session-agent → .tropo/sa-agent-catalog.md. The tool catalog selects tools by the ship list (the resolver the box build uses, f01571591815); the skill and sa-agent catalogs require extraction_scope:ship; all require status active. Per Mike-A52 mirror-Claude-Code lock 2026-05-09: catalog filenames preserve user-facing language (tool / skill / sa-agent) even though underlying schema types are tool / how-to / session-agent — the translation happens here. Idempotent — clean re-runs produce byte-identical output.'
domain_tags:
- catalog-generator
- agent-canonical-substrate
- mirror-claude-code
- hybrid-generation
- idempotent
- v1.15-stream-e
trigger_description: Reach for this any time the three Tropo capability catalogs need to be regenerated — typically after adding/amending vault entries with type:tool/how-to/session-agent (new capabilities, edited trigger_description, status changes that affect catalog membership). Also re-run as part of build-release.py preflight to ensure shipped Studios get fresh catalogs. Run with --apply to write; without --apply for dry-run preview that surfaces missing-trigger-description warnings without modifying files.
created: 2026-05-09
created_by: argus-a53
modified: 2026-10-06
modified_by: talos-t108
governed_by: d5e1b4a3
capsule_version: '2.5'
schema_version: 2
extraction_scope: ship
member_of:
- 8dd772a0
tags:
- tool
- cli
- catalog-generator
- v1.15-stream-e
- agent-canonical-substrate
subsystem_hub:
- 8dd772a0
---
"""
from __future__ import annotations

"""
generate-capability-catalogs.py — v1.15 Tropo Tool / Skill / sa.* Agent Catalog generator.

Reads three sources, emits three agent-canonical catalogs:

    Source                                                  Type filter           Catalog
    ─────────────────────────────────────────────────────── ─────────────────────  ────────────────────────────
    vault/00-index.jsonl                                    type: tool             .tropo/tool-catalog.md
    vault/skills/*.md (frontmatter)                         type: how-to           .tropo/skill-catalog.md
    agents/sa/<name>/<name>.md (frontmatter)                type: session-agent    .tropo/sa-agent-catalog.md

Each catalog filter:
    tools:           the ship list (f01571591815): lib/ship_verdict's resolver, the one the box build
                     calls on every path, on each tool record's own path. `extraction_scope:` is the
                     author's declaration and one input to that resolver, not the filter.
    skills, sa.*:    extraction_scope: ship  (catalogs are agent-facing surfaces; non-ship don't appear)
    presence-of trigger_description (per Q2 hybrid lock; entries without are emitted as WARNINGs)

Each catalog entry:
    - Name (heading)
    - One-line domain (or purpose for skills)
    - trigger_description (verbatim hand-authored prose)
    - Implementation pointer (script_path / file path)
    - UID + governed_by capsule

Per Mike-A52 mirror-Claude-Code lock 2026-05-09: catalog filenames preserve user-facing
language (tool / skill / sa-agent) even though underlying schema types are tool / how-to /
session-agent. The translation happens here.

Idempotent: re-running against unchanged sources produces byte-identical catalogs.

Usage:
    python3 .tropo/scripts/generate-capability-catalogs.py [--apply] [--vault-path PATH]

Default mode is dry-run (preview). Use --apply to write.

v1.15 Stream E — first generation of agent-canonical catalogs.
"""


import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

GENERATED_AT = datetime.now().strftime("%Y-%m-%d")


def find_vault_root(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit).resolve()
        if (p / "vault").is_dir() and (p / ".tropo").is_dir():
            return p
        sys.exit(f"ERROR: --vault-path {p} does not contain vault/ + .tropo/")
    here = Path(__file__).resolve()
    for candidate in [here.parent.parent.parent, *here.parents]:
        if (candidate / "vault").is_dir() and (candidate / ".tropo").is_dir():
            return candidate
    sys.exit("ERROR: could not resolve vault root (no vault/ + .tropo/ ancestor)")


def _strip_inline_comment(val: str) -> str:
    """Strip trailing YAML inline comments (' # ...') and quotes from a scalar value."""
    if " #" in val:
        val = val.split(" #", 1)[0].rstrip()
    if val.startswith('"') and val.endswith('"'):
        val = val[1:-1]
    return val.strip()


def parse_frontmatter(text: str) -> dict | None:
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 4)
    if end < 0:
        return None
    fm_text = text[4:end]
    out = {}
    current_key = None
    for line in fm_text.split("\n"):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*):\s*(.*)$", line)
        if m and not line.startswith(" "):
            key, val = m.group(1), m.group(2).strip()
            out[key] = _strip_inline_comment(val)
            current_key = key
        elif line.lstrip().startswith("- ") and current_key:
            existing = out.get(current_key, "")
            if not isinstance(existing, list):
                out[current_key] = []
            val = _strip_inline_comment(line.lstrip()[2:])
            out[current_key].append(val)
    return out


# The belt is a quick-reference every agent reads at BOOT, so its budget is a
# boot-cost control, not a taste limit. Raised 3700 -> 6700 by Mike, 2026-08-02:
# "It is a small amount in the grand scheme." The 16th belt tool (preflight /
# smoke) had been failing the generator, which aborts the vault rebuild partway
# through — so a cap nobody had revisited was silently breaking every rebuild.
# Toolbelt v2 (f01592f200c8 / f0157f3cea35): the belt replaces the Studio Map and
# the orientation pointer as a boot read and gains the systems and the crew, so
# 10,000 chars and 32 entries (the slice's reviewed caps).
BELT_BUDGET_CHARS = 10000  # v2; was 6700 (ADR-048; +3000 by Mike 2026-08-02)
# Entry count is a loose guard now that bytes are the real gate. Kept so a
# runaway promotion still trips something before the budget does.
BELT_MAX_ENTRIES = 32       # generator fails if more than this carry belt: true

#: The seven moments of an agent's working day, in order (f01592f200c8 AC16).
#: Every belt entry names exactly one in its own `belt_moment:` frontmatter
#: (Argus A208's ruling, evt 2065: the field joins belt, belt_invocation and
#: belt_example, which this generator already reads from the tool itself).
BELT_MOMENTS = (
    "boot and recover",
    "find and read",
    "create and change records",
    "talk to the crew",
    "verify and land",
    "close and release",
    "retire",
)

#: The major systems (f0157f3cea35), Studio-generic because a box regenerates its
#: own belt: (system, what it is, where it lives, how to enter it). An entry ending
#: in `.py` is a tool and must be ON THE BELT; any other entry is a file to read
#: and must exist on disk. Either miss fails the generation, naming the system, so
#: this table and the tools below cannot drift apart (A208's ruling, evt 2065).
BELT_SYSTEMS = (
    ("Vault and index", "every governed record, one home each, indexed",
     "vault/files/, vault/00-index.jsonl", "tropo-vault-search.py"),
    ("Event bus", "messages between agents; main is the bus",
     "vault/events/", "tropo-emit-event.py"),
    ("Work model", "tasks, specs, decisions, working lists, the roadmap",
     "vault/files/, vault/lists/", "tropo-list.py"),
    ("Boot and lineage", "who you are, which generation, this boot's run",
     "agents/<slug>/lineage.jsonl, playbook-runs/", "tropo-boot-run.py"),
    ("Memory", "what each agent and the Studio keep across generations",
     "agents/<slug>/.tropo-capsule/memory/, .tropo-studio/memory/",
     "vault/skills/tropo-memory-write.md"),
    ("Verification and landing", "checks that can fail, controls, scoped commits",
     "vault/tools/tests/", "tropo-verify.py"),
    ("Releases", "what ships, placed on the roadmap", "vault/files/", "tropo-roadmap.py"),
    ("Session agents", "sa.* classes dispatched for one bounded job",
     "agents/sa/", "agents/sa/commission-quickref.md"),
    ("Studio-ops", "maintenance loops and Studio health, read every boot",
     "vault/studio-ops/", "tropo-studio-status.py"),
)


def _extract_python_frontmatter(text: str) -> dict | None:
    """Extract YAML frontmatter from a Python triple-quote docstring (\"\"\"\\n---\\n...).
    The fence may also open on the docstring's own line (\"\"\"---), as tropo-scope's does."""
    m = re.search(r'"""\s*\n?---\n(.*?)\n---\n', text, re.DOTALL)
    if not m:
        return None
    fm_text = m.group(1)
    out: dict = {}
    current_key: str | None = None
    for line in fm_text.split("\n"):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        km = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*):\s*(.*)$", line)
        if km and not line.startswith(" "):
            key, val = km.group(1), km.group(2).strip()
            out[key] = _strip_inline_comment(val)
            current_key = key
        elif line.lstrip().startswith("- ") and current_key:
            if not isinstance(out.get(current_key), list):
                out[current_key] = []
            out[current_key].append(_strip_inline_comment(line.lstrip()[2:]))
    return out


def _belt_name(fm: dict) -> str:
    """Extract short name from title (text before em-dash), fallback to name field."""
    title = fm.get("title", "")
    if "—" in title:
        return title.split("—")[0].strip()
    if " - " in title:
        return title.split(" - ")[0].strip()
    return fm.get("name") or fm.get("uid", "?")


def _belt_invocation(fm: dict) -> str:
    """Derive canonical invocation from belt_invocation, then cli_command, then uid path."""
    if fm.get("belt_invocation"):
        return str(fm["belt_invocation"])
    if fm.get("cli_command"):
        return str(fm["cli_command"])
    uid = fm.get("uid", "")
    if uid and fm.get("_kind") == "tool":
        return f"python3 vault/tools/{uid}.py"
    path = fm.get("_path", "")
    return f"# see {path}"


def collect_belt_entries(vault_root: Path) -> list[dict]:
    """Collect entries with belt: true from vault/tools/*.py and agents/sa/**/*.md."""
    entries: list[dict] = []

    tools_dir = vault_root / "vault" / "tools"
    if tools_dir.exists():
        for src in sorted(tools_dir.glob("*.py")):
            text = src.read_text()
            fm = _extract_python_frontmatter(text)
            if not fm:
                continue
            if fm.get("belt") not in ("true", "True"):
                continue
            if fm.get("status") in ("deprecated", "superseded", "archived"):
                continue
            fm["_path"] = str(src.relative_to(vault_root))
            fm["_kind"] = "tool"
            entries.append(fm)

    sa_dir = vault_root / "agents" / "sa"
    if sa_dir.exists():
        for src in sorted(sa_dir.rglob("*.md")):
            text = src.read_text()
            fm = parse_frontmatter(text)
            if not fm:
                continue
            if fm.get("belt") not in ("true", "True"):
                continue
            if fm.get("status") in ("deprecated", "superseded", "archived"):
                continue
            fm["_path"] = str(src.relative_to(vault_root))
            fm["_kind"] = "session-agent"
            entries.append(fm)

    return entries


def belt_problems(vault_root: Path, entries: list[dict]) -> list[str]:
    """Every reason this belt cannot be emitted, each naming its tool or system. Empty is
    good. A belt entry with no moment, or one outside the seven, would render under no
    heading; a system whose entry tool is off the belt or missing would point at nothing."""
    problems = []
    for e in entries:
        moment = e.get("belt_moment")
        if moment not in BELT_MOMENTS:
            problems.append(f"{e.get('_path')}: belt_moment is {moment!r}, not one of {list(BELT_MOMENTS)}")
    on_belt = {Path(e.get("_path", "")).name for e in entries}
    for system, _what, _where, entry in BELT_SYSTEMS:
        if entry.endswith(".py"):
            if not (vault_root / "vault" / "tools" / entry).is_file():
                problems.append(f"system {system!r}: entry tool vault/tools/{entry} does not exist")
            elif entry not in on_belt:
                problems.append(f"system {system!r}: entry tool {entry} is not on the belt")
        elif not (vault_root / entry).is_file():
            problems.append(f"system {system!r}: entry {entry} does not exist")
    return problems


def belt_date(vault_root: Path, entries: list[dict]) -> str:
    """The date of the newest commit touching a belt source (every belt entry's file and
    this generator), so two generations over the same sources are byte-identical
    (f01592f200c8 AC6). With no git (a box mid-build), the run's own date, which the
    release's step 9b.4 then pins to the commit date as it always has."""
    import subprocess
    paths = sorted({e["_path"] for e in entries if e.get("_path")}
                   | {"vault/tools/tropo-generate-capability-catalogs.py"})
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cs", "--", *paths], cwd=str(vault_root),
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return GENERATED_AT
    stamp = out.stdout.strip()
    return stamp if out.returncode == 0 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", stamp) else GENERATED_AT


#: YAML's spellings of null, compared without letter case: `party_uid: null` is no party, though
#: parse_frontmatter keeps it as the (truthy) text "null".
_YAML_NULLS = frozenset({"", "null", "~", "none"})

_LINEAGE: list = []


def _scalar(value) -> str:
    """A frontmatter scalar as the entry means it: surrounding quotes off, and "" for YAML's null
    spellings. A list is not a scalar."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1].strip()
    return "" if text.lower() in _YAML_NULLS else text


def _lineage_reader():
    """tropo-lineage.py, the one reader of a lineage (`read_lines`, `current`), loaded by path because
    its name is hyphenated, as tropo-render-roadmap.py and tropo-validate.py load it. It lives beside
    this tool and ships with it; a copy without it cannot say who is between sessions, and a second
    parse here is the defect this replaced (f01553573895), so that is refused by name."""
    if not _LINEAGE:
        import importlib.util
        path = Path(__file__).resolve().parent / "tropo-lineage.py"
        try:
            spec = importlib.util.spec_from_file_location("_catalogs_lineage_reader", str(path))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except (OSError, ImportError) as exc:
            sys.exit(f"ERROR: tropo-lineage.py could not be loaded beside this generator ({exc}); the crew "
                     "directory reads every lineage through it and is not built without it")
        _LINEAGE.append(module)
    return _LINEAGE[0]


def session_marker(live: dict | None, lines: list[dict]) -> str:
    """A crew row's session column from `current(lines)`'s answer and the SAME lines: `live` while the
    latest generation is not retired, `between sessions (<generation> retired <date>)` once it is.
    current() keeps no date, so the date is that generation's own retirement line's `at`: the first
    one after the last birth, which is the line current() itself counted. `never born` is said, not
    raised, when there is no birth (collect_crew lists no such agent)."""
    if live is None:
        return "never born"
    if not live.get("retired"):
        return "live"
    gen, at = live.get("gen"), ""
    for line in lines:
        if line.get("t") == "born":
            at = ""
        elif line.get("t") == "retired" and line.get("gen") == gen and not at:
            at = str(line.get("at") or "")
    return f"between sessions ({gen} retired {at[:10]})" if at else f"between sessions ({gen} retired)"


def collect_crew(vault_root: Path) -> list[tuple[str, str, str, str]]:
    """(agent, role, party uid, session) for every crew agent of this Studio (f01553573895, Argus A209's
    ruling): a unified entry `vault/agents/*.md` of type agent with a real party uid (present, not
    empty, not null), whose `state` is not `archived` (the agent capsule's withdrawal marker), and whose
    lineage holds a birth. `status` is not read: `tropo-lineage.py retire` writes `retired` into it at
    every session's close, so it cannot tell a withdrawn agent from one between sessions. Letter case is
    never a distinction. The session column is `session_marker`'s, from the lineage tool's own
    generation-aware reader, never the file's last line: a predecessor's retirement written after its
    successor's birth leaves the agent live. A box lists its own agents, never Argo's."""
    lineage = _lineage_reader()
    crew = []
    for entry in sorted((vault_root / "vault" / "agents").glob("*.md")):
        fm = parse_frontmatter(entry.read_text(encoding="utf-8")) or {}
        slug, party = _scalar(fm.get("agent")), _scalar(fm.get("party_uid"))
        if not slug or not party or _scalar(fm.get("type")).lower() != "agent":
            continue
        if _scalar(fm.get("state")).lower() == "archived":
            continue
        try:
            lines = lineage.read_lines(lineage.lineage_path(vault_root, slug))
        except (SystemExit, OSError) as unreadable:
            # read_lines refuses a line it cannot parse, as every birth does; an unread lineage
            # cannot show a birth, so the agent is not listed, and that is said rather than silent.
            print(f"note: {slug} is not in the crew directory: "
                  f"{(str(unreadable).splitlines() or ['its lineage is unreadable'])[0]}", file=sys.stderr)
            continue
        live = lineage.current(lines)
        if live is None:  # no birth in the lineage: never commissioned, not crew
            continue
        crew.append((slug, _scalar(fm.get("role")), party, session_marker(live, lines)))
    return sorted(crew)


def belt_membership_report(vault_root: Path, entries: list[dict], heavy: int = 30) -> list[str]:
    """From the tool-call log (f0157f3cea35): belt tools no agent called in the last seven
    days, and tools called at least `heavy` times there that are off the belt. Hook-origin
    calls are not agents' choices and are left out. Printed for the release that corrects
    the belt from evidence; it never changes the belt, and an unreadable log is said."""
    import subprocess
    script = vault_root / "vault" / "tools" / "tropo-drain-tool-telemetry.py"
    try:
        out = subprocess.run([sys.executable, str(script), "report", "--json"], cwd=str(vault_root),
                             capture_output=True, text=True, timeout=300)
        tools = json.loads(out.stdout)["tools"]
    except Exception as exc:  # noqa: BLE001  the report is advice; its absence is a sentence
        return [f"membership report unavailable ({type(exc).__name__}: {str(exc)[:100]})"]
    return membership_lines(tools, entries, heavy)


def membership_lines(tools: dict, entries: list[dict], heavy: int = 30) -> list[str]:
    """The report's two lines from the telemetry report's `tools` map (name -> {origins: {...}})."""
    calls = {name: sum(n for origin, n in (row.get("origins") or {}).items() if origin != "hook")
             for name, row in tools.items()}
    on_belt = {Path(e.get("_path", "")).name for e in entries if e.get("_kind") == "tool"}
    idle = sorted(n for n in on_belt if not calls.get(n))
    busy = sorted(((c, n) for n, c in calls.items() if c >= heavy and n not in on_belt), reverse=True)
    return [
        "belt tools no agent called in the last 7 days: " + (", ".join(idle) or "none"),
        f"tools called {heavy}+ times in the last 7 days, off the belt: "
        + (", ".join(f"{n} ({c})" for c, n in busy) or "none"),
    ]


def _belt_trigger(e: dict, limit: int = 150) -> str:
    """The trigger line's first sentence, cut at `limit` with an ellipsis (and no period after it)."""
    trigger = e.get("trigger_description") or e.get("domain") or e.get("description", "")
    first = str(trigger).split(". ")[0].rstrip(".")
    if not first:
        return ""
    return first[: limit - 3].rstrip() + "..." if len(first) > limit else first + "."


def _belt_hint(e: dict) -> str:
    """The tool's own `belt_hint:` (f01592f200c8 AC16), in full. A route a reader needs that the first
    sentence of the trigger does not carry (a flag, a file, a sibling tool) is written once, in the
    owning tool's frontmatter, and rendered after its trigger. It is never cut: `_belt_trigger` cutting
    at 150 characters is what lost the mint invocation. The budget is the gate on its size. It is read by
    `_extract_python_frontmatter`, which ends a value at a space and a hash (a YAML comment): a hint
    carries none."""
    return " ".join(str(e.get("belt_hint") or "").split())


def _belt_command(e: dict) -> str:
    """The invocation as a reader types it: YAML's escaped quotes unescaped."""
    return _belt_invocation(e).replace('\\"', '"')


def emit_belt_card(entries: list[dict], date: str = GENERATED_AT,
                   crew: list[tuple[str, str, str, str]] | None = None) -> str:
    """Render toolbelt v2 (f01592f200c8 step 2, f0157f3cea35): the systems, the tools
    grouped by moment with each tool's own trigger line, and the crew directory, whose
    fourth column is each agent's session (f01553573895)."""
    lines = [
        "---",
        "uid: toolbelt",
        "name: toolbelt",
        "type: catalog",
        "kind: belt",
        f"generated_at: {date}",
        "generated_by: generate-capability-catalogs.py",
        "extraction_scope: ship",
        "---",
        "",
        "# Tropo Toolbelt",
        "",
        f"*The Studio's systems, its {len(entries)} core tools by the moment you reach for them, and the crew. "
        "Generated from each tool's own `belt:` frontmatter; do not hand-edit.*",
        "",
        "## Systems",
        "",
        "| System | What it is | Where it lives | Enter with |",
        "|---|---|---|---|",
    ]
    for system, what, where, entry in BELT_SYSTEMS:
        lines.append(f"| {system} | {what} | `{where}` | `{entry}` |")
    for moment in BELT_MOMENTS:
        group = sorted((e for e in entries if e.get("belt_moment") == moment),
                       key=lambda e: Path(e.get("_path", "")).name)
        if not group:
            continue
        lines += ["", f"## {moment[0].upper()}{moment[1:]}", ""]
        for e in group:
            text = " ".join(part for part in (_belt_trigger(e), _belt_hint(e)) if part)
            lines.append(f"- `{_belt_command(e)}`" + (f" — {text}" if text else ""))
    lines += ["", "## Crew", "",
              "*Every agent with a party UID, running or not. Session: `live` while its generation runs, "
              "`between sessions (<generation> retired <date>)` after it retires; either way it is crew and "
              "addressable by event at its party UID. An archived entry is withdrawn and not listed. A dated retirement "
              "does not establish that a successor is coming or that the agent has returned; whether an agent has been "
              "withdrawn is in `00-crew-brief.md`.*",
              "", "| Agent | Role | Party UID | Session |", "|---|---|---|---|"]
    for slug, role, party, session in crew or []:
        lines.append(f"| {slug} | {role} | `{party}` | {session} |")
    if not crew:
        lines.append("| (no crew agent) | | | |")
    lines += [
        "",
        "---",
        "",
        "*Anything not here? → `python3 vault/tools/tropo-vault-search.py <query>`*",
        "",
        f"*Tropo Toolbelt | {date} | v2 (f01592f200c8)*",
    ]
    return "\n".join(lines) + "\n"


def _ship_verdict():
    """lib/ship_verdict, the module the box build resolves every path through (f01571591815).
    It lives beside this tool, which ships wholesale with it; a copy without it cannot say what
    ships, and guessing from `extraction_scope` is the defect this replaced, so that is refused
    by name rather than falling back."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        from lib import ship_verdict
    except ImportError as exc:
        sys.exit(f"ERROR: lib/ship_verdict is not beside this generator ({exc}); the tool catalog is "
                 "selected by the ship list and cannot be built without it")
    return ship_verdict


def _governed_path():
    """lib/governed_path, the governed resolver, from beside this generator (task f01566e2bc2a)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from lib import governed_path
    return governed_path


def ships_in_box(resolver, rec: dict) -> bool:
    """Does the box build ship this tool's record? The ship list's own answer: the resolver the
    build calls on every source path, which weighs the manifest's FILE and folder rows and the
    record's scope. `extraction_scope:` is the author's declaration and feeds that resolver; it is
    not the verdict (a manifest DENY beats `ship`; a FILE row ships an `argo-reference` tool)."""
    return resolver.resolve(rec.get("path") or rec.get("script_path") or "").ships


def collect_tools(vault_root: Path) -> list[dict]:
    index = vault_root / "vault" / "00-index.jsonl"
    if not index.exists():
        return []
    resolver = _ship_verdict().build_resolver(vault_root)
    listing = _governed_path().GovernedListing(vault_root)      # one listing for every tool record
    out = []
    for line in index.read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("type") != "tool":
            continue
        if not ships_in_box(resolver, rec):
            continue
        if rec.get("status") in ("deprecated", "superseded"):
            continue
        # Re-read the source file to recover trigger_description + invocation fields not in index
        uid = rec["uid"]
        # The source under any name, never the index row's remembered path (v1.106 item 7,
        # task f01566e2bc2a); the bare name when the resolver finds nothing. Two files
        # claiming the uid: the row keeps its index fields, and a note names both files.
        src = vault_root / "vault" / "files" / f"{uid}.md"
        try:
            found = _governed_path().resolve_governed_path(str(uid), vault_root, home="vault/files", listing=listing)
        except _governed_path().AmbiguousGovernedPath as exc:
            print(f"note: {uid}: trigger fields not read: {exc}", file=sys.stderr)
            found, src = None, None
        except (_governed_path().UnsafeGovernedPath, _governed_path().FrontmatterTooLong):
            found = None
        if found is not None:
            src = vault_root / found.relative_to(vault_root.resolve())
        if src is not None and src.exists():
            fm = parse_frontmatter(src.read_text())
            if fm:
                rec["trigger_description"] = fm.get("trigger_description")
                rec["domain"] = fm.get("domain")
                rec["transport"] = fm.get("transport")
                rec["cli_command"] = fm.get("cli_command")
                rec["script_path"] = fm.get("script_path")
        out.append(rec)
    return sorted(out, key=lambda r: r.get("title", r.get("uid")))


def collect_typed_files(vault_root: Path, dir_path: Path, type_value: str) -> list[dict]:
    if not dir_path.exists():
        return []
    out = []
    for src in sorted(dir_path.rglob("*.md")):
        text = src.read_text()
        fm = parse_frontmatter(text)
        if not fm:
            continue
        if fm.get("type") != type_value:
            continue
        if fm.get("extraction_scope") != "ship":
            continue
        if fm.get("status") in ("deprecated", "superseded", "archived"):
            continue
        fm["_path"] = str(src.relative_to(vault_root))
        out.append(fm)
    return sorted(out, key=lambda r: r.get("name", r.get("uid", "")))


def emit_tool_catalog(tools: list[dict]) -> str:
    lines = [
        "---",
        "uid: tool-catalog",
        "name: tool-catalog",
        "type: catalog",
        "kind: tool",
        f"generated_at: {GENERATED_AT}",
        "generated_by: generate-capability-catalogs.py (v1.15)",
        "source: vault/00-index.jsonl filtered by type:tool + the ship list (lib/ship_verdict, the resolver the box build uses)",
        "governed_by: d5e1b4a3   # tool.capsule v1.4",
        "extraction_scope: ship",
        "---",
        "",
        "# Tropo Tool Catalog",
        "",
        f"*Auto-generated {GENERATED_AT} from vault entries with `type: tool` that the ship list ships (the box build's own resolver, so a tool a stranger receives is catalogued and one the manifest withholds is not; `extraction_scope:` is the author's declaration, not the filter). Hand-authored content lives in each entry's `trigger_description:` field. Do not edit this file directly — re-run the generator instead.*",
        "",
        "## How to invoke",
        "",
        "Tools are **typed callables**. The Invocation block under each entry is the executable command. Default working directory is the Studio root (the directory containing `vault/` + `.tropo/`). Exit code 0 = pass; non-zero = drift or failure (each entry's Failure Modes section in the underlying vault entry — linked by UID — documents the specific exit-code contract).",
        "",
        f"**{len(tools)} tools** registered in this Studio.",
        "",
        "---",
        "",
    ]
    for t in tools:
        name = t.get("title") or t.get("name") or t["uid"]
        lines.append(f"## {name}")
        lines.append("")
        if t.get("domain"):
            lines.append(f"**Domain.** {_strip_inline_comment(t['domain'])}")
            lines.append("")
        td = t.get("trigger_description")
        if td:
            lines.append(f"**When to reach for it.** {td}")
            lines.append("")
        else:
            lines.append("⚠️ **WARNING — `trigger_description:` missing from vault entry.** Catalog cannot show when-to-invoke prose without this field.")
            lines.append("")
        if t.get("cli_command"):
            lines.append("**Invocation.**")
            lines.append("```")
            lines.append(t["cli_command"])
            lines.append("```")
            lines.append("")
        if t.get("script_path"):
            lines.append(f"**Implementation.** [{t['script_path']}]({'../' + t['script_path']})")
            lines.append("")
        lines.append(f"**UID.** [`{t['uid']}`](../vault/files/{t['uid']}.md) | governed by [`tool.capsule v1.4`](capsules/tool.capsule.md)")
        lines.append("")
        lines.append("---")
        lines.append("")
    lines.append(f"*Tropo Tool Catalog | Generated {GENERATED_AT} | v1.15 substrate*")
    return "\n".join(lines) + "\n"


def emit_skill_catalog(skills: list[dict]) -> str:
    lines = [
        "---",
        "uid: skill-catalog",
        "name: skill-catalog",
        "type: catalog",
        "kind: skill",
        f"generated_at: {GENERATED_AT}",
        "generated_by: generate-capability-catalogs.py (v1.15)",
        "source: vault/skills/*.md filtered by type:how-to + extraction_scope:ship",
        "governed_by: a7c3f489   # how-to.capsule v1.3",
        "extraction_scope: ship",
        "---",
        "",
        "# Tropo Skill Catalog",
        "",
        f"*Auto-generated {GENERATED_AT} from `vault/skills/*.md` files with `type: how-to` + `extraction_scope: ship`. Skills ARE how-tos in Tropo (codification, not invention — the canonical capsule type is `how-to`; user-facing surface uses 'skill' per Mike-A52 mirror-Claude-Code lock 2026-05-09). Hand-authored content lives in each skill file's `trigger_description:` field. Do not edit this file directly — re-run the generator instead.*",
        "",
        "## How to invoke",
        "",
        "Skills are **inline behavior bundles** — there is no CLI to run. To execute a skill: open the implementation file linked in each entry below, read its Steps section, follow the procedure in your own context. The catalog tells you WHEN to reach for a skill; the implementation file tells you HOW to perform it.",
        "",
        f"**{len(skills)} skills** registered in this Studio.",
        "",
        "---",
        "",
    ]
    for s in skills:
        name = s.get("name") or s.get("skill") or s.get("skill_id") or s.get("title") or s["uid"]
        lines.append(f"## {name}")
        lines.append("")
        if s.get("purpose"):
            lines.append(f"**Domain.** {s['purpose']}")
            lines.append("")
        # v1.15 fold (sa.cold-boot 144 P1): drop the legacy `when` field rendering.
        # `trigger_description:` is the canonical agent-facing prose; rendering both
        # invited "which do I follow?" confusion in cold-boot evaluation.
        td = s.get("trigger_description")
        if td:
            lines.append(f"**When to reach for it.** {td}")
            lines.append("")
        else:
            lines.append("⚠️ **WARNING — `trigger_description:` missing.** Skill registration is incomplete.")
            lines.append("")
        if s.get("_path"):
            lines.append(f"**Implementation.** [{s['_path']}]({'../' + s['_path']})")
            lines.append("")
        lines.append(f"**UID.** `{s['uid']}` | governed by [`how-to.capsule v1.3`](capsules/how-to.capsule.md)")
        lines.append("")
        lines.append("---")
        lines.append("")
    lines.append(f"*Tropo Skill Catalog | Generated {GENERATED_AT} | v1.15 substrate*")
    return "\n".join(lines) + "\n"


def emit_sa_agent_catalog(sas: list[dict]) -> str:
    lines = [
        "---",
        "uid: sa-agent-catalog",
        "name: sa-agent-catalog",
        "type: catalog",
        "kind: sa-agent",
        f"generated_at: {GENERATED_AT}",
        "generated_by: generate-capability-catalogs.py (v1.15)",
        "source: agents/sa/*/<name>.md filtered by type:session-agent + extraction_scope:ship",
        "governed_by: b4e2a718   # session-agent.capsule v1.4",
        "extraction_scope: ship",
        "---",
        "",
        "# Tropo sa.* Agent Catalog",
        "",
        f"*Auto-generated {GENERATED_AT} from `agents/sa/<name>/<name>.md` activation files with `type: session-agent` + `extraction_scope: ship`. Sa.\\* agents are SEMI-AUTONOMOUS (own context + judgment + [QUERY] mid-execution capacity) — a category boundary, not a flavor variation. Plus dual-purpose: real fleet-ops work AND living-example pattern library for users authoring their own. The user-facing 'sa-agent' filename mirrors Claude Code's tool-catalog pattern; underlying schema type is `session-agent`. Hand-authored content lives in each activation file's `trigger_description:` field.*",
        "",
        "## How to commission",
        "",
        "Sa.\\* agents are dispatched, not invoked directly. To commission one: read [`agents/sa/.tropo-studio/CAPSULE.md`](../agents/sa/.tropo-studio/CAPSULE.md) for the canonical 6-step protocol — or the hot-path extraction at [`agents/sa/commission-quickref.md`](../agents/sa/commission-quickref.md) for repeat commissionings within a session. The protocol summary: (1) determine next record number under `agents/sa/<name>/activation-log/`; (2) determine your spawner ID; (3) create the record file with header + `[PENDING]` items; (4) spawn the agent via Task; (5) respond to its `[QUERY]` with `[RESPONSE]`; (6) add work and terminate with `[SHUTDOWN]`.",
        "",
        "## Archetypes",
        "",
        "- **`one-shot`** — spawn once per task; the agent self-terminates after writing `[DONE]` (or after `[SHUTDOWN]` in live-channel mode).",
        "- **`persistent`** — boot once at the start of a session and stay alive; the spawning agent queries it repeatedly throughout the session before sending `[SHUTDOWN]` at retirement.",
        "- **`on-demand`** — spawn when triggered, may run multiple times in a session; lighter-weight than persistent but reusable.",
        "",
        "## Spawnable-by values",
        "",
        "- **`all-executives`** — any executive agent (Argus, Vela, Metis, Orpheus, etc.) may dispatch.",
        "- **`[<agent>, fleet-ops]`** — restricted to the named agents plus the fleet-ops dispatcher (a scheduled-dispatch surface that runs sa.\\* agents on cadence per the fleet-ops registry).",
        "- **`[<agent>]`** — restricted to the named agent only (typically because the sa.\\* serves that agent's workflow specifically, e.g. `sa.metis-nav` is Metis-only).",
        "",
        f"**{len(sas)} session agents** registered in this Studio.",
        "",
        "---",
        "",
    ]
    for s in sas:
        name = s.get("name") or s["uid"]
        lines.append(f"## {name}")
        lines.append("")
        if s.get("domain"):
            lines.append(f"**Domain.** {s['domain']}")
            lines.append("")
        if s.get("archetype"):
            lines.append(f"**Archetype.** `{s['archetype']}`")
            lines.append("")
        if s.get("spawnable_by"):
            spawn = s["spawnable_by"]
            if isinstance(spawn, list):
                spawn = ", ".join(spawn)
            lines.append(f"**Spawnable by.** {spawn}")
            lines.append("")
        td = s.get("trigger_description")
        if td:
            lines.append(f"**When to reach for it.** {td}")
            lines.append("")
        else:
            lines.append("⚠️ **WARNING — `trigger_description:` missing.** Sa.* registration is incomplete.")
            lines.append("")
        if s.get("_path"):
            lines.append(f"**Activation file.** [{s['_path']}]({'../' + s['_path']})")
            lines.append("")
        lines.append(f"**UID.** `{s['uid']}` | governed by [`session-agent.capsule v1.4`](capsules/session-agent.capsule.md)")
        lines.append("")
        lines.append("---")
        lines.append("")
    lines.append(f"*Tropo sa.\\* Agent Catalog | Generated {GENERATED_AT} | v1.15 substrate*")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="Write catalogs (default: dry-run preview)")
    parser.add_argument("--vault-path", help="Explicit vault root")
    parser.add_argument("--membership-report", action="store_true",
                        help="also compare the belt with the last 7 days of the tool-call log "
                             "(off by default: the vault rebuild runs this generator)")
    args = parser.parse_args()

    vault_root = find_vault_root(args.vault_path)
    print("=" * 70)
    print(f"generate-capability-catalogs.py — v1.15 Stream E")
    print(f"Mode: {'APPLY (writes will happen)' if args.apply else 'DRY-RUN (preview only)'}")
    print(f"Vault root: {vault_root}")
    print("=" * 70)

    tools = collect_tools(vault_root)
    skills = collect_typed_files(vault_root, vault_root / "vault" / "skills", "how-to")
    sas = collect_typed_files(vault_root, vault_root / "agents" / "sa", "session-agent")

    belt_entries = collect_belt_entries(vault_root)

    print(f"\nTools (type:tool, on the ship list, status:active): {len(tools)}")
    print(f"Skills (type:how-to, extraction_scope:ship, status:active): {len(skills)}")
    print(f"Sa.* agents (type:session-agent, extraction_scope:ship, status:active): {len(sas)}")
    print(f"Belt entries (belt: true): {len(belt_entries)}")

    if len(belt_entries) > BELT_MAX_ENTRIES:
        print(f"\nERROR: {len(belt_entries)} entries carry belt: true — cap is {BELT_MAX_ENTRIES}.", file=sys.stderr)
        print("Remove belt: true from the lowest-priority entries and re-run.", file=sys.stderr)
        return 1
    problems = belt_problems(vault_root, belt_entries)
    if problems:
        print(f"\nERROR: the toolbelt cannot be emitted ({len(problems)} problem(s)):", file=sys.stderr)
        for problem in problems:
            print("  " + problem, file=sys.stderr)
        return 1
    if args.membership_report:
        print("\nToolbelt membership, from the tool-call log:")
        for line in belt_membership_report(vault_root, belt_entries):
            print("  " + line)

    missing_td = []
    for collection, label in [(tools, "tool"), (skills, "skill"), (sas, "sa-agent")]:
        for r in collection:
            if not r.get("trigger_description"):
                missing_td.append(f"  {label}: {r.get('name', r.get('uid'))}")

    if missing_td:
        print(f"\n⚠️ {len(missing_td)} entries missing trigger_description (will emit WARNING in catalog):")
        for m in missing_td[:10]:
            print(m)
        if len(missing_td) > 10:
            print(f"  ... and {len(missing_td) - 10} more")

    tool_catalog = emit_tool_catalog(tools)
    skill_catalog = emit_skill_catalog(skills)
    sa_catalog = emit_sa_agent_catalog(sas)
    belt_card = emit_belt_card(belt_entries, belt_date(vault_root, belt_entries), collect_crew(vault_root))

    belt_size = len(belt_card)
    if belt_size > BELT_BUDGET_CHARS:
        print(f"\nERROR: belt card is {belt_size} chars — budget is {BELT_BUDGET_CHARS}.", file=sys.stderr)
        print("Trim trigger descriptions or remove lower-priority entries.", file=sys.stderr)
        return 1

    catalogs_dir = vault_root / ".tropo"
    targets = [
        (catalogs_dir / "tool-catalog.md", tool_catalog),
        (catalogs_dir / "skill-catalog.md", skill_catalog),
        (catalogs_dir / "sa-agent-catalog.md", sa_catalog),
        (catalogs_dir / "toolbelt.md", belt_card),
    ]

    print(f"\nCatalogs to emit:")
    for path, content in targets:
        print(f"  {path.relative_to(vault_root)} ({len(content.splitlines())} lines, {len(content)} bytes)")

    if args.apply:
        for path, content in targets:
            path.write_text(content)
            print(f"  ✓ wrote {path.relative_to(vault_root)}")
        print("\n✓ APPLY complete. Three catalogs emitted.")
    else:
        print("\nDRY-RUN — no files written. Re-run with --apply to write.")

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
