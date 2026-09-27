"""Canonical filesystem roots for Tropo release and publish tooling."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


class TropoRootError(RuntimeError):
    """Raised when a path cannot be grounded in a marked Tropo Studio."""


#: Directory name that holds per-agent sibling clones of a Studio.
#: One-agent-one-clone (WAKE-DISCIPLINE v1.2.0) puts a crew clone at
#: ``<studios_home>/.crew/<slug>`` -- one level deeper than the primary
#: Studio at ``<studios_home>/<studio>``.
CREW_CLONE_DIR_NAME = ".crew"

#: Per-machine declaration of the development home. Deliberately NOT committed
#: (see .gitignore): it holds an absolute path that is true for one machine
#: only, so shipping it would hand every other Studio a wrong answer.
DEV_HOME_DECLARATION = "dev-home.json"

#: Environment variable that declares the development home explicitly. Highest
#: precedence, because it is the one form that needs no file and survives a
#: fresh clone.
DEV_HOME_ENV_VAR = "TROPO_DEV_HOME"


def _has_studio_markers(candidate: Path) -> bool:
    return (candidate / ".tropo").is_dir() and (candidate / "vault").is_dir()


def resolve_studio_root(
    start: str | Path | None = None,
    *,
    override: str | Path | None = None,
) -> Path:
    """Return the nearest ancestor containing both Studio marker directories.

    ``start`` supports fixture trees and defaults to this module's location.
    ``override`` is an explicit root seam: unlike ``start``, it is checked as
    the root itself and is never searched upward.
    """

    if start is not None and override is not None:
        raise ValueError("start and override are mutually exclusive")

    if override is not None:
        candidate = Path(override).expanduser().resolve()
        if _has_studio_markers(candidate):
            return candidate
        raise TropoRootError(
            "explicit Studio root override does not contain both .tropo/ and "
            f"vault/: {candidate}"
        )

    origin = Path(__file__) if start is None else Path(start)
    resolved_origin = origin.expanduser().resolve()
    if not resolved_origin.exists():
        raise TropoRootError(
            f"cannot resolve Studio root from missing start path: {resolved_origin}"
        )
    cursor = resolved_origin.parent if resolved_origin.is_file() else resolved_origin
    for candidate in (cursor, *cursor.parents):
        if _has_studio_markers(candidate):
            return candidate
    raise TropoRootError(
        "could not find a Studio ancestor containing both .tropo/ and vault/ "
        f"from start path: {resolved_origin}"
    )


def resolve_studios_home(studio_root: str | Path) -> Path:
    """Return the folder that holds Studios, from any clone of one Studio.

    A primary Studio sits at ``<studios_home>/<studio>``; a per-agent clone
    sits one level deeper at ``<studios_home>/.crew/<slug>``. Hopping the
    ``.crew`` segment is what makes both clones of one Studio agree.

    Without this hop the derivation is two fixed parent hops and therefore a
    function of how deep the checkout happens to sit: every v1.94 build ran
    from a ``.crew/<slug>`` clone and landed one directory level below the
    releases home the primary checkout resolves, so the founder's tools found
    no v1.94 at all. Task ``f0159f5c5663``; the symlink that made those two
    locations agree was a patch on one machine, not a fix.
    """

    root = Path(studio_root).expanduser().resolve()
    parent = root.parent
    if parent.name == CREW_CLONE_DIR_NAME:
        return parent.parent
    return parent


def _read_declared_dev_home(studio_root: Path, *, warn: bool) -> Path | None:
    """Return the per-machine declared dev home, or None when undeclared.

    A malformed declaration WARNS and returns None rather than raising: this
    resolves at import time for every release tool, and a machine with a typo
    in one JSON file must still be able to run them. Warn-safe per `deb77758`.
    """

    declaration = studio_root / ".tropo-studio" / DEV_HOME_DECLARATION
    if not declaration.is_file():
        return None
    try:
        payload = json.loads(declaration.read_text(encoding="utf-8"))
        declared = payload["dev_home"]
        if not isinstance(declared, str) or not declared.strip():
            raise ValueError("'dev_home' must be a non-empty string")
    except Exception as exc:  # noqa: BLE001 - any malformed shape degrades the same way
        if warn:
            print(
                f"  ⚠ tropo_roots: ignoring malformed {declaration} ({exc}); "
                "falling back to structural derivation. Fix the file or set "
                f"{DEV_HOME_ENV_VAR}.",
                file=sys.stderr,
            )
        return None
    return Path(declared).expanduser().resolve()


def resolve_dev_home(
    studio_root: str | Path | None = None,
    *,
    env: dict | None = None,
    warn: bool = True,
) -> tuple[Path, str]:
    """Return ``(dev_home, source)`` -- the release/staging home and its origin.

    Precedence, highest first:

    1. ``TROPO_DEV_HOME``   -- explicit, needs no file, survives a fresh clone
    2. ``.tropo-studio/dev-home.json`` -- per-machine declaration (gitignored)
    3. structural derivation -- ``resolve_studios_home(...).parent``

    ``source`` is returned rather than logged-and-discarded so that callers and
    tests can see WHICH rule won. A resolution that cannot be observed is the
    declared-but-not-wired shape this task exists to close.
    """

    root = (
        resolve_studio_root() if studio_root is None
        else Path(studio_root).expanduser().resolve()
    )
    environ = os.environ if env is None else env

    declared_env = (environ.get(DEV_HOME_ENV_VAR) or "").strip()
    if declared_env:
        return Path(declared_env).expanduser().resolve(), "env"

    declared_file = _read_declared_dev_home(root, warn=warn)
    if declared_file is not None:
        return declared_file, "declaration"

    return resolve_studios_home(root).parent, "derived"


STUDIO_ROOT = resolve_studio_root()
VAULT_DIR = STUDIO_ROOT / "vault"
STUDIOS_HOME = resolve_studios_home(STUDIO_ROOT)
DEV_HOME, DEV_HOME_SOURCE = resolve_dev_home(STUDIO_ROOT)
RELEASES_DIR = DEV_HOME / "tropo-releases"
STAGED_CLONE_DIR = DEV_HOME / "tropo-staged-clone"
#: Where candidate boxes are kept: hand or agent builds with
#: ``tropo-build-candidate-box.py --out`` (nothing builds them on a schedule).
#: Declared once so the disk census reads it, not our layout (f015e6c8c9f0).
CANDIDATES_DIR = STUDIOS_HOME / "tropo-candidates"


__all__ = [
    "CANDIDATES_DIR",
    "CREW_CLONE_DIR_NAME",
    "DEV_HOME",
    "DEV_HOME_DECLARATION",
    "DEV_HOME_ENV_VAR",
    "DEV_HOME_SOURCE",
    "RELEASES_DIR",
    "STAGED_CLONE_DIR",
    "STUDIOS_HOME",
    "STUDIO_ROOT",
    "TropoRootError",
    "VAULT_DIR",
    "resolve_dev_home",
    "resolve_studio_root",
    "resolve_studios_home",
]
