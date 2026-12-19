"""lib/boot_identity.py -- soul resolution as a FACT ABOUT FILES, not a claim
by the agent whose soul it is.

Why this exists (f015b61d2291 AC1, and Darin's line from the v1.95 external
test: *"Do not build any part of this system on an agent's self-report of its
own compliance"*).

The canonical activation playbook resolved identity two ways -- Shape A
(`agent_uid:` -> the `§Soul` section of `vault/agents/<uid>.md`) and Shape B (a
Tier-3 `soul_letter:`). Neither resolves for the THREE-FILE agents that
`vault/skills/tropo-create-executive-agent.md` actually creates for a customer:
those declare `charter_file:` and carry their soul in the charter. A cold walker
built "sage" strictly by that skill and its run journal fired `Context Loaded`
with Step 2.0 never entered -- a compliant agent, a lookup table with no row
that matched. This module is that row, plus the two shapes the live studio
already uses that no prose ever wrote down.

Four shapes, tried in order, first hit wins:

  A  `agent_uid:`               -> `vault/agents/<uid>.md` §Soul
                                   (redirect stubs are followed to §Boot-Extension)
  C  `charter_file:`            -> the charter's `soul:` frontmatter block,
                                   plus its `## Identity` body if present
  D  `charter_uid:`             -> `vault/files/<uid>.md` §Soul / `## N. SOUL`,
                                   falling back to the charter's `soul:` block
  B  `soul_letter:` (Tier 3)    -> the declared per-file soul letter

WARN-SAFE, absolutely: nothing here refuses, halts, or returns a nonzero
disposition that a caller is expected to treat as a stop. The worst outcome is
`not_resolved`, which is a LOUD NAMED finding the agent relays and then
continues booting. A missing soul is better than a halted activation, and a
missing soul that nobody can see is worse than both -- that is the defect this
module exists to end.

Stdlib only, and no `yaml` import: this runs at Group 0/2 of a boot, on a fresh
customer box, on the 3.9 interpreter floor, before anything has been installed.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Activation-file discovery
# ---------------------------------------------------------------------------

# Three live spellings. The playbook's own "Activation file definition" rule
# named only the first and third through v1.95; `<slug>-activate.md` is what
# jules / nestor / tiphys actually use, so a resolver that trusts the prose
# reports "no activation file" for three agents that have one.
ACTIVATION_SPELLINGS = (
    "{slug}-activation.md",
    "{slug}-activate.md",
    "activate.md",
)

SOUL_TITLES = ("soul", "soul letter", "identity")

# The `## §Name` headings that open a unified entry's own sections. A `§`
# section ends ONLY at one of these (f0150ae5e8ce); any other `§` heading is
# inside the section it sits in. Measured over this Studio's 11 unified
# entries: charter 11, status-notes 11, boot-extension 10, soul 9. The task
# also names "who you are now" and "lineage", which no current entry carries.
# A new entry section must be added here, or a soul would run past it: that
# fails loud (a soul that is too long), never silent (a soul that is cut).
UNIFIED_ENTRY_SECTIONS = frozenset(
    {"who you are now", "charter", "soul", "boot-extension", "status-notes", "lineage"}
)

# A Shape A soul shorter than this reports `resolved_short`, not `resolved`.
# Calibrated, not principled: the extractor's false greens measured 18, 159
# (a redirect stub), 167 and 390 characters, and the smallest REAL soul among
# the 11 entries is 2,657. Anything under 500 is far nearer a stub than a
# soul. It is advisory: the soul is still printed and boot continues. Shapes
# B, C and D carry no floor because no population of them was measured.
SOUL_MIN_CHARS = 500

# Values a shipped template leaves for a founder to fill. Deliberately an
# explicit list plus one structural rule (a frontmatter scalar that is entirely
# `[...]`), never a broad `\[...\]` regex -- markdown links are square brackets
# and a resolver that calls every link a placeholder is a false-alarm generator.
PLACEHOLDER_MARKERS = (
    "<FILL",
    "[Core value",
    "[Named role",
    "[Communication style",
    "[How this agent handles ambiguity",
    "[Brief context about this agent",
    "[One-line role description",
    "[agent-name]",
    "[Agent Name]",
    "[founder-name]",
    "[uid as minted",
    # The `## Identity` body of the shipped charter template, verbatim. Found
    # by the end-to-end run: filling only the `soul:` frontmatter left this
    # paragraph reading "You are **Sage**, [role] for [team/organization
    # name]" and the resolver called it `resolved`. A soul-loaded verdict over
    # a paragraph that still says [role] is a false green, and a false green
    # here is the exact species of defect this whole change exists to end.
    "[role]",
    "[team/organization name]",
    "[2-3 sentences describing who this agent is",
)

BRACKETED_SCALAR = re.compile(r"^\[[^\]]+\]$")
#: A frontmatter fence: "---" and its line end, "\n" or "\r\n". The closing fence needs the "\n" that ends the
#: line before it, and is searched from the end of the opening fence (the original rule's index 4 for LF).
_FENCE_OPEN = re.compile(r"---\r?\n")
_FENCE_CLOSE = re.compile(r"\n---\r?\n")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


def _split_lines(text: str) -> List[str]:
    """`text`'s lines, split at "\\n" ONLY (f01592f200c8, task f015f9f14609). str.splitlines()
    also splits at \\r, \\x0b, \\x0c, \\x1c-\\x1e, \\x85, U+2028 and U+2029, so a section text
    rejoined with "\\n" would rewrite those bytes, and a separator inside a line could open a
    heading. A final "\\n" ends the last line; it does not open an empty one."""
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def _split_lines_kept(text: str) -> List[str]:
    """`text`'s lines with their "\\n" kept, split at "\\n" only; "".join() gives `text` back."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def _norm_title(raw: str) -> str:
    """`## §Soul`, `## 4. SOUL`, `## Identity` all normalize to one key."""
    t = raw.strip().lstrip("#").strip()
    t = t.lstrip("§").strip()
    t = re.sub(r"^\d+[.)]\s*", "", t)
    return t.strip().strip(":").lower()


