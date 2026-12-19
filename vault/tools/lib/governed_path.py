#!/usr/bin/env python3
"""Governed filenames and index-free UID resolution (dev-spec 74f85939).

A governed Markdown file is named `<slug>-<uid>.md` when it has a usable title
and `<uid>.md` when it does not. The UID is always the anchored suffix; the slug
in front of it is decoration for humans and markdown viewers, and nothing may
treat it as identity.

WHY RESOLUTION IS A DIRECTORY SCAN AND NEVER THE INDEX.

The boot digest has promised for months that "the UID is the address, so renames
never break links." For a markdown relative link that is false: the FILENAME is
the address, so a retitle breaks every inbound link. This module is what makes
the promise true — it finds a file by its UID whatever the slug in front of it
says, so a rename costs nothing.

Doing that through the index would be the wrong trade. On 2026-08-07 this
studio's index refused every write for hours (P0 254a360b); if opening a
governed file had required it, there would have been no vault left to repair it
with. So resolution reads directories, and both the suite and `tropo-validate`
enforce that this file imports nothing from the index.

THE NAME PROPOSES; THE FRONTMATTER DECIDES. Every candidate — literal, exact
`<uid>.md`, or anchored `<slug>-<uid>.md` — must declare the requested UID in
valid CLOSED frontmatter before it is returned. A filename is a claim, and the
one place a governed file states its own identity is its frontmatter.
(Argus A145 review, 2026-08-08: the exact-match path skipped this and was a P0.)

RESOLUTION IS PATH-CONTAINED. UID shape is validated, `home` must be a declared
governed home, and every candidate is canonicalized and confirmed to sit inside
the home it was found in. Symlinks that escape are refused. Platform routes will
pass user-controlled identifiers into this function, and without containment
that is a local-file-disclosure surface rather than a resolver.

The TypeScript adapter at tropo-app/lib/governed-path.ts implements the same
observable behaviour. Neither is the other's oracle: both execute
vault/tools/tests/fixtures/governed-path-vectors.json.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
import unicodedata
from pathlib import Path
from typing import NamedTuple

#: Every governed home with an active writer. Existing files never move; these
#: are the directories a UID may be found in, and the only values `home` accepts.
GOVERNED_HOMES: tuple[str, ...] = (
    "vault/files",
    "vault/agents",
    "vault/playbooks",
    "vault/skills",
    "vault/session-agents",
)

SLUG_MAX = 60

#: Latin-script letters outside a-z, as inclusive code point ranges (f015224bcb77; completed for Metis G151's
#: correction 3, where MᶜDonald slugged to "mdonald"). The table is every code point whose Unicode Script property
#: is Latin in Scripts.txt of LATIN_RANGES_UNICODE, less ASCII A-Z and a-z. Each row is a run of consecutive Latin
#: code points inside one Unicode block, so no row spans a code point of another script: Greek U+1D26-1D2A,
#: U+1D5D-1D61, U+1D66-1D6A and U+1DBF and Cyrillic U+1D2B and U+1D78 sit between the Phonetic Extensions rows,
#: Greek U+AB65 inside Latin Extended-E, and the Common signs × and ÷ inside Latin-1. Script, not
#: Script_Extensions: Common letters (U+02B9 modifier prime, mathematical and circled letters) are not Latin.
#:
#: Membership alone decides, with no letter-category test. Every row is Latin by construction, so a category test
#: adds nothing, and it would read a letter newer than the interpreter's Unicode data (Python 3.9 carries 13.0) as
#: unassigned and drop it, where the TypeScript twin, on newer data, would void the slug.
#:
#: A table and not a script lookup because Python's unicodedata has no Script property. Written out once,
#: identically, in tropo-app/lib/governed-path.ts and declared again in the vector file as `latin_letter_ranges`,
#: with its source in `latin_letter_ranges_source`; each suite asserts they agree, and the TypeScript suite (GP1-m)
#: checks the table against its runtime's own Script property.
LATIN_RANGES_UNICODE = "17.0.0"
LATIN_RANGES: tuple[tuple[int, int], ...] = (
    (0x00AA, 0x00AA), (0x00BA, 0x00BA),                    # Latin-1 Supplement: the ordinal indicators
    (0x00C0, 0x00D6), (0x00D8, 0x00F6), (0x00F8, 0x00FF),  # Latin-1 Supplement letters, not × or ÷
    (0x0100, 0x017F),                                      # Latin Extended-A
    (0x0180, 0x024F),                                      # Latin Extended-B
    (0x0250, 0x02AF),                                      # IPA Extensions
    (0x02B0, 0x02B8), (0x02E0, 0x02E4),                    # Spacing Modifier Letters, the Latin ones
    (0x1D00, 0x1D25), (0x1D2C, 0x1D5C), (0x1D62, 0x1D65), (0x1D6B, 0x1D77), (0x1D79, 0x1D7F),  # Phonetic Extensions
    (0x1D80, 0x1DBE),                                      # Phonetic Extensions Supplement (U+1D9C of MᶜDonald)
    (0x1E00, 0x1EFF),                                      # Latin Extended Additional
    (0x2071, 0x2071), (0x207F, 0x207F), (0x2090, 0x209C),  # Superscripts and Subscripts, the Latin letters
    (0x212A, 0x212B), (0x2132, 0x2132), (0x214E, 0x214E),  # Letterlike Symbols: Kelvin, Angstrom, turned F
    (0x2160, 0x2188),                                      # Number Forms: the Roman numerals
    (0x2C60, 0x2C7F),                                      # Latin Extended-C
    (0xA722, 0xA787), (0xA78B, 0xA7DC), (0xA7F1, 0xA7FF),  # Latin Extended-D
    (0xAB30, 0xAB5A), (0xAB5C, 0xAB64), (0xAB66, 0xAB69),  # Latin Extended-E
    (0xFB00, 0xFB06),                                      # Alphabetic Presentation Forms: the Latin ligatures
    (0xFF21, 0xFF3A), (0xFF41, 0xFF5A),                    # Halfwidth and Fullwidth Forms: fullwidth Latin
    (0x10780, 0x10785), (0x10787, 0x107B0), (0x107B2, 0x107BA),  # Latin Extended-F
    (0x1DF00, 0x1DF1E), (0x1DF25, 0x1DF2A),                # Latin Extended-G
)

#: Portable, fail-closed. Writers consult it; resolvers never do.
FLAG_PATH = ".tropo-studio/readable-filenames.json"

#: Whitespace is enumerated rather than delegated to `\s`, because the two
#: languages disagree about it. Python's `\s` matches U+0085 (NEL); JavaScript's
#: also matches U+FEFF. `str.strip()` and `String.trim()` differ again. Any of
#: those divergences would make one adapter slug a title differently from the
#: other while both suites stayed green on every ASCII vector — so the class is
#: written out once, identically, in both files. (Argus A145 review.)
_WS = r"[ \t\n\r\f\v\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff]"

_TO_HYPHEN = re.compile(rf"(?:{_WS}|_)+")
_DROP = re.compile(r"[^a-z0-9-]+")
_COLLAPSE = re.compile(r"-{2,}")

#: A UID is an identifier, never a path fragment. This shape admits bare hex and
#: federated `<studio>-<hex>` and admits no separator, dot, or traversal.
_UID_OK = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$")
_UID_MAX = 64

#: How many BYTES an identity read takes while looking for the closing fence
#: (f0151743324e). Identity comes from closed frontmatter only, and each fixed
#: window before this was outgrown by a real spec: 8 KB (Metis's Gap-1 trace,
#: 2026-08-31), then 64 KB (C3's 70.8 KB test-spec, 72 behavior rows,
#: 2026-09-28), while the index read both. The same in the TypeScript adapter.
FRONTMATTER_CEILING = 1 << 20


class FrontmatterTooLong(Exception):
    """A `---` block still open at FRONTMATTER_CEILING bytes. Its identity was
    not read, so the answer is "unknown", never "absent": None would tell a
    resolver that no such record exists. Deliberately not a ValueError or an
    OSError, which callers turn into None."""


# --------------------------------------------------------------------------- #
# The shape authority (3d430852; width flexibility f015b5322af8).
#
# History is append-only: existing identities remain first-class forever.
# The last entry controls new mints; every entry remains readable. A future
# width change also needs the kernel/TypeScript parity gates to pass before
# rollout. This change leaves the production width at 12.
# --------------------------------------------------------------------------- #

MINT_HEX_HISTORY: tuple[int, ...] = (8, 12)
MINT_HEX_LEN = MINT_HEX_HISTORY[-1]
UID_SHAPES: frozenset[int] = frozenset(MINT_HEX_HISTORY)

_BARE_HEX_RE = re.compile(r"^[0-9a-f]+$")


def uid_shape(uid: str) -> int | None:
    """Which governed flat-hex shape a UID takes, or None.

    Federated `studio-hex` identities resolve through the anchored-suffix rule
    (the hex tail carries the shape), so they are handled by
    `parse_anchored_uid`, not by this predicate.
    """
    if not isinstance(uid, str) or not _BARE_HEX_RE.fullmatch(uid):
        return None
    return len(uid) if len(uid) in UID_SHAPES else None


#: The governed-uid HEX PATTERN, derived from UID_SHAPES rather than written.
#: For the regex sites that must capture a uid inside a larger expression and
#: therefore cannot call ``is_governed_uid_shape``. Interpolate this instead of
#: typing a length -- a regex site is still a reader of the shape fact, and the
#: whole point of the authority is that the fact has exactly one home.
#:
#: THIS IS FOR EXTRACTION, NOT ADMISSION: use it to find uid-shaped text
#: inside a larger document (a frontmatter field, a log line, a directory
#: name) where a false positive is safe because the caller validates the
#: captured value downstream. Its case-insensitive ``[0-9a-fA-F]`` is
#: correct for that job. Never use it to DECIDE whether a value already in
#: hand is a governed uid -- that is admission, and admission belongs to
#: ``is_governed_uid_shape`` below, whose exact (lowercase-only) match a
#: case-mismatched uid must fail. Added 2026-09-01 by talos-t58, after two
#: admission sites that had wrongly reused this pattern instead of the
#: predicate each resolved an uppercase uid to a real file via a case-
#: insensitive filesystem -- confirmed live, not theoretical (argus-a166's
#: release-gate negative-control ask).
#:
#: Added 2026-09-01 by argus-a165, after tropo-lineage.py was found carrying
#: ``[0-9a-fA-F]{8}`` in resolve_entry(): any agent minted after the Stage B flip
#: has a composite agent_uid, so resolve_entry returned None and the lineage tool
#: could not find that agent's own identity entry at all. Cal and Darin are
#: minted exactly that way at genesis.
UID_HEX_PATTERN = "|".join(
    "[0-9a-fA-F]{%d}" % n for n in sorted(UID_SHAPES, reverse=True)
)

def is_governed_uid_shape(uid: str) -> bool:
    """Accepts-both: the predicate every enumerated reader, gate, and writer
    routes through from Stage A. Local hex-length literals die here.

    THIS IS FOR ADMISSION, NOT EXTRACTION: call it to decide whether a value
    already in hand IS a governed uid -- an identity check, a dict-key
    lookup, a file resolution. Its exact (lowercase-only) match is the
    point: a case-mismatched value must fail here, never be treated as the
    same identity as its real lowercase-minted form. Use UID_HEX_PATTERN
    above instead when the job is finding uid-shaped text inside a larger
    document; its looser, case-insensitive match is correct there because a
    false positive gets validated downstream, which admission cannot afford.
    """
    return uid_shape(uid) is not None


def is_legacy_uid(uid: str) -> bool:
    """The legacy 8-hex shape — first-class forever, never migrated."""
    return uid_shape(uid) == 8


def new_uid_is_valid_shape(uid: str) -> bool:
    """What a FRESHLY MINTED uid must satisfy: the current generation shape.
    Stage A this equals legacy (len == MINT_HEX_LEN == 8); Stage B it is 12.
    Existing records never pass through this gate — only new mints do."""
    return (isinstance(uid, str) and _BARE_HEX_RE.fullmatch(uid) is not None
            and len(uid) == MINT_HEX_LEN)


# --------------------------------------------------------------------------- #
# The composite split (3d430852 Stage B; active since 2026-08-31).
#
# At the 12-hex flip every new governed mint becomes COMPOSITE: the
# studio-identity manifest's 4-hex mint_prefix concatenated with 8 random
# local hex, NO separator (shape-amended 2026-08-30, Mike-authorized; ADR-067
# amended to match). The prefix is ISSUED once at genesis and READ from the
# manifest at every mint — a studio must never self-assign a random prefix
# (Metis-ruled; refuse-if-absent is the caller's contract, enforced in
# tropo-mint-id.py where the manifest read lives). Existing 8-hex UIDs are
# untouched and first-class forever.
# --------------------------------------------------------------------------- #

#: The issued prefix stays fixed when the local random portion grows.
COMPOSITE_PREFIX_HEX_LEN = 4


def is_composite_mint_prefix(prefix: str) -> bool:
    """Exactly 4 lowercase hex — the only prefix shape a composite mint
    accepts. The issued prefix has a fixed width; future generation widths
    grow the local random portion without changing the Studio namespace."""
    return (isinstance(prefix, str)
            and _BARE_HEX_RE.fullmatch(prefix) is not None
            and len(prefix) == COMPOSITE_PREFIX_HEX_LEN)


def mint_is_composite() -> bool:
    """Every generation after the original flat-hex shape carries a prefix."""
    return MINT_HEX_LEN > MINT_HEX_HISTORY[0]


def composite_uid(mint_prefix: str, token_hex=None) -> str:
    """Issued prefix + random local hex, at the current mint width.

    The local portion must contain at least four whole bytes. Refuse partial
    configurations before asking for randomness; never round down an odd width.
    The caller reads the issued prefix from the Studio identity manifest.
    """
    local_hex_len = MINT_HEX_LEN - COMPOSITE_PREFIX_HEX_LEN
    if local_hex_len < 8 or local_hex_len % 2:
        raise RuntimeError(
            f"MINT_HEX_LEN {MINT_HEX_LEN} cannot mint a composite UID: "
            f"the {COMPOSITE_PREFIX_HEX_LEN}-hex prefix requires at least "
            "8 local hex characters and an even local width")
    if not is_composite_mint_prefix(mint_prefix):
        raise ValueError(
            f"mint_prefix {mint_prefix!r} is not the composite prefix shape "
            f"(exactly {COMPOSITE_PREFIX_HEX_LEN} lowercase hex)")
    th = token_hex if token_hex is not None else secrets.token_hex
    return mint_prefix + th(local_hex_len // 2)


def parse_anchored_uid(filename: str) -> tuple[str | None, str] | None:
    """Split a governed basename into (slug, uid); the uid is the anchored tail.

    `example-task-1a2b3c4d5e6f.md` -> ("example-task", "1a2b3c4d5e6f");
    `1a2b3c4d.md` -> (None, "1a2b3c4d"); anything whose anchored tail is not a
    governed shape -> None (a filename is a claim, and this refuses claims the
    authority does not recognize). THE NAME PROPOSES; THE FRONTMATTER DECIDES —
    callers must still frontmatter-confirm before treating the uid as identity
    (resolve_governed_path already does; rebuild's full-walk derivation will).
    """
    if not filename.endswith(".md"):
        return None
    stem = filename[:-3]
    if _BARE_HEX_RE.fullmatch(stem) and len(stem) in UID_SHAPES:
        return (None, stem)
    head, sep, tail = stem.rpartition("-")
    if sep and head and _BARE_HEX_RE.fullmatch(tail) and len(tail) in UID_SHAPES:
        return (head, tail)
    return None


def uid_of_record(path: Path | str, declared: object = None) -> str:
    """The uid a record answers to: what its header declares, else the name's anchored tail, else its stem. The header
    wins because a team-segment uid (`abcd-12345678`) is itself a valid uid whose name also reads as slug + uid."""
    if declared is not None and str(declared).strip():
        return str(declared).strip().strip("\"'")
    anchored = parse_anchored_uid(Path(path).name)
    return anchored[1] if anchored else Path(path).stem


def _validate_uid(uid: str) -> None:
    """The single UID gate, called by every public entry point in this module.

    It lived only in the resolver, so `governed_filename("../../secret", t)`
    happily returned `../../secret.md` and a writer would have created it.
    A validator on one of two doors is a validator on neither.
    (Argus A145 review, 2026-08-08.)
    """
    if not uid or len(uid) > _UID_MAX or not _UID_OK.match(uid):
        raise UnsafeGovernedPath(
            f"{uid!r} is not a UID shape. A UID identifies; it is never a path "
            f"fragment, and one carrying a separator or '..' is a traversal."
        )


class AmbiguousGovernedPath(Exception):
    """More than one file claims one UID.

    Raised rather than resolved. Every silent choice here attaches a wrong body
    to a right identity, and the reader has no way to notice. Ambiguity is
    across exact AND slugged shapes and across ALL searched homes: letting the
    bare name win, or the first home win, is a silent choice wearing a rule.
    """


class UnsafeGovernedPath(Exception):
    """The request or the candidate would leave the governed homes."""


def _fold_diacritics(text: str) -> str:
    """Canonical decomposition (NFD), then every combining mark (Unicode category M) removed: é is e,
    ü is u, ñ is n. Letters with no canonical decomposition (ł, ø, ß, æ) are left whole."""
    return "".join(ch for ch in unicodedata.normalize("NFD", text) if not unicodedata.category(ch).startswith("M"))


def _loses_a_latin_letter(text: str) -> bool:
    """True when `text` (lowercased and folded) holds a Latin-script character outside a-z, which the drop below
    would delete and leave a partial word behind. Latin is membership in LATIN_RANGES, the Script=Latin table; a-z
    are not in it, and neither are × and ÷."""
    for ch in text:
        code = ord(ch)
        if any(low <= code <= high for low, high in LATIN_RANGES):
            return True
    return False


def slug_from_title(title: str | None) -> str | None:
    """The human-readable half of a governed filename, or None if there isn't one.

    Lowercase; Latin diacritics fold to their base letter (NFD, then the combining marks go): José is
    jose, Zoë Müller is zoe-muller. Whitespace (explicit class above) and underscores become hyphens;
    anything outside [a-z0-9-] is DROPPED. Hyphens collapse and trim. Truncate to 60 characters at a word
    boundary, or hard-truncate when no boundary exists at or before 60.

    A title that still holds a Latin-script letter outside a-z after folding (ł, ø, ß, æ, the modifier letter
    in MᶜDonald, a Roman numeral, fullwidth Latin: none has a canonical decomposition to a-z) has NO slug and
    its file is named for its UID, because dropping the letter would leave a partial word that reads as a real
    one (Łukasz would be "ukasz", MᶜDonald "mdonald"). Letters of other scripts are dropped as before, so
    "日本語 Report 2026" keeps "report-2026": there the dropped part is plainly absent, not half of a word.
    A title with no Latin characters at all yields None and the file is named for its UID. A slug is a
    convenience, and a convenience that cannot be produced is absent, not approximated.

    Latin-script is LATIN_RANGES, the Script=Latin table of Scripts.txt (LATIN_RANGES_UNICODE), written out
    once identically in both adapters and declared again in the vector file, which each suite compares. The
    Unicode data for lowercasing and decomposition is the interpreter's own (Python 3.9: 13.0).

    No `.strip()` anywhere: whitespace has already become hyphens by then, and
    the hyphen trim below does the work identically in both languages.
    """
    if title is None:
        return None
    folded = _fold_diacritics(title.lower())
    if _loses_a_latin_letter(folded):
        return None
    slug = _COLLAPSE.sub("-", _DROP.sub("", _TO_HYPHEN.sub("-", folded))).strip("-")
    if not slug:
        return None
    if len(slug) > SLUG_MAX:
        head = slug[:SLUG_MAX]
        cut = head.rfind("-")
        slug = (head[:cut] if cut > 0 else head).strip("-")
    return slug or None


def governed_filename(uid: str, title: str | None) -> str:
    """`<slug>-<uid>.md`, or `<uid>.md` when the title yields no slug.

    The UID is appended whole. A federated `mbaz-b7c2d491` stays whole, because
    the anchored suffix IS the identity and truncating it to the final eight hex
    would make two studios' records collide by construction.
    """
    _validate_uid(uid)
    slug = slug_from_title(title)
    return f"{slug}-{uid}.md" if slug else f"{uid}.md"


def mint_basename(uid: str, title: str | None, studio_root: Path | str) -> str:
    """THE writer entry point: the basename a new governed file should take.

    This is the only place the flag and the filename rule meet. Writers call
    this rather than reading the flag themselves, so Phase 2 is one flag flip
    and not a hunt through every writer for a forgotten branch.
    """
    if readable_minting_enabled(studio_root):
        return governed_filename(uid, title)
    _validate_uid(uid)
    return f"{uid}.md"


def _reject_nonstandard(token: str):
    raise ValueError(f"non-standard JSON constant {token!r}")


def readable_minting_enabled(studio_root: Path | str) -> bool:
    """The one flag verdict, fail-closed: `read_readable_flag(root).enabled`.

    Missing, unreadable, malformed, or non-boolean all mean False. Writers
    consult this; resolvers never do, because a resolver that stopped
    understanding readable names when the flag went false would strand every
    file already minted under it — the flag disables MINTING, never resolution.
    """
    return read_readable_flag(studio_root).enabled


#: The switch's command, as a person or an agent runs it from the Studio folder.
FLAG_TOOL = "python3 vault/tools/tropo-readable-filenames.py"

#: Every state `read_readable_flag` names, in the order `status` documents them.
FLAG_STATES: tuple[str, ...] = (
    "absent", "on", "off", "legacy-on", "legacy-off", "future-schema", "malformed", "unreadable",
)

#: The states that warn (status, validate, mint-id). Not `absent`, `on`, `off`, or
#: `legacy-off`: the last is an owner's opt-out in the old form, and it means what it says.
FLAG_PROBLEM_STATES = frozenset({"legacy-on", "future-schema", "malformed", "unreadable"})

#: The states `enable` and `disable` refuse: the file holds something this version cannot
#: read, so writing over it would lose it. The owner moves it aside, or asks who set it.
FLAG_REFUSED_STATES = frozenset({"future-schema", "malformed", "unreadable"})

_BARE_NAMES = "new records are named by number only"


class FlagState(NamedTuple):
    """What the readable-filenames switch says, and why (task f01566e2bc2a, slice 5)."""

    #: The verdict writers act on: True only for state `on`. Exactly what the reader
    #: before this one returned, for every file (a test holds the two side by side).
    enabled: bool
    #: One of FLAG_STATES.
    state: str
    #: The switch file's path, whether or not it exists.
    path: str
    #: The state in plain words, with what it means for the owner's new records.
    reason: str
    #: The parsed JSON object, or None when there is none (absent, unreadable, malformed).
    raw: "dict | None"


def _schema_is_one(schema: object) -> bool:
    # Reject bool explicitly: `True == 1` in Python because bool subclasses
    # int, so a plain `== 1` accepts `schema_version: true` where TypeScript's
    # `=== 1` rejects it. That was a genuine divergence.
    #
    # But `type(schema) is int` would create a NEW one in the other direction.
    # JSON has a single number type, so `1.0` and `1` are the same value in
    # JavaScript and cannot be told apart there at all. Python can tell them
    # apart and TypeScript cannot, so the strictest rule BOTH languages can
    # actually implement is: a number equal to 1, and never a boolean.
    # (Argus A145 asked for an integer type check; caught by the 1.0 vector
    # failing in TypeScript, which is the shared-vector file doing its job.)
    return not isinstance(schema, bool) and isinstance(schema, (int, float)) and schema == 1


def read_readable_flag(studio_root: Path | str) -> FlagState:
    """THE parser of the readable-filenames switch: its verdict, its state, and why.

    One reader for every surface (the writers' verdict, `tropo-readable-filenames.py`,
    the boot status, the validator, the mint), so no two of them can read one file two
    ways. Fail-closed: only `on` (a JSON object, `schema_version` a number equal to 1 and
    never a boolean, `enabled` exactly true) enables. The other states tell apart what
    the old reader folded into one False, so a file that says on and reads as off can be
    named (the shipped skeleton's `{"enabled": true}` with no schema_version: legacy-on).

    Classification order: absent, unreadable, malformed (not UTF-8, not JSON, NaN or
    Infinity, not an object), future-schema (a `schema_version` present and not the
    number 1, before anything else in the file is judged, because a newer form may mean
    `enabled` differently), malformed (`enabled` present and not true or false), then
    on / off with schema_version 1, legacy-on / legacy-off without one. A missing
    `enabled` reads as off.
    """
    path = Path(studio_root) / FLAG_PATH

    def state(name: str, reason: str, raw: "dict | None" = None) -> FlagState:
        return FlagState(name == "on", name, str(path), reason, raw)

    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return state("absent", f"There is no switch file, so {_BARE_NAMES} (the default).")
    except OSError as exc:
        return state("unreadable", f"The switch file cannot be reached ({exc.strerror or exc}), "
                                   f"so it reads as off and {_BARE_NAMES}.")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return state("malformed", f"The switch file is not text (it is not UTF-8), so it reads as off "
                                  f"and {_BARE_NAMES}.")
    except IsADirectoryError:
        return state("unreadable", f"There is a folder where the switch file should be, so it reads as "
                                   f"off and {_BARE_NAMES}.")
    except PermissionError:
        return state("unreadable", f"The switch file is there but this account may not read it, so it "
                                   f"reads as off and {_BARE_NAMES}.")
    except OSError as exc:
        return state("unreadable", f"The switch file is there but cannot be read ({exc.strerror or exc}), "
                                   f"so it reads as off and {_BARE_NAMES}.")
    try:
        # parse_constant fires on NaN/Infinity, which json.loads accepts by
        # default in Python and rejects in JSON.parse. Left alone, the two
        # adapters would disagree about a malformed flag.
        raw = json.loads(text, parse_constant=_reject_nonstandard)
    except ValueError as exc:
        what = ("it uses NaN or Infinity, which JSON does not allow"
                if "non-standard JSON constant" in str(exc) else "it is not valid JSON")
        return state("malformed", f"The switch file cannot be read as a setting ({what}), so it reads "
                                  f"as off and {_BARE_NAMES}.")
    if not isinstance(raw, dict):
        kind = {list: "a list", str: "a string", bool: "true or false", type(None): "null"}.get(
            type(raw), "a number")
        return state("malformed", f"The switch file holds {kind}, not a setting, so it reads as off "
                                  f"and {_BARE_NAMES}.")
    if "schema_version" in raw and not _schema_is_one(raw["schema_version"]):
        shown = json.dumps(raw["schema_version"])
        return state("future-schema", f"The switch file has schema_version {shown}, a form this version "
                                      f"of Tropo does not read (a newer version may have written it), so "
                                      f"it reads as off and {_BARE_NAMES}.", raw)
    if "enabled" in raw and not isinstance(raw["enabled"], bool):
        shown = json.dumps(raw["enabled"])
        return state("malformed", f"The switch file's enabled is {shown}, not true or false, so it reads "
                                  f"as off and {_BARE_NAMES}.", raw)
    on = raw.get("enabled") is True
    if "schema_version" in raw:
        if on:
            return state("on", "The switch is on, so a new record with a title is named after it "
                               "(for example budget-review-<id>.md).", raw)
        if "enabled" not in raw:
            return state("off", f"The switch file does not say on, so {_BARE_NAMES}.", raw)
        return state("off", f"The switch is off, so {_BARE_NAMES}.", raw)
    if on:
        return state("legacy-on", f"The switch file says readable names are on, but this version reads "
                                  f"it as off because it has no schema_version (an older form), so "
                                  f"{_BARE_NAMES}.", raw)
    return state("legacy-off", f"The switch file says readable names are off, in an older form (no "
                               f"schema_version), so {_BARE_NAMES}.", raw)


def readable_flag_cures(flag: FlagState) -> "list[tuple[str, str]]":
    """The exact recovery commands for a problem state, as (command, what it does), run from
    the Studio folder; [] for every other state."""
    if flag.state not in FLAG_PROBLEM_STATES:
        return []
    if flag.state == "legacy-on":
        return [(f"{FLAG_TOOL} enable", "turn readable names on, as the file asks (they have not been on until now)"),
                (f"{FLAG_TOOL} disable", "keep them off, and make the file say so")]
    aside = f"mv -n {FLAG_PATH} {FLAG_PATH}.aside"
    return [(aside, "move the file aside (it is kept, not deleted)"),
            (f"{FLAG_TOOL} enable", "then turn readable names on"),
            (f"{FLAG_TOOL} disable", "or turn them off")]


def readable_flag_warning(flag: FlagState) -> "str | None":
    """One line for the boot status, the validator and the mint, or None when the state is
    not a problem. Names the file, says what the state means for new records, and gives the
    exact commands, addressed so an agent asks the owner and runs them on the owner's yes."""
    if flag.state not in FLAG_PROBLEM_STATES:
        return None
    if flag.state == "legacy-on":
        ask = (f"Ask the owner; on their yes run `{FLAG_TOOL} enable` to turn readable names on, as the file asks "
               f"(they have not been on until now), or `{FLAG_TOOL} disable` to keep them off and make the file say so.")
    else:
        who = ("Ask the person who set it, or update Tropo; if the owner wants this version to decide, "
               if flag.state == "future-schema" else "Nothing will overwrite it. Ask the owner; on their yes ")
        ask = (f"{who}move it aside with `mv -n {FLAG_PATH} {FLAG_PATH}.aside`, then run `{FLAG_TOOL} "
               f"enable` or `{FLAG_TOOL} disable`.")
    return f"{FLAG_PATH} ({flag.state}): {flag.reason} {ask} Check with `{FLAG_TOOL} status`."


class FrontmatterSplit(NamedTuple):
    """A file's closed frontmatter, and what follows it."""

    #: The text between the two fence lines, its lines joined by "\n", no fence lines in it.
    body: str
    #: Everything after the closing fence's three hyphens, byte for byte (it begins with that
    #: line's own ending), for a caller that rewrites the block and must keep the rest of the file.
    rest: str


def _fence_scan(raw: bytes) -> tuple:
    """(body, characters consumed through the closing fence) for `raw` bytes, or (None, None).

    THE fence rule, in one place (f0159e057c18). A fence is a line that is EXACTLY three hyphens: the
    first line opens the block and the next such line closes it. `----` does not open a block and
    `---junk` does not close one, and a `---` that sits INSIDE a line (a quoted scalar, a sentence, a
    table rule) is not a fence at all, which is the mistake `text.split("---", 2)` makes: it cuts at the
    first three hyphens anywhere, so a record whose frontmatter quotes `---` is read as a fragment.
    Only the first FRONTMATTER_CEILING bytes are read for the closing fence."""
    head = raw[:FRONTMATTER_CEILING].decode("utf-8", errors="replace")
    lines = head.splitlines()
    if not lines or lines[0].rstrip("\r") != "---":
        return None, None
    kept = head.splitlines(True)
    body: list[str] = []
    consumed = len(kept[0])
    for index in range(1, len(lines)):
        if lines[index].rstrip("\r") == "---":
            return "\n".join(body), consumed + len(lines[index])
        body.append(lines[index])
        consumed += len(kept[index])
    if len(raw) > FRONTMATTER_CEILING:
        raise FrontmatterTooLong(
            f"frontmatter exceeds {FRONTMATTER_CEILING} bytes without a closing "
            f"fence; its identity was not read")
    return None, None  # never closed: a truncated file, not frontmatter


def split_frontmatter(text: str) -> "FrontmatterSplit | None":
    """The closed frontmatter of `text` and the rest after it, or None; the text-level splitter.

    For a caller that already holds the text (a record it read, or one it has just rendered) and must not
    re-derive the fence. Same rule and same FRONTMATTER_CEILING behaviour as frontmatter_text, which is
    built on it: an unterminated block is None, and a block still open at the ceiling raises
    FrontmatterTooLong, because blindness must not read as an empty result."""
    body, consumed = _fence_scan(text.encode("utf-8", errors="replace"))
    if body is None:
        return None
    return FrontmatterSplit(body, text[consumed:])


def frontmatter_text(path: Path) -> str | None:
    """The text inside a file's CLOSED frontmatter block, or None.

    An unterminated `---` block is not frontmatter, it is a truncated or
    corrupt file, and reading identity out of one means trusting a fragment
    that may be mid-write. Refused rather than parsed.

    The read runs to the closing fence, up to FRONTMATTER_CEILING bytes
    (f0151743324e). A block that ends at end-of-file inside the ceiling is a
    fragment (None); a block still open AT the ceiling raises
    FrontmatterTooLong, because a reader that cannot see a real record's
    frontmatter must not report blindness as an empty result. The one fenced
    reader: the uid resolver below and any caller that pre-filters on a key
    (lib/roadmap's) read the block here, never out of a byte window. The fence
    rule itself is _fence_scan's, shared with split_frontmatter.
    """
    try:
        with path.open("rb") as handle:
            raw = handle.read(FRONTMATTER_CEILING + 1)
    except OSError:
        return None
    try:
        body, _consumed = _fence_scan(raw)
    except FrontmatterTooLong as exc:
        raise FrontmatterTooLong(f"{path}: {exc}") from None
    return body


def _frontmatter_uid(path: Path) -> str | None:
    """The declared UID from CLOSED frontmatter (frontmatter_text), or None."""
    block = frontmatter_text(path)
    if block is None:
        return None
    match = re.search(r"^uid:\s*['\"]?([^'\"\s]+)['\"]?\s*$", block, re.MULTILINE)
    return match.group(1) if match else None


def loads_as_number(uid: str) -> bool:
    """True for hex that some YAML reader takes for a number when it is bare.

    All digits (Python reads it in base 8 when it starts with 0 and uses only
    0 to 7), `0b` then 0s and 1s, and digits-e-digits (a number to the web app's
    reader). Not issued: many tools write an identifier without quotes.
    """
    return re.fullmatch(r"[0-9]+(?:e[0-9]+)?|0b[01]+", uid) is not None


#: Front-matter keys whose value is an identifier, never a quantity.
IDENTIFIER_KEYS = ("uid", "owner", "party_uid", "agent_uid", "agent_root_uid")


def identifiers_as_text(mapping: dict, block: str) -> dict:
    """Give back, as written, an identifier that YAML read as a number.

    An identifier made only of digits and written without quotes loads as an
    integer, and one starting with 0 loads as a base-8 integer, so str() of it
    has different digits. Only a value that loaded as a number, on a line
    holding one governed-uid shaped word, is replaced.
    """
    for key in IDENTIFIER_KEYS:
        if not isinstance(mapping.get(key), int):
            continue
        written = re.findall(
            rf"(?m)^{key}:[ \t]*([0-9a-f]+)[ \t]*(?:#[^\n]*)?\r?$", block)
        if len(written) == 1 and is_governed_uid_shape(written[0]):
            mapping[key] = written[0]
    return mapping


def _canonical(path: Path) -> Path | None:
    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError):
        return None


def _contained(candidate: Path, home: Path) -> bool:
    """Is the REAL candidate inside the REAL home?

    Resolved on both sides, so a symlink pointing out of the home fails here
    rather than handing back whatever it aimed at.
    """
    real_home, real_candidate = _canonical(home), _canonical(candidate)
    if real_home is None or real_candidate is None:
        return False
    return real_home == real_candidate or real_home in real_candidate.parents


def _homes(studio_root: Path, home: str | None) -> list[tuple[str, Path]]:
    """The governed homes that are real directories INSIDE the real Studio root.

    Checking that a candidate sits under its home is not enough if the home
    itself escaped: symlink `vault/files` at `/etc` and every candidate under
    it passes containment while every byte returned is outside the Studio. So
    the home is canonicalized first and must still be under the canonical root.
    (Argus A145 review, 2026-08-08 — P0-2, second half.)
    """
    if home is not None:
        if home not in GOVERNED_HOMES:
            raise UnsafeGovernedPath(
                f"{home!r} is not a governed home. Accepting an arbitrary "
                f"directory here turns a resolver into a file-disclosure API "
                f"the moment a route passes a user-supplied value."
            )
        wanted = (home,)
    else:
        wanted = GOVERNED_HOMES

    real_root = _canonical(studio_root)
    if real_root is None:
        return []
    homes: list[tuple[str, Path]] = []
    for rel in wanted:
        directory = studio_root / rel
        if not directory.is_dir():
            continue
        real_home = _canonical(directory)
        if real_home is None:
            continue
        # The home must BE the declared directory, not merely resolve to
        # somewhere under the root. "Under the root" still admits
        # `vault/files -> vault/agents`, which exposes every agent record as a
        # vault/files candidate and quietly merges two homes into one. A
        # governed home is a location, not a pointer to one.
        # (Argus A145 third review, 2026-08-08.)
        if real_home != real_root / rel:
            continue
        homes.append((rel, directory))
    return homes


class GovernedListing:
    """One listing per governed home, for a caller that resolves many UIDs in one run.

    `resolve_governed_path` lists every home once per UID. A boot packet resolves
    about 14,500 UIDs against a home of 5,800 files, and that listing was 56% of a
    148-second boot (task f015f142e521, profiled 2026-09-19). A listing replaces
    the glob and nothing else: every name it proposes is still checked for
    existence, closed-frontmatter identity and containment, and more than one
    survivor still raises.

    It is never older than the directories it describes. Before every use the
    resolver calls `current()`, which costs one `stat` per declared home: a
    create, a rename or a delete moves a home's mtime and its table is listed
    again; a home that appears, vanishes or is replaced (a new inode) sends every
    home back through `_homes`, so the is-a-real-directory-inside-the-Studio
    checks are made again and not remembered. So a file created after the first
    listing is found, a second file that comes to claim a UID still raises, and
    a home made later is searched (sa.skeptic 175 showed the first draft of this
    class failing the last two; both are tests now).

    A table listed too soon after its directory last changed is not trusted,
    because a clock tick can hide a second change inside it: two seconds when
    the mtime is a whole second (HFS+, FAT, ext3), twenty milliseconds when it
    is not (the kernel's coarse clock on Linux stamps in ticks of a few ms).
    """

    COARSE_SLACK_NS = 2_000_000_000
    FINE_SLACK_NS = 20_000_000

    def __init__(self, studio_root: Path | str) -> None:
        self.root = _canonical(Path(studio_root))
        self.homes: list[tuple[str, Path]] = []
        #: (rel, inode, mtime_ns) for every declared home, as of the last look
        self._seen: tuple | None = None
        #: directory -> (directory mtime, when it was listed, anchored-uid -> names)
        self._tables: dict[Path, tuple[int, int, dict[str, list[str]]]] = {}
        self.current()

    @staticmethod
    def _stat(path: Path):
        return os.stat(path)

    def _look(self) -> tuple:
        seen = []
        for rel in GOVERNED_HOMES:
            try:
                status = self._stat(self.root / rel)
                seen.append((rel, status.st_ino, status.st_mtime_ns))
            except OSError:
                seen.append((rel, None, None))
        return tuple(seen)

    def current(self) -> None:
        """Make the listing true of the disk as it is now: one stat per declared home."""
        if self.root is None:
            return
        seen = self._look()
        if self._seen is None or [row[:2] for row in seen] != [row[:2] for row in self._seen]:
            self.homes = _homes(self.root, None)
            self._tables.clear()
        else:
            mtimes = {self.root / rel: mtime for rel, _, mtime in seen}
            for directory, (stamp, listed_at, _) in list(self._tables.items()):
                slack = self.COARSE_SLACK_NS if stamp % 1_000_000_000 == 0 else self.FINE_SLACK_NS
                if mtimes.get(directory) != stamp or listed_at - stamp < slack:
                    del self._tables[directory]
        self._seen = seen

    def _table(self, directory: Path) -> dict[str, list[str]]:
        held = self._tables.get(directory)
        if held is None:
            # The mtime is read BEFORE the names, so a change that lands between
            # the two reads leaves a stamp older than the directory, and the
            # next `current()` lists it again.
            table: dict[str, list[str]] = {}
            try:
                stamp = self._stat(directory).st_mtime_ns
                names = [entry.name for entry in os.scandir(directory)]
            except OSError:
                return table  # unreadable now: propose nothing, hold nothing
            for name in names:
                if not name.endswith(".md"):
                    continue
                stem = name[:-3]
                # `<slug>-<uid>.md` with a non-empty slug, for every UID the
                # name could be anchoring: UIDs may carry hyphens themselves,
                # so each hyphen is a possible anchor. Same names the glob
                # `*-<uid>.md` with its length guard would return: a hyphen at
                # position 0 is an empty slug, which that guard refuses.
                for index, char in enumerate(stem):
                    if char == "-" and index > 0:
                        table.setdefault(stem[index + 1:], []).append(name)
            held = self._tables[directory] = (stamp, time.time_ns(), table)
        return held[2]

    def candidates(self, directory: Path, uid: str) -> list[Path]:
        """Exact `<uid>.md`, then every listed name anchored on `-<uid>.md`."""
        return [directory / f"{uid}.md"] + [
            directory / name for name in self._table(directory).get(uid, ())]


def resolve_governed_path(
    uid: str,
    studio_root: Path,
    *,
    home: str | None = None,
    literal: str | Path | None = None,
    listing: GovernedListing | None = None,
) -> Path | None:
    """Find the file that carries `uid`, whatever it is called today.

    A supplied literal is used only when it exists, sits inside a governed home,
    and declares `uid` in closed frontmatter. Otherwise every governed home is
    scanned for exact `<uid>.md` and anchored `*-<uid>.md`, every candidate is
    frontmatter-verified and containment-checked, and the collected set must
    hold exactly one file. Zero is None; more than one raises.

    The literal is verified rather than trusted because a caller's remembered
    path is a claim about the past: after a rename it names either nothing or,
    worse, some other record's file.

    A `listing` (see `GovernedListing`) proposes the scan's candidates from one
    held directory listing, for a reader resolving thousands of UIDs in a run.
    It is brought current before it is used (one `stat` per home), and every
    check above still runs on what it proposes.
    """
    _validate_uid(uid)

    root = _canonical(Path(studio_root))
    if root is None:
        return None
    if listing is not None and listing.root == root:
        if home is not None and home not in GOVERNED_HOMES:
            _homes(root, home)  # raises UnsafeGovernedPath, with its one message
        listing.current()
        homes = [(rel, directory) for rel, directory in listing.homes
                 if home is None or rel == home]
    else:
        listing = None  # a listing of some other Studio proposes nothing here
        homes = _homes(root, home)

    suffix = f"-{uid}.md"
    found: list[Path] = []

    # The literal JOINS the candidate set; it does not short-circuit it.
    # Returning early would mean a caller's remembered path silently wins a
    # collision that the scan would have refused — the same silent-choice
    # shape as letting the bare name or the first home win.
    if literal is not None:
        candidate = Path(literal)
        if not candidate.is_absolute():
            candidate = root / candidate
        if (candidate.is_file()
                and _frontmatter_uid(candidate) == uid
                and any(_contained(candidate, hp) for _, hp in homes)):
            real = _canonical(candidate)
            if real is not None:
                found.append(real)
    def scan() -> list[Path]:
        survivors: list[Path] = []
        for _, directory in homes:
            if listing is not None:
                candidates = listing.candidates(directory, uid)
            else:
                candidates = [directory / f"{uid}.md"]
                # Anchored on the hyphen. Unanchored, `xxxx<uid>.md` — a different
                # record's file — would bind to this UID.
                candidates += [
                    p for p in directory.glob(f"*{suffix}")
                    if p.name.endswith(suffix) and len(p.name) > len(suffix)
                ]
            for candidate in candidates:
                if not candidate.is_file():
                    continue
                if _frontmatter_uid(candidate) != uid:
                    continue
                if not _contained(candidate, directory):
                    continue
                real = _canonical(candidate)
                if real is not None and real not in survivors:
                    survivors.append(real)
        return survivors

    found += [real for real in scan() if real not in found]

    if not found:
        return None
    if len(found) > 1:
        raise AmbiguousGovernedPath(
            f"{len(found)} files claim uid {uid}: "
            + ", ".join(str(p) for p in sorted(found))
        )
    return found[0]
