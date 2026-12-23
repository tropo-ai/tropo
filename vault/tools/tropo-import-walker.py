#!/usr/bin/env python3
"""
---
uid: bf886f30
type: tool
name: import-walker.py
title: import-walker.py — Substrate-Internal Walker
description: 'The substrate-internal Python walker for the import primitive. Subcommands: ingest (ONE GESTURE — recursively sidecar every NEW file under 04-external-work/, zero args; v1.70 hardening), scan (enumerate + categorize), create-sidecar (author sidecar + folder marker + folder mirror + vault projection), reconcile (drift detection), apply (substrate write), promote-folder (Tier 1 → Tier 2). Library-mode invokable from other scripts. v1.0.3 (v1.28.0) added folder-marker mirror co-write + original_styles population + ordered-write protocol + retro-fill semantics + Members rebuild. v1.0.4 (v1.70) added the ingest one-gesture import + ~$ lock-file filter + --dry-run.'
version: 1.0.3
status: active
state: active
schema_version: 2
extraction_scope: ship
author: argus
owner: argus
language: python
path: .tropo/scripts/import-walker.py
script_path: vault/tools/tropo-import-walker.py
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-import-walker.py {scan|create-sidecar|reconcile|apply|promote-folder|extract} [...]
spawnable_by:
- all-executives
- user
- sa.reconciler
destructive: 'true'
audit_required: 'true'
writes_scope:
- '**/.tropo-studio/**'
- vault/files/**
- vault/00-index.jsonl
- .tropo-studio/reconciler/journal.jsonl
reads_scope:
- '**'
governance_category: lifecycle
domain: Substrate-internal walker for the import primitive (v1.25.0 + v1.26.0 + v1.28.0). Authors sidecars + folder markers + folder mirrors + vault projections; computes hashes via the stable-id → content-aware → sha256 fallback chain; appends to the reconciler journal.
domain_tags:
- import-walker
- substrate-internal
- sidecar
- folder-marker
- folder-mirror
- vault-projection
- hash-chain
- journal
- v1.25.0-stream-b
- v1.28.0-stream-b
trigger_description: 'Reach for this when the import primitive needs substrate-internal operations — scanning a Studio for governable folders/files, authoring a sidecar + folder mirror + projection for one source file, running drift detection, applying a reconciler-event payload, or promoting a folder Tier 1 → Tier 2. Most users do NOT invoke this directly; sa.reconciler spawns it for reconciliation, and the v1.25.0 + v1.28.0 onboarding flows trigger create-sidecar implicitly. Direct invocation is for substrate-repair and CI-style scripted import. v1.28.0 v1.0.3 amendments: create-sidecar now co-writes folder-marker MIRROR at vault/files/<folder-uid>.md alongside the on-disk marker (ordered-write protocol with atomic-rename + inline index sync); populates `original_styles:` on .docx projections via shared office_styles library; supports retro-fill for pre-v1.28.0 imports; rebuilds folder mirror Members section from registry walk on every invocation.'
governed_by: d5e1b4a3
capsule_version: '2.5'
created: 2026-05-13
modified: 2026-05-14
created_by: argus-a60
modified_by: argus-a62
aligned_with:
- 2b49ba79
- 5a89297a
member_of:
- f1d7fe66
- e3cde3f4
tags:
- tool
- python
- import-walker
- substrate-internal
- v1.25.0-stream-b
- v1.28.0-stream-b
subsystem_hub:
- 76bab75f
---
"""
from __future__ import annotations  # py3.9 floor: PEP-604 unions in annotations (metis-g107 2026-08-12, gate-1 walk on Mike's Mac)

"""tropo-import-walker.py — Deep recursive walker for the Tropo import primitive.

The primary substrate-mutation tool for the import primitive. Performs:
    - Enumeration of sidecars + source files + vault projections
    - Hash computation per the three-step fallback chain (stable-id → content-aware → sha256)
    - Sidecar + folder-marker + vault-projection authoring
    - Audit-log appends to .tropo-studio/reconciler/journal.jsonl
    - Concurrency-safe writes via .tropo-studio/reconciler/.lock

Commands (v1.0):
    scan              Enumerate substrate; output UID-to-state map (no writes)
    create-sidecar    Author a sidecar (+ folder marker + projection) for a single source file
    reconcile         Preview reconciliation; --apply (with --scope) applies routine + pattern-matched events
    apply             Apply a single categorized event (JSON via --event or stdin)

Phase 2 stubs (v1.26.0+; raise SystemExit):
    promote-folder    Tier 1 → Tier 2 upgrade
    extract           Three extraction modes (ungoverned / tier-1-sidecar / stay)

Usage:
    python3 vault/tools/tropo-import-walker.py scan --scope folder:04-external-work/alpha
    python3 vault/tools/tropo-import-walker.py reconcile --scope folder:04-external-work/alpha
    python3 vault/tools/tropo-import-walker.py apply --scope folder:04-external-work/alpha --event '<approved-event-json>'
    python3 vault/tools/tropo-import-walker.py apply --scope folder:04-external-work/alpha < approved-event.json
    python3 vault/tools/tropo-import-walker.py create-sidecar --source <path>

Keep the same --scope on preview and each individually approved event. Judgment
and blocking events remain deferred. To authorize every routine + pattern-matched
event in that folder instead, use reconcile --scope folder:<path> --apply.
reconcile --apply writes only where it is told: without --scope it is refused and
nothing is written. --scope full-studio is the deliberate whole-Studio choice.
Otherwise, omitting --scope is exactly --scope full-studio: scan enumerates the whole
Studio and reconcile previews the historical root/governed/external-work passes. Unscoped apply applies its supplied
event without a folder restriction. None of these commands infers a selected folder.

No third-party dependencies. Targets Python 3.8+. Per spec [vault/files/2b49ba79.md].

Author: argus-a60
Owner: argus
Tool UID: bf886f30
Spec: vault/files/2b49ba79.md (Import Primitive Architecture Specification v1.0 LOCKED)

Dual relative-path convention (311c63aa — documented per Mike-A61 2026-05-13):
  The `source_path:` field appears in BOTH sidecar and vault projection frontmatter,
  but uses different anchors:
    - Sidecar (`<folder>/.tropo-studio/<file>.tropo.md`): relative to the sidecar
      location (typically `../<filename>`).
    - Vault projection (`vault/files/<uid>.md`): relative to the Studio root
      (e.g. `04-external-work/<folder>/<filename>`).
  Sidecar portability (folder moves as a unit) vs projection indexability (one-hop
  resolve from Studio root). See vault/files/311c63aa.md.
"""

import argparse
import contextlib
import contextvars
import fnmatch
import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path

# Shared office-style extraction module (v1.28.0 NEW per arch-spec 5a89297a §3.5.5 Amendment 2).
# v1.56 Lane S inline closure by metis-g62 2026-05-27: office_styles also migrated to
# vault/tools/<uid>.py (UID d1f2420d per registry). The original v1.56 partial-migration
# assumed office_styles stayed at .tropo/scripts/ — that assumption broke when office_styles
# moved too. Load via same-dir UID-based importlib per v1.56 single-file-truth doctrine;
# matches the pattern used in tropo-extract.py (561d3c75) for the import-walker dependency.
import importlib.util as _importlib_util  # noqa: E402
from collections import namedtuple  # noqa: E402
from lib import content_class as content_class_policy  # noqa: E402
from lib.folder_ancestry import nearest_governed_folder_uid  # noqa: E402
# The one decode of a double-quoted scalar, shared with the validator's and the indexer's
# get_scalar so the three cannot read one stored value two ways (f015e63ea47d).
from lib.quoted_scalar import decode_double_quoted  # noqa: E402
# The sealed index writer (route_record), the one tropo-extract.py and tropo-folder.py
# already write through. L1 f015e7123ab1, MindBridge 9d1cb10.
from lib import index_surfaces  # noqa: E402
# The one writer of a governed pair: the sidecar and the entry rendered from one metadata dict and
# placed as a pair, then the entry's index row. Every create path calls it (importer v2 f0150d693472).
from lib import import_pair  # noqa: E402
# The retained-copy home's one name (importer v2 AC14, as amended): history, never live state. The walker governs and
# lists nothing under <folder>/<legacy_home.LEGACY_SIDECARS>/, and spells the name nowhere.
from lib import legacy_home  # noqa: E402
# A path an open operation holds (a milestone mark interrupted before its retry) is never filed: every create path
# below asks lib/held_paths first (f015d8ac0dc6 AC10 as amended).
from lib import held_paths  # noqa: E402

_OS_PATH = Path(__file__).parent / 'tropo-office-styles.py'
if not _OS_PATH.exists():
    raise SystemExit(
        f"FATAL: required substrate {_OS_PATH} not present "
        "(office_styles UID d1f2420d per v1.56 migration)"
    )
_OS_SPEC = _importlib_util.spec_from_file_location('office_styles', _OS_PATH)
office_styles = _importlib_util.module_from_spec(_OS_SPEC)
_OS_SPEC.loader.exec_module(office_styles)


def _url_quote_path(p):
    """URL-encode a path for the URL portion of a markdown link.

    Path separators are preserved; spaces and other unsafe chars are percent-
    encoded so renderers don't break on `[text](path with spaces.docx)`.
    Closes sa.reconciler-001 Finding 3 (LOW; argus-a61 2026-05-13).
    """
    return urllib.parse.quote(str(p), safe='/')


TOOL_NAME = 'import-walker'
TOOL_VERSION = '1.0.6'   # v1.0.6 = folder mounts: a source vouched for by a mount may sit outside
                          # the Studio tree, and the mount_uid + mount_relpath stored beside its
                          # path are what let a projection survive the folder moving.
                          # v1.0.5 = v1.81 Work Crosses the Boundary (92093c81): fa026415 ungoverned-folder
                          # enumeration in reconcile; a2c8ea26 schema_version 2 on folder-markers;
                          # 311c63aa dual relative-path convention documented below.
                          # v1.0.4 = v1.70 ingest one-gesture; v1.0.3 = v1.28.0 Stream B amendments.

# vault/00-index.jsonl path — inline-sync target per arch-spec §3.10 check 4 (v0.5 widened
# to include type:project folder-marker mirrors authored by create-sidecar)
VAULT_INDEX_RELPATH = 'vault/00-index.jsonl'

# Tropo-work hub UID — the work-substrate L0 root project. Used as member_of for
# root-level sidecars (which have no folder-project parent since Studio root is the
# install context, not a folder-project). Resolves to a real type:project entry.
# Per project.capsule v2.4 §Sub-patterns "L0 root project" — tropo-work is the
# canonical L0 root for work-substrate; user-imported file is a legitimate child.
TROPO_WORK_L0_UID = '2d083137'

# Substrate paths (relative to Studio root)
LOCK_RELPATH = '.tropo-studio/reconciler/.lock'
JOURNAL_RELPATH = '.tropo-studio/reconciler/journal.jsonl'
LOCK_STALE_SECONDS = 3600

# Kernel-known never-ingest directories
KERNEL_INGEST_NEVER = {
    '.tropo', '.tropo-studio', 'vault', 'agents', 'channels', 'playbooks',
    '00-tropo-nav', '01-exchange', 'playbook-runs',
    'recycle', 'archive', 'updates', 'shared', 'templates', 'context',
    'boards', '.git', '.svn', '.hg', '.obsidian',
    # NOTE: '01-studio-inbox' was previously in this set; removed 2026-05-24 by metis-g60
    # under Mike-G60 directive after stress-test b3e9c4a7 surfaced the gap. The inbox's
    # AGENTS.md doctrine explicitly expects items to be "Promoted to a governed
    # vault/files/<uid>.md artifact" — exactly what the import primitive does. Excluding
    # 01-studio-inbox contradicted the inbox's own purpose. The inbox is THE source-
    # content surface by design; the walker should treat it as walkable like any other
    # source folder.
}

OFFICE_EXTENSIONS = {'.docx', '.xlsx', '.pptx'}
PDF_EXTENSIONS = {'.pdf'}

# ==========================================================================
# Source references for mounted folders (v1.0.6)
# ==========================================================================
#
# Every stored source reference in this file used to be `relative_to(studio_root)`,
# which says two things at once: WHERE the file is, and THAT it is under the Studio.
# A mounted folder — a OneDrive or SharePoint sync directory — is not under the
# Studio, so there is no studio-relative form, and the walker refused it outright.
#
# The refusal is lifted only when a caller supplies a mount that vouches for the
# path, and what gets stored is then the absolute path: a handle any consumer can
# open with no lookup. It goes stale when a cloud folder re-syncs to a new path,
# which is why the projection also carries `mount_uid` + `mount_relpath` — the pair
# that never changes, and the pair that lets `tropo-folder.py reconcile` recompute a
# stale handle instead of leaving a governed entry pointing at nothing.
#
# Nothing changes in-tree: with no mount context, this returns the same studio-
# relative string it always did and refuses an out-of-tree source with the same
# message.

def anchor_source_path(studio_root, path, mount_uid=None, mount_root=None):
    """Render `path` as the string a sidecar, projection or event stores for it."""
    path = Path(path)
    try:
        return str(path.relative_to(studio_root))
    except ValueError:
        pass
    if mount_uid and mount_root:
        try:
            path.relative_to(Path(mount_root))
        except ValueError:
            pass  # a mount is in play but this path is not under it; fall through
        else:
            return str(path)
    raise SystemExit(f"Source file is not inside Studio root: {path}")


def mount_relative_path(mount_root, path):
    """The path of `path` within `mount_root`, POSIX-style. The part a move preserves."""
    if not mount_root:
        return None
    try:
        rel = Path(path).relative_to(Path(mount_root))
    except ValueError:
        return None
    return '' if str(rel) == '.' else rel.as_posix()

# Confidence thresholds (strict inequalities per arch-spec §C.5 Rule 2)
THRESHOLD_ROUTINE = 0.95
THRESHOLD_PATTERN = 0.80
THRESHOLD_JUDGMENT = 0.50


# ==========================================================================
# Studio root + ignore parsing
# ==========================================================================

def resolve_studio_root(arg_path=None):
    """Find Studio root: explicit arg, or walk up from cwd looking for .tropo/.

    An EXPLICIT --studio-root also accepts a root carrying only `.tropo-studio/`.
    A studio's minimum real shape is a vault, an index and a `.tropo-studio/`;
    requiring the kernel directory as well turned that minimum into an error for a
    caller who had already named the root by hand. The cwd walk-up below is
    deliberately NOT widened: `.tropo-studio/` appears inside governed folders all
    over a studio, so treating it as a root marker while searching upward would
    resolve an imported folder as the Studio.
    """
    if arg_path:
        p = Path(arg_path).resolve()
        if (p / '.tropo').exists() or (p / '.tropo-studio').is_dir():
            return p
        raise SystemExit(f"--studio-root {arg_path} does not contain .tropo/ or .tropo-studio/")
    cwd = Path.cwd()
    for candidate in [cwd] + list(cwd.parents):
        if (candidate / '.tropo').exists():
            return candidate
    raise SystemExit("Could not find Studio root — no .tropo/ in cwd or ancestors.")


def parse_tropoignore(studio_root):
    """Read .tropoignore; return list of patterns."""
    ignore_file = studio_root / '.tropoignore'
    if not ignore_file.exists():
        return []
    patterns = []
    with ignore_file.open() as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            patterns.append(line)
    return patterns


def matches_ignore(entry_name, is_dir, patterns, *, kernel=True):
    """Match against .tropoignore + kernel never-ingest."""
    if kernel and entry_name in KERNEL_INGEST_NEVER:
        return True
    for pattern in patterns:
        dir_only = pattern.endswith('/')
        stripped = pattern.rstrip('/')
        if dir_only and not is_dir:
            continue
        if fnmatch.fnmatch(entry_name, stripped):
            return True
        if '/' in stripped:
            base = stripped.split('/')[-1]
            if base and fnmatch.fnmatch(entry_name, base):
                return True
    return False


# ==========================================================================
# Minimal YAML frontmatter parser (stdlib-only)
# ==========================================================================

def parse_frontmatter(file_path):
    """Parse YAML-like frontmatter from a markdown file. Returns dict (possibly empty)."""
    if not file_path.exists():
        return {}
    try:
        text = file_path.read_text()
    except (OSError, UnicodeDecodeError):
        return {}
    if not text.startswith('---'):
        return {}
    rest = text[3:].lstrip('\n')
    end_idx = rest.find('\n---')
    if end_idx == -1:
        return {}
    frontmatter = rest[:end_idx]
    return _parse_yaml(frontmatter)


def _parse_yaml(text):
    """Minimal parser. Handles: scalars, quoted strings, arrays (- prefix at +2 indent), simple maps."""
    result = {}
    lines = text.split('\n')
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            i += 1
            continue
        # Top-level key: value (must not be indented)
        if line.startswith(' ') or line.startswith('\t'):
            i += 1
            continue
        m = re.match(r'^([a-zA-Z_][a-zA-Z0-9_]*):\s*(.*)$', line)
        if not m:
            i += 1
            continue
        key = m.group(1)
        value = m.group(2).strip()
        if value:
            result[key] = _parse_scalar(value)
            i += 1
        else:
            # Multi-line: collect indented continuation
            items = []
            j = i + 1
            while j < len(lines):
                nxt = lines[j]
                if not nxt.strip() or nxt.lstrip().startswith('#'):
                    j += 1
                    continue
                if not (nxt.startswith('  ') or nxt.startswith('\t')):
                    break
                inner = nxt.strip()
                if inner.startswith('- '):
                    items.append(_parse_scalar(inner[2:].strip()))
                    j += 1
                else:
                    # Skip nested maps for v1.0 (sidecars don't use them)
                    j += 1
            result[key] = items if items else ''
            i = j
    return result


#: Set only by `legacy_scalar_reading()`. A ContextVar, not a module global, so a
#: nested use restores the outer state, an exception restores it on the way out, and
#: another thread (which starts with the default) never sees it.
_LEGACY_SCALAR_READING = contextvars.ContextVar('walker_legacy_scalar_reading', default=False)


