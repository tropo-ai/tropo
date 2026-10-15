"""The one resolver of an imported record's owner (task L4, f015339dfa76; importer v2 AC3 builds on it, so there is no second one).

    an explicit owner  >  the executive the run names  >  the Studio's principal  >  a named refusal;  never a tool and its version.

`resolve_owner(studio_root, owner=..., executive=...)` returns `(value, source)` with source one of "owner", "executive", "principal", or raises:

  OwnerRefused     the value a caller supplied is a tool's name, or not a slug or a uid, or longer than the indexer keeps;
  OwnerUnresolved  nothing was supplied and the Studio has no single principal to attribute the import to.

THE PRINCIPAL is the SOLE active human principal, read the way `tropo-roadmap.py` reads it for an actor with no `--as` (a `type: principal` entry in
vault/files whose `principal_class` is human, `status` active, with no `superseded_by` and `state` active). Zero or several is a refusal that names the
cure; the resolver never guesses and never creates a record to make an owner resolve. A test pins that the two readers name the same uid.

THE SHAPE: a slug (lowercase letters, digits and dashes, at most 30) or a governed uid. The limit is the indexer's: `process_file` keeps the first 30
characters of an owner, so a longer value would differ between an entry and its index row.

A TOOL IS NEVER AN OWNER: the import walker (`import-walker`, with or without a version) and the batch importer (`tropo-import-batch`). `created_by` and
`modified_by` still name the tool that wrote the bytes: that is provenance, not ownership, and this module does not touch it.
"""
from __future__ import annotations

import re
from pathlib import Path

from lib import governed_path

#: The indexer keeps an owner's first 30 characters (tropo-rebuild-index.py process_file): a longer value would differ between the entry and its row.
OWNER_MAX = 30
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,%d}" % (OWNER_MAX - 1))
#: The import tools: the walker's TOOL_NAME and the batch importer's. A value equal to one, or one followed by "-<anything>" (a version), is a tool.
TOOL_NAMES = ("import-walker", "tropo-import-batch")

HOW_TO_NAME_ONE = "Name the owner: --owner <slug-or-uid> (a batch manifest's `owner:`), or run as an executive: --executive <slug>"


class OwnerRefused(ValueError):
    """A supplied owner or executive that may not own an imported record."""


class OwnerUnresolved(LookupError):
    """No owner was supplied and the Studio's principal cannot be told."""


def is_tool(value: str) -> bool:
    return any(value == name or value.startswith(name + "-") for name in TOOL_NAMES)


def shape_ok(value: str) -> bool:
    return bool(SLUG.fullmatch(value)) or governed_path.is_governed_uid_shape(value)


def check(value: str, flag: str) -> str:
    """The value, or an OwnerRefused that says which flag was wrong and why."""
    if is_tool(value):
        raise OwnerRefused(f"{flag} {value!r} names a tool; an imported record's owner is the principal or the executive that runs the import, "
                           "never a tool and its version")
    if not shape_ok(value):
        raise OwnerRefused(f"{flag} {value!r} is not a slug (lowercase letters, digits and dashes, at most {OWNER_MAX}) or a uid")
    return value


def yaml_scalar(value) -> str:
    """The text to write after `owner: ` so that a YAML reader gets the SAME STRING back.

    A slug or a uid is often a plain word a YAML 1.1 reader (PyYAML, the Studio's) retypes: `false` and `yes` are booleans, `null` is None, `00123456` is the
    octal 42798, `12345678` an integer, `2026-10-09` a date (Metis G152 1570: all four YAML surfaces gave back the wrong type while both index rows kept the
    string). The value is written BARE when a real YAML load returns exactly that string, so an ordinary owner's bytes do not move, and as a double-quoted
    JSON string otherwise (the indexer's, the walker's and the validator's scalar readers all decode it, `lib/quoted_scalar`)."""
    import json
    import yaml
    text = str(value)
    try:
        loaded = yaml.safe_load("v: " + text)
        if isinstance(loaded, dict) and type(loaded.get("v")) is str and loaded["v"] == text:
            return text
    except yaml.YAMLError:
        pass
    return json.dumps(text)


def _front(path: Path):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 4)
    if end < 0:
        return None
    import yaml
    try:
        data = yaml.safe_load(text[4:end])
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def active_human_principals(studio_root) -> list:
    """The uids of every active human principal in the Studio, sorted."""
    found = []
    files = Path(studio_root) / "vault" / "files"
    if not files.is_dir():
        return found
    for path in sorted(files.glob("*.md")):
        try:
            with path.open(encoding="utf-8", errors="replace") as handle:
                if "type: principal" not in handle.read(2048):
                    continue
        except OSError:
            continue
        fm = _front(path)
        if not fm or str(fm.get("type", "")).strip() != "principal":
            continue
        if (str(fm.get("principal_class", "")).strip() == "human"
                and str(fm.get("status", "")).strip() == "active"
                and not str(fm.get("superseded_by", "") or "").strip()
                and str(fm.get("state", "active")).strip() in ("", "active")):
            found.append(str(fm.get("uid") or path.stem).strip())
    return sorted(found)


def resolve_owner(studio_root, *, owner=None, executive=None):
    """(value, source): the explicit owner, else the executive, else the Studio's sole active human principal. An empty string is no value."""
    if owner:
        return check(str(owner), "--owner"), "owner"
    if executive:
        return check(str(executive), "--executive"), "executive"
    humans = active_human_principals(studio_root)
    if len(humans) == 1:
        return humans[0], "principal"
    if not humans:
        raise OwnerUnresolved("this import names no owner and no executive, and the Studio has no active human principal to attribute it to. "
                              + HOW_TO_NAME_ONE)
    raise OwnerUnresolved(f"this import names no owner and no executive, and the Studio has several active human principals ({', '.join(humans)}), "
                          "so it will not guess one. " + HOW_TO_NAME_ONE)
