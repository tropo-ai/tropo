"""lib/mint_companion.py: is a packed file a visible mint companion? (f015e126ac0f)

A mint template's frontmatter is the scaffold of the record it mints, so its
`extraction_scope` line is the DEFAULT of that record, not the template's own scope:
`vault/capsules/templates/person.template.md` says `argo-private` because a person record is
private by default. Release Step 10.0 reads every packed governed file's own scope, read that
line as the template's, and refused the build.

The cure is by ROLE, never by name or directory (Argus A209's ruling). A file is a visible mint
companion when BOTH hold:

  1. the mint registry binds it: a registry row's `mint_template` equals the file's
     Studio-relative path, and that path lies under the mint template home,
     MINT_TEMPLATE_HOME; and
  2. the file's sha256 equals that row's recorded `mint_template_sha256`.

Such a file is not judged by its own scope; whether it ships is the ship list's decision, as for
any file. Everything else is judged exactly as before: a file in the templates directory the
registry does not bind, one whose bytes differ from the recorded hash, one that cannot be read,
and a symlink, at the path or above it, that would pack another file's bytes.

The home is a necessary condition on what a row can bind, never a directory exemption (Argus
A209's ruling on phase 2's residual). Registry generation already refuses a template outside the
home, and release Step 10.0 proves its registry byte-current against the capsules. The box
harness cannot (that needs PyYAML), so without the home a box registry edited by hand could bind
ANY file, a real private record included, at its exact sha256 and so exempt it. A row whose
`mint_template` lies outside the home binds nothing, as a disabled row binds nothing. A test
pins MINT_TEMPLATE_HOME equal to `template_leg.MINT_TEMPLATE_HOME_REL`, the home generation
enforces, so the two cannot drift.

These two functions take registry ROWS a caller has already read through the one reader,
`template_leg.load_mint_registry`. Nothing here parses `vault/capsules/mint-registry.json`.

STANDARD LIBRARY ONLY, on purpose: the box harness (`.tropo/scripts/test-harness-check.py`)
runs in a stranger's box on the standard library and may load this module by path.
"""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import PurePosixPath

#: Open the file itself, never what a link at its own name points to, and never block on a
#: FIFO someone left at a bound path. Either flag is 0 where the platform lacks it; the
#: resolved-path comparison below still refuses a link there.
_NO_FOLLOW = getattr(os, "O_NOFOLLOW", 0)
_NON_BLOCK = getattr(os, "O_NONBLOCK", 0)

#: The mint template home, Studio-relative POSIX: the only directory a registry row can bind a
#: path under, at any depth. A plain string, so this module stays standard-library only; it
#: equals template_leg.MINT_TEMPLATE_HOME_REL (tests/test_mint_companion_f015e126ac0f.py).
MINT_TEMPLATE_HOME = "vault/capsules/templates"


def _canonical_key(raw) -> str | None:
    """`raw` when it is a canonical Studio-relative POSIX path, else None."""
    if not isinstance(raw, str) or not raw or "\\" in raw:
        return None
    path = PurePosixPath(raw)
    if path.is_absolute() or path.as_posix() != raw or any(part in (".", "..") for part in path.parts):
        return None
    return raw


def companion_index(rows) -> dict[str, str]:
    """Studio-relative POSIX `mint_template` path -> its recorded sha256, for every row whose
    `mint_mode` is not `disabled`, that carries both fields as non-empty strings, and whose
    path lies under MINT_TEMPLATE_HOME.

    A `disabled` row binds nothing. A row whose path lies outside the home binds nothing: it
    may name any file, and only the home's are mint templates. A path two rows bind with
    different hashes binds nothing either: no file can match both, and choosing one would be a
    guess."""
    index: dict[str, str] = {}
    conflicted: set[str] = set()
    for row in rows or ():
        if not isinstance(row, dict) or row.get("mint_mode") == "disabled":
            continue
        key = _canonical_key(row.get("mint_template"))
        digest = row.get("mint_template_sha256")
        if key is None or not isinstance(digest, str) or not digest:
            continue
        # Under the home, by whole path component: `templates-evil/` is not `templates/`.
        if not key.startswith(MINT_TEMPLATE_HOME + "/"):
            continue
        if index.get(key, digest) != digest:
            conflicted.add(key)
        index[key] = digest
    for key in conflicted:
        del index[key]
    return index


def is_visible_mint_companion(root, path, index) -> bool:
    """True only when `path`, relative to `root`, is a key of `index`, is a regular file that
    is not a symlink and has no symlinked ancestor under `root`, and its bytes hash to the
    sha256 the index records for it. Any error reading it, and any mismatch, is False."""
    try:
        root_text, path_text = os.fspath(root), os.fspath(path)
        key = os.path.relpath(path_text, root_text).replace(os.sep, "/")
        expected = index.get(key)
        if expected is None:
            return False
        # A link at the path or at any directory above it under root packs another file's bytes.
        if os.path.realpath(path_text) != os.path.join(os.path.realpath(root_text), *key.split("/")):
            return False
        fd = os.open(path_text, os.O_RDONLY | _NO_FOLLOW | _NON_BLOCK)
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return False
            digest = hashlib.sha256(handle.read()).hexdigest()
        return digest == expected
    except (OSError, ValueError, TypeError, AttributeError):
        return False
