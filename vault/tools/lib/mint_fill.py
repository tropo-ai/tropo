"""Fill a freshly stamped instance's required slots from values the caller supplies (L3 f015a926c54e).

A task minted by `tropo-mint-id --type task` carries six `<!-- REQUIRED: ... -->` placeholders (requested-by,
requested-of, intent, what-to-do, verification and the method), and `tropo-check-one` fails it until each is replaced.
Those are comment SLOTS in the type's template, not MINT tokens: the template leg's token set is fixed, and a value
that fills a slot is not a substitution the leg performs. So the fill is a separate step, after the stamp and before
anything is written, and it is pure text in and text out so the batch tool and the CLI share it.

Each slot is found EXACTLY ONCE in the ORIGINAL stamped text by its own placeholder (a metadata slot in the frontmatter,
a section slot in the body), before any supplied text is inserted, so supplied prose is never scanned for slots (Metis
review 310); and a supplied value for a slot the type's
template does not carry (the task template has no `priority`) is refused by name. With no value supplied the text is
returned unchanged, byte for byte. The tables are per type; only `task` has one so far.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Optional

from lib.governed_path import FrontmatterTooLong, is_governed_uid_shape, split_frontmatter

VERIFICATION_METHODS = ("cold-boot", "manual", "peer-review")


class MintFillRefusal(ValueError):
    """A supplied value cannot fill its slot; the message names the flag and says why."""


def flag_for(name: str) -> str:
    return "--" + name.replace("_", "-")


def _uid(flag: str, value: str) -> str:
    if not isinstance(value, str) or not is_governed_uid_shape(value):
        raise MintFillRefusal(f"{flag} must be a governed uid (8 or 12 lowercase hex), got {value!r}")
    return value


def _text(flag: str, value: str) -> str:
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise MintFillRefusal(f"{flag} is blank")
    if "<<MINT:" in text:
        raise MintFillRefusal(f"{flag} contains a mint token (<<MINT:...>>), which would be stamped, not kept as text")
    return text


def _method(flag: str, value: str) -> str:
    if value not in VERIFICATION_METHODS:
        raise MintFillRefusal(f"{flag} must be one of {', '.join(VERIFICATION_METHODS)}, got {value!r}")
    return value


@dataclass(frozen=True)
class Slot:
    name: str
    find: "re.Pattern[str]"
    render: Callable[[str], str]
    check: Callable[[str, str], str]
    #: Where the template carries this slot: the frontmatter (a metadata field) or the body (a section). A slot-shaped
    #: line in the OTHER region is not this slot.
    where: str = "body"


def _frontmatter_end(text: str) -> int:
    """Where the stamped text's frontmatter ends: just past its closing fence, by the repo's one fence rule
    (`lib/governed_path.split_frontmatter`, f0159e057c18), never a pattern of this module's. 0 when the text opens no
    closed block. Argus A209's gate asked for the shared splitter: a second fence pattern here is the second reader of one
    fact, and a greedy variant of it (the last fence in the text, not the first) was a mutation no test noticed."""
    try:
        split = split_frontmatter(text)
    except FrontmatterTooLong as refusal:
        raise MintFillRefusal(f"the stamped text's frontmatter has no closing fence within the reader's ceiling: {refusal}") from refusal
    return 0 if split is None else len(text) - len(split.rest)


def _line_slot(field: str) -> "re.Pattern[str]":
    return re.compile(rf'^{field}: "<!-- REQUIRED:[^\n]*-->"$', re.M)


def _section_slot(heading: str) -> "re.Pattern[str]":
    return re.compile(rf"^## {re.escape(heading)}\n<!-- REQUIRED:[^\n]*-->\n", re.M)


TASK_SLOTS = (
    Slot("requested_by", _line_slot("requested_by"), lambda v: f'requested_by: "{v}"', _uid, where="frontmatter"),
    Slot("requested_of", _line_slot("requested_of"), lambda v: f'requested_of: "{v}"', _uid, where="frontmatter"),
    Slot("intent", _section_slot("Intent"), lambda v: f"## Intent\n{v}\n", _text),
    Slot("what_to_do", _section_slot("What to Do"), lambda v: f"## What to Do\n{v}\n", _text),
    Slot("verification", _section_slot("Verification"), lambda v: f"## Verification\n{v}\n", _text),
    # The OPTIONAL guidance line that follows the method asks for an explanation of the choice; once the method is
    # given it has nothing left to guide, and a minted task with every value supplied has no comment left in it.
    Slot("verification_method",
         re.compile(r"^\*\*Verification method:\*\* <!-- REQUIRED:[^\n]*-->\n(?:<!-- OPTIONAL:[^\n]*-->\n)?", re.M),
         lambda v: f"**Verification method:** {v}\n", _method),
)

#: `member_of` is the one slot that takes a LIST and is already filled by default (the template's declared project, or
#: the Studio's inbox when that is not live here). Supplying it replaces the whole block; each uid is checked live by
#: the caller's predicate, the rule grounding itself uses, so grounding afterwards leaves a supplied value alone.
MEMBER_OF_BLOCK = re.compile(r"^member_of:\n(?:  - [^\n]*\n)+", re.M)

#: `list` takes member_of alone (dev-spec f0152774be54): `tropo-list.py new --member-of` and a project's decision list
#: join the named project instead of the Studio inbox, checked live by the same rule.
SLOT_TABLES: Mapping[str, tuple] = {"task": TASK_SLOTS, "project": (), "list": ()}


def slot_names(type_name: str) -> tuple:
    table = SLOT_TABLES.get(type_name)
    return () if table is None else tuple(s.name for s in table) + ("member_of",)


def apply(
    type_name: str,
    text: str,
    values: Mapping[str, object],
    *,
    member_of_is_live: Optional[Callable[[str], bool]] = None,
) -> str:
    """Return `text` with each supplied value in its slot. No values: `text`, unchanged."""
    supplied = {name: value for name, value in values.items() if value is not None}
    if not supplied:
        return text
    names = slot_names(type_name)
    if not names:
        flags = ", ".join(flag_for(n) for n in sorted(supplied))
        raise MintFillRefusal(f"type {type_name!r} has no fill slots; {flags} is not accepted for {type_name}")
    for name in sorted(supplied):
        if name not in names:
            raise MintFillRefusal(
                f"the {type_name} template has no {name} slot; {flag_for(name)} is not accepted for {type_name}"
            )
    table = {s.name: s for s in SLOT_TABLES[type_name]}
    # Validate every value before any substitution: a refusal must leave nothing half done.
    ready = {}
    for name, value in supplied.items():
        if name == "member_of":
            uids = [value] if isinstance(value, str) else list(value)
            for uid in uids:
                _uid("--member-of", uid)
                if member_of_is_live is not None and not member_of_is_live(uid):
                    raise MintFillRefusal(f"--member-of {uid} is not a live project in this Studio")
            ready[name] = uids
        else:
            ready[name] = table[name].check(flag_for(name), value)
    # Find EVERY requested slot in the ORIGINAL stamped text before any caller text goes in. Substituting one slot at a time
    # and searching the modified document again let supplied prose take part in later discovery: an intent holding a fenced
    # `member_of:` example made the real member_of block "found 2 times" (Metis review 310). A metadata slot is searched in
    # the frontmatter only and a section slot in the body only. Replacement is by those original spans, so inserted text is
    # never rescanned.
    frontmatter_end = _frontmatter_end(text)
    regions = {"frontmatter": (0, frontmatter_end), "body": (frontmatter_end, len(text))}
    spans = []
    for name in sorted(ready):
        pattern, where = (MEMBER_OF_BLOCK, "frontmatter") if name == "member_of" else (table[name].find, table[name].where)
        found = list(pattern.finditer(text, *regions[where]))
        if len(found) != 1:
            raise MintFillRefusal(
                f"the {type_name} template has no {name} slot to fill "
                f"({'not found' if not found else f'found {len(found)} times'}); {flag_for(name)} cannot be applied"
            )
        if name == "member_of":
            block = "member_of:\n" + "".join(f'  - "{uid}"\n' for uid in ready[name])
        else:
            block = table[name].render(ready[name])
        spans.append((found[0].start(), found[0].end(), name, block))
    spans.sort()
    # Right to left, so a replacement never shifts the offsets of the spans still to be replaced.
    for start, end, _name, block in reversed(spans):
        text = text[:start] + block + text[end:]
    return text