# ---------------------------------------------------------------------------
# Frontmatter -- a deliberately small parser for the shapes boot files use
# ---------------------------------------------------------------------------


def _scalar(raw: str) -> str:
    v = raw.strip()
    if v[:1] in ("'", '"'):
        q = v[0]
        end = v.find(q, 1)
        if end != -1:
            return v[1:end]
        return v[1:]
    # Strip a trailing ` # comment` only when unquoted.
    v = re.split(r"\s+#", v, maxsplit=1)[0]
    return v.strip()


def parse_frontmatter(text: str) -> Dict[str, Any]:
    """Top-level scalars, plus one level of nested mapping/list (enough for
    `soul:` / `capability_scope:`). Unknown shapes are ignored, never fatal."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    body: List[str] = []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        body.append(line)

    out: Dict[str, Any] = {}
    i = 0
    while i < len(body):
        line = body[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_\-]*):\s*(.*)$", line)
        if not m:
            i += 1
            continue
        key, rest = m.group(1), m.group(2)
        if rest.strip():
            out[key] = _scalar(rest)
            i += 1
            continue
        # Block: gather the indented region beneath it.
        i += 1
        block: List[str] = []
        while i < len(body):
            nxt = body[i]
            if nxt.strip() and not nxt[:1].isspace():
                break
            block.append(nxt)
            i += 1
        out[key] = _parse_block(block)
    return out


def _parse_block(block: List[str]) -> Any:
    items: List[str] = []
    mapping: Dict[str, Any] = {}
    pending: Optional[str] = None
    for line in block:
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("- "):
            val = _scalar(s[2:])
            if pending is not None:
                if isinstance(mapping.get(pending), list):
                    mapping[pending].append(val)
            else:
                items.append(val)
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_\-]*):\s*(.*)$", s)
        if m:
            k, rest = m.group(1), m.group(2)
            if rest.strip():
                mapping[k] = _scalar(rest)
                pending = None
            else:
                mapping[k] = []
                pending = k
    if mapping:
        return mapping
    return items


# ---------------------------------------------------------------------------
# Section extraction
# ---------------------------------------------------------------------------


def _is_entry_section_heading(heading_text: str) -> bool:
    """True for a `§` heading that opens one of the unified entry's OWN sections
    (`## §Soul`, `## §Boot-Extension`, ...), and false for any other `§` heading,
    such as a soul letter's own `## §0 — Who You Are`."""
    t = heading_text.strip()
    return t.startswith("§") and _norm_title(t) in UNIFIED_ENTRY_SECTIONS


