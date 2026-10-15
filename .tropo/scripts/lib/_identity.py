"""Shared principal identity resolver — engine + validator.

Extracted from vault/tools/9e7003b1.py (d996b941 verifier-independence L0c).

IMPORT DISCIPLINE: this module MUST be imported at module level in both engine
and validator. A silent ImportError degrades independence to always-pass —
the exact spoof the whole system prevents. Do NOT wrap in try/except at the
import site.

UID SHAPE AND PATH COME FROM governed_path (f0158d43ffbd). Which strings are a
uid (8 or 12 lowercase hex, `is_governed_uid_shape`) and which file carries one
(`<uid>.md` or `<slug>-<uid>.md`, `resolve_governed_path`, index-free) are
answered there and nowhere here. The module is loaded BY PATH from this
Studio's own `vault/tools/lib/governed_path.py`, beside this file: callers
import this file as `lib._identity` (the engine, the validator, close-task,
release authorization, the harness-receipt check, candidate rehearsal) or exec
it by path (lib/interaction_checks, lib/people_index), and in some of those
processes `lib` is `.tropo/scripts/lib` alone, so `from lib.governed_path
import` would resolve against the wrong package or none. A Studio without
governed_path fails this import loudly, which is the discipline above.
"""
from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path


def _load_governed_path():
    """This Studio's governed-uid shape and path authority, loaded once per process per path."""
    path = Path(__file__).resolve().parents[3] / "vault" / "tools" / "lib" / "governed_path.py"
    name = "_identity_governed_path_" + hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:16]
    held = sys.modules.get(name)
    if held is not None:
        return held
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None or not path.is_file():
        raise ImportError(f"the governed-uid shape and path authority is not at {path}, and the "
                          "principal resolver does not guess a uid's shape or its file without it")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


_gp = _load_governed_path()


def _load_fm(path: Path) -> dict | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---\n", 4)
    if end == -1:
        return None
    try:
        import yaml as _yaml
        fm = _yaml.safe_load(text[4:end])
        return fm if isinstance(fm, dict) else None
    except Exception:
        return None


def _is_active_principal(fm: dict | None) -> bool:
    if not isinstance(fm, dict):
        return False
    if fm.get("type") not in ("principal", "human"):
        return False
    # v1.68 S1 tombstone pre-clear: recognize BOTH legacy shape (status:superseded)
    # AND post-relocation shape (state:archived + superseded_by) as inactive, so
    # relocated entries are correctly excluded after the status-leak migration runs.
    # status:archived removed from this check — post-migration it lives in state:archived.
    status = fm.get("status") or ""
    if status in ("superseded", "tombstone", "retired"):
        return False
    if fm.get("state") == "archived" and fm.get("superseded_by"):
        return False
    return True


def _principal_fm(uid, vault: Path) -> dict | None:
    """The frontmatter of the one file in vault/files that carries `uid`, whatever it is named.

    f0158d43ffbd: a record minted with a readable filename lives at `<slug>-<uid>.md`, so a
    hand-built `<uid>.md` finds nothing. governed_path.resolve_governed_path finds it by the uid
    its frontmatter declares; a uid two files claim, or one that is no identifier, is None here,
    as release_authorization treats them (unresolvable, never a pass).
    """
    try:
        path = _gp.resolve_governed_path(str(uid), Path(vault), home="vault/files")
    except (_gp.AmbiguousGovernedPath, _gp.UnsafeGovernedPath, OSError):
        return None
    return _load_fm(path) if path is not None else None


def _successor_or(uid, fm: dict, vault: Path):
    """The active principal `superseded_by` names, else `uid` itself: one hop, as before."""
    canon = fm.get("superseded_by")
    if canon and _gp.is_governed_uid_shape(str(canon)):
        canon_fm = _principal_fm(canon, vault)
        if canon_fm and _is_active_principal(canon_fm):
            return str(canon)
    return uid


def _resolve_principal_uid(actor: str, vault: Path) -> str | None:
    """Resolve an actor label to a canonical active type:principal vault UID.

    A uid, or an exact label, + supersedes/superseded_by chain follow.
    Returns the canonical principal UID, or None if unresolvable/superseded/not-registered.

    v1.66 S1: exact match only (no loose prefix); superseded_by chain follow;
    reject status:superseded/tombstone entries. d996b941 L0b: reads slug_aliases
    after exact-name match fails.

    f0158d43ffbd: a uid is any minted shape (`governed_path.is_governed_uid_shape`: 8 or 12
    hex, lowercase as minted), and its record is found whatever its filename. A label is
    matched against `name`, then `slug`, then `slug_aliases`, each exact and case-insensitive,
    and the first of the three with a match anywhere in the registry decides, so a slug never
    takes a label that is another principal's name. Never `title`: titles are neither unique
    nor stable.
    """
    if not actor:
        return None

    files_dir = vault / "vault" / "files"

    # 1. Direct UID lookup, any minted shape, whatever the record's filename
    if _gp.is_governed_uid_shape(actor):
        fm = _principal_fm(actor, vault)
        if fm and _is_active_principal(fm):
            return _successor_or(actor, fm, vault)
        return None  # UID present but not an active principal

    # 2. Exact name, then slug, then slug_aliases across type:principal vault entries
    actor_lower = actor.lower()
    by_slug = by_alias = None
    for f in sorted(files_dir.glob("*.md")):
        try:
            snippet = f.read_text(encoding="utf-8", errors="replace")[:500]
        except OSError:
            continue
        if "principal" not in snippet:
            continue
        fm = _load_fm(f)
        if not _is_active_principal(fm):
            continue
        if (fm.get("name") or "").lower() == actor_lower:
            return _successor_or(fm.get("uid") or f.stem, fm, vault)
        if by_slug is None and str(fm.get("slug") or "").lower() == actor_lower:
            by_slug = (f, fm)
        if by_alias is None and actor_lower in [str(a).lower() for a in (fm.get("slug_aliases") or [])]:
            by_alias = (f, fm)
    chosen = by_slug or by_alias
    if chosen is None:
        return None  # unresolvable — not a registered principal
    f, fm = chosen
    return _successor_or(fm.get("uid") or f.stem, fm, vault)


def _get_principal_class(uid: str, vault: Path) -> str | None:
    """Return principal_class for a resolved principal UID, or None.

    Used to distinguish human principals (principal_class: human) from
    agent principals for verifier-independence exemption logic.
    f0158d43ffbd: the record is found as `_resolve_principal_uid` finds it.
    """
    if not uid:
        return None
    fm = _principal_fm(uid, vault)
    if fm is None or not _is_active_principal(fm):
        return None
    return fm.get("principal_class")