@contextlib.contextmanager
def legacy_scalar_reading():
    """Read scalars the way the walker did before f015e63ea47d: quotes stripped, escapes kept.

    The ONE home of the old reading. `tropo-folder` reconcile uses it to recognise a
    projection an older walker rendered from the raw reading, which is that walker's own
    output and not a hand edit. It changes exactly one thing: a double-quoted value is
    returned as the text between its quotes, undecoded. Everything else `_parse_scalar`
    does is shared, so the old reading cannot drift from the new one anywhere else.
    Scoped to this module object: each tool that loads the walker by path holds its own.
    """
    token = _LEGACY_SCALAR_READING.set(True)
    try:
        yield
    finally:
        _LEGACY_SCALAR_READING.reset(token)


def _parse_scalar(value):
    """Parse a scalar YAML value.

    A double-quoted value is what `_yaml_str` writes, so its JSON escapes are decoded:
    the `\\uXXXX` an older walker wrote for every non-ASCII character, and the ones this
    walker still writes for U+2028 and the other characters YAML will not take literally.
    Read raw, `../Fiona\\u2019s notes.md` named a file that does not exist. A single-quoted
    value is returned as before. f015e63ea47d. Inside `legacy_scalar_reading()` a
    double-quoted value is returned undecoded, as it was before that task.
    """
    if not value:
        return ''
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        if _LEGACY_SCALAR_READING.get():
            return value[1:-1]
        return decode_double_quoted(value[1:-1])
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1]
    if value.lower() in ('true', 'yes'):
        return True
    if value.lower() in ('false', 'no'):
        return False
    # Existing sidecars historically emitted UIDs unquoted. Keep an all-numeric
    # UID such as ``01234567`` textual: integer coercion would drop the leading
    # zero, change its filename, and violate mounted identity continuity.
    if re.fullmatch(r'[0-9a-f]{8}(?:[0-9a-f]{4})?', value):  # accepts-both
        return value
    try:
        return int(value)
    except ValueError:
        pass
    # Do not interpret UID-shaped values such as `114e8351` as scientific
    # notation (`inf`). Sidecars historically emit UIDs unquoted, so exponent
    # parsing here can silently replace identity during regeneration.
    if "." in value:
        try:
            return float(value)
        except ValueError:
            pass
    return value


# ==========================================================================
# Hash function: three-step fallback chain
# ==========================================================================

def compute_hash(file_path, *, filename=None, hash_function=None):
    """Returns (hash_hex, hash_function_name)."""
    ext = file_path.suffix.lower()
    filename = filename or file_path.name
    if hash_function == 'sha256':
        return _plain_sha256(file_path), 'sha256'
    if hash_function == 'content-aware':
        return _content_aware_hash_office(file_path), 'content-aware'

    # Step 1: stable-identifier for Office files
    if ext in OFFICE_EXTENSIONS:
        sid = _extract_office_stable_id(file_path)
        if sid:
            return _hash_string(f"{sid}:{filename}"), 'stable-id'

    # Step 1b: stable-identifier for PDFs
    if ext in PDF_EXTENSIONS:
        pid = _extract_pdf_id(file_path)
        if pid:
            return _hash_string(f"{pid}:{filename}"), 'stable-id'

    # Step 2: content-aware hash for Office files
    if ext in OFFICE_EXTENSIONS:
        cah = _content_aware_hash_office(file_path)
        if cah:
            return cah, 'content-aware'

    # Step 3: plain SHA-256
    return _plain_sha256(file_path), 'sha256'