def extract_section(text: str, titles: Tuple[str, ...]) -> Optional[Tuple[str, str]]:
    """Return (matched heading line, body) for the BEST heading whose
    normalized title is in `titles`.

    Best, not first, and the difference is a false pass caught by the live
    sweep before this shipped: a unified entry carries `## 1. IDENTITY` inside
    `§Charter` at line 55 and the real `## §Soul` at line 159, so a
    first-match rule reported six of this studio's agents as souls-loaded
    while handing them their charter's identity paragraph instead. Ranking is
    (a) position in `titles` -- "soul" outranks "identity" -- then (b) a
    `§`-prefixed section marker outranks a plain heading of the same title.

    Terminator rule, equally load-bearing on real substrate. A `§`-prefixed
    heading that is one of a UNIFIED ENTRY'S OWN sections (`## §Soul`,
    `## §Boot-Extension`, ... : `UNIFIED_ENTRY_SECTIONS`) ends only at the next
    heading that opens another of those, never at any `§` heading. Argus's
    `## §Soul` opens with an `# This Is Who We Are` two lines in; the obvious
    "next heading of any shallower level" rule reports his 7.8k-char soul as
    empty. The opposite mistake, "any `§` heading ends it" (this function until
    f0150ae5e8ce), reported Cosmo's soul as 390 characters of about 10,000,
    because a soul letter numbers its own sections `## §0` to `## §7+`; a
    MindBridge boot printed `soul: LOADED` over 167 of 12,353 characters.
    Any OTHER `§` section (a work record's `## §Intent`, which work_view
    reads) keeps the any-`§`-heading rule. A plain heading (a charter's
    `## Identity`) ends at the next heading of the same or shallower level.

    An entry may carry the same section marker twice, a wrapper and then the
    letter's own heading (`## §Soul` ... `## §Soul`). Each ends at the next,
    so the first is the wrapper alone; every section with the best title is
    joined, in order, so nothing authored under the heading is dropped.

    Lines end at "\\n" only (`_split_lines`), so a body keeps every other byte
    and a line separator inside a line never opens a heading.
    """
    lines = _split_lines(text)
    cands: List[Tuple[int, int, int, int, bool]] = []
    for idx, line in enumerate(lines):
        m = HEADING.match(line)
        if not m:
            continue
        title = _norm_title(m.group(2))
        if title not in titles:
            continue
        marker = m.group(2).strip().startswith("§")
        cands.append((titles.index(title), 0 if marker else 1, idx, len(m.group(1)), marker))
    if not cands:
        return None
    best = min(cands, key=lambda c: c[:3])
    # The new terminator and the join apply ONLY to a unified entry's own
    # sections. Any other `§` section keeps the any-`§`-heading rule it always
    # had: a work record's `## §Intent` still ends at its `## §Thesis`, and
    # work_view reads it that way (the first version of this change ran every
    # `§` section to the end of the record, caught by diffing old against new
    # over 3,000 work records).
    entry_scoped = best[4] and titles[best[0]] in UNIFIED_ENTRY_SECTIONS
    if entry_scoped:
        # Same title, same marker class: every one of them is the section.
        starts = [c for c in cands if c[0] == best[0] and c[1] == best[1]]
    else:
        starts = [best]

    bodies: List[str] = []
    for cand in starts:
        start, level, is_section_marker = cand[2], cand[3], cand[4]
        end = len(lines)
        for idx in range(start + 1, len(lines)):
            m = HEADING.match(lines[idx])
            if not m:
                continue
            if is_section_marker:
                ends_here = (
                    _is_entry_section_heading(m.group(2))
                    if entry_scoped
                    else m.group(2).strip().startswith("§")
                )
                if ends_here:
                    end = idx
                    break
            elif len(m.group(1)) <= level:
                end = idx
                break
        body = "\n".join(lines[start + 1 : end]).strip()
        if body:
            bodies.append(body)
    return lines[starts[0][2]], "\n\n".join(bodies)


