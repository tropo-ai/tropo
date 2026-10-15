"""lib/mint_registry_rows.py: the one reader of the mint registry's rows (f015e126ac0f phase 2).

`vault/capsules/mint-registry.json` is read HERE and nowhere else: the strict regular-file read
(inside the Studio root, no symlink at or above it, a regular file), the JSON decode, and every
shape check on what it decodes to (a supported schema_version, a types list, a well-formed row
per type, no type twice, a known mint_mode). Two callers, one parse (Argus A209, evt 2280):

  * `template_leg.load_mint_registry`, which raises this module's refusal as a TemplateLegError
    with the same text, then proves the bytes current against the capsules (that proof re-reads
    every capsule's YAML frontmatter, so it stays there); and
  * the box harness, `.tropo/scripts/test-harness-check.py` check 6, which loads this module BY
    PATH from the box it judges and hands the rows to lib/mint_companion.

The refusals, their order and their texts are the ones `template_leg.load_mint_registry` raised
before this module existed, word for word (tests/test_mint_companion_harness_f015e126ac0f.py pins
each). The registry's path, schema version and mint modes live here; template_leg keeps its
public names for them as aliases of these.

STANDARD LIBRARY ONLY, on purpose: the box harness runs in a stranger's box on the standard
library alone. The same test pins this file's imports and loads it under `python3 -I -S`.
"""
from __future__ import annotations

import json
import stat
from pathlib import Path

MINT_REGISTRY_REL = Path("vault/capsules/mint-registry.json")
MINT_REGISTRY_SCHEMA_VERSION = 2
MINT_MODES = frozenset({"human", "system-only", "disabled"})


class MintRegistryError(ValueError):
    """The registry cannot be read, or what it holds is not a schema-v2 registry. The message is
    the one `template_leg.load_mint_registry` raises, word for word."""


def _strict_regular_file(vault_root: Path, rel: Path) -> Path:
    """`template_leg._strict_regular_file` as it applies to the registry's one path: a regular
    file inside the root, reached through no symlink. It raises MintRegistryError where that
    helper raises its own error, and lets through the OSErrors that helper lets through (the
    root itself unresolvable, the file gone between two looks). The caller replaces every
    MintRegistryError from here with the one "missing" refusal, as template_leg always did."""
    root = vault_root.resolve(strict=True)
    logical = vault_root / rel
    cursor = vault_root
    try:
        for part in rel.parts:
            cursor = cursor / part
            if stat.S_ISLNK(cursor.lstat().st_mode):
                raise MintRegistryError(f"mint registry {rel.as_posix()!r} contains a symlink")
    except FileNotFoundError as exc:
        raise MintRegistryError(f"mint registry is missing at {rel.as_posix()}") from exc
    except OSError as exc:
        raise MintRegistryError(
            f"mint registry cannot be inspected at {rel.as_posix()}: {exc}") from exc
    if not stat.S_ISREG(logical.lstat().st_mode):
        raise MintRegistryError(f"mint registry {rel.as_posix()!r} is not a regular file")
    resolved = logical.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise MintRegistryError(
            f"mint registry {rel.as_posix()!r} escapes the Studio root") from exc
    return logical


def read_registry(vault_root) -> tuple[list[dict], bytes]:
    """(the registry's type rows, its raw bytes), read strictly from `vault_root`.

    Raises MintRegistryError, in this order: the file is missing (or a symlink, or not a regular
    file, or outside the root); its bytes are not UTF-8 JSON; it is not a schema-v2 mapping; it
    has no types list; a row is not a mapping with a string `type`; a type appears twice; a
    row's `mint_mode` is not one of MINT_MODES. Nothing here proves the bytes current against
    the capsules: a registry that parses but describes other bytes is returned as it is."""
    root = Path(vault_root)
    try:
        path = _strict_regular_file(root, MINT_REGISTRY_REL)
    except MintRegistryError as exc:
        raise MintRegistryError(
            f"mint registry is missing at {MINT_REGISTRY_REL.as_posix()} — "
            "regenerate it with `python3 vault/tools/tropo-generate-mint-registry.py`"
        ) from exc
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MintRegistryError(
            f"mint registry at {MINT_REGISTRY_REL} is unreadable: {exc}") from exc
    if not isinstance(value, dict) or value.get("schema_version") != MINT_REGISTRY_SCHEMA_VERSION:
        raise MintRegistryError(
            f"mint registry at {MINT_REGISTRY_REL} has an unsupported schema_version"
        )
    rows = value.get("types")
    if not isinstance(rows, list):
        raise MintRegistryError(f"mint registry at {MINT_REGISTRY_REL} has no types list")
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("type"), str):
            raise MintRegistryError(
                f"mint registry at {MINT_REGISTRY_REL} has a malformed type row")
        type_name = row["type"]
        if type_name in seen:
            raise MintRegistryError(f"mint registry has duplicate type {type_name!r}")
        seen.add(type_name)
        if row.get("mint_mode") not in MINT_MODES:
            raise MintRegistryError(
                f"mint registry type {type_name!r} has invalid mint_mode"
            )
    return rows, raw