def _hash_string(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def _extract_office_stable_id(file_path):
    """Extract dc:identifier from docProps/core.xml inside an Office ZIP."""
    try:
        with zipfile.ZipFile(file_path, 'r') as zf:
            if 'docProps/core.xml' not in zf.namelist():
                return None
            with zf.open('docProps/core.xml') as f:
                tree = ET.parse(f)
                ns = {'dc': 'http://purl.org/dc/elements/1.1/'}
                el = tree.getroot().find('dc:identifier', ns)
                if el is not None and el.text:
                    return el.text.strip()
        return None
    except (zipfile.BadZipFile, ET.ParseError, OSError):
        return None


from lib.office_description import is_generator_boilerplate  # noqa: E402


def _extract_office_description(file_path):
    """Extract a description string from docProps/core.xml inside an Office ZIP.

    Prefers dc:description (typically the richer user-authored summary); falls
    back to dc:subject (typically a shorter tag-line); returns None if neither
    is populated or the file isn't an Office ZIP.

    A value that only names the program that wrote the file ("generated by
    python-docx") is skipped, and the next tag is tried (L5 f015496c4c22;
    the rule and its list are lib/office_description.py).

    Added 2026-05-13 (argus-a61) per Mike-A61 directive — auto-populate the
    projection + sidecar `description:` field on import so vault queries can
    surface meaningful descriptors for stranger-user discoverability.
    """
    try:
        with zipfile.ZipFile(file_path, 'r') as zf:
            if 'docProps/core.xml' not in zf.namelist():
                return None
            with zf.open('docProps/core.xml') as f:
                tree = ET.parse(f)
                ns = {'dc': 'http://purl.org/dc/elements/1.1/'}
                for tag in ('dc:description', 'dc:subject'):
                    el = tree.getroot().find(tag, ns)
                    if el is not None and el.text and el.text.strip():
                        text = el.text.strip()
                        # Collapse internal whitespace + cap length for safety.
                        text = re.sub(r'\s+', ' ', text)
                        if is_generator_boilerplate(text):
                            continue
                        if len(text) > 500:
                            text = text[:497].rstrip() + '...'
                        return text
        return None
    except (zipfile.BadZipFile, ET.ParseError, OSError):
        return None


def _extract_pdf_id(file_path):
    """Read the last 4KB of a PDF and parse the /ID array."""
    try:
        with file_path.open('rb') as f:
            f.seek(0, 2)
            size = f.tell()
            read_size = min(4096, size)
            f.seek(size - read_size)
            tail = f.read(read_size)
        m = re.search(rb'/ID\s*\[\s*<([0-9a-fA-F]+)>', tail)
        if m:
            return m.group(1).decode('ascii')
        return None
    except OSError:
        return None


def _content_aware_hash_office(file_path):
    """Hash the XML payload inside an Office ZIP (excludes volatile metadata)."""
    try:
        with zipfile.ZipFile(file_path, 'r') as zf:
            ext = file_path.suffix.lower()
            if ext == '.docx':
                payload_files = [n for n in zf.namelist() if n == 'word/document.xml']
            elif ext == '.xlsx':
                payload_files = sorted([n for n in zf.namelist() if n.startswith('xl/worksheets/') and n.endswith('.xml')])
            elif ext == '.pptx':
                payload_files = sorted([n for n in zf.namelist() if n.startswith('ppt/slides/') and n.endswith('.xml')])
            else:
                payload_files = []
            if not payload_files:
                return None
            h = hashlib.sha256()
            for name in payload_files:
                with zf.open(name) as f:
                    h.update(f.read())
            return h.hexdigest()
    except (zipfile.BadZipFile, OSError):
        return None


def _plain_sha256(file_path):
    """SHA-256 of file bytes."""
    h = hashlib.sha256()
    try:
        with file_path.open('rb') as f:
            for chunk in iter(lambda: f.read(8192), b''):
                h.update(chunk)
        return h.hexdigest()
    except OSError as e:
        raise SystemExit(f"Could not read {file_path}: {e}")


# ==========================================================================
# Lock management
# ==========================================================================

class ReconcilerLock:
    """Context manager for the exclusive lock at .tropo-studio/reconciler/.lock"""

    def __init__(self, studio_root):
        self.studio_root = studio_root
        self.lock_path = studio_root / LOCK_RELPATH
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.held = False

    def __enter__(self):
        if self.lock_path.exists():
            age = time.time() - self.lock_path.stat().st_mtime
            owner = re.search(r'locked by pid (\d+)', self.lock_path.read_text())
            dead_owner = False
            if owner:
                try:
                    os.kill(int(owner.group(1)), 0)
                except ProcessLookupError:
                    dead_owner = True
                except PermissionError:
                    pass
            if age > LOCK_STALE_SECONDS or dead_owner:
                print(f"WARN: stale lock at {self.lock_path} (age {int(age)}s); overriding", file=sys.stderr)
                self.lock_path.unlink(missing_ok=True)
        try:
            with self.lock_path.open('x') as f:
                f.write(f"locked by pid {os.getpid()} at {datetime.now(timezone.utc).isoformat()}\n")
            self.held = True
            return self
        except FileExistsError:
            raise SystemExit(f"Lock held at {self.lock_path}. Another reconciler is running. Exit cleanly.")

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.held:
            self.lock_path.unlink(missing_ok=True)
        return False


# ==========================================================================
# UID + timestamps
# ==========================================================================

# 796d9330 (ADR-050) chokepoint: delegate to the canonical collision-checked minter.
_mint_spec_iw = _importlib_util.spec_from_file_location(
    "_mint_id_canonical_iw", Path(__file__).resolve().parent / "tropo-mint-id.py"
)
_mint_mod_iw = _importlib_util.module_from_spec(_mint_spec_iw)
_mint_spec_iw.loader.exec_module(_mint_mod_iw)


def generate_uid():
    """8-hex UID; same shape as `openssl rand -hex 4`. Routes through the canonical
    collision-checked minter (796d9330 / ADR-050) rather than a raw un-checked token_hex."""
    return _mint_mod_iw.mint(1)[0]


def now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def now_date():
    return datetime.now(timezone.utc).strftime('%Y-%m-%d')


# ==========================================================================
# Sidecar / folder-marker / vault-projection writers
# ==========================================================================

#: Scope an ordinary (in-tree) import is written with: the private value, spelled once.
#: A Studio defaults to private, and private means "never ships silently" (Mike, 2026-10-03,
#: task f015064996f3): nothing crosses to a team vault (tropo-publish.py) until its owner
#: promotes it, so this must not be one of lib.segment.PUBLIC_EXTRACTION_SCOPES
#: ({'ship', 'external'}). The walker used to write 'external' on every ordinary import,
#: which made each one publishable by default. 'private' is the Studio-neutral spelling;
#: 'argo-private' is accepted as its synonym on read (f015064996f3 lands that reader side).
#: L1 f015e7123ab1, re-derived from MindBridge e614c77 (which wrote 'argo-private').
DEFAULT_IMPORT_SCOPE = 'private'

#: Scope a mounted folder's records declare, as they always have: a mount is somebody
#: else's folder (see _mirror_origin_block), and its records carry the publishing label
#: the egress readers look for.
MOUNTED_IMPORT_SCOPE = 'external'


def import_scope(mount_uid=None):
    """The scope a freshly imported record is written with: the mount's, or the default."""
    return MOUNTED_IMPORT_SCOPE if mount_uid else DEFAULT_IMPORT_SCOPE


# Characters YAML will not take literally inside a double-quoted scalar, which
# json.dumps(ensure_ascii=False) would otherwise write raw: U+0085, U+2028 and U+2029
# are line breaks in YAML 1.1 and fold to a space; DEL, the other C1 controls and
# U+FFFE/U+FFFF are outside YAML's printable set, and PyYAML refuses the whole
# document over one of them. json.dumps already escapes the C0 controls. Spelled with
# chr() so no invisible character sits in this source.
_YAML_UNSAFE_LITERAL = re.compile(
    '[' + chr(0x7F) + '-' + chr(0x9F)
    + chr(0x2028) + chr(0x2029) + chr(0xFFFE) + chr(0xFFFF) + ']'
)


def _yaml_str(s):
    """YAML-safe string interpolation: use JSON-style escaping. JSON strings are a
    subset of YAML strings, so this is safe and handles quotes/backslashes/colons.

    Non-ASCII characters stay literal. `json.dumps` defaults to `\\uXXXX` escapes,
    which a YAML parser decodes, but the readers that matter here did not: this file's
    own `_parse_scalar`, and the validator's and indexer's `get_scalar`, stripped the
    quotes and kept the six characters, so a curly apostrophe in a filename read as a
    missing source (and an astral character such as an emoji was written as a
    surrogate pair that not even PyYAML reassembles). Those readers now decode both
    forms through `lib.quoted_scalar` (f015e63ea47d). The characters in
    `_YAML_UNSAFE_LITERAL` keep the escaped form, and a lone surrogate, which cannot
    be written as UTF-8 at all, falls back to the fully escaped form.
    L1 f015e7123ab1, re-derived from MindBridge ee68f21 + c4ccc98.
    """
    if not isinstance(s, str):
        return json.dumps(s)  # None, numbers, booleans: callers pass them (c4ccc98)
    try:
        s.encode('utf-8')
    except UnicodeEncodeError:
        return json.dumps(s)
    return _YAML_UNSAFE_LITERAL.sub(
        lambda m: '\\u%04x' % ord(m.group()),
        json.dumps(s, ensure_ascii=False),
    )


def _owner_scalar(owner):
    """The owner as it is written after `owner: `: bare when a YAML reader returns the same string, quoted when it would retype it (`false`, `null`,
    `00123456`). One home: `lib/import_owner.yaml_scalar` (L4, Metis G152 1570)."""
    from lib import import_owner
    return import_owner.yaml_scalar(owner)


def _external_content_class(source_path, frontmatter):
    """Classify import admission through the shared origin-evidence policy.

    ``frontmatter`` must be the REAL fields being authored for this record.
    A fresh literal built fresh per call always trips the classifier's first
    branch and answers ``imported-external`` regardless of what is actually
    written — wiring the general five-class policy to one pinned answer (W5
    AC5 Part 2, Argus A166 ruling evt_b51c083be28ac6fe_00000350).
    """
    return content_class_policy.infer_content_class(
        frontmatter,
        Path(source_path),
        Path('.'),
    )


def _pair_render_helpers():
    """This walker's quoting, style-block, content-class and link helpers, for the pair renderers.

    lib/import_pair.py renders the sidecar and the entry (importer v2 f0150d693472); the helpers
    stay here, the one home of each, and are looked up when this is CALLED, not when the module
    loads. A caller that patches one of them on this module reaches every byte the pair writer
    renders: the scalar-reader suite puts `_yaml_str` back to `json.dumps` to build a pre-L1 mount,
    and the orient suite patches `_external_content_class`.
    """
    return import_pair.RenderHelpers(
        quote=_yaml_str,
        styles_yaml=_serialize_original_styles_yaml,
        content_class=_external_content_class,
        link=_projection_link,
    )


def write_sidecar(sidecar_path, uid, source_filename, source_path_rel, original_path,
                  size_bytes, mtime_iso, source_hash, hash_function, folder_uid,
                  governance='tier-1-sidecar', title=None, description='',
                  original_styles=None, *, owner):
    """Author a sidecar with full external-artifact frontmatter. `owner` is resolved by the caller (lib/import_owner, L4): the tool never owns what it writes.
    String values are JSON-escaped for YAML safety (handles quotes, colons, backslashes).

    Rendered by the one pair renderer, lib/import_pair.py (importer v2 f0150d693472), from the
    metadata dict its arguments make. The create paths write a sidecar and its entry together
    through import_pair.write_pair; this keeps its signature for any caller of the sidecar alone.
    """
    sidecar_path.parent.mkdir(parents=True, exist_ok=True)
    tool = f'{TOOL_NAME}-v{TOOL_VERSION}'
    meta = import_pair.pair_metadata(
        uid=uid, title=title or source_filename, owner=owner, description=description,
        source_hash=source_hash, hash_function=hash_function, parent=folder_uid,
        source_filename=source_filename, source_size_bytes=size_bytes, source_mtime=mtime_iso,
        sidecar_source_path=source_path_rel, original_path=original_path,
        governance=governance, original_styles=original_styles,
        created=now_date(), created_by=tool, modified=now_date(), modified_by=tool,
    )
    sidecar_path.write_text(import_pair.render_sidecar(meta, _pair_render_helpers()))
    return uid


def resolve_mirror_parent_member(
    parent_folder: Path,
    studio_root: Path,
    mount_uid: str | None,
    mount_root: Path | None = None,
) -> str:
    """Hierarchy-preserving parent for a folder mirror (7b1e0ae5 §3.3; L2 f015945ad868).

    A mirror parents to the mirror of the NEAREST folder above it whose on-disk
    ``.tropo-folder.md`` marker carries a governed uid (``lib/folder_ancestry.py``),
    otherwise to the mount (when mounted) or Tropo Work (in-tree). Top-level mirrors
    under a mount therefore parent to the mount; nested mirrors chain, and a
    container folder with no marker of its own is climbed past instead of sending
    the new folder to the hub. The climb ends at the mount root under a mount, at
    the Studio root in-tree. A mount whose caller does not pass ``mount_root`` has
    nothing to bound a climb, so it reads the one marker it always read.
    """
    studio_root = Path(studio_root).resolve()
    parent_folder = Path(parent_folder).resolve()
    if parent_folder == studio_root:
        return TROPO_WORK_L0_UID
    boundary = studio_root if not mount_uid else (Path(mount_root).resolve() if mount_root else None)
    uid = nearest_governed_folder_uid(parent_folder, boundary=boundary, read_frontmatter=parse_frontmatter)
    if uid:
        return uid
    if mount_uid:
        return mount_uid
    return TROPO_WORK_L0_UID


def write_folder_marker(folder_path, uid, folder_name, original_path,
                        parent_member=TROPO_WORK_L0_UID, governance='tier-1-sidecar', *, owner):
    """Author a .tropo-folder.md (project.capsule v2.4 instance).
    String values are JSON-escaped for YAML safety. `owner` is resolved by the caller (lib/import_owner, L4)."""
    marker_dir = folder_path / '.tropo-studio'
    marker_dir.mkdir(parents=True, exist_ok=True)
    marker_path = marker_dir / '.tropo-folder.md'
    body_name = folder_name.replace('`', "'").replace('\n', ' ')
    content = f"""---
uid: {_yaml_str(uid)}
type: project
status: active
title: {_yaml_str(folder_name)}
description: {_yaml_str("Imported folder governed by Tropo.")}
owner: {_owner_scalar(owner)}
state: active
lifecycle: standing
source_folder_name: {_yaml_str(folder_name)}
original_path: {_yaml_str(original_path)}
governance: {governance}
member_of:
  - {_yaml_str(parent_member)}
created: {now_date()}
created_by: {TOOL_NAME}-v{TOOL_VERSION}
modified: {now_date()}
modified_by: {TOOL_NAME}-v{TOOL_VERSION}
schema_version: 2
---

# {body_name} — Tropo Folder Marker

This folder is governed by Tropo. Files inside are members of this folder-project.
Sidecars live in `.tropo-studio/` alongside this marker.
"""
    marker_path.write_text(content)
    return uid


# ==========================================================================
# Folder-marker MIRROR — v1.28.0 Stream B per arch-spec 5a89297a §3.5.5 Amendment 1 v0.5
# ==========================================================================

def _build_mirror_members_section(studio_root, folder_uid):
    """Rebuild the ## Members section by querying vault/00-index.jsonl for all entries
    whose member_of: contains <folder_uid> AND type in {external-artifact, working-copy}.

    Per arch-spec §3.5.5 Amendment 1 v0.5 (Members section mechanics — closes
    sa.cold-boot-007 B3): rebuild on every create-sidecar invocation that touches
    this folder. Idempotent. Survives deletions naturally.

    Order: by `created:` ascending (stable rendering across rebuilds).
    """
    index_path = studio_root / VAULT_INDEX_RELPATH
    if not index_path.exists():
        return "\n## Members\n\n(No members yet; index will populate as sidecars are authored.)\n"

    members = []
    try:
        with index_path.open('r') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rtype = row.get('type')
                if rtype not in ('external-artifact', 'working-copy'):
                    continue
                member_of = row.get('member_of', []) or []
                if folder_uid not in member_of:
                    continue
                members.append({
                    'uid': row.get('uid', ''),
                    'title': row.get('title', '(untitled)'),
                    'type': rtype,
                    'created': row.get('created', ''),
                })
    except OSError:
        return "\n## Members\n\n(Index read failed; will rebuild on next create-sidecar.)\n"

    members.sort(key=lambda m: (m.get('created') or '', m.get('uid') or ''))

    if not members:
        return "\n## Members\n\n(No governed members yet.)\n"

    lines = ["\n## Members\n", "| UID | Title | Type |", "|---|---|---|"]
    listing = import_pair.governed_path.GovernedListing(studio_root)
    for m in members:
        uid = m['uid']
        title = m['title'].replace('|', '\\|')
        lines.append(f"| [{uid}]({_member_file_name(studio_root, uid, listing)}) | {title} | {m['type']} |")
    return "\n".join(lines) + "\n"


def _member_file_name(studio_root, uid, listing=None):
    """The link target of a member in a folder mirror's Members table: the member's file as it is named today, bare
    or `<slug>-<uid>.md` (v1.106 item 7, task f01566e2bc2a), so the link opens. `<uid>.md` when no file carries the
    uid, when two do (a display link refuses nothing; the writers refuse by name), or when it cannot be read."""
    gp = import_pair.governed_path
    try:
        found = gp.resolve_governed_path(str(uid), Path(studio_root), home='vault/files', listing=listing)
    except (gp.AmbiguousGovernedPath, gp.UnsafeGovernedPath, gp.FrontmatterTooLong, ValueError):
        found = None
    return found.name if found is not None else f"{uid}.md"


def _mirror_origin_block(mount_uid, mount_relpath):
    """Frontmatter that marks a folder mirror as mirroring somebody else's folder.

    A mirror of a mounted folder is outside-origin content in its own right: its
    title is the folder's name and its Members table is a list of filenames from
    someone's OneDrive. Those strings are no more ours to send than the file bodies
    are, and without a mark the shipped egress classifier cannot tell this entry
    apart from agent-authored work. `external` is the publishing label the walker
    already stamps on the file projections beside it; the mirror gets the same one
    for the same reason, and `mount_uid` + `mount_relpath` are what reconcile
    recomputes the stale `original_path` handle from.

    Empty for in-tree folders, which have no outside origin to declare.
    """
    if not mount_uid:
        return ''
    block = f'extraction_scope: {MOUNTED_IMPORT_SCOPE}\nmount_uid: {_yaml_str(mount_uid)}\n'
    if mount_relpath is not None:
        block += f'mount_relpath: {_yaml_str(mount_relpath)}\n'
    return block


def render_folder_mirror(studio_root, folder_uid, folder_name, original_path,
                         folder_marker_path_rel,
                         parent_member=TROPO_WORK_L0_UID, governance='tier-1-sidecar',
                         mount_uid=None, mount_relpath=None,
                         availability='available', created=None,
                         created_by=None, modified=None, modified_by=None,
                         schema_version=2, members_section=None, *, owner):
    """Render the complete derived folder mirror without writing it.

    Keeping rendering separate from placement gives reconcile one deterministic
    byte surface to compare before it repairs a hand-edited projection.
    """
    body_name = folder_name.replace('`', "'").replace('\n', ' ')
    if members_section is None:
        members_section = _build_mirror_members_section(studio_root, folder_uid)
    return f"""---
uid: {_yaml_str(folder_uid)}
type: project
status: active
title: {_yaml_str(folder_name)}
description: {_yaml_str("Imported folder governed by Tropo (vault-resident mirror of the on-disk .tropo-folder.md).")}
owner: {_owner_scalar(owner)}
state: active
lifecycle: standing
source_folder_name: {_yaml_str(folder_name)}
original_path: {_yaml_str(original_path)}
governance: {governance}
mirror_of: {folder_uid}
folder_marker_path: {_yaml_str(folder_marker_path_rel)}
availability: {availability}
projection_authority: derived-only
{_mirror_origin_block(mount_uid, mount_relpath)}member_of:
  - {_yaml_str(parent_member)}
created: {created or now_date()}
created_by: {created_by or f'{TOOL_NAME}-v{TOOL_VERSION}'}
modified: {modified or created or now_date()}
modified_by: {modified_by or f'{TOOL_NAME}-v{TOOL_VERSION}'}
schema_version: {schema_version}
---

# {body_name} — Tropo Folder (vault mirror)

This entry is the vault-resident MIRROR of the on-disk folder-marker at
`{folder_marker_path_rel}`. The two files share the same UID and represent
a single governed entity with two on-disk representations:

- On-disk marker (portable; travels with the folder if moved)
- Vault mirror (this file; queryable via the vault index + tropo-nav)

{import_pair.MIRROR_UID_PARAGRAPH}

{members_section}
*Mirror authored by `{TOOL_NAME}` v{TOOL_VERSION}. Strictly derived; hand edits
are replaced and reported by `tropo-folder.py reconcile`.*
"""


def write_folder_mirror(studio_root, folder_uid, folder_name, original_path,
                        folder_marker_path_rel,
                        parent_member=TROPO_WORK_L0_UID, governance='tier-1-sidecar',
                        mount_uid=None, mount_relpath=None,
                        availability='available', created=None,
                        created_by=None, modified=None, modified_by=None,
                        schema_version=2, *, owner):
    """Author a vault-resident folder-marker MIRROR at vault/files/<folder-uid>.md (or `<slug>-<uid>.md`, see below).

    Per arch-spec 5a89297a §3.5.5 Amendment 1 v0.5 (closes "I'm blind without it" gap):
    every folder governed by Tropo gets a vault mirror co-written with the on-disk
    marker; mirror appears in tropo-nav from the moment the first sidecar lands.

    Ordered-write protocol (v0.5 closes sa.skeptic-008 P1-1 + sa.cold-boot-007 B2):
    - Write to vault/files/<uid>.md.tmp first (NOT visible to readers)
    - Caller atomic-renames .tmp → .md after the on-disk marker write succeeds
    - On any failure, caller deletes the .tmp (best-effort cleanup)
    - Reconciler detects orphaned .tmp on next pass per §3.8 folder-mirror-orphan-state event

    Returns the path to the .tmp file (NOT the final mirror path).
    The caller is responsible for the atomic-rename step.
    """
    # v1.106 item 7 (task f01566e2bc2a): a mirror that carries the uid already is written where it is, under any
    # name; a new one is named by the switch (`<folder-slug>-<uid>.md` on, `<uid>.md` off), through the pair writer's
    # one resolver. Two files claiming the uid raise before anything is written.
    mirror_path = import_pair.entry_path(studio_root, folder_uid, title=folder_name)
    mirror_tmp = mirror_path.with_name(mirror_path.name + '.tmp')
    mirror_path.parent.mkdir(parents=True, exist_ok=True)

    content = render_folder_mirror(
        studio_root, folder_uid, folder_name, original_path,
        folder_marker_path_rel, parent_member, governance, mount_uid,
        mount_relpath, availability, created, created_by, modified,
        modified_by, schema_version, owner=owner,
    )
    mirror_tmp.write_text(content)
    return mirror_tmp, mirror_path


#: One index row the sealed writer refused. Indexes 0 and 1 are (uid, reason), the
#: shape MindBridge's 9d1cb10 recorded; type and title are what lets `ingest` report
#: the row by name.
IndexRowRefusal = namedtuple('IndexRowRefusal', ('uid', 'reason', 'type', 'title'))

#: Index rows a sealed write refused, in order. `cmd_ingest` runs each file's
#: create-sidecar with its output captured, so the WARN `_route_index_row` prints never
#: reached the operator on that path; ingest reads this list and reports each row.
_INDEX_ROW_REFUSALS = []

#: `ingest` exit status when every file was sidecarred and projected but one or more of
#: their index rows were refused (each is named in the report; the cure is printed).
INGEST_EXIT_INDEX_ROWS_UNWRITTEN = 3

_INDEX_ROW_CURE = 'python3 vault/tools/tropo-rebuild-index.py --reconcile --apply'


def _row_naming_a_slug_named_entry(studio_root, row):
    """The row, with `path` set when its entry is named `<slug>-<uid>.md` (v1.106 item 7, task f01566e2bc2a).

    These rows never carried a `path` (a row without one is read as `vault/files/<uid>.md`, which was always right
    for a bare entry). With the switch on the entry is `<slug>-<uid>.md` and that fallback names a file that does not
    exist (the independent read's F2), so the row says where the file is. A bare entry's row is left exactly as it
    was: no `path`, the same bytes as before. A uid no file carries, or two files carry, is left alone too."""
    uid = row.get('uid')
    if not uid or row.get('path'):
        return row
    gp = import_pair.governed_path
    try:
        found = gp.resolve_governed_path(str(uid), Path(studio_root), home='vault/files')
    except (gp.AmbiguousGovernedPath, gp.UnsafeGovernedPath, gp.FrontmatterTooLong, ValueError):
        return row
    if found is None or found.name == f"{uid}.md":
        return row
    return dict(row, path=found.relative_to(Path(studio_root).resolve()).as_posix())


def _route_index_row(studio_root, row):
    """Write one index row through the sealed writer, never a raw append.

    A raw append to vault/00-index.jsonl advances the JSONL and leaves the trust seal
    (.tropo-studio/locks/index-surfaces.meta.json) describing the old bytes, so the next
    sealed write or `tropo-rebuild-index.py --only` refuses with "does not match trusted
    index-surface metadata" until a full reconcile. `route_record` takes the index write
    lock, plans the upsert against both surfaces and re-stamps the seal in the same
    atomic write.

    Warn-safe, like the rest of this file's index sync: a refusal (seal already broken,
    archive surface missing, lock timeout) must not block sidecar creation, so it is
    recorded in `_INDEX_ROW_REFUSALS`, a WARN naming the cure is printed, and this
    returns False. The row is not lost: a full reconcile derives it from vault/files/.
    L1 f015e7123ab1, re-derived from MindBridge 9d1cb10.
    """
    row = _row_naming_a_slug_named_entry(studio_root, row)
    try:
        index_surfaces.route_record(studio_root, row)
        return True
    except (index_surfaces.IndexSurfaceRefusal, OSError, ValueError) as exc:
        _INDEX_ROW_REFUSALS.append(IndexRowRefusal(
            row.get('uid'), str(exc), row.get('type'), row.get('title'),
        ))
        print(
            f"WARN: index row for {row.get('uid')} was not written ({exc}). "
            f"Cure: {_INDEX_ROW_CURE}",
            file=sys.stderr,
        )
        return False


def append_projection_index_row(studio_root, uid, title, member_of_uid,
                                source_filename, source_relpath, description='',
                                mount_uid=None, mount_relpath=None, *, owner):
    """Append a vault/00-index.jsonl row for an external-artifact projection.

    v1.0.3 in-stream micro-amendment (v0.5.1 — surfaced by Stream B smoke-test 2026-05-14):
    extends §3.10 check 4 inline-sync to type:external-artifact projections. Without this,
    the folder mirror's ## Members section is empty on first-touch (closes the load-bearing
    UX promise of v1.28.0 — "every folder navigable from the moment the first sidecar lands").

    Idempotent: skips if a row with this UID already exists.
    Schema matches rebuild-index.py output so re-runs don't replace inconsistent fields.

    The row and its skip rules (a mount, no index yet, a uid already indexed) are the pair
    writer's, lib/import_pair.py (importer v2 f0150d693472), built from the same metadata dict as
    the sidecar and the entry; it is routed through the sealed writer here, `_route_index_row`.
    Mounted-folder adoption batches every authored projection through the canonical sealed writer
    after the walk, which is why a mount's row is not written here.
    """
    tool = f'{TOOL_NAME}-v{TOOL_VERSION}'
    meta = import_pair.pair_metadata(
        uid=uid, title=title, owner=owner, description=description, scope=import_scope(mount_uid),
        parent=member_of_uid, source_filename=source_filename, source_path=source_relpath,
        original_path=source_relpath, mount_uid=mount_uid, mount_relpath=mount_relpath,
        created=now_date(), created_by=tool, modified=now_date(), modified_by=tool,
    )
    import_pair.index_entry(studio_root, meta, _pair_render_helpers(),
                            lambda row: _route_index_row(studio_root, row))


def append_folder_mirror_index_row(studio_root, folder_uid, folder_name, original_path,
                                   folder_marker_path_rel,
                                   parent_member=TROPO_WORK_L0_UID,
                                   governance='tier-1-sidecar',
                                   mount_uid=None, mount_relpath=None, *, owner):
    """Append a vault/00-index.jsonl row for a folder-marker mirror.

    Per arch-spec §3.10 check 4 (v0.5 widened to include type:project): every
    folder-marker mirror authored by create-sidecar MUST have an index row at
    end of execution. Closes the fa026415-class index-sync defect for folder-markers.

    Schema matches what rebuild-index.py emits so re-runs don't replace inconsistent fields.
    Skips silently if index doesn't exist (first-gen Studio; rebuild-index will catch).
    """
    if mount_uid:
        return
    index_path = studio_root / VAULT_INDEX_RELPATH
    if not index_path.exists():
        return

    # If the row already exists for this UID, skip (idempotent on retro-fill paths).
    # Reading the whole index is cheap relative to the index-corruption risk of dup rows.
    try:
        with index_path.open('r') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get('uid') == folder_uid:
                    return  # already indexed
    except OSError:
        return  # don't block create-sidecar on index read failure

    row = {
        'uid': folder_uid,
        'type': 'project',
        'title': folder_name,
        'description': 'Imported folder governed by Tropo (vault-resident mirror of the on-disk .tropo-folder.md).',
        'state': 'active',
        'status': 'active',
        'stage': 'build',
        'owner': owner,
        'lifecycle': 'standing',
        'governance': governance,
        'source_folder_name': folder_name,
        'original_path': original_path,
        'mirror_of': folder_uid,
        'folder_marker_path': folder_marker_path_rel,
        'member_of': [parent_member],
        'created': now_date(),
        'modified': now_date(),
        'created_by': f'{TOOL_NAME}-v{TOOL_VERSION}',
        'modified_by': f'{TOOL_NAME}-v{TOOL_VERSION}',
        'schema_version': 2,
        # Keep the row saying what the file says. An index row that reads private
        # beside a mirror that reads external is two answers to one egress
        # question, and the classifier consults the row first; import_scope gives
        # a mount its own label and every in-tree folder the one default.
        'extraction_scope': import_scope(mount_uid),
        'availability': 'available',
        'projection_authority': 'derived-only',
        'tags': ['folder-marker-mirror', 'tropo-work', 'import-walker-authored'],
        'file_ext': 'md',
    }
    if mount_uid:
        row['mount_uid'] = mount_uid
        if mount_relpath is not None:
            row['mount_relpath'] = mount_relpath
    _route_index_row(studio_root, row)


def rebuild_folder_mirror(studio_root, folder_uid, folder_name, original_path,
                          folder_marker_path_rel,
                          parent_member=TROPO_WORK_L0_UID, governance='tier-1-sidecar'):
    """Rebuild the ## Members section of an existing folder mirror.

    Called when create-sidecar adds a new sidecar to a folder that already has a
    vault mirror — the Members section is registry-rebuilt to include the new sidecar.

    Idempotent. Survives deletions naturally per arch-spec §3.5.5 Amendment 1 v0.5.

    The mirror's frontmatter is preserved; only the ## Members section is regenerated.
    """
    mirror_path = import_pair.entry_path(studio_root, folder_uid)
    if not mirror_path.exists():
        # Retro-fill path: mirror doesn't exist; caller should invoke write_folder_mirror.
        return False

    text = mirror_path.read_text()
    new_members = _build_mirror_members_section(studio_root, folder_uid)

    # Replace existing ## Members section (between "## Members" header and the next "##" or EOF)
    # OR insert before the closing italics footer if no Members section yet.
    pattern_members = re.compile(r'\n## Members\n.*?(?=\n##|\n\*Mirror authored|\Z)', re.DOTALL)
    if pattern_members.search(text):
        text = pattern_members.sub('\n' + new_members.lstrip('\n').rstrip() + '\n', text)
    else:
        # Insert before the closing italics footer
        footer_anchor = '*Mirror authored by'
        if footer_anchor in text:
            text = text.replace(footer_anchor, new_members.rstrip() + '\n\n' + footer_anchor)
        else:
            text = text + '\n' + new_members

    # Update modified date
    text = re.sub(r'^modified: \S+', f'modified: {now_date()}', text, flags=re.MULTILINE)
    text = re.sub(r'^modified_by: \S+', f'modified_by: {TOOL_NAME}-v{TOOL_VERSION}', text, flags=re.MULTILINE)

    mirror_path.write_text(text)
    return True



def _serialize_original_styles_yaml(styles_dict):
    """Render the original_styles dict as a YAML block for projection frontmatter.

    Per arch-spec 5a89297a §3.4 schema. Output is indented to match the surrounding
    frontmatter at indent=2 (per Mike-A55 vault rebuild regex requirement memory pin).
    """
    lines = ['original_styles:']
    page = styles_dict.get('page', {})
    lines.append('  page:')
    lines.append(f'    width_dxa: {page.get("width_dxa", 12240)}')
    lines.append(f'    height_dxa: {page.get("height_dxa", 15840)}')
    lines.append(f'    orientation: {_yaml_str(page.get("orientation", "portrait"))}')
    lines.append('    margins_dxa:')
    margins = page.get('margins_dxa', {})
    for k in ('top', 'bottom', 'left', 'right'):
        lines.append(f'      {k}: {margins.get(k, 1440)}')
    df = styles_dict.get('default_font', {})
    lines.append('  default_font:')
    lines.append(f'    family: {_yaml_str(df.get("family", "Calibri"))}')
    lines.append(f'    size_half_pt: {df.get("size_half_pt", 22)}')
    lines.append(f'    color: {_yaml_str(df.get("color", "000000"))}')
    theme = styles_dict.get('theme', {})
    lines.append('  theme:')
    lines.append(f'    primary_color: {_yaml_str(theme.get("primary_color", "1F497D"))}')
    lines.append(f'    secondary_color: {_yaml_str(theme.get("secondary_color", "4F81BD"))}')
    named = styles_dict.get('named_styles') or []
    lines.append('  named_styles:')
    if not named:
        lines.append('    []')
    else:
        for s in named:
            lines.append(f'    - id: {_yaml_str(s.get("id", ""))}')
            if 'name' in s:
                lines.append(f'      name: {_yaml_str(s["name"])}')
            if 'font_family' in s:
                lines.append(f'      font_family: {_yaml_str(s["font_family"])}')
            if 'font_size_half_pt' in s:
                lines.append(f'      font_size_half_pt: {s["font_size_half_pt"]}')
            if 'bold' in s:
                lines.append(f'      bold: {"true" if s["bold"] else "false"}')
            if 'color' in s:
                lines.append(f'      color: {_yaml_str(s["color"])}')
            if 'spacing_before' in s:
                lines.append(f'      spacing_before: {s["spacing_before"]}')
            if 'spacing_after' in s:
                lines.append(f'      spacing_after: {s["spacing_after"]}')
    hf = styles_dict.get('headers_footers', {})
    lines.append('  headers_footers:')
    lines.append(f'    has_header: {"true" if hf.get("has_header") else "false"}')
    lines.append(f'    has_footer: {"true" if hf.get("has_footer") else "false"}')
    htp = hf.get('header_text_preview')
    ftp = hf.get('footer_text_preview')
    lines.append(f'    header_text_preview: {_yaml_str(htp) if htp else "null"}')
    lines.append(f'    footer_text_preview: {_yaml_str(ftp) if ftp else "null"}')
    lines.append(f'  sections_count: {styles_dict.get("sections_count", 1)}')
    sf = styles_dict.get('special_features', {})
    lines.append('  special_features:')
    lines.append(f'    has_macros: {"true" if sf.get("has_macros") else "false"}')
    lines.append(f'    has_embedded_fonts: {"true" if sf.get("has_embedded_fonts") else "false"}')
    lines.append(f'    has_custom_xml: {"true" if sf.get("has_custom_xml") else "false"}')
    lines.append(f'    has_watermark: {"true" if sf.get("has_watermark") else "false"}')
    return '\n'.join(lines)


def _projection_link(ref):
    """One markdown link in a projection body, for a stored source reference.

    A studio-relative reference is linkable from vault/files/ with `../../`, which is
    what this has always emitted. A mounted folder's absolute path has no relative
    form from the vault, so it is linked as-is.
    """
    return _url_quote_path(ref) if Path(ref).is_absolute() else f'../../{_url_quote_path(ref)}'


def render_unavailable_projection(metadata, mount_uid, availability):
    """Render a stable link-target tombstone with no source-derived edges.

    This is used only while a mounted source cannot be read. Identity metadata
    remains visible, but paths, membership edges, relations, and source links do
    not survive into the unavailable view.
    """
    uid = str(metadata.get('uid') or '')
    title = str(metadata.get('title') or metadata.get('source_filename') or uid)
    entry_type = str(metadata.get('type') or 'external-artifact')
    status = str(metadata.get('status') or 'active')
    owner = str(metadata.get('owner') or 'unknown')   # the indexer's own word for a record that names no owner; the tool is never an owner (L4)
    description = str(metadata.get('description') or '')
    content_class = content_class_policy.infer_content_class(
        metadata, Path('.'), Path('.')
    )
    created = str(metadata.get('created') or now_date())
    created_by = str(metadata.get('created_by') or owner)
    modified = str(metadata.get('modified') or created)
    modified_by = str(metadata.get('modified_by') or owner)
    schema_version = metadata.get('schema_version') or 2
    body_title = title.replace('`', "'").replace('\n', ' ')
    return f"""---
uid: {_yaml_str(uid)}
type: {entry_type}
status: {status}
title: {_yaml_str(title)}
content_class: {content_class}
owner: {_owner_scalar(owner)}
description: {_yaml_str(description)}
availability: {availability}
projection_authority: derived-only
mount_uid: {_yaml_str(mount_uid)}
created: {created}
created_by: {_owner_scalar(created_by)}
modified: {modified}
modified_by: {_owner_scalar(modified_by)}
schema_version: {schema_version}
---

# {body_title} (vault projection)

This document is currently unavailable because its mounted source cannot be
read. Its UID remains stable, so inbound links continue to resolve.

*Strictly derived link target. Source paths, body content, and source-derived
outgoing edges are intentionally absent while unavailable.*
"""


def _frontmatter_text(path):
    """Return exact frontmatter bytes without delimiters."""
    text = Path(path).read_text(encoding='utf-8')
    if not text.startswith('---'):
        raise ValueError(f'{path} has no YAML frontmatter')
    rest = text[3:].lstrip('\n')
    end = rest.find('\n---')
    if end < 0:
        raise ValueError(f'{path} has unterminated YAML frontmatter')
    return rest[:end]


def _replace_top_level_fields(frontmatter_text, replacements):
    """Replace named top-level YAML fields while preserving every other byte."""
    lines = frontmatter_text.splitlines()
    starts = []
    for index, line in enumerate(lines):
        match = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):(?:\s|$)', line)
        if match:
            starts.append((index, match.group(1)))
    ranges = {}
    for position, (start, key) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        ranges[key] = (start, end)

    output = []
    cursor = 0
    emitted = set()
    for start, key in starts:
        if start < cursor:
            continue
        end = ranges[key][1]
        output.extend(lines[cursor:start])
        if key in replacements:
            output.extend(str(replacements[key]).splitlines())
            emitted.add(key)
        else:
            output.extend(lines[start:end])
        cursor = end
    output.extend(lines[cursor:])
    for key, rendered in replacements.items():
        if key not in emitted and key not in ranges:
            output.extend(str(rendered).splitlines())
    return '\n'.join(output)