def _is_redirect_stub(body: str) -> bool:
    """Talos's `§Soul` is three lines saying the soul is inline in
    `§Boot-Extension`. Reporting that stub as a loaded soul is a false pass."""
    if len(body) > 400:
        return False
    low = body.lower()
    return "boot-extension" in low and (
        "no separate soul" in low or "authored inline" in low
    )


# ---------------------------------------------------------------------------
# Placeholders
# ---------------------------------------------------------------------------


def find_placeholders(
    text: str, soul_block: Optional[Dict[str, Any]] = None
) -> List[str]:
    hits: List[str] = []
    for marker in PLACEHOLDER_MARKERS:
        if marker in text:
            hits.append(marker)
    if isinstance(soul_block, dict):
        for key, val in soul_block.items():
            vals = val if isinstance(val, list) else [val]
            for v in vals:
                if isinstance(v, str) and BRACKETED_SCALAR.match(v.strip()):
                    hits.append("soul.{}".format(key))
                    break
    return sorted(set(hits))


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------

STATUS_RESOLVED = "resolved"
STATUS_PLACEHOLDER = "resolved_placeholder"
STATUS_SHORT = "resolved_short"
STATUS_NOT_RESOLVED = "not_resolved"
STATUS_NOT_COMMISSIONED = "not_commissioned"
STATUS_NO_ACTIVATION = "no_activation_file"


@dataclass
class Resolution:
    agent: str
    status: str
    shape: Optional[str] = None
    source: Optional[str] = None
    section: Optional[str] = None
    text: str = ""
    placeholders: List[str] = field(default_factory=list)
    tried: List[Tuple[str, str]] = field(default_factory=list)
    activation_file: Optional[str] = None

    @property
    def loaded(self) -> bool:
        return self.status in (STATUS_RESOLVED, STATUS_PLACEHOLDER, STATUS_SHORT)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent": self.agent,
            "status": self.status,
            "shape": self.shape,
            "source": self.source,
            "section": self.section,
            "chars": len(self.text),
            "placeholders": self.placeholders,
            "tried": ["{}: {}".format(s, w) for s, w in self.tried],
            "activation_file": self.activation_file,
        }


def find_activation_file(vault_root: Path, slug: str) -> Optional[Path]:
    folder = Path(vault_root) / "agents" / slug
    for spelling in ACTIVATION_SPELLINGS:
        cand = folder / spelling.format(slug=slug)
        if cand.is_file():
            return cand
    return None


def _read(path: Path) -> Optional[str]:
    """The file's own bytes as text. Path.read_text translates "\\r\\n" and a lone "\\r" to "\\n", which rewrote
    a verbatim text before the boot view saw a byte (task f015f9f14609, A209's event 2150 and Metis's AC8
    probe at 293c42166); reading bytes and decoding them keeps every one. A file that is not UTF-8 raises
    UnicodeDecodeError, as read_text did."""
    try:
        return path.read_bytes().decode("utf-8")
    except OSError:
        return None


