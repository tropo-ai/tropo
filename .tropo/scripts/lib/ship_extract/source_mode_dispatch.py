"""source_mode_dispatch — Applies source mode behavior to ship-artifact entries.

v1.43.0 Stream C extraction from build-release.py. Authored 2026-05-18 by argus-a72.

Per ship-artifact.capsule v1.3 (substrate UID eeb59ddf), six source modes govern
how entries get extracted to the build output:

- `recursive-ship-all` — copy the entire canonical_source directory recursively (folder entries)
- `recursive-ship-tagged` — copy directory recursively, but filter children by tag
- `explicit-children` — copy only entries explicitly declared as children of this folder
- `structure-only` — create the directory in build output but copy no files
- `skip` — entry exists for substrate-graph integrity but does NOT extract to build
- `direct-copy` — copy single file from canonical_source to output_path

This module exposes:

- `resolve_source_path(entry, vault_root)` — resolves the actual on-disk source path for an entry
- `should_exclude_kernel(filepath, exclude_patterns)` — filters kernel files against exclusion list

Higher-level dispatch logic (which mode triggers which copy pattern) lives in the
calling orchestration script (build-release.py / build-web-content.py) for now;
v1.44+ engineering cleanup may pull the full dispatch table here.
"""

import importlib.util
import os
import re
import sys

#: The Studio's governed resolver per Studio root, loaded by file path (None when absent).
_GOVERNED_PATH = {}


def _governed_file(uid, vault_root, home):
    """The file carrying `uid` in `home`, whatever it is called today, or None.

    v1.106 item 7 (task f01566e2bc2a). Only a governed home is searched, and only a
    file whose header declares `uid` is returned. Two files claiming the uid are named
    on stderr and neither is returned, so the caller's missing-file branch fires.
    """
    key = str(vault_root)
    if key not in _GOVERNED_PATH:
        module = None
        path = os.path.join(vault_root, 'vault', 'tools', 'lib', 'governed_path.py')
        if os.path.isfile(path):
            try:
                spec = importlib.util.spec_from_file_location('_ship_extract_governed_path', path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
            except Exception:  # noqa: BLE001 - no resolver: the bare names, as before
                module = None
        _GOVERNED_PATH[key] = module
    gp = _GOVERNED_PATH[key]
    if gp is None or home not in gp.GOVERNED_HOMES:
        return None
    try:
        found = gp.resolve_governed_path(uid, vault_root, home=home)
    except gp.AmbiguousGovernedPath as exc:
        print(f'note: {uid}: source not chosen: {exc}', file=sys.stderr)
        return None
    except (gp.UnsafeGovernedPath, gp.FrontmatterTooLong):
        return None
    if found is None:
        return None
    return os.path.join(vault_root, os.path.relpath(str(found), os.path.realpath(vault_root)))


def resolve_source_path(entry, vault_root):
    """Resolve the actual file path for a vault entry.

    v1.15.2 Stream C semantics: Studio-root fallback. After v1.15.1 Stream G indexed
    Studio-root files (STUDIO.md, TROPO-CAPABILITIES.md, etc.) without their frontmatter
    declaring a path: field, this resolver falls back to <vault_root>/<filename>.md when
    the canonical vault/files/<uid>.md doesn't exist. Closes the v1.15.1 build warning
    on TROPO-CAPABILITIES.md (7a1ca900). Composes with the v1.15.1 Stream G thesis
    (Studio-root files are first-class governed entries).

    Args:
        entry: Hydrated ship-artifact entry dict (must have 'uid'; may have 'path').
        vault_root: Absolute path to the Studio root.

    Returns:
        Absolute path to the on-disk source file. If no candidate resolves,
        returns the canonical vault/files/<uid>.md path so the calling code's
        missing-file branch fires.
    """
    if 'path' in entry:
        declared = os.path.join(vault_root, entry['path'])
        if os.path.exists(declared):
            return declared
        # A stale path (task f01566e2bc2a): the record the path's own name anchors, in
        # the same governed home, under whatever name it carries today. Never the
        # entry's uid: a wrapper's path names another record, and that uid would bind
        # the wrapper itself.
        home, name = os.path.split(entry['path'])
        stem = name[:-3] if name.endswith('.md') else None
        tails = [stem] if stem else []
        if stem and '-' in stem:
            tails.append(stem.rpartition('-')[2])
        for uid in tails:
            found = _governed_file(uid, vault_root, home)
            if found:
                return found
        return declared
    canonical = os.path.join(vault_root, 'vault', 'files', f"{entry['uid']}.md")
    if os.path.exists(canonical):
        return canonical
    found = _governed_file(str(entry['uid']), vault_root, 'vault/files')
    if found:
        return found
    # Fallback: scan Studio-root for *.md whose frontmatter uid matches.
    # Cheap because Studio-root has < 20 .md files; no caching needed at this scale.
    for fname in os.listdir(vault_root):
        if not fname.endswith('.md'):
            continue
        candidate = os.path.join(vault_root, fname)
        if not os.path.isfile(candidate):
            continue
        try:
            with open(candidate, 'r') as f:
                head = f.read(2048)
        except (OSError, UnicodeDecodeError):
            continue
        m = re.search(r"^uid:\s*([0-9a-f]{8})", head, re.MULTILINE)
        if m and m.group(1) == entry['uid']:
            return candidate
    # Fallback exhausted; return canonical path so the missing-file branch fires
    return canonical


#: Interpreter-generated artifacts. These are outputs, not sources: their bytes
#: carry the compiling interpreter's magic number and the source mtime, so two
#: builds of the SAME commit produce different packages purely by having run
#: Python at different moments. Found by Argus on Fresh-Box AC8 — two candidate
#: builds of 67ac70a5 differed in exactly 13 `.pyc` files and nothing else.
BYTECODE_DIR_NAMES = ('__pycache__',)
BYTECODE_SUFFIXES = ('.pyc', '.pyo')


def is_generated_bytecode(path):
    """True for compiled-Python artifacts that must never reach a package."""
    normalized = str(path).replace(os.sep, '/')
    if any(f'/{name}/' in f'/{normalized}/' for name in BYTECODE_DIR_NAMES):
        return True
    return normalized.endswith(BYTECODE_SUFFIXES)


def prune_bytecode(dirs, files):
    """Drop bytecode from one `os.walk` frame, in place.

    Pruning `dirs` in place is what stops the walk from descending, so this is
    called for its effect rather than its return value.
    """
    dirs[:] = [d for d in dirs if d not in BYTECODE_DIR_NAMES]
    files[:] = [f for f in files if not f.endswith(BYTECODE_SUFFIXES)]
    return files


def should_exclude_kernel(filepath, exclude_patterns):
    """Check if a kernel file should be excluded from the build.

    Args:
        filepath: Path to the candidate kernel file.
        exclude_patterns: List of basename substrings to exclude (e.g., ['register-kernel.py']).

    Returns:
        True if any exclude pattern matches the file basename.

    Note: build-release.py maintains the canonical KERNEL_EXCLUDE_PATTERNS list as a
    defensive belt-and-suspenders check during the v1.12.1 transition; v1.12.2+
    relies on manifest-driven `source_mode: skip` exclusions as the canonical mechanism.
    """
    basename = os.path.basename(filepath)
    for pattern in exclude_patterns:
        if pattern in basename:
            return True
    return False