def render_projection_from_sidecar(
    sidecar_path,
    source_path,
    mount_uid,
    mount_root,
    availability='available',
    sidecar_reference=None,
):
    """Render a projection from the complete authoritative sidecar surface."""
    sidecar_path = Path(sidecar_path).resolve()
    source_path = Path(source_path).resolve()
    metadata = parse_frontmatter(sidecar_path)
    if availability != 'available':
        return render_unavailable_projection(metadata, mount_uid, availability)
    source_ref = str(source_path)
    sidecar_ref = str(sidecar_reference or sidecar_path)
    mount_relpath = mount_relative_path(mount_root, source_path)
    # The sidecar is the authority: a scope its owner declared there survives the
    # re-render. Hard-coding `external` here flipped an owner-marked private record
    # back to publishable on every mount reconcile (L1 f015e7123ab1, MindBridge
    # e614c77). A sidecar that declares none gets what a fresh import would.
    declared_scope = metadata.get('extraction_scope')
    if isinstance(declared_scope, str) and declared_scope.strip():
        scope = declared_scope.strip()
        scope_value = scope if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', scope) else _yaml_str(scope)
    else:
        scope_value = import_scope(mount_uid)
    replacements = {
        'source_sidecar': f'source_sidecar: {_yaml_str(sidecar_ref)}',
        'source_path': f'source_path: {_yaml_str(source_ref)}',
        'original_path': f'original_path: {_yaml_str(source_ref)}',
        'extraction_scope': f'extraction_scope: {scope_value}',
        'availability': 'availability: available',
        'projection_authority': 'projection_authority: derived-only',
        'mount_uid': f'mount_uid: {_yaml_str(mount_uid)}',
        # The check at filing's scoped receipt is SIDECAR_ONLY (lib/import_pair): the projection is what the index
        # reads, so it never carries it, even though it copies the rest of the sidecar (f01588146fda).
        'decision_check_receipt': '',
    }
    if mount_relpath is not None:
        replacements['mount_relpath'] = (
            f'mount_relpath: {_yaml_str(mount_relpath)}'
        )
    frontmatter = _replace_top_level_fields(
        _frontmatter_text(sidecar_path),
        replacements,
    )
    title = str(
        metadata.get('title')
        or metadata.get('source_filename')
        or metadata.get('uid')
        or ''
    )
    body_title = title.replace('`', "'").replace('\n', ' ')
    source_link = _projection_link(source_ref)
    sidecar_link = _projection_link(sidecar_ref)
    return f"""---
{frontmatter}
---

# {body_title} (vault projection)

**Relations**

(See authoritative sidecar frontmatter.)

**Source:** [{source_ref}]({source_link})
**Sidecar:** [{sidecar_ref}]({sidecar_link})

*Strictly derived from the authoritative sidecar. Hand edits are replaced and
reported by `tropo-folder.py reconcile`.*
"""


def render_vault_projection(uid, sidecar_relpath, source_relpath, title,
                            member_of_uid, source_filename, source_size_bytes,
                            source_mtime, source_hash, hash_function,
                            original_path, governance='tier-1-sidecar',
                            description='', original_styles=None, mount_uid=None,
                            mount_relpath=None, availability='available',
                            status='active', created=None,
                            created_by=None, modified=None, modified_by=None,
                            schema_version=2, *, owner):
    """Render the complete external-artifact projection without writing it.

    An available entry is rendered by the one pair renderer, lib/import_pair.py (importer v2
    f0150d693472), from the same metadata dict a sidecar is rendered from; an unavailable one is
    the mounted tombstone, render_unavailable_projection.
    """
    tool = f'{TOOL_NAME}-v{TOOL_VERSION}'
    meta = import_pair.pair_metadata(
        uid=uid, title=title, owner=owner, description=description,
        scope=import_scope(mount_uid), source_hash=source_hash, hash_function=hash_function,
        parent=member_of_uid, source_filename=source_filename, source_size_bytes=source_size_bytes,
        source_mtime=source_mtime, source_path=source_relpath, original_path=original_path,
        sidecar_ref=sidecar_relpath, governance=governance, original_styles=original_styles,
        mount_uid=mount_uid, mount_relpath=mount_relpath, status=status,
        created=created or now_date(), created_by=created_by or tool,
        modified=modified or created or now_date(), modified_by=modified_by or tool,
        schema_version=schema_version,
    )
    if availability != 'available':
        metadata = {
            'uid': uid,
            'type': 'external-artifact',
            'status': status,
            'title': title,
            'owner': meta['owner'],
            'description': description,
            'created': meta['created'],
            'created_by': meta['created_by'],
            'modified': meta['modified'],
            'modified_by': meta['modified_by'],
            'schema_version': schema_version,
            'source_hash': source_hash,
        }
        metadata['content_class'] = _external_content_class(source_relpath, metadata)
        return render_unavailable_projection(metadata, mount_uid, availability)
    return import_pair.render_entry(meta, _pair_render_helpers())


def write_rendered_projection(projection_path, content):
    """Place rendered projection bytes atomically, writing only on change."""
    projection_path = Path(projection_path)
    projection_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if projection_path.read_text(encoding='utf-8') == content:
            return projection_path
    except (OSError, UnicodeDecodeError):
        pass
    tmp = projection_path.with_suffix(projection_path.suffix + '.tmp')
    tmp.write_text(content, encoding='utf-8')
    os.replace(tmp, projection_path)
    return projection_path


def write_vault_projection(studio_root, uid, sidecar_relpath, source_relpath,
                          title, member_of_uid, source_filename, source_size_bytes,
                          source_mtime, source_hash, hash_function, original_path,
                          governance='tier-1-sidecar', description='',
                          original_styles=None, mount_uid=None, mount_relpath=None,
                          availability='available', status='active',
                          created=None, created_by=None, modified=None,
                          modified_by=None, schema_version=2, *, owner):
    """Author a vault projection at vault/files/<uid>.md (Tier 1).

    v1.0.1 fix (sa.skeptic round-2 P0-A4): projection now carries all required
    external-artifact fields per the capsule's Required Frontmatter contract.
    Per arch-spec §C.3 the projection's source_path is relative to Studio root
    (vs sidecar's relative-to-sidecar).

    v1.0.3 (v1.28.0 per arch-spec §3.5.5 Amendment 2 v0.5): accepts optional
    `original_styles` dict (per arch-spec §3.4 schema). When provided, emitted
    as an indented YAML block in the projection frontmatter. The field is OPTIONAL
    on external-artifact.capsule v1.1; pre-v1.28.0 projections + non-Office binaries
    remain valid without it.
    """
    projection_path = studio_root / 'vault' / 'files' / f'{uid}.md'
    content = render_vault_projection(
        uid, sidecar_relpath, source_relpath, title, member_of_uid,
        source_filename, source_size_bytes, source_mtime, source_hash,
        hash_function, original_path, governance, description, original_styles,
        mount_uid, mount_relpath, availability, status, created,
        created_by, modified, modified_by, schema_version, owner=owner,
    )
    return write_rendered_projection(projection_path, content)


# ==========================================================================
# Audit log
# ==========================================================================

def append_journal(studio_root, event):
    """Append an event row to journal.jsonl."""
    journal_path = studio_root / JOURNAL_RELPATH
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    with journal_path.open('a') as f:
        f.write(json.dumps(event) + '\n')


def make_event(action, target_uid, before=None, after=None, evidence='',
               category='routine', confidence=1.0, pattern_match=None,
               hash_function=None, applied=True, deferred_reason=None,
               run_uid='standalone', executive='standalone', trigger_path='user-invoked',
               reversible=True):
    """Compose an event row per arch-spec §C.8 schema."""
    return {
        'event_uid': generate_uid(),
        'timestamp': now_iso(),
        'run_uid': run_uid,
        'executive': executive,
        'trigger_path': trigger_path,
        'action': action,
        'reversible': reversible,
        'category': category,
        'confidence': confidence,
        'target_uid': target_uid,
        'pattern_match': pattern_match,
        'hash_function': hash_function,
        'before': before,
        'after': after,
        'evidence': evidence,
        'applied': applied,
        'applied_at': now_iso() if applied else None,
        'deferred_reason': deferred_reason,
    }


# ==========================================================================
# Categorization helpers
# ==========================================================================

def categorize_by_confidence(confidence):
    """Return category per the strict-inequality thresholds (arch-spec §C.5 Rule 2)."""
    if confidence >= THRESHOLD_ROUTINE:
        return 'routine'
    if confidence >= THRESHOLD_PATTERN:
        return 'pattern-matched'
    if confidence >= THRESHOLD_JUDGMENT:
        return 'judgment'
    return 'blocking'


# ==========================================================================
# Walk helpers
# ==========================================================================

class FolderScope:
    """A validated local subtree. None retains the historical whole-Studio walk."""

    def __init__(self, studio_root, folder, mounts=()):
        self.studio_root = studio_root
        self.folder = folder
        self.mounts = tuple(Path(m.path).resolve() for m in mounts if m.path)

    def contains(self, path):
        from lib.pair_move import inside
        path = self.studio_root / path
        if not inside(path, (self.folder,)):
            return False
        if any(path == mount or mount in path.parents for mount in self.mounts):
            return False
        return not any((p / '.tropo-studio/.tropo-mount.json').exists()
                       for p in (path, *path.parents)
                       if p == self.folder or self.folder in p.parents)

    def check_event(self, event):
        # Check actual write destinations too: an innocent source path does not
        # authorize a linked metadata directory or a reused unrelated mirror UID.
        paths = [event[k] for k in ('path', 'folder_path', 'sidecar_path') if event.get(k)]
        if not paths or event.get('mount_uid') or event.get('mount_root'):
            raise ValueError('scope refuses event outside the selected local folder')
        source = self.studio_root / event['path'] if event.get('path') else None
        if source:
            paths += [source.parent / '.tropo-studio',
                      source.parent / '.tropo-studio' / (source.name + '.tropo.md'),
                      source.parent / '.tropo-studio/.tropo-folder.md']
        if not all(self.contains(p) for p in paths):
            raise ValueError('scope refuses event outside the selected physical folder')
        from lib.pair_move import inside
        if not inside(self.studio_root / 'vault/files', (self.studio_root,)):
            raise ValueError('scope refuses linked central record directory')
        for p in paths:
            absolute = self.studio_root / p
            if absolute.name == '.tropo-folder.md' and absolute.exists():
                fm = parse_frontmatter(absolute)
                origin = fm.get('original_path')
                if origin and self.studio_root / origin != source.parent:
                    raise ValueError('scope refuses folder marker with unrelated origin')
                uid = fm.get('uid')
                if uid:
                    self.check_record(uid, source.parent)
        if event.get('uid') and source:
            self.check_record(event['uid'], source)

    def check_record(self, uid, origin):
        record = import_pair.entry_path(self.studio_root, uid)
        from lib.pair_move import inside
        if not inside(record, (self.studio_root / 'vault/files',)):
            raise ValueError('scope refuses linked central record')
        if record.exists():
            fm = parse_frontmatter(record)
            recorded = fm.get('original_path')
            if not recorded or self.studio_root / recorded != origin:
                raise ValueError('scope refuses central record with unrelated origin')
            for field in ('source_sidecar', 'folder_marker_path'):
                if fm.get(field) and not self.contains(fm[field]):
                    raise ValueError('scope refuses central record with unrelated authority')