def governed_record(root: Path, uid: Any, home: str) -> Tuple[Optional[Path], str, Optional[str]]:
    """(path, Studio-relative name, problem) for the record carrying `uid` in `home`.

    v1.106 item 7 (task f01566e2bc2a): a record may be named `<slug>-<uid>.md`, so
    the governed resolver answers first, and the bare `<home>/<uid>.md` stays the
    answer when it finds nothing, so a file that boots today still boots. Two files
    claiming the uid (a half-done rename) choose neither: the path is None, and
    `problem` says which files claim the uid, for the caller to report.
    """
    root = Path(root)
    bare = "{}/{}.md".format(home, uid)
    try:
        from lib import governed_path
    except ImportError:  # a partial toolchain reads the bare name, as before
        return root / bare, bare, None
    try:
        found = governed_path.resolve_governed_path(str(uid), root, home=home)
    except governed_path.AmbiguousGovernedPath as exc:
        return None, bare, str(exc)
    except (governed_path.UnsafeGovernedPath, governed_path.FrontmatterTooLong):
        found = None
    if found is None:
        return root / bare, bare, None
    rel = found.relative_to(root.resolve()).as_posix()
    return root / rel, rel, None


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def resolve_soul(vault_root: Path, slug: str) -> Resolution:
    """Resolve `slug`'s soul from files on disk. Never raises for a missing or
    malformed file; every dead end becomes a named `tried` entry the caller
    prints, so an unresolved soul says WHICH shapes were attempted and why each
    failed rather than going quiet."""
    root = Path(vault_root)
    act_path = find_activation_file(root, slug)
    if act_path is None:
        return Resolution(
            agent=slug,
            status=STATUS_NO_ACTIVATION,
            tried=[
                (
                    "activation",
                    "no {} under agents/{}/".format(
                        " / ".join(s.format(slug=slug) for s in ACTIVATION_SPELLINGS),
                        slug,
                    ),
                )
            ],
        )

    act_text = _read(act_path) or ""
    fm = parse_frontmatter(act_text)
    act_rel = _rel(act_path, root)
    tried: List[Tuple[str, str]] = []

    # An uncommissioned placeholder has no soul BY DESIGN. Alarming on a
    # healthy declared state is how a founder learns to stop reading alarms.
    if str(fm.get("placeholder", "")).lower() == "true" or str(
        fm.get("current_agent_status", "")
    ).lower() in ("not-commissioned", "not_commissioned"):
        return Resolution(
            agent=slug,
            status=STATUS_NOT_COMMISSIONED,
            activation_file=act_rel,
            tried=[
                ("placeholder", "activation declares an uncommissioned placeholder")
            ],
        )

    # --- Shape A -----------------------------------------------------------
    agent_uid = fm.get("agent_uid")
    if agent_uid:
        entry, entry_rel, problem = governed_record(root, agent_uid, "vault/agents")
        text = None if problem else _read(entry)
        if problem:
            tried.append(("A", "agent_uid: {} -> {}".format(agent_uid, problem)))
        elif text is None:
            tried.append(
                (
                    "A",
                    "agent_uid: {} -> {} is unreadable/absent".format(
                        agent_uid, entry_rel
                    ),
                )
            )
        else:
            found = extract_section(text, SOUL_TITLES)
            if found is None:
                tried.append(
                    ("A", "{} has no §Soul section".format(entry_rel))
                )
            else:
                heading, body = found
                section = heading.strip()
                if _is_redirect_stub(body):
                    alt = extract_section(text, ("boot-extension",))
                    if alt and alt[1].strip():
                        heading, body = alt
                        section = "{} (via §Soul redirect)".format(alt[0].strip())
                if body.strip():
                    return Resolution(
                        agent=slug,
                        status=(
                            STATUS_SHORT
                            if len(body.strip()) < SOUL_MIN_CHARS
                            else STATUS_RESOLVED
                        ),
                        shape="A",
                        source=entry_rel,
                        section=section,
                        text=body,
                        placeholders=find_placeholders(body),
                        tried=tried,
                        activation_file=act_rel,
                    )
                tried.append(
                    ("A", "§Soul in {} is empty".format(entry_rel))
                )
    else:
        tried.append(("A", "activation declares no agent_uid:"))

    # --- Shape C -----------------------------------------------------------
    # The three-file end-user standard. This is the row that was missing.
    charter_file = fm.get("charter_file")
    if charter_file:
        cpath = root / str(charter_file)
        ctext = _read(cpath)
        if ctext is None:
            tried.append(
                ("C", "charter_file: {} is unreadable/absent".format(charter_file))
            )
        else:
            res = _from_charter(
                slug, ctext, str(charter_file), "C", act_rel, tried
            )
            if res is not None:
                return res
    else:
        tried.append(("C", "activation declares no charter_file:"))

    # --- Shape D -----------------------------------------------------------
    # Live in this studio (silas, jules): the charter is a governed vault entry
    # addressed by uid, and silas's soul is `## 4. SOUL` inside it.
    charter_uid = fm.get("charter_uid")
    if charter_uid:
        cpath, rel, problem = governed_record(root, charter_uid, "vault/files")
        ctext = None if problem else _read(cpath)
        if problem:
            tried.append(("D", "charter_uid: {} -> {}".format(charter_uid, problem)))
        elif ctext is None:
            tried.append(
                ("D", "charter_uid: {} -> {} is unreadable/absent".format(charter_uid, rel))
            )
        else:
            res = _from_charter(slug, ctext, rel, "D", act_rel, tried)
            if res is not None:
                return res
    else:
        tried.append(("D", "activation declares no charter_uid:"))

    # --- Shape B -----------------------------------------------------------
    soul_letter = fm.get("soul_letter")
    if not soul_letter:
        ext_text = _read(root / "agents" / slug / "agent-boot.extension.md")
        if ext_text is not None:
            soul_letter = parse_frontmatter(ext_text).get("soul_letter")
    if soul_letter:
        stext = _read(root / str(soul_letter))
        if stext is None:
            tried.append(
                ("B", "soul_letter: {} is unreadable/absent".format(soul_letter))
            )
        elif stext.strip():
            return Resolution(
                agent=slug,
                status=STATUS_RESOLVED,
                shape="B",
                source=str(soul_letter),
                section="(whole file)",
                text=stext,
                placeholders=find_placeholders(stext),
                tried=tried,
                activation_file=act_rel,
            )
        else:
            tried.append(("B", "soul_letter: {} is empty".format(soul_letter)))
    else:
        tried.append(("B", "no Tier-3 soul_letter: declared"))

    return Resolution(
        agent=slug,
        status=STATUS_NOT_RESOLVED,
        tried=tried,
        activation_file=act_rel,
    )