def parse_walk_scope(value, studio_root):
    if value == 'full-studio':
        return None
    if not value.startswith('folder:'):
        raise SystemExit('Unsupported scope; use full-studio or folder:<studio-relative path>')
    relative = Path(value[len('folder:'):])
    if relative.is_absolute() or '..' in relative.parts:
        raise SystemExit('scope folder is outside the Studio or is not studio-relative')
    folder = studio_root / relative
    if folder == studio_root:
        raise SystemExit('scope folder cannot be the Studio root')
    if '.tropo-studio' in relative.parts:
        raise SystemExit('scope folder cannot be inside Studio metadata')
    # Compare physical and lexical paths, including symlinks that lead back inside.
    if folder != folder.resolve() or any(p.is_symlink() for p in (folder, *folder.parents) if p != studio_root and studio_root in p.parents):
        raise SystemExit('scope folder passes through a symlink')
    if not folder.is_dir():
        raise SystemExit('scope folder is missing or is not a directory')
    refusal = legacy_home.refusal(folder, studio_root)
    if refusal:
        raise SystemExit(refusal)
    patterns = parse_tropoignore(studio_root)
    if any(matches_ignore(p, True, patterns) for p in relative.parts):
        raise SystemExit('scope folder is excluded by the Studio ignore rules')
    # Reuse the mount owner's read-only registry API; never recover or adopt here.
    spec = _importlib_util.spec_from_file_location('_scope_folder_mounts', Path(__file__).with_name('tropo-folder.py'))
    module = _importlib_util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    try:
        mounts = module.mounts(studio_root)
    except module.FolderMountError as exc:
        raise SystemExit(f'scope mount registry refused: {exc}')
    for parent in (folder, *folder.parents):
        if parent == studio_root:
            break
        if (parent / module.MOUNT_ANCHOR_REL).exists():
            raise SystemExit('scope folder is inside a mount; use tropo-folder')
    for mount in mounts:
        if mount.path and (folder == Path(mount.path).resolve() or Path(mount.path).resolve() in folder.parents):
            raise SystemExit('scope folder is inside a registered mount; use tropo-folder')
    return FolderScope(studio_root, folder, mounts)


def find_governed_folders(studio_root, patterns, scope=None):
    """Yield (folder_path, marker_path) tuples for governed folders Studio-wide.

    v1.0.1 fix (sa.skeptic round-2 P0-A5): uses rglob over all .tropo-folder.md
    markers, independent of parent-chain governance. Previously this function only
    descended into folders whose ROOT-level parent was governed, missing orphan
    sub-folders authored beneath ungoverned parents. Now finds every governed
    folder regardless of parent chain. The orphan-sub-folder rule from §C.1
    (governed sub-folder requires governed parent OR vault-entity root) is
    enforced separately by check_external_artifact_typing / orphan-folder reporting,
    not by silent reconciler omission."""
    # Skip the Studio root's own .tropo-studio (institutional metadata, not folder-project)
    for marker in sorted((scope.folder if scope else studio_root).rglob('.tropo-folder.md')):
        folder = marker.parent.parent  # marker is at <folder>/.tropo-studio/.tropo-folder.md
        # Skip if any ancestor path component matches an ignore pattern (kernel folders, etc.)
        skip = False
        try:
            rel_parts = folder.relative_to(studio_root).parts
        except ValueError:
            continue
        for part in rel_parts:
            if matches_ignore(part, True, patterns):
                skip = True
                break
        if skip:
            continue
        # A marker retained under <folder>/<home>/ is history: it governs nothing (AC14, as amended).
        if legacy_home.LEGACY_SIDECARS in rel_parts:
            continue
        yield folder, marker


def _find_working_copies(studio_root):
    """Scan vault/files/ and return a map of projection_uid -> Path(working_copy).
    Only includes 'active' working-copies. Used by reconcile to detect if drift
    should trigger a re-versioning (re-extract)."""
    wc_map = {}
    vault_files = studio_root / 'vault' / 'files'
    if not vault_files.exists():
        return wc_map
    for p in vault_files.glob('*.md'):
        # Cheap check: working-copy files are usually small enough to parse fm
        try:
            fm = parse_frontmatter(p)
            if fm.get('type') == 'working-copy' and fm.get('state') == 'active':
                dfs = fm.get('derived_from')
                if dfs and isinstance(dfs, list) and len(dfs) > 0:
                    wc_map[dfs[0]] = p
                elif dfs and isinstance(dfs, str):
                    wc_map[dfs] = p
        except Exception:
            continue
    return wc_map


# ==========================================================================
# Commands
# ==========================================================================

def cmd_scan(args, studio_root):
    """Enumerate substrate; output UID-to-state map."""
    patterns = parse_tropoignore(studio_root)
    scope = parse_walk_scope(getattr(args, 'scope', 'full-studio'), studio_root)

    sidecars = []
    orphan_sources = []
    orphan_sidecars = []

    # Root-level files with sidecars in <root>/.tropo-studio/
    root_tropo_studio = studio_root / '.tropo-studio'
    root_sidecars = {}
    if root_tropo_studio.exists():
        for s in root_tropo_studio.glob('*.tropo.md'):
            source_name = s.name[:-len('.tropo.md')]
            root_sidecars[source_name] = s

    if scope:
        _enumerate_governed_folder(scope.folder, studio_root, patterns, sidecars, orphan_sources, orphan_sidecars)
        for row in sidecars:
            scope.check_event({'path': row['source_path'], 'sidecar_path': row['sidecar_path']})
        if not all(scope.contains(p.rstrip('/')) for p in orphan_sources):
            raise SystemExit('scope refuses linked source')
        if not all(scope.contains(row['sidecar_path']) for row in orphan_sidecars):
            raise SystemExit('scope refuses linked companion')
    for entry in ([] if scope else sorted(studio_root.iterdir())):
        if matches_ignore(entry.name, entry.is_dir(), patterns):
            continue
        if entry.name == legacy_home.LEGACY_SIDECARS:
            continue   # a retained home at the Studio root is history, not an orphan source (AC14, as amended)
        if entry.is_file():
            if entry.name in root_sidecars:
                fm = parse_frontmatter(root_sidecars[entry.name])
                sidecars.append({
                    'sidecar_path': str(root_sidecars[entry.name].relative_to(studio_root)),
                    'source_path': str(entry.relative_to(studio_root)),
                    'uid': fm.get('uid', ''),
                    'recorded_hash': fm.get('source_hash', ''),
                    'hash_function': fm.get('hash_function', ''),
                    'governance': fm.get('governance', 'tier-1-sidecar'),
                })
            else:
                orphan_sources.append(str(entry.relative_to(studio_root)))
        elif entry.is_dir():
            marker = entry / '.tropo-studio' / '.tropo-folder.md'
            if marker.exists():
                _enumerate_governed_folder(entry, studio_root, patterns, sidecars, orphan_sources, orphan_sidecars)
            else:
                orphan_sources.append(str(entry.relative_to(studio_root)) + '/')

    result = {
        'studio_root': str(studio_root),
        'sidecars': sidecars,
        'orphan_sources': orphan_sources,
        'orphan_sidecars': orphan_sidecars,
        'counts': {
            'sidecars': len(sidecars),
            'orphan_sources': len(orphan_sources),
            'orphan_sidecars': len(orphan_sidecars),
        },
    }
    print(json.dumps(result, indent=2))


def _enumerate_governed_folder(folder_path, studio_root, patterns, sidecars, orphan_sources, orphan_sidecars):
    """Recursively enumerate sidecars + sources in a governed folder."""
    tropo_studio = folder_path / '.tropo-studio'
    existing_sidecars = {}
    if tropo_studio.exists():
        for s in tropo_studio.glob('*.tropo.md'):
            source_name = s.name[:-len('.tropo.md')]
            existing_sidecars[source_name] = s

    actual_files = {}
    for entry in folder_path.iterdir():
        if entry.name == '.tropo-studio':
            continue
        if entry.name == legacy_home.LEGACY_SIDECARS:
            continue   # this folder's retained home: history, never a sub-folder or an orphan source (AC14, as amended)
        if entry.is_file() and not matches_ignore(entry.name, False, patterns):
            actual_files[entry.name] = entry
        elif entry.is_dir() and not matches_ignore(entry.name, True, patterns):
            sub_marker = entry / '.tropo-studio' / '.tropo-folder.md'
            if sub_marker.exists():
                _enumerate_governed_folder(entry, studio_root, patterns, sidecars, orphan_sources, orphan_sidecars)
            else:
                orphan_sources.append(str(entry.relative_to(studio_root)) + '/')

    # Match sidecars to sources
    for name, file_path in actual_files.items():
        if name in existing_sidecars:
            fm = parse_frontmatter(existing_sidecars[name])
            sidecars.append({
                'sidecar_path': str(existing_sidecars[name].relative_to(studio_root)),
                'source_path': str(file_path.relative_to(studio_root)),
                'uid': fm.get('uid', ''),
                'recorded_hash': fm.get('source_hash', ''),
                'hash_function': fm.get('hash_function', ''),
                'governance': fm.get('governance', 'tier-1-sidecar'),
            })
        else:
            orphan_sources.append(str(file_path.relative_to(studio_root)))

    # Sidecars with missing sources
    for name, sidecar_path in existing_sidecars.items():
        if name not in actual_files:
            fm = parse_frontmatter(sidecar_path)
            orphan_sidecars.append({
                'sidecar_path': str(sidecar_path.relative_to(studio_root)),
                'recorded_uid': fm.get('uid', ''),
                'recorded_source': fm.get('source_filename', name),
            })


class _FolderMirrorWriteFailed(OSError):
    """A new folder's ordered marker-and-mirror co-write failed.

    create-sidecar exits with this message, as it always has. The reconcile path's create reports
    it as the event's failure (an OSError, which `_apply_event` already turns into its error), as
    it reported a marker write that failed.
    """


def _ensure_import_folder(studio_root, parent_folder, mount_uid=None, mount_root=None, *, owner):
    """The folder-project a file below the Studio root is imported into: (folder_uid, mirror_action).

    The one folder resolution of create-sidecar and of the reconcile path's create (importer v2
    f0150d693472, AC2: the reconcile path wrote the marker only, with no mirror and no mirror row).
    A new folder gets its marker and its vault mirror by the ordered-write protocol, then its index
    row; a marker without a mirror has its mirror retro-filled; a folder with both has its Members
    line rebuilt after the pair lands. mirror_action is 'authored', 'retro-filled',
    'rebuilt-members', or None when a retro-fill failed (warned, and not fatal, as before).
    """
    tropo_studio = parent_folder / '.tropo-studio'
    marker_path = tropo_studio / '.tropo-folder.md'
    marker_rel = anchor_source_path(studio_root, marker_path, mount_uid, mount_root)
    folder_rel = anchor_source_path(studio_root, parent_folder, mount_uid, mount_root)
    folder_mount_relpath = mount_relative_path(mount_root, parent_folder)

    # What `original_path` carries on this folder's marker AND on its mirror
    # — validate.py's folder-mirror pair check requires the two to agree.
    # In-tree it is the studio-relative folder path it has always been.
    # Under a mount it is the folder's own marker: the folder itself is a
    # directory, and a directory-valued path field is a handle no consumer
    # in this tree can open, while the folder is still `parent.parent` of
    # the value stored. Absolute, like every other mount-anchored reference
    # here, so nobody has to guess which base it is relative to.
    folder_origin_rel = marker_rel if mount_uid else folder_rel

    folder_mirror_action = None
    if not marker_path.exists():
        # Fresh import: mint UID + author marker + mirror (ordered-write protocol)
        folder_uid = generate_uid()
        parent_member = resolve_mirror_parent_member(
            parent_folder, studio_root, mount_uid, mount_root=mount_root
        )
        mirror_tmp = None
        try:
            # Step 1: write mirror to .tmp (NOT visible to readers)
            mirror_tmp, mirror_final = write_folder_mirror(
                studio_root=studio_root,
                folder_uid=folder_uid,
                folder_name=parent_folder.name,
                original_path=folder_origin_rel,
                folder_marker_path_rel=marker_rel,
                parent_member=parent_member,
                mount_uid=mount_uid,
                mount_relpath=folder_mount_relpath,
                owner=owner,
            )
            # Step 2: write on-disk marker (atomic per single-write semantics)
            write_folder_marker(
                parent_folder, folder_uid, parent_folder.name, folder_origin_rel,
                parent_member=parent_member, owner=owner,
            )
            # Step 3: atomic-rename .tmp → .md (POSIX/NTFS atomic)
            os.replace(mirror_tmp, mirror_final)
            # Step 4: inline index append per §3.10 check 4 v0.5 widening
            append_folder_mirror_index_row(
                studio_root=studio_root,
                folder_uid=folder_uid,
                folder_name=parent_folder.name,
                original_path=folder_origin_rel,
                folder_marker_path_rel=marker_rel,
                parent_member=parent_member,
                mount_uid=mount_uid,
                mount_relpath=folder_mount_relpath,
                owner=owner,
            )
            folder_mirror_action = 'authored'
            print(f"Authored folder marker: {marker_path} (uid: {folder_uid})", file=sys.stderr)
            print(f"Authored folder mirror: {Path(mirror_final).relative_to(studio_root).as_posix()}", file=sys.stderr)
        except Exception as e:
            # Ordered-write cleanup: delete the .tmp file if it exists
            if mirror_tmp and Path(mirror_tmp).exists():
                try:
                    Path(mirror_tmp).unlink()
                except OSError:
                    pass
            raise _FolderMirrorWriteFailed(
                f"Folder mirror co-write failed: {e}. "
                f"Partial state may exist; reconciler will detect on next pass per "
                f"arch-spec §3.8 folder-mirror-orphan-state event."
            )
    else:
        # Marker exists. Resolve UID + handle retro-fill or members-refresh.
        fm = parse_frontmatter(marker_path)
        folder_uid = fm.get('uid', generate_uid())
        mirror_path = import_pair.entry_path(studio_root, folder_uid)

        if not mirror_path.exists():
            # Retro-fill: marker exists but no vault mirror (pre-v0.4 import OR
            # mid-write process-death recovery). Per arch-spec §3.5.5 Amendment 1 v0.5
            # retro-fill semantics: author mirror using existing UID.
            parent_member = resolve_mirror_parent_member(
                parent_folder, studio_root, mount_uid, mount_root=mount_root
            )
            mirror_tmp = None
            try:
                mirror_tmp, mirror_final = write_folder_mirror(
                    studio_root=studio_root,
                    folder_uid=folder_uid,
                    folder_name=parent_folder.name,
                    original_path=folder_origin_rel,
                    folder_marker_path_rel=marker_rel,
                    parent_member=parent_member,
                    mount_uid=mount_uid,
                    mount_relpath=folder_mount_relpath,
                    owner=owner,
                )
                os.replace(mirror_tmp, mirror_final)
                append_folder_mirror_index_row(
                    studio_root=studio_root,
                    folder_uid=folder_uid,
                    folder_name=parent_folder.name,
                    original_path=folder_origin_rel,
                    folder_marker_path_rel=marker_rel,
                    parent_member=parent_member,
                    mount_uid=mount_uid,
                    mount_relpath=folder_mount_relpath,
                    owner=owner,
                )
                folder_mirror_action = 'retro-filled'
                print(f"Retro-filled folder mirror: {Path(mirror_final).relative_to(studio_root).as_posix()} "
                      f"(existing marker UID)", file=sys.stderr)
            except Exception as e:
                if mirror_tmp and Path(mirror_tmp).exists():
                    try:
                        Path(mirror_tmp).unlink()
                    except OSError:
                        pass
                print(f"WARN: retro-fill of folder mirror failed: {e}", file=sys.stderr)
        else:
            # Marker + mirror both exist. ## Members section rebuild happens AFTER
            # the sidecar+projection are authored (so the new member is in the index).
            folder_mirror_action = 'rebuilt-members'
    return folder_uid, folder_mirror_action


def _extract_import_styles(source_path):
    """(original_styles or None, why it was skipped or None) for a source file.

    Style extraction at import time per arch-spec §3.5.5 Amendment 2 v0.5. The caller resolves the
    path to absolute (closes sa.cold-boot-007 X3). v1.28.0 scope: .docx only. A .docx whose
    extraction fails gets no field and a reason; it does not fail the import.
    """
    original_styles = None
    skipped_reason = None
    if source_path.suffix.lower() == '.docx':
        try:
            original_styles = office_styles.extract_office_styles(source_path)
            if original_styles is None:
                skipped_reason = 'recognized_docx_but_extraction_returned_none'
        except Exception as e:
            skipped_reason = f'extraction_exception: {type(e).__name__}: {e}'
            original_styles = None
    return original_styles, skipped_reason


#: What one create wrote, for the calling path's report and journal.
_ImportedPair = namedtuple(
    '_ImportedPair',
    ('uid', 'source_rel', 'source_hash', 'hash_function', 'original_styles', 'entry_relpath'),
)


def _create_import_pair(studio_root, source_path, sidecar_path, folder_uid, folder_mirror_action,
                        mount_uid=None, mount_root=None, run_uid='cli-standalone',
                        executive='cli-user', *, owner, work_project=None, uid=None, relations=None, revision_state=None,
                        source_fields=None):
    """The one create of a source file's governed pair, for every create path (importer v2 f0150d693472, AC2).

    create-sidecar (and ingest, which creates through it) and the reconcile path's create branch
    all come here, so one file gets one pair whichever path imports it: the same description (an
    Office file's dc:description, then dc:subject), the same style record (a .docx's
    original_styles), the entry's index row through the sealed writer, and the folder mirror's
    Members line. lib/import_pair.write_pair renders the sidecar and the entry from one metadata
    dict and places them as a pair.

    The values are the ones the walker has always written: the file name as title, the import scope,
    no relations; and the owner the caller resolved (lib/import_owner, L4, importer v2 AC3): never
    this tool. created_by and modified_by still name the tool that wrote the bytes.
    """
    source_rel_to_root = anchor_source_path(studio_root, source_path, mount_uid, mount_root)
    source_hash, hash_function = compute_hash(source_path)
    stat = source_path.stat()
    mtime_iso = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    uid = uid or generate_uid()

    # Auto-extract description from Office-binary core.xml (dc:description → dc:subject).
    description = _extract_office_description(source_path) or ''
    original_styles, style_extraction_skipped_reason = _extract_import_styles(source_path)

    tool = f'{TOOL_NAME}-v{TOOL_VERSION}'
    today = now_date()
    # The check at filing (f01588146fda): a project filing passes `source_fields(source_path, uid)`, which answers the
    # pair's decision-check state and the source's own date and basis (lib/project_check), so the pair is born with
    # them, in the one write, never patched on afterwards. Any other create passes none and writes what it always did.
    checked = dict(source_fields(source_path, uid) or {}) if source_fields else {}
    unknown = sorted(set(checked) - set(import_pair.CHECK_KEYS))
    if unknown:
        raise TypeError(f"source_fields answered keys that are not check keys: {unknown}")
    meta = import_pair.pair_metadata(
        uid=uid, title=source_path.name, owner=owner, description=description, **checked,
        tags=[], relations=relations or [], scope=import_scope(mount_uid), revision_state=revision_state,
        source_hash=source_hash, hash_function=hash_function, parent=folder_uid, work_project=work_project,
        content_sha256=_plain_sha256(source_path),
        source_filename=source_path.name, source_size_bytes=stat.st_size, source_mtime=mtime_iso,
        sidecar_source_path=f'../{source_path.name}', source_path=source_rel_to_root,
        original_path=source_rel_to_root,
        sidecar_ref=anchor_source_path(studio_root, sidecar_path, mount_uid, mount_root),
        governance='tier-1-sidecar', original_styles=original_styles,
        mount_uid=mount_uid, mount_relpath=mount_relative_path(mount_root, source_path),
        status='active', created=today, created_by=tool, modified=today, modified_by=tool,
        schema_version=2,
    )

    # If the folder has a mirror, its ## Members section is rebuilt once the projection's row is
    # in the index, so the registry walk picks the new sidecar up. (For 'authored' and
    # 'retro-filled' the mirror was written BEFORE the projection landed in the index, per the
    # ordered-write protocol; this makes first-touch Members correct.)
    member_line = None
    if folder_mirror_action in ('authored', 'retro-filled', 'rebuilt-members') and folder_uid != TROPO_WORK_L0_UID:
        parent_folder = source_path.parent

        def member_line():
            # Members-only rebuild; the mount fields the mirror already carries are
            # preserved because rebuild_folder_mirror rewrites the body, not the header.
            rebuild_folder_mirror(
                studio_root=studio_root,
                folder_uid=folder_uid,
                folder_name=parent_folder.name,
                original_path=anchor_source_path(studio_root, parent_folder, mount_uid, mount_root),
                folder_marker_path_rel=anchor_source_path(
                    studio_root, parent_folder / '.tropo-studio' / '.tropo-folder.md', mount_uid, mount_root),
            )

    written = import_pair.write_pair(
        studio_root, sidecar_path, meta, _pair_render_helpers(),
        route_row=lambda row: _route_index_row(studio_root, row),
        member_line=member_line,
    )

    # Style-extraction-skipped journal event (v0.5 per arch-spec §3.5.5 Amendment 2 +
    # closes sa.cold-boot-007 A1 "log" surface ambiguity — journal + STDERR; NOT ops.md).
    if style_extraction_skipped_reason:
        append_journal(studio_root, make_event(
            action='style_extraction_skipped',
            target_uid=uid,
            after={'projection_uid': uid, 'source_path': source_rel_to_root,
                   'failure_reason': style_extraction_skipped_reason},
            evidence=f'office_styles.extract_office_styles() failed for {source_rel_to_root}: {style_extraction_skipped_reason}',
            category='routine',
            confidence=1.0,
            hash_function=hash_function,
            run_uid=run_uid,
            executive=executive,
        ))
        print(f"WARN: style_extraction_skipped: {uid}: {style_extraction_skipped_reason}", file=sys.stderr)

    return _ImportedPair(
        uid, source_rel_to_root, source_hash, hash_function, original_styles,
        Path(written.entry_path).relative_to(studio_root).as_posix(),
    )


def _import_owner(args, studio_root, executive=None):
    """The owner this command's imports write: `lib/import_owner.resolve_owner` over the command's own --owner and --executive (or the `executive`
    a caller passes), a SystemExit that says how to cure a refusal (L4, f015339dfa76). The ONE resolver; the walker keeps no second one."""
    from lib import import_owner
    try:
        return import_owner.resolve_owner(
            studio_root, owner=getattr(args, 'owner', None),
            executive=executive if executive is not None else getattr(args, 'executive', None))[0]
    except (import_owner.OwnerRefused, import_owner.OwnerUnresolved) as exc:
        raise SystemExit(f"owner: {exc}")


def cmd_create_sidecar(args, studio_root):
    """Author sidecar + folder marker + vault mirror + vault projection for a single source file.

    v1.0.3 (v1.28.0 per arch-spec 5a89297a §3.5.5 v0.5):
    - Amendment 1: co-write folder-marker MIRROR at vault/files/<folder-uid>.md via
      ordered-write protocol (mirror.tmp → marker write → atomic-rename → index sync).
      Mirror appears in tropo-nav from the moment the first sidecar lands.
    - Amendment 2: populate `original_styles:` on projection for .docx files via the
      shared library function office_styles.extract_office_styles(). Failure modes:
      style extraction fails on .docx → log via journal + STDERR + omit field;
      do NOT fail create-sidecar.
    """
    source_path = Path(args.source).resolve()
    if is_project_board(source_path, studio_root):
        raise SystemExit("generated project boards are not user material")
    if not source_path.exists():
        raise SystemExit(f"Source file not found: {source_path}")
    if not source_path.is_file():
        raise SystemExit(f"Source is not a regular file: {source_path}")
    try:
        held_rel, held_reason = held_paths.Holds(studio_root, getattr(args, 'executive', None)).of(source_path)
    except held_paths.Unreadable as exc:
        raise SystemExit(str(exc))
    if held_reason:
        raise SystemExit(f"held {held_rel}: {held_reason}; nothing filed")

    # Mount context, when the caller has one. Absent (every pre-mount caller), every
    # anchor_source_path call below is the studio-relative string it always was, and
    # an out-of-tree source is refused with the message it always carried.
    mount_uid = getattr(args, 'mount_uid', None)
    mount_root = Path(getattr(args, 'mount_root')).resolve() if getattr(args, 'mount_root', None) else None
    # A retained copy is history, never a source to govern (AC14, as amended; Metis G152 1517, A213 2731). This is an ENTRY: ingest reaches it per
    # file, but a caller can name any path, so the check lives here and not only in the walks that find sources.
    in_home = legacy_home.refusal(source_path, mount_root or studio_root)
    if in_home:
        raise SystemExit(in_home)
    rel_to_root = anchor_source_path(studio_root, source_path, mount_uid, mount_root)
    # The owner of every record this import writes (L4, f015339dfa76): an explicit --owner, else the executive the run names, else the Studio's
    # principal; never the tool. Resolved before anything is written, so a refusal leaves no sidecar folder behind.
    owner = _import_owner(args, studio_root)

    parent_folder = source_path.parent
    tropo_studio = parent_folder / '.tropo-studio'
    sidecar_path = tropo_studio / f'{source_path.name}.tropo.md'

    if sidecar_path.exists():
        print(f"Sidecar already exists: {sidecar_path}", file=sys.stderr)
        sys.exit(0)

    tropo_studio.mkdir(parents=True, exist_ok=True)

    # Folder marker + vault mirror: only for non-root folders. Studio root is the
    # install context, not a folder-project; root-level sidecars use TROPO_WORK_L0_UID
    # as parent member (no on-disk marker, no mirror; the root project is implicit).
    folder_mirror_action = None  # one of: None / 'authored' / 'retro-filled' / 'rebuilt-members'
    if parent_folder == studio_root:
        folder_uid = TROPO_WORK_L0_UID
    else:
        try:
            folder_uid, folder_mirror_action = _ensure_import_folder(
                studio_root, parent_folder, mount_uid, mount_root, owner=owner)
        except _FolderMirrorWriteFailed as e:
            raise SystemExit(str(e))

    # The sidecar, the vault projection, its index row and the folder's Members line: the one
    # create every path shares (importer v2 f0150d693472, AC2).
    created = _create_import_pair(
        studio_root, source_path, sidecar_path, folder_uid, folder_mirror_action,
        mount_uid=mount_uid, mount_root=mount_root,
        run_uid=args.run_uid or 'cli-standalone', executive=args.executive or 'cli-user', owner=owner,
        work_project=getattr(args, 'work_project', None),
        source_fields=getattr(args, 'source_fields', None),
    )
    source_rel_to_root = str(rel_to_root)

    # Audit log (the standard create-sidecar event)
    append_journal(studio_root, make_event(
        action='create_sidecar',
        target_uid=created.uid,
        after={'path': source_rel_to_root, 'hash': created.source_hash,
               'folder_uid': folder_uid, 'folder_mirror_action': folder_mirror_action,
               'original_styles_populated': created.original_styles is not None},
        evidence=f'create-sidecar invoked via CLI for {source_rel_to_root}',
        category='routine',
        confidence=1.0,
        hash_function=created.hash_function,
        run_uid=args.run_uid or 'cli-standalone',
        executive=args.executive or 'cli-user',
    ))

    print(f"Sidecar created: {sidecar_path} (uid: {created.uid}, hash_function: {created.hash_function})")
    print(f"Projection:    {created.entry_relpath}", file=sys.stderr)
    if created.original_styles is not None:
        ns_count = len(created.original_styles.get('named_styles', []) or [])
        print(f"Original styles: populated ({ns_count} named styles)", file=sys.stderr)


def _detect_deltas_in_ungoverned_folders(studio_root, patterns, events,
                                         scan_root=None, mount_uid=None, mount_root=None):
    """Enumerate files inside ungoverned folders (fa026415 / v1.81 S1).

    Share-drop pattern: a brand-new folder dropped into 04-external-work/ has no
    `.tropo-folder.md` marker yet, so the governed-folder pass cannot see its files.
    This pass walks ungoverned directories and emits `new-uncompanioned-file` deltas
    so reconcile --apply has input on first encounter.

    `scan_root` defaults to 04-external-work/, which is where a share-drop lands in
    an unmounted Studio. A mounted folder is the same share-drop one directory
    outside the tree, so the folder-mount tool passes its own root and the mount
    context that names the resulting paths.
    """
    scan_root = Path(scan_root) if scan_root else (studio_root / '04-external-work')
    if not scan_root.exists():
        return
    # A scan root AT or INSIDE a retained home walks nothing and says why (AC14, as amended; Metis G152 1517, A213 2731). The prune below drops the
    # home as a directory it MEETS, so a walk that starts in it never meets it: this is the guard for that entry. A mount's root plays the Studio
    # root's part.
    in_home = legacy_home.refusal(scan_root, Path(mount_root) if mount_root else studio_root)
    if in_home:
        print(f"WARN: {in_home}", file=sys.stderr)
        return

    for dirpath, dirnames, filenames in os.walk(scan_root):
        folder = Path(dirpath)
        # The retained home is history, never walked (AC14, as amended; Metis G152 1510, A213 2724). This runs BEFORE the marker shortcut below,
        # because that shortcut `continue`s past the prune: below a GOVERNED parent the home used to be descended into and a plain file in it
        # emitted `new-uncompanioned-file`. Here the name is not a redundancy; it is the only thing that excludes the home on this path.
        dirnames[:] = [d for d in dirnames if d != legacy_home.LEGACY_SIDECARS]
        marker = folder / '.tropo-studio' / '.tropo-folder.md'
        if marker.exists():
            continue

        dirnames[:] = [
            d for d in dirnames
            if not d.startswith('.')
            and d not in KERNEL_INGEST_NEVER
            and not matches_ignore(d, True, patterns)
        ]

        for fn in sorted(filenames):
            if (fn.startswith('.') or fn.startswith('~$') or fn.startswith('~')
                    or fn.endswith('.tmp') or fn.endswith('.tropo.md')):
                continue
            if matches_ignore(fn, False, patterns):
                continue
            fpath = folder / fn
            if is_project_board(fpath, studio_root):
                continue
            sidecar = folder / '.tropo-studio' / f'{fn}.tropo.md'
            if sidecar.exists():
                continue
            rel = anchor_source_path(studio_root, fpath, mount_uid, mount_root)
            folder_rel = anchor_source_path(studio_root, folder, mount_uid, mount_root)
            events.append({
                'type': 'new-uncompanioned-file',
                'path': rel,
                'folder_path': folder_rel,
                'source_filename': fn,
                'mount_uid': mount_uid,
                'mount_root': str(mount_root) if mount_root else None,
                'confidence': 0.97,
                'action': 'create_sidecar',
                'evidence': (
                    f'File in ungoverned folder {folder_rel}/ without sidecar; '
                    f'first-encounter share-drop enumeration (fa026415).'
                ),
            })


def cmd_reconcile(args, studio_root):
    """Full reconciliation pass."""
    apply_writes = args.apply
    write_journal = args.write_journal or args.apply
    requested = getattr(args, 'scope', None)
    if apply_writes and requested is None:
        # A whole-Studio write is a choice somebody makes, never what happens when nobody said (owner pilot,
        # 2026-12-04: an unscoped apply filed unrelated loose files across the Studio). Nothing precedes this.
        raise SystemExit('reconcile --apply needs an explicit --scope; nothing was written.\n'
                         '  One folder:        --scope folder:<studio-relative path>\n'
                         '  The whole Studio:  --scope full-studio\n'
                         '  To bring files into a project, use vault/tools/tropo-project.py bring instead.')
    # only an absent scope means full-studio; an empty one (an unset shell variable) is refused as unsupported
    scope = parse_walk_scope('full-studio' if requested is None else requested, studio_root)

    if apply_writes:
        owner = _import_owner(args, studio_root)       # before the lock and before any write: a refusal leaves the Studio untouched (L4)
        from contextlib import nullcontext
        # A mutating retry must first finish native index recovery. Selection
        # validation above still precedes every lock/recovery write.
        indexed = (studio_root / 'vault/00-index.jsonl').is_file()
        with (index_surfaces.index_write_lock(studio_root) if scope or indexed else nullcontext()), ReconcilerLock(studio_root):
            _do_reconcile(studio_root, apply_writes=True, write_journal=write_journal,
                          run_uid=args.run_uid or generate_uid(),
                          executive=args.executive or 'cli-standalone', owner=owner, scope=scope)
    else:
        _do_reconcile(studio_root, apply_writes=False, write_journal=False,
                      run_uid='dry-run', executive='cli-standalone', scope=scope)


def _do_reconcile(studio_root, apply_writes, write_journal, run_uid, executive, owner=None, scope=None):
    """Core reconcile logic."""
    started_at = time.time()
    patterns = parse_tropoignore(studio_root)

    wc_map = _find_working_copies(studio_root)
    events = []
    refresh_view = _source_refresh_view(studio_root)

    # Pass 1: root-level files (Studio root isn't itself a folder-project;
    # sidecars for root-level files live at <root>/.tropo-studio/<filename>.tropo.md)
    if scope is None:
        _detect_deltas_at_root(studio_root, patterns, events, wc_map, refresh_view=refresh_view)

    # Pass 2: governed folders (recursive)
    for folder, marker in find_governed_folders(studio_root, patterns, scope=scope):
        _detect_deltas_in_folder(folder, studio_root, patterns, events, wc_map, refresh_view=refresh_view)

    # Pass 3: ungoverned folders under 04-external-work/ (fa026415)
    external = studio_root / '04-external-work'
    if scope is None:
        _detect_deltas_in_ungoverned_folders(studio_root, patterns, events)
    elif scope.folder == external or external in scope.folder.parents:
        _detect_deltas_in_ungoverned_folders(studio_root, patterns, events, scan_root=scope.folder)

    # Validate the entire proposal before the first source mutation. Do not print
    # rejected event paths (including evidence strings) outside the selection.
    if scope:
        try:
            for event in events:
                scope.check_event(event)
        except ValueError as exc:
            raise SystemExit(str(exc))

    # Categorize + assign confidence per arch-spec §C.5 Rule 6
    # Application happens for routine + pattern-matched events
    applied_count = 0
    deferred_count = 0

    for event in events:
        category = categorize_by_confidence(event['confidence'])
        event['category'] = category

        if apply_writes and category in ('routine', 'pattern-matched'):
            success, err = _apply_event(studio_root, event, run_uid, executive, owner=owner, scope=scope)
            event['applied'] = success
            event['applied_at'] = now_iso() if success else None
            event['deferred_reason'] = err
            if success:
                applied_count += 1
            else:
                deferred_count += 1
        else:
            event['applied'] = False
            event['applied_at'] = None
            event['deferred_reason'] = 'dry-run' if not apply_writes else 'category-deferred'
            deferred_count += 1

        if write_journal:
            append_journal(studio_root, _event_to_journal_row(event, run_uid, executive))

    duration_ms = int((time.time() - started_at) * 1000)
    summary = {
        'run_uid': run_uid,
        'executive': executive,
        'studio_root': str(studio_root),
        'apply_writes': apply_writes,
        'write_journal': write_journal,
        'duration_ms': duration_ms,
        'total_events_after_pattern_match': len(events),
        'events_applied': applied_count,
        'events_deferred': deferred_count,
        'events_by_category': {
            'routine': sum(1 for e in events if e['category'] == 'routine'),
            'pattern_matched': sum(1 for e in events if e['category'] == 'pattern-matched'),
            'judgment': sum(1 for e in events if e['category'] == 'judgment'),
            'blocking': sum(1 for e in events if e['category'] == 'blocking'),
        },
        'events': events,
    }
    print(json.dumps(summary, indent=2))