# ---------------------------------------------------------------------------
# Identity texts (f01592f200c8 step 1): what the boot view prints as Identity
# ---------------------------------------------------------------------------

#: The identity sections a boot delivers, in order. Everything else in an
#: identity file is withheld, and named, never dropped silently.
IDENTITY_SECTIONS = ("charter", "soul", "boot-extension")

_WITHHELD_REASONS = {
    "status-notes": "history: the current and predecessor generations' notes",
    "frontmatter": "lifecycle metadata, not instructions",
    "preamble": "the file's title and introduction",
    "redirect": "a redirect stub; its target is delivered as the Soul",
}


@dataclass
class IdentitySection:
    name: str          # "Charter", "Soul" or "Boot-Extension"
    source: str        # Studio-relative path the text was read from
    heading: str       # the heading it sits under, or a whole-file label
    text: str          # verbatim
    note: str = ""     # a stated fact about this text, e.g. a Soul redirect


@dataclass
class IdentityTexts:
    agent: str
    status: str                    # resolve_soul's disposition of the soul
    shape: Optional[str] = None
    activation_file: Optional[str] = None
    sections: List[IdentitySection] = field(default_factory=list)
    withheld: List[Dict[str, Any]] = field(default_factory=list)
    absent: List[str] = field(default_factory=list)
    soul_redirect: bool = False
    tried: List[Tuple[str, str]] = field(default_factory=list)


def identity_texts(vault_root: Path, slug: str) -> IdentityTexts:
    """The agent's identity as the boot view prints it: Charter, Soul and
    Boot-Extension, each verbatim and each once, from the shape resolve_soul
    resolved. A Soul that redirects to the Boot-Extension is delivered once,
    as the Soul, with the redirect stated. Every other part of an identity file
    (Status-Notes, frontmatter, a preamble, a redirect stub, any other section)
    is listed in `withheld` with its path, line and bytes, so nothing leaves
    silently. A missing section is named in `absent`, never printed empty.

    NON-RECORDING (f01592f200c8 AC1): this reads files and writes nothing: no
    run journal, lineage, list, event or record. `tropo-boot-identity.py soul`
    is the recording path; f015718848cc is what happens when a read-shaped call
    writes. Like everything here it never raises for a missing file."""
    root = Path(vault_root)
    res = resolve_soul(root, slug)
    out = IdentityTexts(agent=slug, status=res.status, shape=res.shape,
                        activation_file=res.activation_file, tried=list(res.tried))
    if not res.loaded or not res.source:
        return out
    text = _read(root / res.source) or ""
    if res.shape == "A":
        _entry_texts(root, slug, res, text, out)
    elif res.shape in ("C", "D"):
        _charter_texts(root, slug, res, text, out)
    else:
        out.absent.append("Charter: a shape B agent declares a soul letter and no charter")
        out.sections.append(IdentitySection("Soul", res.source, "(whole file)", res.text))
        _extension_file(root, slug, out)
    return out