def _source_refresh_api():
    # Some supported callers load this file without registering its module.
    from types import SimpleNamespace
    return SimpleNamespace(_plain_sha256=_plain_sha256, compute_hash=compute_hash,
                           OFFICE_EXTENSIONS=OFFICE_EXTENSIONS, PDF_EXTENSIONS=PDF_EXTENSIONS,
                           now_date=now_date)


def _source_refresh_view(studio_root):
    from lib.import_apply import source_refresh_view
    try:
        return source_refresh_view(studio_root)
    except (OSError, ValueError, RuntimeError) as exc:
        return exc  # report an unavailable comparison per event, before writing


def _source_refresh_assessment(studio_root, source, front, current_hash, view):
    from lib.import_apply import source_refresh_needed
    recorded = front.get('content_sha256')
    if not recorded and front.get('hash_function') == 'sha256':
        recorded = front.get('source_hash')
    if recorded and _plain_sha256(source) != recorded:
        return 'content-change', None
    if not recorded:
        # A stable identifier proves identity, not earlier bytes. Establish an
        # explicit one-time baseline without claiming an edit or re-extracting.
        kind = 'content-change' if current_hash != front.get('source_hash') else 'source-baseline'
        return kind, None
    try:
        if source_refresh_needed(studio_root, source, _source_refresh_api(), view=view):
            return 'source-repair', None
    except (OSError, ValueError, RuntimeError) as exc:
        return 'source-repair', str(exc)
    return None, None


def _detect_deltas_at_root(studio_root, patterns, events, wc_map=None, *, refresh_view=None):
    """Detect deltas for root-level files. Root isn't a folder-project;
    sidecars live at <root>/.tropo-studio/<filename>.tropo.md."""
    wc_map = wc_map or {}
    tropo_studio = studio_root / '.tropo-studio'
    existing_sidecars = {}
    if tropo_studio.exists():
        for s in tropo_studio.glob('*.tropo.md'):
            source_name = s.name[:-len('.tropo.md')]
            existing_sidecars[source_name] = s

    # Root-level files (not directories, not ignored)
    actual_files = {}
    for entry in studio_root.iterdir():
        if entry.is_file() and not matches_ignore(entry.name, entry.is_dir(), patterns):
            actual_files[entry.name] = entry

    # New uncompanioned files at root
    for name, fp in actual_files.items():
        if name not in existing_sidecars:
            events.append({
                'type': 'new-uncompanioned-file',
                'path': str(fp.relative_to(studio_root)),
                'folder_path': '.',
                'source_filename': name,
                'confidence': 0.97,
                'action': 'create_sidecar',
                'evidence': f'Root-level file {name} lacks sidecar; auto-index.',
            })

    # Orphan sidecars at root
    for name, sidecar_path in existing_sidecars.items():
        if name not in actual_files:
            fm = parse_frontmatter(sidecar_path)
            events.append({
                'type': 'orphan-sidecar',
                'sidecar_path': str(sidecar_path.relative_to(studio_root)),
                'recorded_uid': fm.get('uid', ''),
                'recorded_source': fm.get('source_filename', name),
                'confidence': 0.40,
                'action': 'surface_to_user',
                'evidence': f'Root-level sidecar {sidecar_path.name} has no source file; user resolution.',
            })

    # Content-change for root-level files
    for name, fp in actual_files.items():
        if name in existing_sidecars:
            fm = parse_frontmatter(existing_sidecars[name])
            recorded_hash = fm.get('source_hash', '')
            recorded_fn = fm.get('hash_function', 'sha256')
            if not recorded_hash:
                continue
            current_hash, current_fn = compute_hash(fp)
            event_type, refresh_error = _source_refresh_assessment(studio_root, fp, fm, current_hash, refresh_view)
            if event_type:
                uid = fm.get('uid', '')
                wc_path = wc_map.get(uid)
                action = 'update_sidecar_metadata'
                confidence = 0.96
                evidence = f'{event_type} on root-level {name}.'

                if event_type == 'content-change' and wc_path and fp.suffix.lower() == '.docx':
                    wc_fm = parse_frontmatter(wc_path)
                    # Heuristic for agent edits: modified > created
                    if wc_fm.get('modified') != wc_fm.get('created'):
                        action = 'judgment'
                        confidence = 0.45  # requires human resolution
                        evidence = f'Conflict: Word edit drifted on {name} AND vault working-copy was edited by agent.'
                    else:
                        action = 'reversion'
                        confidence = 0.98  # highly routine: flow Word edit into vault
                        evidence = f'Word edit detected on {name}; auto-reversioning vault working-copy.'

                events.append({
                    'type': event_type,
                    'refresh_error': refresh_error,
                    'path': str(fp.relative_to(studio_root)),
                    'sidecar_path': str(existing_sidecars[name].relative_to(studio_root)),
                    'uid': uid,
                    'old_hash': recorded_hash,
                    'new_hash': current_hash,
                    'old_hash_function': recorded_fn,
                    'new_hash_function': current_fn,
                    'confidence': confidence,
                    'action': action,
                    'evidence': evidence,
                })


def _detect_deltas_in_folder(folder_path, studio_root, patterns, events, wc_map=None,
                             mount_uid=None, mount_root=None, *, refresh_view=None):
    """Detect substrate deltas in a governed folder.

    The optional mount context names paths in the emitted events relative to a mount
    rather than the Studio tree, so this pass runs unchanged over a folder that lives
    outside the tree. Unset, every path in the events is the studio-relative string
    it has always been.
    """
    wc_map = wc_map or {}
    tropo_studio = folder_path / '.tropo-studio'
    existing_sidecars = {}
    if tropo_studio.exists():
        for s in tropo_studio.glob('*.tropo.md'):
            source_name = s.name[:-len('.tropo.md')]
            existing_sidecars[source_name] = s

    actual_files = {}
    for entry in folder_path.iterdir():
        if entry.name == '.tropo-studio':
            continue
        if is_project_board(entry, studio_root):
            continue
        if entry.is_file() and not matches_ignore(entry.name, entry.is_dir(), patterns):
            actual_files[entry.name] = entry

    # New uncompanioned files
    for name, fp in actual_files.items():
        if name not in existing_sidecars:
            events.append({
                'type': 'new-uncompanioned-file',
                'path': anchor_source_path(studio_root, fp, mount_uid, mount_root),
                'folder_path': (anchor_source_path(studio_root, folder_path, mount_uid, mount_root)
                                if folder_path != studio_root else '.'),
                'source_filename': name,
                'mount_uid': mount_uid,
                'mount_root': str(mount_root) if mount_root else None,
                'confidence': 0.97,
                'action': 'create_sidecar',
                'evidence': f'File present in governed folder {folder_path.name}/ without sidecar; auto-index.',
            })

    # Orphan sidecars
    for name, sidecar_path in existing_sidecars.items():
        if name not in actual_files:
            fm = parse_frontmatter(sidecar_path)
            events.append({
                'type': 'orphan-sidecar',
                'sidecar_path': anchor_source_path(studio_root, sidecar_path, mount_uid, mount_root),
                'recorded_uid': fm.get('uid', ''),
                'recorded_source': fm.get('source_filename', name),
                'mount_uid': mount_uid,
                'mount_root': str(mount_root) if mount_root else None,
                'confidence': 0.40,
                'action': 'surface_to_user',
                'evidence': f'Sidecar {sidecar_path.name} has no source file; could be deleted source, moved file, or stale sidecar.',
            })

    # Content-change detection
    for name, fp in actual_files.items():
        if name in existing_sidecars:
            fm = parse_frontmatter(existing_sidecars[name])
            recorded_hash = fm.get('source_hash', '')
            recorded_fn = fm.get('hash_function', 'sha256')
            if not recorded_hash:
                continue
            current_hash, current_fn = compute_hash(fp)
            event_type, refresh_error = _source_refresh_assessment(studio_root, fp, fm, current_hash, refresh_view)
            if event_type:
                uid = fm.get('uid', '')
                wc_path = wc_map.get(uid)
                action = 'update_sidecar_metadata'
                confidence = 0.96
                evidence = f'{event_type} on {fp.name}.'

                if event_type == 'content-change' and wc_path and fp.suffix.lower() == '.docx':
                    wc_fm = parse_frontmatter(wc_path)
                    if wc_fm.get('modified') != wc_fm.get('created'):
                        action = 'judgment'
                        confidence = 0.45
                        evidence = f'Conflict: Word edit drifted on {fp.name} AND vault working-copy was edited by agent.'
                    else:
                        action = 'reversion'
                        confidence = 0.98
                        evidence = f'Word edit detected on {fp.name}; auto-reversioning vault working-copy.'

                events.append({
                    'type': event_type,
                    'refresh_error': refresh_error,
                    'path': anchor_source_path(studio_root, fp, mount_uid, mount_root),
                    'sidecar_path': anchor_source_path(
                        studio_root, existing_sidecars[name], mount_uid, mount_root),
                    'uid': uid,
                    'mount_uid': mount_uid,
                    'mount_root': str(mount_root) if mount_root else None,
                    'old_hash': recorded_hash,
                    'new_hash': current_hash,
                    'old_hash_function': recorded_fn,
                    'new_hash_function': current_fn,
                    'confidence': confidence,
                    'action': action,
                    'evidence': evidence,
                })


def _apply_event(studio_root, event, run_uid, executive, owner=None, scope=None):
    """Apply a single event. Returns (success_bool, error_message_or_None).

    `owner` is the resolved owner a create writes (L4): callers that know it pass it (reconcile resolves it once, up front); a caller that passes
    none gets it resolved here from `executive` and then the Studio's principal, and a refusal is this event's error, with nothing written."""
    action = event.get('action')

    try:
        if scope:
            scope.check_event(event)
        if action == 'create_sidecar':
            if owner is None:
                try:
                    owner = _import_owner(None, studio_root, executive=executive)
                except SystemExit as refused:
                    return False, str(refused)
            # Reuse cmd_create_sidecar logic via direct call
            source_relpath = event.get('path')
            mount_uid = event.get('mount_uid')
            mount_root = Path(event['mount_root']).resolve() if event.get('mount_root') else None
            # An absolute reference wins this join, so a mounted folder's file
            # resolves through the same line an in-tree one always has.
            source_path = studio_root / source_relpath
            if not source_path.exists():
                return False, f"Source not found: {source_path}"
            try:
                held_rel, held_reason = held_paths.Holds(studio_root, executive).of(source_path)
            except held_paths.Unreadable as exc:
                return False, str(exc)
            if held_reason:
                return False, f"held {held_rel}: {held_reason}"

            parent_folder = source_path.parent
            tropo_studio = parent_folder / '.tropo-studio'
            sidecar_path = tropo_studio / f'{source_path.name}.tropo.md'
            if sidecar_path.exists():
                return True, None  # Already exists; treat as no-op success

            tropo_studio.mkdir(parents=True, exist_ok=True)
            if parent_folder == studio_root:
                # KEPT AS IT WAS, AND RAISED (importer v2 f0150d693472, builder I1): a file at the
                # Studio root gets a folder marker AT THE ROOT here, with a fresh uid it is then
                # parented to, where cmd_create_sidecar parents it to the Tropo Work hub and writes
                # no marker. AC2 does not describe that divergence, so it is not decided here.
                folder_mirror_action = None
                marker_path = tropo_studio / '.tropo-folder.md'
                if not marker_path.exists():
                    folder_uid = generate_uid()
                    write_folder_marker(
                        parent_folder, folder_uid, parent_folder.name,
                        anchor_source_path(studio_root, marker_path, mount_uid, mount_root)
                        if mount_uid else '.',
                        parent_member=resolve_mirror_parent_member(
                            parent_folder, studio_root, mount_uid, mount_root=mount_root
                        ),
                        owner=owner,
                    )
                else:
                    fm = parse_frontmatter(marker_path)
                    folder_uid = fm.get('uid', generate_uid())
            else:
                # The folder resolution create-sidecar uses: the marker AND the vault mirror
                # (ordered write) and the mirror's index row. A failure is an OSError and becomes
                # this event's error below, as a failed marker write always did.
                folder_uid, folder_mirror_action = _ensure_import_folder(
                    studio_root, parent_folder, mount_uid, mount_root, owner=owner)

            # The pair, its index row and the folder's Members line: the one create every path
            # shares (importer v2 f0150d693472, AC2). This path used to write its own pair with no
            # description, no style record, no index row and no member line.
            created = _create_import_pair(
                studio_root, source_path, sidecar_path, folder_uid, folder_mirror_action,
                mount_uid=mount_uid, mount_root=mount_root, run_uid=run_uid, executive=executive, owner=owner,
            )
            event['target_uid'] = created.uid
            event['hash_function'] = created.hash_function
            event['after'] = {'path': created.source_rel, 'hash': created.source_hash}
            return True, None

        elif action == 'update_sidecar_metadata':
            # Hash drift; update sidecar's source_hash + mtime
            return _apply_update_sidecar_metadata(studio_root, event)

        elif action == 'reversion':
            # Re-extract a new working-copy version using tropo-extract.py
            projection_uid = event.get('uid')
            if not projection_uid:
                return False, "Missing projection uid for reversion"

            import subprocess
            # Invoke tropo-extract --force --skip-lock
            # 561d3c75.py is the UID for tropo-extract.py per registry.
            te_path = studio_root / 'vault' / 'tools' / 'tropo-extract.py'
            if not te_path.exists():
                return False, f"tropo-extract tool not found at {te_path}"

            cmd = [
                sys.executable, str(te_path),
                '--projection', projection_uid,
                '--force',
                '--skip-lock',
                '--studio-root', str(studio_root),
                '--executive', executive,
                '--run-uid', run_uid,
            ]
            try:
                # Use capture_output=True to keep stdout/stderr out of our JSON summary
                proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
                # If extraction succeeded, we MUST update the sidecar's source_hash
                # so the reconciler doesn't see drift again.
                success, err = _apply_update_sidecar_metadata(studio_root, event)
                return success, err
            except subprocess.CalledProcessError as e:
                return False, f"tropo-extract failed (exit {e.returncode}): {e.stderr}"

        elif action == 'surface_to_user' or action == 'judgment':
            # No substrate write; just defer
            return False, f'{action} is deferred to executive; no auto-application'

        else:
            return False, f"Action '{action}' not implemented in v1.0"

    except (OSError, ValueError, KeyError, RuntimeError) as e:
        return False, f"Apply error: {e}"


def _apply_update_sidecar_metadata(studio_root, event):
    """Refresh the pair and indexes through the activation/CLI shared writer."""
    sidecar_relpath = event.get('sidecar_path')
    new_hash = event.get('new_hash')
    new_fn = event.get('new_hash_function', 'sha256')
    if not sidecar_relpath or not new_hash:
        return False, "Missing sidecar_path or new_hash"
    sidecar_path = studio_root / sidecar_relpath
    if not sidecar_path.exists():
        return False, f"Sidecar not found: {sidecar_path}"
    from lib.import_apply import refresh_source
    from lib.project_inbox import _tool
    source = sidecar_path.parent.parent / sidecar_path.name[:-len('.tropo.md')]
    try:
        if event.get('refresh_error'):
            return False, event['refresh_error']
        mount_root = None
        if event.get('mount_uid'):
            mounts = _tool('tropo-folder').mounts(studio_root)
            owned = [m for m in mounts if m.mount_uid == event['mount_uid'] and m.state == 'adopted']
            if len(owned) != 1 or Path(owned[0].path).resolve() != Path(event.get('mount_root') or '').resolve():
                return False, 'source refresh requires its registered adopted mount'
            mount_root = Path(owned[0].path).resolve()
        refresh_source(studio_root, source, _source_refresh_api(),
                       _tool('tropo-rebuild-index').freshen_many, actor=f'{TOOL_NAME}-v{TOOL_VERSION}',
                       mount_root=mount_root)
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        return False, f'Apply error: {exc}'
    return True, None


def _event_to_journal_row(event, run_uid, executive):
    """Convert an internal event dict to the journal row schema."""
    return make_event(
        action=event.get('action', 'unknown'),
        target_uid=event.get('target_uid', event.get('uid', event.get('recorded_uid', 'unknown'))),
        before=event.get('before'),
        after=event.get('after'),
        evidence=event.get('evidence', ''),
        category=event.get('category', 'judgment'),
        confidence=event.get('confidence', 0.5),
        pattern_match=event.get('pattern_match'),
        hash_function=event.get('hash_function') or event.get('new_hash_function'),
        applied=event.get('applied', False),
        deferred_reason=event.get('deferred_reason'),
        run_uid=run_uid,
        executive=executive,
        trigger_path='scheduled',
        reversible=event.get('action') not in ('mint_new_uid', 'surface_to_user'),
    )