def _split_frontmatter(text: str) -> Tuple[str, str]:
    """(frontmatter including both fences, the rest). No frontmatter: ("", text). A fence ends at "\\n" or "\\r\\n":
    the file's own bytes are read (boot_identity._read), so a CRLF entry arrives with its carriage returns."""
    opening = _FENCE_OPEN.match(text)
    if opening:
        closing = _FENCE_CLOSE.search(text, opening.end())
        if closing:
            return text[: closing.end()], text[closing.end():]
    return "", text


def _withhold(out: IdentityTexts, source: str, part: str, line: int, raw: str,
              reason_key: Optional[str] = None) -> None:
    if not raw.strip():
        return
    key = reason_key or _norm_title(part)
    out.withheld.append({
        "source": source,
        "part": part,
        "line": line,
        "bytes": len(raw.encode("utf-8")),
        "reason": _WITHHELD_REASONS.get(key, "not an identity section"),
        "read": "{} line {}".format(source, line),
    })


def _entry_parts(text: str) -> Tuple[str, Tuple[int, str], List[Tuple[str, str, int, str]]]:
    """A unified entry cut into the parts that partition it, every byte in one:
    (frontmatter, (preamble line, preamble), [(title, heading text, line, raw)]),
    lines 1-based. Its own `## §` section headings are the cuts."""
    front, _ = _split_frontmatter(text)
    lines = _split_lines_kept(text)
    first = front.count("\n")
    starts = []
    for i in range(first, len(lines)):
        m = HEADING.match(lines[i].rstrip("\n"))
        if m and _is_entry_section_heading(m.group(2)):
            starts.append((i, m.group(2).strip()))
    preamble = "".join(lines[first: starts[0][0] if starts else len(lines)])
    parts = []
    for n, (i, heading) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        parts.append((_norm_title(heading), heading, i + 1, "".join(lines[i:end])))
    return front, (first + 1, preamble), parts


def _entry_texts(root: Path, slug: str, res: Resolution, text: str, out: IdentityTexts) -> None:
    """Shape A: a unified entry."""
    src = res.source or ""
    front, (pre_line, preamble), parts = _entry_parts(text)
    _withhold(out, src, "frontmatter", 1, front)
    _withhold(out, src, "preamble", pre_line, preamble)

    redirected = "via §Soul redirect" in (res.section or "")
    soul_heading = (res.section or "").replace(" (via §Soul redirect)", "").strip()
    m = HEADING.match(soul_heading)
    soul_in_own_section = bool(m) and _is_entry_section_heading(m.group(2))
    for title, heading, line, raw in parts:
        if title not in IDENTITY_SECTIONS:
            _withhold(out, src, heading, line, raw)
        elif title == "soul" and redirected:
            _withhold(out, src, heading, line, raw, "redirect")

    charter = extract_section(text, ("charter",))
    if charter and charter[1].strip():
        note = "" if soul_in_own_section else \
            "the soul resolved inside this text, at {}".format(soul_heading)
        out.sections.append(IdentitySection("Charter", src, charter[0].strip(), charter[1], note))
    else:
        out.absent.append("Charter: {} has no §Charter section".format(src))
    if soul_in_own_section:
        note = ""
        if redirected:
            out.soul_redirect = True
            note = ("§Soul in {} redirects to {}; that text is the soul, delivered here "
                    "once and not again as the Boot-Extension".format(src, soul_heading))
        out.sections.append(IdentitySection("Soul", src, soul_heading, res.text, note))
    if redirected:
        return
    ext = extract_section(text, ("boot-extension",))
    if ext and ext[1].strip():
        out.sections.append(IdentitySection("Boot-Extension", src, ext[0].strip(), ext[1]))
    else:
        _extension_file(root, slug, out)


def _soul_block(front: str) -> Tuple[int, str]:
    """(1-based line, raw text) of the `soul:` block inside a frontmatter, or (0, ""). The block
    is delivered verbatim as the Soul, so its lines end at "\\n" only."""
    lines = _split_lines_kept(front)
    for i, line in enumerate(lines):
        if re.match(r"^soul:\s*(#.*)?$", line.rstrip("\n")):
            j = i + 1
            while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
                j += 1
            return i + 1, "".join(lines[i:j])
    return 0, ""


def _charter_texts(root: Path, slug: str, res: Resolution, text: str, out: IdentityTexts) -> None:
    """Shapes C and D: a charter. Its body is the Charter, its `soul:` frontmatter
    block is the Soul, and the rest of its frontmatter is withheld."""
    src = res.source or ""
    front, body = _split_frontmatter(text)
    line, block = _soul_block(front)
    _withhold(out, src, "frontmatter", 1, front.replace(block, "", 1) if block else front)
    ext = extract_section(body, ("boot-extension",))
    if body.strip():
        notes = []
        if not block:
            notes.append("the soul resolved inside this text, at {}".format(res.section))
        if ext and ext[1].strip():
            notes.append("its {} is part of this text".format(ext[0].strip()))
        out.sections.append(IdentitySection("Charter", src, "(whole file after frontmatter)",
                                            body, "; ".join(notes)))
    else:
        out.absent.append("Charter: {} has no body".format(src))
    if block:
        out.sections.append(IdentitySection(
            "Soul", src, "soul: frontmatter block (line {})".format(line), block))
    if not (ext and ext[1].strip()):
        _extension_file(root, slug, out)


def _extension_file(root: Path, slug: str, out: IdentityTexts) -> None:
    """The Tier-3 file `agents/<slug>/agent-boot.extension.md`, whole, when the
    identity file itself carries no Boot-Extension (boot_reads' last candidate)."""
    rel = "agents/{}/agent-boot.extension.md".format(slug)
    ext_text = _read(root / rel)
    if ext_text is not None and ext_text.strip():
        out.sections.append(IdentitySection("Boot-Extension", rel, "(whole file)", ext_text))
    else:
        out.absent.append("Boot-Extension: none in the identity file, and {} is {}".format(
            rel, "empty" if ext_text is not None else "absent"))


def _from_charter(
    slug: str,
    ctext: str,
    rel: str,
    shape: str,
    act_rel: str,
    tried: List[Tuple[str, str]],
) -> Optional[Resolution]:
    """A charter carries identity in TWO places and both are real substrate:
    the structured `soul:` frontmatter block that
    `vault/templates/tropo-executive-charter.template.md` guarantees, and a
    `## Identity` / `## N. SOUL` body section. Read the frontmatter block
    FIRST -- it is a machine-readable declaration in the file we already have
    open, so a founder who renames a heading does not lose their agent's soul."""
    cfm = parse_frontmatter(ctext)
    soul_block = cfm.get("soul") if isinstance(cfm.get("soul"), dict) else None
    found = extract_section(ctext, SOUL_TITLES)

    parts: List[str] = []
    sections: List[str] = []
    if soul_block:
        parts.append(
            "soul: (frontmatter)\n"
            + json.dumps(soul_block, indent=2, ensure_ascii=False)
        )
        sections.append("soul: frontmatter block")
    if found and found[1].strip() and not _is_redirect_stub(found[1]):
        parts.append(found[0] + "\n" + found[1])
        sections.append(found[0].strip())

    if not parts:
        tried.append(
            (
                shape,
                "{} has neither a soul: frontmatter block nor a body section titled {}".format(
                    rel, "/".join(SOUL_TITLES)
                ),
            )
        )
        return None

    text = "\n\n".join(parts)
    placeholders = find_placeholders(text, soul_block)
    return Resolution(
        agent=slug,
        status=STATUS_PLACEHOLDER if placeholders else STATUS_RESOLVED,
        shape=shape,
        source=rel,
        section=" + ".join(sections),
        text=text,
        placeholders=placeholders,
        tried=tried,
        activation_file=act_rel,
    )