def cmd_apply(args, studio_root):
    """Apply a single categorized event from JSON (--event or stdin)."""
    scope = parse_walk_scope(getattr(args, 'scope', 'full-studio'), studio_root)
    if args.event:
        event = json.loads(args.event)
    else:
        event = json.load(sys.stdin)
    if scope:
        try:
            scope.check_event(event)
        except ValueError as exc:
            raise SystemExit(str(exc))
        category = event.get('category')
        confidence = event.get('confidence')
        if (category in ('judgment', 'blocking') or
                (isinstance(confidence, (int, float)) and
                 categorize_by_confidence(confidence) in ('judgment', 'blocking'))):
            raise SystemExit('Scoped apply defers judgment and blocking events to the executive')
    owner = _import_owner(args, studio_root) if event.get('action') == 'create_sidecar' else None
    with contextlib.ExitStack() as locks:
        if scope:
            locks.enter_context(index_surfaces.index_write_lock(studio_root, recover=False))
            locks.enter_context(ReconcilerLock(studio_root))
        success, err = _apply_event(studio_root, event,
                                run_uid=args.run_uid or 'apply-single',
                                executive=args.executive or 'cli-user', owner=owner, scope=scope)
        if success:
            append_journal(studio_root, _event_to_journal_row({**event, 'applied': True}, args.run_uid or 'apply-single', args.executive or 'cli-user'))
    if success:
        print(json.dumps({'applied': True, 'event': event}, indent=2))
    else:
        print(json.dumps({'applied': False, 'error': err, 'event': event}, indent=2))
        sys.exit(2)


def cmd_promote_folder(args, studio_root):
    raise SystemExit("promote-folder is Phase 2 (v1.26.0+) scope. Not implemented in v1.25.0.")


def cmd_extract(args, studio_root):
    raise SystemExit("extract is Phase 2 (v1.26.0+) scope. Not implemented in v1.25.0.")


# ==========================================================================
# CLI
# ==========================================================================

_GENERATED_RELEASE_BOARD = re.compile(rb'<meta name="board-inputs" content="[^"]*">\s*<meta name="board-sources" content="'
                                      rb'|<title>Release board withheld</title>')


def is_project_board(path, studio_root):
    """Reserved generated files only at a project's root; board.md is user work."""
    try:
        relative = Path(path).relative_to(studio_root)
    except ValueError:
        return False
    if len(relative.parts) != 3 or relative.parts[0] != 'projects':
        return False
    if relative.name in {relative.parts[1] + '-board.md', relative.parts[1] + '-board.html'}:
        return True
    # A release board, by the stamp its command leaves near its top; a person's own page of that name is theirs to file.
    # A link or anything but an ordinary file is never opened here: the callers' own rules say what becomes of it.
    if relative.name != 'release-board.html' or Path(path).is_symlink() or not Path(path).is_file():
        return False
    try:
        with open(path, 'rb') as handle:
            return bool(_GENERATED_RELEASE_BOARD.search(handle.read(65536)))
    except OSError:
        return False


#: What `ingest_files` left alone because an open operation holds the path, as (path, reason), and the warning of each
#: project whose hold record it could not read (that project files nothing this time): appended by `ingest_files`,
#: reported by `cmd_ingest` (lib/held_paths, f015d8ac0dc6 AC10 as amended).
_HELD_FILES = []
_HOLD_WARNINGS = []


def ingest_files(args, studio_root, *, check_folder=None):
    """One gesture: recursively scan a source root (default 04-external-work/) and
    create a sidecar + vault projection for every NEW file. The user names no
    files — this finds everything ungoverned. Idempotent: files already governed
    (sidecar present) or matching .tropoignore / kernel-never / hidden are skipped.

    v1.70 hardening (Mike-G77 one-gesture directive 2026-06-13): the import on-ramp
    was scan + per-file create-sidecar; this collapses it to a single zero-arg call.
    Reuses cmd_create_sidecar per new file (the battle-tested path) — no duplication.
    """
    import io as _io
    import contextlib as _ctx
    import types as _types

    patterns = parse_tropoignore(studio_root)
    root_rel = getattr(args, 'root', None) or '04-external-work'
    # An absolute --root wins the join, which is how a mounted folder outside the
    # Studio tree is ingested; a relative one is resolved under the Studio exactly
    # as before.
    scan_root = (studio_root / root_rel).resolve()
    if not scan_root.exists():
        raise SystemExit(f"ingest root not found: {scan_root} (relative to studio root {studio_root})")

    mount_uid = getattr(args, 'mount_uid', None)
    mount_root = Path(getattr(args, 'mount_root')).resolve() if getattr(args, 'mount_root', None) else None
    # One owner for the whole sweep (L4): resolved once, before any write, so a Studio with no principal and no --executive refuses here and not file by
    # file (resolving per file would read the principal registry per file). A dry run writes nothing and needs none.
    owner = None if getattr(args, 'dry_run', False) else _import_owner(args, studio_root)

    # A root AT or INSIDE a retained home walks nothing and says why (AC14, as amended; Metis G152 1517, A213 2731). The prune below drops the home as
    # a directory it MEETS, so a walk that starts in the home never meets it: this is the guard for that entry. A mount's root plays the Studio root's part.
    home_refusal = legacy_home.refusal(scan_root, mount_root or studio_root)
    if home_refusal:
        print(f"WARN: {home_refusal}", file=sys.stderr)
    def raise_walk_error(error):
        raise error

    walk = [] if home_refusal else os.walk(scan_root, onerror=raise_walk_error if check_folder else None)

    created, already, ignored, failed = [], [], [], []
    # Index rows the sealed writer refused, each attributed to the file whose import
    # wrote it (L1 f015e7123ab1, MindBridge's side-finding (a)).
    unwritten = []
    holds, warned = held_paths.Holds(studio_root, getattr(args, 'executive', None)), set()

    for dirpath, dirnames, filenames in walk:
        selected = getattr(args, 'intake_files', None)
        if selected is not None:
            dirnames[:] = [d for d in dirnames if any(Path(dirpath) / d in p.parents for p in selected)]
            filenames = [fn for fn in filenames if Path(dirpath) / fn in selected]
            if not filenames and not dirnames:
                continue
        if check_folder:
            check_folder(Path(dirpath))
        # Prune ignored / hidden / kernel dirs in place (don't descend into
        # .tropo-studio sidecar dirs, .obsidian, .git, etc.).
        # The retained home is history, never ingested (AC14, as amended): named as a STATED REDUNDANCY, the generic
        # dot-directory rule below also drops it.
        dirnames[:] = [d for d in dirnames
                       if not d.startswith('.')
                       and d != legacy_home.LEGACY_SIDECARS
                       and (selected is not None or d not in KERNEL_INGEST_NEVER)
                       and not matches_ignore(d, True, patterns, kernel=selected is None)]
        for fn in sorted(filenames):
            if is_project_board(Path(dirpath) / fn, studio_root):
                ignored.append(fn)
                continue
            # Skip hidden, our own sidecars, and editor lock/temp files. Office
            # writes a `~$<name>` lock file while a doc is open; those vanish when
            # the app closes, so a sidecar pointing at one is a guaranteed broken
            # handle. (v1.70 hardening: caught on the first real ingest run.)
            if (fn.startswith('.') or fn.startswith('~$') or fn.startswith('~')
                    or fn.endswith('.tmp') or fn.endswith('.tropo.md')):
                ignored.append(fn); continue
            if matches_ignore(fn, False, patterns, kernel=selected is None):
                ignored.append(fn); continue
            fpath = Path(dirpath) / fn
            if check_folder and (fpath.is_symlink() or not fpath.is_file()):
                ignored.append(fn)
                continue
            rel = anchor_source_path(studio_root, fpath, mount_uid, mount_root)
            # A held path is left alone and named, before the governed check: a half-made pair is not "already".
            try:
                _, held_reason = holds.of(fpath)
            except held_paths.Unreadable as exc:  # this project files nothing this time; the others do
                if str(exc) not in warned:
                    warned.add(str(exc))
                    _HOLD_WARNINGS.append(str(exc))
                    print(f"WARN: {exc}", file=sys.stderr)
                continue
            if held_reason:
                _HELD_FILES.append((rel, held_reason))
                continue
            sidecar = fpath.parent / '.tropo-studio' / f'{fn}.tropo.md'
            if check_folder and sidecar.is_symlink():
                failed.append((rel, "linked sidecar"))
                continue
            if sidecar.exists():
                already.append(rel); continue
            if getattr(args, 'dry_run', False):
                created.append(rel); continue  # preview only — no write
            # New file → sidecar it via the existing per-file path, output captured.
            one = _types.SimpleNamespace(
                source=str(fpath),
                run_uid=getattr(args, 'run_uid', None),
                executive=getattr(args, 'executive', None) or 'ingest',
                owner=owner,
                mount_uid=mount_uid,
                mount_root=str(mount_root) if mount_root else None,
                work_project=getattr(args, 'work_project', None),
                source_fields=getattr(args, 'source_fields', None),
            )
            buf = _io.StringIO()
            refusals_before = len(_INDEX_ROW_REFUSALS)
            try:
                with _ctx.redirect_stdout(buf), _ctx.redirect_stderr(buf):
                    cmd_create_sidecar(one, studio_root)
                created.append(rel)
            except SystemExit as e:
                code = str(e)
                if code in ('0', 'None', ''):  # pre-filtered, but defensive
                    already.append(rel)
                else:
                    failed.append((rel, code))
            except Exception as e:  # noqa: BLE001 — one bad file must not abort the sweep
                failed.append((rel, f'{type(e).__name__}: {e}'))
            # The per-file chatter stays captured, but a warning is not chatter: it
            # is how create-sidecar says something did not land, and dropping the
            # buffer made a refused index row silent. Relay every WARN to stderr
            # (stdout stays clean for --json), and keep each refusal for the report.
            for line in buf.getvalue().splitlines():
                if line.startswith('WARN:'):
                    print(line, file=sys.stderr)
            for refusal in _INDEX_ROW_REFUSALS[refusals_before:]:
                unwritten.append({
                    'uid': refusal.uid, 'type': refusal.type, 'title': refusal.title,
                    'file': rel, 'reason': refusal.reason,
                })

    return created, already, ignored, failed, unwritten, home_refusal


def cmd_ingest(args, studio_root):
    root_rel = getattr(args, 'root', None) or '04-external-work'
    held_from, warned_from = len(_HELD_FILES), len(_HOLD_WARNINGS)
    created, already, ignored, failed, unwritten, home_refusal = ingest_files(args, studio_root)
    held, warnings = _HELD_FILES[held_from:], _HOLD_WARNINGS[warned_from:]
    exit_code = INGEST_EXIT_INDEX_ROWS_UNWRITTEN if unwritten else 0

    if getattr(args, 'json', False):
        print(json.dumps({
            'root': root_rel,
            'created': len(created), 'already_governed': len(already),
            'ignored': len(ignored), 'failed': len(failed),
            'created_files': created, 'failed_files': failed,
            'index_rows_unwritten': unwritten,
            **({'retained_home': home_refusal} if home_refusal else {}),
            **({'held_files': [{'file': rel, 'reason': reason} for rel, reason in held]} if held else {}),
            **({'hold_warnings': warnings} if warnings else {}),
        }))
        return exit_code

    verb = 'WOULD sidecar' if getattr(args, 'dry_run', False) else 'sidecarred + projected into the vault'
    print(f"Ingest scan of {root_rel}/ complete{' (DRY RUN — no writes)' if getattr(args, 'dry_run', False) else ''}:")
    print(f"  {len(created)} new file(s) {verb}")
    print(f"  {len(already)} already governed (skipped)")
    print(f"  {len(ignored)} ignored (.tropoignore / kernel / hidden)")
    if home_refusal:
        print(f"  ! root refused: {home_refusal}")
    if held:
        print(f"  {len(held)} held (an open operation holds the path; not filed):")
        for rel, reason in held:
            print(f"    ~ {rel}: {reason}")
    for warning in warnings:
        print(f"  ! {warning}")
    if failed:
        print(f"  {len(failed)} FAILED:")
        for f, reason in failed:
            print(f"    ! {f}: {reason}")
    if unwritten:
        print(f"  {len(unwritten)} index row(s) NOT written (the sealed index writer refused; "
              "their sidecars and vault entries were written):")
        for row in unwritten:
            reason = (row['reason'].splitlines() or [''])[0]
            print(f"    ! {row['file']}: {row['type']} {row['uid']} {row['title']!r}: {reason}")
        print(f"    Cure: {_INDEX_ROW_CURE}")
    for c in created:
        print(f"  + {c}")
    return exit_code


def main():
    parser = argparse.ArgumentParser(description='Tropo import primitive walker.')
    parser.add_argument('--studio-root', default=None)
    subs = parser.add_subparsers(dest='command', required=True)
    p_relink = subs.add_parser('relink', help='Resolve a held project file identity')
    p_relink.add_argument('file')
    choice = p_relink.add_mutually_exclusive_group(required=True)
    choice.add_argument('--uid')
    choice.add_argument('--as-new', action='store_true')
    choice.add_argument('--abandon-move', metavar='OPERATION', help='Stop a conflicted journal retry without deleting original data')
    p_relink.add_argument('--executive')

    p_scan = subs.add_parser('scan', help='Enumerate substrate; output JSON')
    scope_help = 'folder:<studio-relative path> restricts this invocation; default full-studio retains the whole-Studio behavior (never infers a selected folder)'
    p_scan.add_argument('--scope', default='full-studio', help=scope_help)

    p_create = subs.add_parser('create-sidecar', help='Create a sidecar for a single source file')
    p_create.add_argument('--source', required=True)
    p_create.add_argument('--run-uid', default=None)
    p_create.add_argument('--executive', default=None)
    p_create.add_argument('--owner', default=None,
                        help='the owner every record this writes carries (a slug or uid, at most 30 characters); default: --executive, then the Studio principal; never the tool')
    p_create.add_argument('--mount-uid', default=None,
                          help='Anchor stored paths to this folder mount instead of the Studio tree (see tropo-folder.py)')
    p_create.add_argument('--mount-root', default=None,
                          help='Absolute path of the mounted folder --mount-uid names')

    p_reconcile = subs.add_parser('reconcile', help='Preview reconciliation; --apply writes routine + pattern-matched events')
    p_reconcile.add_argument('--scope', default=None, help=scope_help + '; --apply requires it')
    p_reconcile.add_argument('--apply', action='store_true', help='Apply routine + pattern-matched events')
    p_reconcile.add_argument('--dry-run', action='store_true', help='Detect + categorize but do not apply')
    p_reconcile.add_argument('--write-journal', action='store_true', help='Append events to journal.jsonl')
    p_reconcile.add_argument('--run-uid', default=None)
    p_reconcile.add_argument('--executive', default=None)
    p_reconcile.add_argument('--owner', default=None,
                        help='the owner every record this writes carries (a slug or uid, at most 30 characters); default: --executive, then the Studio principal; never the tool')

    p_apply = subs.add_parser('apply', help='Apply a single event from JSON')
    p_apply.add_argument('--scope', default='full-studio',
                        help='folder:<studio-relative path> restricts the supplied event; default full-studio applies that one event without a folder restriction; never infers a prior preview selection')
    p_apply.add_argument('--event', default=None, help='JSON event string; if absent, reads from stdin')
    p_apply.add_argument('--run-uid', default=None)
    p_apply.add_argument('--executive', default=None)
    p_apply.add_argument('--owner', default=None,
                        help='the owner every record this writes carries (a slug or uid, at most 30 characters); default: --executive, then the Studio principal; never the tool')

    p_promote = subs.add_parser('promote-folder', help='Tier 1 → Tier 2 upgrade (Phase 2 stub)')
    p_promote.add_argument('--folder', required=True)

    p_extract = subs.add_parser('extract', help='Three extraction modes (Phase 2 stub)')
    p_extract.add_argument('--folder', required=True)
    p_extract.add_argument('--mode', choices=['ungoverned', 'tier-1-sidecar', 'stay'], required=True)
    p_extract.add_argument('--destination', required=True)

    p_ingest = subs.add_parser('ingest',
                               help='ONE GESTURE: recursively sidecar every NEW file under a root (default 04-external-work/). No file args needed. '
                                    f'Exits {INGEST_EXIT_INDEX_ROWS_UNWRITTEN} when the sealed index writer refused one or more index rows (each is named, with the cure).')
    p_ingest.add_argument('--root', default='04-external-work',
                          help='Root to scan recursively (default: 04-external-work). Absolute paths are allowed and are how a mounted folder outside the Studio tree is ingested.')
    p_ingest.add_argument('--dry-run', action='store_true', help='Preview what would be sidecarred; no writes')
    p_ingest.add_argument('--json', action='store_true')
    p_ingest.add_argument('--run-uid', default=None)
    p_ingest.add_argument('--executive', default=None)
    p_ingest.add_argument('--owner', default=None,
                        help='the owner every record this writes carries (a slug or uid, at most 30 characters); default: --executive, then the Studio principal; never the tool')
    p_ingest.add_argument('--mount-uid', default=None,
                          help='Anchor stored paths to this folder mount instead of the Studio tree (see tropo-folder.py)')
    p_ingest.add_argument('--mount-root', default=None,
                          help='Absolute path of the mounted folder --mount-uid names')

    args = parser.parse_args()
    studio_root = resolve_studio_root(args.studio_root)

    handlers = {
        'scan': cmd_scan,
        'create-sidecar': cmd_create_sidecar,
        'reconcile': cmd_reconcile,
        'apply': cmd_apply,
        'promote-folder': cmd_promote_folder,
        'extract': cmd_extract,
        'ingest': cmd_ingest,
    }
    from lib.pair_move import relink
    handlers['relink'] = relink
    # Only ingest returns a status (INGEST_EXIT_INDEX_ROWS_UNWRITTEN); every other
    # handler returns None and exits through SystemExit as it always has.
    status = handlers[args.command](args, studio_root)
    if isinstance(status, int) and not isinstance(status, bool) and status:
        sys.exit(status)


if __name__ == '__main__':
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run_bare(main, __file__)
    else:
        main()
