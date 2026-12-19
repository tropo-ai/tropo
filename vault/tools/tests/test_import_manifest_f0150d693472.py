#!/usr/bin/env python3
"""Importer v2, phase 1: one writer for the sidecar and the entry (dev-spec f0150d693472).

Run alone, from vault/tools::

    env -u PYTHONPATH python3 -B -m unittest tests.test_import_manifest_f0150d693472

or with the spec's commands, from the repo root::

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_import_manifest_f0150d693472.py OnePairWriterOnEveryPath -v
    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_import_manifest_f0150d693472.py FailureLeavesNoHalfPairAndResumes -v

WHAT THIS PHASE COVERS (Talos T110, builder brief I1, handoff step 1 of 7)
-------------------------------------------------------------------------
* AC2. ``lib/import_pair.py`` renders the sidecar and the entry from one metadata dict and writes both; the walker's
  three create paths call it: ``create-sidecar``, ``ingest`` (which creates through ``create-sidecar``) and the
  ``reconcile --apply`` create branch of ``_apply_event``. Class ``OnePairWriterOnEveryPath``.
* AC5, its first sentence only. The pair is staged to temporary files and both are renamed into place, the sidecar
  first; a failure after the sidecar is placed rolls the sidecar back. Class ``FailureLeavesNoHalfPairAndResumes``.
  The lock, the receipt and the resumed run are the apply phase's and are not tested here.

THE VALUES ARE TODAY'S. Owner, scope, relations and title keep the values the walker writes today (AC3 moves them, after
L4). Only WHERE the bytes are produced changes, except what AC2 requires of the reconcile path: it now writes the
description, the style record, the folder mirror, the member line and the index rows that create-sidecar writes.

NOT COVERED, AND WHY. A file at the Studio ROOT is parented differently by the two creators: create-sidecar parents it
to the Tropo Work hub and writes no marker; the reconcile path writes a folder marker AT THE STUDIO ROOT with a fresh
uid and parents the file to that. AC2 does not describe this divergence, so this phase keeps both behaviours as they
are and raises it (builder I1's record). No test here claims root-level identity; the comparison reports it as RAISED.

THE COMPARISON (the phase's first artifact)
-------------------------------------------
``--compare --base <checkout at the base>`` runs each create path on fixed fixtures (same absolute paths, same uids,
same clock) with the base walker and with this checkout's, one subprocess each, and compares every sidecar and every
entry byte for byte, and the markers, mirrors, index rows, journal rows and source files too. Each difference is named
by scenario, artifact, role and key. One AC2 requires is printed REQUIRED with its reason; any other is UNEXPECTED; a
required one that did not appear is MISSING. It then compares the create paths with one another on each side. Exit 0
only when there is nothing UNEXPECTED or MISSING and the paths agree on this checkout. ``--plant owner`` or
``--plant body`` changes this checkout's run only, so the comparison can be shown to report a difference;
``--head <the base>`` compares the base with itself, so it can be shown to report a required difference that is missing.

THE GOLDENS (round 2). The create paths agree with each other, and every one now calls one create, so a value moved on
ALL of them at once would pass a path-against-path test. The bytes the paths that must not move (create-sidecar and
ingest, in-tree and mounted) wrote AT THE BASE are therefore committed in ``tests/fixtures/import_pair_f0150d693472/``,
measured once with ``--measure-golden --base <a clean checkout at df7ff13cb>`` and recorded with their provenance
(commit, command, sha256 of each, the digest of this file's fixture inputs, when to re-measure).
``OnePairWriterOnEveryPath`` compares the head's output with them; a golden that is missing or altered fails by name.

PHASE 2 (brief I1 phase 2, handoff step 2 of 7): AC1 and the plan side of AC3. ``ManifestIsValidatedWhole`` runs the
real ``tropo-import-batch.py plan`` (its telemetry redirected out of this checkout) against fixture Studios built by the
real writers, one pin per refusal, each asserting the refusal names its entry and key, that nothing but refusals is
printed, and that the Studio's byte snapshot (``tree_bytes``) is identical before and after. The module checks that a
whole run leaves this checkout's git state as it found it.

PHASE 3 (brief I1 phase 3, handoff step 3 of 7): ``apply``, and Talos T110's rulings of 2026-10-07. The pair writer
renders tags and relations and has a folder-record writer (``OnePairWriterOnEveryPath``). ``apply`` runs the same whole
validation as ``plan`` and writes nothing when it refuses (``ManifestIsValidatedWhole``); takes the walker's reconciler
lock, stops at the first failure, and resumes from the run's receipt, including Metis G151's failure between a
committed pair and its entries.jsonl line, through the real apply path (``FailureLeavesNoHalfPairAndResumes``); leaves
the index sealed and every record retrievable (``IndexRowsAreSealedAndRetrievable``); is exact on a repeat and
refreshes an edited entry only (``ApplyIsExactAndRefreshKeepsThePairTogether``); and stamps no tool and needs the
confirm for a public scope (``NoToolDefaultsStandInForADecision``). Those fixtures are genesis Studios the real
indexer built (``genesis_studio``), with one record the walker imported; the failures are injected at the seams of
``lib/import_apply.py`` and ``lib/import_pair.py`` while the batch tool's own main runs in this process.

PHASES 4 AND 5 (handoff steps 4 and 5 of 7): ``refresh`` and the re-baseline (the refresh half of
``ApplyIsExactAndRefreshKeepsThePairTogether``; ``SourceBytesAreCheckedAgainstTheReceipt``), records no import run
holds (Talos T110's ruling, in the refresh half), and ``verify`` (``VerifyIsReadOnlyDeterministicAndHonest``, one
planted defect per check, and the verify half of ``SourceBytesAreCheckedAgainstTheReceipt``).

ASCII, with one exception: the code is ASCII (every non-ASCII character it needs is built with chr() or written as
an escape), but the round-2 golden literals (_GOLDEN_NAME, GOLDEN_SIDECAR, GOLDEN_ENTRY) and the round-2 pin of the
sidecar's heading (SI16) hold the curly quotes and the em dash of the bytes they pin, as those bytes are: 16 lines.
"""

from __future__ import annotations

import ast
import collections
import contextlib
import hashlib
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parents[1]

# --------------------------------------------------------------------------- #
# Loading. Nothing from a tree's lib/ is imported at module level, so the      #
# comparison's runner can put the BASE tree's tools first on sys.path.         #
# --------------------------------------------------------------------------- #

_LOADED: dict = {}


def load_walker(tools: Path = TOOLS, name: str = "tropo_import_walker_pair_f0150d693472"):
    """The walker from `tools`, loaded by path as tropo-folder loads it, with `tools` first on sys.path."""
    key = (str(tools), name)
    if key not in _LOADED:
        if not sys.path or sys.path[0] != str(tools):
            sys.path.insert(0, str(tools))
        spec = importlib.util.spec_from_file_location(name, str(tools / "tropo-import-walker.py"))
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        sys.modules[name] = module
        spec.loader.exec_module(module)
        _LOADED[key] = module
    return _LOADED[key]


def load_pair():
    load_walker()
    return importlib.import_module("lib.import_pair")


# --------------------------------------------------------------------------- #
# Fixtures: fixed bytes, fixed mtimes, fixed uids, fixed clock.                #
# --------------------------------------------------------------------------- #

APOSTROPHE = chr(0x2019)
FIXED_DATE = "2026-10-06"
FIXED_ISO = "2026-10-06T12:00:00Z"
FIXED_MTIME = 1791158400  # 2026-10-05T00:00:00Z
RUN_UID = "pair-run-f0150d693472"
EXECUTIVE = "pair-test"
MOUNT_UID = "0a1b2c3d4e5f"
TOOL_OWNER = "import-walker-v1.0.6"
BRIEF_DESCRIPTION = "Quarterly brief for the partner"
BROKEN_DESCRIPTION = "Signed agreement scan without a body part"
NOTES_NAME = f"Fiona{APOSTROPHE}s notes.md"
ROOT_FILE = "readme-import.txt"
FOLDERS = ("acme-notes", "acme-notes/2026-10-06")

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _zip_bytes(parts) -> bytes:
    """A zip with fixed timestamps, so its bytes (and a plain sha256 of it) are the same on every run."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for name, text in parts:
            archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 10, 6, 0, 0, 0)), text)
    return buffer.getvalue()


def docx_bytes(description: str, with_body: bool = True) -> bytes:
    """A Word file whose core.xml carries `description`. Without a body part the style extraction returns nothing."""
    parts = [
        ("[Content_Types].xml",
         '<?xml version="1.0" encoding="UTF-8"?>'
         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'),
        ("docProps/core.xml",
         '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
         'xmlns:dc="http://purl.org/dc/elements/1.1/">'
         f'<dc:description>{description}</dc:description></cp:coreProperties>'),
    ]
    if with_body:
        parts.append(("word/document.xml",
                      f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{_W}"><w:body>'
                      '<w:p><w:r><w:t>body</w:t></w:r></w:p>'
                      '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:body></w:document>'))
        parts.append(("word/styles.xml",
                      f'<?xml version="1.0" encoding="UTF-8"?><w:styles xmlns:w="{_W}">'
                      '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
                      '<w:rPr><w:b/></w:rPr></w:style></w:styles>'))
    return _zip_bytes(parts)


def docx_with_identifier(identifier: str, body: str) -> bytes:
    """A Word file whose core.xml carries a dc:identifier, so the walker's stored hash is the stable-identifier one:
    sha256 of the identifier and the file name, blind to an edit of the body that keeps the identifier (AC7's case)."""
    return _zip_bytes([
        ("[Content_Types].xml",
         '<?xml version="1.0" encoding="UTF-8"?>'
         '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'),
        ("docProps/core.xml",
         '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
         'xmlns:dc="http://purl.org/dc/elements/1.1/">'
         f'<dc:identifier>{identifier}</dc:identifier></cp:coreProperties>'),
        ("word/document.xml",
         f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{_W}"><w:body>'
         f'<w:p><w:r><w:t>{body}</w:t></w:r></w:p></w:body></w:document>'),
    ])


PDF_BYTES = (b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << /Root 1 0 R /ID "
             b"[<0123456789abcdef0123456789abcdef> <0123456789abcdef0123456789abcdef>] >>\n%%EOF\n")

#: Relative to the import root (04-external-work/ in-tree, the mount root when mounted).
SOURCES = {
    "acme-notes/brief.docx": docx_bytes(BRIEF_DESCRIPTION),
    "acme-notes/broken.docx": docx_bytes(BROKEN_DESCRIPTION, with_body=False),
    "acme-notes/deck.pdf": PDF_BYTES,
    "acme-notes/plain.txt": b"plain text\n",
    f"acme-notes/{NOTES_NAME}": "# Notes\n\nKickoff on Monday.\n".encode("utf-8"),
    "acme-notes/2026-10-06/kickoff.eml": b"Subject: kickoff\n\nhello\n",
}

SCENARIOS = (
    "create-sidecar", "ingest", "reconcile-apply",
    "create-sidecar-mounted", "ingest-mounted", "apply-event-mounted",
    "root-create-sidecar", "root-reconcile-apply",
)
GROUPS = {
    "in-tree": ("create-sidecar", "ingest", "reconcile-apply"),
    "mounted": ("create-sidecar-mounted", "ingest-mounted", "apply-event-mounted"),
    "root": ("root-create-sidecar", "root-reconcile-apply"),
}
#: The group whose paths this phase does NOT make agree (raised, not decided).
RAISED_GROUPS = {"root": "a root-level file: create-sidecar parents it to the hub, the reconcile path writes a marker "
                         "at the Studio root and parents it there; AC2 does not describe this (raised by builder I1)"}

PAIR_KINDS = ("sidecar", "entry", "marker", "mirror", "index-row", "other")


def walk_order(import_root: Path) -> list:
    """The files under `import_root` in the order ingest and reconcile visit them: top-down, each folder sorted."""
    ordered = []
    for dirpath, dirnames, filenames in os.walk(import_root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        ordered += [Path(dirpath) / f for f in sorted(filenames) if not f.startswith(".")]
    return ordered


def plant_sources(import_root: Path) -> None:
    for rel, data in SOURCES.items():
        path = import_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.utime(path, (FIXED_MTIME, FIXED_MTIME))


def seed_sealed_index(walker, studio: Path) -> None:
    """Both index surfaces non-empty, then one sealed write, so there is a trust seal to keep (as L1's suites do)."""
    surfaces = walker.index_surfaces
    vault = studio / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    (vault / surfaces.CURRENT_INDEX_NAME).write_text(
        json.dumps({"uid": "5eed00000001", "state": "active"}) + "\n", encoding="utf-8")
    (vault / surfaces.ARCHIVE_INDEX_NAME).write_text(
        json.dumps({"uid": "5eed00000002", "state": "archived", "status": "done"}) + "\n", encoding="utf-8")
    surfaces.route_record(studio, {"uid": "5eed000000ff", "type": "document", "state": "active"})


def new_studio(workdir: Path, walker, sealed: bool = True) -> Path:
    studio = Path(workdir) / "studio"
    (studio / "vault" / "files").mkdir(parents=True)
    (studio / ".tropo-studio" / "reconciler").mkdir(parents=True)
    if sealed:
        seed_sealed_index(walker, studio)
    return studio


def build_scenario(walker, scenario: str, workdir: Path):
    """The fixture Studio (and mount) a scenario runs in. Returns (studio, mount or None)."""
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    studio = new_studio(workdir, walker)
    mount = None
    if scenario.startswith("root-"):
        (studio / ROOT_FILE).write_bytes(b"read me\n")
        os.utime(studio / ROOT_FILE, (FIXED_MTIME, FIXED_MTIME))
    elif scenario.endswith("-mounted"):
        mount = workdir / "mount"
        plant_sources(mount)
    else:
        plant_sources(studio / "04-external-work")
    return studio, mount


class UidCounter:
    """One sequence of uids per Studio, so no two records in it ever share one."""

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return "a1b2%08x" % self.n


@contextlib.contextmanager
def deterministic(walker, counter: UidCounter | None = None):
    counter = counter or UidCounter()
    with mock.patch.object(walker, "generate_uid", counter), \
            mock.patch.object(walker, "now_date", lambda: FIXED_DATE), \
            mock.patch.object(walker, "now_iso", lambda: FIXED_ISO):
        yield counter


@contextlib.contextmanager
def quiet():
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        yield sink


def create_sidecar(walker, studio: Path, source: Path, mount: Path | None = None) -> None:
    walker.cmd_create_sidecar(types.SimpleNamespace(
        source=str(source), run_uid=RUN_UID, executive=EXECUTIVE,
        mount_uid=MOUNT_UID if mount else None, mount_root=str(mount) if mount else None), studio)


def ingest(walker, studio: Path, root, mount: Path | None = None):
    return walker.cmd_ingest(types.SimpleNamespace(
        root=str(root), dry_run=False, json=True, run_uid=RUN_UID, executive=EXECUTIVE,
        mount_uid=MOUNT_UID if mount else None, mount_root=str(mount) if mount else None), studio)


def reconcile_apply(walker, studio: Path) -> None:
    walker.cmd_reconcile(types.SimpleNamespace(
        apply=True, write_journal=True, run_uid=RUN_UID, executive=EXECUTIVE, scope='full-studio'), studio)


def apply_event(walker, studio: Path, source: Path, mount: Path | None = None) -> None:
    event = {"action": "create_sidecar", "path": str(source),
             "mount_uid": MOUNT_UID if mount else None, "mount_root": str(mount) if mount else None}
    ok, err = walker._apply_event(studio, event, RUN_UID, EXECUTIVE)
    if not ok:
        raise RuntimeError(f"_apply_event did not apply {source}: {err}")


def run_scenario(walker, scenario: str, studio: Path, mount: Path | None) -> None:
    if scenario == "create-sidecar":
        for source in walk_order(studio / "04-external-work"):
            create_sidecar(walker, studio, source)
    elif scenario == "ingest":
        ingest(walker, studio, "04-external-work")
    elif scenario == "reconcile-apply":
        reconcile_apply(walker, studio)
    elif scenario == "create-sidecar-mounted":
        for source in walk_order(mount):
            create_sidecar(walker, studio, source, mount)
    elif scenario == "ingest-mounted":
        ingest(walker, studio, mount, mount)
    elif scenario == "apply-event-mounted":
        for source in walk_order(mount):
            apply_event(walker, studio, source, mount)
    elif scenario == "root-create-sidecar":
        create_sidecar(walker, studio, studio / ROOT_FILE)
    elif scenario == "root-reconcile-apply":
        reconcile_apply(walker, studio)
    else:
        raise ValueError(f"unknown scenario {scenario!r}")


def file_role(scenario: str, rel: str) -> str:
    """The role a source file's records are named by, in a scenario (rel is relative to the import root)."""
    if scenario.endswith("-mounted"):
        return f"FILE:mount:{rel}"
    return f"FILE:studio:04-external-work/{rel}"


def folder_role(scenario: str, rel: str) -> str:
    if scenario.endswith("-mounted"):
        return f"FOLDER:mount:{rel}"
    return f"FOLDER:studio:04-external-work/{rel}"


# --------------------------------------------------------------------------- #
# Snapshot, roles, artifacts, comparison.                                      #
# --------------------------------------------------------------------------- #

#: Index-surface bookkeeping that carries timestamps or binary state; the JSONL rows are compared instead.
_NOT_COMPARED = re.compile(
    r"^studio:(?:vault/00-index\.sqlite.*|\.tropo-studio/locks/.*|\.tropo-studio/reconciler/\.lock)$")
_UID_LINE = re.compile(r"^uid:\s*[\"']?([^\"'\s]+)", re.MULTILINE)
_TOP_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):")


def snapshot(roots: dict) -> dict:
    """Every file under each labelled root: text for .md/.jsonl/.json, a sha256 for anything else (the sources)."""
    snap = {}
    for label, root in roots.items():
        if root is None:
            continue
        for path in sorted(Path(root).rglob("*")):
            if not path.is_file():
                continue
            key = f"{label}:{path.relative_to(root).as_posix()}"
            if _NOT_COMPARED.match(key):
                continue
            data = path.read_bytes()
            if path.suffix in (".md", ".jsonl", ".json"):
                snap[key] = data.decode("utf-8")
            else:
                snap[key] = "sha256:" + hashlib.sha256(data).hexdigest()
    return snap


def _record_kind(rel: str):
    """('sidecar', folder, name) / ('marker', folder, None) for a path under a .tropo-studio/ folder, else None."""
    probe = "/" + rel
    if "/.tropo-studio/" not in probe:
        return None
    folder, name = probe.rsplit("/.tropo-studio/", 1)
    folder = folder.lstrip("/")
    if "/" in name:
        return None
    if name == ".tropo-folder.md":
        return ("marker", folder, None)
    if name.endswith(".tropo.md"):
        return ("sidecar", folder, name[:-len(".tropo.md")])
    return None


def roles(snap: dict) -> dict:
    """uid -> role, from the sidecars (FILE:<label>:<path>) and the folder markers (FOLDER:<label>:<path>)."""
    found = {}
    for key, text in snap.items():
        label, rel = key.split(":", 1)
        kind = _record_kind(rel)
        if kind is None or text.startswith("sha256:"):
            continue
        match = _UID_LINE.search(text)
        if not match:
            continue
        what, folder, name = kind
        if what == "marker":
            found[match.group(1)] = f"FOLDER:{label}:{folder or '.'}"
        else:
            found[match.group(1)] = f"FILE:{label}:{(folder + '/') if folder else ''}{name}"
    return found


def _sort_member_rows(text: str) -> str:
    """Members rows sort by (created, uid), and uids are random in the field: compare them as a set."""
    lines = text.split("\n")
    at = [i for i, line in enumerate(lines) if line.startswith("| [")]
    for i, line in zip(at, sorted(lines[i] for i in at)):
        lines[i] = line
    return "\n".join(lines)


def artifacts(snap: dict, root_names: dict | None = None) -> dict:
    """(kind, role) -> normalised content: each uid replaced by {its role}, each fixture root by its name."""
    by_uid = roles(snap)
    root_names = root_names or {}

    def sub(text: str) -> str:
        for raw in sorted(root_names, key=len, reverse=True):
            text = text.replace(raw, root_names[raw])
        for uid, role in by_uid.items():
            text = text.replace(uid, "{" + role + "}")
        return text

    out = {("journal", "*"): []}
    for key, text in snap.items():
        label, rel = key.split(":", 1)
        kind = _record_kind(rel)
        if kind is not None and not text.startswith("sha256:") and _UID_LINE.search(text):
            uid = _UID_LINE.search(text).group(1)
            out[(kind[0], by_uid[uid])] = sub(text)
        elif label == "studio" and rel.startswith("vault/files/") and rel.endswith(".md") and "/" not in rel[12:]:
            stem = rel[len("vault/files/"):-3]
            uid = next((u for u in by_uid if stem == u or stem.endswith("-" + u)), None)
            if uid is None:
                out[("other", sub(key))] = sub(text)
                continue
            role = by_uid[uid]
            if role.startswith("FILE:"):
                out[("entry", role)] = sub(text)
            else:
                out[("mirror", role)] = _sort_member_rows(sub(text))
        elif label == "studio" and rel == "vault/00-index.jsonl":
            for line in text.splitlines():
                if not line.strip():
                    continue
                role = by_uid.get(json.loads(line).get("uid"))
                if role is not None:  # the fixture's seed rows are not a path's output
                    out[("index-row", role)] = sub(line)
        elif label == "studio" and rel == ".tropo-studio/reconciler/journal.jsonl":
            rows = []
            for line in text.splitlines():
                if line.strip():
                    row = json.loads(line)
                    row.pop("event_uid", None)  # a fresh id per event; it means nothing across runs
                    rows.append(sub(json.dumps(row)))
            out[("journal", "*")] = rows
        else:
            out[("other", sub(key))] = sub(text)
    return out


def split_frontmatter(text: str):
    """({top-level key: its lines}, body) of a frontmatter file."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 3)
    if end == -1:
        return {}, text
    blocks: dict = {}
    current = None
    for line in text[4:end].split("\n"):
        match = _TOP_KEY.match(line)
        if match:
            current = match.group(1)
            blocks[current] = [line]
        elif current is not None:
            blocks[current].append(line)
    return {key: "\n".join(lines) for key, lines in blocks.items()}, text[end + 5:]


def diff_artifact(kind: str, before, after) -> list:
    """What differs between two versions of one artifact, as keys: frontmatter keys, 'body', row keys, journal rows."""
    if kind == "journal":
        a, b = collections.Counter(before or []), collections.Counter(after or [])
        out = [f"ADDED {r['action']} {r['target_uid']}" for r in map(json.loads, (b - a).elements())]
        out += [f"REMOVED {r['action']} {r['target_uid']}" for r in map(json.loads, (a - b).elements())]
        if not out and (before or []) != (after or []):
            out = ["row order"]
        return sorted(out)
    if before == after:
        return []
    if before is None:
        return ["ADDED"]
    if after is None:
        return ["REMOVED"]
    if kind in ("sidecar", "entry", "marker", "mirror"):
        front_a, body_a = split_frontmatter(before)
        front_b, body_b = split_frontmatter(after)
        keys = sorted(k for k in set(front_a) | set(front_b) if front_a.get(k) != front_b.get(k))
        if body_a != body_b:
            keys.append("body")
        if not keys and list(front_a) != list(front_b):
            keys = ["key order"]
        return keys or ["bytes"]
    if kind == "index-row":
        row_a, row_b = json.loads(before), json.loads(after)
        keys = sorted(k for k in set(row_a) | set(row_b) if row_a.get(k) != row_b.get(k))
        if not keys and list(row_a) != list(row_b):
            keys = ["key order"]
        return keys or ["bytes"]
    return ["bytes"]


def compare_runs(before: dict, after: dict, kinds=None) -> list:
    """[(kind, role, key)] for every difference between two runs' artifacts (optionally only some kinds)."""
    out = []
    for key in sorted(set(before) | set(after)):
        if kinds is not None and key[0] not in kinds:
            continue
        for what in diff_artifact(key[0], before.get(key), after.get(key)):
            out.append((key[0], key[1], what))
    return out


_FIELDS = ("AC2: the reconcile path now writes the field set create-sidecar writes "
           "(today it writes no description and no style record)")
_MIRROR = "AC2: the reconcile path now shares the folder mirror (today it writes the marker only)"
_ROW = "AC2: the reconcile path now writes the index rows, through the sealed writer (today it writes none)"
_STYLE_JOURNAL = ("AC2: the reconcile path now extracts the style record, so an extraction that fails is journalled "
                  "as create-sidecar journals it")


def required_differences(scenario: str) -> dict:
    """{(kind, role, key): reason}: what AC2 requires to change, base to head, in one scenario. Nothing else may."""
    required = {}
    if scenario in ("reconcile-apply", "apply-event-mounted"):
        in_tree = scenario == "reconcile-apply"
        for folder in FOLDERS:
            required[("mirror", folder_role(scenario, folder), "ADDED")] = _MIRROR
            if in_tree:  # a mount's rows are batched by tropo-folder, never by the walker (unchanged)
                required[("index-row", folder_role(scenario, folder), "ADDED")] = _ROW
        if in_tree:
            for rel in SOURCES:
                required[("index-row", file_role(scenario, rel), "ADDED")] = _ROW
        brief = file_role(scenario, "acme-notes/brief.docx")
        broken = file_role(scenario, "acme-notes/broken.docx")
        for kind in ("sidecar", "entry"):
            required[(kind, brief, "description")] = _FIELDS
            required[(kind, brief, "original_styles")] = _FIELDS
            required[(kind, broken, "description")] = _FIELDS
        required[("journal", "*", "ADDED style_extraction_skipped {" + broken + "}")] = _STYLE_JOURNAL
    if scenario == "root-reconcile-apply":
        required[("index-row", f"FILE:studio:{ROOT_FILE}", "ADDED")] = _ROW
    return required


def run_in_process(walker, scenario: str, parent: Path) -> dict:
    """Build a scenario under `parent`, run it with `walker`, return its normalised artifacts."""
    workdir = Path(parent).resolve() / scenario
    studio, mount = build_scenario(walker, scenario, workdir)
    with deterministic(walker), quiet():
        run_scenario(walker, scenario, studio, mount)
    names = {str(studio): "<STUDIO>"}
    if mount is not None:
        names[str(mount)] = "<MOUNT>"
    return artifacts(snapshot({"studio": studio, "mount": mount}), names)


# --------------------------------------------------------------------------- #
# Goldens: today's bytes, rendered by the base walker (df7ff13cb) for fixed    #
# inputs and pasted here as escapes. The style block is shared by both files.  #
# --------------------------------------------------------------------------- #

_GOLDEN_NAME = "Brief ’Q4’.docx"
_GOLDEN_STYLES = {
    "page": {"width_dxa": 12240, "height_dxa": 15840, "orientation": "portrait",
             "margins_dxa": {"top": 1440, "bottom": 1440, "left": 1440, "right": 1440}},
    "default_font": {"family": "Calibri", "size_half_pt": 22, "color": "000000"},
    "theme": {}, "named_styles": [{"id": "Heading1", "name": "heading 1", "bold": True}],
    "headers_footers": {}, "sections_count": 1, "special_features": {},
}
_GOLDEN_STYLE_LINES = [
    'original_styles:',
    '  page:',
    '    width_dxa: 12240',
    '    height_dxa: 15840',
    '    orientation: "portrait"',
    '    margins_dxa:',
    '      top: 1440',
    '      bottom: 1440',
    '      left: 1440',
    '      right: 1440',
    '  default_font:',
    '    family: "Calibri"',
    '    size_half_pt: 22',
    '    color: "000000"',
    '  theme:',
    '    primary_color: "1F497D"',
    '    secondary_color: "4F81BD"',
    '  named_styles:',
    '    - id: "Heading1"',
    '      name: "heading 1"',
    '      bold: true',
    '  headers_footers:',
    '    has_header: false',
    '    has_footer: false',
    '    header_text_preview: null',
    '    footer_text_preview: null',
    '  sections_count: 1',
    '  special_features:',
    '    has_macros: false',
    '    has_embedded_fonts: false',
    '    has_custom_xml: false',
    '    has_watermark: false',
]
GOLDEN_SIDECAR = "\n".join([
    '---',
    'uid: "a1b2c3d4e5f6"',
    'type: external-artifact',
    'status: active',
    'title: "Brief ’Q4’.docx"',
    'content_class: imported-external',
    'owner: import-walker-v1.0.6',
    'source_filename: "Brief ’Q4’.docx"',
    'source_path: "../Brief ’Q4’.docx"',
    'original_path: "04-external-work/acme-notes/Brief ’Q4’.docx"',
    'source_size_bytes: 2048',
    'source_mtime: 2026-10-01T09:30:00Z',
    'source_hash: abababababababababababababababababababababababababababababababab',
    'hash_function: content-aware',
    'member_of:',
    '  - "f6e5d4c3b2a1"',
    'governance: tier-1-sidecar',
    'description: "Quarterly brief: \\"Q4\\" plan"',
] + _GOLDEN_STYLE_LINES + [
    'created: 2026-10-06',
    'created_by: import-walker-v1.0.6',
    'modified: 2026-10-06',
    'modified_by: import-walker-v1.0.6',
    'schema_version: 2',
    '---',
    '',
    '# Brief ’Q4’.docx — Tropo Sidecar',
    '',
    'Governs `../Brief ’Q4’.docx` in folder-project `f6e5d4c3b2a1`.',
    'Vault projection at `vault/files/a1b2c3d4e5f6.md` (Tier 1).',
    '',
])
GOLDEN_ENTRY = "\n".join([
    '---',
    'uid: "a1b2c3d4e5f6"',
    'type: external-artifact',
    'status: active',
    'title: "Brief ’Q4’.docx"',
    'content_class: imported-external',
    'owner: import-walker-v1.0.6',
    'source_sidecar: "04-external-work/acme-notes/.tropo-studio/Brief ’Q4’.docx.tropo.md"',
    'source_filename: "Brief ’Q4’.docx"',
    'source_path: "04-external-work/acme-notes/Brief ’Q4’.docx"',
    'original_path: "04-external-work/acme-notes/Brief ’Q4’.docx"',
    'source_size_bytes: 2048',
    'source_mtime: 2026-10-01T09:30:00Z',
    'source_hash: abababababababababababababababababababababababababababababababab',
    'hash_function: content-aware',
    'description: "Quarterly brief: \\"Q4\\" plan"',
    'member_of:',
    '  - "f6e5d4c3b2a1"',
    'governance: tier-1-sidecar',
    'relations: []',
    'extraction_scope: private',
    'availability: available',
    'projection_authority: derived-only',
] + _GOLDEN_STYLE_LINES + [
    'created: 2026-10-06',
    'created_by: import-walker-v1.0.6',
    'modified: 2026-10-06',
    'modified_by: import-walker-v1.0.6',
    'schema_version: 2',
    '---',
    '',
    '# Brief ’Q4’.docx (vault projection)',
    '',
    '**Relations**',
    '',
    '(none yet)',
    '',
    '**Source:** [04-external-work/acme-notes/Brief ’Q4’.docx]'
    '(../../04-external-work/acme-notes/Brief%20%E2%80%99Q4%E2%80%99.docx)',
    '**Sidecar:** [04-external-work/acme-notes/.tropo-studio/Brief ’Q4’.docx.tropo.md]'
    '(../../04-external-work/acme-notes/.tropo-studio/Brief%20%E2%80%99Q4%E2%80%99.docx.tropo.md)',
    '',
    '*Strictly derived from the authoritative sidecar. Hand edits are replaced and',
    'reported by `tropo-folder.py reconcile`.*',
    '',
])
GOLDEN_MOUNTED_ENTRY = "\n".join([
    '---',
    'uid: "a1b2c3d4e5f6"',
    'type: external-artifact',
    'status: active',
    'title: "n.md"',
    'content_class: imported-external',
    'owner: import-walker-v1.0.6',
    'source_sidecar: "/share/acme/.tropo-studio/n.md.tropo.md"',
    'source_filename: "n.md"',
    'source_path: "/share/acme/n.md"',
    'original_path: "/share/acme/n.md"',
    'source_size_bytes: 6',
    'source_mtime: 2026-10-01T09:30:00Z',
    'source_hash: cdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcdcd',
    'hash_function: sha256',
    'description: ""',
    'member_of:',
    '  - "f6e5d4c3b2a1"',
    'governance: tier-1-sidecar',
    'relations: []',
    'extraction_scope: external',
    'availability: available',
    'projection_authority: derived-only',
    'mount_uid: "0a1b2c3d4e5f"',
    'mount_relpath: "n.md"',
    'created: 2026-10-06',
    'created_by: import-walker-v1.0.6',
    'modified: 2026-10-06',
    'modified_by: import-walker-v1.0.6',
    'schema_version: 2',
    '---',
    '',
    '# n.md (vault projection)',
    '',
    '**Relations**',
    '',
    '(none yet)',
    '',
    '**Source:** [/share/acme/n.md](/share/acme/n.md)',
    '**Sidecar:** [/share/acme/.tropo-studio/n.md.tropo.md](/share/acme/.tropo-studio/n.md.tropo.md)',
    '',
    '*Strictly derived from the authoritative sidecar. Hand edits are replaced and',
    'reported by `tropo-folder.py reconcile`.*',
    '',
])
#: The entry's index row as append_projection_index_row builds it today, in its key order.
GOLDEN_ROW = [
    ("uid", "a1b2c3d4e5f6"), ("type", "external-artifact"), ("title", "Brief.docx"),
    ("description", "Quarterly brief"), ("state", "active"), ("status", "active"),
    ("owner", TOOL_OWNER), ("governance", "tier-1-sidecar"), ("source_filename", "Brief.docx"),
    ("source_path", "04-external-work/acme-notes/Brief.docx"),
    ("original_path", "04-external-work/acme-notes/Brief.docx"), ("member_of", ["f6e5d4c3b2a1"]),
    ("created", FIXED_DATE), ("modified", FIXED_DATE), ("created_by", TOOL_OWNER), ("modified_by", TOOL_OWNER),
    ("schema_version", 2), ("extraction_scope", "private"), ("availability", "available"),
    ("projection_authority", "derived-only"), ("file_ext", "md"), ("content_class", "imported-external"),
]


def golden_meta(pair, **changes) -> dict:
    """The one metadata dict the goldens are rendered from."""
    values = dict(
        uid="a1b2c3d4e5f6", title=_GOLDEN_NAME, owner=TOOL_OWNER, description='Quarterly brief: "Q4" plan',
        tags=[], relations=[], scope="private",
        source_hash="ab" * 32, hash_function="content-aware", parent="f6e5d4c3b2a1",
        source_filename=_GOLDEN_NAME, source_size_bytes=2048, source_mtime="2026-10-01T09:30:00Z",
        sidecar_source_path=f"../{_GOLDEN_NAME}",
        source_path=f"04-external-work/acme-notes/{_GOLDEN_NAME}",
        original_path=f"04-external-work/acme-notes/{_GOLDEN_NAME}",
        sidecar_ref=f"04-external-work/acme-notes/.tropo-studio/{_GOLDEN_NAME}.tropo.md",
        governance="tier-1-sidecar", original_styles=_GOLDEN_STYLES,
        status="active", created=FIXED_DATE, created_by=TOOL_OWNER, modified=FIXED_DATE, modified_by=TOOL_OWNER,
        schema_version=2, entry_relpath="vault/files/a1b2c3d4e5f6.md",
    )
    values.update(changes)
    return pair.pair_metadata(**values)


#: Phase 3 (ruling 1): tags and relations the pair writer renders, and the lines it renders them as.
PAIR_TAGS = ["acme", 'quoted "brief": q4']
PAIR_RELATIONS = [{"rel": "references", "to": "9f8e7d6c5b4a"},
                  {"rel": "replies-to", "to": "0a0a0a0a0a0a", "note": "the brief it answers"}]
PAIR_TAG_AND_RELATION_LINES = (
    'tags:\n  - "acme"\n  - "quoted \\"brief\\": q4"\n'
    'relations:\n  - rel: "references"\n    to: "9f8e7d6c5b4a"\n'
    '  - rel: "replies-to"\n    to: "0a0a0a0a0a0a"\n    note: "the brief it answers"\n')
#: Shapes the writer cannot render: refused, naming the key.
PAIR_UNRENDERABLE = (
    ("tags", "acme"), ("tags", [""]), ("tags", [3]), ("tags", [["nested"]]),
    ("relations", {"rel": "references", "to": "9f8e7d6c5b4a"}), ("relations", ["references"]),
    ("relations", [{"rel": "references"}]), ("relations", [{"rel": "references", "to": ""}]),
    ("relations", [{"rel": "references", "to": "9f8e7d6c5b4a", "weight": 2}]),
    ("relations", [{"rel": "references", "to": "9f8e7d6c5b4a", "note": 7}]),
    ("relations", [{"rel": ["references"], "to": "9f8e7d6c5b4a"}]),
)

#: Phase 3 (ruling 2): one folder record, written by the pair writer's folder writer.
FOLDER_UID = "0f1e2d3c4b5a"
NO_MEMBERS = "\n## Members\n\n(No governed members yet.)\n"
ONE_MEMBER = ("\n## Members\n\n| UID | Title | Type |\n|---|---|---|\n"
              "| [a1b2c3d4e5f6](a1b2c3d4e5f6.md) | brief.docx | external-artifact |\n")
FOLDER_EXPECTED = {
    "uid": FOLDER_UID, "type": "project", "title": "acme-demo", "description": "Demo workspace for Acme",
    "owner": "alex", "class": "project", "tags": ["acme"],
    "relationships": [{"rel": "references", "to": "9f8e7d6c5b4a", "note": "the charter"}],
    "member_of": ["f6e5d4c3b2a1"], "created_by": "talos", "modified_by": "talos",
    "source_folder_name": "acme-demo", "original_path": "projects/acme-demo",
}


def folder_meta(pair, **changes) -> dict:
    """The one folder dict the folder tests render from."""
    values = dict(
        uid=FOLDER_UID, title="acme-demo", owner="alex", description="Demo workspace for Acme",
        folder_class="project", tags=["acme"],
        relations=[{"rel": "references", "to": "9f8e7d6c5b4a", "note": "the charter"}], scope="private",
        parent="f6e5d4c3b2a1", source_folder_name="acme-demo", original_path="projects/acme-demo",
        marker_ref="projects/acme-demo/.tropo-studio/.tropo-folder.md",
        created=FIXED_DATE, created_by="talos", modified=FIXED_DATE, modified_by="talos",
    )
    values.update(changes)
    return pair.folder_metadata(**values)


def rendered(case: unittest.TestCase, render, meta: dict, helpers) -> str:
    """render(meta, helpers), or a failed assertion naming the refusal: a writer that refuses what it must render is
    a red by assertion, not by error."""
    try:
        return render(meta, helpers)
    except ValueError as exc:
        case.fail(f"the pair writer refused what it must render: {exc}")


def folder_writer(case: unittest.TestCase):
    """The pair writer, asserted to carry its folder writer (a missing one is a red by assertion)."""
    pair = load_pair()
    missing = [name for name in ("folder_metadata", "write_folder", "render_marker", "render_mirror",
                                 "rebuild_members") if not hasattr(pair, name)]
    case.assertEqual(missing, [], "the pair writer has no folder writer: missing " + ", ".join(missing))
    return pair


def folder_studio(tmp: Path):
    """(studio, folder): a bare Studio with an empty current index and one folder to govern."""
    studio = tmp.resolve() / "studio"
    folder = studio / "projects" / "acme-demo"
    folder.mkdir(parents=True)
    (studio / "vault" / "files").mkdir(parents=True)
    (studio / "vault" / "00-index.jsonl").write_text("", encoding="utf-8")
    return studio, folder


def load_validator():
    """The validator, loaded by path once (its check functions are the real readers of a folder record)."""
    key = ("validator", str(TOOLS))
    if key not in _LOADED:
        load_walker()
        spec = importlib.util.spec_from_file_location("tropo_validate_f0150d693472", str(TOOLS / "tropo-validate.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules["tropo_validate_f0150d693472"] = module
        spec.loader.exec_module(module)
        _LOADED[key] = module
    return _LOADED[key]


# --------------------------------------------------------------------------- #
# The census (AC2): every writer of an external-artifact sidecar, entry,       #
# folder marker or folder mirror under vault/tools, as the grep finds them.    #
# --------------------------------------------------------------------------- #

_MENTIONS_A_PAIR = re.compile(r"external-artifact|\.tropo\.md|\.tropo-folder\.md")
_WRITES = re.compile(
    r"\.write_text\(|\.write_bytes\(|os\.replace\(|os\.write\(|os\.fdopen\("
    r"|\.open\(\s*['\"][wa]b?\+?['\"]|\bopen\([^)\n]*,\s*['\"][wa]b?\+?['\"]")

#: File level. "pair:" calls the pair writer; "kept:" is named and kept, with its reason.
WRITER_CENSUS = {
    "81e168d6.py": "kept: writes derived board/navigation files only; a project-record pointer is placed under index_write_lock through the declared freshen_many writer, which refreshes its row",
    "lib/pair_move.py": "pair: scoped journaled relocation uses import_pair location rendering; copies use the walker's existing pair create path",
    "lib/project_revisions.py": "pair: revision decisions patch candidate and location metadata through import_pair; preservation uses project_milestones.preserve_pair and working refresh uses import_apply.refresh_source; its own atomic replace swaps original bytes only",
    "lib/import_pair.py": "pair: the one writer of a governed pair",
    "lib/import_apply.py": "pair: apply and refresh write every pair and folder record through lib/import_pair.py "
                           "(write_pair, write_folder, rebuild_members); its own writes are the run receipt's lines "
                           "(append_line) and baseline.json (write_once). It names a sidecar's path since phase 4, "
                           "when refresh reads the sidecar as the authority",
    "lib/route2.py": "kept: not an importer pair-create path; its external-artifact constant identifies retained "
                     "import originals on repoint, while its writes are ordinary converted records, rollback, "
                     "journals, locks and index operations. Existing-record mutations are not excluded by this "
                     "classification; no importer sidecar/entry pair is created here",
    "tropo-import-walker.py": "pair: create-sidecar, ingest (through create-sidecar) and the reconcile-apply create "
                              "branch create through _create_import_pair, which calls import_pair.write_pair "
                              "(function census below)",
    "tropo-folder.py": "kept: it creates only through walker.cmd_ingest, so through the pair writer; its own writes "
                       "repair existing mounted entries and mirrors on reconcile (render_projection_from_sidecar, the "
                       "frontmatter, link and marker refreshers) and move them to the recycle bin; the refresh from "
                       "the sidecar is AC6's phase",
    "tropo-backfill-styles.py": "kept: it backfills original_styles into existing pre-v1.28 entries in place and "
                                "retro-fills a missing folder mirror through walker.write_folder_mirror; not a create",
    "tropo-extract.py": "kept: not a pair writer; it writes working-copy entries (type working-copy) and archives them",
    "tropo-extract-text.py": "kept: not a pair writer; it writes a JSON text cache keyed by an external-artifact uid",
    "tropo-orient.py": "kept: not a pair writer; it writes boards and feeds",
    "tropo-rebuild-index.py": "kept: not a pair writer; it derives the index surfaces from the entries",
    "tropo-scan-import-state.py": "kept: not a pair writer; it writes an import-state report",
    "tropo-validate.py": "kept: not an import path; its fingerprint write-back rewrites the frontmatter of whatever "
                         "governed file it is pointed at",
}

#: Inside the walker: every top-level function that renders or writes a sidecar, entry, marker or mirror, or
#: hands one to a writer, as the AST census below finds them.
WALKER_FUNCTION_CENSUS = {
    "write_sidecar": "adapter: public signature kept; renders through import_pair.render_sidecar",
    "render_vault_projection": "adapter: public signature kept; renders through import_pair.render_entry (the "
                               "unavailable branch stays render_unavailable_projection's)",
    "write_vault_projection": "kept: public; places render_vault_projection's bytes through write_rendered_projection; "
                              "no create path calls it",
    "append_projection_index_row": "adapter: public signature kept; the entry's row through import_pair.index_entry "
                                   "and the sealed router",
    "render_projection_from_sidecar": "kept: re-renders a mounted entry from its sidecar for tropo-folder reconcile; "
                                      "not a create (AC6 refresh)",
    "render_unavailable_projection": "kept: the tombstone of a mounted entry whose source cannot be read",
    "_apply_update_sidecar_metadata": "shared: source refresh through import_apply.RefreshRun (f0152da71fdf)",
    "write_folder_marker": "kept: the marker writer, called by _ensure_import_folder and the reconcile root branch",
    "render_folder_mirror": "kept: the mirror renderer (tropo-folder renders through it too)",
    "write_folder_mirror": "kept: the mirror writer, called by _ensure_import_folder (and tropo-backfill-styles)",
    "append_folder_mirror_index_row": "kept: the mirror's index row through the sealed router",
    "rebuild_folder_mirror": "kept: the member line; the pair writer runs it as its last step",
    "_pair_render_helpers": "shared: the walker's quoting, styles, content-class and link helpers, handed to the "
                            "pair renderers at call time",
    "_ensure_import_folder": "shared: the one folder resolution (marker, mirror, mirror row) of create-sidecar and "
                             "the reconcile path, for a folder below the Studio root",
    "_create_import_pair": "pair: the one create of a source file's pair; calls import_pair.write_pair",
    "cmd_create_sidecar": "pair: through _create_import_pair",
    "_apply_event": "pair: its create_sidecar branch, through _create_import_pair",
}

_WALKER_TEMPLATE = re.compile(
    r"type: external-artifact|Tropo Sidecar|\(vault projection\)|Tropo Folder Marker|Tropo Folder \(vault mirror\)")
_WALKER_WRITER_CALLS = {
    "write_sidecar", "render_vault_projection", "write_vault_projection", "write_rendered_projection",
    "render_projection_from_sidecar", "render_unavailable_projection", "append_projection_index_row",
    "write_folder_marker", "render_folder_mirror", "write_folder_mirror", "rebuild_folder_mirror",
    "append_folder_mirror_index_row", "_route_index_row", "_create_import_pair", "_ensure_import_folder",
    "refresh_source",
}
_WRITTEN_NAMES = {"sidecar_path", "mirror_path", "marker_path", "projection_path"}


def census_grep(tools: Path) -> list:
    found = []
    for path in sorted(tools.rglob("*.py")):
        rel = path.relative_to(tools)
        if "tests" in rel.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if _MENTIONS_A_PAIR.search(text) and _WRITES.search(text):
            found.append(rel.as_posix())
    return found


def _callee(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        if isinstance(func.value, ast.Name):
            return f"{func.value.id}.{func.attr}"
        return func.attr
    return ""


def walker_functions(path: Path) -> dict:
    """{top-level function name: set of callees} for the walker."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.name: {_callee(c) for c in ast.walk(node) if isinstance(c, ast.Call)}
            for node in tree.body if isinstance(node, ast.FunctionDef)}


def walker_function_grep(path: Path) -> list:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        docstring = node.body[0] if (node.body and isinstance(node.body[0], ast.Expr)
                                     and isinstance(getattr(node.body[0], "value", None), ast.Constant)) else None
        hit = False
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                name = _callee(sub)
                if name in _WALKER_WRITER_CALLS or name.startswith("import_pair."):
                    hit = True
                elif name.split(".")[-1] == "write_text" and name.split(".")[0] in _WRITTEN_NAMES:
                    hit = True
            elif (isinstance(sub, ast.Constant) and isinstance(sub.value, str)
                  and (docstring is None or sub is not docstring.value) and _WALKER_TEMPLATE.search(sub.value)):
                hit = True
        if hit:
            found.append(node.name)
    return found


# --------------------------------------------------------------------------- #
# Goldens (round 2): the bytes the create paths that must not move wrote AT    #
# THE BASE, measured once and committed with their provenance. The paths are   #
# compared with each other above; these compare them with the base, so a value #
# moved on every path at once (the one create they all share) is seen.         #
# --------------------------------------------------------------------------- #

FIXTURES = TOOLS / "tests" / "fixtures" / "import_pair_f0150d693472"
BASE_COMMIT = "df7ff13cb99c39dca15d3b42a9fdb5ae7a3547f4"
#: The create paths whose bytes this phase must not move. The reconcile paths are not here: AC2 requires them to
#: change (their differences are REQUIRED in the comparison) and they are pinned equal to these on the head.
GOLDEN_SCENARIOS = ("create-sidecar", "ingest", "create-sidecar-mounted", "ingest-mounted")
GOLDEN_PROVENANCE_NAME = "goldens-df7ff13cb.provenance.json"
#: The paragraph the folder mirror used to close with, a link to Argo's architecture spec (A213 2774 removed it; the goldens were amended once, the provenance says how).
OLD_MIRROR_PARAGRAPH = ("Per arch-spec [5a89297a v0.5](5a89297a.md) \u00a73.5.5 Amendment 1 + \u00a73.8\n"
                        "folder-mirror UID-duplication sanctioned exception.")
GOLDEN_NORMALISATION = (
    "artifacts() of this file: each uid replaced by {the role it names} (FILE:<root>:<path>, FOLDER:<root>:<path>), "
    "each fixture root by <STUDIO> or <MOUNT>, a folder mirror's Members rows sorted, journal event ids dropped; "
    "sidecars, entries, markers and mirrors as their full text, index rows as their JSON line, sources by sha256")


def golden_name(scenario: str) -> str:
    return f"{scenario}-df7ff13cb.golden.json"


def fixture_digest() -> str:
    """sha256 of every input of this file the goldens were measured from: the sources and the fixed stamps."""
    digest = hashlib.sha256()
    for rel in sorted(SOURCES):
        digest.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(SOURCES[rel]).hexdigest().encode("ascii") + b"\n")
    for value in (FIXED_DATE, FIXED_ISO, str(FIXED_MTIME), RUN_UID, EXECUTIVE, MOUNT_UID, ROOT_FILE):
        digest.update(value.encode("utf-8") + b"\n")
    return digest.hexdigest()


def serialise_artifacts(scenario: str, found: dict) -> bytes:
    rows = [[kind, role, content] for (kind, role), content in sorted(found.items())]
    return (json.dumps({"scenario": scenario, "artifacts": rows}, indent=1, sort_keys=True, ensure_ascii=True)
            + "\n").encode("ascii")


def load_golden(case: unittest.TestCase, scenario: str) -> dict:
    """A golden measured at the base, or a FAILURE naming what is missing or altered. Never a skip."""
    path = FIXTURES / golden_name(scenario)
    provenance_path = FIXTURES / GOLDEN_PROVENANCE_NAME
    if not path.is_file() or not provenance_path.is_file():
        case.fail(f"golden missing: {path.name} and its provenance {GOLDEN_PROVENANCE_NAME} must both be committed "
                  f"in {FIXTURES}; re-measure with the command the provenance names")
    raw = path.read_bytes()
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    recorded = (provenance.get("files") or {}).get(path.name) or {}
    case.assertEqual(hashlib.sha256(raw).hexdigest(), recorded.get("sha256"),
                     f"golden altered: {path.name}'s bytes do not match the sha256 its provenance recorded")
    data = json.loads(raw.decode("ascii"))
    return {(kind, role): content for kind, role, content in data["artifacts"]}


# --------------------------------------------------------------------------- #
# AC2                                                                          #
# --------------------------------------------------------------------------- #

def _description(text: str):
    import yaml
    block = split_frontmatter(text)[0].get("description")
    return None if block is None else yaml.safe_load(block).get("description")


# --------------------------------------------------------------------------- #
# AC2, the batch tool's half (Argus A215 evt 3000, Metis G153 evt 1770): the    #
# witness that the batch tool and a walker path write the same pair. Argus A215 #
# evt 3012: the minters are pinned the same way on both sides, and the locked    #
# AC2 command collects this witness (its methods are OnePairWriterOnEveryPath's). #
# --------------------------------------------------------------------------- #

class BatchAndWalkerPairWitness:
    """AC2: "For the same input the four paths write byte-identical sidecars and entries." The walker's three paths are
    compared in the tests above; this is the witness that compares the batch tool with a walker path: ONE file below
    the Studio root (the root itself is the named exception f015cdb3230e, and is not here), imported twice in matched
    genesis Studios with the clock AND the uid minter pinned the same way: by the walker's create-sidecar, and by
    `tropo-import-batch.py apply` from a manifest holding exactly the values create-sidecar wrote.

    These methods belong to OnePairWriterOnEveryPath (the class mixes this in), so the spec's locked AC2 command,
    which names that class, collects them, and nothing runs twice. The matched Studios are built on the first witness
    test, under this mixin's own names and its own temporary folder, so the class's own fixture is not touched.

    What holds, said exactly: with the same uids and the same day, the two pairs are byte-identical except `created_by`
    and `modified_by`, which differ by the spec's own word (AC6 and AC14: the batch stamps the executive that ran it,
    never the tool, where the walker stamps itself). The test asserts the named values on both sides by value first (so
    a pair that is equal because both are empty cannot pass), the four stamps by value, the file uid and the folder
    uid EQUAL across the two sides by value, and then compares the literal bytes with EXACTLY those two lines taken out
    of each file, counting what it took out so a third differing line cannot hide among them.
    """

    WITNESS_FOLDER = "projects/acme-demo"
    WITNESS_REL = f"{WITNESS_FOLDER}/brief.docx"

    @classmethod
    def _witness(cls):
        """The matched Studios, built once, by the first witness test (setUpClass is the class's own)."""
        built = cls.__dict__.get("_witness_built")
        if built is not None:
            return built
        walker, batch = load_walker(), load_batch()
        tmp = tempfile.TemporaryDirectory(prefix="batch-walker-pair-")
        cls.addClassCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        source_bytes = docx_bytes(BRIEF_DESCRIPTION)
        roots = {side: cls._witness_studio(base / side, source_bytes) for side in ("walker", "batch")}
        with telemetry_redirected(), deterministic(walker), quiet():
            create_sidecar(walker, roots["walker"], roots["walker"] / cls.WITNESS_REL)
        pairs = {"walker": cls._witness_pair(roots["walker"])}
        # The matched manifest: exactly the values create-sidecar wrote for this file (a description is omitted by the
        # batch tool's own rule when empty; this file has one, so it is carried).
        written = pairs["walker"]["sidecar_front"]
        manifest = {
            "batch": {"run": "r1", "owner": EXECUTIVE, "scope": "private"},
            "folders": [{"path": cls.WITNESS_FOLDER, "class": "project"}],
            "files": [{"source": cls.WITNESS_REL, "sha256": hashlib.sha256(source_bytes).hexdigest(),
                       "description": str(written["description"])}],
        }
        code, out, err = cls._witness_apply(batch, roots["batch"], manifest, base / "manifest.yaml")
        pairs["batch"] = cls._witness_pair(roots["batch"]) if code == 0 else None
        cls._witness_built = types.SimpleNamespace(
            walker=walker, batch=batch, roots=roots, source_bytes=source_bytes, pairs=pairs,
            batch_exit=code, batch_out=out, batch_err=err)
        return cls._witness_built

    @classmethod
    def _witness_studio(cls, path: Path, source_bytes: bytes) -> Path:
        root = genesis_studio(path)
        (root / cls.WITNESS_FOLDER).mkdir(parents=True)
        (root / cls.WITNESS_REL).write_bytes(source_bytes)
        os.utime(root / cls.WITNESS_REL, (FIXED_MTIME, FIXED_MTIME))
        return root

    @classmethod
    def _witness_apply(cls, batch, root: Path, manifest: dict, manifest_path: Path):
        """The real apply path (the batch tool's main) in this process, with the clock and the uid minter of the walker
        IT loads pinned the same way the walker side's were (a counter from the same start): the batch tool loads
        tropo-folder.py, and so its own walker module, on every call, so patching the test's walker does not reach it.
        One counter serves every walker copy the call loads, so no two mints in the run can share a uid."""
        import yaml
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
        real_loader = batch._load_sibling
        counter = UidCounter()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            def pinned_loader(filename, name):
                module = real_loader(filename, name)
                if filename == "tropo-folder.py":
                    stack.enter_context(mock.patch.object(module.walker, "generate_uid", counter))
                    stack.enter_context(mock.patch.object(module.walker, "now_date", lambda: FIXED_DATE))
                    stack.enter_context(mock.patch.object(module.walker, "now_iso", lambda: FIXED_ISO))
                return module
            stack.enter_context(mock.patch.object(batch, "_load_sibling", pinned_loader))
            stack.enter_context(telemetry_redirected())
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            try:
                code = batch.main(["apply", "--studio-root", str(root), str(manifest_path), "--executive", EXECUTIVE])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    @classmethod
    def _witness_pair(cls, root: Path) -> dict:
        sidecar = root / cls.WITNESS_FOLDER / ".tropo-studio" / "brief.docx.tropo.md"
        front = front_of(sidecar)
        uid = str(front["uid"])
        entry = root / "vault" / "files" / f"{uid}.md"
        # the folder's uid from the FOLDER's own marker, not from the sidecar's member_of (which would make that check
        # compare a value with itself)
        folder_uid = str(front_of(root / cls.WITNESS_FOLDER / ".tropo-studio" / ".tropo-folder.md")["uid"])
        return {"root": root, "uid": uid, "folder_uid": folder_uid,
                "sidecar_text": sidecar.read_text(encoding="utf-8"), "entry_text": entry.read_text(encoding="utf-8"),
                "sidecar_front": front, "entry_front": front_of(entry)}

    def _both(self):
        built = self._witness()
        self.assertEqual(built.batch_exit, 0,
                         f"the batch apply did not complete: {built.batch_out[-600:]}{built.batch_err[-600:]}")
        return built.pairs["walker"], built.pairs["batch"]

    def test_the_named_values_are_asserted_on_both_sides(self):
        """So a pair that is equal because both sides are empty cannot pass: every value is named and compared with what
        the file and the manifest say, on the sidecar and on the entry, on each side."""
        pairs = self._both()
        built = self._witness()
        walker_hash, walker_function = built.walker.compute_hash(built.roots["walker"] / self.WITNESS_REL)
        size = len(built.source_bytes)
        for side, pair in zip(("walker", "batch"), pairs):
            for kind in ("sidecar", "entry"):
                front = pair[f"{kind}_front"]
                with self.subTest(side=side, kind=kind):
                    self.assertEqual(front["title"], "brief.docx")
                    self.assertEqual(front["owner"], EXECUTIVE)
                    self.assertEqual(front["description"], BRIEF_DESCRIPTION,
                                     f"the description the walker wrote is not on the {side} side's {kind}: "
                                     f"{front.get('description')!r}")
                    self.assertEqual((front["hash_function"], front["source_hash"]), (walker_function, walker_hash))
                    self.assertEqual(walker_function, "content-aware", "the file must exercise the content-aware hash")
                    self.assertEqual(front["source_size_bytes"], size)
                    self.assertEqual(front["member_of"], [pair["folder_uid"]])
                    self.assertEqual(front["governance"], "tier-1-sidecar")
                    self.assertEqual(front["original_path"], self.WITNESS_REL)
                    self.assertEqual((front["type"], front["status"], front["content_class"]),
                                     ("external-artifact", "active", "imported-external"))
                    self.assertEqual(front["schema_version"], 2)
                    self.assertTrue(isinstance(front.get("original_styles"), dict) and front["original_styles"].get("page"),
                                    f"the style record is missing or empty on the {side} side's {kind}")
            entry = pair["entry_front"]
            self.assertEqual(entry["extraction_scope"], "private")
            # The LIMIT of this witness, stated and asserted so it cannot be read as more: create-sidecar has no way to
            # write tags or relations, so both sides are empty here by construction and a batch path that dropped them
            # would not be seen by this comparison (T115 mutant k13). The batch tool's own tags and relations are
            # covered by the apply tests; a witness for them needs a walker path that writes them.
            self.assertEqual((pair["sidecar_front"].get("tags") or [], entry.get("tags") or []), ([], []))
            self.assertEqual(entry["relations"], [])
            self.assertEqual(entry["source_path"], self.WITNESS_REL)
            self.assertEqual(pair["sidecar_front"]["source_path"], "../brief.docx")

    def test_the_four_stamps_are_asserted_by_value(self):
        """The one difference the spec intends: the walker stamps itself, the batch tool stamps the executive; and the
        clock is pinned, so the dates agree."""
        walker_pair, batch_pair = self._both()
        walker = self._witness().walker
        tool = f"{walker.TOOL_NAME}-v{walker.TOOL_VERSION}"
        for kind in ("sidecar", "entry"):
            with self.subTest(kind=kind):
                for key in ("created_by", "modified_by"):
                    self.assertEqual(walker_pair[f"{kind}_front"][key], tool, f"the walker's {key} is not its own stamp")
                    self.assertEqual(batch_pair[f"{kind}_front"][key], EXECUTIVE, f"the batch tool's {key} is not the executive")
                for pair in (walker_pair, batch_pair):
                    self.assertEqual((str(pair[f"{kind}_front"]["created"]), str(pair[f"{kind}_front"]["modified"])),
                                     (FIXED_DATE, FIXED_DATE), "the pinned clock did not reach this writer")

    def test_the_pairs_are_byte_identical_but_for_exactly_the_two_author_stamps(self):
        walker_pair, batch_pair = self._both()
        # Both minters are pinned with a counter from the same start, so the two sides hold the SAME uids, by value: the
        # comparison below is of the literal bytes, with no uid replaced by a role name. If the two paths mint in a
        # different order, these two lines fail and say so, and the build reports the two orders.
        self.assertEqual(walker_pair["uid"], batch_pair["uid"],
                         "the file uid differs across the sides: the minter pin did not reach every mint, or the two "
                         "paths mint in a different order")
        self.assertEqual(walker_pair["folder_uid"], batch_pair["folder_uid"],
                         "the folder uid differs across the sides: the minter pin did not reach every mint, or the two "
                         "paths mint in a different order")
        for kind in ("sidecar", "entry"):
            with self.subTest(kind=kind):
                trimmed = []
                for pair in (walker_pair, batch_pair):
                    lines = pair[f"{kind}_text"].split("\n")
                    kept = [line for line in lines if not line.startswith(("created_by: ", "modified_by: "))]
                    self.assertEqual(len(lines) - len(kept), 2,
                                     f"expected exactly the two author-stamp lines out of the {kind}, took {len(lines) - len(kept)}")
                    trimmed.append(kept)
                self.assertEqual(trimmed[0], trimmed[1],
                                 f"the batch tool and the walker wrote different {kind} bytes beyond the two author stamps: "
                                 + "; ".join(f"{a!r} / {b!r}" for a, b in zip(trimmed[0], trimmed[1]) if a != b))


class OnePairWriterOnEveryPath(BatchAndWalkerPairWitness, unittest.TestCase):
    """AC2: one writer produces the sidecar and the entry from the same values on every path that creates a pair.

    The in-tree paths (create-sidecar, ingest, reconcile-apply) and the mounted ones (create-sidecar and ingest as
    tropo-folder runs them, and an applied create event) each import the same six files, with the same uids and clock;
    their pairs are compared byte for byte, each uid replaced by the role it names. The batch tool's witness
    (BatchAndWalkerPairWitness, above) is mixed in so that the locked AC2 command, which names this class, runs it.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.walker = load_walker()
        cls._tmp = tempfile.TemporaryDirectory(prefix="pair-paths-")
        cls.parent = Path(cls._tmp.name).resolve()
        cls.runs = {scenario: run_in_process(cls.walker, scenario, cls.parent)
                    for scenario in GROUPS["in-tree"] + GROUPS["mounted"]}

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def assert_paths_write_one_pair(self, group: str) -> None:
        first, *others = GROUPS[group]
        for other in others:
            with self.subTest(path=other):
                diffs = compare_runs(self.runs[first], self.runs[other], PAIR_KINDS)
                self.assertEqual(
                    diffs, [],
                    f"the identical-bytes assertion: the pairs {other} wrote differ from {first}'s at "
                    + "; ".join(f"{kind} {role} [{key}]" for kind, role, key in diffs))

    def test_every_in_tree_path_writes_byte_identical_pairs_for_one_input(self):
        self.assert_paths_write_one_pair("in-tree")

    def test_every_mounted_path_writes_byte_identical_pairs_for_one_input(self):
        self.assert_paths_write_one_pair("mounted")

    # -- the goldens: the paths that must not move, against the base (round 2) -- #

    def test_the_paths_that_must_not_move_write_the_bytes_measured_at_the_base(self):
        """create-sidecar and ingest, in-tree and mounted, write every artifact the base wrote, byte for byte."""
        import yaml
        for scenario in GOLDEN_SCENARIOS:
            with self.subTest(path=scenario):
                golden = load_golden(self, scenario)
                diffs = compare_runs(golden, self.runs[scenario])
                # f0152da71fdf deliberately adds content tracking at creation.
                # Keep the original goldens intact, and validate each additive
                # value against its source/companion before excluding it.
                additions = {"content_sha256"}
                row_additions = additions | {"source_hash", "hash_function", "source_size_bytes", "source_mtime"}
                for kind, role, key in diffs:
                    if role.startswith("FILE:") and key in (row_additions if kind == "index-row" else additions):
                        sidecar_text = self.runs[scenario][("sidecar", role)]
                        sidecar = yaml.safe_load(sidecar_text.split("---", 2)[1])
                        relative = role.split(":", 2)[2].removeprefix("04-external-work/")
                        self.assertEqual(sidecar["content_sha256"], hashlib.sha256(SOURCES[relative]).hexdigest())
                        if kind == "index-row":
                            actual = json.loads(self.runs[scenario][(kind, role)])[key]
                            self.assertEqual(str(actual).replace("Z", "+00:00").replace("T", " "),
                                             str(sidecar[key]).replace("Z", "+00:00").replace("T", " "))
                diffs = [(kind, role, key) for kind, role, key in diffs
                         if not (role.startswith("FILE:") and key in
                                 (row_additions if kind == "index-row" else additions))]
                self.assertEqual(
                    diffs, [],
                    f"the bytes measured at the base moved: {scenario} differs from its golden at "
                    + "; ".join(f"{kind} {role} [{key}]" for kind, role, key in diffs))

    def test_the_goldens_are_committed_with_their_provenance(self):
        provenance_path = FIXTURES / GOLDEN_PROVENANCE_NAME
        if not provenance_path.is_file():
            self.fail(f"golden missing: the provenance {GOLDEN_PROVENANCE_NAME} is not committed in {FIXTURES}")
        provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
        self.assertEqual(provenance.get("measured_at_commit"), BASE_COMMIT,
                         "the goldens were not measured at the base this phase is compared with")
        self.assertIn("--measure-golden", provenance.get("command", ""))
        self.assertEqual(provenance.get("fixture_inputs_sha256"), fixture_digest(),
                         "the fixture inputs changed since the goldens were measured: re-measure them with the "
                         "provenance's command, at its commit")
        self.assertEqual(sorted(provenance.get("files") or {}), sorted(golden_name(s) for s in GOLDEN_SCENARIOS),
                         "the provenance does not list exactly the goldens of the paths that must not move")
        self.assertTrue(provenance.get("remeasure_when"), "the provenance does not say when to re-measure")
        for scenario in GOLDEN_SCENARIOS:
            with self.subTest(path=scenario):
                golden = load_golden(self, scenario)
                counts = collections.Counter(kind for kind, _ in golden)
                self.assertEqual(dict(counts), provenance["files"][golden_name(scenario)]["artifacts"],
                                 f"the golden of {scenario} does not hold the artifacts its provenance counted")
                self.assertGreaterEqual(counts["sidecar"], len(SOURCES), f"the golden of {scenario} is not a full run")
                self.assertGreaterEqual(counts["entry"], len(SOURCES), f"the golden of {scenario} is not a full run")

    def test_a_missing_or_altered_golden_fails_by_name(self):
        """The loader fails, by name, on a golden that is not there or not the bytes its provenance recorded."""
        module = sys.modules[type(self).__module__]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(module, "FIXTURES", Path(tmp)):
            with self.assertRaises(self.failureException) as caught:
                load_golden(self, "create-sidecar")
            self.assertIn("golden missing", str(caught.exception))
            raw = serialise_artifacts("create-sidecar", {("other", "studio:x"): "sha256:00"})
            (Path(tmp) / golden_name("create-sidecar")).write_bytes(raw)
            (Path(tmp) / GOLDEN_PROVENANCE_NAME).write_text(json.dumps({"files": {golden_name("create-sidecar"): {
                "sha256": hashlib.sha256(raw).hexdigest()}}}), encoding="utf-8")
            self.assertEqual(load_golden(self, "create-sidecar"), {("other", "studio:x"): "sha256:00"})
            (Path(tmp) / golden_name("create-sidecar")).write_bytes(raw.replace(b"sha256:00", b"sha256:01"))
            with self.assertRaises(self.failureException) as caught:
                load_golden(self, "create-sidecar")
            self.assertIn("golden altered", str(caught.exception))

    def test_the_goldens_differ_from_the_base_only_by_the_amendments(self):
        """The goldens were amended TWICE, each time by a named, ruled difference: (1) A213 2774, the folder mirror's link to the tool's own Studio's spec
        stripped; (2) importer v2 AC3, the owner of a pair is the executive that ran the import, not the tool. Putting BOTH back into each golden must give exactly
        the bytes measured at the base (the sha256 the provenance kept as `base_sha256`): nothing else moved."""
        provenance = json.loads((FIXTURES / GOLDEN_PROVENANCE_NAME).read_text(encoding="utf-8"))
        amendments = provenance.get("amendments") or []
        self.assertEqual(2, len(amendments), "the provenance does not record exactly the two amendments")
        self.assertEqual(OLD_MIRROR_PARAGRAPH, amendments[0].get("old_paragraph"), "the provenance does not record the paragraph that was removed")
        self.assertEqual(load_pair().MIRROR_UID_PARAGRAPH, amendments[0].get("new_paragraph"), "the provenance does not record the paragraph the mirror carries now")
        pairs = amendments[1].get("replace") or []
        self.assertEqual(2, len(pairs), "the provenance does not record the owner replacements")
        for scenario in GOLDEN_SCENARIOS:
            with self.subTest(path=scenario):
                data = json.loads((FIXTURES / golden_name(scenario)).read_bytes().decode("ascii"))
                put_back = collections.Counter()
                for row in data["artifacts"]:
                    if not isinstance(row[2], str):
                        continue
                    self.assertNotIn(OLD_MIRROR_PARAGRAPH, row[2], f"a {row[0]} in the golden still carries the removed link")
                    for old, new in pairs:                       # amendment 2 undone first, the later one
                        if new in row[2]:
                            put_back[new] += row[2].count(new)
                            row[2] = row[2].replace(new, old)
                    if load_pair().MIRROR_UID_PARAGRAPH in row[2]:
                        put_back["paragraph"] += 1
                        row[2] = row[2].replace(load_pair().MIRROR_UID_PARAGRAPH, OLD_MIRROR_PARAGRAPH)
                self.assertEqual(2, put_back["paragraph"], "the golden does not carry the new paragraph in its two folder mirrors")
                self.assertEqual(amendments[1]["counts_per_golden"][golden_name(scenario)], [put_back[new] for _old, new in pairs],
                                 "the owner replacements found are not the ones the provenance counted")
                restored = (json.dumps(data, indent=1, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")
                self.assertEqual(provenance["files"][golden_name(scenario)]["base_sha256"], hashlib.sha256(restored).hexdigest(),
                                 f"the golden of {scenario} differs from the base by more than its two amendments")

    def test_no_shipped_mirror_text_names_a_record_it_was_not_given(self):
        """The LINK CLASS, not one uid (A213 2778): a folder mirror written by any path, and the walker's own renderer (the text reconcile compares a mirror
        with), carry no uid token but the ones the run made. A uid baked into the template is a record a customer Studio does not hold."""
        token = re.compile(r"(?<![0-9a-f])[0-9a-f]{8}(?:[0-9a-f]{4})?(?![0-9a-f])")
        texts = {f"{scenario} mirror": text for scenario, run in self.runs.items() for (kind, _role), text in run.items() if kind == "mirror"}
        rendered = self.walker.render_folder_mirror(
            self.parent, "aaaa00000001", "docs", "docs", "docs/.tropo-studio/.tropo-folder.md", parent_member="aaaa00000002", owner="alex",
            created="2026-10-09", created_by="alex", modified="2026-10-09", modified_by="alex", members_section="## Members\n\n(none)\n")
        texts["the walker's render_folder_mirror"] = rendered
        self.assertGreaterEqual(len(texts), 3, "the scan saw too few mirrors to mean anything")
        for name, text in sorted(texts.items()):
            with self.subTest(text=name):
                body = text.split("\n---\n", 2)[-1]       # the prose after the front matter: where a template would name a record
                allowed = {"aaaa00000001", "aaaa00000002"} if name.startswith("the walker") else set()      # a run's own uids are replaced by their roles
                named = sorted(set(token.findall(body)) - allowed)
                self.assertEqual([], named, f"{name} names a record it was not given in its text: {named}")

    def test_tropo_folder_still_recognises_every_mirror_by_the_phrase_it_keys_on(self):
        """tropo-folder.py (`_is_verified_mount_projection`) knows a folder mirror by a phrase in its body. A mirror text written without it is not known as one:
        the writer and that reader change together (the strip of the spec link kept the phrase, word for word)."""
        source = (TOOLS / "tropo-folder.py").read_text(encoding="utf-8")
        phrases = re.findall(r'"(folder-mirror [^"]*)" in body', source)
        self.assertEqual(["folder-mirror UID-duplication sanctioned exception"], phrases, "tropo-folder.py no longer keys on the phrase this test knows")
        mirrors = {f"{scenario} {role}": text for scenario, run in self.runs.items() for (kind, role), text in run.items() if kind == "mirror"}
        self.assertGreaterEqual(len(mirrors), 3)
        for name, text in sorted(mirrors.items()):
            with self.subTest(mirror=name):
                self.assertIn(phrases[0], text, f"{name} lacks the phrase tropo-folder.py recognises a mirror by")
        self.assertIn(phrases[0], load_pair().MIRROR_UID_PARAGRAPH + ".", "the shared paragraph lacks the phrase")

    def test_no_description_is_missing_on_any_path(self):
        for scenario in GROUPS["in-tree"] + GROUPS["mounted"]:
            for name, expected in (("brief.docx", BRIEF_DESCRIPTION), ("broken.docx", BROKEN_DESCRIPTION)):
                role = file_role(scenario, f"acme-notes/{name}")
                for kind in ("sidecar", "entry"):
                    with self.subTest(path=scenario, file=name, kind=kind):
                        text = self.runs[scenario].get((kind, role))
                        self.assertIsNotNone(text, f"{scenario} wrote no {kind} for {name}")
                        self.assertEqual(
                            _description(text), expected,
                            f"no description missing: the {kind} {scenario} wrote for {name} "
                            f"has description {_description(text)!r}")

    def test_the_style_record_is_on_every_path(self):
        for scenario in GROUPS["in-tree"] + GROUPS["mounted"]:
            role = file_role(scenario, "acme-notes/brief.docx")
            for kind in ("sidecar", "entry"):
                with self.subTest(path=scenario, kind=kind):
                    front = split_frontmatter(self.runs[scenario].get((kind, role)) or "")[0]
                    self.assertIn("original_styles", front,
                                  f"no style record: the {kind} {scenario} wrote for brief.docx has no original_styles")

    def test_every_path_writes_the_folder_mirror_with_its_member_line_and_the_index_rows(self):
        for scenario in GROUPS["in-tree"] + GROUPS["mounted"]:
            run = self.runs[scenario]
            for folder in FOLDERS:
                role = folder_role(scenario, folder)
                with self.subTest(path=scenario, folder=folder):
                    mirror = run.get(("mirror", role))
                    self.assertIsNotNone(mirror, f"no folder mirror: {scenario} wrote no mirror for {folder}")
                    if not scenario.endswith("-mounted"):
                        self.assertIsNotNone(run.get(("index-row", role)),
                                             f"no index row: {scenario} wrote no index row for the folder {folder}")
            for rel in SOURCES:
                role = file_role(scenario, rel)
                folder = rel.rsplit("/", 1)[0]
                with self.subTest(path=scenario, file=rel):
                    if not scenario.endswith("-mounted"):
                        self.assertIsNotNone(run.get(("index-row", role)),
                                             f"no index row: {scenario} wrote no index row for {rel}")
                        self.assertIn("{" + role + "}", run.get(("mirror", folder_role(scenario, folder))) or "",
                                      f"no member line: the mirror of {folder} does not list {rel} after {scenario}")

    def test_each_create_path_writes_through_the_one_pair_writer(self):
        walker = self.walker
        self.assertTrue(hasattr(walker, "import_pair"),
                        "the walker does not load the pair writer (lib/import_pair.py)")
        real = walker.import_pair.write_pair
        expected = sorted(f"{Path(rel).name}.tropo.md" for rel in SOURCES)
        for scenario in GROUPS["in-tree"] + GROUPS["mounted"]:
            seen = []

            def spy(studio_root, sidecar_path, meta, *args, **kwargs):
                seen.append(Path(sidecar_path).name)
                return real(studio_root, sidecar_path, meta, *args, **kwargs)

            with self.subTest(path=scenario), tempfile.TemporaryDirectory(prefix="pair-spy-") as tmp:
                studio, mount = build_scenario(walker, scenario, Path(tmp) / scenario)
                with mock.patch.object(walker.import_pair, "write_pair", spy), deterministic(walker), quiet():
                    run_scenario(walker, scenario, studio, mount)
                self.assertEqual(sorted(seen), expected,
                                 f"{scenario} wrote a pair without the pair writer: it saw {sorted(seen)}")

    def test_the_census_of_writers_matches_the_grep_of_the_tree(self):
        self.assertEqual(census_grep(TOOLS), sorted(WRITER_CENSUS),
                         "the writers the grep finds under vault/tools are not the census")
        walker_path = TOOLS / "tropo-import-walker.py"
        self.assertEqual(sorted(walker_function_grep(walker_path)), sorted(WALKER_FUNCTION_CENSUS),
                         "the walker functions that write a pair, marker or mirror are not the census")
        calls = walker_functions(walker_path)
        for name, reason in WALKER_FUNCTION_CENSUS.items():
            if reason.startswith("pair:"):
                with self.subTest(function=name):
                    self.assertTrue(calls.get(name, set()) & {"_create_import_pair", "import_pair.write_pair"},
                                    f"{name} is censused as creating through the pair writer and does not call it")
        self.assertIn("import_pair.write_pair", calls.get("_create_import_pair", set()),
                      "_create_import_pair does not call the pair writer")
        self.assertIn("ingest_files", calls.get("cmd_ingest", set()),
                      "the ingest command bypasses the shared walker")
        self.assertIn("cmd_create_sidecar", calls.get("ingest_files", set()),
                      "the shared walker no longer creates through create-sidecar")

    # -- one dict, today's bytes --------------------------------------------- #

    def test_the_walker_renders_todays_bytes(self):
        """Pins today's bytes through the walker's public renderers (green before the cure, and after it)."""
        walker = self.walker
        with deterministic(walker), tempfile.TemporaryDirectory() as tmp:
            sidecar = Path(tmp) / "s.tropo.md"
            walker.write_sidecar(
                sidecar, "a1b2c3d4e5f6", _GOLDEN_NAME, f"../{_GOLDEN_NAME}",
                f"04-external-work/acme-notes/{_GOLDEN_NAME}", 2048, "2026-10-01T09:30:00Z", "ab" * 32,
                "content-aware", "f6e5d4c3b2a1", description='Quarterly brief: "Q4" plan',
                original_styles=_GOLDEN_STYLES, owner=TOOL_OWNER)
            self.assertEqual(sidecar.read_text(encoding="utf-8"), GOLDEN_SIDECAR)
            entry = walker.render_vault_projection(
                "a1b2c3d4e5f6", f"04-external-work/acme-notes/.tropo-studio/{_GOLDEN_NAME}.tropo.md",
                f"04-external-work/acme-notes/{_GOLDEN_NAME}", _GOLDEN_NAME, "f6e5d4c3b2a1", _GOLDEN_NAME, 2048,
                "2026-10-01T09:30:00Z", "ab" * 32, "content-aware", f"04-external-work/acme-notes/{_GOLDEN_NAME}",
                description='Quarterly brief: "Q4" plan', original_styles=_GOLDEN_STYLES, owner=TOOL_OWNER)
            self.assertEqual(entry, GOLDEN_ENTRY)
            mounted = walker.render_vault_projection(
                "a1b2c3d4e5f6", "/share/acme/.tropo-studio/n.md.tropo.md", "/share/acme/n.md", "n.md",
                "f6e5d4c3b2a1", "n.md", 6, "2026-10-01T09:30:00Z", "cd" * 32, "sha256", "/share/acme/n.md",
                mount_uid=MOUNT_UID, mount_relpath="n.md", owner=TOOL_OWNER)
            self.assertEqual(mounted, GOLDEN_MOUNTED_ENTRY)

    def test_the_walker_builds_todays_index_row(self):
        """Pins today's row, key order included, through append_projection_index_row."""
        walker = self.walker
        captured = []
        with deterministic(walker), tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(walker, "_route_index_row", lambda root, row: captured.append(row) or True):
            (Path(tmp) / "vault").mkdir()
            (Path(tmp) / "vault" / "00-index.jsonl").write_text("", encoding="utf-8")
            walker.append_projection_index_row(
                Path(tmp), "a1b2c3d4e5f6", "Brief.docx", "f6e5d4c3b2a1", "Brief.docx",
                "04-external-work/acme-notes/Brief.docx", description="Quarterly brief", owner=TOOL_OWNER)
        self.assertEqual(len(captured), 1)
        self.assertEqual(list(captured[0].items()), GOLDEN_ROW)

    def test_the_pair_writer_renders_todays_bytes_from_one_dict(self):
        pair = load_pair()
        helpers = self.walker._pair_render_helpers()
        meta = golden_meta(pair)
        self.assertEqual(pair.render_sidecar(meta, helpers), GOLDEN_SIDECAR,
                         "the pair writer's sidecar is not today's bytes")
        self.assertEqual(pair.render_entry(meta, helpers), GOLDEN_ENTRY,
                         "the pair writer's entry is not today's bytes")
        mounted = golden_meta(
            pair, title="n.md", description="", source_hash="cd" * 32, hash_function="sha256",
            source_filename="n.md", source_size_bytes=6, sidecar_source_path="../n.md",
            source_path="/share/acme/n.md", original_path="/share/acme/n.md",
            sidecar_ref="/share/acme/.tropo-studio/n.md.tropo.md", original_styles=None, scope="external",
            mount_uid=MOUNT_UID, mount_relpath="n.md")
        self.assertEqual(pair.render_entry(mounted, helpers), GOLDEN_MOUNTED_ENTRY)

    def test_the_pair_writer_builds_todays_index_row_from_the_same_dict(self):
        pair = load_pair()
        meta = golden_meta(
            pair, title="Brief.docx", description="Quarterly brief", source_filename="Brief.docx",
            source_path="04-external-work/acme-notes/Brief.docx", original_path="04-external-work/acme-notes/Brief.docx")
        self.assertEqual(list(pair.entry_index_row(meta, self.walker._pair_render_helpers()).items()), GOLDEN_ROW)

    def test_one_dict_feeds_both_files(self):
        pair = load_pair()
        helpers = self.walker._pair_render_helpers()
        meta = golden_meta(pair, description="One value, two files", title="Retitled.docx",
                           source_hash="ef" * 32, parent="0f0f0f0f0f0f")
        sidecar, _ = split_frontmatter(pair.render_sidecar(meta, helpers))
        entry, _ = split_frontmatter(pair.render_entry(meta, helpers))
        shared = ("uid", "type", "status", "title", "content_class", "owner", "source_filename", "original_path",
                  "source_size_bytes", "source_mtime", "source_hash", "hash_function", "member_of", "governance",
                  "description", "original_styles", "created", "created_by", "modified", "modified_by",
                  "schema_version")
        for key in shared:
            with self.subTest(key=key):
                self.assertIn(key, sidecar)
                self.assertEqual(sidecar[key], entry.get(key), f"the sidecar and the entry disagree on {key}")
        self.assertIn('"One value, two files"', sidecar["description"])
        self.assertIn('"Retitled.docx"', entry["title"])
        self.assertIn('"0f0f0f0f0f0f"', entry["member_of"])

    # -- phase 3: tags and relations, rendered (Talos T110's ruling 1, 2026-10-07) -- #

    def test_tags_and_relations_render_in_both_files_from_the_one_dict(self):
        """Phase 1 refused them "until the manifest phase renders them"; this is that phase. Both files carry them
        from the one dict, as the capsule's existing optional fields; a relation is written as {rel, to} (and its
        note), the shape the indexer reads as an edge; the entry's body lists them."""
        import yaml
        pair = load_pair()
        helpers = self.walker._pair_render_helpers()
        meta = golden_meta(pair, tags=PAIR_TAGS, relations=PAIR_RELATIONS)
        sidecar_text = rendered(self, pair.render_sidecar, meta, helpers)
        entry_text = rendered(self, pair.render_entry, meta, helpers)
        for name, text in (("sidecar", sidecar_text), ("entry", entry_text)):
            front = yaml.safe_load(text.split("---\n")[1])
            with self.subTest(file=name):
                self.assertEqual(front.get("tags"), PAIR_TAGS, f"the {name} does not carry the tags")
                self.assertEqual(front.get("relations"), PAIR_RELATIONS, f"the {name} does not carry the relations")
        self.assertIn('description: "Quarterly brief: \\"Q4\\" plan"\n' + PAIR_TAG_AND_RELATION_LINES, sidecar_text,
                      "the sidecar's tags and relations are not the lines pinned here, after the description")
        self.assertIn("governance: tier-1-sidecar\n" + PAIR_TAG_AND_RELATION_LINES + "extraction_scope: private\n",
                      entry_text, "the entry's tags and relations are not the lines pinned here, in place of "
                                  "`relations: []`")
        self.assertNotIn("relations: []", entry_text, "the entry still writes the hard-coded `relations: []`")
        body = entry_text.split("---\n", 2)[2]
        self.assertIn("**Relations**\n\n- references `9f8e7d6c5b4a`\n"
                      "- replies-to `0a0a0a0a0a0a`: the brief it answers\n\n**Source:**", body,
                      "the entry's body does not list its relations")

    def test_empty_tags_and_relations_keep_todays_bytes(self):
        """The walker's paths pass none, so their bytes do not move (the goldens and the base comparison guard the
        paths; this guards the renderer alone)."""
        pair = load_pair()
        helpers = self.walker._pair_render_helpers()
        for empty in ((), [], None):
            with self.subTest(empty=empty):
                meta = golden_meta(pair, tags=empty, relations=empty)
                self.assertEqual(pair.render_sidecar(meta, helpers), GOLDEN_SIDECAR)
                self.assertEqual(pair.render_entry(meta, helpers), GOLDEN_ENTRY)
                self.assertEqual(list(pair.entry_index_row(golden_meta(
                    pair, tags=empty, relations=empty, title="Brief.docx", description="Quarterly brief",
                    source_filename="Brief.docx", source_path="04-external-work/acme-notes/Brief.docx",
                    original_path="04-external-work/acme-notes/Brief.docx"), helpers).items()), GOLDEN_ROW)

    def test_the_index_row_carries_the_tags_and_relations(self):
        pair = load_pair()
        row = pair.entry_index_row(golden_meta(pair, tags=PAIR_TAGS, relations=PAIR_RELATIONS),
                                   self.walker._pair_render_helpers())
        self.assertEqual(row.get("tags"), PAIR_TAGS, "the entry's index row drops the tags")
        self.assertEqual(row.get("relations"), PAIR_RELATIONS, "the entry's index row drops the relations")

    def test_a_tag_or_relation_the_writer_cannot_render_is_refused_by_its_shape(self):
        """The one refusal kept: a shape the writer cannot render (not a list of words; a relation that is not a
        mapping of a non-empty rel and to and an optional text note). Never dropped, never rendered half."""
        pair = load_pair()
        helpers = self.walker._pair_render_helpers()
        for key, value in PAIR_UNRENDERABLE:
            meta = golden_meta(pair, **{key: value})
            for render in (pair.render_sidecar, pair.render_entry):
                with self.subTest(key=key, value=value, file=render.__name__):
                    try:
                        render(meta, helpers)
                    except Exception as exc:  # noqa: BLE001 -- the kind of exception is the assertion
                        self.assertIsInstance(exc, ValueError, f"{key}={value!r} raised {type(exc).__name__} ({exc}), "
                                                               "not the writer's refusal of a shape it cannot render")
                        self.assertIn(f"cannot render {key}", str(exc))
                    else:
                        self.fail(f"the pair writer rendered {key}={value!r}, a shape it cannot render")

    def test_the_walkers_reader_still_finds_the_identity_of_a_sidecar_with_relations(self):
        """The walker's reduced YAML reader skips nested maps (the spec's parser rule). The uid, which every
        identity check reads through it, must still come back from a sidecar that carries a relations block."""
        pair = load_pair()
        with tempfile.TemporaryDirectory() as tmp:
            sidecar = Path(tmp) / "s.tropo.md"
            sidecar.write_text(rendered(self, pair.render_sidecar,
                                        golden_meta(pair, tags=PAIR_TAGS, relations=PAIR_RELATIONS),
                                        self.walker._pair_render_helpers()), encoding="utf-8")
            front = self.walker.parse_frontmatter(sidecar)
        self.assertEqual(str(front.get("uid")), "a1b2c3d4e5f6")
        self.assertEqual(front.get("source_hash"), "ab" * 32)

    # -- phase 3: the folder record (Talos T110's ruling 2, 2026-10-07) ------- #

    def test_the_folder_writer_writes_the_manifests_values_in_the_marker_the_mirror_and_the_row(self):
        import yaml
        pair = folder_writer(self)
        with tempfile.TemporaryDirectory() as tmp:
            studio, folder = folder_studio(Path(tmp))
            rows = []
            written = pair.write_folder(studio, folder, folder_meta(pair), self.walker._pair_render_helpers(),
                                        members_section=NO_MEMBERS, route_row=lambda row: rows.append(row) or True)
            marker_text = written.marker_path.read_text(encoding="utf-8")
            mirror_text = written.mirror_path.read_text(encoding="utf-8")
            self.assertEqual(written.marker_path, folder / ".tropo-studio" / ".tropo-folder.md")
            self.assertEqual(written.mirror_path, studio / "vault" / "files" / f"{FOLDER_UID}.md")
        marker = yaml.safe_load(marker_text.split("---\n")[1])
        mirror = yaml.safe_load(mirror_text.split("---\n")[1])
        for name, front in (("marker", marker), ("mirror", mirror)):
            for key, value in FOLDER_EXPECTED.items():
                with self.subTest(record=name, key=key):
                    self.assertEqual(front.get(key), value, f"the folder {name} does not carry the manifest's {key}")
        self.assertEqual(mirror.get("extraction_scope"), "private", "the folder mirror does not carry the scope")
        self.assertNotIn("extraction_scope", marker,
                         "the marker, the folder's authority as the sidecar is the file's, gained a scope field")
        self.assertEqual((mirror.get("mirror_of"), mirror.get("folder_marker_path")),
                         (FOLDER_UID, "projects/acme-demo/.tropo-studio/.tropo-folder.md"))
        self.assertIn(NO_MEMBERS, mirror_text, "the mirror does not carry the Members section it was given")
        self.assertEqual(len(rows), 1, "the folder's index row was not routed through the caller's sealed router")
        for key, value in dict(FOLDER_EXPECTED, extraction_scope="private", mirror_of=FOLDER_UID).items():
            with self.subTest(row=key):
                self.assertEqual(rows[0].get(key), value, f"the folder's index row does not carry {key}")
        self.assertNotIn("import-walker", marker_text + mirror_text + json.dumps(rows),
                         "the folder writer stamped the tool on a folder record")

    def test_the_folder_writer_with_the_walkers_values_writes_the_walkers_marker(self):
        """One template: with the values the walker writes (and no class, tags or relations) the folder writer's
        marker is the walker's write_folder_marker byte for byte; the walker's own writer stays as it is."""
        pair = folder_writer(self)
        walker = self.walker
        tool = TOOL_OWNER
        with tempfile.TemporaryDirectory() as tmp, deterministic(walker):
            studio, folder = folder_studio(Path(tmp))
            walker.write_folder_marker(folder, FOLDER_UID, folder.name, "projects/acme-demo",
                                       parent_member="f6e5d4c3b2a1", owner=tool)
            walkers = (folder / ".tropo-studio" / ".tropo-folder.md").read_text(encoding="utf-8")
        meta = folder_meta(pair, description="Imported folder governed by Tropo.", owner=tool, folder_class=None,
                           tags=[], relations=[], created_by=tool, modified_by=tool)
        self.assertEqual(pair.render_marker(meta, walker._pair_render_helpers()), walkers,
                         "the folder writer's marker is not the walker's for the walker's values")

    def test_a_written_folder_passes_the_validators_marker_and_mirror_checks(self):
        pair = folder_writer(self)
        validator = load_validator()
        with tempfile.TemporaryDirectory() as tmp:
            studio, folder = folder_studio(Path(tmp))
            pair.write_folder(studio, folder, folder_meta(pair), self.walker._pair_render_helpers(),
                              members_section=NO_MEMBERS)
            findings, checked, defects = validator.check_folder_mirror_integrity(studio)
        self.assertEqual((checked, defects), (1, 0), f"the validator's marker-mirror check: {findings}")

    def test_the_member_line_is_rebuilt_only_when_it_changes_and_stamps_the_editor(self):
        pair = folder_writer(self)
        helpers = self.walker._pair_render_helpers()
        with tempfile.TemporaryDirectory() as tmp:
            studio, folder = folder_studio(Path(tmp))
            written = pair.write_folder(studio, folder, folder_meta(pair), helpers, members_section=NO_MEMBERS)
            before = written.mirror_path.read_bytes()
            unchanged = pair.rebuild_members(studio, FOLDER_UID, NO_MEMBERS, modified="2026-10-08",
                                             modified_by="orpheus", helpers=helpers)
            self.assertIs(unchanged, False, "an unchanged member line rewrote the mirror: rebuild_members reported a "
                                            "write for the section the mirror already holds")
            self.assertEqual(written.mirror_path.read_bytes(), before,
                             "an unchanged member line rewrote the mirror (an exact repeat must write no byte)")
            changed = pair.rebuild_members(studio, FOLDER_UID, ONE_MEMBER, modified="2026-10-08",
                                           modified_by="orpheus", helpers=helpers)
            after = written.mirror_path.read_text(encoding="utf-8")
        self.assertIs(changed, True)
        self.assertIn(ONE_MEMBER, after, "the new member line is not in the mirror")
        self.assertNotIn("(No governed members yet.)", after)
        self.assertIn("\nmodified: 2026-10-08\nmodified_by: orpheus\n", after,
                      "the member line was rebuilt without stamping the executive that changed it")
        expected = pair.render_mirror(folder_meta(pair, modified="2026-10-08", modified_by="orpheus"), helpers,
                                      ONE_MEMBER)
        self.assertEqual(after, expected, "a rebuilt member line differs from a fresh render with that line")

    def test_an_unknown_key_in_the_one_dict_is_refused(self):
        pair = load_pair()
        with self.assertRaises(TypeError):
            pair.pair_metadata(uid="a1b2c3d4e5f6", titel="typo")

    # -- round 2: what Talos T110's mutants showed no test pinned ------------- #

    def test_a_record_without_a_uid_is_refused(self):
        """SI11."""
        pair = load_pair()
        for values in ({}, {"uid": ""}, {"uid": None, "title": "x"}):
            with self.subTest(values=values):
                with self.assertRaises(TypeError, msg="a record without a uid was accepted into the one dict"):
                    pair.pair_metadata(**values)

    def test_an_owner_that_needs_quotes_round_trips_and_a_token_stays_bare(self):
        """SI13: owner and the editor stamps are written bare when they are a plain token, quoted otherwise."""
        import yaml
        pair = load_pair()
        helpers = self.walker._pair_render_helpers()
        meta = golden_meta(pair, owner="a: b", created_by="x #y", modified_by="z")
        for render in (pair.render_sidecar, pair.render_entry):
            with self.subTest(file=render.__name__):
                front = split_frontmatter(render(meta, helpers))[0]
                self.assertEqual(front["owner"], 'owner: "a: b"', "an owner that needs quotes was written bare")
                self.assertEqual(front["created_by"], 'created_by: "x #y"',
                                 "an editor stamp that needs quotes was written bare")
                self.assertEqual(front["modified_by"], "modified_by: z", "a plain token was quoted")
                try:
                    loaded = yaml.safe_load(front["owner"])
                except yaml.YAMLError as exc:
                    self.fail(f"the owner line is not valid YAML: {exc}")
                self.assertEqual(loaded, {"owner": "a: b"}, "the owner does not read back as itself")
        self.assertIn("\nowner: import-walker-v1.0.6\n", pair.render_sidecar(golden_meta(pair), helpers),
                      "a plain token owner was quoted")

    def test_no_title_falls_back_to_the_source_file_name(self):
        """SI15."""
        pair = load_pair()
        helpers = self.walker._pair_render_helpers()
        meta = golden_meta(pair, title="")
        for render in (pair.render_sidecar, pair.render_entry):
            with self.subTest(file=render.__name__):
                front, body = split_frontmatter(render(meta, helpers))
                self.assertEqual(front["title"], f"title: {helpers.quote(_GOLDEN_NAME)}",
                                 "with no title the record did not fall back to the source file name")
                self.assertIn(f"# {_GOLDEN_NAME}", body, "with no title the body did not fall back to the file name")
        self.assertEqual(pair.entry_index_row(meta, helpers)["title"], _GOLDEN_NAME,
                         "with no title the index row did not fall back to the source file name")

    def test_a_backtick_in_a_title_is_an_apostrophe_in_the_sidecar_body_only(self):
        """SI16: a backtick would open a code span in the body; the front matter keeps the title as it is."""
        pair = load_pair()
        helpers = self.walker._pair_render_helpers()
        meta = golden_meta(pair, title="Q`4 plan.docx")
        for render, heading in ((pair.render_sidecar, "# Q'4 plan.docx — Tropo Sidecar"),
                                (pair.render_entry, "# Q'4 plan.docx (vault projection)")):
            with self.subTest(file=render.__name__):
                front, body = split_frontmatter(render(meta, helpers))
                self.assertEqual(front["title"], 'title: "Q`4 plan.docx"', "the front matter's title is not the title")
                self.assertIn(heading, body, "a backtick in the title reached the body, where it opens a code span")

    def test_an_absent_entry_home_is_created(self):
        """SI18."""
        pair = load_pair()
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp).resolve()
            sidecar = studio / "04-external-work" / "x" / ".tropo-studio" / "note.md.tropo.md"
            meta = golden_meta(pair, uid="a1b2c3d4e5fa", original_styles=None, entry_relpath=None)
            self.assertFalse((studio / "vault").exists(), "FIXTURE DID NOT PLANT: the entry home exists")
            try:
                result = pair.write_pair(studio, sidecar, meta, self.walker._pair_render_helpers())
            except OSError as exc:
                self.fail(f"the entry's home was not created: {exc}")
            self.assertTrue(Path(result.entry_path).is_file(), "the entry's home was not created")
            self.assertTrue(sidecar.is_file())

    def test_each_file_is_classified_from_its_own_source_path(self):
        """SI14: the sidecar from the source as it holds it (relative to itself), the entry from the Studio's."""
        pair = load_pair()
        helpers = self.walker._pair_render_helpers()
        seen = []

        def classify(path, fields, real=helpers.content_class):
            seen.append(str(path))
            return real(path, fields)

        recording = helpers._replace(content_class=classify)
        meta = golden_meta(pair)
        pair.render_sidecar(meta, recording)
        self.assertEqual(seen, [meta["sidecar_source_path"]],
                         "the sidecar was not classified from its own source path (relative to the sidecar)")
        seen.clear()
        pair.render_entry(meta, recording)
        self.assertEqual(seen, [meta["source_path"]], "the entry was not classified from the Studio's source path")

    def _index_only_studio(self, tmp: str) -> Path:
        """A Studio with an index file and no seal: enough for a spy router, which writes nothing."""
        studio = Path(tmp).resolve()
        (studio / "vault").mkdir(parents=True)
        (studio / "vault" / "00-index.jsonl").write_text(
            json.dumps({"uid": "5eed00000001", "state": "active"}) + "\n", encoding="utf-8")
        return studio

    def test_an_entry_the_index_already_has_is_not_routed_again(self):
        """SI5: the sealed writer upserts, so a re-route rewrites the row; the guard keeps a retry off the index."""
        walker = self.walker
        pair = load_pair()
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp).resolve()
            seed_sealed_index(walker, studio)
            uid = "a1b2c3d4e5fb"
            pair, meta, sidecar = self._pair_in(studio, uid)
            routed = []

            def route(row):
                routed.append(row["uid"])
                return walker._route_index_row(studio, row)

            first = pair.write_pair(studio, sidecar, meta, walker._pair_render_helpers(), route_row=route)
            self.assertTrue(first.indexed, "FIXTURE DID NOT PLANT: the first write's row was not written")
            second = pair.write_pair(studio, sidecar, meta, walker._pair_render_helpers(), route_row=route)
            self.assertEqual(routed, [uid], "an entry the index already has was routed a second time")
            self.assertIsNone(second.indexed)
            rows = [r for r in walker.index_surfaces.iter_jsonl(studio / "vault" / "00-index.jsonl")
                    if r.get("uid") == uid]
            self.assertEqual(len(rows), 1, "the index holds more than one row for the entry")

    def test_a_mounted_record_is_never_routed_to_the_index(self):
        """SI6: a mount's records are indexed by the folder-mount tool, as one batch; the walker passes its router
        for every create, so the writer's own guard is what keeps them out."""
        for scenario in GROUPS["mounted"]:
            with self.subTest(path=scenario):
                rows = sorted(role for kind, role in self.runs[scenario] if kind == "index-row")
                self.assertEqual(rows, [], f"a mounted record was routed to the index by the walker on {scenario}")
        pair = load_pair()
        with tempfile.TemporaryDirectory() as tmp:
            studio = self._index_only_studio(tmp)
            pair, meta, sidecar = self._pair_in(studio, "a1b2c3d4e5fc")
            meta = dict(meta, mount_uid=MOUNT_UID, mount_relpath="x/note.md")
            routed = []
            result = pair.write_pair(studio, sidecar, meta, self.walker._pair_render_helpers(),
                                     route_row=lambda row: routed.append(row) or True)
            self.assertEqual(routed, [], "a mounted record was routed to the index by the pair writer")
            self.assertIsNone(result.indexed)

    def test_no_index_yet_means_no_row(self):
        """SI7's behaviour: no index file, no routing (the Studio's first full rebuild derives the row)."""
        pair = load_pair()
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp).resolve()
            pair, meta, sidecar = self._pair_in(studio, "a1b2c3d4e5fd")
            index = studio / "vault" / "00-index.jsonl"
            self.assertFalse(index.exists(), "FIXTURE DID NOT PLANT: there is an index")
            routed = []
            result = pair.write_pair(studio, sidecar, meta, self.walker._pair_render_helpers(),
                                     route_row=lambda row: routed.append(row) or True)
            self.assertEqual(routed, [], "no index yet, and the writer routed a row")
            self.assertIsNone(result.indexed)
            self.assertFalse(index.exists(), "the writer created an index")

    def test_the_index_answer_reaches_the_caller(self):
        """SI12: a refused row (False) is not 'no row due' (None); the caller reports it by name."""
        pair = load_pair()
        for answer in (True, False):
            with self.subTest(answer=answer), tempfile.TemporaryDirectory() as tmp:
                studio = self._index_only_studio(tmp)
                pair, meta, sidecar = self._pair_in(studio, "a1b2c3d4e5fe")
                result = pair.write_pair(studio, sidecar, meta, self.walker._pair_render_helpers(),
                                         route_row=lambda row, answer=answer: answer)
                self.assertIs(result.indexed, answer, "the router's answer did not reach the caller")

    def test_a_failed_style_extraction_is_journalled_on_every_path(self):
        """SW3: broken.docx has no body part, so its style record cannot be extracted; every path says so."""
        for scenario in GROUPS["in-tree"] + GROUPS["mounted"]:
            with self.subTest(path=scenario):
                role = file_role(scenario, "acme-notes/broken.docx")
                rows = [json.loads(r) for r in self.runs[scenario][("journal", "*")]]
                skipped = [r for r in rows if r.get("action") == "style_extraction_skipped"
                           and r.get("target_uid") == "{" + role + "}"]
                self.assertEqual(len(skipped), 1,
                                 f"the failed style extraction of broken.docx is not journalled on {scenario}")
                self.assertEqual(skipped[0]["after"]["failure_reason"], "recognized_docx_but_extraction_returned_none")

    def test_the_tropo_work_hub_is_never_rebuilt_as_a_folder_mirror(self):
        """SW7: a folder whose marker carries the hub's uid still never has the hub's entry rewritten."""
        walker = self.walker
        with tempfile.TemporaryDirectory() as tmp:
            studio = new_studio(Path(tmp).resolve(), walker, sealed=False)
            hub = studio / "vault" / "files" / f"{walker.TROPO_WORK_L0_UID}.md"
            hub_bytes = (f'---\nuid: "{walker.TROPO_WORK_L0_UID}"\ntype: project\nmodified: 2026-01-01\n---\n\n'
                         "# Tropo Work\n\n## Members\n\n(the hub's own)\n").encode("utf-8")
            hub.write_bytes(hub_bytes)
            folder = studio / "04-external-work" / "work"
            folder.mkdir(parents=True)
            walker.write_folder_marker(folder, walker.TROPO_WORK_L0_UID, "work", "04-external-work/work",
                                       parent_member=walker.TROPO_WORK_L0_UID, owner=TOOL_OWNER)
            (folder / "note.md").write_text("hello\n", encoding="utf-8")
            with deterministic(walker), quiet():
                create_sidecar(walker, studio, folder / "note.md")
            self.assertTrue((folder / ".tropo-studio" / "note.md.tropo.md").is_file(),
                            "FIXTURE DID NOT PLANT: the file was not imported")
            self.assertEqual(hub.read_bytes(), hub_bytes,
                             "the Tropo Work hub's entry was rewritten as if it were a folder mirror")

    def test_the_walker_passes_todays_values_in_the_one_dict(self):
        """SW13 (and the rest of today's values): what the walker hands the pair writer, field by field. The title
        falls back to the file name in the renderer, so a wrong title in the dict is invisible in the bytes."""
        walker = self.walker
        real = walker.import_pair.write_pair
        for scenario in ("create-sidecar", "reconcile-apply", "create-sidecar-mounted"):
            seen = []

            def spy(studio_root, sidecar_path, meta, *args, seen=seen, **kwargs):
                seen.append((Path(sidecar_path), dict(meta)))
                return real(studio_root, sidecar_path, meta, *args, **kwargs)

            with self.subTest(path=scenario), tempfile.TemporaryDirectory(prefix="pair-values-") as tmp:
                studio, mount = build_scenario(walker, scenario, Path(tmp) / scenario)
                with mock.patch.object(walker.import_pair, "write_pair", spy), deterministic(walker), quiet():
                    run_scenario(walker, scenario, studio, mount)
                self.assertEqual(len(seen), len(SOURCES))
                for sidecar_path, meta in seen:
                    name = sidecar_path.name[:-len(".tropo.md")]
                    source = sidecar_path.parent.parent / name
                    expected = {
                        "title": name, "owner": EXECUTIVE, "created_by": TOOL_OWNER, "modified_by": TOOL_OWNER,       # AC3: the owner is the executive that ran it
                        "created": FIXED_DATE, "modified": FIXED_DATE, "tags": [], "relations": [],
                        "scope": "external" if mount else "private", "governance": "tier-1-sidecar",
                        "status": "active", "schema_version": 2, "sidecar_source_path": f"../{name}",
                        "source_path": str(source) if mount else source.relative_to(studio).as_posix(),
                        "original_path": str(source) if mount else source.relative_to(studio).as_posix(),
                        "sidecar_ref": str(sidecar_path) if mount else sidecar_path.relative_to(studio).as_posix(),
                        "mount_uid": MOUNT_UID if mount else None,
                        "mount_relpath": source.relative_to(mount).as_posix() if mount else None,
                    }
                    self.assertEqual({key: meta[key] for key in expected}, expected,
                                     f"the walker passed values that are not today's for {name} on {scenario}")

    # -- where the entry lives (the writer's part of AC13) -------------------- #

    def _pair_in(self, studio: Path, uid: str, title: str = "note.md"):
        pair = load_pair()
        (studio / "vault" / "files").mkdir(parents=True, exist_ok=True)
        folder = studio / "04-external-work" / "x"
        (folder / ".tropo-studio").mkdir(parents=True, exist_ok=True)
        meta = golden_meta(pair, uid=uid, title=title, source_filename=title, original_styles=None,
                           sidecar_source_path=f"../{title}", source_path=f"04-external-work/x/{title}",
                           original_path=f"04-external-work/x/{title}",
                           sidecar_ref=f"04-external-work/x/.tropo-studio/{title}.tropo.md", entry_relpath=None)
        return pair, meta, folder / ".tropo-studio" / f"{title}.tropo.md"

    def test_an_existing_entry_under_a_slug_name_is_written_where_it_is(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio = Path(tmp).resolve()
            uid = "a1b2c3d4e5f7"
            pair, meta, sidecar = self._pair_in(studio, uid)
            slugged = studio / "vault" / "files" / f"an-older-title-{uid}.md"
            slugged.write_text(f'---\nuid: "{uid}"\ntype: external-artifact\n---\n\nold\n', encoding="utf-8")
            result = pair.write_pair(studio, sidecar, meta, self.walker._pair_render_helpers())
            self.assertEqual(Path(result.entry_path), slugged,
                             "the entry was not written where its uid already lives")
            self.assertFalse((studio / "vault" / "files" / f"{uid}.md").exists(),
                             "a second file now claims the uid: the entry was not resolved through governed_path")
            self.assertIn("Quarterly brief", slugged.read_text(encoding="utf-8"))
            self.assertIn(f"vault/files/an-older-title-{uid}.md", sidecar.read_text(encoding="utf-8"),
                          "the sidecar names an entry path that is not the entry's")

    def test_a_new_entry_is_named_by_the_readable_filenames_switch(self):
        """v1.106 item 7, slice 4 (task f01566e2bc2a, Argus 4213): a new entry takes `mint_basename` from its source
        file's name without the extension; it kept the bare `<uid>.md` before, and still does with the switch off.
        The sidecar's `Vault projection at` names the file written."""
        for on, expected in ((True, "board-pack-a1b2c3d4e5f8.md"), (False, "a1b2c3d4e5f8.md")):
            with self.subTest(switch=on), tempfile.TemporaryDirectory() as tmp:
                studio = Path(tmp).resolve()
                (studio / ".tropo-studio").mkdir()
                if on:
                    (studio / ".tropo-studio" / "readable-filenames.json").write_text(
                        json.dumps({"enabled": True, "schema_version": 1}), encoding="utf-8")
                uid = "a1b2c3d4e5f8"
                pair, meta, sidecar = self._pair_in(studio, uid, title="Board pack.md")
                result = pair.write_pair(studio, sidecar, meta, self.walker._pair_render_helpers())
                self.assertEqual(Path(result.entry_path), studio / "vault" / "files" / expected)
                self.assertIn(f"Vault projection at `vault/files/{expected}`", sidecar.read_text(encoding="utf-8"))

    # -- a writer a stranger's Studio can run -------------------------------- #

    def test_the_pair_writer_names_no_studio_opens_no_index_for_append_and_holds_the_floor(self):
        source = (TOOLS / "lib" / "import_pair.py").read_text(encoding="utf-8")
        for word in ("mindbridge", "cosmo", "argo", "mike"):
            with self.subTest(word=word):
                self.assertNotIn(word, source.lower(), f"lib/import_pair.py carries {word!r}")
        self.assertNotRegex(source, r"open\([^)\n]*['\"]a", "the pair writer opens a file for append")
        self.assertNotIn("newline=", source, "Path.write_text(newline=) is Python 3.10; the floor is 3.9")
        self.assertIn("from __future__ import annotations", source)
        self.assertNotRegex(source, r"f['\"]vault/files/\{", "the entry path is hard-coded, not resolved")
        self.assertNotIn("token_hex", source,
                         "a random-hex call reads as a raw uid mint to the chokepoint scan (check_mint_id_chokepoint)")


# --------------------------------------------------------------------------- #
# AC5, first sentence                                                          #
# --------------------------------------------------------------------------- #

PATHS = ("create-sidecar", "ingest", "reconcile-apply")


class FailureLeavesNoHalfPairAndResumes(unittest.TestCase):
    """AC5 (this phase: its first sentence). A failure leaves neither a sidecar without its entry nor an entry without
    its sidecar. The pair is staged to temporary files, the sidecar is placed first, and a failure placing the entry
    rolls the sidecar back. A failure after both are placed (the index step, the member line) leaves the pair whole.
    The concurrent apply, the lock and the resumed run arrive with apply (not this phase)."""

    def setUp(self) -> None:
        self.walker = load_walker()
        self._tmp = tempfile.TemporaryDirectory(prefix="pair-atomic-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.uids = UidCounter()

    def pair(self):
        self.assertTrue(hasattr(self.walker, "import_pair"),
                        "the walker has no pair writer to inject a failure into")
        return self.walker.import_pair

    def governed_folder(self, name: str, sealed: bool = False):
        """A Studio whose acme-notes folder is already governed (marker and mirror), and a second, new file in it."""
        studio = new_studio(self.root / name, self.walker, sealed=sealed)
        folder = studio / "04-external-work" / "acme-notes"
        folder.mkdir(parents=True)
        (folder / "first.txt").write_text("first\n", encoding="utf-8")
        with deterministic(self.walker, self.uids), quiet():
            create_sidecar(self.walker, studio, folder / "first.txt")
        (folder / "second.txt").write_text("second\n", encoding="utf-8")
        return studio, folder / "second.txt"

    def run_path(self, path: str, studio: Path, source: Path):
        """One create path over `source`; returns what it raised, or None."""
        try:
            with deterministic(self.walker, self.uids), quiet():
                if path == "create-sidecar":
                    create_sidecar(self.walker, studio, source)
                elif path == "ingest":
                    ingest(self.walker, studio, "04-external-work")
                else:
                    reconcile_apply(self.walker, studio)
        except (Exception, SystemExit) as exc:  # noqa: BLE001 -- the test reads it
            return exc
        return None

    @staticmethod
    def sidecar_of(source: Path) -> Path:
        return source.parent / ".tropo-studio" / f"{source.name}.tropo.md"

    @staticmethod
    def entries_naming(studio: Path, source: Path) -> list:
        return sorted(p.name for p in (studio / "vault" / "files").glob("*.md")
                      if f'source_filename: "{source.name}"' in p.read_text(encoding="utf-8"))

    @staticmethod
    def temporaries(studio: Path) -> list:
        return sorted(str(p.relative_to(studio)) for p in studio.rglob("*") if p.name.endswith(".tmp"))

    def test_a_failure_placing_the_folder_mirror_rolls_the_placed_marker_back(self):
        """The folder record is a pair too (the marker is its authority, the mirror is derived): staged, the marker
        placed first, and a failure placing the mirror rolls the marker back; no staged file is left."""
        pair = folder_writer(self)
        studio, folder = folder_studio(self.root)
        marker = folder / ".tropo-studio" / ".tropo-folder.md"
        real_place = pair._place

        def fail_on_the_mirror(tmp, final):
            if Path(final).parent.name == "files":
                raise OSError(28, "No space left on device")
            return real_place(tmp, final)

        with mock.patch.object(pair, "_place", fail_on_the_mirror):
            with self.assertRaises(OSError):
                pair.write_folder(studio, folder, folder_meta(pair), self.walker._pair_render_helpers(),
                                  members_section=NO_MEMBERS)
        self.assertFalse(marker.exists(), "a folder marker without its mirror: the placed marker was not rolled back")
        self.assertFalse((studio / "vault" / "files" / f"{FOLDER_UID}.md").exists())
        self.assertEqual(self.temporaries(studio), [], "the folder writer left a temporary file behind")

    # -- phase 3: apply stops at the first failure and resumes (AC5) --------- #

    def apply_studio(self) -> ApplyStudio:
        self.assertIsNotNone(load_apply(), "there is no lib/import_apply.py: apply is not built")
        return ApplyStudio(self, self.walker)

    def assert_failed_at(self, code, out, rel: str, done, not_started) -> None:
        self.assertEqual(code, 1, f"apply did not fail with exit 1 at {rel}:\n{out[-2500:]}")
        lines = out.splitlines()
        self.assertTrue(any(line.startswith("  failed") and f" {rel}  uid=" in line for line in lines),
                        f"the summary does not name {rel} as failed:\n{out[-2500:]}")
        for path in done:
            self.assertTrue(any(line.startswith("  created") and f" {path}  uid=" in line for line in lines),
                            f"the summary does not report {path} as done:\n{out[-2500:]}")
        for path in not_started:
            self.assertTrue(any(line.startswith("  not-started") and f" {path}  uid=" in line for line in lines),
                            f"the summary does not report {path} as not started:\n{out[-2500:]}")

    def resume(self, studio: ApplyStudio) -> subprocess.CompletedProcess:
        """The same manifest again, through the real CLI: it completes, every entry has exactly one entries.jsonl line,
        the baseline is written, and no source moved. (What it reports per entry is assert_reported's, checked after
        each test's own claim, so a control trips the claim it names first.)"""
        proc = studio.apply()
        self.assertEqual(proc.returncode, 0, f"the resumed run did not complete:\n{proc.stdout[-2500:]}"
                                             f"{proc.stderr[-1500:]}")
        paths = [line["path"] for line in studio.lines("entries.jsonl")]
        self.assertEqual(sorted(paths), sorted([DEMO, BRIEF, KICKOFF, NOTES]),
                         f"a duplicate or missing per-entry line in entries.jsonl after the resume: {paths}")
        self.assertTrue(studio.receipt("baseline.json").is_file(), "the resumed run did not write the baseline")
        studio.assert_sources_untouched()
        return proc

    def assert_reported(self, proc, finished, created) -> None:
        """The resumed run reports the finished entries unchanged (or, for a record whose receipt line was missing,
        recorded) and creates the rest."""
        lines = proc.stdout.splitlines()
        for rel, outcome in finished.items():
            self.assertTrue(any(line.startswith(f"  {outcome}") and f" {rel}  uid=" in line for line in lines),
                            f"the resumed run does not report {rel} as {outcome}:\n{proc.stdout[-2500:]}")
        for rel in created:
            self.assertTrue(any(line.startswith("  created") and f" {rel}  uid=" in line for line in lines),
                            f"the resumed run did not create {rel}:\n{proc.stdout[-2500:]}")

    def test_apply_stops_at_a_failure_before_the_sidecar_and_the_rerun_completes_the_rest(self):
        studio = self.apply_studio()
        pair = load_pair()
        real_place = pair._place

        def fail_on_the_kickoff_sidecar(tmp, final):
            if Path(final).name == "kickoff.eml.tropo.md":
                raise OSError(28, "No space left on device")
            return real_place(tmp, final)

        with mock.patch.object(pair, "_place", fail_on_the_kickoff_sidecar):
            code, out, _err = studio.apply_here()
        self.assert_failed_at(code, out, KICKOFF, done=[DEMO, BRIEF], not_started=[NOTES])
        self.assertFalse(studio.sidecar(KICKOFF).exists(), "a sidecar was left for the failed entry")
        self.assertEqual(self.temporaries(studio.root), [], "the failed apply left a temporary file behind")
        self.assertEqual(sorted(line["path"] for line in studio.lines("entries.jsonl")), sorted([DEMO, BRIEF]),
                         "the entries finished before the failure have no line of their own in entries.jsonl")
        self.assertFalse(studio.receipt("baseline.json").exists(), "a baseline was written for a run not complete")
        attempts = studio.lines("attempts.jsonl")
        self.assertEqual([attempt["outcome"] for attempt in attempts], ["failed"],
                         "the failed apply is not recorded in attempts.jsonl")
        planned = {item["path"]: item["uid"] for item in attempts[0]["entries"]}
        studio.assert_sources_untouched()
        proc = self.resume(studio)
        self.assert_reported(proc, finished={DEMO: "unchanged", BRIEF: "unchanged"}, created=[KICKOFF, NOTES])
        self.assertEqual(studio.uid(KICKOFF), planned[KICKOFF],
                         "the resumed run did not give the entry the uid the failed attempt planned for it")

    def test_a_failure_after_the_sidecar_is_placed_rolls_it_back_and_the_rerun_completes(self):
        studio = self.apply_studio()
        pair = load_pair()
        real_place = pair._place
        placed = []

        def fail_on_the_kickoff_entry(tmp, final):
            if placed and placed[-1] == "kickoff.eml.tropo.md" and Path(final).parent.name == "files":
                raise OSError(28, "No space left on device")
            real_place(tmp, final)
            placed.append(Path(final).name)

        with mock.patch.object(pair, "_place", fail_on_the_kickoff_entry):
            code, out, _err = studio.apply_here()
        self.assert_failed_at(code, out, KICKOFF, done=[DEMO, BRIEF], not_started=[NOTES])
        self.assertFalse(studio.sidecar(KICKOFF).exists(),
                         "a half pair: the kickoff sidecar was placed and its entry was not, and it was not rolled back")
        self.assertEqual(self.temporaries(studio.root), [])
        proc = self.resume(studio)
        self.assert_reported(proc, finished={DEMO: "unchanged", BRIEF: "unchanged"}, created=[KICKOFF, NOTES])

    def test_a_failure_in_the_index_step_leaves_the_pair_whole_and_the_rerun_finishes_it(self):
        studio = self.apply_studio()
        apply = load_apply()
        real_refresh = apply.refresh_index

        def refuse_the_kickoff_row(studio_root, uid, indexer):
            if uid == studio.uid(KICKOFF):
                raise apply.IndexRefused(f"tropo-rebuild-index.py --only {uid} refused (exit 1): planted")
            return real_refresh(studio_root, uid, indexer)

        with mock.patch.object(apply, "refresh_index", refuse_the_kickoff_row):
            code, out, _err = studio.apply_here()
        self.assert_failed_at(code, out, KICKOFF, done=[DEMO, BRIEF], not_started=[NOTES])
        uid = studio.uid(KICKOFF)
        self.assertIn(f"--only {uid} refused", out, "the refused index row is not named in the apply summary")
        self.assertTrue(studio.sidecar(KICKOFF).is_file() and studio.entry(KICKOFF).is_file(),
                        "a failure after both files were placed did not leave the pair whole")
        committed = {item["path"]: item for item in studio.lines("attempts.jsonl")[0]["entries"]}
        self.assertTrue(committed[KICKOFF]["committed"], "the attempt does not record the committed pair")
        self.assertEqual(committed[KICKOFF]["uid"], uid)
        sidecar_before = (studio.sidecar(KICKOFF).read_bytes(), studio.sidecar(KICKOFF).stat().st_mtime_ns)
        proc = self.resume(studio)
        self.assertEqual((studio.sidecar(KICKOFF).read_bytes(), studio.sidecar(KICKOFF).stat().st_mtime_ns),
                         sidecar_before, "the resumed run rewrote a pair that already carried its metadata")
        self.assert_reported(proc, finished={DEMO: "unchanged", BRIEF: "unchanged", KICKOFF: "recorded"},
                             created=[NOTES])
        self.assertIn(uid, index_rows(studio.root), "the resumed run did not index the finished pair")
        rows = [row.get("action") for row in journal_rows(studio.root) if row.get("target_uid") == uid]
        self.assertEqual(rows, ["import_batch_create"], f"the finished pair has the journal rows {rows}, not one create")

    def test_a_failure_after_a_committed_pair_and_before_its_receipt_line_resumes_through_the_real_apply(self):
        """Metis G151's condition: a failure injected after the pair is committed (written, indexed, journalled) and
        before its entries.jsonl line is appended. The attempt records the committed uid; the resumed run (the real
        CLI) recognises the record from it, finishes it without rewriting it, adds its one line, keeps the history
        (attempts.jsonl only grows) and writes the baseline once; an exact repeat after that writes no byte."""
        studio = self.apply_studio()
        apply = load_apply()
        real_append = apply.append_line

        def fail_before_the_kickoff_line(path, record):
            if Path(path).name == "entries.jsonl" and record.get("path") == KICKOFF:
                raise OSError(5, "Input/output error")
            return real_append(path, record)

        with mock.patch.object(apply, "append_line", fail_before_the_kickoff_line):
            code, out, _err = studio.apply_here()
        self.assert_failed_at(code, out, KICKOFF, done=[DEMO, BRIEF], not_started=[NOTES])
        uid = studio.uid(KICKOFF)
        self.assertIn(uid, index_rows(studio.root), "the injected failure was not after the pair was indexed")
        self.assertNotIn(KICKOFF, [line["path"] for line in studio.lines("entries.jsonl")])
        first_attempt = studio.receipt("attempts.jsonl").read_bytes()
        def pair_state():
            return tuple((path.read_bytes(), path.stat().st_mtime_ns)
                         for path in (studio.sidecar(KICKOFF), studio.entry(KICKOFF)))

        pair_before = pair_state()
        proc = self.resume(studio)
        self.assertEqual(pair_state(), pair_before, "the resumed run rewrote the committed pair")
        self.assertTrue(studio.receipt("attempts.jsonl").read_bytes().startswith(first_attempt),
                        "the resumed run did not keep the failed attempt's line: the history was rewritten")
        self.assertEqual(len(studio.lines("attempts.jsonl")), 2)
        rows = [row.get("action") for row in journal_rows(studio.root) if row.get("target_uid") == uid]
        self.assertEqual(rows, ["import_batch_create"],
                         f"the committed pair has the journal rows {rows} after the resume, not one create")
        self.assert_reported(proc, finished={DEMO: "unchanged", BRIEF: "unchanged", KICKOFF: "recorded"},
                             created=[NOTES])
        baseline = studio.receipt("baseline.json").read_bytes()
        before = tree_bytes(studio.root)
        repeat = studio.apply()
        self.assertEqual(repeat.returncode, 0, repeat.stdout[-1500:])
        self.assertEqual(tree_bytes(studio.root), before, "an exact repeat after the resume wrote a byte: "
                         + "; ".join(tree_difference(before, tree_bytes(studio.root))[:6]))
        self.assertEqual(studio.receipt("baseline.json").read_bytes(), baseline)

    def test_an_amendment_that_fails_and_resumes_keeps_the_baseline_and_the_history(self):
        """Metis G151: resume preserves the original baseline and history and adds no duplicate per-entry line. A
        completed run, then two descriptions edited under the same run id; the amendment apply fails in the second
        entry's index step and is resumed. baseline.json and entries.jsonl never change; attempts.jsonl and
        amendments.jsonl only grow; each edited entry has one refresh row in the journal."""
        studio = self.apply_studio()
        self.assertEqual(studio.apply().returncode, 0)
        baseline = studio.receipt("baseline.json").read_bytes()
        entries = studio.receipt("entries.jsonl").read_bytes()
        data = studio.manifest()
        data["files"][0]["description"] = "Quarterly brief, revised"
        data["files"][1]["description"] = "Kickoff email, first reply"
        apply = load_apply()
        real_refresh = apply.refresh_index
        uid = studio.uid(KICKOFF)

        def refuse_the_kickoff_row(studio_root, refreshed, indexer):
            if refreshed == uid:
                raise apply.IndexRefused(f"tropo-rebuild-index.py --only {uid} refused (exit 1): planted")
            return real_refresh(studio_root, refreshed, indexer)

        with mock.patch.object(apply, "refresh_index", refuse_the_kickoff_row):
            code, out, _err = studio.apply_here(data)
        self.assertEqual(code, 1, out[-2000:])
        history = studio.receipt("attempts.jsonl").read_bytes()
        amended = studio.receipt("amendments.jsonl").read_bytes()
        proc = studio.apply(data)
        self.assertEqual(proc.returncode, 0, f"the resumed amendment did not complete:\n{proc.stdout[-2000:]}")
        self.assertEqual(studio.receipt("baseline.json").read_bytes(), baseline,
                         "a resume rewrote baseline.json, the run's original evidence")
        self.assertEqual(studio.receipt("entries.jsonl").read_bytes(), entries,
                         "a resume added or rewrote per-entry lines in entries.jsonl")
        self.assertTrue(studio.receipt("attempts.jsonl").read_bytes().startswith(history),
                        "the resume rewrote the attempts history")
        self.assertTrue(studio.receipt("amendments.jsonl").read_bytes().startswith(amended),
                        "the resume rewrote the amendments history")
        amendments = [item["path"] for line in studio.lines("amendments.jsonl") for item in line["entries"]]
        self.assertEqual(sorted(amendments), sorted([BRIEF, KICKOFF]),
                         f"each accepted edit is not recorded exactly once: {amendments}")
        for rel in (BRIEF, KICKOFF):
            target = studio.uid(rel)
            rows = [row.get("action") for row in journal_rows(studio.root) if row.get("target_uid") == target]
            self.assertEqual(rows, ["import_batch_create", "import_batch_refresh"], f"{rel}: {rows}")
        self.assertEqual(front_of(studio.sidecar(KICKOFF))["description"], "Kickoff email, first reply")

    def test_a_kill_between_a_committed_pair_and_its_receipt_line_resumes_as_a_current_record(self):
        """Phase 3's documented limit (Talos T110's ruling 6), closed: a SIGKILL after a pair is committed and indexed
        and before its entries.jsonl line writes no attempt. Phase 6 recognised the record by AC14's classification
        (current); phase 7's write-ahead intent line (Talos T110's phase-7 Part 0) now recognises it as the run's own
        record, so it is finished, not adopted: no byte of its pair written, one entries.jsonl line with no legacy
        record, no second journal row. (The test's name is kept for the anchors that name it.)"""
        studio = self.apply_studio()
        driver = studio.tmp / "kill_driver.py"
        driver.write_text(KILL_DRIVER, encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="kill-telemetry-") as telemetry:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            env.update({"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"})
            killed = subprocess.run(
                [sys.executable, "-B", str(driver), str(TOOLS), KICKOFF, "apply", "--studio-root", str(studio.root),
                 str(studio.write(studio.manifest())), "--executive", APPLY_EXECUTIVE, "--confirm-public"],
                capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(killed.returncode, -9, f"the driver was not killed: {killed.stdout[-800:]}{killed.stderr[-800:]}")
        uid = studio.uid(KICKOFF)
        self.assertIsNotNone(uid, "the kill came before the pair was committed")
        self.assertIn(uid, index_rows(studio.root), "the kill came before the record was indexed")
        self.assertFalse(studio.receipt("attempts.jsonl").exists(), "a SIGKILL wrote an attempt line")
        lock = studio.root / ".tropo-studio" / "reconciler" / ".lock"
        self.assertTrue(lock.is_file(), "the killed apply left no lock")
        old = lock.stat().st_mtime - 2 * self.walker.LOCK_STALE_SECONDS
        os.utime(lock, (old, old))  # the walker's own stale rule overrides it, as it would an hour later
        pair = (studio.sidecar(KICKOFF).read_bytes(), studio.entry(KICKOFF).read_bytes())
        proc = studio.apply()
        self.assertEqual(proc.returncode, 0, f"the apply after a kill did not complete:\n{proc.stdout[-2500:]}")
        self.assertIn(f"  recorded    file   {KICKOFF}  uid={uid}", proc.stdout,
                      "the resumed apply did not report the record recorded")
        self.assertEqual((studio.sidecar(KICKOFF).read_bytes(), studio.entry(KICKOFF).read_bytes()), pair,
                         "the resumed apply rewrote the record it found current")
        paths = [line["path"] for line in studio.lines("entries.jsonl")]
        self.assertEqual(sorted(paths), sorted({BRIEF, KICKOFF, NOTES, DEMO}),
                         f"the resumed apply did not leave one entries.jsonl line per entry: {paths}")
        rows = [row.get("action") for row in journal_rows(studio.root) if row.get("target_uid") == uid]
        self.assertEqual(rows, ["import_batch_create"], f"the resumed apply added a journal row: {rows}")
        line = next(line for line in studio.lines("entries.jsonl") if line["path"] == KICKOFF)
        self.assertNotIn("legacy", line, "the run's own record, known from its intent line, was recorded as a legacy "
                                         "identity")

    def test_a_sidecar_whose_uid_the_receipt_does_not_record_is_refused(self):
        """Only the uid the receipt records for that path makes a record the run's own. A sidecar planted with another
        uid, registered nowhere here, is foreign (AC14); the entry names `legacy: preserve`, and preserve on a foreign
        identity is refused with the instruction to use replace, naming the uid (phase 6: it was the interim refusal)."""
        studio = self.apply_studio()
        pair = load_pair()
        real_place = pair._place

        def fail_on_the_kickoff_sidecar(tmp, final):
            if Path(final).name == "kickoff.eml.tropo.md":
                raise OSError(28, "No space left on device")
            return real_place(tmp, final)

        with mock.patch.object(pair, "_place", fail_on_the_kickoff_sidecar):
            studio.apply_here()
        planned = {item["path"]: item["uid"] for item in studio.lines("attempts.jsonl")[0]["entries"]}
        foreign = "0badc0ffee00" if planned[KICKOFF] != "0badc0ffee00" else "0badc0ffee01"
        with quiet():
            self.walker.write_sidecar(studio.sidecar(KICKOFF), foreign, "kickoff.eml", "../kickoff.eml", KICKOFF, 24,
                                      FIXED_ISO, "ab" * 32, "sha256", "f6e5d4c3b2a1", owner=TOOL_OWNER)
        before = tree_bytes(studio.root)
        proc = studio.apply()
        self.assertEqual(tree_bytes(studio.root), before, "a sidecar the receipt does not record was taken as the run's "
                                                          "own: apply wrote to the Studio")
        self.assertEqual(proc.returncode, 1, f"a sidecar the receipt does not record was taken as the run's own:\n"
                                             f"{proc.stdout[-2000:]}")
        refusals = [line for line in proc.stdout.splitlines()
                    if line.startswith(f"REFUSED: files[1] ({KICKOFF}) key legacy: legacy-preserve-foreign:")]
        self.assertTrue(refusals, f"the foreign sidecar was not refused as preserve-on-foreign:\n{proc.stdout[-2000:]}")
        self.assertIn(foreign, refusals[0])
        self.assertIn("legacy: replace", refusals[0])

    def test_a_second_apply_while_the_first_holds_the_lock_refuses_and_writes_nothing(self):
        """AC5's concurrent case: while one apply holds the walker's reconciler lock (here, between taking it and its
        first write), a second apply of the same manifest, the real CLI, refuses lock-held and writes nothing; the
        first then completes alone, so nothing is interleaved."""
        studio = self.apply_studio()
        pair = load_pair()
        real_write_folder = pair.write_folder
        second = {}

        def the_second_apply_arrives(*args, **kwargs):
            if not second:
                before = tree_bytes(studio.root)
                second["proc"] = studio.apply()
                second["wrote"] = tree_difference(before, tree_bytes(studio.root))
            return real_write_folder(*args, **kwargs)

        with mock.patch.object(pair, "write_folder", the_second_apply_arrives):
            code, out, _err = studio.apply_here()
        self.assertIn("proc", second, "the first apply never reached its first write")
        self.assertEqual(second["proc"].returncode, 1,
                         "the second apply did not refuse while the first held the lock: "
                         f"exit {second['proc'].returncode}\n{second['proc'].stdout[-1500:]}")
        self.assertIn("REFUSED: run key lock: lock-held:", second["proc"].stdout)
        self.assertEqual(second["wrote"], [], f"the second apply wrote while the first held the lock: "
                                              f"{second['wrote'][:6]}")
        self.assertEqual(code, 0, f"the first apply did not complete:\n{out[-2000:]}")
        sidecars = sorted(p.relative_to(studio.root).as_posix() for p in studio.root.rglob("*.tropo.md"))
        self.assertEqual(len(sidecars), 4, f"interleaved writes: {sidecars}")
        self.assertEqual(sorted(line["path"] for line in studio.lines("entries.jsonl")),
                         sorted([DEMO, BRIEF, KICKOFF, NOTES]))

    def test_an_entry_added_after_the_baseline_and_left_unrecorded_is_finished_not_skipped(self):
        """MX3 (Talos T110's mutant; not equivalent): the run is complete, its baseline written; a file added to the
        manifest later fails after its pair is committed (its index step refuses). It is then the run's own record
        with no entries.jsonl line and the action `unchanged`, so the next apply must finish it, never report the run
        as having nothing to do."""
        studio = self.apply_studio()
        self.assertEqual(studio.apply().returncode, 0)
        added = f"{DEMO}/extra.txt"
        (studio.root / added).write_bytes(b"extra\n")
        data = studio.manifest()
        data["files"].append({"source": added, "description": "Added after the run was complete"})
        apply = load_apply()
        real_refresh = apply.refresh_index

        def refuse_the_added_row(studio_root, uid, indexer):
            if uid == studio.uid(added):
                raise apply.IndexRefused(f"tropo-rebuild-index.py --only {uid} refused (exit 1): planted")
            return real_refresh(studio_root, uid, indexer)

        with mock.patch.object(apply, "refresh_index", refuse_the_added_row):
            code, out, _err = studio.apply_here(data)
        self.assertEqual(code, 1, out[-1500:])
        uid = studio.uid(added)
        self.assertNotIn(uid, index_rows(studio.root))
        proc = studio.apply(data)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertNotIn("nothing was written", proc.stdout,
                         "a resumed run with an unrecorded entry counted as nothing to do")
        self.assertIn(added, [line["path"] for line in studio.lines("entries.jsonl")],
                      "the added entry was never finished: it has no entries.jsonl line")
        self.assertIn(uid, index_rows(studio.root), "the added entry was never indexed")

    def test_a_refresh_refuses_while_the_lock_is_held_and_writes_nothing(self):
        """MF6 (Talos T110's mutant): refresh takes the walker's reconciler lock too; while another process holds it,
        a refresh that would write refuses lock-held, naming the lock, and writes nothing."""
        studio = self.apply_studio()
        self.assertEqual(studio.apply().returncode, 0)
        (studio.root / NOTES).write_bytes(b"notes\r\n")
        lock = studio.root / ".tropo-studio" / "reconciler" / ".lock"
        lock.write_text("locked by pid 1 at 2026-10-07T00:00:00+00:00\n", encoding="utf-8")
        before = tree_bytes(studio.root)
        proc = studio.refresh(uid=studio.uid(NOTES))
        self.assertEqual(tree_bytes(studio.root), before, "a refresh wrote while the lock was held: "
                         + "; ".join(tree_difference(before, tree_bytes(studio.root))[:6]))
        self.assertEqual(proc.returncode, 1, proc.stdout[-1500:])
        self.assertIn(f"REFUSED: run key lock: lock-held: Lock held at {lock}", proc.stdout)

    def test_a_held_lock_refuses_naming_it_and_a_stale_one_is_overridden(self):
        studio = self.apply_studio()
        lock = studio.root / ".tropo-studio" / "reconciler" / ".lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("locked by pid 1 at 2026-10-07T00:00:00+00:00\n", encoding="utf-8")
        before = tree_bytes(studio.root)
        proc = studio.apply()
        self.assertEqual(tree_bytes(studio.root), before, "an apply refused by a held lock wrote to the Studio")
        self.assertEqual(proc.returncode, 1)
        self.assertIn(f"REFUSED: run key lock: lock-held: Lock held at {lock}", proc.stdout)
        stale = lock.stat().st_mtime - 3601
        os.utime(lock, (stale, stale))
        proc = studio.apply()
        self.assertEqual(proc.returncode, 0, f"a stale lock (older than the walker's LOCK_STALE_SECONDS) was not "
                                             f"overridden:\n{proc.stdout[-1500:]}{proc.stderr[-800:]}")
        self.assertFalse(lock.exists(), "apply left the lock behind")

    def test_an_unwritable_entry_home_leaves_no_half_pair_on_any_create_path(self):
        for path in PATHS:
            with self.subTest(path=path):
                studio, source = self.governed_folder(path)
                files = studio / "vault" / "files"
                os.chmod(files, 0o555)
                self.addCleanup(os.chmod, files, 0o755)
                try:
                    self.run_path(path, studio, source)
                finally:
                    os.chmod(files, 0o755)
                self.assertFalse(self.sidecar_of(source).exists(),
                                 f"{path}: a half pair, a sidecar without its entry, after the entry's home refused "
                                 "the write")
                self.assertEqual(self.entries_naming(studio, source), [])
                self.assertEqual(self.temporaries(studio), [], f"{path} left a temporary file behind")

    def test_a_failure_placing_the_entry_rolls_the_placed_sidecar_back(self):
        pair = self.pair()
        for path in PATHS:
            with self.subTest(path=path):
                studio, source = self.governed_folder(path)
                real_place = pair._place
                placed = []

                def place(tmp, final, real_place=real_place, placed=placed):
                    if Path(final).parent.name == "files":
                        raise OSError("injected: the entry could not be placed")
                    real_place(tmp, final)
                    placed.append(Path(final).name)

                with mock.patch.object(pair, "_place", place):
                    raised = self.run_path(path, studio, source)
                self.assertEqual(placed, [self.sidecar_of(source).name], "the fixture did not place the sidecar first")
                self.assertFalse(self.sidecar_of(source).exists(),
                                 f"{path}: a sidecar without its entry: the placed sidecar was not rolled back")
                self.assertEqual(self.entries_naming(studio, source), [])
                self.assertEqual(self.temporaries(studio), [], f"{path} left a temporary file behind")
                if path == "create-sidecar":
                    self.assertIsInstance(raised, OSError, "the failure did not reach the caller")

    def test_the_sidecar_is_placed_before_the_entry(self):
        pair = self.pair()
        studio, source = self.governed_folder("order")
        order = []
        real_place = pair._place

        def place(tmp, final):
            order.append("sidecar" if str(final).endswith(".tropo.md") else "entry")
            real_place(tmp, final)

        with mock.patch.object(pair, "_place", place):
            self.assertIsNone(self.run_path("create-sidecar", studio, source))
        self.assertEqual(order, ["sidecar", "entry"],
                         "the entry was placed before its sidecar: a crash between them leaves an entry whose "
                         "authority is missing")

    def test_a_rollback_that_cannot_finish_is_reported_naming_the_half_pair(self):
        pair = self.pair()
        studio, source = self.governed_folder("rollback")

        def place(tmp, final, real=pair._place):
            if Path(final).parent.name == "files":
                raise OSError("injected: the entry could not be placed")
            real(tmp, final)

        def remove(path):
            raise OSError("injected: the sidecar could not be removed")

        with mock.patch.object(pair, "_place", place), mock.patch.object(pair, "_remove", remove):
            raised = self.run_path("create-sidecar", studio, source)
        self.assertIsInstance(raised, pair.PairWriteError)
        self.assertIn(str(self.sidecar_of(source)), str(raised), "the report does not name the half pair")
        self.assertIn("injected: the entry could not be placed", str(raised))

    def test_a_rolled_back_sidecar_gets_its_prior_bytes_back(self):
        pair = self.pair()
        studio = self.root / "prior"
        sidecar = studio / "04-external-work" / "x" / ".tropo-studio" / "note.md.tropo.md"
        sidecar.parent.mkdir(parents=True)
        (studio / "vault" / "files").mkdir(parents=True)
        prior = b"---\nuid: \"a1b2c3d4e5f9\"\n---\n\nthe sidecar as it was\n"
        sidecar.write_bytes(prior)
        meta = golden_meta(pair, uid="a1b2c3d4e5f9", original_styles=None, entry_relpath=None)

        def place(tmp, final, real=pair._place):
            if Path(final).parent.name == "files":
                raise OSError("injected")
            real(tmp, final)

        with mock.patch.object(pair, "_place", place), self.assertRaises(OSError):
            pair.write_pair(studio, sidecar, meta, self.walker._pair_render_helpers())
        self.assertTrue(sidecar.exists(), "the rolled-back sidecar is gone: its prior bytes were not put back")
        self.assertEqual(sidecar.read_bytes(), prior, "the rolled-back sidecar does not hold its prior bytes")
        self.assertEqual(self.temporaries(studio), [])

    def test_a_failure_placing_the_sidecar_leaves_no_staged_file(self):
        """SI2: nothing is placed, and both staged files are discarded."""
        pair = self.pair()
        for path in PATHS:
            with self.subTest(path=path):
                studio, source = self.governed_folder(f"sidecar-{path}")

                def place(tmp, final):
                    raise OSError("injected: the sidecar could not be placed")

                with mock.patch.object(pair, "_place", place):
                    self.run_path(path, studio, source)
                self.assertFalse(self.sidecar_of(source).exists())
                self.assertEqual(self.entries_naming(studio, source), [])
                self.assertEqual(self.temporaries(studio), [],
                                 f"{path} left a staged file behind after the sidecar could not be placed")

    def test_a_failure_after_the_entry_leaves_the_pair_whole(self):
        studio, source = self.governed_folder("after-entry")
        with mock.patch.object(self.walker, "rebuild_folder_mirror", side_effect=OSError("injected: member line")):
            raised = self.run_path("create-sidecar", studio, source)
        self.assertIsInstance(raised, OSError)
        self.assertTrue(self.sidecar_of(source).exists(), "the sidecar of a placed pair was removed")
        self.assertEqual(len(self.entries_naming(studio, source)), 1, "the entry of a placed pair was removed")

    def test_a_refused_index_row_leaves_the_pair_whole_and_is_reported_by_name(self):
        for path in ("create-sidecar", "reconcile-apply"):
            with self.subTest(path=path):
                studio, source = self.governed_folder(path, sealed=True)
                current = studio / "vault" / "00-index.jsonl"
                with current.open("a", encoding="utf-8") as handle:  # a raw append: the seal no longer matches
                    handle.write(json.dumps({"uid": "5eed000000aa", "type": "document"}) + "\n")
                before = len(self.walker._INDEX_ROW_REFUSALS)
                self.assertIsNone(self.run_path(path, studio, source))
                self.assertTrue(self.sidecar_of(source).exists())
                self.assertEqual(len(self.entries_naming(studio, source)), 1)
                refused = [r for r in self.walker._INDEX_ROW_REFUSALS[before:] if r.title == source.name]
                self.assertEqual(len(refused), 1, f"{path}: the refused index row of {source.name} was not reported")
                self.assertEqual(refused[0].type, "external-artifact")

    def test_the_pair_keeps_the_ordinary_file_mode(self):
        studio, source = self.governed_folder("mode")
        self.assertIsNone(self.run_path("create-sidecar", studio, source))
        sidecar = self.sidecar_of(source)
        entry = studio / "vault" / "files" / self.entries_naming(studio, source)[0]
        for written in (sidecar, entry):
            reference = written.parent / "reference.txt"
            reference.write_text("x", encoding="utf-8")
            with self.subTest(file=written.name):
                self.assertEqual(oct(written.stat().st_mode & 0o777), oct(reference.stat().st_mode & 0o777),
                                 "the pair is not written with the mode an ordinary write gives")
            reference.unlink()


# --------------------------------------------------------------------------- #
# AC1 and the plan side of AC3 (phase 2)                                       #
# --------------------------------------------------------------------------- #

BATCH_TOOL = TOOLS / "tropo-import-batch.py"
_GIT_AT_START = None


def _git_status() -> str:
    return subprocess.run(["git", "status", "--porcelain"], cwd=str(REPO), capture_output=True, text=True).stdout


def setUpModule():
    global _GIT_AT_START
    _GIT_AT_START = _git_status()


def tearDownModule():
    after = _git_status()
    if _GIT_AT_START is not None and after != _GIT_AT_START:
        raise AssertionError("this suite changed the checkout's git state (a write outside the fixtures):\n"
                             f"before:\n{_GIT_AT_START}\nafter:\n{after}")


def tree_bytes(root: Path) -> dict:
    """The byte snapshot of a Studio: every file by the sha256 of its bytes, its size, mode and mtime; every folder by
    its mode and mtime (an entry made and removed again still moves it); every link by its target. Built once; every
    plan test compares it before and after."""
    found = {}
    for path in sorted(Path(root).rglob("*")):
        rel = path.relative_to(root).as_posix()
        status = path.lstat()
        stamp = f"mode {oct(status.st_mode & 0o7777)} mtime {status.st_mtime_ns}"
        if path.is_symlink():
            found[rel] = f"link {os.readlink(path)} {stamp}"
        elif path.is_dir():
            found[rel] = f"dir {stamp}"
        else:
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                digest = "unreadable"
            found[rel] = f"file {digest} {status.st_size} {stamp}"
    return found


def tree_difference(before: dict, after: dict) -> list:
    return sorted(f"{key}: {before.get(key)} -> {after.get(key)}" for key in set(before) | set(after)
                  if before.get(key) != after.get(key))


def run_batch(args, cwd: Path) -> subprocess.CompletedProcess:
    """The batch tool as a program, PYTHONPATH unset, its telemetry redirected out of this checkout (as the telemetry
    suite runs a wrapped tool)."""
    with tempfile.TemporaryDirectory(prefix="batch-telemetry-") as telemetry:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env.update({"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"})
        return subprocess.run([sys.executable, "-B", str(BATCH_TOOL), *args], cwd=str(cwd), env=env,
                              capture_output=True, text=True, timeout=300)


def plan_line(action: str, kind: str, rel: str, owner: str, owner_from: str, scope: str, scope_from: str) -> str:
    return f"  {action} {kind:<6} {rel}  owner={owner} ({owner_from})  scope={scope} ({scope_from})"


# --------------------------------------------------------------------------- #
# Phase 3, part 2: apply. Fixtures built by the real writers and the real      #
# index: a genesis Studio made by tropo-rebuild-index.py (L1's pattern), one    #
# record imported by the walker's create-sidecar, and the batch's sources.      #
# --------------------------------------------------------------------------- #

INDEXER = TOOLS / "tropo-rebuild-index.py"
APPLY_EXECUTIVE = "talos"
RECEIPTS = ".tropo-studio/import-runs"
STUDIO_IDENTITY = ("---\nstudio_id: aaaa0000\nmint_prefix: aaaa\ncreated: '2026-07-26'\nminted_by: fixture\n"
                   "hq_registered: false\nschema_version: 1\nentity_name: fixture-studio\n---\n")
BRIEF = "projects/acme-demo/brief.docx"
KICKOFF = "projects/acme-demo/emails/kickoff.eml"
NOTES = "projects/acme-demo/notes.txt"
DEMO = "projects/acme-demo"
EMAILS = "projects/acme-demo/emails"


@contextlib.contextmanager
def telemetry_redirected():
    """The tools apply runs (the indexer is a wrapped tool) log their calls outside this checkout, as run_batch's do."""
    with tempfile.TemporaryDirectory(prefix="apply-telemetry-") as telemetry, \
            mock.patch.dict(os.environ, {"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"}):
        os.environ.pop("PYTHONPATH", None)
        yield


def run_indexer(studio: Path, *args) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory(prefix="indexer-telemetry-") as telemetry:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env.update({"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"})
        return subprocess.run([sys.executable, "-B", str(INDEXER), *args, "--vault-path", str(studio)],
                              capture_output=True, text=True, env=env, timeout=300)


def genesis_studio(path: Path) -> Path:
    """A Studio whose index the real indexer built and sealed at its first full rebuild."""
    root = Path(path).resolve()
    (root / ".tropo").mkdir(parents=True)
    (root / ".tropo" / "studio-identity.md").write_text(STUDIO_IDENTITY, encoding="utf-8")
    (root / "vault" / "files").mkdir(parents=True)
    (root / "vault" / "capsules").mkdir()
    proc = run_indexer(root, "--apply", "--skip-rehydrate")
    if proc.returncode != 0:
        raise AssertionError(f"the genesis index build failed: {proc.stdout[-800:]}{proc.stderr[-800:]}")
    return root


def load_batch():
    """The batch tool, loaded by path once (its main is the real apply path, run in this process so a failure can be
    injected at a seam of lib/import_apply.py or lib/import_pair.py)."""
    key = ("batch", str(TOOLS))
    if key not in _LOADED:
        load_walker()
        spec = importlib.util.spec_from_file_location("tropo_import_batch_f0150d693472", str(BATCH_TOOL))
        module = importlib.util.module_from_spec(spec)
        sys.modules["tropo_import_batch_f0150d693472"] = module
        spec.loader.exec_module(module)
        _LOADED[key] = module
    return _LOADED[key]


def load_apply():
    """lib/import_apply.py (asserted present by the caller: a missing module is a red by assertion)."""
    load_walker()
    try:
        return importlib.import_module("lib.import_apply")
    except ImportError:
        return None


#: Runs the real apply (the batch tool's main) and SIGKILLs itself just before the entries.jsonl line of one source:
#: argv is <tools> <source> <apply arguments...>.
KILL_DRIVER = '''import importlib.util, os, signal, sys
tools, target = sys.argv[1], sys.argv[2]
sys.path.insert(0, tools)
spec = importlib.util.spec_from_file_location("tropo_import_batch_killed", tools + "/tropo-import-batch.py")
batch = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = batch
spec.loader.exec_module(batch)
from lib import import_apply
real = import_apply.append_line
def append_or_die(path, record):
    if path.name == "entries.jsonl" and record.get("path") == target:
        os.kill(os.getpid(), signal.SIGKILL)
    return real(path, record)
import_apply.append_line = append_or_die
sys.exit(batch.main(sys.argv[3:]))
'''


def json_lines(path: Path) -> list:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def front_of(path: Path) -> dict:
    """A governed file's frontmatter, read with a real YAML parser (the spec's parser rule)."""
    import yaml
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---\n")[1]) or {}


def index_rows(studio: Path) -> dict:
    return {row["uid"]: row for row in json_lines(studio / "vault" / "00-index.jsonl")}


def journal_rows(studio: Path) -> list:
    return json_lines(studio / ".tropo-studio" / "reconciler" / "journal.jsonl")


def files_only(snapshot: dict) -> dict:
    return {rel: value for rel, value in snapshot.items() if not value.startswith("dir ")}


class ApplyStudio:
    """One fixture Studio for apply: the genesis index, a record the walker imported (the relations' and the folder
    parent's target), and the batch's three sources in projects/acme-demo (one in a dated-style subfolder the manifest
    names no entry for)."""

    def __init__(self, case: unittest.TestCase, walker) -> None:
        tmp = tempfile.mkdtemp(prefix="apply-")
        case.addCleanup(shutil.rmtree, tmp, True)
        self.case = case
        self.walker = walker
        self.tmp = Path(tmp).resolve()
        self.root = genesis_studio(self.tmp / "studio")
        demo = self.root / DEMO
        (demo / "emails").mkdir(parents=True)
        self.brief_bytes = docx_bytes(BRIEF_DESCRIPTION)
        (demo / "brief.docx").write_bytes(self.brief_bytes)
        (demo / "emails" / "kickoff.eml").write_bytes(b"Subject: kickoff\n\nhello\n")
        (demo / "notes.txt").write_bytes(b"notes\n")
        records = self.root / "projects" / "records"
        records.mkdir(parents=True)
        (records / "charter.md").write_text("# Charter\n", encoding="utf-8")
        with telemetry_redirected(), quiet():
            create_sidecar(walker, self.root, records / "charter.md")
        self.record_uid = str(walker.parse_frontmatter(records / ".tropo-studio" / "charter.md.tropo.md")["uid"])
        self.records_folder_uid = str(
            walker.parse_frontmatter(records / ".tropo-studio" / ".tropo-folder.md")["uid"])
        self.sources = {rel: (self.root / rel).read_bytes() for rel in (BRIEF, KICKOFF, NOTES)}
        self.manifest_path = self.tmp / "manifest.yaml"

    def manifest(self) -> dict:
        """The batch: one folder, three files (a relation to the indexed record, one to another entry), one public."""
        return {
            "batch": {"run": "r1", "owner": "alex", "scope": "private", "tags": ["acme"]},
            "folders": [{"path": DEMO, "class": "project", "description": "Demo workspace for Acme",
                         "parent": self.records_folder_uid}],
            "files": [
                {"source": BRIEF, "sha256": hashlib.sha256(self.brief_bytes).hexdigest(),
                 "description": "Quarterly brief", "tags": ["brief"],
                 "relations": [{"rel": "references", "to": self.record_uid}]},
                {"source": KICKOFF, "original_path": "inbox/emails/x.eml",
                 "description": "Kickoff email from the partner", "tags": ["email"],
                 "relations": [{"rel": "replies-to", "to": BRIEF, "note": "the brief it answers"}],
                 "legacy": "preserve"},
                {"source": NOTES, "scope": "external"},
            ],
        }

    def write(self, data) -> Path:
        import yaml
        self.manifest_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return self.manifest_path

    def args(self, data, extra, executive, confirm) -> list:
        args = ["--studio-root", str(self.root), str(self.write(data))]
        if executive:
            args += ["--executive", executive]
        if confirm:
            args.append("--confirm-public")
        return args + list(extra)

    def apply(self, data=None, *extra, executive=APPLY_EXECUTIVE, confirm=True) -> subprocess.CompletedProcess:
        """The real CLI, as a program."""
        data = self.manifest() if data is None else data
        return run_batch(["apply", *self.args(data, extra, executive, confirm)], self.tmp)

    def apply_here(self, data=None, *extra, executive=APPLY_EXECUTIVE, confirm=True):
        """The real apply path (the batch tool's main) in this process: (exit, stdout, stderr)."""
        data = self.manifest() if data is None else data
        batch = load_batch()
        out, err = io.StringIO(), io.StringIO()
        with telemetry_redirected(), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = batch.main(["apply", *self.args(data, extra, executive, confirm)])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def plan(self, data=None, *extra) -> subprocess.CompletedProcess:
        data = self.manifest() if data is None else data
        return run_batch(["plan", "--studio-root", str(self.root), str(self.write(data)), *extra], self.tmp)

    def verify(self, data=None, *, receipt=None, extra=()):
        """`verify`, the real CLI as a program, on `data` (the fixture manifest by default) or --receipt RUN; returns
        (the process, its JSON report or None)."""
        if receipt is not None:
            args = ["verify", "--studio-root", str(self.root), "--receipt", receipt]
        else:
            args = ["verify", "--studio-root", str(self.root), str(self.write(self.manifest() if data is None else data))]
        proc = run_batch(args + list(extra), self.tmp)
        first = proc.stdout.splitlines()[0] if proc.stdout.strip() else ""
        try:
            report = json.loads(first)
        except ValueError:
            report = None
        return proc, report

    def rewrite_pair(self, rel: str, *, sidecar_only: bool = False, **changes) -> None:
        """A writer of `rel`'s pair: the sidecar's own values with `changes`, written through the pair writer, then
        the real --only (so the index row holds what the entry holds); with sidecar_only, the sidecar alone."""
        from datetime import datetime, timezone
        pair = load_pair()
        source, sidecar, entry = self.root / rel, self.sidecar(rel), self.entry(rel)
        front, flat = front_of(sidecar), self.walker.parse_frontmatter(sidecar)
        source_hash, hash_function = self.walker.compute_hash(source)
        stat = source.stat()
        values = dict(
            uid=str(front["uid"]), title=str(front["title"]), owner=str(front["owner"]),
            description=front.get("description") or "", tags=front.get("tags") or [],
            relations=front.get("relations") or [], scope=front_of(entry)["extraction_scope"],
            source_hash=source_hash, hash_function=hash_function, parent=str(front["member_of"][0]),
            source_filename=str(front["source_filename"]), source_size_bytes=stat.st_size,
            source_mtime=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            sidecar_source_path=str(front["source_path"]), source_path=rel, original_path=str(front["original_path"]),
            sidecar_ref=sidecar.relative_to(self.root).as_posix(), governance=str(front["governance"]),
            original_styles=front.get("original_styles"), status=str(front["status"]), created=flat["created"],
            created_by=flat["created_by"], modified=flat["modified"], modified_by=flat["modified_by"],
            schema_version=front["schema_version"])
        values.update(changes)
        meta = pair.pair_metadata(**values)
        helpers = self.walker._pair_render_helpers()
        if sidecar_only:
            sidecar.write_text(pair.render_sidecar(meta, helpers), encoding="utf-8")
            return
        pair.write_pair(self.root, sidecar, meta, helpers)
        self.case.assertEqual(run_indexer(self.root, "--only", meta["uid"]).returncode, 0)

    def refresh(self, *, uid=None, data=None, executive=APPLY_EXECUTIVE, rebaseline=False, reason=None,
                extra=()) -> subprocess.CompletedProcess:
        """`refresh`, the real CLI as a program: --uid, or --manifest when `data` is given."""
        args = ["refresh", "--studio-root", str(self.root)]
        if uid is not None:
            args += ["--uid", uid]
        if data is not None:
            args += ["--manifest", str(self.write(data))]
        if executive:
            args += ["--executive", executive]
        if rebaseline:
            args.append("--rebaseline")
        if reason is not None:
            args += ["--reason", reason]
        return run_batch(args + list(extra), self.tmp)

    # -- reading what apply wrote -------------------------------------------- #

    def sidecar(self, rel: str) -> Path:
        path = self.root / rel
        return path.parent / ".tropo-studio" / f"{path.name}.tropo.md"

    def marker(self, rel: str) -> Path:
        return self.root / rel / ".tropo-studio" / ".tropo-folder.md"

    def uid(self, rel: str):
        holder = self.marker(rel) if (self.root / rel).is_dir() else self.sidecar(rel)
        if not holder.is_file():
            return None
        return str(self.walker.parse_frontmatter(holder).get("uid"))

    def entry(self, rel: str) -> Path:
        return self.root / "vault" / "files" / f"{self.uid(rel)}.md"

    def receipt(self, name: str, run: str = "r1") -> Path:
        return self.root / RECEIPTS / run / name

    def lines(self, name: str, run: str = "r1") -> list:
        return json_lines(self.receipt(name, run))

    def assert_sources_untouched(self) -> None:
        for rel, data in self.sources.items():
            self.case.assertEqual((self.root / rel).read_bytes(), data, f"apply changed the source {rel}")


class ManifestIsValidatedWhole(unittest.TestCase):
    """AC1, and the plan side of AC3. `tropo-import-batch.py plan <manifest>` validates the whole manifest before it
    prints a single plan line, refuses with a named cause naming the entry and its key, exits non-zero on any refusal,
    and writes nothing, refused or accepted. The owner is the manifest's, else --executive, never the tool; the scope
    is private unless declared, and a scope outside the private names is a warning naming every such entry.

    The fixture Studio is built by the real writers: a sealed index, and an existing governed record imported by the
    walker's create-sidecar (the pair writer), whose uids the relations and parents name."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.walker = load_walker()

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="manifest-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.root = new_studio(self.tmp, self.walker, sealed=True)
        demo = self.root / "projects" / "acme-demo"
        (demo / "emails").mkdir(parents=True)
        self.brief_bytes = docx_bytes(BRIEF_DESCRIPTION)
        (demo / "brief.docx").write_bytes(self.brief_bytes)
        (demo / "emails" / "kickoff.eml").write_bytes(b"Subject: kickoff\n\nhello\n")
        (demo / "notes.txt").write_bytes(b"notes\n")
        records = self.root / "projects" / "records"
        records.mkdir(parents=True)
        (records / "charter.md").write_text("# Charter\n", encoding="utf-8")
        self.uids = UidCounter()
        with deterministic(self.walker, self.uids), quiet():
            create_sidecar(self.walker, self.root, records / "charter.md")
        self.record_uid = str(self.walker.parse_frontmatter(records / ".tropo-studio" / "charter.md.tropo.md")["uid"])
        self.records_folder_uid = str(
            self.walker.parse_frontmatter(records / ".tropo-studio" / ".tropo-folder.md")["uid"])

    # -- helpers ------------------------------------------------------------- #

    def manifest(self) -> dict:
        """A valid manifest: one folder, three files (one relation to an indexed record, one to another entry)."""
        return {
            "batch": {"run": "r1", "owner": "alex", "scope": "private", "tags": ["acme"]},
            "folders": [{"path": "projects/acme-demo", "class": "project", "description": "Demo workspace for Acme",
                         "parent": self.records_folder_uid}],
            "files": [
                {"source": "projects/acme-demo/brief.docx", "sha256": hashlib.sha256(self.brief_bytes).hexdigest(),
                 "description": "Quarterly brief", "tags": ["brief"],
                 "relations": [{"rel": "references", "to": self.record_uid}]},
                {"source": "projects/acme-demo/emails/kickoff.eml", "original_path": "inbox/emails/x.eml",
                 "description": "Kickoff email from the partner", "tags": ["email"],
                 "relations": [{"rel": "replies-to", "to": "projects/acme-demo/brief.docx",
                                "note": "the brief it answers"}],
                 "legacy": "preserve"},
                {"source": "projects/acme-demo/notes.txt", "scope": "external"},
            ],
        }

    def plan(self, data, *extra, studio: Path | None = None) -> subprocess.CompletedProcess:
        """Run `plan` on `data` (a dict, dumped as YAML, or raw YAML text) and assert it wrote nothing."""
        import yaml
        studio = studio or self.root
        path = self.tmp / "manifest.yaml"
        path.write_text(data if isinstance(data, str) else yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        before = tree_bytes(studio)
        proc = run_batch(["plan", "--studio-root", str(studio), str(path), *extra], self.tmp)
        self.assertEqual(tree_bytes(studio), before,
                         "plan wrote to the Studio: " + "; ".join(tree_difference(before, tree_bytes(studio))[:6]))
        return proc

    def assert_refused(self, proc, entry: str, key: str, cause: str) -> None:
        self.assertEqual(proc.returncode, 1, f"plan did not refuse ({cause}): exit {proc.returncode}\n"
                                             f"{proc.stdout[-1500:]}{proc.stderr[-1500:]}")
        expected = f"REFUSED: {entry} key {key}: {cause}:"
        self.assertIn(expected, proc.stdout, f"the refusal ({cause}) does not name its entry and key: "
                                             f"{expected!r} is not in\n{proc.stdout[-2000:]}")
        self.assertNotIn("  create ", proc.stdout,
                         "a refused plan printed a plan line: nothing may print before the whole manifest passes")

    def assert_accepted(self, proc) -> None:
        self.assertEqual(proc.returncode, 0, f"plan refused a valid manifest:\n{proc.stdout[-2000:]}{proc.stderr[-800:]}")
        self.assertNotIn("REFUSED", proc.stdout)

    def file_entry(self, data: dict, index: int) -> str:
        return f"files[{index}] ({data['files'][index]['source']})"

    # -- the plan ------------------------------------------------------------ #

    def test_a_valid_manifest_prints_the_plan_and_writes_nothing(self):
        proc = self.plan(self.manifest())
        self.assert_accepted(proc)
        lines = proc.stdout.splitlines()
        for expected in (
                plan_line("create", "folder", "projects/acme-demo", "alex", "manifest", "private", "batch"),
                plan_line("create", "file", "projects/acme-demo/brief.docx", "alex", "manifest", "private", "batch"),
                plan_line("create", "file", "projects/acme-demo/emails/kickoff.eml", "alex", "manifest", "private",
                          "batch"),
                plan_line("create", "file", "projects/acme-demo/notes.txt", "alex", "manifest", "external", "entry")):
            self.assertIn(expected, lines, f"the plan does not show this entry, owner and scope: {expected!r}")
        self.assertIn("plan: 4 entries (create 4); 1 warning(s); nothing was written", lines)

    def test_plan_run_twice_prints_byte_identical_output(self):
        first, second = self.plan(self.manifest()), self.plan(self.manifest())
        self.assert_accepted(first)
        self.assertEqual((first.stdout, first.stderr), (second.stdout, second.stderr),
                         "plan is not deterministic: two runs of one manifest printed different output")

    def test_the_scope_is_private_unless_declared(self):
        data = self.manifest()
        del data["batch"]["scope"]
        proc = self.plan(data)
        self.assert_accepted(proc)
        self.assertIn(plan_line("create", "file", "projects/acme-demo/brief.docx", "alex", "manifest", "private",
                                "default"), proc.stdout.splitlines(),
                      "an entry that declares no scope is not private by default")
        data["batch"]["scope"] = "argo-private"
        proc = self.plan(data)
        self.assert_accepted(proc)
        self.assertIn(plan_line("create", "file", "projects/acme-demo/brief.docx", "alex", "manifest", "argo-private",
                                "batch"), proc.stdout.splitlines())

    def test_a_scope_outside_the_private_names_is_a_warning_naming_each_entry(self):
        data = self.manifest()
        data["files"][0]["scope"] = "internal"
        data["files"][1]["scope"] = "argo-private"
        proc = self.plan(data)
        self.assert_accepted(proc)
        warnings = [line for line in proc.stdout.splitlines() if line.startswith("WARNING:")]
        self.assertEqual(len(warnings), 2, f"a scope outside the private names was not warned: {warnings}")
        for entry, scope in ((self.file_entry(data, 0), "internal"), (self.file_entry(data, 2), "external")):
            self.assertTrue(any(line.startswith(f"WARNING: {entry}: scope '{scope}' is outside the private names")
                                for line in warnings), f"no warning names {entry} ({scope}): {warnings}")
        self.assertTrue(all("--confirm-public" in line for line in warnings))

    def test_the_owner_is_the_manifests_else_the_executive_never_the_tool(self):
        data = self.manifest()
        del data["batch"]["owner"]
        proc = self.plan(data, "--executive", "talos")
        self.assert_accepted(proc)
        self.assertIn(plan_line("create", "file", "projects/acme-demo/notes.txt", "talos", "--executive", "external",
                                "entry"), proc.stdout.splitlines(), "the owner did not fall back to --executive")
        proc = self.plan(self.manifest(), "--executive", "talos")
        self.assertIn(plan_line("create", "file", "projects/acme-demo/notes.txt", "alex", "manifest", "external",
                                "entry"), proc.stdout.splitlines(), "--executive overrode the manifest's owner")
        self.assertNotIn("import-walker", proc.stdout)

    def test_an_owner_that_cannot_be_resolved_is_refused(self):
        data = self.manifest()
        del data["batch"]["owner"]
        self.assert_refused(self.plan(data), "batch", "owner", "owner-unresolved")

    def test_the_tool_is_never_the_owner(self):
        data = self.manifest()
        data["batch"]["owner"] = "import-walker-v1.0.6"
        self.assert_refused(self.plan(data), "batch", "owner", "owner-is-the-tool")
        del data["batch"]["owner"]
        self.assert_refused(self.plan(data, "--executive", "import-walker-v1.0.6"), "command", "--executive",
                            "owner-is-the-tool")

    def test_an_owner_that_is_not_a_slug_or_a_uid_is_refused(self):
        data = self.manifest()
        data["batch"]["owner"] = "Alex Smith"
        self.assert_refused(self.plan(data), "batch", "owner", "malformed")

    def test_a_late_defect_refuses_before_any_entry_is_printed(self):
        """The defect is in the last entry: nothing may print before the whole manifest passes."""
        data = self.manifest()
        data["files"][2]["sha256"] = "0" * 64
        self.assert_refused(self.plan(data), self.file_entry(data, 2), "sha256", "sha256-mismatch")

    def test_every_refusal_of_a_manifest_is_reported_at_once(self):
        data = self.manifest()
        data["folders"][0]["parent"] = "0f0f0f0f0f0f"
        data["files"][0]["sha256"] = "0" * 64
        data["files"][2]["scope"] = "public"
        proc = self.plan(data)
        for entry, key, cause in (("folders[0] (projects/acme-demo)", "parent", "parent-not-found"),
                                  (self.file_entry(data, 0), "sha256", "sha256-mismatch"),
                                  (self.file_entry(data, 2), "scope", "scope-not-allowed")):
            with self.subTest(cause=cause):
                self.assert_refused(proc, entry, key, cause)
        self.assertIn("plan: refused: 3 refusal(s)", proc.stdout)

    # -- one pin per refusal ---------------------------------------------------- #

    def test_an_unknown_field_in_an_entry_is_refused(self):
        data = self.manifest()
        data["files"][0]["confidentiality"] = "high"
        self.assert_refused(self.plan(data), self.file_entry(data, 0), "confidentiality", "unknown-field")

    def test_an_unknown_field_in_the_manifest_the_batch_or_a_relation_is_refused(self):
        for where in ("top", "batch", "relation", "folder"):
            with self.subTest(where=where):
                data = self.manifest()
                if where == "top":
                    data["notes"] = "x"
                    expected = ("manifest", "notes")
                elif where == "batch":
                    data["batch"]["date"] = "2026-10-06"
                    expected = ("batch", "date")
                elif where == "relation":
                    data["files"][0]["relations"][0]["kind"] = "x"
                    expected = (self.file_entry(data, 0), "relations[0].kind")
                else:
                    data["folders"][0]["confidentiality"] = "x"
                    expected = ("folders[0] (projects/acme-demo)", "confidentiality")
                self.assert_refused(self.plan(data), expected[0], expected[1], "unknown-field")

    def test_a_relation_target_neither_indexed_nor_in_the_manifest_is_refused(self):
        for target in ("0f0f0f0f0f0f", "projects/acme-demo/missing.txt"):
            with self.subTest(target=target):
                data = self.manifest()
                data["files"][0]["relations"][0]["to"] = target
                self.assert_refused(self.plan(data), self.file_entry(data, 0), "relations[0].to", "target-not-found")

    def test_a_relation_to_an_archived_record_or_another_entry_is_accepted(self):
        self.walker.index_surfaces.route_record(
            self.root, {"uid": self.record_uid, "type": "external-artifact", "state": "archived", "status": "done"})
        current = {r.get("uid") for r in self.walker.index_surfaces.iter_jsonl(self.root / "vault" / "00-index.jsonl")}
        self.assertNotIn(self.record_uid, current, "FIXTURE DID NOT PLANT: the record is still in the current index")
        self.assert_accepted(self.plan(self.manifest()))

    def test_a_parent_target_neither_indexed_nor_a_folder_entry_is_refused(self):
        data = self.manifest()
        data["folders"][0]["parent"] = "0f0f0f0f0f0f"
        self.assert_refused(self.plan(data), "folders[0] (projects/acme-demo)", "parent", "parent-not-found")

    def test_a_parent_that_names_a_file_entry_is_refused(self):
        data = self.manifest()
        data["folders"][0]["parent"] = "projects/acme-demo/brief.docx"
        self.assert_refused(self.plan(data), "folders[0] (projects/acme-demo)", "parent", "parent-not-a-folder")

    def test_a_parent_cycle_is_refused(self):
        data = self.manifest()
        data["folders"][0]["parent"] = "projects/acme-demo/emails"
        data["folders"].append({"path": "projects/acme-demo/emails", "parent": "projects/acme-demo"})
        proc = self.plan(data)
        self.assert_refused(proc, "folders[0] (projects/acme-demo)", "parent", "parent-cycle")
        self.assert_refused(proc, "folders[1] (projects/acme-demo/emails)", "parent", "parent-cycle")

    def test_a_missing_source_is_refused(self):
        data = self.manifest()
        data["files"][2]["source"] = "projects/acme-demo/gone.txt"
        self.assert_refused(self.plan(data), self.file_entry(data, 2), "source", "source-missing")

    def test_a_source_that_is_not_a_file_is_refused(self):
        data = self.manifest()
        data["files"][2]["source"] = "projects/acme-demo/emails"
        self.assert_refused(self.plan(data), self.file_entry(data, 2), "source", "source-not-a-file")

    def test_a_source_outside_the_studio_is_refused(self):
        (self.tmp / "outside.txt").write_text("outside\n", encoding="utf-8")
        data = self.manifest()
        data["files"][2]["source"] = "../outside.txt"
        self.assert_refused(self.plan(data), self.file_entry(data, 2), "source", "source-outside-studio")

    def test_a_source_the_walker_would_never_import_is_refused(self):
        demo = self.root / "projects" / "acme-demo"
        (demo / "~$brief.docx").write_bytes(b"lock\n")
        data = self.manifest()
        data["files"][2]["source"] = "projects/acme-demo/~$brief.docx"
        self.assert_refused(self.plan(data), self.file_entry(data, 2), "source", "source-ignored")

    def test_the_ignore_rules_are_the_walkers_own(self):
        """Parity with the walker's real ingest: every name it would import is accepted, every name it skips refused."""
        intake = self.root / "projects" / "intake"
        names = ("ok.txt", ".hidden.txt", "~$lock.docx", "~tilde.txt", "scratch.tmp", "x.tropo.md", "kept.bak",
                 ".private/inner.txt", "vault/inside.txt", "deep/fine.txt")
        for name in names:
            (intake / name).parent.mkdir(parents=True, exist_ok=True)
            (intake / name).write_bytes(b"x\n")
        (self.root / ".tropoignore").write_text("*.bak\n", encoding="utf-8")
        args = types.SimpleNamespace(root="projects/intake", dry_run=True, json=True, run_uid=None, executive=None,
                                     mount_uid=None, mount_root=None)
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            self.walker.cmd_ingest(args, self.root)
        imported = set(json.loads(out.getvalue().strip().splitlines()[-1])["created_files"])
        self.assertIn("projects/intake/ok.txt", imported, "FIXTURE DID NOT PLANT: the walker imports nothing")
        data = {"batch": {"run": "r1", "owner": "alex"},
                "files": [{"source": f"projects/intake/{name}"} for name in names]}
        proc = self.plan(data)
        refused = {line.split("(", 1)[1].split(")", 1)[0] for line in proc.stdout.splitlines()
                   if line.startswith("REFUSED: files[") and "key source: source-ignored:" in line}
        every = {f"projects/intake/{name}" for name in names}
        self.assertEqual(every - refused, imported,
                         "the manifest's ignore rules are not the walker's: what plan accepts is not what ingest imports")
        self.assertEqual(refused, every - imported)

    def test_an_unreadable_source_is_refused(self):
        notes = self.root / "projects" / "acme-demo" / "notes.txt"
        os.chmod(notes, 0)
        self.addCleanup(os.chmod, notes, 0o644)
        data = self.manifest()
        self.assert_refused(self.plan(data), self.file_entry(data, 2), "source", "source-unreadable")

    def test_a_source_whose_bytes_are_not_the_expected_sha256_is_refused(self):
        actual = hashlib.sha256(self.brief_bytes).hexdigest()
        data = self.manifest()
        data["files"][0]["sha256"] = actual[:12] + ("0" if actual[12] != "0" else "1") + actual[13:]
        self.assert_refused(self.plan(data), self.file_entry(data, 0), "sha256", "sha256-mismatch")

    def test_a_destination_that_is_not_the_source_is_refused(self):
        (self.root / "projects" / "elsewhere").mkdir()
        data = self.manifest()
        data["files"][2]["destination"] = "projects/elsewhere/notes.txt"
        self.assert_refused(self.plan(data), self.file_entry(data, 2), "destination", "destination-not-source")
        data["files"][2]["destination"] = "projects/acme-demo/emails/../notes.txt"
        self.assert_accepted(self.plan(data))

    # -- phase 3, part 1: four of Talos T110's mutants survived; each pinned here -- #

    def test_a_destination_is_the_source_itself_not_a_sibling_in_its_folder(self):
        """MI2: a rename in the same folder is refused; the source spelled another way is accepted."""
        data = self.manifest()
        data["files"][2]["destination"] = "projects/acme-demo/renamed.txt"
        self.assert_refused(self.plan(data), self.file_entry(data, 2), "destination", "destination-not-source")
        for spelled in ("./projects/acme-demo/./notes.txt", "projects/acme-demo/emails/../notes.txt",
                        str(self.root / "projects" / "acme-demo" / "notes.txt")):
            with self.subTest(destination=spelled):
                data["files"][2]["destination"] = spelled
                self.assert_accepted(self.plan(data))

    def test_every_relation_target_is_checked_not_only_the_first(self):
        """MI4: the second and third relations' missing targets are each refused, naming its index."""
        data = self.manifest()
        data["files"][0]["relations"] = [
            {"rel": "references", "to": self.record_uid},
            {"rel": "references", "to": "projects/acme-demo/missing-one.txt"},
            {"rel": "references", "to": "0f0f0f0f0f0f"},
        ]
        proc = self.plan(data)
        for index in (1, 2):
            with self.subTest(relation=index):
                self.assert_refused(proc, self.file_entry(data, 0), f"relations[{index}].to", "target-not-found")
        self.assertNotIn("relations[0].to", proc.stdout, "the first relation's target exists and was refused")

    def test_an_expected_sha256_in_any_case_is_compared_by_value(self):
        """MI8: an upper-case or mixed-case expected hash equal to the source's is accepted; a differing one refused."""
        actual = hashlib.sha256(self.brief_bytes).hexdigest()
        mixed = "".join(c.upper() if i % 2 else c for i, c in enumerate(actual))
        for label, expected in (("upper", actual.upper()), ("mixed", mixed)):
            with self.subTest(case=label):
                data = self.manifest()
                data["files"][0]["sha256"] = expected
                self.assert_accepted(self.plan(data))
        data = self.manifest()
        differing = actual[:12] + ("0" if actual[12] != "0" else "1") + actual[13:]
        data["files"][0]["sha256"] = differing.upper()
        self.assert_refused(self.plan(data), self.file_entry(data, 0), "sha256", "sha256-mismatch")

    def test_plan_prints_only_the_refusals_or_the_plan_from_its_first_line(self):
        """MI11: a refused plan's stdout is the refusal lines and the closing line, in that order and nothing else;
        an accepted plan's first line is the header."""
        data = self.manifest()
        data["files"][0]["sha256"] = "0" * 64
        data["files"][2]["scope"] = "public"
        proc = self.plan(data)
        lines = proc.stdout.splitlines()
        self.assertGreaterEqual(len(lines), 3, f"a refused plan printed too little:\n{proc.stdout}")
        self.assertTrue(all(line.startswith("REFUSED: ") for line in lines[:-1]),
                        f"a refused plan printed something besides its refusals before the closing line:\n{proc.stdout}")
        self.assertTrue(lines[-1].startswith(f"plan: refused: {len(lines) - 1} refusal(s); "),
                        f"a refused plan's last line is not its closing line:\n{proc.stdout}")
        proc = self.plan(self.manifest())
        self.assert_accepted(proc)
        first = proc.stdout.splitlines()[0]
        self.assertTrue(first.startswith("plan: manifest ") and ", run r1, 4 entries" in first,
                        f"an accepted plan's first line is not its header: {first!r}")

    def test_two_entries_naming_one_source_are_refused(self):
        data = self.manifest()
        data["files"].append({"source": "projects/acme-demo/./notes.txt"})
        self.assert_refused(self.plan(data), self.file_entry(data, 3), "source", "duplicate-source")

    def test_two_entries_naming_one_folder_are_refused(self):
        data = self.manifest()
        data["folders"].append({"path": "projects/acme-demo/"})
        self.assert_refused(self.plan(data), "folders[1] (projects/acme-demo/)", "path", "duplicate-folder")

    def test_a_studio_with_no_index_registers_nothing_so_a_walker_pair_there_is_foreign(self):
        """A sidecar the index does not list: a second Studio with no index yet, the pair made by the walker. Phase 6
        (AC14): nothing is registered where there is no index, so the sidecar and its folder's marker are both
        foreign, and both are replaced by default: the plan prints each as foreign with its retained home and writes
        nothing (the marker's replace was refused until the retained home was ruled, Talos T110's 6b interim; the amended
        AC14 is that ruling, A213 2705)."""
        bare = new_studio(self.tmp / "bare", self.walker, sealed=False)
        (bare / "projects" / "x").mkdir(parents=True)
        (bare / "projects" / "x" / "notes.txt").write_bytes(b"notes\n")
        with deterministic(self.walker, self.uids), quiet():
            create_sidecar(self.walker, bare, bare / "projects" / "x" / "notes.txt")
        self.assertFalse((bare / "vault" / "00-index.jsonl").exists(), "FIXTURE DID NOT PLANT: there is an index")
        before = tree_bytes(bare)
        data = {"batch": {"run": "r1", "owner": "alex"}, "files": [{"source": "projects/x/notes.txt"}]}
        proc = self.plan(data, studio=bare)
        self.assertEqual(proc.returncode, 0, f"plan refused a foreign sidecar and marker that replace by default:\n{proc.stdout[-1500:]}")
        self.assertEqual(tree_bytes(bare), before, "plan wrote")
        home = legacy_home().LEGACY_SIDECARS
        self.assertIn("legacy: foreign uid", proc.stdout)
        self.assertIn(f"replace: retained to projects/x/{home}/.tropo-studio/notes.txt.tropo.md", proc.stdout,
                      "plan does not name where the foreign sidecar would be retained")
        self.assertRegex(proc.stdout, r"folder projects/x \(no entry\) holds a marker: legacy: foreign uid \w+, replace",
                         "plan does not classify the folder's foreign marker as replaced")

    def test_a_source_the_index_already_registers_is_refused(self):
        """The index row of a pair whose sidecar is gone: the source still holds that record's identity, and a new
        record would collide with it (AC14: identity-collision)."""
        notes = self.root / "projects" / "acme-demo" / "notes.txt"
        with deterministic(self.walker, self.uids), quiet():
            create_sidecar(self.walker, self.root, notes)
        sidecar = notes.parent / ".tropo-studio" / "notes.txt.tropo.md"
        uid = str(self.walker.parse_frontmatter(sidecar)["uid"])
        sidecar.unlink()
        rows = {r.get("uid") for r in self.walker.index_surfaces.iter_jsonl(self.root / "vault" / "00-index.jsonl")}
        self.assertIn(uid, rows, "FIXTURE DID NOT PLANT: the record is not indexed")
        data = self.manifest()
        proc = self.plan(data)
        self.assert_refused(proc, self.file_entry(data, 2), "source", "identity-collision")
        self.assertIn(uid, proc.stdout, "the refusal does not name the identity the source holds")

    def test_a_folder_that_already_holds_this_studios_identity_is_planned_for_preserve(self):
        """Phase 6 (AC14): the walker's governed folder is this Studio's current record, so it is preserved (it was
        the interim refusal folder-has-identity)."""
        data = self.manifest()
        data["folders"].append({"path": "projects/records"})
        proc = self.plan(data)
        self.assert_accepted(proc)
        line = next((line for line in proc.stdout.splitlines() if " folder projects/records  owner=" in line), "")
        self.assertIn(f"legacy: current uid {self.records_folder_uid} ", line,
                      f"plan did not classify the governed folder as current:\n{proc.stdout}")
        self.assertIn("preserve", line)

    def test_a_scope_outside_the_allowed_set_is_refused(self):
        data = self.manifest()
        data["files"][2]["scope"] = "public"
        self.assert_refused(self.plan(data), self.file_entry(data, 2), "scope", "scope-not-allowed")

    def test_a_batch_scope_outside_the_allowed_set_is_refused(self):
        data = self.manifest()
        data["batch"]["scope"] = "public"
        self.assert_refused(self.plan(data), "batch", "scope", "scope-not-allowed")

    def test_a_declared_folder_vocabulary_is_refused_until_it_is_checked(self):
        """Phase 2 refused any declared vocabulary (vocabulary-not-built). Phase 7 checks it (AC10): the same declared
        required field, which the fixture's folder entry does not set, is refused naming the folder and the field.
        (The test's name is kept for the control that names it.)"""
        vocabulary = self.root / ".tropo-studio" / "import-vocabulary.yaml"
        vocabulary.write_text("# no fields declared\n\n", encoding="utf-8")
        self.assert_accepted(self.plan(self.manifest()))
        vocabulary.write_text("fields:\n  confidentiality: {required: true}\n", encoding="utf-8")
        self.assert_refused(self.plan(self.manifest()), "folders[0] (projects/acme-demo)", "confidentiality",
                            "vocabulary-required-missing")

    def test_an_index_that_cannot_be_read_is_refused(self):
        with (self.root / "vault" / "00-index.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("{not json\n")
        self.assert_refused(self.plan(self.manifest()), "index", "vault/00-index.jsonl", "index-unreadable")

    def test_a_missing_or_malformed_run_is_refused(self):
        data = self.manifest()
        del data["batch"]["run"]
        self.assert_refused(self.plan(data), "batch", "run", "missing-field")
        data["batch"]["run"] = "../r1"
        self.assert_refused(self.plan(data), "batch", "run", "malformed")

    def test_a_missing_batch_or_an_empty_manifest_is_refused(self):
        data = self.manifest()
        del data["batch"]
        self.assert_refused(self.plan(data), "manifest", "batch", "missing-field")
        self.assert_refused(self.plan({"batch": {"run": "r1", "owner": "alex"}}), "manifest", "files",
                            "empty-manifest")

    def test_a_field_of_the_wrong_shape_is_refused(self):
        cases = (
            ("tags", "brief", "tags", "malformed"),
            ("description", 7, "description", "malformed"),
            ("sha256", "abc", "sha256", "malformed"),
            ("legacy", "keep", "legacy", "malformed"),
            ("relations", [{"rel": "references"}], "relations[0].to", "missing-field"),
            ("relations", [{"rel": "references", "to": 7}], "relations[0].to", "malformed"),
            ("original_path", ["x"], "original_path", "malformed"),
        )
        for key, value, named, cause in cases:
            with self.subTest(key=key, cause=cause):
                data = self.manifest()
                data["files"][0][key] = value
                self.assert_refused(self.plan(data), self.file_entry(data, 0), named, cause)
        data = self.manifest()
        del data["files"][0]["source"]
        self.assert_refused(self.plan(data), "files[0]", "source", "missing-field")

    def test_a_duplicate_key_is_refused_not_silently_overwritten(self):
        text = ("batch: {run: r1, owner: alex}\n"
                "files:\n"
                "  - source: projects/acme-demo/notes.txt\n"
                "    description: first\n"
                "    description: second\n")
        self.assert_refused(self.plan(text), "manifest", "description", "duplicate-key")

    def test_an_unreadable_or_unparseable_manifest_is_refused(self):
        self.assert_refused(self.plan("batch: [unclosed\n"), "manifest", "-", "manifest-unparseable")
        self.assert_refused(self.plan("- just\n- a list\n"), "manifest", "-", "manifest-not-a-mapping")
        before = tree_bytes(self.root)
        proc = run_batch(["plan", "--studio-root", str(self.root), str(self.tmp / "absent.yaml")], self.tmp)
        self.assertEqual(tree_bytes(self.root), before)
        self.assert_refused(proc, "manifest", "-", "manifest-unreadable")

    def test_an_executive_that_is_not_a_slug_is_refused(self):
        data = self.manifest()
        del data["batch"]["owner"]
        self.assert_refused(self.plan(data, "--executive", "Talos T110"), "command", "--executive", "malformed")

    # -- what this phase does not build ------------------------------------- #

    def test_every_command_is_built(self):
        """Phase 5 builds verify, the last of the four; until then this test held each command not built yet to a
        refusal (it was ..._apply_refresh_and_verify_..., then ..._refresh_and_verify_..., then ..._verify_...)."""
        for command, flag in (("plan", "--executive"), ("apply", "--confirm-public"), ("refresh", "--rebaseline"),
                              ("verify", "--receipt")):
            with self.subTest(command=command):
                proc = run_batch([command, "--help"], self.tmp)
                self.assertEqual(proc.returncode, 0, f"{command} is not a built command")
                self.assertIn(flag, proc.stdout)
        before = tree_bytes(self.root)
        proc = run_batch(["verify", "--studio-root", str(self.root)], self.tmp)
        self.assertEqual(tree_bytes(self.root), before)
        self.assertEqual(proc.returncode, 2, "verify with neither a manifest nor --receipt is not a usage error")

    # -- apply: the same whole validation, and nothing written when it refuses (AC1 extended to apply) ---- #

    def test_a_refused_apply_writes_nothing(self):
        """AC1's own assertion, extended to apply: the same whole validation, every refusal named, and a byte snapshot
        of the Studio identical before and after. The late defect (the LAST file's source is gone) is the fixture the
        spec's control validate-per-entry-during-apply turns: an apply that checked each entry only as it wrote it
        would write the entries before it."""
        studio = ApplyStudio(self, self.walker)
        late = studio.manifest()
        (studio.root / NOTES).unlink()
        defects = {"source-missing (late)": (late, "files[2] (projects/acme-demo/notes.txt)", "source", "source-missing")}
        unknown = studio.manifest()
        unknown["files"][0]["colour"] = "red"
        defects["unknown-field"] = (unknown, f"files[0] ({BRIEF})", "colour", "unknown-field")
        mismatch = studio.manifest()
        mismatch["files"][0]["sha256"] = "0" * 64
        defects["sha256-mismatch"] = (mismatch, f"files[0] ({BRIEF})", "sha256", "sha256-mismatch")
        tool = studio.manifest()
        tool["batch"]["owner"] = "import-walker-v1.0.6"
        defects["owner-is-the-tool"] = (tool, "batch", "owner", "owner-is-the-tool")
        for name, (data, entry, key, cause) in defects.items():
            with self.subTest(defect=name):
                before = tree_bytes(studio.root)
                proc = studio.apply(data)
                after = tree_bytes(studio.root)
                self.assertEqual(after, before, f"apply wrote to the Studio before the whole manifest passed "
                                                f"({name}): " + "; ".join(tree_difference(before, after)[:6]))
                self.assertEqual(proc.returncode, 1, f"apply did not refuse ({cause}): exit {proc.returncode}\n"
                                                     f"{proc.stdout[-1500:]}{proc.stderr[-1500:]}")
                self.assertIn(f"REFUSED: {entry} key {key}: {cause}:", proc.stdout,
                              f"the refusal ({cause}) does not name its entry and key:\n{proc.stdout[-1500:]}")
                self.assertIn("apply: refused:", proc.stdout)
                self.assertNotIn("created", proc.stdout)

    def test_the_snapshot_sees_a_planted_write(self):
        """tree_bytes against a planted write of each kind: a byte, a new file, an empty folder, a mode, an mtime."""
        notes = self.root / "projects" / "acme-demo" / "notes.txt"
        plants = (
            ("a byte", lambda: notes.write_bytes(b"notes!\n")),
            ("a new file", lambda: (self.root / "new.txt").write_text("x", encoding="utf-8")),
            ("an empty folder", lambda: (self.root / "empty").mkdir()),
            ("a mode", lambda: os.chmod(notes, 0o600)),
            ("an mtime", lambda: os.utime(notes, (1, 1))),
        )
        for label, plant in plants:
            with self.subTest(plant=label):
                before = tree_bytes(self.root)
                plant()
                self.assertNotEqual(tree_bytes(self.root), before, f"the snapshot does not see {label}")


class TheComparisonSeesWhatItShould(unittest.TestCase):
    """The comparator itself, on planted snapshots: a difference is named by artifact, role and key."""

    def snap(self, owner="import-walker-v1.0.6", with_entry=True):
        sidecar = (f'---\nuid: "a1b200000002"\nowner: {owner}\nmember_of:\n  - "a1b200000001"\n---\n\nbody\n')
        snap = {
            "studio:04-external-work/x/.tropo-studio/.tropo-folder.md": '---\nuid: "a1b200000001"\n---\n',
            "studio:04-external-work/x/.tropo-studio/n.md.tropo.md": sidecar,
        }
        if with_entry:
            snap["studio:vault/files/a1b200000002.md"] = f'---\nuid: "a1b200000002"\nowner: {owner}\n---\n'
        return artifacts(snap)

    def test_a_planted_key_difference_is_named_by_artifact_role_and_key(self):
        diffs = compare_runs(self.snap(), self.snap(owner="planted"))
        self.assertEqual(diffs, [("entry", "FILE:studio:04-external-work/x/n.md", "owner"),
                                 ("sidecar", "FILE:studio:04-external-work/x/n.md", "owner")])

    def test_an_artifact_that_appears_or_vanishes_is_named(self):
        self.assertEqual(compare_runs(self.snap(with_entry=False), self.snap()),
                         [("entry", "FILE:studio:04-external-work/x/n.md", "ADDED")])
        self.assertEqual(compare_runs(self.snap(), self.snap(with_entry=False)),
                         [("entry", "FILE:studio:04-external-work/x/n.md", "REMOVED")])

    def test_uids_are_compared_by_the_role_they_name(self):
        renumbered = {k.replace("a1b200000002", "a1b2000000ff"): v.replace("a1b200000002", "a1b2000000ff")
                      for k, v in {
                          "studio:04-external-work/x/.tropo-studio/.tropo-folder.md": '---\nuid: "a1b200000001"\n---\n',
                          "studio:04-external-work/x/.tropo-studio/n.md.tropo.md":
                              '---\nuid: "a1b200000002"\nowner: import-walker-v1.0.6\nmember_of:\n'
                              '  - "a1b200000001"\n---\n\nbody\n',
                          "studio:vault/files/a1b200000002.md":
                              '---\nuid: "a1b200000002"\nowner: import-walker-v1.0.6\n---\n',
                      }.items()}
        self.assertEqual(compare_runs(self.snap(), artifacts(renumbered)), [])


class ApplyCase(unittest.TestCase):
    """A fresh genesis Studio per test, applied once with the fixture manifest (the real CLI)."""

    applied_on_setup = True

    @classmethod
    def setUpClass(cls) -> None:
        cls.walker = load_walker()

    def setUp(self) -> None:
        self.assertIsNotNone(load_apply(), "there is no lib/import_apply.py: apply is not built")
        self.studio = ApplyStudio(self, self.walker)
        self.root = self.studio.root
        if self.applied_on_setup:
            self.first = self.studio.apply()
            self.assertEqual(self.first.returncode, 0, "the fixture manifest did not apply:\n"
                                                       f"{self.first.stdout[-2500:]}{self.first.stderr[-1500:]}")


class IndexRowsAreSealedAndRetrievable(ApplyCase):
    """AC4. After apply the index trust seal is intact, the targeted refresh works for each new uid, and each new
    record is in the JSONL index, in SQLite, found by its title in full-text search, with its membership and relation
    edges, because apply runs the targeted refresh itself. Neither the batch tool nor the pair writer opens an index
    file for append; a refused index row is named in the summary and fails the run."""

    def new_uids(self) -> dict:
        found = {rel: self.studio.uid(rel) for rel in (DEMO, EMAILS, BRIEF, KICKOFF, NOTES)}
        self.assertTrue(all(found.values()), f"apply did not write every record: {found}")
        return found

    def test_the_seal_holds_after_apply(self):
        surfaces = self.walker.index_surfaces
        for name in (surfaces.CURRENT_INDEX_NAME, surfaces.ARCHIVE_INDEX_NAME):
            with self.subTest(surface=name):
                try:
                    surfaces.read_jsonl_strict(self.root / "vault" / name)
                except surfaces.IndexSurfaceRefusal as exc:
                    self.fail(f"the seal check refuses the index after apply: {exc}")

    def test_the_targeted_refresh_works_for_each_new_uid(self):
        for rel, uid in self.new_uids().items():
            with self.subTest(record=rel):
                proc = run_indexer(self.root, "--only", uid)
                self.assertEqual(proc.returncode, 0, f"--only {uid} refused after apply: {proc.stderr[-800:]}")

    def test_each_record_is_in_the_jsonl_index_with_the_values_it_was_written_with(self):
        rows = index_rows(self.root)
        uids = self.new_uids()
        for rel, uid in uids.items():
            with self.subTest(record=rel):
                self.assertIn(uid, rows, f"{rel} ({uid}) is not in the JSONL index after apply")
        brief = rows[uids[BRIEF]]
        self.assertEqual((brief["description"], brief["owner"], brief["member_of"], brief["tags"]),
                         ("Quarterly brief", "alex", [uids[DEMO]], ["acme", "brief"]))
        self.assertEqual(brief["relations"], [{"rel": "references", "to": self.studio.record_uid}])
        self.assertEqual(rows[uids[KICKOFF]]["relations"],
                         [{"rel": "replies-to", "to": uids[BRIEF], "note": "the brief it answers"}])

    def test_each_record_is_in_sqlite_found_by_its_title_with_its_edges(self):
        import sqlite3
        uids = self.new_uids()
        db = sqlite3.connect(str(self.root / "vault" / "00-index.sqlite"))
        self.addCleanup(db.close)
        entries = {row[0] for row in db.execute("SELECT uid FROM entries")}
        edges = set(db.execute("SELECT src_uid, rel, dst_uid FROM edges"))
        for rel, uid in uids.items():
            with self.subTest(record=rel):
                self.assertIn(uid, entries, f"{rel} is not in SQLite")
        for word, rel in (("brief", BRIEF), ("kickoff", KICKOFF), ("notes", NOTES)):
            with self.subTest(search=word):
                found = {row[0] for row in db.execute("SELECT uid FROM entries_fts WHERE entries_fts MATCH ?", (word,))}
                self.assertIn(uids[rel], found, f"full-text search for {word!r} does not find {rel}")
        for edge in ((uids[BRIEF], "member_of", uids[DEMO]), (uids[NOTES], "member_of", uids[DEMO]),
                     (uids[KICKOFF], "member_of", uids[EMAILS]), (uids[EMAILS], "member_of", uids[DEMO]),
                     (uids[DEMO], "member_of", self.studio.records_folder_uid),
                     (uids[BRIEF], "references", self.studio.record_uid),
                     (uids[KICKOFF], "replies-to", uids[BRIEF])):
            with self.subTest(edge=edge):
                self.assertIn(edge, edges, f"the edge {edge} is not in SQLite")

    def test_a_refused_index_row_is_named_in_the_summary_and_fails_the_run(self):
        apply = load_apply()
        studio = ApplyStudio(self, self.walker)
        real_refresh = apply.refresh_index

        def refuse_the_brief(studio_root, uid, indexer):
            if uid == studio.uid(BRIEF):
                raise apply.IndexRefused(f"tropo-rebuild-index.py --only {uid} refused (exit 1): planted refusal")
            return real_refresh(studio_root, uid, indexer)

        with mock.patch.object(apply, "refresh_index", refuse_the_brief):
            code, out, _err = studio.apply_here()
        self.assertEqual(code, 1, "a refused index row did not fail the run's exit code")
        self.assertIn(f"--only {studio.uid(BRIEF)} refused (exit 1): planted refusal", out,
                      "the refused index row is not named in the apply summary")

    def test_a_refused_index_refresh_fails_the_run_through_the_real_indexer(self):
        """MX6 (Talos T110's mutant): the targeted refresh refusing for real, not through a seam. The Studio's vault
        folder is made unwritable, so the real `tropo-rebuild-index.py --only` cannot stage its surfaces and exits
        non-zero; apply fails, names the uid in its summary and in attempts.jsonl, and a resumed apply finishes."""
        studio = ApplyStudio(self, self.walker)
        vault = studio.root / "vault"
        os.chmod(vault, 0o555)
        self.addCleanup(os.chmod, vault, 0o755)
        try:
            proc = studio.apply()
        finally:
            os.chmod(vault, 0o755)
        folder_uid = studio.uid(DEMO)
        self.assertIsNotNone(folder_uid, "apply wrote nothing before its first index refresh")
        self.assertEqual(proc.returncode, 1, "a refused index refresh did not fail the run's exit code:\n"
                                             f"{proc.stdout[-1500:]}")
        self.assertIn(f"tropo-rebuild-index.py --only {folder_uid} refused", proc.stdout,
                      "the refused index refresh is not named in the apply summary")
        failed = [item for item in studio.lines("attempts.jsonl")[0]["entries"] if item["outcome"] == "failed"]
        self.assertEqual([item["uid"] for item in failed], [folder_uid],
                         "attempts.jsonl does not record the uid of the record the failure left on disk")
        self.assertIn(f"--only {folder_uid} refused", failed[0]["cause"], "attempts.jsonl does not name the refusal")
        resumed = studio.apply()
        self.assertEqual(resumed.returncode, 0, "the resumed apply did not finish a record its index refresh refused "
                                                f"(registered nowhere, only the attempt knows it):\n"
                                                f"{resumed.stdout[-1500:]}")
        self.assertIn(folder_uid, index_rows(studio.root), "the resumed apply did not index the record")

    def test_no_new_file_opens_an_index_file_for_append(self):
        """Static: every append-mode open in the batch tool and its three libraries is the receipt's append_line, and
        no function that opens a file for append names an index surface."""
        index_names = re.compile(r"00-(archive-)?index|INDEX_NAME|INDEX_RELPATH|index_surfaces")
        appends = []
        for rel in ("tropo-import-batch.py", "lib/import_apply.py", "lib/import_manifest.py", "lib/import_pair.py"):
            path = TOOLS / rel
            self.assertTrue(path.is_file(), f"{rel} is missing")
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.FunctionDef):
                    continue
                source = ast.get_source_segment(path.read_text(encoding="utf-8"), node) or ""
                body = "\n".join(line for line in source.splitlines() if not line.strip().startswith("#"))
                body = re.sub(r'"""[\s\S]*?"""', "", body)
                if re.search(r"O_APPEND|\bopen\([^)\n]*,\s*['\"]a|\.open\(\s*['\"]a", body):
                    appends.append(f"{rel}:{node.name}")
                    self.assertIsNone(index_names.search(body),
                                      f"{rel}:{node.name} opens a file for append and names an index surface")
        self.assertEqual(appends, ["lib/import_apply.py:append_line"],
                         f"an append-mode open other than the receipt's: {appends}")


class ApplyIsExactAndRefreshKeepsThePairTogether(ApplyCase):
    """AC6, its first two sentences (the refresh subcommand is a later phase). apply twice writes nothing the second
    time, not even a receipt line; an edited description refreshes that entry only, in its sidecar, its entry and its
    index row, the journal gains one row, modified_by is the executive who ran it, and the baseline stays as it was."""

    def test_apply_twice_writes_nothing_the_second_time(self):
        before = tree_bytes(self.root)
        proc = self.studio.apply()
        after = tree_bytes(self.root)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertEqual(after, before, "the second apply of one manifest wrote: "
                         + "; ".join(tree_difference(before, after)[:8]))
        for rel in (DEMO, BRIEF, KICKOFF, NOTES):
            self.assertTrue(any(line.startswith("  unchanged") and f" {rel}  uid=" in line
                                for line in proc.stdout.splitlines()), f"{rel} is not reported unchanged")
        self.assertEqual(len(self.studio.lines("attempts.jsonl")), 1, "the exact repeat wrote an attempts line")

    def test_the_receipt_is_studio_state_that_never_ships(self):
        """The spec's Receipts paragraph: .tropo-studio/import-runs/ is Studio state, so the box never ships it;
        every file apply wrote there is classified as state by the one rule the build and the apply read."""
        exclusions = importlib.import_module("lib.package_state_exclusions")
        written = sorted(p.relative_to(self.root).as_posix() for p in (self.root / RECEIPTS).rglob("*") if p.is_file())
        self.assertEqual([Path(rel).name for rel in written],
                         ["attempts.jsonl", "baseline.json", "entries.jsonl", "intents.jsonl"])  # phase 7: intents
        for rel in written:
            with self.subTest(receipt=rel):
                self.assertTrue(exclusions.is_studio_state(rel), f"{rel} would ship in a box")
                self.assertIn("import", exclusions.why_excluded(rel))

    def test_plan_reports_every_entry_unchanged_after_apply(self):
        proc = self.studio.plan()
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertIn("plan: 4 entries (unchanged 4);", proc.stdout)

    def edit_the_kickoff_description(self):
        data = self.studio.manifest()
        data["files"][1]["description"] = "Kickoff email, first reply"
        return data

    def test_an_edited_description_refreshes_that_entry_only(self):
        uid = self.studio.uid(KICKOFF)
        kept = [self.studio.sidecar(rel) for rel in (BRIEF, NOTES)] + [self.studio.entry(rel) for rel in (BRIEF, NOTES)]
        kept += [self.studio.marker(rel) for rel in (DEMO, EMAILS)] + [self.studio.entry(rel) for rel in (DEMO, EMAILS)]
        kept_bytes = {path: path.read_bytes() for path in kept}
        baseline = self.studio.receipt("baseline.json").read_bytes()
        journal_before = len(journal_rows(self.root))
        before = files_only(tree_bytes(self.root))
        data = self.edit_the_kickoff_description()
        plan = self.studio.plan(data)
        self.assertIn(f"  refresh file   {KICKOFF}", plan.stdout, "plan does not show the edit as a refresh")
        self.assertIn("amendment", plan.stdout, "plan does not print the edit as an amendment")
        proc = self.studio.apply(data, executive="orpheus")
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
        for path, data_before in kept_bytes.items():
            with self.subTest(untouched=path.name):
                self.assertEqual(path.read_bytes(), data_before, f"the edit of one entry rewrote {path.name}")
        changed = sorted(rel for rel in set(before) | set(files_only(tree_bytes(self.root)))
                         if before.get(rel) != files_only(tree_bytes(self.root)).get(rel))
        allowed = re.compile(r"^(vault/00-|vault/\.|\.tropo-studio/(reconciler/journal\.jsonl|import-runs/r1/"
                             r"(attempts|amendments)\.jsonl|dirty-counter\.json|gardener-wall-clock\.json|locks/|"
                             r"shards/))")
        expected = {self.studio.sidecar(KICKOFF).relative_to(self.root).as_posix(),
                    self.studio.entry(KICKOFF).relative_to(self.root).as_posix()}
        self.assertTrue(expected <= set(changed), f"the edited entry's pair was not rewritten: {changed}")
        stray = [rel for rel in changed if rel not in expected and not allowed.match(rel)]
        self.assertEqual(stray, [], f"the edit of one entry changed other files: {stray}")
        sidecar, entry = front_of(self.studio.sidecar(KICKOFF)), front_of(self.studio.entry(KICKOFF))
        row = index_rows(self.root)[uid]
        self.assertEqual({sidecar["description"], entry["description"], row["description"]},
                         {"Kickoff email, first reply"}, "the sidecar, the entry and the index row disagree")
        self.assertEqual((sidecar["modified_by"], entry["modified_by"], row["modified_by"]),
                         ("orpheus",) * 3, "modified_by is not the executive who ran the edit")
        self.assertEqual(len(journal_rows(self.root)), journal_before + 1, "the journal did not gain exactly one row")
        self.assertEqual(journal_rows(self.root)[-1]["target_uid"], uid)
        self.assertEqual(self.studio.receipt("baseline.json").read_bytes(), baseline,
                         "the amendment rewrote baseline.json")
        amendments = self.studio.lines("amendments.jsonl")
        self.assertEqual(len(amendments), 1, "the accepted edit has no amendments.jsonl line of its own")
        self.assertEqual([item["path"] for item in amendments[0]["entries"]], [KICKOFF])
        self.assertEqual(amendments[0]["entries"][0]["metadata"]["description"], "Kickoff email, first reply")

    def test_the_member_line_carries_the_uid_title_and_type_and_a_description_edit_leaves_it(self):
        """Ruling 5: the mirror's Members line holds the uid, the title and the type, not the description; AC6's
        'agree on the new text' is tested for what the line carries."""
        uid = self.studio.uid(KICKOFF)
        mirror = self.studio.entry(EMAILS)
        line = f"| [{uid}]({uid}.md) | kickoff.eml | external-artifact |"
        self.assertIn(line, mirror.read_text(encoding="utf-8"), "the folder mirror's member line is not uid/title/type")
        before = mirror.read_bytes()
        self.assertEqual(self.studio.apply(self.edit_the_kickoff_description()).returncode, 0)
        self.assertEqual(mirror.read_bytes(), before, "a description edit rewrote the member line it does not carry")

    def test_an_edit_keeps_the_creator_and_stamps_the_editor(self):
        """MX7 (Talos T110's mutant): created_by is who created the record and survives an edit; modified_by is who
        ran the edit; the journal gains one row naming that executive."""
        studio = ApplyStudio(self, self.walker)
        self.assertEqual(studio.apply(executive="alex").returncode, 0)
        rows_before = len(journal_rows(studio.root))
        data = studio.manifest()
        data["files"][1]["description"] = "Kickoff email, first reply"
        proc = studio.apply(data, executive="bea")
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        for path in (studio.sidecar(KICKOFF), studio.entry(KICKOFF)):
            front = front_of(path)
            with self.subTest(file=path.name):
                self.assertEqual(front["created_by"], "alex", f"an edit rewrote created_by in {path.name}")
                self.assertEqual(front["modified_by"], "bea")
        rows = journal_rows(studio.root)[rows_before:]
        self.assertEqual([(row["action"], row["executive"]) for row in rows], [("import_batch_refresh", "bea")])

    def test_a_manifest_under_a_new_run_id_adopts_the_first_runs_records_as_current(self):
        """A new run id is a new run: r1's records are not r2's own (r2's receipt records none of them), and AC14
        classifies each as this Studio's current record (phase 6: it was the interim refusal). r2 preserves them:
        every uid kept, nothing minted, no byte of any pair or of r1's receipt written; r2's receipt records each
        with its legacy class."""
        studio = self.studio
        rels = (DEMO, BRIEF, KICKOFF, NOTES)
        uids = {rel: studio.uid(rel) for rel in rels}
        records = {rel: (studio.marker(rel) if rel == DEMO else studio.sidecar(rel)).read_bytes() for rel in rels}
        r1 = {path.name: path.read_bytes() for path in (self.root / RECEIPTS / "r1").iterdir()}
        indexed = set(index_rows(self.root))
        data = studio.manifest()
        data["batch"]["run"] = "r2"
        proc = studio.apply(data)
        self.assertEqual(proc.returncode, 0, f"r2 did not adopt r1's records:\n{proc.stdout[-2500:]}")
        self.assertEqual({rel: studio.uid(rel) for rel in rels}, uids, "r2 changed a uid")
        self.assertEqual(set(index_rows(self.root)), indexed, "r2 minted a record")
        self.assertEqual({rel: (studio.marker(rel) if rel == DEMO else studio.sidecar(rel)).read_bytes()
                          for rel in rels}, records, "r2 rewrote a record it found current")
        self.assertEqual({path.name: path.read_bytes() for path in (self.root / RECEIPTS / "r1").iterdir()}, r1,
                         "r2 wrote into r1's receipt")
        for line in studio.lines("entries.jsonl", run="r2"):
            with self.subTest(path=line["path"]):
                self.assertEqual((line["legacy"]["class"], line["legacy"]["disposition"]), ("current", "preserve"))

    # -- phase 4: the refresh half (AC6's third sentence) --------------------- #
    # (Here, in the class the spec names, not at the end of the file: a second class of this name there would shadow
    # this one and drop its tests.)

    def test_a_refresh_cures_a_line_ending_rewrite_in_the_sidecar_the_entry_and_the_row_together(self):
        """An editor rewrites a source's line endings. One refresh puts the new hash and size into the sidecar and the
        entry together, then the index row through the real --only; the scope comes from the receipt (the sidecar
        holds none); the creator stays, the editor is who ran it; the journal gains one row; the baseline stays; no
        re-baseline is written (verify reports the drift until one is)."""
        studio, uid = self.studio, self.studio.uid(NOTES)
        (self.root / NOTES).write_bytes(b"notes\r\n")
        baseline = studio.receipt("baseline.json").read_bytes()
        journal_before, attempts_before = len(journal_rows(self.root)), len(studio.lines("attempts.jsonl"))
        proc = studio.refresh(uid=uid, executive="orpheus")
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-800:])
        new_hash = hashlib.sha256(b"notes\r\n").hexdigest()
        sidecar, entry, row = front_of(studio.sidecar(NOTES)), front_of(studio.entry(NOTES)), index_rows(self.root)[uid]
        self.assertEqual((sidecar["source_hash"], entry["source_hash"], row["source_hash"]), (new_hash,) * 3,
                         "the refresh did not put the source's new hash into the sidecar, the entry and the row "
                         "together")
        self.assertEqual((sidecar["source_size_bytes"], entry["source_size_bytes"]), (7, 7))
        self.assertEqual((sidecar["modified_by"], entry["modified_by"], row["modified_by"]), ("orpheus",) * 3,
                         "the refresh did not stamp the executive who ran it as the editor of both files")
        self.assertEqual((sidecar["created_by"], entry["created_by"]), (APPLY_EXECUTIVE,) * 2,
                         "the refresh rewrote the creator")
        self.assertEqual((entry["extraction_scope"], row["extraction_scope"]), ("external", "external"),
                         "the refresh did not take the scope from the receipt")
        self.assertNotIn("extraction_scope", sidecar)
        self.assertEqual(studio.receipt("baseline.json").read_bytes(), baseline, "a refresh rewrote baseline.json")
        rows = journal_rows(self.root)[journal_before:]
        self.assertEqual([(row["action"], row["executive"], row["target_uid"]) for row in rows],
                         [("import_batch_refresh", "orpheus", uid)], "the journal did not gain exactly one row")
        attempts = studio.lines("attempts.jsonl")
        self.assertEqual(len(attempts), attempts_before + 1, "the refresh did not record exactly one attempt")
        self.assertEqual(attempts[-1]["command"], "refresh")
        self.assertFalse(studio.receipt("rebaselines.jsonl").exists(), "a plain refresh accepted the new bytes")
        self.assertIn("verify reports it until", proc.stdout, "the refresh did not say the source has drifted")

    def test_a_refresh_of_an_agreeing_record_writes_nothing_and_a_second_refresh_is_byte_identical(self):
        uid = self.studio.uid(NOTES)
        before = tree_bytes(self.root)
        proc = self.studio.refresh(uid=uid)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertEqual(tree_bytes(self.root), before, "a refresh of a record whose pair, row and receipt agree "
                         "wrote: " + "; ".join(tree_difference(before, tree_bytes(self.root))[:6]))
        self.assertIn("refresh: nothing to do", proc.stdout)
        (self.root / NOTES).write_bytes(b"notes\r\n")
        self.assertEqual(self.studio.refresh(uid=uid).returncode, 0)
        before = tree_bytes(self.root)
        proc = self.studio.refresh(uid=uid)
        self.assertEqual(tree_bytes(self.root), before, "a second refresh was not byte-identical: "
                         + "; ".join(tree_difference(before, tree_bytes(self.root))[:6]))
        self.assertIn("refresh: nothing to do", proc.stdout)

    def test_a_refresh_touches_only_the_record_it_names(self):
        """The spec's second refresh control: a refresh that touches every entry. Two sources drift; refreshing one
        leaves the other's pair as it was, byte and mtime."""
        (self.root / NOTES).write_bytes(b"notes\r\n")
        (self.root / KICKOFF).write_bytes(b"Subject: kickoff\r\n\r\nhello\r\n")
        kept = {path: (path.read_bytes(), path.stat().st_mtime_ns)
                for path in (self.studio.sidecar(KICKOFF), self.studio.entry(KICKOFF))}
        proc = self.studio.refresh(uid=self.studio.uid(NOTES))
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        for path, state in kept.items():
            with self.subTest(file=path.name):
                self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), state,
                                 "the refresh of one record touched another")
        self.assertEqual(front_of(self.studio.sidecar(NOTES))["source_hash"], hashlib.sha256(b"notes\r\n").hexdigest())

    def test_a_refresh_renders_from_the_sidecar_and_the_entry_is_derived_only(self):
        """A hand edit of the entry is replaced from the sidecar; an edit of the sidecar, the authority, reaches the
        entry and the index row."""
        studio, uid = self.studio, self.studio.uid(BRIEF)
        entry = studio.entry(BRIEF)
        entry.write_text(entry.read_text(encoding="utf-8").replace('description: "Quarterly brief"',
                                                                   'description: "edited by hand"'), encoding="utf-8")
        self.assertEqual(studio.refresh(uid=uid).returncode, 0)
        self.assertEqual(front_of(entry)["description"], "Quarterly brief",
                         "a hand edit of the derived entry survived a refresh")
        sidecar = studio.sidecar(BRIEF)
        sidecar.write_text(sidecar.read_text(encoding="utf-8").replace(
            'description: "Quarterly brief"', 'description: "Quarterly brief, as the sidecar says"'), encoding="utf-8")
        self.assertEqual(studio.refresh(uid=uid).returncode, 0)
        self.assertEqual((front_of(entry)["description"], index_rows(self.root)[uid]["description"]),
                         ("Quarterly brief, as the sidecar says",) * 2,
                         "the refresh did not take the description from the sidecar")

    def test_a_refresh_needs_an_executive_and_refuses_what_it_cannot_refresh(self):
        """Phase 5 (Talos T110's ruling on records no run holds) changes two cases: the walker-imported record is no
        longer refused (it is refreshed; its own tests below), and a uid that nothing records is refused scope-unknown,
        not no-receipt (refresh looked in its entry and its index row and neither says its scope)."""
        studio = self.studio
        cases = (
            (dict(uid=studio.uid(NOTES), executive=None), "command", "--executive", "executive-unresolved"),
            (dict(uid=studio.record_uid, executive=None), "command", "--executive", "executive-unresolved"),
            (dict(uid="0f0f0f0f0f0f"), "command", "--uid", "scope-unknown"),
            (dict(uid=studio.uid(DEMO)), "command", "--uid", "not-a-file"),
        )
        for kwargs, entry, key, cause in cases:
            with self.subTest(cause=cause, uid=kwargs.get("uid")):
                before = tree_bytes(self.root)
                proc = studio.refresh(**kwargs)
                self.assertEqual(tree_bytes(self.root), before)
                self.assertEqual(proc.returncode, 1, proc.stdout[-1000:] + proc.stderr[-500:])
                self.assertIn(f"REFUSED: {entry} key {key}: {cause}:", proc.stdout)

    # -- phase 5, part 1: a record no import run holds (Talos T110's ruling) ---- #

    def make_pre_l1_record(self):
        """The fixture's walker-imported record (charter.md, held by no run) given the scope a pre-L1 walker wrote,
        `external`, in its entry and, through the real --only, its index row."""
        studio, uid = self.studio, self.studio.record_uid
        entry = studio.entry("projects/records/charter.md")
        text = entry.read_text(encoding="utf-8")
        self.assertEqual(text.count("extraction_scope: private\n"), 1, "the fixture's walker entry changed shape")
        entry.write_text(text.replace("extraction_scope: private\n", "extraction_scope: external\n"), encoding="utf-8")
        self.assertEqual(run_indexer(self.root, "--only", uid).returncode, 0)
        self.assertEqual(index_rows(self.root)[uid]["extraction_scope"], "external")
        return uid, entry

    def test_a_record_no_run_holds_is_refreshed_with_the_scope_its_entry_carries(self):
        """The record's scope is its existing entry's, never a silent change and never the private default; the pair
        writer's bytes are written; no receipt is written (there is no run); the journal gains one row; a second
        refresh is byte-identical."""
        studio = self.studio
        uid, entry = self.make_pre_l1_record()
        (self.root / "projects/records/charter.md").write_text("# Charter, revised\n", encoding="utf-8")
        receipts = {rel: value for rel, value in files_only(tree_bytes(self.root)).items() if rel.startswith(RECEIPTS)}
        journal_before = len(journal_rows(self.root))
        proc = studio.refresh(uid=uid, executive="orpheus")
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-800:])
        self.assertEqual((front_of(entry)["extraction_scope"], index_rows(self.root)[uid]["extraction_scope"]),
                         ("external", "external"), "the refresh did not keep the scope the record's entry carried")
        sidecar = studio.sidecar("projects/records/charter.md")
        new_hash = hashlib.sha256(b"# Charter, revised\n").hexdigest()
        self.assertEqual((front_of(sidecar)["source_hash"], front_of(entry)["source_hash"]), (new_hash, new_hash))
        self.assertEqual({rel: value for rel, value in files_only(tree_bytes(self.root)).items()
                          if rel.startswith(RECEIPTS)}, receipts, "a refresh of a record no run holds wrote a receipt")
        rows = journal_rows(self.root)[journal_before:]
        self.assertEqual([(row["action"], row["target_uid"], row["executive"], row["run_uid"]) for row in rows],
                         [("import_batch_refresh", uid, "orpheus", "no-import-run")],
                         "the refresh of a record no run holds did not journal the pair it wrote, once")
        before = tree_bytes(self.root)
        self.assertEqual(studio.refresh(uid=uid, executive="orpheus").returncode, 0)
        self.assertEqual(tree_bytes(self.root), before, "a second refresh of a record no run holds wrote")

    def test_a_record_whose_entry_is_gone_takes_the_scope_its_index_row_carries(self):
        studio = self.studio
        uid, entry = self.make_pre_l1_record()
        entry.unlink()
        proc = studio.refresh(uid=uid)
        self.assertEqual(proc.returncode, 0, "the index row's scope was not taken for a record whose entry is gone:\n"
                                             f"{proc.stdout[-1500:]}")
        self.assertEqual(front_of(studio.entry("projects/records/charter.md"))["extraction_scope"], "external")

    def test_a_record_whose_scope_no_place_says_is_refused_scope_unknown(self):
        studio = self.studio
        uid, entry = self.make_pre_l1_record()
        # The walker wrote the records folder's mirror without the targeted refresh; the indexer refuses a removal
        # while a derivation input changed outside it, so that mirror is refreshed first, as an operator would.
        self.assertEqual(run_indexer(self.root, "--only", studio.records_folder_uid).returncode, 0)
        entry.unlink()
        self.assertEqual(run_indexer(self.root, "--remove", uid).returncode, 0)
        before = tree_bytes(self.root)
        proc = studio.refresh(uid=uid)
        self.assertEqual(tree_bytes(self.root), before, "a refresh with no scope to take wrote")
        self.assertEqual(proc.returncode, 1, proc.stdout[-1500:])
        self.assertIn("REFUSED: command key --uid: scope-unknown:", proc.stdout,
                      "a record whose scope no place says was not refused scope-unknown")
        self.assertIn(entry.relative_to(self.root).as_posix(), proc.stdout)
        self.assertIn("vault/00-index.jsonl", proc.stdout)

    def test_a_rebaseline_of_a_record_no_run_holds_is_refused_no_receipt(self):
        studio = self.studio
        (self.root / "projects/records/charter.md").write_text("# Charter, revised\n", encoding="utf-8")
        before = tree_bytes(self.root)
        proc = studio.refresh(uid=studio.record_uid, rebaseline=True, reason="the charter was revised")
        self.assertEqual(tree_bytes(self.root), before, "a re-baseline of a record no run holds wrote")
        self.assertEqual(proc.returncode, 1, proc.stdout[-1500:])
        self.assertIn("REFUSED: command key --uid: no-receipt:", proc.stdout)
        self.assertIn("no accepted value", proc.stdout)

    def test_a_refresh_by_manifest_refreshes_each_finished_file_and_applies_no_edit(self):
        studio = self.studio
        (self.root / NOTES).write_bytes(b"notes\r\n")
        (self.root / KICKOFF).write_bytes(b"Subject: kickoff\r\n\r\nhello\r\n")
        proc = studio.refresh(data=studio.manifest())
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        for rel in (NOTES, KICKOFF):
            self.assertTrue(any(line.startswith("  refreshed") and f" {rel}  uid=" in line
                                for line in proc.stdout.splitlines()), f"{rel} was not refreshed:\n{proc.stdout}")
        self.assertIn(f"  skipped     folder {DEMO}", proc.stdout)
        data = studio.manifest()
        data["files"][0]["description"] = "Quarterly brief, edited in the manifest"
        before = tree_bytes(self.root)
        proc = studio.refresh(data=data)
        self.assertEqual(tree_bytes(self.root), before, "refresh applied a manifest edit")
        self.assertEqual(proc.returncode, 1)
        self.assertIn(f"REFUSED: files[0] ({BRIEF}) key description: amendment-pending:", proc.stdout)

    # -- phase 5, part 0: Talos T110's refresh mutants -------------------------- #

    def test_a_stale_index_row_whose_source_hash_alone_differs_is_reindexed(self):
        """MF4: a refresh whose pair was written but whose --only was refused (the vault folder unwritable) leaves the
        row stale in its source_hash alone (a same-size edit, the same day, the same editor). The next refresh
        re-indexes it, `reindexed`; once the row agrees, a refresh leaves it alone."""
        studio, uid = self.studio, self.studio.uid(NOTES)
        (self.root / NOTES).write_bytes(b"Notes\n")
        vault = self.root / "vault"
        os.chmod(vault, 0o555)
        self.addCleanup(os.chmod, vault, 0o755)
        try:
            failed = studio.refresh(uid=uid)
        finally:
            os.chmod(vault, 0o755)
        self.assertEqual(failed.returncode, 1, failed.stdout[-1500:])
        entry, row = front_of(studio.entry(NOTES)), index_rows(self.root)[uid]
        fields = ("title", "description", "owner", "source_hash", "hash_function", "source_size_bytes",
                  "extraction_scope", "modified", "modified_by")
        stale = [key for key in fields if str(row.get(key)) != str(entry.get(key))]
        self.assertEqual(stale, ["source_hash"], f"the fixture's row is not stale in its source hash alone: {stale}")
        proc = studio.refresh(uid=uid)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertTrue(any(line.startswith("  reindexed") and f" {NOTES}  uid=" in line
                            for line in proc.stdout.splitlines()),
                        f"a row whose source hash alone was stale was not re-indexed:\n{proc.stdout[-1500:]}")
        self.assertEqual(index_rows(self.root)[uid]["source_hash"], entry["source_hash"])
        before = tree_bytes(self.root)
        self.assertEqual(studio.refresh(uid=uid).returncode, 0)
        self.assertEqual(tree_bytes(self.root), before, "a row that agrees was refreshed again")

    def test_a_sidecar_of_another_uid_is_not_refreshed_as_the_runs_record(self):
        """MF8: a sidecar planted at the run's path with a uid the receipt does not record is refused, naming both
        uids, and nothing is written."""
        studio, uid = self.studio, self.studio.uid(NOTES)
        foreign = "0badc0ffee00" if uid != "0badc0ffee00" else "0badc0ffee01"
        with quiet():
            self.walker.write_sidecar(studio.sidecar(NOTES), foreign, "notes.txt", "../notes.txt", NOTES, 6,
                                      FIXED_ISO, "ab" * 32, "sha256", "f6e5d4c3b2a1", owner=TOOL_OWNER)
        before = tree_bytes(self.root)
        proc = studio.refresh(uid=uid)
        self.assertEqual(tree_bytes(self.root), before, "a sidecar of another uid was refreshed as the run's record")
        self.assertEqual(proc.returncode, 1, proc.stdout[-1500:])
        self.assertIn(f"REFUSED: files[2] ({NOTES}) key source: not-the-runs-record:", proc.stdout)
        self.assertTrue(foreign in proc.stdout and uid in proc.stdout, "the refusal does not name both uids")

    def test_a_uid_two_runs_record_is_refused_by_uid_and_refreshed_by_manifest(self):
        """MF9: two runs' receipts record one uid. `--uid` refuses, naming both runs; `--manifest` of one run
        refreshes it through that run."""
        studio, uid = self.studio, self.studio.uid(NOTES)
        shutil.copytree(self.root / RECEIPTS / "r1", self.root / RECEIPTS / "r2")
        (self.root / NOTES).write_bytes(b"notes\r\n")
        before = tree_bytes(self.root)
        proc = studio.refresh(uid=uid)
        self.assertEqual(tree_bytes(self.root), before, "a uid two runs record was refreshed through one of them")
        self.assertEqual(proc.returncode, 1, proc.stdout[-1500:])
        self.assertIn("REFUSED: command key --uid: ambiguous-record:", proc.stdout)
        self.assertTrue("r1" in proc.stdout and "r2" in proc.stdout, "the refusal does not name both runs")
        proc = studio.refresh(data=studio.manifest())
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertEqual(front_of(studio.sidecar(NOTES))["source_hash"], hashlib.sha256(b"notes\r\n").hexdigest())


PRINCIPAL, SECOND_PRINCIPAL, AGENT_PRINCIPAL = "3f58b5c5", "3f58b5c7", "3f58b5c6"
#: Owners a YAML 1.1 reader retypes when they are written bare (Metis G152 1570): a bool word, null, an octal-looking integer, a date.
RETYPED_OWNERS = ("false", "null", "00123456", "2026-10-09")


def plant_principal(root: Path, uid: str, *, cls: str = "human", status: str = "active") -> None:
    """A `type: principal` entry in vault/files, as L4's resolver reads it (lib/import_owner.active_human_principals)."""
    files = root / "vault" / "files"
    files.mkdir(parents=True, exist_ok=True)
    (files / f"{uid}.md").write_text(
        f"---\nuid: '{uid}'\ntype: principal\nprincipal_class: {cls}\nname: person-{uid}\nstatus: {status}\nstate: active\n---\n\nA principal.\n",
        encoding="utf-8")


class NoToolDefaultsStandInForADecision(ApplyCase):
    """AC3, the apply half. A written record's owner is the manifest's, else the executive (L4's principal resolver
    has not landed, so plan and apply keep phase 2's owner-unresolved refusal), never import-walker-<version>; its
    scope is private unless the entry declares another; a scope outside the private names is refused at apply, naming
    every such entry, unless --confirm-public is given. apply needs --executive (ruling 3)."""

    def records(self):
        for rel in (BRIEF, KICKOFF, NOTES):
            yield rel, self.studio.sidecar(rel), self.studio.entry(rel)
        for rel in (DEMO, EMAILS):
            yield rel, self.studio.marker(rel), self.studio.entry(rel)

    def test_the_owner_is_the_manifests_in_the_sidecar_the_entry_and_the_row_never_the_tool(self):
        rows = index_rows(self.root)
        for rel, holder, entry in self.records():
            owner = APPLY_EXECUTIVE if rel == EMAILS else "alex"
            uid = self.studio.uid(rel)
            with self.subTest(record=rel):
                self.assertEqual((front_of(holder)["owner"], front_of(entry)["owner"], rows[uid]["owner"]),
                                 (owner,) * 3, f"the owner {rel} carries is not {owner}")
                for front in (front_of(holder), front_of(entry), rows[uid]):
                    self.assertEqual((front["created_by"], front["modified_by"]), (APPLY_EXECUTIVE,) * 2)
                text = holder.read_text(encoding="utf-8") + entry.read_text(encoding="utf-8") + json.dumps(rows[uid])
                self.assertNotIn("import-walker", text, f"a tool is stamped on {rel}")

    def test_without_a_manifest_owner_the_owner_is_the_executive(self):
        studio = ApplyStudio(self, self.walker)
        data = studio.manifest()
        del data["batch"]["owner"]
        self.assertEqual(studio.apply(data, executive="orpheus").returncode, 0)
        self.assertEqual(front_of(studio.sidecar(BRIEF))["owner"], "orpheus")

    def test_an_amendment_to_a_public_scope_needs_the_confirm(self):
        """MX4 (Talos T110's mutant): AC3's confirm covers every entry apply would WRITE with a scope outside the
        private names, an amendment as much as a create; the public entry apply would leave unchanged needs none."""
        data = self.studio.manifest()
        data["files"][1]["scope"] = "external"
        before = tree_bytes(self.root)
        proc = self.studio.apply(data, confirm=False)
        self.assertEqual(tree_bytes(self.root), before,
                         "an amendment to a public scope was written without --confirm-public")
        self.assertEqual(proc.returncode, 1, proc.stdout[-1500:])
        self.assertIn(f"REFUSED: files[1] ({KICKOFF}) key scope: confirm-public-required:", proc.stdout)
        self.assertNotIn(f"files[2] ({NOTES})", proc.stdout, "an unchanged public entry was asked to be confirmed")
        proc = self.studio.apply(data, confirm=True)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertEqual(front_of(self.studio.entry(KICKOFF))["extraction_scope"], "external")

    def test_the_scope_is_private_unless_declared_in_the_entry_the_row_and_the_receipt(self):
        rows = index_rows(self.root)
        for rel, scope in ((BRIEF, "private"), (KICKOFF, "private"), (NOTES, "external"), (DEMO, "private")):
            with self.subTest(record=rel):
                self.assertEqual(front_of(self.studio.entry(rel))["extraction_scope"], scope)
                self.assertEqual(rows[self.studio.uid(rel)]["extraction_scope"], scope)
        self.assertNotIn("extraction_scope", front_of(self.studio.sidecar(NOTES)),
                         "the sidecar gained a scope field (the spec adds none)")
        scopes = {line["path"]: line["metadata"]["scope"] for line in self.studio.lines("entries.jsonl")}
        self.assertEqual(scopes[NOTES], "external", "the receipt does not hold the resolved scope by value")

    def test_a_public_scope_is_refused_without_confirm_naming_every_such_entry_and_written_with_it(self):
        studio = ApplyStudio(self, self.walker)
        data = studio.manifest()
        data["files"][0]["scope"] = "internal"
        before = tree_bytes(studio.root)
        proc = studio.apply(data, confirm=False)
        self.assertEqual(tree_bytes(studio.root), before, "an unconfirmed public entry was written")
        self.assertEqual(proc.returncode, 1, f"apply without --confirm-public did not refuse:\n{proc.stdout[-1500:]}")
        for entry in (f"files[0] ({BRIEF})", f"files[2] ({NOTES})"):
            self.assertIn(f"REFUSED: {entry} key scope: confirm-public-required:", proc.stdout,
                          f"the refusal does not name {entry}")
        proc = studio.apply(data, confirm=True)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertEqual(front_of(studio.entry(BRIEF))["extraction_scope"], "internal")

    def test_apply_without_an_executive_or_with_a_tool_as_executive_is_refused(self):
        studio = ApplyStudio(self, self.walker)
        for executive, cause in ((None, "executive-unresolved"), ("import-walker-v1.0.6", "executive-is-the-tool")):
            with self.subTest(executive=executive):
                before = tree_bytes(studio.root)
                proc = studio.apply(executive=executive)
                self.assertEqual(tree_bytes(studio.root), before)
                self.assertEqual(proc.returncode, 1, f"apply ran without a usable executive ({cause})")
                self.assertIn(f"REFUSED: command key --executive: {cause}:", proc.stdout,
                              f"apply did not refuse by name for want of a usable executive ({cause}): "
                              f"{proc.stdout[-800:]}{proc.stderr[-800:]}")

    # -- AC3 on L4's resolver (f015339dfa76; Metis G152 1570, 1597): the owner is the manifest's, else the executive named, else the Studio's sole active human
    # principal, else a refusal that names the cure; never a tool. The actor (created_by, modified_by, the receipt's executive) is the executive named, else that
    # same principal. The owner keeps its exact string on every YAML surface. Each test builds its own Studio: this class applies the fixture manifest in setUp. -- #

    def held(self, studio):
        """(rel, the pair's sidecar or marker, its entry) for every record apply wrote."""
        for rel in (BRIEF, KICKOFF, NOTES):
            yield rel, studio.sidecar(rel), studio.entry(rel)
        for rel in (DEMO, EMAILS):
            yield rel, studio.marker(rel), studio.entry(rel)

    def no_owner(self, studio):
        data = studio.manifest()
        del data["batch"]["owner"]
        return data

    def test_with_no_owner_and_no_executive_the_sole_human_principal_is_the_owner_on_every_surface(self):
        studio = ApplyStudio(self, self.walker)
        plant_principal(studio.root, PRINCIPAL)
        data = self.no_owner(studio)
        planned = studio.plan(data)
        self.assertEqual(planned.returncode, 0, f"plan refused for want of an owner with a sole human principal:\n{planned.stdout[-1500:]}")
        self.assertIn(plan_line("create", "file", NOTES, PRINCIPAL, "principal", "external", "entry"), planned.stdout.splitlines(),
                      "the plan does not show the principal as the owner")
        proc = studio.apply(data, executive=None)
        self.assertEqual(proc.returncode, 0, f"apply without an owner or an executive did not use the principal:\n{proc.stdout[-2000:]}{proc.stderr[-800:]}")
        rows = index_rows(studio.root)
        for rel, holder, entry in self.held(studio):
            uid = studio.uid(rel)
            with self.subTest(record=rel):
                for front in (front_of(holder), front_of(entry), rows[uid]):
                    self.assertEqual((front["owner"], front["created_by"], front["modified_by"]), (PRINCIPAL,) * 3,
                                     f"{rel} does not carry the principal as owner and actor")
        (attempt,) = studio.lines("attempts.jsonl")
        self.assertEqual(attempt["executive"], PRINCIPAL, "the receipt's executive is not the principal the run was attributed to")
        self.assertIn(f"executive {PRINCIPAL}", proc.stdout)

    def test_refresh_and_verify_resolve_the_same_principal(self):
        studio = ApplyStudio(self, self.walker)
        plant_principal(studio.root, PRINCIPAL)
        data = self.no_owner(studio)
        self.assertEqual(studio.apply(data, executive=None).returncode, 0)
        refreshed = studio.refresh(data=data, executive=None)
        self.assertEqual(refreshed.returncode, 0, f"refresh without an executive did not use the principal:\n{refreshed.stdout[-1500:]}")
        proc, _report = studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify did not resolve the principal as the owner:\n{proc.stdout[-1500:]}")

    def test_two_active_humans_are_refused_naming_both_and_nothing_is_written(self):
        studio = ApplyStudio(self, self.walker)
        plant_principal(studio.root, PRINCIPAL)
        plant_principal(studio.root, SECOND_PRINCIPAL)
        data = self.no_owner(studio)
        before = tree_bytes(studio.root)
        planned = studio.plan(data)
        self.assertEqual(planned.returncode, 1, f"plan guessed between two active humans:\n{planned.stdout[-1500:]}")
        self.assertIn("REFUSED: batch key owner: owner-unresolved:", planned.stdout)
        self.assertTrue(PRINCIPAL in planned.stdout and SECOND_PRINCIPAL in planned.stdout,
                        f"the refusal does not name both humans:\n{planned.stdout[-1500:]}")
        proc = studio.apply(data, executive=None)
        self.assertEqual(proc.returncode, 1, "apply attributed a run to one of two active humans")
        self.assertIn("REFUSED: command key --executive: executive-unresolved:", proc.stdout)
        self.assertEqual(tree_bytes(studio.root), before, "a run with two active humans and no owner wrote")

    def test_an_agent_principal_or_a_retired_human_is_not_the_principal(self):
        studio = ApplyStudio(self, self.walker)
        plant_principal(studio.root, AGENT_PRINCIPAL, cls="agent-executive")
        plant_principal(studio.root, PRINCIPAL, status="retired")
        planned = studio.plan(self.no_owner(studio))
        self.assertEqual(planned.returncode, 1, f"an agent principal or a retired human was taken for the Studio's principal:\n{planned.stdout[-1500:]}")
        self.assertIn("REFUSED: batch key owner: owner-unresolved:", planned.stdout)

    def test_the_executive_beats_the_principal_and_the_manifests_owner_beats_both(self):
        studio = ApplyStudio(self, self.walker)
        plant_principal(studio.root, PRINCIPAL)
        proc = studio.apply(self.no_owner(studio), executive="orpheus")
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        self.assertEqual(front_of(studio.sidecar(BRIEF))["owner"], "orpheus", "the principal beat the executive the run named")
        self.assertEqual(front_of(studio.sidecar(BRIEF))["created_by"], "orpheus")
        other = ApplyStudio(self, self.walker)
        plant_principal(other.root, PRINCIPAL)
        proc = other.apply(other.manifest(), executive=None)
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        brief = front_of(other.sidecar(BRIEF))
        self.assertEqual((brief["owner"], brief["created_by"], brief["modified_by"]), ("alex", PRINCIPAL, PRINCIPAL),
                         "the owner is the manifest's and the actor the principal when the run names no executive")

    def test_an_owner_a_yaml_reader_would_retype_keeps_its_exact_string_on_every_surface(self):
        for value in RETYPED_OWNERS:
            with self.subTest(owner=value):
                studio = ApplyStudio(self, self.walker)
                data = studio.manifest()
                data["batch"]["owner"] = value
                proc = studio.apply(data, executive=value)
                self.assertEqual(proc.returncode, 0, f"apply refused or failed for the owner {value!r}:\n{proc.stdout[-1500:]}{proc.stderr[-800:]}")
                rows = index_rows(studio.root)
                for rel, holder, entry in self.held(studio):
                    uid = studio.uid(rel)
                    for where, front in (("holder", front_of(holder)), ("entry", front_of(entry)), ("index row", rows[uid])):
                        got = (front["owner"], front["created_by"], front["modified_by"])
                        self.assertEqual(got, (value,) * 3,
                                         f"the owner {value!r} did not keep its string in the {where} of {rel}: read back {got!r}")
                checked, _report = studio.verify(data)
                self.assertEqual(checked.returncode, 0, f"verify failed the exact-string owner {value!r}:\n{checked.stdout[-1500:]}")

    def test_the_pair_writers_scalar_helper_quotes_what_a_yaml_reader_would_retype(self):
        import yaml
        pair = load_pair()
        for value in RETYPED_OWNERS + ("yes", "off", "~", "0x1f", "1_000", "1e3", "0o17"):
            with self.subTest(value=value):
                text = pair._bare_or_quoted(value, json.dumps)
                self.assertEqual(yaml.safe_load("v: " + text)["v"], value, f"{value!r} is written as {text!r}, which a YAML reader retypes")
        for value in ("alex", "talos", PRINCIPAL, "acme.team", "external"):
            with self.subTest(ordinary=value):
                self.assertEqual(pair._bare_or_quoted(value, json.dumps), value, f"an ordinary name {value!r} moved its bytes")


class SourceBytesAreCheckedAgainstTheReceipt(ApplyCase):
    """AC7, its write half (phase 4): the re-baseline lifecycle. A source's accepted bytes are its plain sha256 in the
    receipt (the baseline's, or its latest re-baseline's), which sees an edit the stored stable-identifier hash cannot.
    `refresh --rebaseline --reason` is the one way drifted bytes become the accepted value: one rebaselines.jsonl line,
    baseline.json untouched; a declared expected sha256 is reconciled in the same command through an amendment line,
    and a re-baseline that would keep the old expectation is refused naming both values.

    THE VERIFY HALF (phase 5, at the end of this class): verify reports the changed-bytes, unchanged-identifier
    fixture; a drifted source is reported until the re-baseline; the explicit-hash fixture verifies against H1 and
    prints H0 then H1; `verify --receipt` with the original manifest deleted compares against the amended description;
    with the controls verify-uses-stored-hash and receipt-keeps-only-the-digest."""

    def test_the_plain_sha256_sees_an_office_edit_the_stored_identifier_hash_does_not(self):
        studio = ApplyStudio(self, self.walker)
        terms = f"{DEMO}/terms.docx"
        (studio.root / terms).write_bytes(docx_with_identifier("urn:acme:terms", "first draft"))
        data = studio.manifest()
        data["files"].append({"source": terms, "description": "Terms"})
        self.assertEqual(studio.apply(data).returncode, 0)
        stored = front_of(studio.sidecar(terms))
        self.assertEqual(stored["hash_function"], "stable-id", "the fixture is not an identifier-hashed Office file")
        (studio.root / terms).write_bytes(docx_with_identifier("urn:acme:terms", "signed and changed"))
        self.assertEqual(self.walker.compute_hash(studio.root / terms), (stored["source_hash"], "stable-id"),
                         "the stored hash moved: the fixture does not show what the stored hash cannot see")
        accepted = {line["path"]: line["plain_sha256"] for line in studio.lines("entries.jsonl")}[terms]
        now = hashlib.sha256((studio.root / terms).read_bytes()).hexdigest()
        self.assertNotEqual(now, accepted, "the receipt's plain sha256 does not see the edit")
        baseline = studio.receipt("baseline.json").read_bytes()
        proc = studio.refresh(uid=studio.uid(terms), rebaseline=True, reason="the counterparty re-sent signed terms")
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:] + proc.stderr[-800:])
        lines = studio.lines("rebaselines.jsonl")
        self.assertEqual([(line["path"], line["old_plain_sha256"], line["new_plain_sha256"]) for line in lines],
                         [(terms, accepted, now)], "the re-baseline did not see the edit the stable identifier hides")
        self.assertEqual(studio.receipt("baseline.json").read_bytes(), baseline, "the re-baseline rewrote baseline.json")

    def test_a_rebaseline_needs_a_reason(self):
        (self.root / NOTES).write_bytes(b"notes\r\n")
        before = tree_bytes(self.root)
        for reason in (None, "   "):
            with self.subTest(reason=reason):
                proc = self.studio.refresh(uid=self.studio.uid(NOTES), rebaseline=True, reason=reason)
                self.assertEqual(tree_bytes(self.root), before, "a re-baseline without a reason wrote")
                self.assertEqual(proc.returncode, 1)
                self.assertIn("REFUSED: command key --reason: rebaseline-reason-required:", proc.stdout)
        proc = self.studio.refresh(uid=self.studio.uid(NOTES), reason="no rebaseline asked for")
        self.assertEqual(proc.returncode, 2, "--reason without --rebaseline is not a usage error")
        self.assertEqual(tree_bytes(self.root), before)

    def test_a_rebaseline_appends_one_line_leaves_the_baseline_and_a_repeat_writes_nothing(self):
        studio, uid = self.studio, self.studio.uid(NOTES)
        accepted = {line["path"]: line["plain_sha256"] for line in studio.lines("entries.jsonl")}[NOTES]
        baseline = studio.receipt("baseline.json").read_bytes()
        (self.root / NOTES).write_bytes(b"notes\r\n")
        proc = studio.refresh(uid=uid, rebaseline=True, reason="the editor rewrote the line endings")
        self.assertEqual(proc.returncode, 0, proc.stdout[-1500:])
        lines = studio.lines("rebaselines.jsonl")
        self.assertEqual(len(lines), 1, "the re-baseline appended no rebaselines.jsonl line, or more than one")
        line = lines[0]
        self.assertEqual((line["path"], line["uid"], line["old_plain_sha256"], line["new_plain_sha256"],
                          line["executive"], line["reason"]),
                         (NOTES, uid, accepted, hashlib.sha256(b"notes\r\n").hexdigest(), APPLY_EXECUTIVE,
                          "the editor rewrote the line endings"))
        self.assertTrue(line.get("at"), "the re-baseline line has no time")
        self.assertEqual(studio.receipt("baseline.json").read_bytes(), baseline, "the re-baseline rewrote baseline.json")
        self.assertEqual(front_of(studio.sidecar(NOTES))["source_hash"], line["new_plain_sha256"],
                         "the re-baseline did not refresh the pair in the same command")
        before = tree_bytes(self.root)
        proc = studio.refresh(uid=uid, rebaseline=True, reason="the editor rewrote the line endings")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(tree_bytes(self.root), before, "a repeated re-baseline wrote: "
                         + "; ".join(tree_difference(before, tree_bytes(self.root))[:6]))

    def test_a_rebaseline_of_a_declared_expectation_is_refused_until_the_amended_manifest_carries_it(self):
        """The spec's explicit-hash fixture: the manifest declares H0; the bytes become H1. Re-baselining while the
        entry still declares H0 is refused naming the entry and both values (by --uid; and by --manifest, whose whole
        validation refuses the mismatch); with the manifest amended to H1 the same command appends the re-baseline and
        an amendment line recording H0 and H1 and the new manifest's sha256; the baseline keeps H0 as history."""
        studio = self.studio
        h0 = hashlib.sha256(studio.brief_bytes).hexdigest()
        new_bytes = docx_bytes("Quarterly brief, re-sent")
        h1 = hashlib.sha256(new_bytes).hexdigest()
        (self.root / BRIEF).write_bytes(new_bytes)
        before = tree_bytes(self.root)
        reason = "the partner re-sent the brief"
        proc = studio.refresh(uid=studio.uid(BRIEF), rebaseline=True, reason=reason)
        self.assertEqual(tree_bytes(self.root), before, "a re-baseline left the declared expectation stale")
        self.assertEqual(proc.returncode, 1, proc.stdout[-1500:])
        self.assertIn(f"REFUSED: files[0] ({BRIEF}) key sha256: rebaseline-expectation-stale:", proc.stdout)
        self.assertTrue(h0 in proc.stdout and h1 in proc.stdout, "the refusal does not name both values")
        proc = studio.refresh(data=studio.manifest(), rebaseline=True, reason=reason)
        self.assertEqual(tree_bytes(self.root), before)
        self.assertEqual(proc.returncode, 1)
        self.assertIn(f"REFUSED: files[0] ({BRIEF}) key sha256: sha256-mismatch:", proc.stdout)
        self.assertTrue(h0 in proc.stdout and h1 in proc.stdout)
        amended = studio.manifest()
        amended["files"][0]["sha256"] = h1
        proc = studio.refresh(data=amended, rebaseline=True, reason=reason)
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
        self.assertEqual([(line["path"], line["new_plain_sha256"]) for line in studio.lines("rebaselines.jsonl")],
                         [(BRIEF, h1)])
        lines = studio.lines("amendments.jsonl")
        self.assertTrue(lines, "the reconciled expectation has no amendment line")
        item = lines[-1]["entries"][0]
        self.assertEqual((item["path"], item["previous_expected_sha256"], item["expected_sha256"]), (BRIEF, h0, h1))
        self.assertEqual(lines[-1]["manifest_sha256"], hashlib.sha256(studio.manifest_path.read_bytes()).hexdigest())
        baseline = json.loads(studio.receipt("baseline.json").read_text(encoding="utf-8"))
        self.assertEqual({line["path"]: line["expected_sha256"] for line in baseline["entries"]}[BRIEF], h0,
                         "the baseline no longer holds the original expectation")
        self.assertIn(f"  unchanged file   {BRIEF}", studio.plan(amended).stdout,
                      "the reconciled expectation is not the approved one")
        before = tree_bytes(self.root)
        self.assertEqual(studio.refresh(data=amended, rebaseline=True, reason=reason).returncode, 0)
        self.assertEqual(tree_bytes(self.root), before, "a repeated reconcile wrote")

    # -- phase 5: the verify half ------------------------------------------------ #

    def test_verify_reports_a_changed_source_until_it_is_rebaselined(self):
        """AC6's last clause: a plain refresh of drifted bytes re-renders the pair and leaves verify reporting "source
        changed since baseline", naming the file; the re-baseline clears it."""
        studio = self.studio
        (self.root / NOTES).write_bytes(b"notes\r\n")
        self.assertEqual(studio.refresh(uid=studio.uid(NOTES)).returncode, 0)
        before = tree_bytes(self.root)
        proc, report = studio.verify()
        self.assertEqual(tree_bytes(self.root), before, "verify wrote")
        self.assertEqual(proc.returncode, 1, proc.stdout[-2000:])
        self.assertTrue(any("source changed since baseline" in detail and NOTES in detail
                            for detail in findings_of(report, "source-bytes-are-accepted")),
                        f"verify did not report the source changed since baseline:\n{proc.stdout[-2000:]}")
        self.assertEqual(studio.refresh(uid=studio.uid(NOTES), rebaseline=True, reason="line endings").returncode, 0)
        proc, report = studio.verify()
        self.assertEqual(proc.returncode, 0, f"verify did not pass after the re-baseline:\n{proc.stdout[-2500:]}")

    def test_verify_sees_an_office_edit_the_stored_identifier_hash_hides(self):
        studio = ApplyStudio(self, self.walker)
        terms = f"{DEMO}/terms.docx"
        (studio.root / terms).write_bytes(docx_with_identifier("urn:acme:terms", "first draft"))
        data = studio.manifest()
        data["files"].append({"source": terms, "description": "Terms"})
        self.assertEqual(studio.apply(data).returncode, 0)
        self.assertEqual(studio.verify(data)[0].returncode, 0)
        (studio.root / terms).write_bytes(docx_with_identifier("urn:acme:terms", "signed and changed"))
        proc, report = studio.verify(data)
        self.assertEqual(proc.returncode, 1, "verify did not see the edit the stable identifier hides:\n" + proc.stdout[-1500:])
        self.assertTrue(any("source changed since baseline" in detail and terms in detail
                            for detail in findings_of(report, "source-bytes-are-accepted")),
                        "verify did not see the edit the stable identifier hides")

    def test_verify_after_a_reconciled_rebaseline_passes_and_prints_the_history(self):
        """The spec's explicit-hash fixture, the verify half: H0 declared; the bytes become H1; verify fails (the bytes
        are neither the accepted value nor the expectation); the re-baseline with the amended manifest; verify against
        H1 passes and prints H0 then H1."""
        studio = self.studio
        h0 = hashlib.sha256(studio.brief_bytes).hexdigest()
        new_bytes = docx_bytes("Quarterly brief, re-sent")
        h1 = hashlib.sha256(new_bytes).hexdigest()
        (self.root / BRIEF).write_bytes(new_bytes)
        proc, report = studio.verify(receipt="r1")
        self.assertEqual(proc.returncode, 1)
        details = findings_of(report, "source-bytes-are-accepted")
        self.assertTrue(any("source changed since baseline" in detail for detail in details))
        self.assertTrue(any("not its expected sha256" in detail for detail in details),
                        "verify did not hold the source to its declared expected sha256")
        amended = studio.manifest()
        amended["files"][0]["sha256"] = h1
        self.assertEqual(studio.refresh(data=amended, rebaseline=True, reason="re-sent").returncode, 0)
        proc, report = studio.verify(amended)
        self.assertEqual(proc.returncode, 0, f"verify against H1 did not pass:\n{proc.stdout[-2500:]}")
        self.assertEqual(report["history"][BRIEF], {"plain_sha256": [h0, h1], "expected_sha256": [h0, h1]})
        self.assertIn(f"verify: history {BRIEF}: plain sha256 {h0} then {h1}; expected sha256 {h0} then {h1}",
                      proc.stdout, "verify does not print the history H0 then H1")

    def test_the_receipt_form_holds_the_sidecar_to_the_amended_description_with_the_manifest_deleted(self):
        """AC7: after an accepted description edit, `verify --receipt` with the original manifest deleted compares
        against the amended description and reports a sidecar that still holds the old one."""
        studio = self.studio
        data = studio.manifest()
        data["files"][1]["description"] = "Kickoff email, first reply"
        self.assertEqual(studio.apply(data).returncode, 0)
        studio.rewrite_pair(KICKOFF, sidecar_only=True, description="Kickoff email from the partner")
        studio.manifest_path.unlink()
        before = tree_bytes(self.root)
        proc, report = studio.verify(receipt="r1")
        self.assertEqual(tree_bytes(self.root), before, "verify wrote")
        self.assertEqual(proc.returncode, 1, proc.stdout[-1500:])
        self.assertIn("the sidecar's description is 'Kickoff email from the partner'; the approved record says "
                      "'Kickoff email, first reply'", "\n".join(findings_of(report, "metadata-matches-the-approved-record")),
                      "the receipt-only verify did not hold the sidecar to the amended description")


def check_of(report: dict, name: str) -> dict:
    return next(check for check in report["checks"] if check["id"] == name)


def findings_of(report, name: str) -> list:
    """The finding details of one check (an empty list when verify printed no report)."""
    if not report:
        return []
    return [item["detail"] for item in check_of(report, name)["findings"]]


def verdict_of(report: dict) -> tuple:
    """The verdict and every check's status and findings, but for the two checks of the manifest itself (the receipt
    form reports them not applicable): what the two forms of verify must agree on."""
    return (report["verdict"], report["entries_checked"],
            sorted((check["id"], check["status"], tuple(item["detail"] for item in check["findings"]))
                   for check in report["checks"] if check["id"] not in ("entry-is-imported", "manifest-is-applied")))


class VerifyIsReadOnlyDeterministicAndHonest(ApplyCase):
    """AC8. `verify <manifest>` (or `--receipt <run>`) prints one JSON object with each check's id, severity, the
    entries it covered and its evidence, exits 0 only when no ERROR was found and at least one entry was checked, and
    writes nothing (a byte snapshot proves it). Each check has a planted-defect fixture here and a control that turns
    it silent. The central fixture is a writer that drops the same description, tag and relation from the sidecar, the
    entry and the index row alike: every pairwise check passes and the approved-record check fails."""

    def assert_fails(self, name: str, phrase: str, data=None, receipt=None, message=None):
        before = tree_bytes(self.root)
        proc, report = self.studio.verify(data, receipt=receipt)
        self.assertEqual(tree_bytes(self.root), before, "verify wrote")
        self.assertIsNotNone(report, f"verify printed no report:\n{proc.stdout[-1500:]}{proc.stderr[-800:]}")
        self.assertEqual(proc.returncode, 1, f"verify passed a planted defect ({name}):\n{proc.stdout[-2500:]}")
        details = findings_of(report, name)
        self.assertTrue(any(phrase in detail for detail in details),
                        message or f"the check {name} did not report {phrase!r}: {details}")
        self.assertEqual(check_of(report, name)["status"], "fail")
        return report

    def test_a_clean_run_passes_writes_nothing_and_prints_the_same_bytes_twice(self):
        before = tree_bytes(self.root)
        first, report = self.studio.verify()
        second, _ = self.studio.verify()
        self.assertEqual(tree_bytes(self.root), before, "verify wrote: "
                         + "; ".join(tree_difference(before, tree_bytes(self.root))[:6]))
        self.assertEqual(first.returncode, 0, first.stdout[-3000:])
        self.assertEqual((report["verdict"], report["entries_checked"], report["errors"]), ("pass", 4, 0))
        for check in report["checks"]:
            with self.subTest(check=check["id"]):
                self.assertTrue(check["evidence"] or check["covered"], f"{check['id']} says nothing of what it did")
                if check["severity"] == "ERROR":
                    self.assertEqual(check["status"], "pass")
        self.assertEqual({check["id"] for check in report["checks"] if check["status"] == "not-built"}, set(),
                         "a check of verify is still not built (phase 8 builds the last, contact-scan)")
        self.assertEqual(check_of(report, "contact-scan")["severity"], "ERROR",
                         "AC11's contact-scan check is not built (phase 8 builds it)")
        self.assertEqual(check_of(report, "folder-vocabulary")["severity"], "ERROR",
                         "AC10's folder-vocabulary check is not built (phase 7 builds it)")
        self.assertEqual(check_of(report, "legacy-disposition")["severity"], "ERROR",
                         "AC14's legacy-disposition check is not built (phase 6 builds it)")
        for check in report["checks"]:
            if check["status"] == "not-built":
                self.assertEqual(check["severity"], "INFO")
                self.assertIn("did not", check["evidence"][0], "a check not built reads as if it had run")
        self.assertEqual(first.stdout, second.stdout, "two runs of verify printed different output")
        proc, receipt_report = self.studio.verify(receipt="r1")
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
        self.assertEqual(verdict_of(receipt_report), verdict_of(report),
                         "the receipt form's verdict is not the manifest form's")
        self.assertEqual(tree_bytes(self.root), before)

    def test_zero_entries_checked_is_a_refusal_never_a_pass(self):
        run = self.root / RECEIPTS / "empty"
        run.mkdir()
        (run / "baseline.json").write_text('{"entries": []}\n', encoding="utf-8")
        before = tree_bytes(self.root)
        proc, report = self.studio.verify(receipt="empty")
        self.assertEqual(tree_bytes(self.root), before)
        self.assertEqual(proc.returncode, 1, "verify passed with nothing checked")
        self.assertEqual((report["verdict"], report["entries_checked"]), ("refused", 0))
        self.assertIn("zero checked is never a pass", proc.stdout)

    def test_a_writer_that_drops_the_same_metadata_from_every_copy_fails_only_the_approved_record_check(self):
        """The spec's consistent-wrong-metadata fixture: one description, one tag and one relation dropped from the
        sidecar, the entry and the index row alike. Every pairwise comparison passes; the approved record catches it."""
        self.studio.rewrite_pair(KICKOFF, description="", tags=["acme"], relations=[])
        report = self.assert_fails("metadata-matches-the-approved-record", "description",
                                   message="the approved-record check did not catch a writer that drops the same "
                                           "metadata from every copy")
        for pairwise in ("sidecar-and-entry-agree", "entry-and-row-agree"):
            self.assertEqual(check_of(report, pairwise)["status"], "pass",
                             f"{pairwise} failed: the fixture is not consistent across the copies")
        details = "\n".join(findings_of(report, "metadata-matches-the-approved-record"))
        for copy in ("sidecar", "entry", "index row"):
            for field in ("description", "tags", "relations"):
                self.assertIn(f"the {copy}'s {field} is", details, f"the {copy}'s {field} was not named")

    def test_an_entry_and_a_stale_row_that_disagree_beyond_the_uid_are_reported(self):
        studio, uid = self.studio, self.studio.uid(NOTES)
        (self.root / NOTES).write_bytes(b"Notes\n")
        vault = self.root / "vault"
        os.chmod(vault, 0o555)
        self.addCleanup(os.chmod, vault, 0o755)
        try:
            self.assertEqual(studio.refresh(uid=uid).returncode, 1)
        finally:
            os.chmod(vault, 0o755)
        self.assert_fails("entry-and-row-agree", "disagree on source_hash",
                          message="verify did not see an index row that disagrees with its entry")

    def test_a_sidecar_and_an_entry_that_disagree_are_reported(self):
        entry = self.studio.entry(BRIEF)
        text = entry.read_text(encoding="utf-8")
        self.assertEqual(text.count('title: "brief.docx"\n'), 1)
        entry.write_text(text.replace('title: "brief.docx"\n', 'title: "brief, retitled"\n'), encoding="utf-8")
        self.assert_fails("sidecar-and-entry-agree", "disagree on title",
                          message="verify did not see a sidecar and an entry that disagree")

    def test_a_record_missing_from_full_text_search_is_reported(self):
        import sqlite3
        uid = self.studio.uid(BRIEF)
        db = sqlite3.connect(str(self.root / "vault" / "00-index.sqlite"))
        db.execute("DELETE FROM entries_fts WHERE uid = ?", (uid,))
        db.commit()
        db.close()
        self.assert_fails("row-in-sqlite-found-by-title", "full-text search by its title",
                          message="verify did not see a record its title search cannot find")

    def test_a_missing_edge_is_reported(self):
        import sqlite3
        uid = self.studio.uid(KICKOFF)
        db = sqlite3.connect(str(self.root / "vault" / "00-index.sqlite"))
        db.execute("DELETE FROM edges WHERE src_uid = ? AND rel = 'replies-to'", (uid,))
        db.commit()
        db.close()
        self.assert_fails("edges-exist", "replies-to", message="verify did not see a relation edge missing")

    def test_a_folder_chain_that_breaks_is_reported(self):
        studio = self.studio
        for uid in (studio.records_folder_uid, studio.record_uid):
            self.assertEqual(run_indexer(self.root, "--only", uid).returncode, 0)
        self.assertEqual(run_indexer(self.root, "--remove", studio.records_folder_uid).returncode, 0)
        self.assert_fails("folder-chains-to-a-root", "breaks at", message="verify did not see a folder chain break")

    def test_a_tool_owner_and_an_unconfirmed_public_scope_are_reported(self):
        self.studio.rewrite_pair(BRIEF, owner="import-walker-v1.0.6")
        attempts = self.studio.receipt("attempts.jsonl")
        text = attempts.read_text(encoding="utf-8")
        self.assertEqual(text.count('"confirm_public": true'), 1)
        attempts.write_text(text.replace('"confirm_public": true', '"confirm_public": false'), encoding="utf-8")
        report = self.assert_fails("owner-and-scope-are-decisions", "owner is the tool",
                                   message="verify did not see the tool as an owner")
        self.assertTrue(any(NOTES in detail and "--confirm-public" in detail
                            for detail in findings_of(report, "owner-and-scope-are-decisions")),
                        "verify did not see a public scope without its confirm")

    def test_a_new_file_the_walker_would_ingest_is_reported(self):
        (self.root / DEMO / "stray.txt").write_text("stray\n", encoding="utf-8")
        self.assert_fails("ingest-finds-nothing-new", "stray.txt",
                          message="verify did not see a file the walker's ingest would add")

    def test_a_broken_seal_is_reported(self):
        index = self.root / "vault" / "00-index.jsonl"
        with index.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"uid": "0f0f0f0f0f0f", "type": "document"}) + "\n")
        self.assert_fails("seal-intact", "seal check refuses", message="verify did not see the seal broken")

    def test_a_run_that_never_completed_is_reported(self):
        self.studio.receipt("baseline.json").unlink()
        self.assert_fails("run-is-complete", "never completed", receipt="r1",
                          message="verify did not see a run with no baseline")

    def test_the_manifest_form_names_an_entry_not_imported_and_an_edit_not_applied(self):
        """The manifest form's own two checks, and the receipt form unmoved by an edited manifest (AC7: it gives the
        verdict the manifest the run applied gave)."""
        _proc, clean = self.studio.verify()
        added = f"{DEMO}/extra.txt"
        (self.root / added).write_text("extra\n", encoding="utf-8")
        data = self.studio.manifest()
        data["files"].append({"source": added, "description": "Not applied yet"})
        self.assert_fails("entry-is-imported", added, data=data,
                          message="verify did not name a manifest entry the run has not imported")
        (self.root / added).unlink()
        data = self.studio.manifest()
        data["files"][1]["description"] = "Kickoff email, first reply"
        self.assert_fails("manifest-is-applied", "description", data=data,
                          message="verify did not name a manifest edit not applied")
        proc, receipt_report = self.studio.verify(receipt="r1")
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
        self.assertEqual(verdict_of(receipt_report), verdict_of(clean),
                         "the receipt form's verdict moved with an edited manifest")

    def test_the_receipt_form_gives_the_manifest_forms_verdict_on_a_defect_and_without_the_manifest(self):
        self.studio.rewrite_pair(KICKOFF, description="")
        _proc, by_manifest = self.studio.verify()
        _proc, by_receipt = self.studio.verify(receipt="r1")
        self.assertIsNotNone(by_manifest, "verify printed no report")
        self.assertIsNotNone(by_receipt, "verify --receipt printed no report")
        self.assertEqual(by_manifest["verdict"], "fail")
        self.assertEqual(verdict_of(by_receipt), verdict_of(by_manifest),
                         "the receipt form's verdict is not the manifest form's on a defect")
        self.studio.manifest_path.unlink()
        _proc, without = self.studio.verify(receipt="r1")
        self.assertEqual(verdict_of(without), verdict_of(by_manifest),
                         "the receipt form's verdict moved when the manifest was deleted")

    # -- phase 6, part 0: Talos T110's verify mutants (mutants_i5.py) ----------- #

    def test_an_accepted_hash_that_differs_after_its_eighth_character_is_reported(self):
        """MZ1: the receipt's accepted plain sha256 tampered after its eighth character, the source unchanged."""
        entries = self.studio.receipt("entries.jsonl")
        real = next(line for line in json_lines(entries) if line["path"] == NOTES)["plain_sha256"]
        tampered = real[:8] + ("0" if real[8] != "0" else "1") + real[9:]
        text = entries.read_text(encoding="utf-8")
        self.assertEqual(text.count(real), 1)
        entries.write_text(text.replace(real, tampered), encoding="utf-8")
        self.assert_fails("source-bytes-are-accepted", f"source changed since baseline: {NOTES}",
                          message="verify compared the accepted hash on less than all of it")

    def test_an_entry_or_a_row_whose_scope_is_not_the_approved_one_is_reported(self):
        """MZ3: the entry's extraction_scope hand-edited while the sidecar and the receipt agree; then the row's (the
        edited entry indexed, the entry put back)."""
        studio = self.studio
        entry = studio.entry(NOTES)
        text = entry.read_text(encoding="utf-8")
        self.assertEqual(text.count("extraction_scope: external\n"), 1)
        entry.write_text(text.replace("extraction_scope: external\n", "extraction_scope: internal\n"), encoding="utf-8")
        self.assert_fails("metadata-matches-the-approved-record",
                          "the entry's extraction_scope is 'internal'; approved 'external'",
                          message="verify did not compare the entry's scope with the approved one")
        self.assertEqual(run_indexer(self.root, "--only", studio.uid(NOTES)).returncode, 0)
        entry.write_text(text, encoding="utf-8")
        self.assert_fails("metadata-matches-the-approved-record",
                          "the index row's extraction_scope is 'internal'; approved 'external'",
                          message="verify did not compare the row's scope with the approved one")

    def test_a_row_whose_description_alone_differs_from_the_entry_is_reported(self):
        """MZ6: the row indexed from a hand-edited description, the entry then put back."""
        studio = self.studio
        entry = studio.entry(BRIEF)
        text = entry.read_text(encoding="utf-8")
        self.assertEqual(text.count('description: "Quarterly brief"\n'), 1)
        entry.write_text(text.replace('description: "Quarterly brief"\n',
                                      'description: "Quarterly brief, indexed stale"\n'), encoding="utf-8")
        self.assertEqual(run_indexer(self.root, "--only", studio.uid(BRIEF)).returncode, 0)
        entry.write_text(text, encoding="utf-8")
        self.assert_fails("entry-and-row-agree",
                          "disagree on description: 'Quarterly brief' and 'Quarterly brief, indexed stale'",
                          message="verify did not compare the row's description with the entry's")


# --------------------------------------------------------------------------- #
# The comparison harness (CLI)                                                 #
# --------------------------------------------------------------------------- #

def _plant(walker, plant: str) -> None:
    """Change THIS checkout's run only, so the comparison has a difference to report."""
    if plant == "owner":
        walker.TOOL_VERSION = walker.TOOL_VERSION + "-planted"
    elif plant == "body":
        walker._url_quote_path = lambda p: urllib.parse.quote(str(p), safe="")
    else:
        raise SystemExit(f"unknown plant {plant!r}; known: owner, body")


def _arg(argv, flag, default=None):
    return argv[argv.index(flag) + 1] if flag in argv else default


def _pair_run(argv) -> int:
    """One scenario with one tree's walker, in this process; writes the raw snapshot as JSON."""
    tools = Path(_arg(argv, "--tools")).resolve()
    scenario = _arg(argv, "--scenario")
    workdir = Path(_arg(argv, "--workdir"))
    walker = load_walker(tools, name="tropo_import_walker_pair_run")
    if _arg(argv, "--plant"):
        _plant(walker, _arg(argv, "--plant"))
    studio, mount = build_scenario(walker, scenario, workdir)
    with deterministic(walker), quiet():
        run_scenario(walker, scenario, studio, mount)
    Path(_arg(argv, "--out")).write_text(json.dumps({
        "snapshot": snapshot({"studio": studio, "mount": mount}),
        "names": {str(studio): "<STUDIO>", **({str(mount): "<MOUNT>"} if mount else {})},
        "walker": str(tools / "tropo-import-walker.py"),
        "walker_sha256": hashlib.sha256((tools / "tropo-import-walker.py").read_bytes()).hexdigest(),
    }), encoding="utf-8")
    return 0


def _compare(argv) -> int:
    base = Path(_arg(argv, "--base")).resolve()
    head = Path(_arg(argv, "--head", str(REPO))).resolve()
    plant = _arg(argv, "--plant")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    work = Path(tempfile.mkdtemp(prefix="pair-compare-")).resolve()
    print(f"comparison: base {base}\n            head {head}{'  (planted: ' + plant + ')' if plant else ''}")
    runs = {}
    try:
        for scenario in SCENARIOS:
            for side, tree in (("base", base), ("head", head)):
                run_dir = work / "run"  # the same absolute paths for both sides
                shutil.rmtree(run_dir, ignore_errors=True)
                out = work / f"{scenario}.{side}.json"
                command = [sys.executable, "-B", str(Path(__file__).resolve()), "--pair-run",
                           "--tools", str(tree / "vault" / "tools"), "--scenario", scenario,
                           "--workdir", str(run_dir), "--out", str(out)]
                if plant and side == "head":
                    command += ["--plant", plant]
                proc = subprocess.run(command, cwd=str(work), env=env, capture_output=True, text=True)
                if proc.returncode != 0:
                    print(proc.stdout[-2000:] + proc.stderr[-4000:])
                    print(f"RUN FAILED: {scenario} on {side} (exit {proc.returncode})")
                    return 2
                data = json.loads(out.read_text(encoding="utf-8"))
                runs[(scenario, side)] = artifacts(data["snapshot"], data["names"])
                if scenario == SCENARIOS[0]:
                    print(f"  {side} walker sha256 {data['walker_sha256'][:16]}")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    bad = 0
    print("\nBASE -> HEAD, per scenario (each artifact byte for byte; uids named by role)")
    for scenario in SCENARIOS:
        before, after = runs[(scenario, "base")], runs[(scenario, "head")]
        found = compare_runs(before, after)
        required = required_differences(scenario)
        counts = collections.Counter(kind for kind, _ in set(before) | set(after))
        changed = {(kind, role) for kind, role, _ in found}
        same = collections.Counter(kind for kind, role in set(before) & set(after) if (kind, role) not in changed)
        print(f"[{scenario}] artifacts {dict(sorted(counts.items()))}; byte-identical {dict(sorted(same.items()))}")
        for difference in found:
            if difference in required:
                print(f"  REQUIRED   {difference[0]} {difference[1]} [{difference[2]}]: {required[difference]}")
            else:
                bad += 1
                print(f"  UNEXPECTED {difference[0]} {difference[1]} [{difference[2]}]")
        for difference in sorted(set(required) - set(found)):
            bad += 1
            print(f"  MISSING    {difference[0]} {difference[1]} [{difference[2]}]: {required[difference]}")

    print("\nPATH AGAINST PATH, on each side (sidecars, entries, markers, mirrors, index rows, sources)")
    for side in ("base", "head"):
        for group, members in GROUPS.items():
            first, *others = members
            for other in others:
                diffs = compare_runs(runs[(first, side)], runs[(other, side)], PAIR_KINDS)
                if not diffs:
                    print(f"  {side} {group}: {other} == {first}")
                    continue
                if side == "head" and group in RAISED_GROUPS:
                    label = "RAISED    "
                elif side == "head":
                    label = "UNEQUAL   "
                    bad += 1
                else:
                    label = "today     "
                print(f"  {label}{side} {group}: {other} != {first} at {len(diffs)} point(s)")
                for kind, role, key in diffs:
                    print(f"      {kind} {role} [{key}]")
    for group, why in RAISED_GROUPS.items():
        print(f"  RAISED {group}: {why}")
    print(f"\nVERDICT: {'PASS' if not bad else 'FAIL'} ({bad} unexpected, missing or unequal)")
    return 0 if not bad else 1


def _measure_golden(argv) -> int:
    """Measure the goldens with a checkout AT THE BASE and write them, with their provenance, into --out.

    Each scenario of GOLDEN_SCENARIOS runs in its own subprocess with the base tree's walker (this file's --pair-run,
    so the fixture and the runner are this file's), and its artifacts are written as this file normalises them.
    Refuses a checkout that is not at BASE_COMMIT or whose vault/tools is not clean. Verifies every file it writes.
    """
    from datetime import datetime, timezone
    base = Path(_arg(argv, "--base")).resolve()
    out_dir = Path(_arg(argv, "--out", str(FIXTURES))).resolve()
    commit = subprocess.run(["git", "-C", str(base), "rev-parse", "HEAD"], capture_output=True, text=True)
    if commit.returncode != 0 or commit.stdout.strip() != BASE_COMMIT:
        print(f"REFUSED: {base} is at {commit.stdout.strip() or '?'}, not the base {BASE_COMMIT}")
        return 2
    dirty = subprocess.run(["git", "-C", str(base), "status", "--porcelain", "--", "vault/tools"],
                           capture_output=True, text=True).stdout
    if dirty.strip():
        print(f"REFUSED: {base}/vault/tools is not clean:\n{dirty}")
        return 2
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="pair-golden-")).resolve()
    files = {}
    try:
        for scenario in GOLDEN_SCENARIOS:
            run_dir = work / "run"
            shutil.rmtree(run_dir, ignore_errors=True)
            out = work / f"{scenario}.json"
            proc = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--pair-run", "--tools",
                 str(base / "vault" / "tools"), "--scenario", scenario, "--workdir", str(run_dir), "--out", str(out)],
                cwd=str(work), env=env, capture_output=True, text=True)
            if proc.returncode != 0:
                print(proc.stdout[-2000:] + proc.stderr[-4000:])
                print(f"RUN FAILED: {scenario} (exit {proc.returncode})")
                return 2
            data = json.loads(out.read_text(encoding="utf-8"))
            found = artifacts(data["snapshot"], data["names"])
            raw = serialise_artifacts(scenario, found)
            target = out_dir / golden_name(scenario)
            target.write_bytes(raw)
            if target.read_bytes() != raw:
                print(f"WRITE FAILED: {target} does not hold what was written")
                return 2
            files[target.name] = {
                "scenario": scenario,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "artifacts": dict(sorted(collections.Counter(kind for kind, _ in found).items())),
                "base_walker_sha256": data["walker_sha256"],
            }
            print(f"measured {scenario}: {target.name} sha256 {files[target.name]['sha256'][:16]} "
                  f"artifacts {files[target.name]['artifacts']}")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    provenance = {
        "what": "The bytes the walker's create paths that importer v2 phase 1 must not move (create-sidecar and "
                "ingest, in-tree and mounted as tropo-folder runs them) wrote AT THE BASE, for this file's fixed "
                "fixture: six source files, fixed mtimes, uids and clock, a sealed index (f0150d693472 AC2, AC12).",
        "measured_at_commit": BASE_COMMIT,
        "command": "env -u PYTHONPATH python3 -B vault/tools/tests/test_import_manifest_f0150d693472.py "
                   "--measure-golden --base <a clean checkout at measured_at_commit>",
        "run_from": "the root of a worktree of the importer v2 branch (the fixture, the runner and the "
                    "normalisation are that test file's; only the walker is the base's)",
        "normalisation": GOLDEN_NORMALISATION,
        "fixture_inputs_sha256": fixture_digest(),
        "files": files,
        "measured_by": "talos-t110 builder I1 (model: opus)",
        "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "remeasure_when": "never for a code change that must not move these bytes (that is what they catch). Only "
                          "when this test file's fixture inputs change (fixture_inputs_sha256 then fails by name): "
                          "re-run the command at measured_at_commit and replace every golden and this file together. "
                          "A later phase that moves these bytes on purpose (AC3: owner and scope) names each "
                          "difference it requires, as the comparison's REQUIRED table does; it does not re-measure "
                          "away a difference it did not mean.",
    }
    provenance_path = out_dir / GOLDEN_PROVENANCE_NAME
    provenance_raw = (json.dumps(provenance, indent=1, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")
    provenance_path.write_bytes(provenance_raw)
    if provenance_path.read_bytes() != provenance_raw:
        print(f"WRITE FAILED: {provenance_path}")
        return 2
    for name, entry in files.items():
        if hashlib.sha256((out_dir / name).read_bytes()).hexdigest() != entry["sha256"]:
            print(f"VERIFY FAILED: {name}")
            return 2
    print(f"wrote {len(files)} golden(s) and {provenance_path.name} in {out_dir}; each re-read and its sha256 checked")
    return 0


# --------------------------------------------------------------------------- #
# CONTROLS: each mutates the REAL file in place, proves its targets red BY      #
# ASSERTION with the named phrases, and restores the exact bytes (also on       #
# SIGTERM / SIGINT / SIGHUP), verified by sha256. The driver is the one in      #
# test_scalar_reader_decodes_escapes_f015e63ea47d.py.                           #
#   env -u PYTHONPATH python3 -B tests/test_import_manifest_f0150d693472.py --control NAME
# Exit 1 = CAUGHT; 0 = MISSED or VOID (never satisfied by a broken control).    #
# --------------------------------------------------------------------------- #

MODULE = "tests.test_import_manifest_f0150d693472"
_AC2 = f"{MODULE}.OnePairWriterOnEveryPath"
_AC5 = f"{MODULE}.FailureLeavesNoHalfPairAndResumes"

_WALKER = "tropo-import-walker.py"
_PAIR = "lib/import_pair.py"

#: The reconcile create branch's own pair writing, as it stood at the base (df7ff13cb): no description, no style
#: record, no index row, no member line.
_RECONCILE_OWN_WRITER = (
    "            source_hash, hash_function = compute_hash(source_path)\n"
    "            stat = source_path.stat()\n"
    "            mtime_iso = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')\n"
    "            uid = generate_uid()\n"
    "            write_sidecar(\n"
    "                sidecar_path=sidecar_path, uid=uid, source_filename=source_path.name,\n"
    "                source_path_rel=f'../{source_path.name}',\n"
    "                original_path=anchor_source_path(studio_root, source_path, mount_uid, mount_root),\n"
    "                size_bytes=stat.st_size, mtime_iso=mtime_iso, source_hash=source_hash,\n"
    "                hash_function=hash_function, folder_uid=folder_uid, owner=owner,\n"
    "            )\n"
    "            sidecar_rel = anchor_source_path(studio_root, sidecar_path, mount_uid, mount_root)\n"
    "            source_rel = anchor_source_path(studio_root, source_path, mount_uid, mount_root)\n"
    "            write_vault_projection(\n"
    "                studio_root=studio_root, uid=uid, sidecar_relpath=sidecar_rel, source_relpath=source_rel,\n"
    "                title=source_path.name, member_of_uid=folder_uid, source_filename=source_path.name,\n"
    "                source_size_bytes=stat.st_size, source_mtime=mtime_iso, source_hash=source_hash,\n"
    "                hash_function=hash_function, original_path=source_rel, mount_uid=mount_uid,\n"
    "                mount_relpath=mount_relative_path(mount_root, source_path), owner=owner,\n"
    "            )\n"
    "            event['target_uid'] = uid\n"
    "            event['hash_function'] = hash_function\n"
    "            event['after'] = {'path': source_rel, 'hash': source_hash}\n"
)

#: create-sidecar writing its pair through the walker's public writers, one after another (today's bytes, no pair
#: writer): the spy, not the bytes, is what must see it.
_CREATE_SIDECAR_OWN_WRITER = (
    "    _src = anchor_source_path(studio_root, source_path, mount_uid, mount_root)\n"
    "    _hash, _fn = compute_hash(source_path)\n"
    "    _st = source_path.stat()\n"
    "    _mt = datetime.fromtimestamp(_st.st_mtime, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')\n"
    "    _uid = generate_uid()\n"
    "    _desc = _extract_office_description(source_path) or ''\n"
    "    _styles, _skipped = _extract_import_styles(source_path)\n"
    "    write_sidecar(sidecar_path=sidecar_path, uid=_uid, source_filename=source_path.name,\n"
    "                  source_path_rel=f'../{source_path.name}', original_path=_src, size_bytes=_st.st_size,\n"
    "                  mtime_iso=_mt, source_hash=_hash, hash_function=_fn, folder_uid=folder_uid,\n"
    "                  description=_desc, original_styles=_styles, owner=owner)\n"
    "    write_vault_projection(studio_root=studio_root, uid=_uid,\n"
    "                           sidecar_relpath=anchor_source_path(studio_root, sidecar_path, mount_uid, mount_root),\n"
    "                           source_relpath=_src, title=source_path.name, member_of_uid=folder_uid,\n"
    "                           source_filename=source_path.name, source_size_bytes=_st.st_size, source_mtime=_mt,\n"
    "                           source_hash=_hash, hash_function=_fn, original_path=_src, description=_desc,\n"
    "                           original_styles=_styles, mount_uid=mount_uid,\n"
    "                           mount_relpath=mount_relative_path(mount_root, source_path), owner=owner)\n"
    "    append_projection_index_row(studio_root=studio_root, uid=_uid, title=source_path.name,\n"
    "                                member_of_uid=folder_uid, source_filename=source_path.name,\n"
    "                                source_relpath=_src, description=_desc, mount_uid=mount_uid,\n"
    "                                mount_relpath=mount_relative_path(mount_root, source_path), owner=owner)\n"
    "    if folder_mirror_action and folder_uid != TROPO_WORK_L0_UID:\n"
    "        rebuild_folder_mirror(\n"
    "            studio_root=studio_root, folder_uid=folder_uid, folder_name=parent_folder.name,\n"
    "            original_path=anchor_source_path(studio_root, parent_folder, mount_uid, mount_root),\n"
    "            folder_marker_path_rel=anchor_source_path(\n"
    "                studio_root, parent_folder / '.tropo-studio' / '.tropo-folder.md', mount_uid, mount_root))\n"
    "    created = _ImportedPair(_uid, _src, _hash, _fn, _styles, f'vault/files/{_uid}.md')\n"
)

#: The reconcile create branch's own folder resolution, as it stood at the base: the marker only.
_RECONCILE_OWN_FOLDER = (
    "                folder_mirror_action = None\n"
    "                marker_path = tropo_studio / '.tropo-folder.md'\n"
    "                if not marker_path.exists():\n"
    "                    folder_uid = generate_uid()\n"
    "                    write_folder_marker(\n"
    "                        parent_folder, folder_uid, parent_folder.name,\n"
    "                        anchor_source_path(studio_root, marker_path, mount_uid, mount_root)\n"
    "                        if mount_uid else anchor_source_path(studio_root, parent_folder, mount_uid, mount_root),\n"
    "                        parent_member=resolve_mirror_parent_member(\n"
    "                            parent_folder, studio_root, mount_uid, mount_root=mount_root\n"
    "                        ), owner=owner,\n"
    "                    )\n"
    "                else:\n"
    "                    fm = parse_frontmatter(marker_path)\n"
    "                    folder_uid = fm.get('uid', generate_uid())\n"
)

CONTROLS = {
    # AC2's named control: the reconcile path's own renderer comes back.
    "reconcile-path-keeps-its-own-writer": dict(
        file=_WALKER,
        old=("            created = _create_import_pair(\n"
             "                studio_root, source_path, sidecar_path, folder_uid, folder_mirror_action,\n"
             "                mount_uid=mount_uid, mount_root=mount_root, run_uid=run_uid, executive=executive, owner=owner,\n"
             "            )\n"
             "            event['target_uid'] = created.uid\n"
             "            event['hash_function'] = created.hash_function\n"
             "            event['after'] = {'path': created.source_rel, 'hash': created.source_hash}\n"),
        new=_RECONCILE_OWN_WRITER,
        tests=[f"{_AC2}.test_every_in_tree_path_writes_byte_identical_pairs_for_one_input",
               f"{_AC2}.test_no_description_is_missing_on_any_path"],
        phrases=["the identical-bytes assertion", "no description missing"]),
    # AC5's named control: the sidecar, then the entry, and no rollback.
    "write-sidecar-then-entry-without-rollback": dict(
        file=_PAIR,
        old=("    except BaseException as failure:\n"
             "        _discard([entry_tmp])\n"
             "        _roll_back(sidecar_path, prior, failure)\n"
             "        raise\n"),
        new=("    except BaseException as failure:\n"
             "        _discard([entry_tmp])\n"
             "        raise\n"),
        tests=[f"{_AC5}.test_a_failure_placing_the_entry_rolls_the_placed_sidecar_back"],
        phrases=["a sidecar without its entry: the placed sidecar was not rolled back"]),
    # The reconcile path's folder half: the marker only, no mirror (AC2 "shares the folder mirror").
    "reconcile-path-keeps-its-own-folder-writer": dict(
        file=_WALKER,
        old=("                folder_uid, folder_mirror_action = _ensure_import_folder(\n"
             "                    studio_root, parent_folder, mount_uid, mount_root, owner=owner)\n"),
        new=_RECONCILE_OWN_FOLDER,
        tests=[f"{_AC2}.test_every_in_tree_path_writes_byte_identical_pairs_for_one_input",
               f"{_AC2}.test_every_path_writes_the_folder_mirror_with_its_member_line_and_the_index_rows"],
        phrases=["the identical-bytes assertion", "no folder mirror: reconcile-apply wrote no mirror"]),
    # create-sidecar writes today's bytes without the pair writer: only the spy can see it.
    "create-sidecar-keeps-its-own-writer": dict(
        file=_WALKER,
        old=("    created = _create_import_pair(\n"
             "        studio_root, source_path, sidecar_path, folder_uid, folder_mirror_action,\n"
             "        mount_uid=mount_uid, mount_root=mount_root,\n"
             "        run_uid=args.run_uid or 'cli-standalone', executive=args.executive or 'cli-user', owner=owner,\n"
             "    )\n"),
        new=_CREATE_SIDECAR_OWN_WRITER,
        tests=[f"{_AC2}.test_each_create_path_writes_through_the_one_pair_writer"],
        phrases=["create-sidecar wrote a pair without the pair writer"]),
    # The order of the two renames.
    "entry-placed-before-sidecar": dict(
        file=_PAIR,
        old=("    try:\n"
             "        _place(sidecar_tmp, sidecar_path)\n"
             "    except BaseException:\n"
             "        _discard(staged)\n"
             "        raise\n"
             "    try:\n"
             "        _place(entry_tmp, entry)\n"
             "    except BaseException as failure:\n"
             "        _discard([entry_tmp])\n"
             "        _roll_back(sidecar_path, prior, failure)\n"
             "        raise\n"),
        new=("    try:\n"
             "        _place(entry_tmp, entry)\n"
             "    except BaseException:\n"
             "        _discard(staged)\n"
             "        raise\n"
             "    try:\n"
             "        _place(sidecar_tmp, sidecar_path)\n"
             "    except BaseException:\n"
             "        _discard([sidecar_tmp])\n"
             "        _remove(entry)\n"
             "        raise\n"),
        tests=[f"{_AC5}.test_the_sidecar_is_placed_before_the_entry"],
        phrases=["the entry was placed before its sidecar"]),
    # The index step of the pair writer.
    "no-index-step": dict(
        file=_PAIR,
        old=("    if route_row is not None:\n"
             "        indexed = index_entry(studio_root, meta, helpers, route_row)\n"),
        new=("    if False:\n"
             "        indexed = index_entry(studio_root, meta, helpers, route_row)\n"),
        tests=[f"{_AC2}.test_every_path_writes_the_folder_mirror_with_its_member_line_and_the_index_rows",
               f"{_AC5}.test_a_refused_index_row_leaves_the_pair_whole_and_is_reported_by_name"],
        phrases=["no index row: create-sidecar wrote no index row", "the refused index row of second.txt was not "
                 "reported"]),
    # The member line, the pair writer's last step.
    "no-member-line": dict(
        file=_PAIR,
        old=("    if member_line is not None:\n"
             "        member_line()\n"),
        new=("    if False:\n"
             "        member_line()\n"),
        tests=[f"{_AC2}.test_every_path_writes_the_folder_mirror_with_its_member_line_and_the_index_rows"],
        phrases=["no member line: the mirror of acme-notes does not list"]),
    # The entry located through governed_path, not a hard-coded bare-uid join.
    "entry-path-hard-coded": dict(
        file=_PAIR,
        old=("    found = governed_path.resolve_governed_path(uid, root, home=ENTRY_HOME)\n"
             "    if found is not None:\n"
             "        return root / Path(found).relative_to(root.resolve())\n"),
        new="",
        tests=[f"{_AC2}.test_an_existing_entry_under_a_slug_name_is_written_where_it_is"],
        phrases=["the entry was not written where its uid already lives"]),
    # The staged file's mode: mkstemp's 0o600 instead of an ordinary write's.
    "staged-with-mkstemp-mode": dict(
        file=_PAIR,
        old="            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)\n",
        new="            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)\n",
        tests=[f"{_AC5}.test_the_pair_keeps_the_ordinary_file_mode"],
        phrases=["the pair is not written with the mode an ordinary write gives"]),
    # A staged file that will never be placed is discarded.
    "staged-files-left-behind": dict(
        file=_PAIR,
        old=("    except BaseException:\n"
             "        _discard(staged)\n"
             "        raise\n"
             "    sidecar_tmp, entry_tmp = staged\n"),
        new=("    except BaseException:\n"
             "        raise\n"
             "    sidecar_tmp, entry_tmp = staged\n"),
        tests=[f"{_AC5}.test_an_unwritable_entry_home_leaves_no_half_pair_on_any_create_path"],
        phrases=["left a temporary file behind"]),
    # One field of the field set, dropped from the entry only (the one-dict claim).
    "entry-drops-the-description": dict(
        file=_PAIR,
        old=("description: {quote(meta['description'])}\n"
             "member_of:\n"),
        new=("description: {quote('')}\n"
             "member_of:\n"),
        tests=[f"{_AC2}.test_the_pair_writer_renders_todays_bytes_from_one_dict",
               f"{_AC2}.test_one_dict_feeds_both_files",
               f"{_AC2}.test_no_description_is_missing_on_any_path"],
        phrases=["the pair writer's entry is not today's bytes", "the sidecar and the entry disagree on description",
                 "no description missing"]),
    # ---- round 2: one for each pin of a mutant Talos T110 found surviving ---- #
    # The goldens: a value moved on every path at once (SW8, SW12), and a golden that is not its recorded bytes.
    "mounted-scope-is-private": dict(
        file=_WALKER,
        old="        tags=[], relations=[], scope=import_scope(mount_uid),\n",
        new="        tags=[], relations=[], scope='private',\n",
        tests=[f"{_AC2}.test_the_paths_that_must_not_move_write_the_bytes_measured_at_the_base"],
        phrases=["the bytes measured at the base moved: create-sidecar-mounted differs from its golden"]),
    "owner-is-not-the-tool": dict(
        file=_WALKER,
        old="        uid=uid, title=source_path.name, owner=owner, description=description,\n",
        new="        uid=uid, title=source_path.name, owner='cli-user', description=description,\n",
        tests=[f"{_AC2}.test_the_paths_that_must_not_move_write_the_bytes_measured_at_the_base"],
        phrases=["the bytes measured at the base moved: create-sidecar differs from its golden"]),
    "golden-altered": dict(
        file="tests/fixtures/import_pair_f0150d693472/create-sidecar-df7ff13cb.golden.json",
        old='"scenario": "create-sidecar"',
        new='"scenario": "create-sidecar-altered"',
        tests=[f"{_AC2}.test_the_paths_that_must_not_move_write_the_bytes_measured_at_the_base"],
        phrases=["golden altered: create-sidecar-df7ff13cb.golden.json"]),
    # SW13: the title in the one dict (the renderer's fallback hides it in the bytes).
    "title-not-the-file-name": dict(
        file=_WALKER,
        old="        uid=uid, title=source_path.name, owner=owner, description=description,\n",
        new="        uid=uid, title='', owner=owner, description=description,\n",
        tests=[f"{_AC2}.test_the_walker_passes_todays_values_in_the_one_dict"],
        phrases=["the walker passed values that are not today's"]),
    # SW3: the failed style extraction's journal row.
    "style-skip-not-journalled": dict(
        file=_WALKER,
        old="    if style_extraction_skipped_reason:\n        append_journal(studio_root, make_event(\n",
        new="    if False:\n        append_journal(studio_root, make_event(\n",
        tests=[f"{_AC2}.test_a_failed_style_extraction_is_journalled_on_every_path"],
        phrases=["the failed style extraction of broken.docx is not journalled on create-sidecar"]),
    # SW7: the Tropo Work hub is not a folder mirror.
    "hub-rebuilt-as-a-mirror": dict(
        file=_WALKER,
        old=("    if folder_mirror_action in ('authored', 'retro-filled', 'rebuilt-members') "
             "and folder_uid != TROPO_WORK_L0_UID:\n"),
        new="    if folder_mirror_action in ('authored', 'retro-filled', 'rebuilt-members'):\n",
        tests=[f"{_AC2}.test_the_tropo_work_hub_is_never_rebuilt_as_a_folder_mirror"],
        phrases=["rewritten as if it were a folder mirror"]),
    # SI1: the rollback puts a prior sidecar back.
    "rollback-discards-prior-bytes": dict(
        file=_PAIR,
        old="        if prior is None:\n            _remove(sidecar_path)\n",
        new="        if True:\n            _remove(sidecar_path)\n",
        tests=[f"{_AC5}.test_a_rolled_back_sidecar_gets_its_prior_bytes_back"],
        phrases=["its prior bytes were not put back"]),
    # SI2: a failed sidecar placement discards both staged files.
    "failed-sidecar-placement-leaves-staged-files": dict(
        file=_PAIR,
        old=("        _place(sidecar_tmp, sidecar_path)\n"
             "    except BaseException:\n"
             "        _discard(staged)\n"
             "        raise\n"),
        new=("        _place(sidecar_tmp, sidecar_path)\n"
             "    except BaseException:\n"
             "        raise\n"),
        tests=[f"{_AC5}.test_a_failure_placing_the_sidecar_leaves_no_staged_file"],
        phrases=["left a staged file behind after the sidecar could not be placed"]),
    # SI5: an indexed uid is not routed again.
    "indexed-uid-routed-again": dict(
        file=_PAIR,
        old=('                if isinstance(existing, dict) and existing.get("uid") == meta["uid"]:\n'
             "                    return None\n"),
        new=("                if False:\n"
             "                    return None\n"),
        tests=[f"{_AC2}.test_an_entry_the_index_already_has_is_not_routed_again"],
        phrases=["an entry the index already has was routed a second time"]),
    # SI6: a mounted record is not routed.
    "mounted-record-routed": dict(
        file=_PAIR,
        old=('    if meta["mount_uid"]:\n'
             "        return None\n"
             "    index_path = Path(studio_root) / INDEX_RELPATH\n"),
        new="    index_path = Path(studio_root) / INDEX_RELPATH\n",
        tests=[f"{_AC2}.test_a_mounted_record_is_never_routed_to_the_index"],
        phrases=["a mounted record was routed to the index by the walker"]),
    # SI7's behaviour. SI7 itself (the existence guard removed) is equivalent: opening the absent index raises an
    # OSError the scan already answers with None. This control inverts the guard instead, so the pin is seen to bite.
    "no-index-still-routes": dict(
        file=_PAIR,
        old="    if not index_path.exists():\n        return None\n",
        new="    if not index_path.exists():\n        return route_row(entry_index_row(meta, helpers))\n",
        tests=[f"{_AC2}.test_no_index_yet_means_no_row"],
        phrases=["no index yet, and the writer routed a row"]),
    # SI11: the one dict needs a uid.
    "uid-not-required": dict(
        file=_PAIR,
        old=('    if not values.get("uid"):\n'
             "        raise TypeError(\"pair_metadata() needs the record's uid\")\n"),
        new=("    if False:\n"
             "        raise TypeError(\"pair_metadata() needs the record's uid\")\n"),
        tests=[f"{_AC2}.test_a_record_without_a_uid_is_refused"],
        phrases=["a record without a uid was accepted into the one dict"]),
    # SI12: the router's answer reaches the caller.
    "index-answer-dropped": dict(
        file=_PAIR,
        old="        indexed = index_entry(studio_root, meta, helpers, route_row)\n",
        new="        index_entry(studio_root, meta, helpers, route_row)\n",
        tests=[f"{_AC2}.test_the_index_answer_reaches_the_caller"],
        phrases=["the router's answer did not reach the caller"]),
    # SI13: a value that needs quotes is quoted.
    "owner-never-quoted": dict(
        file=_PAIR,
        old="    return import_owner.yaml_scalar(text) if _TOKEN.fullmatch(text) else quote(text)\n",
        new="    return text\n",
        tests=[f"{_AC2}.test_an_owner_that_needs_quotes_round_trips_and_a_token_stays_bare"],
        phrases=["an owner that needs quotes was written bare"]),
    # SI14: each file is classified from its own source path.
    "sidecar-classified-from-the-entry-path": dict(
        file=_PAIR,
        old='        meta["sidecar_source_path"], {"type": "external-artifact", "source_hash": meta["source_hash"]})\n',
        new='        meta["source_path"], {"type": "external-artifact", "source_hash": meta["source_hash"]})\n',
        tests=[f"{_AC2}.test_each_file_is_classified_from_its_own_source_path"],
        phrases=["the sidecar was not classified from its own source path"]),
    # SI15: no title falls back to the source file name.
    "title-without-fallback": dict(
        file=_PAIR,
        old='    return meta["title"] or meta["source_filename"]\n',
        new='    return meta["title"]\n',
        tests=[f"{_AC2}.test_no_title_falls_back_to_the_source_file_name"],
        phrases=["did not fall back to the source file name"]),
    # SI16: a backtick in the title is an apostrophe in the sidecar's body.
    "sidecar-body-keeps-backticks": dict(
        file=_PAIR,
        old='    body_title = title.replace("\\n", " ").replace("`", "\'")\n    body_path',
        new='    body_title = title.replace("\\n", " ")\n    body_path',
        tests=[f"{_AC2}.test_a_backtick_in_a_title_is_an_apostrophe_in_the_sidecar_body_only"],
        phrases=["a backtick in the title reached the body"]),
    # SI18: an absent entry home is created.
    "entry-home-not-created": dict(
        file=_PAIR,
        old="    entry.parent.mkdir(parents=True, exist_ok=True)\n",
        new="    pass\n",
        tests=[f"{_AC2}.test_an_absent_entry_home_is_created"],
        phrases=["the entry's home was not created"]),
}

# ---- phase 2: AC1 and the plan side of AC3 ---- #
_AC1 = f"{MODULE}.ManifestIsValidatedWhole"
_BATCH = "tropo-import-batch.py"
_MANIFEST = "lib/import_manifest.py"


def _refused(cause: str) -> str:
    return f"plan did not refuse ({cause})"


def _unnamed(cause: str) -> str:
    return f"the refusal ({cause}) does not name its entry and key"


CONTROLS.update({
    # Phase 2 built the spec's AC1 control against plan (apply was a later phase): plan's entry loop validates each
    # entry as it prints it, so the late defect is reached after the entries before it were printed. Phase 3 renames
    # it, and the spec's name now aims at the real apply loop (below, with the apply controls).
    "validate-per-entry-during-plan": dict(
        file=_BATCH,
        old=("    report = import_manifest.validate(\n"
             "        studio_root, manifest, walker=walker, folder=folder,\n"
             "        allowed_scopes=validator.VALID_EXTRACTION_SCOPE_VALUES, executive=args.executive)\n"
             "    if report.refusals:\n"),
        new=("    context, refusals = import_manifest.prepare(\n"
             "        studio_root, manifest, walker=walker, folder=folder,\n"
             "        allowed_scopes=validator.VALID_EXTRACTION_SCOPE_VALUES, executive=args.executive)\n"
             "    for entry in (context.entries if context is not None and not refusals else []):\n"
             "        found = import_manifest.check_entry(context, entry)\n"
             "        if found:\n"
             "            refusals.extend(found)\n"
             "            break\n"
             "        print(entry_line(entry))\n"
             "    report = import_manifest.Report(context, tuple(context.entries) if context else (), tuple(refusals), ())\n"
             "    if report.refusals:\n"),
        tests=[f"{_AC1}.test_a_late_defect_refuses_before_any_entry_is_printed"],
        phrases=["a refused plan printed a plan line"]),
    # The spec's second: the unknown-field refusal of an entry dropped.
    "accept-unknown-fields": dict(
        file=_MANIFEST,
        old=("    for key in raw:\n"
             "        if key not in allowed:\n"),
        new=("    for key in []:\n"
             "        if key not in allowed:\n"),
        tests=[f"{_AC1}.test_an_unknown_field_in_an_entry_is_refused"],
        phrases=[_refused("unknown-field")]),
    "accept-unknown-batch-fields": dict(
        file=_MANIFEST,
        old="            if key not in BATCH_KEYS:\n",
        new="            if False:\n",
        tests=[f"{_AC1}.test_an_unknown_field_in_the_manifest_the_batch_or_a_relation_is_refused"],
        phrases=[_refused("unknown-field")]),
    "accept-unknown-relation-fields": dict(
        file=_MANIFEST,
        old="                    if key not in RELATION_KEYS:\n",
        new="                    if False:\n",
        tests=[f"{_AC1}.test_an_unknown_field_in_the_manifest_the_batch_or_a_relation_is_refused"],
        phrases=[_refused("unknown-field")]),
    # Targets: relations unchecked while parents are; a parent unchecked while relations are; and the rest of a parent.
    "relation-target-unchecked": dict(
        file=_MANIFEST,
        old='            if _target(context, relation["to"]) is None:\n',
        new="            if False:\n",
        tests=[f"{_AC1}.test_a_relation_target_neither_indexed_nor_in_the_manifest_is_refused"],
        phrases=[_refused("target-not-found")]),
    "parent-target-unchecked": dict(
        file=_MANIFEST,
        old="            if kind is None:\n",
        new="            if kind is None and False:\n",
        tests=[f"{_AC1}.test_a_parent_target_neither_indexed_nor_a_folder_entry_is_refused"],
        phrases=[_refused("parent-not-found")]),
    "parent-may-be-a-file": dict(
        file=_MANIFEST,
        old='            elif kind == "file":\n',
        new="            elif False:\n",
        tests=[f"{_AC1}.test_a_parent_that_names_a_file_entry_is_refused"],
        phrases=[_refused("parent-not-a-folder")]),
    "parent-cycle-unchecked": dict(
        file=_MANIFEST,
        old='            elif kind == "folder" and _in_a_parent_cycle(context, entry):\n',
        new="            elif False:\n",
        tests=[f"{_AC1}.test_a_parent_cycle_is_refused"],
        phrases=[_refused("parent-cycle")]),
    # The source: a missing one refused only with a hash; a folder taken for a file; anchored before resolving.
    "missing-source-only-with-a-hash": dict(
        file=_MANIFEST,
        old="    if not entry.path.exists():\n",
        new='    if not entry.path.exists() and entry.raw.get("sha256"):\n',
        tests=[f"{_AC1}.test_a_missing_source_is_refused"],
        phrases=[_unnamed("source-missing")]),
    "a-folder-is-a-source": dict(
        file=_MANIFEST,
        old='    if entry.kind == "file" and not entry.path.is_file():\n',
        new='    if entry.kind == "file" and not entry.path.exists():\n',
        tests=[f"{_AC1}.test_a_source_that_is_not_a_file_is_refused"],
        phrases=[_unnamed("source-not-a-file")]),
    "source-anchored-unresolved": dict(
        file=_MANIFEST,
        old="                self.rel = Path(context.walker.anchor_source_path(context.studio_root, self.path)).as_posix()\n",
        new="                self.rel = Path(context.walker.anchor_source_path(context.studio_root, candidate)).as_posix()\n",
        tests=[f"{_AC1}.test_a_source_outside_the_studio_is_refused"],
        phrases=[_unnamed("source-outside-studio")]),
    "ingest-filename-filter-skipped": dict(
        file=_MANIFEST,
        old="        if _ingest_skips_filename(name):\n",
        new="        if False:\n",
        tests=[f"{_AC1}.test_a_source_the_walker_would_never_import_is_refused",
               f"{_AC1}.test_the_ignore_rules_are_the_walkers_own"],
        phrases=[_refused("source-ignored"), "the manifest's ignore rules are not the walker's"]),
    "hidden-folders-entered": dict(
        file=_MANIFEST,
        old='        if part.startswith(".") or context.walker.matches_ignore(part, True, context.patterns):\n',
        new="        if context.walker.matches_ignore(part, True, context.patterns):\n",
        tests=[f"{_AC1}.test_the_ignore_rules_are_the_walkers_own"],
        phrases=["the manifest's ignore rules are not the walker's"]),
    "unreadable-only-with-a-hash": dict(
        file=_MANIFEST,
        old='    if entry.kind == "file" and plain_sha256(context, entry) is None:\n',
        new='    if entry.kind == "file" and entry.raw.get("sha256") and plain_sha256(context, entry) is None:\n',
        tests=[f"{_AC1}.test_an_unreadable_source_is_refused"],
        phrases=[_refused("source-unreadable")]),
    # The hash compared on its first twelve digits; the destination by its name; duplicates as written.
    "sha256-prefix-only": dict(
        file=_MANIFEST,
        old="    if actual != expected.lower():\n",
        new="    if actual[:12] != expected.lower()[:12]:\n",
        tests=[f"{_AC1}.test_a_source_whose_bytes_are_not_the_expected_sha256_is_refused"],
        phrases=[_refused("sha256-mismatch")]),
    "destination-by-name-only": dict(
        file=_MANIFEST,
        old="    if candidate.resolve() != entry.path:\n",
        new="    if candidate.name != entry.path.name:\n",
        tests=[f"{_AC1}.test_a_destination_that_is_not_the_source_is_refused"],
        phrases=[_refused("destination-not-source")]),
    "duplicates-as-written": dict(
        file=_MANIFEST,
        old="    if first is not None and first is not entry:\n",
        new="    if first is not None and first is not entry and first.written == entry.written:\n",
        tests=[f"{_AC1}.test_two_entries_naming_one_source_are_refused",
               f"{_AC1}.test_two_entries_naming_one_folder_are_refused"],
        phrases=[_refused("duplicate-source"), _refused("duplicate-folder")]),
    # An existing identity: the sidecar ignored; the index ignored; a folder's marker ignored. Phase 6 re-aims all three
    # at AC14's classifier (their phase-2 anchors were the interim refusal's lines, now gone).
    "identity-ignores-sidecar": dict(
        file=_MANIFEST,
        old="    if not holder.is_file():\n        return None\n    legacy = Legacy(context, kind, rel, holder)\n",
        new="    if True:\n        return None\n    legacy = Legacy(context, kind, rel, holder)\n",
        tests=[f"{MODULE}.LegacyIdentityIsPreservedOrRetained"
               ".test_an_unusable_sidecar_is_refused_naming_the_file_and_the_paths"],
        phrases=["a refused apply wrote"]),
    "identity-ignores-index": dict(
        file=_MANIFEST,
        old="    others = sorted(live - allowed)\n",
        new="    others = []\n",
        tests=[f"{_AC1}.test_a_source_the_index_already_registers_is_refused",
               f"{MODULE}.LegacyIdentityIsPreservedOrRetained.test_a_collision_is_refused_and_writes_nothing"],
        phrases=[_refused("identity-collision")]),
    "folder-identity-ignored": dict(
        file=_MANIFEST,
        old="    legacy = entry.legacy = classify(context, entry.kind, entry.rel, holder_of(entry), recorded)\n",
        new=("    legacy = entry.legacy = (classify(context, entry.kind, entry.rel, holder_of(entry), recorded)\n"
             "                             if entry.kind == \"file\" else None)\n"),
        tests=[f"{MODULE}.LegacyIdentityIsPreservedOrRetained"
               ".test_a_folder_marker_from_another_studio_is_retained_like_a_file_sidecar"],
        phrases=["the foreign folder marker was not retained under the home"]),
    # Scope: a file's unchecked; the batch's unchecked; the warning only for the public allowlist; the default; the
    # entry's own scope ignored.
    "file-scope-unchecked": dict(
        file=_MANIFEST,
        old=("    if entry.kind != \"file\" or not _is_text(scope):\n"
             "        return []\n"
             "    if scope not in context.allowed_scopes:\n"),
        new=("    if entry.kind != \"file\" or not _is_text(scope):\n"
             "        return []\n"
             "    if False:\n"),
        tests=[f"{_AC1}.test_a_scope_outside_the_allowed_set_is_refused"],
        phrases=[_refused("scope-not-allowed")]),
    "batch-scope-unchecked": dict(
        file=_MANIFEST,
        old=("        return [Refusal(\"batch\", \"scope\", \"malformed\", \"scope is a word (quote it if YAML reads it as "
             "something else)\")]\n"
             "    if scope not in context.allowed_scopes:\n"),
        new=("        return [Refusal(\"batch\", \"scope\", \"malformed\", \"scope is a word (quote it if YAML reads it as "
             "something else)\")]\n"
             "    if False:\n"),
        tests=[f"{_AC1}.test_a_batch_scope_outside_the_allowed_set_is_refused"],
        phrases=[_refused("scope-not-allowed")]),
    "only-public-scopes-warned": dict(
        file=_MANIFEST,
        old="            for entry in context.entries if entry.scope not in PRIVATE_SCOPES]\n",
        new='            for entry in context.entries if entry.scope in ("ship", "external")]\n',
        tests=[f"{_AC1}.test_a_scope_outside_the_private_names_is_a_warning_naming_each_entry"],
        phrases=["a scope outside the private names was not warned"]),
    "default-scope-public": dict(
        file=_MANIFEST,
        old='DEFAULT_SCOPE = "private"\n',
        new='DEFAULT_SCOPE = "external"\n',
        tests=[f"{_AC1}.test_the_scope_is_private_unless_declared"],
        phrases=["an entry that declares no scope is not private by default"]),
    "entry-scope-ignored": dict(
        file=_MANIFEST,
        old="        if isinstance(scope, str) and scope:\n            entry.scope, entry.scope_from = scope, \"entry\"\n",
        new="        if False:\n            entry.scope, entry.scope_from = scope, \"entry\"\n",
        tests=[f"{_AC1}.test_a_valid_manifest_prints_the_plan_and_writes_nothing"],
        phrases=["the plan does not show this entry, owner and scope"]),
    # The folder vocabulary and the index's authority, each dropped from the document checks (the caller's list).
    "vocabulary-ignored": dict(
        file=_MANIFEST,
        old=("DOCUMENT_CHECKS = [check_manifest_shape, check_batch_scope, check_owner, check_index_authority, "
             "check_vocabulary]\n"),
        new="DOCUMENT_CHECKS = [check_manifest_shape, check_batch_scope, check_owner, check_index_authority]\n",
        tests=[f"{_AC1}.test_a_declared_folder_vocabulary_is_refused_until_it_is_checked"],
        phrases=[_refused("vocabulary-required-missing")]),  # phase 7: the vocabulary is read, then checked
    "index-authority-skipped": dict(
        file=_MANIFEST,
        old=("DOCUMENT_CHECKS = [check_manifest_shape, check_batch_scope, check_owner, check_index_authority, "
             "check_vocabulary]\n"),
        new="DOCUMENT_CHECKS = [check_manifest_shape, check_batch_scope, check_owner, check_vocabulary]\n",
        tests=[f"{_AC1}.test_an_index_that_cannot_be_read_is_refused"],
        phrases=[_unnamed("index-unreadable")]),
    # AC3's owner at plan: the tool as the fallback owner (phase 2's owner-is-the-tool; renamed in phase 3, when the
    # spec's name moves to the owner a written record carries, below), then each step of the resolution.
    "owner-is-the-tool-at-plan": dict(
        file=_MANIFEST,
        old='        return [Refusal("batch", "owner", "owner-unresolved", str(exc))]',
        new=('        context.owner, context.owner_from = f"{context.walker.TOOL_NAME}-v{context.walker.TOOL_VERSION}", '
             '"tool"\n'
             "        return []\n"
             '        return [Refusal("batch", "owner", "owner-unresolved", str(exc))]'),
        tests=[f"{_AC1}.test_an_owner_that_cannot_be_resolved_is_refused"],
        phrases=[_refused("owner-unresolved")]),
    "tool-owner-accepted": dict(
        file=_MANIFEST,
        old=("        if _is_a_tool(context, value):\n"
             '            return [Refusal("batch", "owner", "owner-is-the-tool",\n'),
        new=("        if False:\n"
             '            return [Refusal("batch", "owner", "owner-is-the-tool",\n'),
        tests=[f"{_AC1}.test_the_tool_is_never_the_owner"],
        phrases=[_unnamed("owner-is-the-tool")]),
    "executive-ignored": dict(
        file=_MANIFEST,
        old="    if context.executive is not None:\n",
        new="    if False:\n",
        tests=[f"{_AC1}.test_the_owner_is_the_manifests_else_the_executive_never_the_tool"],
        phrases=["plan refused a valid manifest"]),
    "owner-shape-unchecked": dict(
        file=_MANIFEST,
        old=("        if not _owner_shape(value):\n"
             '            return [Refusal("batch", "owner", "malformed",\n'),
        new=("        if False:\n"
             '            return [Refusal("batch", "owner", "malformed",\n'),
        tests=[f"{_AC1}.test_an_owner_that_is_not_a_slug_or_a_uid_is_refused"],
        phrases=[_refused("malformed")]),
    "executive-shape-unchecked": dict(
        file=_MANIFEST,
        old=("        if not _owner_shape(value):\n"
             '            return [Refusal("command", "--executive", "malformed",\n'),
        new=("        if False:\n"
             '            return [Refusal("command", "--executive", "malformed",\n'),
        tests=[f"{_AC1}.test_an_executive_that_is_not_a_slug_is_refused"],
        phrases=[_refused("malformed")]),
    # The document's shape: the run's form, the run required, the batch required, an empty manifest.
    "run-id-unchecked": dict(
        file=_MANIFEST,
        old="        elif not (isinstance(run, str) and _RUN.fullmatch(run)):\n",
        new="        elif not isinstance(run, str):\n",
        tests=[f"{_AC1}.test_a_missing_or_malformed_run_is_refused"],
        phrases=[_refused("malformed")]),
    "run-not-required": dict(
        file=_MANIFEST,
        old="        if run is None:\n",
        new="        if False:\n",
        tests=[f"{_AC1}.test_a_missing_or_malformed_run_is_refused"],
        phrases=[_unnamed("missing-field")]),
    "batch-not-required": dict(
        file=_MANIFEST,
        old=('    if "batch" not in data:\n'
             '        found.append(Refusal("manifest", "batch", "missing-field", "a manifest needs a batch with at least '
             'its run id"))\n'),
        new='    if "batch" not in data:\n        pass\n',
        tests=[f"{_AC1}.test_a_missing_batch_or_an_empty_manifest_is_refused"],
        phrases=[_unnamed("missing-field")]),
    "empty-manifest-accepted": dict(
        file=_MANIFEST,
        old='    if not data.get("folders") and not data.get("files"):\n',
        new="    if False:\n",
        tests=[f"{_AC1}.test_a_missing_batch_or_an_empty_manifest_is_refused"],
        phrases=[_refused("empty-manifest")]),
    # Shapes: tags, the hash's form, the legacy disposition, a relation's target.
    "tags-shape-unchecked": dict(
        file=_MANIFEST,
        old='    if "tags" in raw and not (isinstance(raw["tags"], list) and all(_is_text(t) for t in raw["tags"])):\n',
        new="    if False:\n",
        tests=[f"{_AC1}.test_a_field_of_the_wrong_shape_is_refused"],
        phrases=[_refused("malformed")]),
    "sha256-shape-unchecked": dict(
        file=_MANIFEST,
        old='    if "sha256" in raw and not (isinstance(raw["sha256"], str) and _SHA256.fullmatch(raw["sha256"])):\n',
        new="    if False:\n",
        tests=[f"{_AC1}.test_a_field_of_the_wrong_shape_is_refused"],
        phrases=[_refused("malformed")]),
    "legacy-unchecked": dict(
        file=_MANIFEST,
        old='    if "legacy" in raw and raw["legacy"] not in LEGACY_DISPOSITIONS:\n',
        new="    if False:\n",
        tests=[f"{_AC1}.test_a_field_of_the_wrong_shape_is_refused"],
        phrases=[_refused("malformed")]),
    "relation-target-optional": dict(
        file=_MANIFEST,
        old='                for key in ("rel", "to"):\n',
        new='                for key in ("rel",):\n',
        tests=[f"{_AC1}.test_a_field_of_the_wrong_shape_is_refused"],
        phrases=[_refused("missing-field")]),
    # The parser: a repeated key kept (plain SafeLoader), a list read as a manifest, a YAML error and an unreadable
    # manifest no longer turned into refusals.
    "duplicate-keys-accepted": dict(
        file=_MANIFEST,
        old="        data = yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506 -- a SafeLoader subclass\n",
        new="        data = yaml.load(text, Loader=yaml.SafeLoader)  # noqa: S506 -- a SafeLoader subclass\n",
        tests=[f"{_AC1}.test_a_duplicate_key_is_refused_not_silently_overwritten"],
        phrases=[_refused("duplicate-key")]),
    "a-list-is-a-manifest": dict(
        file=_MANIFEST,
        old="    if not isinstance(data, dict):\n",
        new="    if data is None:\n",
        tests=[f"{_AC1}.test_an_unreadable_or_unparseable_manifest_is_refused"],
        phrases=[_unnamed("manifest-not-a-mapping")]),
    "yaml-error-not-refused": dict(
        file=_MANIFEST,
        old="    except yaml.YAMLError as exc:\n",
        new="    except ValueError as exc:\n",
        tests=[f"{_AC1}.test_an_unreadable_or_unparseable_manifest_is_refused"],
        phrases=[_unnamed("manifest-unparseable")]),
    "unreadable-manifest-not-refused": dict(
        file=_MANIFEST,
        old=("    except OSError as exc:\n"
             '        return Loaded(None, [Refusal("manifest", "-", "manifest-unreadable",\n'),
        new=("    except FileExistsError as exc:\n"
             '        return Loaded(None, [Refusal("manifest", "-", "manifest-unreadable",\n'),
        tests=[f"{_AC1}.test_an_unreadable_or_unparseable_manifest_is_refused"],
        phrases=[_unnamed("manifest-unreadable")]),
    # Validation whole: stopping at the first refusing entry.
    "stop-at-the-first-refusal": dict(
        file=_MANIFEST,
        old=("    for entry in context.entries:\n"
             "        refusals.extend(check_entry(context, entry))\n"
             "    return Report(context, tuple(context.entries), tuple(refusals), tuple(scope_warnings(context)))\n"),
        new=("    for entry in context.entries:\n"
             "        refusals.extend(check_entry(context, entry))\n"
             "        if refusals:\n"
             "            break\n"
             "    return Report(context, tuple(context.entries), tuple(refusals), tuple(scope_warnings(context)))\n"),
        tests=[f"{_AC1}.test_every_refusal_of_a_manifest_is_reported_at_once"],
        phrases=[_unnamed("sha256-mismatch")]),
    # The tool: a refusal that does not name its entry; a later phase passing; plan writing one file.
    "refusal-without-its-entry": dict(
        file=_BATCH,
        old='    return f"REFUSED: {refusal.entry} key {refusal.key}: {refusal.cause}: {refusal.detail}"\n',
        new='    return f"REFUSED: key {refusal.key}: {refusal.cause}: {refusal.detail}"\n',
        tests=[f"{_AC1}.test_a_missing_source_is_refused"],
        phrases=[_unnamed("source-missing")]),
    # later-phase-passes (phases 2 to 4: a command not built yet answered as a pass) is retired in phase 5: every
    # command is built, and the code it mutated (the later-phase refusal) is gone.
    "plan-writes-a-file": dict(
        file=_BATCH,
        old=("          f\"{len(report.warnings)} warning(s); nothing was written\")\n"
             "    return EXIT_OK\n"),
        new=("          f\"{len(report.warnings)} warning(s); nothing was written\")\n"
             "    (studio_root / \".tropo-studio\" / \"plan.log\").write_text(\"planted\\n\", encoding=\"utf-8\")\n"
             "    return EXIT_OK\n"),
        tests=[f"{_AC1}.test_a_valid_manifest_prints_the_plan_and_writes_nothing"],
        phrases=["plan wrote to the Studio"]),
    # The snapshot helper itself (this file): a write that only moves an mtime.
    "snapshot-ignores-mtime": dict(
        file="tests/test_import_manifest_f0150d693472.py",
        old='        stamp = f"mode {oct(status.st_mode & 0o7777)} mtime {status.st_mtime_ns}"\n',
        new='        stamp = f"mode {oct(status.st_mode & 0o7777)}"\n',
        tests=[f"{_AC1}.test_the_snapshot_sees_a_planted_write"],
        phrases=["the snapshot does not see an mtime"]),
    # ---- phase 3, part 1: Talos T110's four surviving mutants (scripts/mutants_i2.py), each verbatim ---- #
    "destination-in-the-same-folder": dict(  # MI2
        file=_MANIFEST,
        old="    if candidate.resolve() != entry.path:\n",
        new="    if candidate.resolve().parent != entry.path.parent:\n",
        tests=[f"{_AC1}.test_a_destination_is_the_source_itself_not_a_sibling_in_its_folder"],
        phrases=[_refused("destination-not-source")]),
    "first-relation-only": dict(  # MI4
        file=_MANIFEST,
        old=("        for index, relation in enumerate(relations):\n"
             "            if not isinstance(relation, dict) or not _is_text(relation.get(\"to\")):\n"
             "                continue  # refused by check_entry_fields\n"),
        new=("        for index, relation in list(enumerate(relations))[:1]:\n"
             "            if not isinstance(relation, dict) or not _is_text(relation.get(\"to\")):\n"
             "                continue  # refused by check_entry_fields\n"),
        tests=[f"{_AC1}.test_every_relation_target_is_checked_not_only_the_first"],
        phrases=[_refused("target-not-found")]),
    "expected-sha256-case-sensitive": dict(  # MI8
        file=_MANIFEST,
        old="    if actual != expected.lower():\n",
        new="    if actual != expected:\n",
        tests=[f"{_AC1}.test_an_expected_sha256_in_any_case_is_compared_by_value"],
        phrases=["plan refused a valid manifest"]),
    "plan-prints-before-validating": dict(  # MI11
        file=_BATCH,
        old=("    report = import_manifest.validate(\n"
             "        studio_root, manifest, walker=walker, folder=folder,\n"),
        new=("    print('plan: reading')\n"
             "    report = import_manifest.validate(\n"
             "        studio_root, manifest, walker=walker, folder=folder,\n"),
        tests=[f"{_AC1}.test_plan_prints_only_the_refusals_or_the_plan_from_its_first_line"],
        phrases=["a refused plan printed something besides its refusals"]),
})

# ---- phase 3, ruling 1: tags and relations rendered by the pair writer ---- #
_RENDER = f"{_AC2}.test_tags_and_relations_render_in_both_files_from_the_one_dict"
_SHAPE = f"{_AC2}.test_a_tag_or_relation_the_writer_cannot_render_is_refused_by_its_shape"
CONTROLS.update({
    "relations-hard-coded-empty": dict(
        file=_PAIR,
        old="{_tag_lines(meta, quote)}{_relation_lines(meta['relations'], quote) or _NO_RELATIONS}extraction_scope",
        new="{_tag_lines(meta, quote)}{_NO_RELATIONS}extraction_scope",
        tests=[_RENDER],
        phrases=["the entry does not carry the relations"]),
    "sidecar-drops-the-tags": dict(
        file=_PAIR,
        old="{_tag_lines(meta, quote)}{_relation_lines(meta['relations'], quote)}{_styles_block(meta, helpers)}",
        new="{_relation_lines(meta['relations'], quote)}{_styles_block(meta, helpers)}",
        tests=[_RENDER],
        phrases=["the sidecar does not carry the tags"]),
    "relation-note-dropped": dict(
        file=_PAIR,
        old=("        if relation.get(\"note\"):\n"
             "            lines.append(f\"    note: {quote(relation['note'])}\\n\")\n"),
        new=("        if False:\n"
             "            lines.append(f\"    note: {quote(relation['note'])}\\n\")\n"),
        tests=[_RENDER],
        phrases=["the sidecar does not carry the relations"]),
    "relation-shape-unchecked": dict(
        file=_PAIR,
        old=("    if not (isinstance(relations, list) and all(_renderable_relation(relation) for relation in "
             "relations)):\n"),
        new="    if not isinstance(relations, list):\n",
        tests=[_SHAPE],
        phrases=["a shape it cannot render"]),
    "row-drops-the-relations": dict(
        file=_PAIR,
        old=("    if meta[\"relations\"]:\n"
             "        row[\"relations\"] = [dict(relation) for relation in meta[\"relations\"]]\n"),
        new=("    if False:\n"
             "        row[\"relations\"] = [dict(relation) for relation in meta[\"relations\"]]\n"),
        tests=[f"{_AC2}.test_the_index_row_carries_the_tags_and_relations"],
        phrases=["the entry's index row drops the relations"]),
    "string-tags-split-into-characters": dict(
        file=_PAIR,
        old="        elif isinstance(value, (list, tuple)):\n",
        new="        elif isinstance(value, (list, tuple, str)):\n",
        tests=[_SHAPE],
        phrases=["the pair writer rendered tags='acme'"]),
})

# ---- phase 3, part 2: apply -------------------------------------------------- #
_APPLY = "lib/import_apply.py"
_AC4 = f"{MODULE}.IndexRowsAreSealedAndRetrievable"
_AC6 = f"{MODULE}.ApplyIsExactAndRefreshKeepsThePairTogether"
_AC3 = f"{MODULE}.NoToolDefaultsStandInForADecision"
_METIS = f"{_AC5}.test_a_failure_after_a_committed_pair_and_before_its_receipt_line_resumes_through_the_real_apply"
_AMEND_RESUME = f"{_AC5}.test_an_amendment_that_fails_and_resumes_keeps_the_baseline_and_the_history"
CONTROLS.update({
    # The spec's AC1 control, re-aimed at the real apply loop: apply checks no entry before it writes, so each entry
    # meets its defect only as it is written; the late defect (the last file's source gone) leaves the entries
    # before it written.
    "validate-per-entry-during-apply": dict(
        file=_APPLY,
        old=("    if context is not None:\n"
             "        for entry in context.entries:\n"
             "            refusals.extend(import_manifest.check_entry(context, entry))\n"
             "    return context, refusals\n"),
        new="    return context, refusals\n",
        tests=[f"{_AC1}.test_a_refused_apply_writes_nothing"],
        phrases=["apply wrote to the Studio before the whole manifest passed (source-missing (late))"]),
    # AC5's second named control: no lock, and the concurrent apply interleaves.
    "no-lock": dict(
        file=_APPLY,
        old="    return walker.ReconcilerLock(studio_root)\n",
        new="    return contextlib.nullcontext()\n",
        tests=[f"{_AC5}.test_a_second_apply_while_the_first_holds_the_lock_refuses_and_writes_nothing"],
        phrases=["the second apply did not refuse while the first held the lock"]),
    # AC4's named control: the index row by raw append instead of the targeted refresh through the sealed writer.
    "raw-append": dict(
        file=_APPLY,
        old=("    env = {key: value for key, value in os.environ.items() if key != \"PYTHONPATH\"}\n"
             "    proc = subprocess.run([sys.executable, \"-B\", str(indexer), \"--only\", uid, \"--vault-path\", "
             "str(studio_root)],\n"
             "                          capture_output=True, text=True, env=env, check=False)\n"
             "    if proc.returncode != 0:\n"),
        new=("    with open(Path(studio_root) / \"vault\" / index_surfaces.CURRENT_INDEX_NAME, \"a\", "
             "encoding=\"utf-8\") as handle:\n"
             "        handle.write(json.dumps({\"uid\": uid, \"type\": \"external-artifact\"}) + \"\\n\")\n"
             "    return True\n"
             "    if False:\n"),
        tests=[f"{_AC4}.test_the_seal_holds_after_apply",
               f"{_AC4}.test_each_record_is_in_sqlite_found_by_its_title_with_its_edges"],
        phrases=["the seal check refuses the index after apply", "full-text search for"]),
    # AC3's named controls: the confirm removed; the tool as the owner a written record carries.
    "confirm-not-required": dict(
        file=_APPLY,
        old="    if confirm_public:\n        return []\n",
        new="    if True:\n        return []\n",
        tests=[f"{_AC3}.test_a_public_scope_is_refused_without_confirm_naming_every_such_entry_and_written_with_it"],
        phrases=["an unconfirmed public entry was written"]),
    "owner-is-the-tool": dict(
        file=_APPLY,
        old="            uid=uid, title=source.name, owner=metadata[\"owner\"], description=metadata[\"description\"],\n",
        new=("            uid=uid, title=source.name, owner=f\"{self.walker.TOOL_NAME}-v{self.walker.TOOL_VERSION}\", "
             "description=metadata[\"description\"],\n"),
        tests=[f"{_AC3}.test_the_owner_is_the_manifests_in_the_sidecar_the_entry_and_the_row_never_the_tool"],
        phrases=["carries is not alex"]),
    "implicit-folder-owned-by-the-tool": dict(
        file=_APPLY,
        old="            uid=uid, title=folder.name, owner=self.actor,\n",
        new="            uid=uid, title=folder.name, owner=f\"{self.walker.TOOL_NAME}-v{self.walker.TOOL_VERSION}\",\n",
        tests=[f"{_AC3}.test_the_owner_is_the_manifests_in_the_sidecar_the_entry_and_the_row_never_the_tool"],
        phrases=[f"the owner {EMAILS} carries is not {APPLY_EXECUTIVE}"]),
    # Ruling 3: --executive required.
    "executive-not-required": dict(
        file=_APPLY,
        old="    if executive is None:\n        return [Refusal(\"command\", \"--executive\", \"executive-unresolved\",\n",
        new="    if False:\n        return [Refusal(\"command\", \"--executive\", \"executive-unresolved\",\n",
        tests=[f"{_AC3}.test_apply_without_an_executive_or_with_a_tool_as_executive_is_refused"],
        phrases=["a usable executive (executive-unresolved)"]),
    # AC6: the editor of an edit is the executive who ran it, never the tool.
    "edit-stamps-the-tool": dict(
        file=_APPLY,
        old="                \"modified\": today, \"modified_by\": self.actor}\n",
        new="                \"modified\": today, \"modified_by\": f\"{self.walker.TOOL_NAME}-v{self.walker.TOOL_VERSION}\"}\n",
        tests=[f"{_AC6}.test_an_edited_description_refreshes_that_entry_only"],
        phrases=["modified_by is not the executive who ran the edit"]),
    # AC6 and AC7: an exact repeat takes the lock (and so moves a byte), an accepted edit leaves no amendment.
    "exact-repeat-takes-the-lock": dict(
        file=_APPLY,
        old="    return (context.receipt is not None and context.receipt.baseline_exists\n",
        new="    return False and (context.receipt is not None and context.receipt.baseline_exists\n",
        tests=[f"{_AC6}.test_apply_twice_writes_nothing_the_second_time"],
        phrases=["the second apply of one manifest wrote"]),
    "amendment-not-recorded": dict(
        file=_APPLY,
        old="        if amended:\n",
        new="        if False:\n",
        tests=[f"{_AC6}.test_an_edited_description_refreshes_that_entry_only"],
        phrases=["the accepted edit has no amendments.jsonl line of its own"]),
    # Metis G151's two controls: a resume that duplicates the per-entry line; one that rewrites the baseline.
    "resume-duplicates-the-line": dict(
        file=_APPLY,
        old=("        uid = self.uids[entry.rel]\n"
             "        if entry.action == \"unchanged\" and not entry.unrecorded:\n"
             "            return self._result(entry, \"unchanged\", uid)\n"
             "        if entry.kind == \"folder\":\n"
             "            written = self._folder_entry(context, entry, uid)\n"
             "        else:\n"
             "            written = self._file_entry(context, entry, uid)\n"
             "        recorded = context.receipt.finished.get(entry.rel) is not None\n"),
        new=("        uid = self.uids[entry.rel]\n"
             "        if entry.kind == \"folder\":\n"
             "            written = self._folder_entry(context, entry, uid)\n"
             "        else:\n"
             "            written = self._file_entry(context, entry, uid)\n"
             "        recorded = False\n"),
        tests=[_METIS],
        phrases=["a duplicate or missing per-entry line in entries.jsonl after the resume"]),
    "resume-rewrites-the-baseline": dict(
        file=_APPLY,
        old=("        if path.exists():\n"
             "            return None\n"
             "        lines = import_manifest.Receipt(self.studio_root, context.run).entries\n"),
        new="        lines = import_manifest.Receipt(self.studio_root, context.run).entries\n        path.unlink(missing_ok=True)\n",
        tests=[_AMEND_RESUME],
        phrases=["a resume rewrote baseline.json, the run's original evidence"]),
    # AC7: the baseline only at the run's first completion.
    "baseline-before-completion": dict(
        file=_APPLY,
        old="        if any(entry.rel not in finished for entry in context.entries):\n            return None\n",
        new="",
        tests=[f"{_AC5}.test_apply_stops_at_a_failure_before_the_sidecar_and_the_rerun_completes_the_rest"],
        phrases=["a baseline was written for a run not complete"]),
    # The resume's recognition: the attempt forgets the committed uid; the own-record rule off; a foreign uid
    # taken as the run's own.
    # Phase 6 re-aims it: Metis's failure comes after the pair is indexed, so AC14 now recognises that record as current
    # without the attempt; the attempt's uid is what recognises a record whose index refresh was refused (MX6's case:
    # forgotten, the marker registered nowhere classifies foreign and the resume is refused).
    "failure-forgets-the-committed-uid": dict(
        file=_APPLY,
        old="        result = self._result(entry, \"failed\", uid, committed=held == uid)\n",
        new="        result = self._result(entry, \"failed\", None, committed=False)\n",
        tests=[f"{MODULE}.IndexRowsAreSealedAndRetrievable"
               ".test_a_refused_index_refresh_fails_the_run_through_the_real_indexer"],
        phrases=["attempts.jsonl does not record the uid of the record the failure left on disk"]),
    # Phase 6 re-aims both at AC14's classifier, where the own-record rule now lives (first, before any class). Off,
    # a registered own record would classify current and be preserved, so the phase-3 resume still completes; the
    # test that notices is one where the two differ: an amended batch default.
    "own-record-not-recognised": dict(
        file=_MANIFEST,
        old="    if recorded is not None and legacy.uid == recorded:\n        return legacy.classed(OWN)\n",
        new="    if False:\n        return legacy.classed(OWN)\n",
        tests=[f"{MODULE}.LegacyIdentityIsPreservedOrRetained"
               ".test_the_runs_own_records_are_not_reclassified_and_take_an_amended_batch_default"],
        phrases=["a record the run created was reclassified and kept its old batch tags"]),
    "foreign-uid-taken-as-own": dict(
        file=_MANIFEST,
        old="    if recorded is not None and legacy.uid == recorded:\n",
        new="    if recorded is not None:\n",
        tests=[f"{_AC5}.test_a_sidecar_whose_uid_the_receipt_does_not_record_is_refused"],
        phrases=["a sidecar the receipt does not record was taken as the run's own"]),
    # The finishing of an own record: rewritten although it carries the metadata; a second journal row.
    "committed-pair-rewritten": dict(
        file=_APPLY,
        old="            write = not (sidecar.read_bytes() == import_pair.render_sidecar(current, self.helpers)",
        new="            write = True or not (sidecar.read_bytes() == import_pair.render_sidecar(current, self.helpers)",
        tests=[_METIS],
        phrases=["the resumed run rewrote the committed pair"]),
    "journal-row-per-pass": dict(
        file=_APPLY,
        old=("        if not written and self._journalled(action, uid, entry.digest, context.run):\n"
             "            return\n"),
        new="",
        tests=[_METIS],
        phrases=["the committed pair has the journal rows"]),
})

# ---- phase 4, part 1: Talos T110's apply mutants, verbatim ------------------ #
CONTROLS.update({
    "unrecorded-entry-counts-as-nothing-to-do": dict(  # MX3
        file=_APPLY,
        old="            and all(entry.action == \"unchanged\" and not entry.unrecorded for entry in context.entries))",
        new="            and all(entry.action == \"unchanged\" for entry in context.entries))",
        tests=[f"{_AC5}.test_an_entry_added_after_the_baseline_and_left_unrecorded_is_finished_not_skipped"],
        phrases=["a resumed run with an unrecorded entry counted as nothing to do"]),
    "confirm-only-for-a-create": dict(  # MX4
        file=_APPLY,
        old=("            if entry.scope not in PRIVATE_SCOPES and (entry.action != \"unchanged\" or "
             "entry.unrecorded)]"),
        new="            if entry.scope not in PRIVATE_SCOPES and entry.action == \"create\"]",
        tests=[f"{_AC3}.test_an_amendment_to_a_public_scope_needs_the_confirm"],
        phrases=["an amendment to a public scope was written without --confirm-public"]),
    "refused-refresh-not-an-error": dict(  # MX6
        file=_APPLY,
        old="    if proc.returncode != 0:\n        said =",
        new="    if False:\n        said =",
        tests=[f"{_AC4}.test_a_refused_index_refresh_fails_the_run_through_the_real_indexer"],
        phrases=["a refused index refresh did not fail the run's exit code"]),
    "edit-rewrites-the-creator": dict(  # MX7
        file=_APPLY,
        old="\"created_by\": on_disk[\"created_by\"] if on_disk else self.actor,",
        new="\"created_by\": self.actor,",
        tests=[f"{_AC6}.test_an_edit_keeps_the_creator_and_stamps_the_editor",
               f"{_AC6}.test_a_refresh_cures_a_line_ending_rewrite_in_the_sidecar_the_entry_and_the_row_together"],
        phrases=["an edit rewrote created_by", "the refresh rewrote the creator"]),
})

# ---- phase 4, part 2: refresh and the re-baseline --------------------------- #
_AC7 = f"{MODULE}.SourceBytesAreCheckedAgainstTheReceipt"
_REFRESH = f"{_AC6}.test_a_refresh_cures_a_line_ending_rewrite_in_the_sidecar_the_entry_and_the_row_together"
_EXPECTATION = f"{_AC7}.test_a_rebaseline_of_a_declared_expectation_is_refused_until_the_amended_manifest_carries_it"
CONTROLS.update({
    # AC6's named controls: the walker's old repair (the sidecar's hash only, the tool as editor); a refresh that
    # touches every entry.
    "refresh-updates-sidecar-only": dict(
        file=_APPLY,
        old="            import_pair.write_pair(self.studio_root, work[\"sidecar\"], meta, self.helpers)\n",
        new=("            work[\"sidecar\"].write_text(import_pair.render_sidecar(dict(meta, modified_by=f\"{self.walker"
             ".TOOL_NAME}-v{self.walker.TOOL_VERSION}\"), self.helpers), encoding=\"utf-8\")\n"),
        tests=[_REFRESH],
        phrases=["the refresh did not put the source's new hash into the sidecar, the entry and the row together"]),
    "refresh-rewrites-every-entry": dict(
        file=_APPLY,
        old="            return [RefreshTarget(receipt, line, line.get(\"entry\") or line[\"path\"])], [], []\n",
        new=("            return [RefreshTarget(receipt, other, other.get(\"entry\") or other[\"path\"]) for other in "
             "receipt.entries if other.get(\"kind\") == \"file\"], [], []\n"),
        tests=[f"{_AC6}.test_a_refresh_touches_only_the_record_it_names"],
        phrases=["the refresh of one record touched another"]),
    # The refresh's own mechanisms: exactness, the scope from the receipt, the sidecar as the authority.
    "refresh-rewrites-an-agreeing-pair": dict(
        file=_APPLY,
        old="        pair_agrees = (sidecar.read_bytes() == import_pair.render_sidecar(current, self.helpers)",
        new="        pair_agrees = False and (sidecar.read_bytes() == import_pair.render_sidecar(current, self.helpers)",
        tests=[f"{_AC6}.test_a_refresh_of_an_agreeing_record_writes_nothing_and_a_second_refresh_is_byte_identical"],
        phrases=["a refresh of a record whose pair, row and receipt agree wrote"]),
    "refresh-scope-from-the-default": dict(
        file=_APPLY,
        old="            meta = self._sidecar_meta(target, work[\"front\"], work[\"metadata\"].get(\"scope\"),\n",
        new="            meta = self._sidecar_meta(target, work[\"front\"], import_manifest.DEFAULT_SCOPE,\n",
        tests=[_REFRESH],
        phrases=["the refresh did not take the scope from the receipt"]),
    "refresh-renders-from-the-entry": dict(
        file=_APPLY,
        old="        front = _frontmatter(sidecar)\n        if _text(front.get(\"uid\")) != target.uid:\n",
        new=("        front = _frontmatter(import_pair.entry_path(self.studio_root, target.uid))\n"
             "        if _text(front.get(\"uid\")) != target.uid:\n"),
        tests=[f"{_AC6}.test_a_refresh_renders_from_the_sidecar_and_the_entry_is_derived_only"],
        phrases=["a hand edit of the derived entry survived a refresh"]),
    # AC7: the reason; the line; the plain sha256, not the stored hash; the expectation reconciled, and recorded.
    "rebaseline-without-reason": dict(
        file=_APPLY,
        old="        if self.rebaseline and not (self.reason or \"\").strip():\n",
        new="        if False:\n",
        tests=[f"{_AC7}.test_a_rebaseline_needs_a_reason"],
        phrases=["a re-baseline without a reason wrote"]),
    "rebaseline-keeps-no-line": dict(
        file=_APPLY,
        old=("        if work[\"rebaseline_line\"] is not None:\n"
             "            append_line(self.receipt_dir / import_manifest.REBASELINES_NAME,\n"),
        new=("        if False:\n"
             "            append_line(self.receipt_dir / import_manifest.REBASELINES_NAME,\n"),
        tests=[f"{_AC7}.test_a_rebaseline_appends_one_line_leaves_the_baseline_and_a_repeat_writes_nothing"],
        phrases=["the re-baseline appended no rebaselines.jsonl line"]),
    "rebaseline-uses-the-stored-hash": dict(
        file=_APPLY,
        old="        plain = self.walker._plain_sha256(source)\n",
        new="        plain = self.walker.compute_hash(source)[0]\n",
        tests=[f"{_AC7}.test_the_plain_sha256_sees_an_office_edit_the_stored_identifier_hash_does_not"],
        phrases=["the re-baseline did not see the edit the stable identifier hides"]),
    "expectation-not-reconciled": dict(
        file=_APPLY,
        old="                if declared is not None and expected != plain:\n",
        new="                if False:\n",
        tests=[_EXPECTATION],
        phrases=["a re-baseline left the declared expectation stale"]),
    "expectation-amendment-skipped": dict(
        file=_APPLY,
        old="        if reconciled:\n",
        new="        if False:\n",
        tests=[_EXPECTATION],
        phrases=["the reconciled expectation has no amendment line"]),
    # AC7's receipt-rewritten-in-place: every receipt line written by truncating the file instead of appending.
    "receipt-rewritten-in-place": dict(
        file=_APPLY,
        old="    descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o666)\n",
        new="    descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)\n",
        tests=[_METIS],
        phrases=["a duplicate or missing per-entry line in entries.jsonl after the resume"]),
})

# ---- phase 5, part 0: Talos T110's refresh mutants, verbatim (mutants_i4.py) -- #
CONTROLS.update({
    "row-source-hash-not-compared": dict(  # MF4
        file=_APPLY,
        old=("ROW_FIELDS = (\"title\", \"description\", \"owner\", \"source_hash\", \"hash_function\", "
             "\"source_size_bytes\","),
        new="ROW_FIELDS = (\"title\", \"description\", \"owner\", \"hash_function\", \"source_size_bytes\",",
        tests=[f"{_AC6}.test_a_stale_index_row_whose_source_hash_alone_differs_is_reindexed"],
        phrases=["a row whose source hash alone was stale was not re-indexed"]),
    "refresh-takes-no-lock": dict(  # MF6
        file=_APPLY,
        old=("        lock = reconciler_lock(self.walker, self.studio_root)\n"
             "        try:\n"
             "            lock.__enter__()\n"
             "        except SystemExit as held:\n"
             "            return self.refused([Refusal(\"run\", \"lock\", \"lock-held\",\n"
             "                                         f\"{held}; refresh waits for the other apply, refresh or "
             "reconciler and \"\n"
             "                                         \"wrote nothing\")])\n"
             "        try:\n"
             "            return self._refresh_locked()\n"
             "        finally:\n"
             "            lock.__exit__(None, None, None)"),
        new="        return self._refresh_locked()",
        tests=[f"{_AC5}.test_a_refresh_refuses_while_the_lock_is_held_and_writes_nothing"],
        phrases=["a refresh wrote while the lock was held"]),
    "foreign-sidecar-refreshed": dict(  # MF8
        file=_APPLY,
        old="        if _text(front.get(\"uid\")) != target.uid:\n            work[\"refusals\"]",
        new="        if False:\n            work[\"refusals\"]",
        tests=[f"{_AC6}.test_a_sidecar_of_another_uid_is_not_refreshed_as_the_runs_record"],
        phrases=["a sidecar of another uid was refreshed as the run's record"]),
    "two-runs-refreshed-through-the-first": dict(  # MF9
        file=_APPLY,
        old=("            if len(found) > 1:\n"
             "                return [], [Refusal(\"command\", \"--uid\", \"ambiguous-record\""),
        new=("            if False:\n"
             "                return [], [Refusal(\"command\", \"--uid\", \"ambiguous-record\""),
        tests=[f"{_AC6}.test_a_uid_two_runs_record_is_refused_by_uid_and_refreshed_by_manifest"],
        phrases=["a uid two runs record was refreshed through one of them"]),
})

# ---- phase 5, part 1: a record no import run holds ---------------------------- #
CONTROLS.update({
    "unheld-scope-from-the-default": dict(
        file=_APPLY,
        old="        scope = _text(entry_front.get(\"extraction_scope\")) or _text(row.get(\"extraction_scope\"))\n",
        new="        scope = import_manifest.DEFAULT_SCOPE\n",
        tests=[f"{_AC6}.test_a_record_no_run_holds_is_refreshed_with_the_scope_its_entry_carries"],
        phrases=["the refresh did not keep the scope the record's entry carried"]),
    "unheld-row-ignored": dict(
        file=_APPLY,
        old="        scope = _text(entry_front.get(\"extraction_scope\")) or _text(row.get(\"extraction_scope\"))\n",
        new="        scope = _text(entry_front.get(\"extraction_scope\"))\n",
        tests=[f"{_AC6}.test_a_record_whose_entry_is_gone_takes_the_scope_its_index_row_carries"],
        phrases=["the index row's scope was not taken for a record whose entry is gone"]),
    "unheld-rebaseline-allowed": dict(
        file=_APPLY,
        old="        if self.rebaseline:\n            return [], [Refusal(\"command\", \"--uid\", \"no-receipt\",\n",
        new="        if False:\n            return [], [Refusal(\"command\", \"--uid\", \"no-receipt\",\n",
        tests=[f"{_AC6}.test_a_rebaseline_of_a_record_no_run_holds_is_refused_no_receipt"],
        phrases=["a re-baseline of a record no run holds wrote"]),
    "unheld-refresh-not-journalled": dict(
        file=_APPLY,
        old="        if wrote:\n            journal(self.walker, self.studio_root, self.walker.make_event(\n",
        new="        if False:\n            journal(self.walker, self.studio_root, self.walker.make_event(\n",
        tests=[f"{_AC6}.test_a_record_no_run_holds_is_refreshed_with_the_scope_its_entry_carries"],
        phrases=["the refresh of a record no run holds did not journal the pair it wrote, once"]),
})

# ---- phase 5, part 2: verify (each check silenced by one control) ------------ #
_VERIFY = "lib/import_verify.py"
_AC8 = f"{MODULE}.VerifyIsReadOnlyDeterministicAndHonest"
_SB = f"{MODULE}.SourceBytesAreCheckedAgainstTheReceipt"


def _skip(call: str) -> dict:
    """old/new for a control that drops one check's call from verify's run."""
    return dict(old=call, new=call[:len(call) - len(call.lstrip())] + "pass\n")


CONTROLS.update({
    # AC8's named controls.
    "verify-passes-on-zero-checked": dict(
        file=_VERIFY,
        old="        if checked == 0:\n            verdict = \"refused\"\n",
        new="",
        tests=[f"{_AC8}.test_zero_entries_checked_is_a_refusal_never_a_pass"],
        phrases=["verify passed with nothing checked"]),
    "verify-compares-uid-only": dict(
        file=_VERIFY,
        old="        for field in fields:\n",
        new="        for field in (\"uid\",):\n",
        tests=[f"{_AC8}.test_an_entry_and_a_stale_row_that_disagree_beyond_the_uid_are_reported"],
        phrases=["verify did not see an index row that disagrees with its entry"]),
    "verify-compares-downstream-only": dict(
        file=_VERIFY,
        **_skip("            self.check_metadata(record, holder, entry, row)\n"),
        tests=[f"{_AC8}.test_a_writer_that_drops_the_same_metadata_from_every_copy_fails_only_the_approved_record_check"],
        phrases=["the approved-record check did not catch a writer that drops the same metadata from every copy"]),
    # AC7's named controls.
    "verify-uses-stored-hash": dict(
        file=_VERIFY,
        old="        if plain != record.accepted_plain:\n",
        new=("        if self.walker.compute_hash(source)[0] != import_apply._frontmatter(source.parent / \".tropo-studio\" "
             "/ f\"{source.name}.tropo.md\").get(\"source_hash\"):\n"),
        tests=[f"{_SB}.test_verify_sees_an_office_edit_the_stored_identifier_hash_hides"],
        phrases=["verify did not see the edit the stable identifier hides"]),
    "receipt-keeps-only-the-digest": dict(
        file=_APPLY,
        old="                  \"metadata\": entry.metadata, \"metadata_digest\": entry.digest,\n",
        new="                  \"metadata\": None, \"metadata_digest\": entry.digest,\n",
        tests=[f"{_SB}.test_the_receipt_form_holds_the_sidecar_to_the_amended_description_with_the_manifest_deleted"],
        phrases=["the receipt-only verify did not hold the sidecar to the amended description"]),
    "receipt-form-skips-amendments": dict(
        file=_VERIFY,
        old="            approved = receipt.approved(rel) or line\n",
        new="            approved = line\n",
        tests=[f"{_SB}.test_the_receipt_form_holds_the_sidecar_to_the_amended_description_with_the_manifest_deleted"],
        phrases=["the receipt-only verify did not hold the sidecar to the amended description"]),
    # One per remaining check: the check dropped, and its planted defect reads clean.
    "verify-pair-check-skipped": dict(
        file=_VERIFY, **_skip("            self.check_pair(record, holder, entry)\n"),
        tests=[f"{_AC8}.test_a_sidecar_and_an_entry_that_disagree_are_reported"],
        phrases=["verify did not see a sidecar and an entry that disagree"]),
    "verify-sqlite-check-skipped": dict(
        file=_VERIFY, **_skip("            self.check_sqlite(record, entry)\n"),
        tests=[f"{_AC8}.test_a_record_missing_from_full_text_search_is_reported"],
        phrases=["verify passed a planted defect (row-in-sqlite-found-by-title)"]),
    "verify-edges-check-skipped": dict(
        file=_VERIFY, **_skip("            self.check_edges(record)\n"),
        tests=[f"{_AC8}.test_a_missing_edge_is_reported"],
        phrases=["verify passed a planted defect (edges-exist)"]),
    "verify-chain-check-skipped": dict(
        file=_VERIFY, **_skip("            self.check_chain(record)\n"),
        tests=[f"{_AC8}.test_a_folder_chain_that_breaks_is_reported"],
        phrases=["verify did not see a folder chain break"]),
    "verify-decisions-check-skipped": dict(
        file=_VERIFY, **_skip("            self.check_decisions(record, holder, entry, row, receipt)\n"),
        tests=[f"{_AC8}.test_a_tool_owner_and_an_unconfirmed_public_scope_are_reported"],
        phrases=["verify did not see the tool as an owner"]),
    "verify-ingest-check-skipped": dict(
        file=_VERIFY, **_skip("        self.check_ingest(records)\n"),
        tests=[f"{_AC8}.test_a_new_file_the_walker_would_ingest_is_reported"],
        phrases=["verify passed a planted defect (ingest-finds-nothing-new)"]),
    "verify-seal-check-skipped": dict(
        file=_VERIFY, **_skip("        self.check_seal()\n"),
        tests=[f"{_AC8}.test_a_broken_seal_is_reported"],
        phrases=["verify did not see the seal broken"]),
    "verify-completeness-check-skipped": dict(
        file=_VERIFY,
        old="        if not receipt.baseline_exists:\n",
        new="        if False:\n",
        tests=[f"{_AC8}.test_a_run_that_never_completed_is_reported"],
        phrases=["verify passed a planted defect (run-is-complete)"]),
    "verify-imported-check-skipped": dict(
        file=_VERIFY,
        old="                self.findings[\"entry-is-imported\"].append(\n",
        new="                (lambda *_: None)(\n",
        tests=[f"{_AC8}.test_the_manifest_form_names_an_entry_not_imported_and_an_edit_not_applied"],
        phrases=["verify did not name a manifest entry the run has not imported"]),
    "verify-applied-check-skipped": dict(
        file=_VERIFY,
        old="            if approved.get(\"metadata_digest\") != entry.digest:\n",
        new="            if False:\n",
        tests=[f"{_AC8}.test_the_manifest_form_names_an_entry_not_imported_and_an_edit_not_applied"],
        phrases=["verify passed a planted defect (manifest-is-applied)"]),
    "verify-expectation-unchecked": dict(
        file=_VERIFY,
        old="        if record.expected_sha256 is not None and plain != record.expected_sha256:\n",
        new="        if False:\n",
        tests=[f"{_SB}.test_verify_after_a_reconciled_rebaseline_passes_and_prints_the_history"],
        phrases=["verify did not hold the source to its declared expected sha256"]),
})

# ---- phase 6, part 0: Talos T110's verify mutants, verbatim (mutants_i5.py) -- #
CONTROLS.update({
    "accepted-hash-on-eight-characters": dict(  # MZ1
        file=_VERIFY,
        old="        if plain != record.accepted_plain:",
        new="        if plain[:8] != str(record.accepted_plain)[:8]:",
        tests=[f"{_AC8}.test_an_accepted_hash_that_differs_after_its_eighth_character_is_reported"],
        phrases=["verify passed a planted defect (source-bytes-are-accepted)"]),
    "entry-scope-not-compared": dict(  # MZ3
        file=_VERIFY,
        old=("        for copy, front in labels[1:]:\n"
             "            if front and _norm(front.get(\"extraction_scope\"))"),
        new=("        for copy, front in labels[2:]:\n"
             "            if front and _norm(front.get(\"extraction_scope\"))"),
        tests=[f"{_AC8}.test_an_entry_or_a_row_whose_scope_is_not_the_approved_one_is_reported"],
        phrases=["verify did not compare the entry's scope with the approved one"]),
    "row-description-not-compared": dict(  # MZ6
        file=_VERIFY,
        old="ROW_FILE_FIELDS = (\"title\", \"description\", \"owner\",",
        new="ROW_FILE_FIELDS = (\"title\", \"owner\",",
        tests=[f"{_AC8}.test_a_row_whose_description_alone_differs_from_the_entry_is_reported"],
        phrases=["verify did not compare the row's description with the entry's"]),
})

# ---- phase 3, ruling 2: the folder record ---------------------------------- #
CONTROLS.update({
    "marker-owner-is-the-tool": dict(
        file=_PAIR,
        old=("    walker's write_folder_marker template, with the values the dict carries.\"\"\"\n"
             "    _refuse_unrenderable(meta, edges=\"relationships\")\n"
             "    quote = helpers.quote\n"
             "    return f\"\"\"---\n"
             "uid: {quote(meta['uid'])}\n"
             "type: project\n"
             "status: {meta['status']}\n"
             "title: {quote(meta['title'])}\n"
             "description: {quote(meta['description'])}\n"
             "owner: {_bare_or_quoted(meta['owner'], quote)}\n"),
        new=("    walker's write_folder_marker template, with the values the dict carries.\"\"\"\n"
             "    _refuse_unrenderable(meta, edges=\"relationships\")\n"
             "    quote = helpers.quote\n"
             "    return f\"\"\"---\n"
             "uid: {quote(meta['uid'])}\n"
             "type: project\n"
             "status: {meta['status']}\n"
             "title: {quote(meta['title'])}\n"
             "description: {quote(meta['description'])}\n"
             "owner: import-walker-v1.0.6\n"),
        tests=[f"{_AC2}.test_the_folder_writer_writes_the_manifests_values_in_the_marker_the_mirror_and_the_row"],
        phrases=["the folder marker does not carry the manifest's owner"]),
    "folder-mirror-without-rollback": dict(
        file=_PAIR,
        old=("        _discard([mirror_tmp])\n"
             "        _roll_back_marker(marker, prior, failure)\n"
             "        raise\n"),
        new=("        _discard([mirror_tmp])\n"
             "        raise\n"),
        tests=[f"{_AC5}.test_a_failure_placing_the_folder_mirror_rolls_the_placed_marker_back"],
        phrases=["a folder marker without its mirror"]),
    "member-line-rewritten-when-unchanged": dict(
        file=_PAIR,
        old="    if new == text:\n        return False\n",
        new="    if False:\n        return False\n",
        tests=[f"{_AC2}.test_the_member_line_is_rebuilt_only_when_it_changes_and_stamps_the_editor"],
        phrases=["an unchanged member line rewrote the mirror"]),
    "member-line-keeps-the-old-editor": dict(
        file=_PAIR,
        old=("    new = re.sub(r\"^modified_by: .*$\", lambda _match: f\"modified_by: {stamp}\", new, count=1, "
             "flags=re.MULTILINE)\n"),
        new="",
        tests=[f"{_AC2}.test_the_member_line_is_rebuilt_only_when_it_changes_and_stamps_the_editor"],
        phrases=["without stamping the executive that changed it"]),
    "folder-row-drops-the-description": dict(
        file=_PAIR,
        old="\"uid\": meta[\"uid\"], \"type\": \"project\", \"title\": meta[\"title\"], \"description\": meta[\"description\"],",
        new="\"uid\": meta[\"uid\"], \"type\": \"project\", \"title\": meta[\"title\"], \"description\": \"\",",
        tests=[f"{_AC2}.test_the_folder_writer_writes_the_manifests_values_in_the_marker_the_mirror_and_the_row"],
        phrases=["the folder's index row does not carry description"]),
})

# AC2's batch-tool witness (Argus A215 evt 3000): the batch path drops ONE metadata value on its way to the pair writer.
_AC2_BATCH = f"{MODULE}.OnePairWriterOnEveryPath"      # the witness is mixed into the class the locked AC2 command names
CONTROLS.update({
    "batch-path-drops-the-description": dict(
        file="lib/import_apply.py",
        old='            uid=uid, title=source.name, owner=metadata["owner"], description=metadata["description"],\n',
        new='            uid=uid, title=source.name, owner=metadata["owner"], description="",\n',
        tests=[f"{_AC2_BATCH}.test_the_named_values_are_asserted_on_both_sides",
               f"{_AC2_BATCH}.test_the_pairs_are_byte_identical_but_for_exactly_the_two_author_stamps"],
        phrases=["the description the walker wrote is not on the batch side's",
                 "the batch tool and the walker wrote different sidecar bytes beyond the two author stamps"]),
})


def _run_tests(tests):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *tests],
                          cwd=str(TOOLS), capture_output=True, text=True, env=env, timeout=1800)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


_AC3P = _AC3     # the class the spec's locked AC3 command collects (Metis 1597)
_AC3P_PRINCIPAL = f"{_AC3P}.test_with_no_owner_and_no_executive_the_sole_human_principal_is_the_owner_on_every_surface"
CONTROLS.update({
    # AC3 on L4's resolver: the Studio's principal as the owner at plan, as the actor at apply, in the stamps, and the exact string of a retyped owner.
    "principal-fallback-removed-at-plan": dict(
        file=_MANIFEST,
        old="        value, _source = import_owner.resolve_owner(context.studio_root)\n",
        new=("        raise import_owner.OwnerUnresolved('control: no principal')\n"
             "        value, _source = import_owner.resolve_owner(context.studio_root)\n"),
        tests=[_AC3P_PRINCIPAL],
        phrases=["plan refused for want of an owner with a sole human principal"]),
    "principal-fallback-removed-at-apply": dict(
        file=_APPLY,
        old="        if self.actor is None:\n            try:\n                self.actor = import_owner.resolve_owner(self.studio_root)[0]\n",
        new="        if False:\n            try:\n                self.actor = import_owner.resolve_owner(self.studio_root)[0]\n",
        tests=[_AC3P_PRINCIPAL],
        phrases=["apply without an owner or an executive did not use the principal"]),
    "stamps-read-the-named-executive-not-the-actor": dict(
        file=_APPLY,
        old=('                "created_by": on_disk["created_by"] if on_disk else self.actor,\n'
             '                "modified": today, "modified_by": self.actor}\n'),
        new=('                "created_by": on_disk["created_by"] if on_disk else self.executive,\n'
             '                "modified": today, "modified_by": self.executive}\n'),
        tests=[f"{_AC3P}.test_the_executive_beats_the_principal_and_the_manifests_owner_beats_both"],
        phrases=["the owner is the manifest's and the actor the principal when the run names no executive"]),
    "owner-written-bare-by-the-pair-writer": dict(
        file=_PAIR,
        old="    return import_owner.yaml_scalar(text) if _TOKEN.fullmatch(text) else quote(text)\n",
        new="    return text if _TOKEN.fullmatch(text) else quote(text)\n",
        tests=[f"{_AC3P}.test_the_pair_writers_scalar_helper_quotes_what_a_yaml_reader_would_retype",
               f"{_AC3P}.test_an_owner_a_yaml_reader_would_retype_keeps_its_exact_string_on_every_surface"],
        phrases=["which a YAML reader retypes", "did not keep its string in the"]),
})


def run_control(name):
    import signal
    spec = CONTROLS[name]
    rc, out = _run_tests(spec["tests"])
    if rc != 0 or not re.search(r"^OK", out, re.MULTILINE):
        print(out[-3000:])
        print(f"CONTROL VOID {name}: the targets are not green unmutated (exit {rc})")
        return 0
    ran = re.search(r"^Ran (\d+) test", out, re.MULTILINE)
    print(f"baseline: green unmutated, ran {ran.group(1) if ran else '?'}")
    target = TOOLS / spec["file"]
    original = target.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    text = original.decode("utf-8")
    hits = text.count(spec["old"])
    if hits != 1:
        print(f"CONTROL VOID {name}: the anchor is found {hits} times in {spec['file']}, not once")
        return 0
    mutated = text.replace(spec["old"], spec["new"], 1)

    def restore():
        target.write_bytes(original)
        if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"RESTORE FAILED for {target}: bytes differ from the original")

    class _Interrupted(Exception):
        pass

    def on_signal(signum, _frame):
        raise _Interrupted(signum)

    previous = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        target.write_text(mutated, encoding="utf-8")
        if target.read_text(encoding="utf-8") != mutated:
            print(f"CONTROL VOID {name}: {spec['file']} does not hold the mutation")
            return 0
        print(f"CONTROL APPLIED {name}: {spec['file']}: {spec['old'].strip()[:120]!r} -> {spec['new'].strip()[:120]!r}")
        rc, out = _run_tests(spec["tests"])
    except _Interrupted as signum:
        print(f"CONTROL INTERRUPTED {name} by signal {signum}; restoring")
        return 0
    finally:
        restore()
        for s, handler in previous.items():
            signal.signal(s, handler)
        print(f"restored {spec['file']} byte-identical (sha256 {digest[:12]})")
    if rc == 0:
        print(f"MISSED {name}: the targets stayed green with the mechanism removed")
        return 0
    failures = re.findall(r"^FAIL: (\S+)", out, re.MULTILINE)
    errors = re.findall(r"^ERROR: (\S+)", out, re.MULTILINE)
    if errors or not failures:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red by error, not by assertion ({len(errors)} error(s))")
        return 0
    missing = [phrase for phrase in spec["phrases"] if phrase not in out]
    if missing:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red, but not for the intended reason; missing {missing}")
        return 0
    print(f"CAUGHT {name}: {len(failures)} assertion failure(s) in {sorted(set(failures))}")
    for phrase in spec["phrases"]:
        said = next(line for line in out.splitlines() if phrase in line)
        print(f"  asserted: {said.strip()[:240]}")
    return 1


# --------------------------------------------------------------------------- #
# Phase 6 (AC14): a source that already carries an identity. Every fixture is   #
# made by a real writer (the walker's create-sidecar, write_sidecar and         #
# write_folder_marker; the pair writer) and indexed by the real indexer.        #
# --------------------------------------------------------------------------- #

LEGACY_DIR = "projects/legacy"
CURRENT = "projects/legacy/current.txt"
FOREIGN = "projects/legacy/foreign.txt"
#: A source whose folder holds a .tropo-studio/ copied from another Studio: its sidecar alone.
COPIED = "projects/copied/minutes.txt"
#: A folder holding another Studio's .tropo-studio/ with its folder marker, and a file under it.
OTHER = "projects/other-studio"
OTHER_FILE = "projects/other-studio/plan.txt"
CHARTER = "projects/records/charter.md"
FOREIGN_UID = "0badc0ffee01"
FOREIGN_MARKER_UID = "0badc0ffee02"
FOREIGN_PARENT = "0badc0ffee03"
LEGACY_RECEIPT = "legacy.jsonl"
LOCK = ".tropo-studio/reconciler/.lock"


def legacy_home():
    """lib/legacy_home.py, the one declaration of the retained-copy home's name (None when it is not built)."""
    load_walker()
    try:
        return importlib.import_module("lib.legacy_home")
    except ImportError:
        return None


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


#: Runs the real apply (the batch tool's main) and SIGKILLs itself at one of AC14's three points for one source:
#: `line` just after its legacy.jsonl line, `copy` just after its retained copy, `overwrite` just after its new pair
#: (before its entries.jsonl line). argv is <tools> <point> <source> <apply arguments...>.
LEGACY_KILL_DRIVER = '''import importlib.util, os, signal, sys
tools, point, target = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, tools)
spec = importlib.util.spec_from_file_location("tropo_import_batch_killed", tools + "/tropo-import-batch.py")
batch = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = batch
spec.loader.exec_module(batch)
from lib import import_apply, import_pair
real_append, real_retain, real_write = import_apply.append_line, import_apply.retain_copy, import_pair.write_pair
def die():
    os.kill(os.getpid(), signal.SIGKILL)
def append(path, record):
    real_append(path, record)
    if point == "line" and path.name == "legacy.jsonl" and record.get("path") == target:
        die()
def retain(*args, **kwargs):
    result = real_retain(*args, **kwargs)
    if point == "copy":
        die()
    return result
def write(studio_root, sidecar_path, meta, *args, **kwargs):
    result = real_write(studio_root, sidecar_path, meta, *args, **kwargs)
    if point == "overwrite" and meta.get("source_path") == target:
        die()
    return result
import_apply.append_line = append
import_apply.retain_copy = retain
import_pair.write_pair = write
sys.exit(batch.main(sys.argv[4:]))
'''


class LegacyStudio(ApplyStudio):
    """ApplyStudio, plus sources that already carry an identity, each made by a real writer."""

    def source(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def walker_record(self, rel: str, text: str = "kept\n") -> str:
        """A record of THIS Studio: the walker's create-sidecar writes the pair and its index row (and the folder's
        marker, mirror and row when the folder is not governed yet)."""
        path = self.source(rel, text)
        with telemetry_redirected(), quiet():
            create_sidecar(self.walker, self.root, path)
        uid = self.uid(rel)
        self.case.assertIn(uid, index_rows(self.root), "FIXTURE DID NOT PLANT: the walker's record is not indexed")
        return uid

    def foreign_sidecar(self, rel: str, *, uid: str = FOREIGN_UID, parent: str = FOREIGN_PARENT,
                        source_path=None) -> bytes:
        """A sidecar another Studio wrote (by the walker's own write_sidecar): its uid registered nowhere here unless
        the caller names one that is."""
        path = self.root / rel
        if not path.exists():
            self.source(rel, "from elsewhere\n")
        data = path.read_bytes()
        sidecar = self.sidecar(rel)
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        with quiet():
            self.walker.write_sidecar(sidecar, uid, path.name, source_path or f"../{path.name}", rel, len(data),
                                      FIXED_ISO, sha256_of(data), "sha256", parent, owner=TOOL_OWNER)
        return sidecar.read_bytes()

    def foreign_marker(self, rel: str, uid: str = FOREIGN_MARKER_UID) -> bytes:
        """A folder marker another Studio wrote (the walker's own write_folder_marker), registered nowhere here."""
        folder = self.root / rel
        folder.mkdir(parents=True, exist_ok=True)
        with quiet():
            self.walker.write_folder_marker(folder, uid, folder.name, rel, FOREIGN_PARENT, owner=TOOL_OWNER)
        return self.marker(rel).read_bytes()

    def legacy_manifest(self, *files, folders=(), owner="alex", run="r1") -> dict:
        data = {"batch": {"run": run}}
        if owner:
            data["batch"]["owner"] = owner
        if folders:
            data["folders"] = [dict(item) if isinstance(item, dict) else {"path": item} for item in folders]
        if files:
            data["files"] = [dict(item) if isinstance(item, dict) else {"source": item} for item in files]
        return data

    def retained(self, rel: str) -> Path:
        """Where the holder of `rel` (a source's sidecar, a folder's marker) is retained: <folder>/<home>/<the holder's
        path under the folder>, the home's name read from its one declaration."""
        home = legacy_home()
        self.case.assertIsNotNone(home, "there is no lib/legacy_home.py: the retained-copy home is not declared")
        path = self.root / rel
        if path.is_dir():
            return path / home.LEGACY_SIDECARS / ".tropo-studio" / ".tropo-folder.md"
        return path.parent / home.LEGACY_SIDECARS / ".tropo-studio" / f"{path.name}.tropo.md"

    def legacy_lines(self, rel: str, run: str = "r1") -> list:
        return [line for line in self.lines(LEGACY_RECEIPT, run) if line.get("path") == rel]

    def all_indexed(self) -> set:
        archive = json_lines(self.root / "vault" / "00-archive-index.jsonl")
        return set(index_rows(self.root)) | {row.get("uid") for row in archive}

    def age_the_dead_lock(self) -> None:
        """A SIGKILLed apply leaves the walker's reconciler lock behind; age it past LOCK_STALE_SECONDS so the walker's
        own stale rule overrides it (as it would an hour later)."""
        lock = self.root / LOCK
        self.case.assertTrue(lock.is_file(), "the killed apply left no lock: it did not hold the lock when it died")
        old = lock.stat().st_mtime - 2 * self.walker.LOCK_STALE_SECONDS
        os.utime(lock, (old, old))


class LegacyIdentityIsPreservedOrRetained(ApplyCase):
    """AC14. A source (or folder) that already carries an identity is classified at plan time (current, foreign,
    inconsistent, unusable) and kept or retained by defined rules. `legacy: preserve`, the default for a current
    identity, keeps the sidecar and its uid and applies to it, in place, only what the manifest sets explicitly.
    `legacy: replace`, the default for a foreign identity, appends a legacy.jsonl line, retains the sidecar's bytes
    under <folder>/.legacy-sidecars/ and verifies them BEFORE anything is written over, and mints a fresh uid. Every
    refusal writes nothing: a byte snapshot is taken around plan and apply."""

    applied_on_setup = False

    def setUp(self) -> None:
        self.assertIsNotNone(load_apply(), "there is no lib/import_apply.py: apply is not built")
        self.studio = LegacyStudio(self, self.walker)
        self.root = self.studio.root

    # -- helpers --------------------------------------------------------------- #

    def assert_refused_writing_nothing(self, data, cause: str, *phrases, extra=()):
        """plan and apply both refuse `cause`, the refusal naming each phrase, and neither writes a byte."""
        before = tree_bytes(self.root)
        plan = self.studio.plan(data)
        self.assertEqual(tree_bytes(self.root), before, "plan wrote")
        apply = self.studio.apply(data, *extra)
        self.assertEqual(tree_bytes(self.root), before,
                         "a refused apply wrote: " + "; ".join(tree_difference(before, tree_bytes(self.root))[:6]))
        for name, proc in (("plan", plan), ("apply", apply)):
            lines = [line for line in proc.stdout.splitlines() if line.startswith("REFUSED:") and f": {cause}: " in line]
            self.assertTrue(proc.returncode == 1 and lines,
                            f"{name} did not refuse ({cause}): exit {proc.returncode}\n{proc.stdout[-2500:]}")
            for phrase in phrases:
                self.assertTrue(any(phrase in line for line in lines),
                                f"{name}'s refusal ({cause}) does not name {phrase!r}: {lines}")
        return plan, apply

    def assert_applied(self, data, *extra, confirm=True):
        proc = self.studio.apply(data, *extra, confirm=confirm)
        self.assertEqual(proc.returncode, 0, f"apply did not complete:\n{proc.stdout[-3000:]}{proc.stderr[-1500:]}")
        return proc

    def plan_line(self, proc, rel: str) -> str:
        found = [line for line in proc.stdout.splitlines() if line.startswith("  ") and f" {rel}  owner=" in line]
        self.assertEqual(len(found), 1, f"plan printed no single line for {rel}:\n{proc.stdout[-2500:]}")
        return found[0]

    def assert_verify(self, name: str, phrase: str, data, message: str):
        before = tree_bytes(self.root)
        proc, report = self.studio.verify(data)
        self.assertEqual(tree_bytes(self.root), before, "verify wrote")
        self.assertIsNotNone(report, f"verify printed no report:\n{proc.stdout[-1500:]}{proc.stderr[-800:]}")
        details = findings_of(report, name)
        self.assertTrue(proc.returncode == 1 and check_of(report, name)["status"] == "fail"
                        and any(phrase in detail for detail in details), f"{message}: {details}")

    def replaced(self):
        """A run that replaced a foreign sidecar in a folder governed here: (manifest, the foreign bytes, new uid)."""
        studio = self.studio
        studio.walker_record(CURRENT)
        foreign = studio.foreign_sidecar(FOREIGN)
        data = studio.legacy_manifest(FOREIGN)
        self.assert_applied(data)
        return data, foreign, studio.uid(FOREIGN)

    def kill_at(self, point: str, data, source: str = FOREIGN) -> None:
        driver = self.studio.tmp / "legacy_kill_driver.py"
        driver.write_text(LEGACY_KILL_DRIVER, encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="kill-telemetry-") as telemetry:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            env.update({"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"})
            killed = subprocess.run(
                [sys.executable, "-B", str(driver), str(TOOLS), point, source, "apply", "--studio-root",
                 str(self.root), str(self.studio.write(data)), "--executive", APPLY_EXECUTIVE],
                capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(killed.returncode, -9,
                         f"the driver was not killed at {point}: {killed.stdout[-1500:]}{killed.stderr[-800:]}")
        self.studio.age_the_dead_lock()

    def resume_after(self, point: str):
        """Kill a replace at `point`; the next apply completes, adds no line twice and keeps the retained bytes."""
        studio = self.studio
        studio.walker_record(CURRENT)
        foreign = studio.foreign_sidecar(FOREIGN)
        data = studio.legacy_manifest(FOREIGN)
        self.kill_at(point, data)
        state = {"lines": studio.legacy_lines(FOREIGN), "retained": studio.retained(FOREIGN),
                 "retained_at_kill": studio.retained(FOREIGN).exists(),
                 "sidecar": studio.sidecar(FOREIGN).read_bytes(), "foreign": foreign}
        proc = studio.apply(data)
        self.assertEqual(proc.returncode, 0, f"the apply resumed after a kill at {point} did not complete:\n"
                                             f"{proc.stdout[-2500:]}{proc.stderr[-800:]}")
        lines = studio.legacy_lines(FOREIGN)
        self.assertEqual(len(lines), 1, f"a resumed apply added a second legacy.jsonl line: {lines}")
        new = lines[0]["new_uid"]
        self.assertEqual(studio.uid(FOREIGN), new, "the resumed apply minted another uid than its legacy line names")
        self.assertNotEqual(new, FOREIGN_UID)
        self.assertEqual(state["retained"].read_bytes(), foreign, "the retained bytes changed across the resume")
        entries = [line for line in studio.lines("entries.jsonl") if line["path"] == FOREIGN]
        self.assertEqual(len(entries), 1, f"the resumed apply wrote {len(entries)} entries.jsonl lines for the source")
        self.assertEqual(entries[0]["legacy"]["legacy_uid"], FOREIGN_UID)
        rows = [row.get("action") for row in journal_rows(self.root) if row.get("target_uid") == new]
        self.assertEqual(rows, ["import_batch_create"], f"the journal does not hold one create row for {new}: {rows}")
        self.assertNotIn(FOREIGN_UID, studio.all_indexed(), "the foreign uid joined this Studio's index")
        return state

    # -- classification at plan time ----------------------------------------------- #

    def test_the_plan_prints_each_classification_and_writes_nothing(self):
        studio = self.studio
        current = studio.walker_record(CURRENT)
        studio.foreign_sidecar(FOREIGN)
        before = tree_bytes(self.root)
        proc = studio.plan(studio.legacy_manifest(CURRENT, FOREIGN))
        self.assertEqual(tree_bytes(self.root), before, "plan wrote")
        self.assertEqual(proc.returncode, 0, proc.stdout[-2500:])
        self.assertIn(f"legacy: current uid {current} ", self.plan_line(proc, CURRENT),
                      "plan did not print the current classification")
        self.assertIn("preserve", self.plan_line(proc, CURRENT))
        self.assertIn(f"legacy: foreign uid {FOREIGN_UID} ", self.plan_line(proc, FOREIGN),
                      "plan did not print the foreign classification")
        self.assertIn("replace", self.plan_line(proc, FOREIGN))

    def test_an_unusable_sidecar_is_refused_naming_the_file_and_the_paths(self):
        """Unparseable; and a source_path that does not resolve. Refused before any write; the way forward is by hand."""
        studio = self.studio
        studio.walker_record(CURRENT)
        broken = f"{LEGACY_DIR}/broken.txt"
        studio.source(broken, "broken\n")
        studio.sidecar(broken).write_text("---\nuid: [unclosed\n---\n", encoding="utf-8")
        self.assert_refused_writing_nothing(studio.legacy_manifest(broken), "identity-unusable",
                                            f"{LEGACY_DIR}/.tropo-studio/broken.txt.tropo.md", "cannot be parsed")
        moved = f"{LEGACY_DIR}/moved.txt"
        studio.foreign_sidecar(moved, source_path="../gone.txt")
        self.assert_refused_writing_nothing(studio.legacy_manifest(moved), "identity-unusable",
                                            f"{LEGACY_DIR}/.tropo-studio/moved.txt.tropo.md", FOREIGN_UID,
                                            "'../gone.txt'", moved)

    def test_a_collision_is_refused_and_writes_nothing(self):
        """A record of this Studio already registers the source's path under another uid: the sidecar replaced by one
        from another Studio; then the sidecar gone while the index still registers the path."""
        studio = self.studio
        registered = studio.walker_record(CURRENT)
        studio.foreign_sidecar(CURRENT)
        self.assert_refused_writing_nothing(studio.legacy_manifest(CURRENT), "identity-collision", CURRENT,
                                            registered, FOREIGN_UID)
        studio.sidecar(CURRENT).unlink()
        self.assert_refused_writing_nothing(studio.legacy_manifest(CURRENT), "identity-collision", CURRENT,
                                            registered)

    def test_the_inverse_collision_is_refused_and_the_unrelated_local_entry_stays_byte_identical(self):
        """A sidecar copied from elsewhere whose uid is registered here to an unrelated source (the walker's charter),
        its parent the charter's own: inconsistent, refused naming both paths; the charter is untouched."""
        studio = self.studio
        inverse = f"{LEGACY_DIR}/inverse.txt"
        studio.walker_record(CURRENT)
        studio.foreign_sidecar(inverse, uid=studio.record_uid, parent=studio.records_folder_uid)
        charter = (self.root / "vault" / "files" / f"{studio.record_uid}.md", studio.sidecar(CHARTER))
        kept = ([path.read_bytes() for path in charter], index_rows(self.root)[studio.record_uid])
        self.assert_refused_writing_nothing(studio.legacy_manifest(inverse), "identity-inconsistent",
                                            studio.record_uid, f"'{CHARTER}'", f"'{inverse}'")
        self.assertEqual(([path.read_bytes() for path in charter], index_rows(self.root)[studio.record_uid]), kept,
                         "the unrelated local entry changed")

    def test_a_sidecar_whose_record_has_another_type_is_inconsistent(self):
        studio = self.studio
        uid = studio.walker_record(CURRENT)
        entry = self.root / "vault" / "files" / f"{uid}.md"
        text = entry.read_text(encoding="utf-8")
        self.assertEqual(text.count("type: external-artifact\n"), 1)
        entry.write_text(text.replace("type: external-artifact\n", "type: document\n"), encoding="utf-8")
        self.assertEqual(run_indexer(self.root, "--only", uid).returncode, 0)
        self.assertEqual(index_rows(self.root)[uid]["type"], "document", "FIXTURE DID NOT PLANT: the row's type")
        self.assert_refused_writing_nothing(studio.legacy_manifest(CURRENT), "identity-inconsistent", uid,
                                            "'document'", "'external-artifact'")

    def test_a_sidecar_that_names_another_parent_than_its_record_is_inconsistent(self):
        studio = self.studio
        uid = studio.walker_record(CURRENT)
        registered_parent = str(index_rows(self.root)[uid]["member_of"][0])
        data = (self.root / CURRENT).read_bytes()
        with quiet():
            self.walker.write_sidecar(studio.sidecar(CURRENT), uid, "current.txt", "../current.txt", CURRENT, len(data),
                                      FIXED_ISO, sha256_of(data), "sha256", studio.records_folder_uid, owner=TOOL_OWNER)
        self.assert_refused_writing_nothing(studio.legacy_manifest(CURRENT), "identity-inconsistent", uid,
                                            studio.records_folder_uid, registered_parent)

    def test_a_sidecar_whose_record_is_only_archived_is_refused(self):
        """Talos T110's ruling 5: a sidecar whose uid resolves only to a superseded (archived) row is never preserved
        silently (a refresh would bring it back): refused, naming the uid, its status and its superseded_by."""
        studio = self.studio
        uid = studio.walker_record(CURRENT)
        entry = self.root / "vault" / "files" / f"{uid}.md"
        text = entry.read_text(encoding="utf-8")
        self.assertEqual(text.count("status: active\n"), 1)
        entry.write_text(text.replace("status: active\n", "status: superseded\nsuperseded_by: 0123456789ab\n"),
                         encoding="utf-8")
        self.assertEqual(run_indexer(self.root, "--only", uid).returncode, 0)
        self.assertNotIn(uid, index_rows(self.root), "FIXTURE DID NOT PLANT: the record is not archived")
        self.assert_refused_writing_nothing(studio.legacy_manifest(CURRENT), "registered-record-archived", uid,
                                            "superseded", "0123456789ab")

    def test_an_archived_record_of_the_path_is_no_collision(self):
        """Talos T110's ruling 5, the other half: a superseded record of the path (archived, its sidecar gone) does not
        register the path, so a new import of the source is no collision."""
        studio = self.studio
        uid = studio.walker_record(CURRENT)
        entry = self.root / "vault" / "files" / f"{uid}.md"
        text = entry.read_text(encoding="utf-8")
        entry.write_text(text.replace("status: active\n", "status: superseded\nsuperseded_by: 0123456789ab\n"),
                         encoding="utf-8")
        self.assertEqual(run_indexer(self.root, "--only", uid).returncode, 0)
        studio.sidecar(CURRENT).unlink()
        proc = studio.apply(studio.legacy_manifest(CURRENT))
        self.assertEqual(proc.returncode, 0, f"an archived row collided with a new import of its path:\n"
                                             f"{proc.stdout[-2500:]}")
        self.assertNotEqual(studio.uid(CURRENT), uid)

    # -- legacy: preserve ------------------------------------------------------------ #

    def test_a_current_sidecar_is_preserved_with_its_uid_and_the_manifests_explicit_fields(self):
        """The uid kept, nothing minted; the manifest's explicit description and owner applied to the sidecar in place
        by the pair writer, named in plan and in the journal row; the creator kept, the editor the executive; the
        entry and the row refreshed from it; an inbound reference to the uid stays valid; verify passes."""
        studio = self.studio
        uid = studio.walker_record(CURRENT)
        studio.rewrite_pair(CHARTER, relations=[{"rel": "references", "to": uid}])
        creator = front_of(studio.sidecar(CURRENT))["created_by"]
        indexed = studio.all_indexed()
        data = studio.legacy_manifest({"source": CURRENT, "description": "Kept notes, described"})
        plan = studio.plan(data)
        self.assertEqual(plan.returncode, 0, plan.stdout[-2500:])
        self.assertIn("changes: description, owner", self.plan_line(plan, CURRENT),
                      "plan did not name the fields the preserve changes")
        self.assertIn("tags and relations are added, never removed", self.plan_line(plan, CURRENT),
                      "plan does not say a preserve adds tags and relations and never removes one (ruling 5a on 6b)")
        self.assert_applied(data)
        self.assertEqual(studio.uid(CURRENT), uid, "preserve did not keep the uid")
        self.assertEqual(studio.all_indexed(), indexed, "preserve minted a record")
        sidecar, entry = front_of(studio.sidecar(CURRENT)), front_of(studio.entry(CURRENT))
        row = index_rows(self.root)[uid]
        for copy, front in (("sidecar", sidecar), ("entry", entry), ("index row", row)):
            self.assertEqual((front["description"], front["owner"]), ("Kept notes, described", "alex"),
                             f"the {copy} does not carry the manifest's explicit fields")
        self.assertEqual((sidecar["created_by"], sidecar["modified_by"]), (creator, APPLY_EXECUTIVE))
        rows = [row for row in journal_rows(self.root) if row.get("target_uid") == uid
                and row.get("action") == "import_batch_refresh"]
        self.assertEqual([row["after"].get("changed") for row in rows], [["description", "owner"]],
                         "the journal row does not name the changed fields")
        import sqlite3
        db = sqlite3.connect(f"file:{self.root / 'vault' / '00-index.sqlite'}?mode=ro&immutable=1", uri=True)
        self.assertIsNotNone(db.execute("SELECT 1 FROM edges WHERE src_uid = ? AND rel = 'references' AND dst_uid = ?",
                                        (studio.record_uid, uid)).fetchone(), "the inbound reference broke")
        db.close()
        (line,) = studio.legacy_lines(CURRENT)
        self.assertEqual((line["class"], line["disposition"], line["legacy_uid"], line["new_uid"]),
                         ("current", "preserve", uid, uid))
        proc, report = studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify failed a preserved record:\n{proc.stdout[-2500:]}")
        self.assertEqual(check_of(report, "legacy-disposition")["status"], "pass")

    def test_an_ac3_default_never_overwrites_a_current_sidecars_value(self):
        """Talos T110's ruling 3: the executive as owner, the batch's default scope and its default tags are defaults,
        so a current sidecar's owner, scope and tags stand; a field the manifest sets to the sidecar's own value is
        no change. The pair is not written."""
        studio = self.studio
        studio.walker_record(CURRENT)
        studio.rewrite_pair(CURRENT, owner="dana", tags=["kept"], description="As it was", scope="argo-private")
        pair = (studio.sidecar(CURRENT).read_bytes(), studio.entry(CURRENT).read_bytes())
        data = {"batch": {"run": "r1", "scope": "private", "tags": ["acme"]},
                "files": [{"source": CURRENT, "description": "As it was"}]}
        plan = studio.plan(data, "--executive", APPLY_EXECUTIVE)
        self.assertEqual(plan.returncode, 0, plan.stdout[-2500:])
        line = self.plan_line(plan, CURRENT)
        self.assertIn("changes: none", line, "a default was planned over a current sidecar's value")
        self.assertIn("owner=dana", line)
        self.assertIn("scope=argo-private", line)
        self.assert_applied(data)
        self.assertEqual((studio.sidecar(CURRENT).read_bytes(), studio.entry(CURRENT).read_bytes()), pair,
                         "a default overwrote a current sidecar's value")
        (entry_line,) = [item for item in studio.lines("entries.jsonl") if item["path"] == CURRENT]
        metadata = entry_line["metadata"]
        self.assertEqual((metadata["owner"], metadata["tags"], metadata["scope"]), ("dana", ["kept"], "argo-private"))

    def test_a_preserved_record_whose_scope_is_public_needs_the_explicit_confirmation(self):
        """Talos T110's reading (ruling 3): an effective scope that is public after the overlay needs --confirm-public,
        as any public scope does; without it apply refuses by name and writes nothing, and verify then passes."""
        studio = self.studio
        studio.walker_record(CURRENT)
        studio.rewrite_pair(CURRENT, scope="external")
        data = studio.legacy_manifest(CURRENT)
        plan = studio.plan(data)
        self.assertEqual(plan.returncode, 0, plan.stdout[-2500:])
        self.assertTrue(any(line.startswith("WARNING:") and CURRENT in line and "'external'" in line
                            for line in plan.stdout.splitlines()), f"plan did not warn of the public scope:\n{plan.stdout}")
        before = tree_bytes(self.root)
        refused = studio.apply(data, confirm=False)
        self.assertEqual(tree_bytes(self.root), before, "an unconfirmed public preserve wrote")
        self.assertTrue(refused.returncode == 1 and "confirm-public-required" in refused.stdout,
                        f"a preserved public record was applied without --confirm-public:\n{refused.stdout[-2000:]}")
        self.assert_applied(data)
        proc, _report = studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify failed a confirmed public preserve:\n{proc.stdout[-2500:]}")

    def test_a_preserved_record_whose_owner_is_a_tool_is_refused_until_the_manifest_names_one(self):
        """A walker record's owner is the walker; with no batch.owner the executive is a default and does not overwrite
        it (ruling 3), and AC3 never lets a tool own a record: refused by name, the cure named. The walker itself no
        longer writes a tool as owner (AC3), so the record is planted the way an older walker left it."""
        studio = self.studio
        studio.walker_record(CURRENT)
        studio.rewrite_pair(CURRENT, owner=TOOL_OWNER)
        owner = front_of(studio.sidecar(CURRENT))["owner"]
        self.assertTrue(str(owner).startswith("import-walker"), f"FIXTURE DID NOT PLANT: the owner is {owner!r}")
        self.assert_refused_writing_nothing(studio.legacy_manifest(CURRENT, owner=None), "owner-is-the-tool",
                                            str(owner), "batch.owner")

    def test_the_runs_own_records_are_not_reclassified_and_take_an_amended_batch_default(self):
        """The receipt's own-record rule comes before the classification: a record the run created takes an amended
        batch default (here a tag) as an amendment, where a preserved record of another origin would not."""
        studio = self.studio
        self.assert_applied(studio.manifest())
        data = studio.manifest()
        data["batch"]["tags"] = ["acme", "partner"]
        self.assert_applied(data)
        self.assertEqual(front_of(studio.sidecar(NOTES)).get("tags"), ["acme", "partner"],
                         "a record the run created was reclassified and kept its old batch tags")
        self.assertEqual(studio.lines(LEGACY_RECEIPT), [], "the run's own records were written as legacy sidecars")

    # -- legacy: replace ----------------------------------------------------------------- #

    def test_preserve_on_a_foreign_sidecar_is_refused_with_the_instruction_to_use_replace(self):
        studio = self.studio
        studio.walker_record(CURRENT)
        studio.foreign_sidecar(FOREIGN)
        self.assert_refused_writing_nothing(studio.legacy_manifest({"source": FOREIGN, "legacy": "preserve"}),
                                            "legacy-preserve-foreign", FOREIGN_UID, "legacy: replace")

    def test_a_foreign_sidecar_is_retained_byte_identical_and_a_fresh_uid_is_minted(self):
        """The spec's AC14 fixture and its two named controls: the bytes retained under the home with their sha256 in
        legacy.jsonl, a fresh uid minted and registered, the foreign uid never in the index; the receipt and the
        baseline carry the legacy uid, the retained path and the sha256; verify passes; a repeat writes nothing."""
        studio = self.studio
        data, foreign, new = self.replaced()
        retained = studio.retained(FOREIGN)
        self.assertTrue(retained.is_file(), "the foreign sidecar was written over without its retained copy")
        self.assertEqual(retained.read_bytes(), foreign, "the retained copy is not the foreign sidecar's bytes")
        self.assertNotEqual(new, FOREIGN_UID, "the foreign uid was reused for the new record")
        self.assertIn(new, index_rows(self.root), "the fresh uid is not registered")
        self.assertNotIn(FOREIGN_UID, studio.all_indexed(), "the foreign uid joined this Studio's index")
        relpath = retained.relative_to(self.root).as_posix()
        (line,) = studio.legacy_lines(FOREIGN)
        self.assertEqual((line["class"], line["disposition"], line["legacy_uid"], line["new_uid"],
                          line["retained_path"], line["plain_sha256"]),
                         ("foreign", "replace", FOREIGN_UID, new, relpath, sha256_of(foreign)))
        baseline = json.loads(studio.receipt("baseline.json").read_text(encoding="utf-8"))
        for where, item in (("entries.jsonl", next(i for i in studio.lines("entries.jsonl") if i["path"] == FOREIGN)),
                            ("baseline.json", next(i for i in baseline["entries"] if i["path"] == FOREIGN))):
            legacy = item.get("legacy") or {}
            self.assertEqual((legacy.get("legacy_uid"), legacy.get("retained_path"), legacy.get("plain_sha256")),
                             (FOREIGN_UID, relpath, sha256_of(foreign)), f"{where} does not carry the legacy record")
        proc, report = studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify failed a clean replace:\n{proc.stdout[-2500:]}")
        self.assertIn(FOREIGN, check_of(report, "legacy-disposition")["covered"])
        before = tree_bytes(self.root)
        self.assert_applied(data)
        self.assertEqual(tree_bytes(self.root), before, "a repeat of a replace wrote")

    def test_a_kill_just_after_the_legacy_line_resumes_and_the_copy_came_after_the_line(self):
        state = self.resume_after("line")
        self.assertEqual(len(state["lines"]), 1, "the killed apply had not written its legacy.jsonl line")
        self.assertFalse(state["retained_at_kill"], "the retained copy was made before the legacy line was durable")
        self.assertEqual(state["sidecar"], state["foreign"], "the sidecar was written over before its retained copy")

    def test_a_kill_just_after_the_retained_copy_resumes_and_nothing_was_written_over_yet(self):
        state = self.resume_after("copy")
        self.assertEqual(len(state["lines"]), 1, "the retained copy was made before the legacy line was durable")
        self.assertTrue(state["retained_at_kill"], "the kill after the copy found no retained copy")
        self.assertEqual(state["sidecar"], state["foreign"],
                         "the sidecar was written over before its retained copy was verified")

    def test_a_kill_just_after_the_overwrite_resumes_as_the_runs_own_record(self):
        state = self.resume_after("overwrite")
        self.assertNotEqual(state["sidecar"], state["foreign"], "the kill came before the overwrite")
        self.assertIn(state["lines"][0]["new_uid"], state["sidecar"].decode("utf-8"))

    def test_the_legacy_line_is_durable_before_the_retained_copy(self):
        """The order is the contract (ruling 1): at the moment the line is appended there is no retained copy yet."""
        studio = self.studio
        studio.walker_record(CURRENT)
        studio.foreign_sidecar(FOREIGN)
        apply = load_apply()
        real = apply.append_line
        seen = []

        def append_and_look(path, record):
            if path.name == LEGACY_RECEIPT:
                seen.append(studio.retained(FOREIGN).exists())
            return real(path, record)

        with mock.patch.object(apply, "append_line", append_and_look):
            code, out, _err = studio.apply_here(studio.legacy_manifest(FOREIGN))
        self.assertEqual(code, 0, out[-2500:])
        self.assertEqual(seen, [False], "the retained copy was made before the legacy line was durable")

    def test_a_retained_copy_that_does_not_verify_stops_the_run_before_the_sidecar_is_written_over(self):
        studio = self.studio
        studio.walker_record(CURRENT)
        foreign = studio.foreign_sidecar(FOREIGN)
        retained = studio.retained(FOREIGN)
        pair = load_pair()
        real_stage = pair._stage

        def corrupt_the_copy(final, data):
            if Path(final) == retained:
                data = data + b"corrupted in flight\n"
            return real_stage(final, data)

        with mock.patch.object(pair, "_stage", corrupt_the_copy):
            code, out, _err = studio.apply_here(studio.legacy_manifest(FOREIGN))
        self.assertEqual(code, 1, f"a retained copy that does not hold the legacy bytes did not stop the run:\n"
                                  f"{out[-2000:]}")
        self.assertEqual(studio.sidecar(FOREIGN).read_bytes(), foreign,
                         "the sidecar was written over before its retained copy verified")
        self.assertTrue(retained.is_file(), "the importer deleted a retained copy")

    def test_a_retained_path_that_holds_other_bytes_is_refused_and_never_overwritten(self):
        studio = self.studio
        studio.walker_record(CURRENT)
        foreign = studio.foreign_sidecar(FOREIGN)
        retained = studio.retained(FOREIGN)
        retained.parent.mkdir(parents=True)
        retained.write_bytes(b"someone's own notes\n")
        self.assert_refused_writing_nothing(studio.legacy_manifest(FOREIGN), "retained-copy-exists",
                                            sha256_of(b"someone's own notes\n"), sha256_of(foreign))
        self.assertEqual(retained.read_bytes(), b"someone's own notes\n")

    # -- replace on a current identity ----------------------------------------------- #

    def test_replace_on_a_current_sidecar_is_refused_naming_the_inbound_references(self):
        studio = self.studio
        uid = studio.walker_record(CURRENT)
        studio.rewrite_pair(CHARTER, relations=[{"rel": "references", "to": uid}])
        data = studio.legacy_manifest({"source": CURRENT, "legacy": "replace"})
        plan = studio.plan(data)
        self.assertEqual(plan.returncode, 0, plan.stdout[-2500:])
        self.assertTrue(any(line.startswith("WARNING:") and uid in line and "1 inbound reference" in line
                            and "--confirm-replace-current" in line for line in plan.stdout.splitlines()),
                        f"plan did not warn of the replace of a current identity:\n{plan.stdout[-2500:]}")
        before = tree_bytes(self.root)
        proc = studio.apply(data)
        self.assertEqual(tree_bytes(self.root), before, "an unconfirmed replace of a current identity wrote")
        lines = [line for line in proc.stdout.splitlines() if ": confirm-replace-current-required: " in line]
        self.assertTrue(proc.returncode == 1 and lines, f"a current identity was replaced without the flag:\n"
                                                        f"{proc.stdout[-2500:]}")
        self.assertTrue(uid in lines[0] and "1 inbound reference" in lines[0],
                        f"the refusal does not name the uid and the inbound references: {lines}")

    def test_replace_on_a_current_sidecar_with_the_flag_archives_the_old_entry_with_superseded_by(self):
        studio = self.studio
        uid = studio.walker_record(CURRENT)
        studio.rewrite_pair(CHARTER, relations=[{"rel": "references", "to": uid}])
        old_sidecar = studio.sidecar(CURRENT).read_bytes()
        old_entry = self.root / "vault" / "files" / f"{uid}.md"
        data = studio.legacy_manifest({"source": CURRENT, "legacy": "replace"})
        self.assert_applied(data, "--confirm-replace-current")
        new = studio.uid(CURRENT)
        self.assertNotEqual(new, uid, "the current uid was kept by a replace")
        self.assertTrue(old_entry.is_file(), "the replaced record's entry was deleted")
        front = front_of(old_entry)
        self.assertEqual((front.get("status"), str(front.get("superseded_by"))), ("superseded", new),
                         "the old entry was not archived with superseded_by the new uid")
        self.assertNotIn(uid, index_rows(self.root), "the old record is still in the current index")
        archived = [row for row in json_lines(self.root / "vault" / "00-archive-index.jsonl") if row.get("uid") == uid]
        self.assertEqual([str(row.get("superseded_by")) for row in archived], [new])
        self.assertEqual(studio.retained(CURRENT).read_bytes(), old_sidecar, "the current sidecar was not retained")
        (line,) = studio.legacy_lines(CURRENT)
        self.assertEqual((line["class"], line["disposition"], line["legacy_uid"], line["new_uid"],
                          line["inbound_references"]), ("current", "replace", uid, new, 1))
        proc, _report = studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify failed a confirmed replace:\n{proc.stdout[-2500:]}")
        repeat = studio.apply(data, "--confirm-replace-current")
        self.assertEqual(repeat.returncode, 0, f"a repeat of a confirmed replace was refused:\n{repeat.stdout[-2000:]}")

    # -- folder markers ------------------------------------------------------------------ #

    def test_a_current_folder_marker_is_preserved_and_the_manifests_fields_applied_in_place(self):
        studio = self.studio
        uid = studio.records_folder_uid
        creator = front_of(studio.marker("projects/records"))["created_by"]
        data = studio.legacy_manifest(folders=[{"path": "projects/records", "class": "records",
                                                "description": "Records of the partner"}])
        plan = studio.plan(data)
        self.assertEqual(plan.returncode, 0, plan.stdout[-2500:])
        line = self.plan_line(plan, "projects/records")
        self.assertIn(f"legacy: current uid {uid} ", line, "plan did not classify the folder's marker as current")
        self.assertIn("changes: class, description, owner", line, "plan did not name the fields the preserve changes")
        self.assert_applied(data)
        marker, row = front_of(studio.marker("projects/records")), index_rows(self.root)[uid]
        self.assertEqual(str(marker["uid"]), uid, "preserve did not keep the folder's uid")
        for copy, front in (("marker", marker), ("index row", row)):
            self.assertEqual((front.get("class"), front.get("description"), front.get("owner")),
                             ("records", "Records of the partner", "alex"),
                             f"the {copy} does not carry the manifest's explicit fields")
        self.assertEqual((marker["created_by"], marker["modified_by"]), (creator, APPLY_EXECUTIVE))

    def foreign_marker_world(self, *, folder_entry: bool):
        """A folder another Studio governed (its marker, and one sidecar in it that names the marker's uid as its parent),
        and the manifest that imports the file: with a `folders` entry for the folder, or without one (the folder is then
        the file's own folder, which the manifest names no entry for)."""
        studio = self.studio
        marker_bytes = studio.foreign_marker(OTHER)
        studio.foreign_sidecar(OTHER_FILE, uid="0badc0ffee04", parent=FOREIGN_MARKER_UID)
        return marker_bytes, studio.legacy_manifest(OTHER_FILE, folders=[OTHER] if folder_entry else ())

    def assert_marker_retained_like_a_file_sidecar(self, marker_bytes: bytes, data) -> None:
        """AC14, as amended (A213 2705, 2712): a foreign folder marker under replace is retained EXACTLY as a file sidecar is.
        The interim refusal `legacy-marker-home-unruled` (Talos T110's 6b) waited for the ruling that makes the retained home
        a name no reader treats as live; the amendment is that ruling."""
        studio = self.studio
        self.assert_applied(data)
        retained = studio.retained(OTHER)
        self.assertTrue(retained.is_file(), "the foreign folder marker was not retained under the home")
        self.assertEqual(retained.read_bytes(), marker_bytes, "the retained folder marker is not byte-identical")
        lines = studio.legacy_lines(OTHER)
        self.assertEqual(len(lines), 1, f"the receipt does not hold exactly one legacy line for the folder: {lines}")
        fresh = studio.uid(OTHER)
        self.assertNotEqual(fresh, FOREIGN_MARKER_UID, "the foreign folder uid was reused")
        line = lines[0]
        self.assertEqual((line["kind"], line["class"], line["disposition"], line["legacy_uid"], line["new_uid"],
                          line["retained_path"], line["plain_sha256"]),
                         ("folder", "foreign", "replace", FOREIGN_MARKER_UID, fresh,
                          retained.relative_to(self.root).as_posix(), sha256_of(marker_bytes)),
                         "the receipt's legacy line for the folder does not record the legacy uid, the fresh uid, the "
                         "retained path and the sha256")
        indexed = studio.all_indexed()
        self.assertNotIn(FOREIGN_MARKER_UID, indexed, "the foreign folder uid joined this Studio's index")
        self.assertIn(fresh, indexed, "the folder's fresh uid is not indexed")

    def assert_nothing_live_comes_from_the_retained_marker(self, data) -> None:
        """No governed folder, no sidecar event and no validator finding comes from the retained marker (amended AC14)."""
        studio, home = self.studio, legacy_home().LEGACY_SIDECARS
        patterns = self.walker.parse_tropoignore(self.root)
        governed = [folder for folder, _marker in self.walker.find_governed_folders(self.root, patterns)]
        self.assertEqual([folder for folder in governed if home in folder.relative_to(self.root).parts], [],
                         "the walker found a governed folder in a retained folder marker's home")
        self.assertIn(self.root / OTHER, governed, "the walker lost the folder whose marker was replaced")
        events = []
        with quiet():
            for folder in governed:
                self.walker._detect_deltas_in_folder(folder, self.root, patterns, events)
        self.assertEqual([event for event in events if home in json.dumps(event)], [],
                         "the walker emitted an event from a retained folder marker")
        validator = load_validator()
        for name in ("check_sidecar_source_pairing", "check_uid_stability_across_tier", "check_sidecar_entry_parity"):
            findings, _checked, _defects = getattr(validator, name)(self.root)
            self.assertEqual([line for line in findings if home in line], [],
                             f"the validator's {name} printed a finding for a retained folder marker")
        proc, _report = studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify failed the replace:\n{proc.stdout[-2000:]}")

    def test_a_folder_marker_from_another_studio_is_retained_like_a_file_sidecar(self):
        """A manifest `folders` entry for a folder whose marker another Studio wrote: classified foreign, replaced by default,
        its bytes retained under the home, a fresh uid, nothing live from the retained copy."""
        marker_bytes, data = self.foreign_marker_world(folder_entry=True)
        self.assert_marker_retained_like_a_file_sidecar(marker_bytes, data)
        self.assert_nothing_live_comes_from_the_retained_marker(data)

    def test_the_marker_of_a_files_own_folder_the_manifest_names_no_entry_for_is_retained_too(self):
        """The same, for the folder the manifest names no entry for (the file's own folder): the walker's implicit-folder path."""
        marker_bytes, data = self.foreign_marker_world(folder_entry=False)
        self.assert_marker_retained_like_a_file_sidecar(marker_bytes, data)
        self.assert_nothing_live_comes_from_the_retained_marker(data)

    def test_a_source_whose_folder_holds_another_studios_sidecar_is_replaced_and_no_reader_errs(self):
        """The spec's fixture, a source with a .tropo-studio folder from another Studio (its sidecar alone; the marker
        case refuses above): replaced. The walker's marker discovery and per-folder scan do not see the retained
        copy, the validator's two sweeps print no [ERROR] line (its WARN on the copy is open, not pinned), and the
        walker's ingest finds nothing new (verify passes)."""
        studio = self.studio
        foreign = studio.foreign_sidecar(COPIED)
        data = studio.legacy_manifest(COPIED)
        self.assert_applied(data)
        retained = studio.retained(COPIED)
        self.assertEqual(retained.read_bytes(), foreign, "the copied sidecar was not retained byte-identical")
        home = legacy_home().LEGACY_SIDECARS
        patterns = self.walker.parse_tropoignore(self.root)
        governed = [folder for folder, _marker in self.walker.find_governed_folders(self.root, patterns)]
        self.assertFalse([folder for folder in governed if home in folder.parts],
                         "the walker found a governed folder in the retained home")
        events = []
        with quiet():
            for folder in governed:
                self.walker._detect_deltas_in_folder(folder, self.root, patterns, events)
        self.assertFalse([event for event in events if home in json.dumps(event)],
                         f"the walker's per-folder scan saw the retained copy: {events}")
        validator = load_validator()
        for name in ("check_sidecar_source_pairing", "check_uid_stability_across_tier"):
            findings, _checked, _defects = getattr(validator, name)(self.root)
            self.assertFalse([line for line in findings if "[ERROR]" in line],
                             f"the validator's {name} printed an ERROR: {findings}")
        proc, _report = studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify failed the replace:\n{proc.stdout[-2500:]}")
        self.assertEqual(retained.read_bytes(), foreign, "a reader changed the retained copy")

    # -- the home: one declaration, Studio state ------------------------------------------- #

    def test_the_retained_home_is_named_once_in_one_leaf_module(self):
        """Argus A212's condition 1, as Talos T110 asked for it in 6b: the name is one constant in a stdlib-only leaf
        module; the importer's own files import it and spell it nowhere else."""
        home = legacy_home()
        self.assertIsNotNone(home, "there is no lib/legacy_home.py: the retained-copy home is not declared")
        name = home.LEGACY_SIDECARS
        files = [BATCH_TOOL, *sorted((TOOLS / "lib").glob("import_*.py")), TOOLS / "lib" / "package_state_exclusions.py",
                 TOOLS / "lib" / "legacy_home.py"]
        spelled = {path.relative_to(TOOLS).as_posix(): path.read_text(encoding="utf-8").count(name) for path in files}
        self.assertEqual({path: count for path, count in spelled.items() if count},
                         {"lib/legacy_home.py": 1}, "the retained home's name is spelled more than once")
        tree = ast.parse((TOOLS / "lib" / "legacy_home.py").read_text(encoding="utf-8"))
        imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        self.assertTrue(imported <= {"__future__"}, f"lib/legacy_home.py is not a leaf: it imports {imported}")

    def test_retained_copies_and_the_legacy_receipt_are_studio_state_that_never_ships(self):
        home = legacy_home()
        self.assertIsNotNone(home, "there is no lib/legacy_home.py: the retained-copy home is not declared")
        exclusions = importlib.import_module("lib.package_state_exclusions")
        for rel in (f"projects/x/{home.LEGACY_SIDECARS}/.tropo-studio/a.txt.tropo.md",
                    f"{home.LEGACY_SIDECARS}/.tropo-studio/b.md.tropo.md", f"{RECEIPTS}/r1/{LEGACY_RECEIPT}"):
            with self.subTest(path=rel):
                self.assertTrue(exclusions.is_studio_state(rel), f"{rel} would ship in a box")
        self.assertIn("legacy", exclusions.why_excluded(f"projects/x/{home.LEGACY_SIDECARS}/.tropo-studio/a.txt.tropo.md"))
        self.assertFalse(exclusions.is_studio_state("projects/x/legacy-sidecars/a.txt"),
                         "a folder merely named like the home is not state")

    def test_package_state_exclusions_loads_by_path_with_no_lib_package(self):
        """The release tools load lib/package_state_exclusions.py BY PATH, in processes where `lib` is another package or none (tropo-build-release.py,
        tropo-ship-list.py, tropo-generate-package-operations.py, the Fresh-Box matrix's production suites): it may depend on a sibling only by path.
        `from lib import legacy_home` there is an ImportError in such a process (the Fresh-Box gate's package-state suite was red on it, and so was the
        applier's bootstrap fixture, which hand-lists the files it copies)."""
        home = legacy_home()
        self.assertIsNotNone(home, "there is no lib/legacy_home.py: the retained-copy home is not declared")
        code = ("import importlib.util, sys\n"
                "spec = importlib.util.spec_from_file_location('psx_by_path', sys.argv[1])\n"
                "module = importlib.util.module_from_spec(spec)\n"
                "spec.loader.exec_module(module)\n"
                "assert module.is_studio_state(f'x/{sys.argv[2]}/.tropo-studio/a.md.tropo.md')\n"
                "print('loaded')\n")
        with tempfile.TemporaryDirectory(prefix="psx-by-path-") as tmp:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            proc = subprocess.run([sys.executable, "-S", "-B", "-c", code, str(TOOLS / "lib" / "package_state_exclusions.py"), home.LEGACY_SIDECARS],
                                  cwd=tmp, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual((proc.returncode, proc.stdout.strip()), (0, "loaded"),
                         f"package_state_exclusions.py does not load by path with no `lib` package:\n{proc.stderr[-1200:]}")

    def test_a_legacy_line_that_cannot_be_read_is_refused_like_any_receipt_line(self):
        """The receipt's protections cover legacy.jsonl (Talos T110's ruling 1): it is read whole, as the other receipt
        files are, so a line that cannot be read refuses receipt-unreadable, naming the file, and nothing is written."""
        data, _foreign, _new = self.replaced()
        with self.studio.receipt(LEGACY_RECEIPT).open("a", encoding="utf-8") as handle:
            handle.write("{not a json line\n")
        self.assert_refused_writing_nothing(data, "receipt-unreadable", LEGACY_RECEIPT)

    # -- verify's legacy-disposition -------------------------------------------------------- #

    def test_verify_reports_a_retained_copy_altered_or_missing(self):
        data, foreign, _new = self.replaced()
        retained = self.studio.retained(FOREIGN)
        retained.write_bytes(foreign + b"edited\n")
        self.assert_verify("legacy-disposition", "altered", data, "verify did not see a retained copy altered")
        retained.unlink()
        self.assert_verify("legacy-disposition", "missing", data, "verify did not see a retained copy missing")

    def test_verify_reports_a_foreign_uid_found_in_the_index(self):
        data, _foreign, _new = self.replaced()
        stray = self.studio.source(f"{LEGACY_DIR}/stray.txt", "stray\n")
        pair, helpers = load_pair(), self.walker._pair_render_helpers()
        meta = pair.pair_metadata(
            uid=FOREIGN_UID, title="stray.txt", owner="alex", description="", scope="private",
            source_hash=sha256_of(stray.read_bytes()), hash_function="sha256",
            parent=self.studio.uid(LEGACY_DIR), source_filename="stray.txt", source_size_bytes=6,
            source_mtime=FIXED_ISO, sidecar_source_path="../stray.txt", source_path=f"{LEGACY_DIR}/stray.txt",
            original_path=f"{LEGACY_DIR}/stray.txt", sidecar_ref=f"{LEGACY_DIR}/.tropo-studio/stray.txt.tropo.md",
            created=FIXED_DATE, created_by="alex", modified=FIXED_DATE, modified_by="alex")
        pair.write_pair(self.root, self.studio.sidecar(f"{LEGACY_DIR}/stray.txt"), meta, helpers)
        self.assertEqual(run_indexer(self.root, "--only", FOREIGN_UID).returncode, 0)
        self.assertIn(FOREIGN_UID, index_rows(self.root), "FIXTURE DID NOT PLANT: the foreign uid is not indexed")
        self.assert_verify("legacy-disposition", f"{FOREIGN_UID} is in the index", data,
                           "verify did not see a foreign uid in the index")

    def test_verify_holds_the_run_to_the_disposition_the_manifest_names(self):
        data, _foreign, _new = self.replaced()
        data["files"][0]["legacy"] = "preserve"
        self.assert_verify("legacy-disposition", "names preserve", data,
                           "verify did not hold the run to the manifest's disposition")
        proc, _report = self.studio.verify(receipt="r1")
        self.assertEqual(proc.returncode, 0, f"the receipt form failed a clean replace:\n{proc.stdout[-2500:]}")


# ---- phase 6 (AC14): the spec's three controls, then one per behaviour -------- #
_AC14 = f"{MODULE}.LegacyIdentityIsPreservedOrRetained"
_STATE = "lib/package_state_exclusions.py"
_REPLACED = f"{_AC14}.test_a_foreign_sidecar_is_retained_byte_identical_and_a_fresh_uid_is_minted"
_INVERSE = f"{_AC14}.test_the_inverse_collision_is_refused_and_the_unrelated_local_entry_stays_byte_identical"
_PRESERVED = f"{_AC14}.test_a_current_sidecar_is_preserved_with_its_uid_and_the_manifests_explicit_fields"
_UNUSABLE = f"{_AC14}.test_an_unusable_sidecar_is_refused_naming_the_file_and_the_paths"
_REPLACE_CURRENT = f"{_AC14}.test_replace_on_a_current_sidecar_is_refused_naming_the_inbound_references"
_RETAINED_VERIFY = f"{_AC14}.test_verify_reports_a_retained_copy_altered_or_missing"
_WROTE = "a refused apply wrote"

CONTROLS.update({
    # The state rule is loaded by path by the release tools: its dependency on the home's name is by path too (found by the composed-branch census: the
    # Fresh-Box matrix's package-state suite and the applier's bootstrap fixture were red on `from lib import legacy_home`).
    "package-state-exclusions-imports-lib": dict(
        file=_STATE,
        old="legacy_home = _importlib_util.module_from_spec(_legacy_home_spec)\n_legacy_home_spec.loader.exec_module(legacy_home)\n",
        new="from lib import legacy_home\n",
        tests=[f"{_AC14}.test_package_state_exclusions_loads_by_path_with_no_lib_package"],
        phrases=["does not load by path with no `lib` package"]),
    # The spec's AC14 controls.
    "foreign-uid-reused": dict(
        file=_APPLY,
        old="                self.uids[entry.rel] = self._fresh_uid(receipt, entry.rel, entry.legacy)\n",
        new="                self.uids[entry.rel] = held\n",
        tests=[_REPLACED],
        phrases=["the foreign uid was reused for the new record"]),
    "foreign-sidecar-overwritten-unretained": dict(
        file=_APPLY,
        old="            self._retain(entry.legacy)\n",
        new="            pass\n",
        tests=[_REPLACED],
        phrases=["the foreign sidecar was written over without its retained copy"]),
    "uid-alone-is-current": dict(
        file=_MANIFEST,
        old="    disagree = _disagreements(kind, rel, front, legacy.row)\n",
        new="    disagree = []\n",
        tests=[_INVERSE],
        phrases=[_WROTE]),
    # Classification: each condition of inconsistent and unusable; registered-record-archived; archived rows.
    "type-not-compared": dict(
        file=_MANIFEST,
        old="    if _text(row.get(\"type\")) != want:\n",
        new="    if False:\n",
        tests=[f"{_AC14}.test_a_sidecar_whose_record_has_another_type_is_inconsistent"],
        phrases=[_WROTE]),
    "path-not-compared": dict(
        file=_MANIFEST,
        old="    if registered != expected:\n",
        new="    if False:\n",
        tests=[_INVERSE],
        phrases=[_WROTE]),
    "association-not-compared": dict(
        file=_MANIFEST,
        old="    if _first(front.get(\"member_of\")) != _first(row.get(\"member_of\")):\n",
        new="    if False:\n",
        tests=[f"{_AC14}.test_a_sidecar_that_names_another_parent_than_its_record_is_inconsistent"],
        phrases=[_WROTE]),
    "unparseable-sidecar-read": dict(
        file=_MANIFEST,
        old="        return legacy.classed(UNUSABLE, f\"it cannot be parsed: {problem}\")\n",
        new="        front = {}\n",
        tests=[_UNUSABLE],
        phrases=["does not name 'cannot be parsed'"]),
    "source-path-not-resolved": dict(
        file=_MANIFEST,
        old=("        if target is None or not target.exists():\n"
             "            return legacy.classed(UNUSABLE, f\"its source_path {written!r} does not resolve to an existing "
             "file (the \"\n"
             "                                            f\"source is {rel})\")\n"
             "        if target != (context.studio_root / rel).resolve():\n"
             "            return legacy.classed(UNUSABLE, f\"its source_path {written!r} resolves to {target}, not to "
             "the source \"\n"
             "                                            f\"{rel}\")\n"),
        new="",
        tests=[_UNUSABLE],
        phrases=[_WROTE]),
    "archived-record-preserved": dict(
        file=_MANIFEST,
        old="    if legacy.cls == CURRENT and legacy.archived:\n",
        new="    if False:\n",
        tests=[f"{_AC14}.test_a_sidecar_whose_record_is_only_archived_is_refused"],
        phrases=[_WROTE]),
    "archived-row-collides": dict(
        file=_MANIFEST,
        old="            if name == index_surfaces.CURRENT_INDEX_NAME and not _archived(row):\n",
        new="            if True:\n",
        tests=[f"{_AC14}.test_an_archived_record_of_the_path_is_no_collision"],
        phrases=["an archived row collided with a new import of its path"]),
    # Phase 7 re-aims it: the kill-window record is now the run's own (its intent line), not a current one.
    "current-classified-foreign": dict(
        file=_MANIFEST,
        old="    return legacy.classed(CURRENT)\n",
        new="    return legacy.classed(FOREIGN)\n",
        tests=[f"{_AC14}.test_a_current_sidecar_is_preserved_with_its_uid_and_the_manifests_explicit_fields"],
        phrases=["projects/legacy/.tropo-studio/.tropo-folder.md is a foreign folder marker"]),
    "classification-not-printed": dict(
        file=_BATCH,
        old="    if note:\n        line += f\"  {note}\"\n",
        new="    if False:\n        line += f\"  {note}\"\n",
        tests=[f"{_AC14}.test_the_plan_prints_each_classification_and_writes_nothing"],
        phrases=["plan did not print the current classification"]),
    # Preserve: the uid kept; only explicit fields; the changed fields named; public needs its confirm; no tool owner.
    "preserve-mints-a-uid": dict(
        file=_APPLY,
        old="                self.uids[entry.rel] = held or receipt.recorded_uid(entry.rel) or self._mint()\n",
        new="                self.uids[entry.rel] = self._mint()\n",
        tests=[_PRESERVED],
        phrases=["preserve did not keep the uid"]),
    "default-overwrites-sidecar": dict(
        file=_MANIFEST,
        old="    if context.owner_from == \"manifest\":\n",
        new="    if context.owner is not None:\n",
        tests=[f"{_AC14}.test_an_ac3_default_never_overwrites_a_current_sidecars_value"],
        phrases=["a default was planned over a current sidecar's value"]),
    "changed-fields-unnamed": dict(
        file=_APPLY,
        old="            after[\"changed\"] = list(entry.changed)  # AC14: a preserve's refresh names the fields it changed\n",
        new="            pass\n",
        tests=[_PRESERVED],
        phrases=["the journal row does not name the changed fields"]),
    "public-preserved-without-confirm": dict(
        file=_MANIFEST,
        old="        entry.scope, entry.scope_from = existing, where\n",
        new="        pass\n",
        tests=[f"{_AC14}.test_a_preserved_record_whose_scope_is_public_needs_the_explicit_confirmation"],
        phrases=["plan did not warn of the public scope"]),
    "preserved-tool-owner-accepted": dict(
        file=_MANIFEST,
        old="        if not entry.owner or _is_a_tool(context, entry.owner):\n",
        new="        if False:\n",
        tests=[f"{_AC14}.test_a_preserved_record_whose_owner_is_a_tool_is_refused_until_the_manifest_names_one"],
        phrases=[_WROTE]),
    "preserve-on-foreign-accepted": dict(
        file=_MANIFEST,
        old=("        if legacy.cls == FOREIGN:\n"
             "            found.append(Refusal(entry.label, \"legacy\", \"legacy-preserve-foreign\",\n"),
        new=("        if False:\n"
             "            found.append(Refusal(entry.label, \"legacy\", \"legacy-preserve-foreign\",\n"),
        tests=[f"{_AC14}.test_preserve_on_a_foreign_sidecar_is_refused_with_the_instruction_to_use_replace"],
        phrases=["plan did not refuse (legacy-preserve-foreign)"]),
    # Replace: the order (line, verified copy, overwrite), create-only, the resume.
    "retained-copy-before-line": dict(
        file=_APPLY,
        old="            self._legacy_line(context, entry, uid)\n            self._retain(entry.legacy)\n",
        new="            self._retain(entry.legacy)\n            self._legacy_line(context, entry, uid)\n",
        tests=[f"{_AC14}.test_the_legacy_line_is_durable_before_the_retained_copy",
               f"{_AC14}.test_a_kill_just_after_the_legacy_line_resumes_and_the_copy_came_after_the_line"],
        phrases=["the retained copy was made before the legacy line was durable"]),
    "copy-not-verified-before-overwrite": dict(
        file=_APPLY,
        old="    if copied != expected:\n",
        new="    if False:\n",
        tests=[f"{_AC14}.test_a_retained_copy_that_does_not_verify_stops_the_run_before_the_sidecar_is_written_over"],
        phrases=["a retained copy that does not hold the legacy bytes did not stop the run"]),
    "retained-copy-overwritten": dict(
        file=_MANIFEST,
        old="        if held != legacy.sha256:\n",
        new="        if False:\n",
        tests=[f"{_AC14}.test_a_retained_path_that_holds_other_bytes_is_refused_and_never_overwritten"],
        phrases=[_WROTE]),
    "legacy-line-not-recognised": dict(
        file=_MANIFEST,
        old="        return self.legacy_uid(path)\n",
        new="        return None\n",
        tests=[f"{_AC14}.test_a_kill_just_after_the_overwrite_resumes_as_the_runs_own_record"],
        phrases=["the apply resumed after a kill at overwrite did not complete"]),
    "resume-mints-again": dict(
        file=_APPLY,
        old=("        if line and line.get(\"legacy_uid\") == legacy.uid and line.get(\"new_uid\"):\n"
             "            return str(line[\"new_uid\"])\n"),
        new="        if False:\n            return str(line[\"new_uid\"])\n",
        tests=[f"{_AC14}.test_a_kill_just_after_the_legacy_line_resumes_and_the_copy_came_after_the_line"],
        phrases=["a resumed apply added a second legacy.jsonl line"]),
    # Replace on a current identity: the flag, the count, the archive.
    "replace-current-unconfirmed": dict(
        file=_APPLY,
        old="    if confirm_replace_current:\n        return []\n",
        new="    if True:\n        return []\n",
        tests=[_REPLACE_CURRENT],
        phrases=["an unconfirmed replace of a current identity wrote"]),
    "inbound-references-uncounted": dict(
        file=_MANIFEST,
        old="        legacy.inbound = inbound_references(context, legacy.uid)\n",
        new="        legacy.inbound = 0\n",
        tests=[_REPLACE_CURRENT],
        phrases=["plan did not warn of the replace of a current identity"]),
    "replaced-current-not-archived": dict(
        file=_APPLY,
        old="            self._archive(record[\"legacy_uid\"], uid)\n",
        new="            pass\n",
        tests=[f"{_AC14}.test_replace_on_a_current_sidecar_with_the_flag_archives_the_old_entry_with_superseded_by"],
        phrases=["the old entry was not archived with superseded_by the new uid"]),
    # The folder marker's interim refusal (Talos T110's 6b, `legacy-marker-home-unruled`) is LIFTED (A213 2705, 2712): its
    # control, which removed the refusal, is retired with it. These two remove one part of the retention each.
    "own-folder-marker-replaced-unretained": dict(      # the folder the manifest names no entry for: no retained copy
        file=_APPLY,
        old="            self._retain(legacy)\n        today = self.walker.now_date()\n",
        new="        today = self.walker.now_date()\n",
        tests=[f"{_AC14}.test_the_marker_of_a_files_own_folder_the_manifest_names_no_entry_for_is_retained_too"],
        phrases=["the foreign folder marker was not retained under the home"]),
    "folder-entry-marker-replaced-unretained": dict(    # a manifest folders entry: its legacy line and copy skipped
        file=_APPLY,
        old=("        if entry.replacing:\n            self._legacy_line(context, entry, uid)\n"
             "            self._retain(entry.legacy)\n"),
        new=("        if entry.replacing and entry.kind != \"folder\":\n            self._legacy_line(context, entry, uid)\n"
             "            self._retain(entry.legacy)\n"),
        tests=[f"{_AC14}.test_a_folder_marker_from_another_studio_is_retained_like_a_file_sidecar"],
        phrases=["the foreign folder marker was not retained under the home"]),
    # The home: Studio state; one declaration.
    "legacy-sidecars-ship": dict(
        file=_STATE,
        old="    if set(STATE_SEGMENT_REASONS).intersection(normalised.split(\"/\")):\n        return True\n",
        new="",
        tests=[f"{_AC14}.test_retained_copies_and_the_legacy_receipt_are_studio_state_that_never_ships"],
        phrases=["would ship in a box"]),
    "home-spelled-twice": dict(
        file=_APPLY,
        old="#: Journal actions apply writes (the walker's journal, one row per record written).\n",
        new=("_HOME_COPY = \".legacy-sidecars\"\n"
             "#: Journal actions apply writes (the walker's journal, one row per record written).\n"),
        tests=[f"{_AC14}.test_the_retained_home_is_named_once_in_one_leaf_module"],
        phrases=["the retained home's name is spelled more than once"]),
    # The receipt reads legacy.jsonl whole, as its other files.
    "legacy-receipt-not-read-whole": dict(
        file=_MANIFEST,
        old="        self.legacy = self._jsonl(LEGACY_NAME)\n",
        new="        self.legacy = []\n",
        tests=[f"{_AC14}.test_a_legacy_line_that_cannot_be_read_is_refused_like_any_receipt_line"],
        phrases=["plan did not refuse (receipt-unreadable)"]),
    # verify's legacy-disposition: the check dropped; each planted defect's own line.
    "verify-legacy-check-skipped": dict(
        file=_VERIFY, **_skip("            self.check_legacy(record, receipt)\n"),
        tests=[_RETAINED_VERIFY],
        phrases=["verify did not see a retained copy altered"]),
    "retained-bytes-unchecked": dict(
        file=_VERIFY,
        old="        elif hashlib.sha256(retained.read_bytes()).hexdigest() != legacy.get(\"plain_sha256\"):\n",
        new="        elif False:\n",
        tests=[_RETAINED_VERIFY],
        phrases=["verify did not see a retained copy altered"]),
    "retained-copy-presence-unchecked": dict(
        file=_VERIFY,
        old=("            self.findings[name].append((record.path, f\"{label}: the retained copy "
             "{legacy.get('retained_path')} is \"\n"
             "                                                     \"missing\"))\n"),
        new="            pass\n",
        tests=[_RETAINED_VERIFY],
        phrases=["verify did not see a retained copy missing"]),
    "foreign-uid-in-index-unchecked": dict(
        file=_VERIFY,
        old="            if old in current or old in archived:\n",
        new="            if False:\n",
        tests=[f"{_AC14}.test_verify_reports_a_foreign_uid_found_in_the_index"],
        phrases=["verify did not see a foreign uid in the index"]),
    "legacy-disposition-unchecked": dict(
        file=_VERIFY,
        old="            if named != disposition:\n",
        new="            if False:\n",
        tests=[f"{_AC14}.test_verify_holds_the_run_to_the_disposition_the_manifest_names"],
        phrases=["verify did not hold the run to the manifest's disposition"]),
})


# --------------------------------------------------------------------------- #
# Phase 7, part 0 (Talos T110's ruling 2 on 6b): the kill window between a pair #
# commit and its targeted refresh, closed by a write-ahead intent line.         #
# --------------------------------------------------------------------------- #

INTENTS_RECEIPT = "intents.jsonl"

#: Runs the real apply (the batch tool's main) and SIGKILLs itself at the targeted index refresh of the record a holder
#: file carries, BEFORE that refresh runs: the pair (or the folder's marker and mirror) is committed and has no index
#: row yet. argv is <tools> <holder path> <apply arguments...>.
INDEX_KILL_DRIVER = '''import importlib.util, os, re, signal, sys
tools, holder = sys.argv[1], sys.argv[2]
sys.path.insert(0, tools)
spec = importlib.util.spec_from_file_location("tropo_import_batch_killed", tools + "/tropo-import-batch.py")
batch = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = batch
spec.loader.exec_module(batch)
from lib import import_apply
real = import_apply.refresh_index
def held():
    try:
        found = re.search(r'^uid: "?([0-9a-f]+)"?$', open(holder, encoding="utf-8").read(), re.M)
    except OSError:
        return None
    return found.group(1) if found else None
def refresh_or_die(studio_root, uid, indexer):
    if uid == held():
        os.kill(os.getpid(), signal.SIGKILL)
    return real(studio_root, uid, indexer)
import_apply.refresh_index = refresh_or_die
sys.exit(batch.main(sys.argv[3:]))
'''


#: Runs the real apply and SIGKILLs itself just after the intent line of one path is appended (before its commit).
#: argv is <tools> <path> <apply arguments...>.
INTENT_KILL_DRIVER = '''import importlib.util, os, signal, sys
tools, target = sys.argv[1], sys.argv[2]
sys.path.insert(0, tools)
spec = importlib.util.spec_from_file_location("tropo_import_batch_killed", tools + "/tropo-import-batch.py")
batch = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = batch
spec.loader.exec_module(batch)
from lib import import_apply
real = import_apply.append_line
def append_then_die(path, record):
    real(path, record)
    if path.name == "intents.jsonl" and record.get("path") == target:
        os.kill(os.getpid(), signal.SIGKILL)
import_apply.append_line = append_then_die
sys.exit(batch.main(sys.argv[3:]))
'''


class AKillBeforeTheIndexRowResumesTheRunsOwnRecord(ApplyCase):
    """AC5 with AC14's defaults (Talos T110's phase-7 Part 0): a run stopped after a pair commit and before its
    targeted refresh left a record registered nowhere, which AC14 alone would classify foreign and, with `replace` the
    foreign default, replace: its own sidecar retained, a fresh uid, an orphaned entry file. A write-ahead intent line
    (the run, the path, the uid, the holder), appended and flushed BEFORE each pair commit, lets the next run recognise
    the record as its own: it completes it (the index row, one entries.jsonl line, one create journal row), writes no
    retained copy, mints no second uid and leaves one entry file."""

    applied_on_setup = False

    def setUp(self) -> None:
        self.assertIsNotNone(load_apply(), "there is no lib/import_apply.py: apply is not built")
        self.studio = LegacyStudio(self, self.walker)
        self.root = self.studio.root

    def kill_before_the_index_row(self, holder: Path) -> str:
        """The real apply of the fixture manifest, SIGKILLed at the targeted refresh of what `holder` carries."""
        driver = self.studio.tmp / "index_kill_driver.py"
        driver.write_text(INDEX_KILL_DRIVER, encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="kill-telemetry-") as telemetry:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            env.update({"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"})
            killed = subprocess.run(
                [sys.executable, "-B", str(driver), str(TOOLS), str(holder), "apply", "--studio-root",
                 str(self.root), str(self.studio.write(self.studio.manifest())), "--executive", APPLY_EXECUTIVE,
                 "--confirm-public"], capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(killed.returncode, -9, f"the driver was not killed: {killed.stdout[-1500:]}{killed.stderr[-800:]}")
        uid = str(self.walker.parse_frontmatter(holder).get("uid"))
        self.assertNotIn(uid, index_rows(self.root), "the kill came after the record was indexed")
        self.studio.age_the_dead_lock()
        return uid

    def entry_files(self, key: str, value: str) -> list:
        return sorted(path.name for path in (self.root / "vault" / "files").glob("*.md")
                      if str(front_of(path).get(key)) == value)

    def assert_resumed(self, rel: str, uid: str, key: str, value: str) -> None:
        proc = self.studio.apply()
        self.assertEqual(proc.returncode, 0, f"the resumed apply did not complete:\n{proc.stdout[-2500:]}")
        self.assertEqual(self.studio.uid(rel), uid, "the resumed apply minted a second uid for its own record")
        self.assertFalse([path for path in self.root.rglob("*") if legacy_home().LEGACY_SIDECARS in path.parts],
                         "the resumed apply retained its own record as a legacy sidecar")
        self.assertIn(uid, index_rows(self.root), "the resumed apply did not index the run's own record")
        self.assertEqual(self.entry_files(key, value), [f"{uid}.md"], "the record does not have exactly one entry file")
        lines = [line for line in self.studio.lines("entries.jsonl") if line["path"] == rel]
        self.assertEqual(len(lines), 1, f"the record has {len(lines)} entries.jsonl lines")
        self.assertNotIn("legacy", lines[0], "the run's own record was recorded as a legacy identity")
        intents = [(line["path"], line["uid"]) for line in self.studio.lines(INTENTS_RECEIPT)]
        self.assertEqual(len(intents), len(set(intents)), f"the receipt holds a duplicate intent line: {intents}")
        self.assertEqual(self.studio.lines(LEGACY_RECEIPT), [], "the resumed apply wrote a legacy.jsonl line")
        rows = [row.get("action") for row in journal_rows(self.root) if row.get("target_uid") == uid]
        self.assertEqual(len(rows), 1, f"the record has the journal rows {rows}, not one")
        self.assertTrue(rows[0].endswith("create"), f"the record's one journal row is {rows[0]}, not its create")

    def test_a_kill_after_a_files_pair_and_before_its_index_row_resumes_the_runs_own_record(self):
        """The brief, a file entry with no `legacy` key (so AC14's foreign default would replace it)."""
        uid = self.kill_before_the_index_row(self.studio.sidecar(BRIEF))
        intents = [line for line in self.studio.lines(INTENTS_RECEIPT) if line["path"] == BRIEF]
        self.assertEqual([line["uid"] for line in intents], [uid], "no intent line names the committed pair")
        self.assert_resumed(BRIEF, uid, "source_path", BRIEF)

    def test_a_kill_after_a_folder_entrys_record_and_before_its_index_row_resumes_the_runs_own_record(self):
        """The folder entry: its marker and mirror committed, no row (AC14 alone would refuse its replace)."""
        uid = self.kill_before_the_index_row(self.studio.marker(DEMO))
        self.assert_resumed(DEMO, uid, "folder_marker_path", f"{DEMO}/.tropo-studio/.tropo-folder.md")

    def test_a_kill_after_a_folder_the_manifest_names_no_entry_for_resumes_the_runs_own_folder(self):
        """The dated-style subfolder apply creates for a file (no entry names it): the same window, the same
        recognition; it has no entries.jsonl line of its own, so its index row and its one journal row are what the
        resumed run must finish."""
        uid = self.kill_before_the_index_row(self.studio.marker(EMAILS))
        proc = self.studio.apply()
        self.assertEqual(proc.returncode, 0, f"the resumed apply did not complete:\n{proc.stdout[-2500:]}")
        self.assertEqual(self.studio.uid(EMAILS), uid, "the resumed apply minted a second uid for its own folder")
        self.assertIn(uid, index_rows(self.root), "the resumed apply did not index the run's own folder")
        self.assertFalse([path for path in self.root.rglob("*") if legacy_home().LEGACY_SIDECARS in path.parts],
                         "the resumed apply retained its own folder's marker as a legacy sidecar")
        self.assertEqual(self.entry_files("folder_marker_path", f"{EMAILS}/.tropo-studio/.tropo-folder.md"),
                         [f"{uid}.md"], "the folder does not have exactly one mirror")
        rows = [row.get("action") for row in journal_rows(self.root) if row.get("target_uid") == uid]
        self.assertEqual(rows, ["import_batch_folder_create"], f"the folder has the journal rows {rows}, not one")
        self.assertEqual(str(front_of(self.studio.sidecar(KICKOFF))["member_of"][0]), uid,
                         "the file in the folder is not its member")

    def test_a_kill_after_the_intent_line_and_before_the_commit_resumes_under_the_same_uid(self):
        """Written after the cure (it pins the dedupe of the intent line): the line is durable, the pair never placed;
        the resumed run commits the record under the uid its line names and writes no second line for it."""
        driver = self.studio.tmp / "intent_kill_driver.py"
        driver.write_text(INTENT_KILL_DRIVER, encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="kill-telemetry-") as telemetry:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
            env.update({"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"})
            killed = subprocess.run(
                [sys.executable, "-B", str(driver), str(TOOLS), BRIEF, "apply", "--studio-root", str(self.root),
                 str(self.studio.write(self.studio.manifest())), "--executive", APPLY_EXECUTIVE, "--confirm-public"],
                capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(killed.returncode, -9, f"the driver was not killed: {killed.stdout[-1500:]}{killed.stderr[-800:]}")
        self.assertIsNone(self.studio.uid(BRIEF), "the kill came after the pair was committed")
        (intent,) = [line for line in self.studio.lines(INTENTS_RECEIPT) if line["path"] == BRIEF]
        self.studio.age_the_dead_lock()
        proc = self.studio.apply()
        self.assertEqual(proc.returncode, 0, f"the resumed apply did not complete:\n{proc.stdout[-2500:]}")
        self.assertEqual(self.studio.uid(BRIEF), intent["uid"], "the resumed run did not commit under its intent's uid")
        lines = [line["uid"] for line in self.studio.lines(INTENTS_RECEIPT) if line["path"] == BRIEF]
        self.assertEqual(lines, [intent["uid"]], f"the resumed run wrote a second intent line for one record: {lines}")

    def test_a_refused_index_refresh_resumes_from_the_attempt_line_alone(self):
        """Ruling 4 on phase 7, the second recognition path alone: the folder entry's targeted refresh refused (the
        vault made unwritable), so its record is registered nowhere; its intent line removed, as in a receipt written
        before phase 7. Only the attempt line (a caught failure records the uid) recognises it: the resume completes
        under that uid and retains nothing."""
        vault = self.root / "vault"
        os.chmod(vault, 0o555)
        self.addCleanup(os.chmod, vault, 0o755)
        try:
            first = self.studio.apply()
        finally:
            os.chmod(vault, 0o755)
        self.assertEqual(first.returncode, 1, "the index refresh was not refused")
        uid = self.studio.uid(DEMO)
        self.assertNotIn(uid, index_rows(self.root), "FIXTURE DID NOT PLANT: the folder is indexed")
        failed = [item["uid"] for item in self.studio.lines("attempts.jsonl")[0]["entries"] if item["outcome"] == "failed"]
        self.assertEqual(failed, [uid], "FIXTURE DID NOT PLANT: the attempt does not record the folder's uid")
        self.studio.receipt(INTENTS_RECEIPT).unlink()
        proc = self.studio.apply()
        self.assertEqual(proc.returncode, 0, f"the attempt line alone did not recognise the run's own record:\n"
                                             f"{proc.stdout[-2000:]}")
        self.assertEqual(self.studio.uid(DEMO), uid)
        self.assertIn(uid, index_rows(self.root))
        self.assertFalse([path for path in self.root.rglob("*") if legacy_home().LEGACY_SIDECARS in path.parts])

    def test_the_intent_line_is_durable_before_each_record_is_committed(self):
        """The order is the contract: every pair, folder entry and folder the run creates has its intent line, flushed,
        before the writer places it, and an exact repeat writes no intent line."""
        apply, pair = load_apply(), load_pair()
        events = []
        real_append, real_pair, real_folder = apply.append_line, pair.write_pair, pair.write_folder

        def append(path, record):
            real_append(path, record)
            if Path(path).name == INTENTS_RECEIPT:
                events.append(("intent", record["uid"]))

        def write_pair(studio_root, sidecar_path, meta, *args, **kwargs):
            events.append(("commit", meta["uid"]))
            return real_pair(studio_root, sidecar_path, meta, *args, **kwargs)

        def write_folder(studio_root, folder_path, meta, *args, **kwargs):
            events.append(("commit", meta["uid"]))
            return real_folder(studio_root, folder_path, meta, *args, **kwargs)

        with mock.patch.object(apply, "append_line", append), mock.patch.object(pair, "write_pair", write_pair), \
                mock.patch.object(pair, "write_folder", write_folder):
            code, out, _err = self.studio.apply_here()
        self.assertEqual(code, 0, out[-2500:])
        commits = [uid for kind, uid in events if kind == "commit"]
        self.assertEqual(len(commits), 5, f"the fixture did not write five records: {events}")
        for uid in commits:
            with self.subTest(uid=uid):
                self.assertIn(("intent", uid), events, f"no intent line was written for {uid}")
                self.assertLess(events.index(("intent", uid)), events.index(("commit", uid)),
                                f"the intent line for {uid} was written after its record was committed")
        before = tree_bytes(self.root)
        repeat = self.studio.apply()
        self.assertEqual((repeat.returncode, tree_bytes(self.root)), (0, before), "an exact repeat wrote a byte")


# ---- phase 7, part 0: the intent line's controls ------------------------------ #
_P0 = f"{MODULE}.AKillBeforeTheIndexRowResumesTheRunsOwnRecord"

CONTROLS.update({
    # Talos T110's control: the intent-line recognition removed, the resumed run replaces (or refuses) its own record.
    "intent-not-recognised": dict(
        file=_MANIFEST,
        old="            return self.intent_uid(path)\n",
        new="            return None\n",
        tests=[f"{_P0}.test_a_kill_after_a_files_pair_and_before_its_index_row_resumes_the_runs_own_record",
               f"{_P0}.test_a_kill_after_a_folder_entrys_record_and_before_its_index_row_resumes_the_runs_own_record"],
        phrases=["the resumed apply minted a second uid for its own record", "the resumed apply did not complete"]),
    "intent-after-commit": dict(
        file=_APPLY,
        old=("            self._intend(context, entry.rel, entry.kind, uid, sidecar, entry.action)\n"
             "            import_pair.write_pair(self.studio_root, sidecar, meta, self.helpers)\n"),
        new=("            import_pair.write_pair(self.studio_root, sidecar, meta, self.helpers)\n"
             "            self._intend(context, entry.rel, entry.kind, uid, sidecar, entry.action)\n"),
        tests=[f"{_P0}.test_the_intent_line_is_durable_before_each_record_is_committed"],
        phrases=["was written after its record was committed"]),
    "own-folder-not-finished": dict(
        file=_APPLY,
        old="                self._finish_own_folder(context, rel, str(held))\n",
        new="",
        tests=[f"{_P0}.test_a_kill_after_a_folder_the_manifest_names_no_entry_for_resumes_the_runs_own_folder"],
        phrases=["the folder has the journal rows"]),
    "intent-written-twice": dict(
        file=_APPLY,
        old="        if line is not None and line.get(\"uid\") == uid:\n            return\n        record = {\"run\"",
        new="        if False:\n            return\n        record = {\"run\"",
        tests=[f"{_P0}.test_a_kill_after_the_intent_line_and_before_the_commit_resumes_under_the_same_uid"],
        phrases=["the resumed run wrote a second intent line for one record"]),
    # Phase 8, ruling 4: the attempt line's recognition removed; the pin that exercises it alone goes red.
    "attempt-not-recognised": dict(
        file=_MANIFEST,
        old="        for source in (self.finished, self.attempted):\n",
        new="        for source in (self.finished,):\n",
        tests=[f"{_P0}.test_a_refused_index_refresh_resumes_from_the_attempt_line_alone"],
        phrases=["the attempt line alone did not recognise the run's own record"]),
})


# --------------------------------------------------------------------------- #
# Phase 7, part 1: AC9, a folder parents to its nearest governed ancestor.      #
# --------------------------------------------------------------------------- #

CLIENT = "projects/client-a"
CONTAINER = "projects/client-a/container"
DATED = "projects/client-a/container/2026-10-06"
MINUTES = "projects/client-a/container/2026-10-06/minutes.txt"


class FoldersParentToTheirNearestGovernedAncestor(ApplyCase):
    """AC9. A folder entry's parent is the manifest's explicit parent, else its nearest governed ancestor (L2's
    resolver, lib/folder_ancestry, which reads the marker of every ancestor, not only the grandparent), and the hub
    only when no governed ancestor exists. A dated subfolder under a container with no marker of its own parents to
    the container's governed ancestor, as a folder entry and as the folder apply creates for a file. The mirror's
    Members line and the folder chain to the root agree; verify reports a chain that reaches the hub or breaks.

    The three-level fixture: client-a governed by the walker (its own record and marker, registered), an unmarked
    container under it, and a dated subfolder with one file under that."""

    applied_on_setup = False

    def setUp(self) -> None:
        self.assertIsNotNone(load_apply(), "there is no lib/import_apply.py: apply is not built")
        self.studio = LegacyStudio(self, self.walker)
        self.root = self.studio.root
        self.studio.walker_record(f"{CLIENT}/overview.md", "# Overview\n")
        self.client_uid = self.studio.uid(CLIENT)
        self.assertIn(self.client_uid, index_rows(self.root), "FIXTURE DID NOT PLANT: client-a is not governed")
        self.studio.source(MINUTES, "minutes\n")
        self.assertFalse((self.root / CONTAINER / ".tropo-studio").exists(), "FIXTURE DID NOT PLANT: the container "
                                                                             "has a marker")

    def parent(self, rel: str) -> str:
        return str(front_of(self.studio.marker(rel))["member_of"][0])

    def apply_ok(self, data):
        proc = self.studio.apply(data)
        self.assertEqual(proc.returncode, 0, f"apply did not complete:\n{proc.stdout[-2500:]}{proc.stderr[-800:]}")
        return proc

    def test_the_nearest_governed_ancestor_is_l2s_resolver_imported_not_copied(self):
        """The brief: L2's resolver (lib/folder_ancestry, f015945ad868) is imported, never copied: plan's parent of a
        folder entry with no explicit parent comes from that function, called on the folder."""
        ancestry = importlib.import_module("lib.folder_ancestry")
        batch = load_batch()
        calls = []
        real = ancestry.nearest_governed_folder_uid

        def recorded(folder, **kwargs):
            calls.append(Path(folder).resolve())
            return real(folder, **kwargs)

        with mock.patch.object(ancestry, "nearest_governed_folder_uid", recorded), telemetry_redirected(), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = batch.main(["plan", "--studio-root", str(self.root),
                               str(self.studio.write(self.studio.legacy_manifest(MINUTES, folders=[DATED])))])
        self.assertEqual(code, 0, out.getvalue()[-2000:])
        self.assertIn((self.root / DATED).resolve(), calls,
                      "plan did not take the folder's parent from L2's resolver (lib/folder_ancestry)")

    def test_a_dated_folder_entry_under_an_unmarked_container_parents_to_the_containers_governed_ancestor(self):
        self.apply_ok(self.studio.legacy_manifest(MINUTES, folders=[DATED]))
        self.assertEqual(self.parent(DATED), self.client_uid,
                         "the dated subfolder did not parent to the container's governed ancestor")

    def test_a_dated_subfolder_no_entry_names_parents_to_the_containers_governed_ancestor(self):
        self.apply_ok(self.studio.legacy_manifest(MINUTES))
        self.assertEqual(self.parent(DATED), self.client_uid,
                         "the dated subfolder apply created did not parent to the container's governed ancestor")

    def test_an_explicit_parent_wins_over_the_nearest_governed_ancestor(self):
        data = self.studio.legacy_manifest(MINUTES, folders=[{"path": DATED, "parent": self.studio.records_folder_uid}])
        self.apply_ok(data)
        self.assertEqual(self.parent(DATED), self.studio.records_folder_uid, "the manifest's explicit parent was ignored")

    def test_a_folder_entry_under_another_folder_entry_parents_to_it_through_an_unmarked_container(self):
        """The nearest governed ancestor can be a folder entry of the same manifest, not on disk before apply."""
        top = "projects/new-co"
        dated = f"{top}/container/2026-10-07"
        self.studio.source(f"{dated}/notes.txt", "notes\n")
        self.apply_ok(self.studio.legacy_manifest(f"{dated}/notes.txt", folders=[top, dated]))
        self.assertEqual(self.parent(dated), self.studio.uid(top),
                         "the folder entry did not parent to the folder entry above it")

    def test_with_no_governed_ancestor_a_folder_parents_to_the_hub_and_verify_names_it(self):
        solo = "projects/solo"
        self.studio.source(f"{solo}/a.txt", "a\n")
        data = self.studio.legacy_manifest(f"{solo}/a.txt", folders=[solo])
        self.apply_ok(data)
        self.assertEqual(self.parent(solo), self.walker.TROPO_WORK_L0_UID,
                         "a folder with no governed ancestor did not parent to the hub")
        proc, report = self.studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify failed a folder that legitimately reaches the hub:\n"
                                             f"{proc.stdout[-2000:]}")
        self.assertTrue(any("hub" in detail for detail in findings_of(report, "folder-chains-to-a-root")),
                        "verify did not name the folder that reaches the hub")

    def test_the_members_line_and_the_folder_chain_to_the_root_agree(self):
        data = self.studio.legacy_manifest(MINUTES, folders=[DATED])
        self.apply_ok(data)
        dated, minutes = self.studio.uid(DATED), self.studio.uid(MINUTES)
        self.assertEqual(str(front_of(self.studio.sidecar(MINUTES))["member_of"][0]), dated)
        mirror = (self.root / "vault" / "files" / f"{dated}.md").read_text(encoding="utf-8")
        self.assertIn(minutes, mirror.split("## Members", 1)[-1], "the dated folder's Members line does not list its file")
        rows, chain, current = index_rows(self.root), [], dated
        while current and current != self.walker.TROPO_WORK_L0_UID and len(chain) < 10:
            chain.append(current)
            current = str((rows.get(current) or {}).get("member_of", [None])[0])
        self.assertEqual(chain[:2], [dated, self.client_uid], f"the folder chain is {chain}")
        self.assertEqual(current, self.walker.TROPO_WORK_L0_UID, f"the folder chain breaks at {current}")
        proc, report = self.studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify failed the run:\n{proc.stdout[-2500:]}")
        self.assertEqual(check_of(report, "folder-chains-to-a-root")["status"], "pass")

    def test_verify_reports_a_folder_parented_to_the_hub_past_its_governed_ancestor(self):
        """A planted defect: the dated folder's record rewritten (by the folder writer, then --only) to parent to the
        hub, while its nearest governed ancestor is client-a and the manifest declared no parent."""
        data = self.studio.legacy_manifest(MINUTES, folders=[DATED])
        self.apply_ok(data)
        pair, helpers = load_pair(), self.walker._pair_render_helpers()
        uid = self.studio.uid(DATED)
        front = front_of(self.studio.marker(DATED))
        meta = pair.folder_metadata(
            uid=uid, title=str(front["title"]), owner=str(front["owner"]), description=str(front["description"]),
            folder_class=front.get("class"), tags=front.get("tags") or [], relations=front.get("relationships") or [],
            scope="private", parent=self.walker.TROPO_WORK_L0_UID, source_folder_name=str(front["source_folder_name"]),
            original_path=str(front["original_path"]), marker_ref=f"{DATED}/.tropo-studio/.tropo-folder.md",
            created=str(front["created"]), created_by=str(front["created_by"]), modified=str(front["modified"]),
            modified_by=str(front["modified_by"]))
        pair.write_folder(self.root, self.root / DATED, meta, helpers,
                          members_section=self.walker._build_mirror_members_section(self.root, uid))
        self.assertEqual(run_indexer(self.root, "--only", uid).returncode, 0)
        proc, report = self.studio.verify(data)
        details = findings_of(report, "folder-chains-to-a-root")
        self.assertTrue(proc.returncode == 1 and any(f"nearest governed ancestor is {self.client_uid}" in detail
                                                     for detail in details),
                        f"verify did not report a folder parented to the hub past its governed ancestor: {details}")

    def test_verify_reports_a_folder_no_entry_names_parented_to_the_hub_past_its_governed_ancestor(self):
        """The same planted defect on the dated subfolder apply created for the file (written after the cure: it pins
        verify's reading of the run's intent lines of kind folder)."""
        data = self.studio.legacy_manifest(MINUTES)
        self.apply_ok(data)
        uid = self.studio.uid(DATED)
        mirror = self.root / "vault" / "files" / f"{uid}.md"
        text = mirror.read_text(encoding="utf-8")
        self.assertEqual(text.count(f'member_of:\n  - "{self.client_uid}"\n'), 1, "FIXTURE DID NOT PLANT: the mirror")
        mirror.write_text(text.replace(f'member_of:\n  - "{self.client_uid}"\n',
                                       f'member_of:\n  - "{self.walker.TROPO_WORK_L0_UID}"\n'), encoding="utf-8")
        self.assertEqual(run_indexer(self.root, "--only", uid).returncode, 0)
        proc, report = self.studio.verify(data)
        details = findings_of(report, "folder-chains-to-a-root")
        self.assertTrue(proc.returncode == 1 and any(DATED in detail and f"nearest governed ancestor is "
                                                     f"{self.client_uid}" in detail for detail in details),
                        f"verify did not report the folder it created parented past its governed ancestor: {details}")

    # -- phase 8, Talos T110's ruling 3: an ancestor's marker that is not this Studio's ---------------------------- #

    def assert_refused_writing_nothing(self, data, cause: str, *phrases):
        before = tree_bytes(self.root)
        for name, run in (("plan", self.studio.plan), ("apply", self.studio.apply)):
            proc = run(data)  # one at a time: plan's refusal is asserted before apply runs
            self.assertEqual(tree_bytes(self.root), before, f"a refused {name} wrote")
            lines = [line for line in proc.stdout.splitlines() if line.startswith("REFUSED:") and f": {cause}: " in line]
            self.assertTrue(proc.returncode == 1 and lines, f"{name} did not refuse ({cause}):\n{proc.stdout[-2000:]}")
            for phrase in phrases:
                self.assertTrue(any(phrase in line for line in lines), f"the refusal ({cause}) does not name {phrase!r}")

    def test_an_ancestor_marker_from_another_studio_is_refused_for_a_folder_entry(self):
        """The middle folder carries another Studio's marker: plan refuses (it never climbs past it), naming the
        marker, its uid and the folder, before any write."""
        self.studio.foreign_marker(CONTAINER)
        self.assert_refused_writing_nothing(self.studio.legacy_manifest(MINUTES, folders=[DATED]),
                                            "ancestor-marker-foreign", f"{CONTAINER}/.tropo-studio/.tropo-folder.md",
                                            FOREIGN_MARKER_UID, DATED)

    def test_an_ancestor_marker_from_another_studio_is_refused_for_the_folder_apply_would_create(self):
        self.studio.foreign_marker(CONTAINER)
        self.assert_refused_writing_nothing(self.studio.legacy_manifest(MINUTES), "ancestor-marker-foreign",
                                            FOREIGN_MARKER_UID, DATED)

    def test_an_explicit_parent_suppresses_the_climb_past_a_foreign_ancestor(self):
        self.studio.foreign_marker(CONTAINER)
        data = self.studio.legacy_manifest(MINUTES, folders=[{"path": DATED, "parent": self.client_uid}])
        self.apply_ok(data)
        self.assertEqual(self.parent(DATED), self.client_uid)

    def test_an_ancestor_marker_registered_to_another_folder_is_refused_as_inconsistent(self):
        """A marker copied from elsewhere whose uid is this Studio's records folder: the existing classification
        refusal, naming the ancestor."""
        self.studio.foreign_marker(CONTAINER, uid=self.studio.records_folder_uid)
        self.assert_refused_writing_nothing(self.studio.legacy_manifest(MINUTES, folders=[DATED]),
                                            "identity-inconsistent", f"{CONTAINER}/.tropo-studio/.tropo-folder.md",
                                            self.studio.records_folder_uid)


# ---- phase 7, part 1: AC9's controls -------------------------------------------- #
_AC9 = f"{MODULE}.FoldersParentToTheirNearestGovernedAncestor"

CONTROLS.update({
    # The spec's AC9 control: one marker read (the walker's old grandparent read, here the folder's parent's), so the
    # dated subfolder under the unmarked container lands under the hub.
    "read-grandparent-only": dict(
        file=_MANIFEST,
        old="        held = folder_ancestry.nearest_governed_folder_uid(folder, boundary=below,\n",  # phase 8: in _climb
        new="        held = folder_ancestry.nearest_governed_folder_uid(folder, boundary=folder.parent,\n",
        tests=[f"{_AC9}.test_a_dated_folder_entry_under_an_unmarked_container_parents_to_the_containers_governed_"
               "ancestor"],
        phrases=["the dated subfolder did not parent to the container's governed ancestor"]),
    "resolver-copied-locally": dict(
        file=_MANIFEST,
        old="        held = folder_ancestry.nearest_governed_folder_uid(folder, boundary=below,\n",
        new="        held = (lambda folder, **_kw: _uid_held_by(context, below / '.tropo-studio' / '.tropo-folder.md'))("
            "folder, boundary=below,\n",
        tests=[f"{_AC9}.test_the_nearest_governed_ancestor_is_l2s_resolver_imported_not_copied"],
        phrases=["plan did not take the folder's parent from L2's resolver"]),
    "explicit-parent-ignored": dict(
        file=_MANIFEST,
        old="    if _is_text(explicit):\n        return _uid_of_target(context, explicit, uid_of)\n",
        new="    if False:\n        return _uid_of_target(context, explicit, uid_of)\n",
        tests=[f"{_AC9}.test_an_explicit_parent_wins_over_the_nearest_governed_ancestor"],
        phrases=["the manifest's explicit parent was ignored"]),
    "manifest-ancestor-ignored": dict(
        file=_MANIFEST,
        old="        if (\"folder\", current) in context.first_by_path:\n",
        new="        if False:\n",
        tests=[f"{_AC9}.test_a_folder_entry_under_another_folder_entry_parents_to_it_through_an_unmarked_container"],
        phrases=["the folder entry did not parent to the folder entry above it"]),
    "no-ancestor-not-hub": dict(
        file=_MANIFEST,
        old="        return uid_of(nearest_entry.rel)\n    return hub\n",
        new="        return uid_of(nearest_entry.rel)\n    return uid_of(entry.rel)\n",
        tests=[f"{_AC9}.test_with_no_governed_ancestor_a_folder_parents_to_the_hub_and_verify_names_it"],
        phrases=["a folder with no governed ancestor did not parent to the hub"]),
    "implicit-folder-parented-to-hub": dict(
        file=_APPLY,
        old="            parent=self.walker.resolve_mirror_parent_member(folder, self.studio_root, None),\n",
        new="            parent=self.walker.TROPO_WORK_L0_UID,\n",
        tests=[f"{_AC9}.test_a_dated_subfolder_no_entry_names_parents_to_the_containers_governed_ancestor"],
        phrases=["the dated subfolder apply created did not parent to the container's governed ancestor"]),
    "verify-hub-by-accident-unchecked": dict(
        file=_VERIFY,
        old="        if record.kind == \"folder\" and record.parent_from == \"ancestor\":\n",
        new="        if False:\n",
        tests=[f"{_AC9}.test_verify_reports_a_folder_parented_to_the_hub_past_its_governed_ancestor"],
        phrases=["verify did not report a folder parented to the hub past its governed ancestor"]),
    "verify-holds-the-approved-parent": dict(
        file=_VERIFY,
        old="            stored = (rows.get(record.uid) or {}).get(\"member_of\") or [start]\n",
        new="            stored = [start]\n",
        tests=[f"{_AC9}.test_verify_reports_a_folder_parented_to_the_hub_past_its_governed_ancestor"],
        phrases=["verify did not report a folder parented to the hub past its governed ancestor"]),
    "verify-created-folders-unchecked": dict(
        file=_VERIFY, **_skip("        self.check_created_folders(receipt, records)\n"),
        tests=[f"{_AC9}.test_verify_reports_a_folder_no_entry_names_parented_to_the_hub_past_its_governed_ancestor"],
        phrases=["verify did not report the folder it created parented past its governed ancestor"]),
    # Phase 8, ruling 3: an ancestor's foreign marker is refused, never climbed past.
    "ancestor-marker-not-refused": dict(
        file=_MANIFEST,
        old="    if legacy.cls != FOREIGN:\n        return []\n    return [Refusal(entry.label, key, \"ancestor-marker-foreign\",\n",
        new="    if True:\n        return []\n    return [Refusal(entry.label, key, \"ancestor-marker-foreign\",\n",
        tests=[f"{_AC9}.test_an_ancestor_marker_from_another_studio_is_refused_for_a_folder_entry"],
        phrases=["plan did not refuse (ancestor-marker-foreign)"]),
    "created-folder-ancestor-unchecked": dict(
        file=_MANIFEST,
        old="        context.climbed_folders.add(named)\n        key = \"folder\"\n",
        new="        return []\n",
        tests=[f"{_AC9}.test_an_ancestor_marker_from_another_studio_is_refused_for_the_folder_apply_would_create"],
        phrases=["plan did not refuse (ancestor-marker-foreign)"]),
    "ancestor-classification-skipped": dict(
        file=_MANIFEST,
        old="    refusal = _identity_refusal(entry.label, key, legacy)\n    if refusal is not None:\n        return [refusal]\n"
            "    if legacy.cls != FOREIGN:\n",
        new="    if legacy.cls != FOREIGN:\n",
        tests=[f"{_AC9}.test_an_ancestor_marker_registered_to_another_folder_is_refused_as_inconsistent"],
        phrases=["plan did not refuse (identity-inconsistent)"]),
})


# --------------------------------------------------------------------------- #
# Phase 7, part 2: AC10, a Studio's own folder vocabulary. The labels are       #
# invented for this fixture; no Studio's real label word appears here or in a   #
# shipped file (a test greps the importer's files for these).                   #
# --------------------------------------------------------------------------- #

LANE, STAGE = "review-lane", "stage-mark"
LANE_VALUES = ("lane-quartz", "lane-ember")
VOCABULARY = f"""# a Studio's own folder fields (invented labels: a fixture)
fields:
  {LANE}:
    required: true
    values: [{LANE_VALUES[0]}, {LANE_VALUES[1]}]
  {STAGE}:
    required: false
"""
FIXTURE_LABEL_WORDS = (LANE, STAGE) + LANE_VALUES


class StudioDeclaresItsOwnFolderVocabulary(ApplyCase):
    """AC10. A Studio's `.tropo-studio/import-vocabulary.yaml` may declare folder fields, each with an optional list of
    allowed values and a `required` flag. The manifest passes a declared field through to the folder marker (and its
    mirror) and validates its value; a folder missing a required field is refused at plan time naming the folder; a
    field not declared is AC1's unknown-field refusal; with no file, or an empty one, nothing is required and nothing
    beyond the sidecar fields is accepted. verify holds the stored markers to the same vocabulary."""

    applied_on_setup = False

    def setUp(self) -> None:
        self.assertIsNotNone(load_apply(), "there is no lib/import_apply.py: apply is not built")
        self.studio = LegacyStudio(self, self.walker)
        self.root = self.studio.root
        self.vocabulary = self.root / ".tropo-studio" / "import-vocabulary.yaml"

    def declare(self, text: str = VOCABULARY) -> None:
        self.vocabulary.write_text(text, encoding="utf-8")

    def manifest(self, emails=None, **fields):
        """The fixture manifest with `fields` on its folder entry; with `emails`, the emails folder (which apply would
        otherwise create with no entry) as a folder entry carrying those fields."""
        data = self.studio.manifest()
        data["folders"][0].update(fields)
        if emails is not None:
            data["folders"].append(dict({"path": EMAILS}, **emails))
        return data

    def assert_plan_refused(self, data, key: str, cause: str, *phrases):
        before = tree_bytes(self.root)
        proc = self.studio.plan(data)
        self.assertEqual(tree_bytes(self.root), before, "plan wrote")
        lines = [line for line in proc.stdout.splitlines() if line.startswith("REFUSED:")
                 and f" key {key}: {cause}: " in line]
        self.assertTrue(proc.returncode == 1 and lines, f"plan did not refuse ({cause}):\n{proc.stdout[-2500:]}")
        for phrase in phrases:
            self.assertTrue(any(phrase in line for line in lines), f"the refusal ({cause}) does not name {phrase!r}")

    def test_with_no_vocabulary_file_or_an_empty_one_nothing_beyond_the_sidecar_fields_is_accepted(self):
        for text in (None, "", "# nothing declared yet\n\n"):
            with self.subTest(vocabulary=text):
                if text is None:
                    self.assertFalse(self.vocabulary.exists())
                else:
                    self.declare(text)
                self.assertEqual(self.studio.plan(self.studio.manifest()).returncode, 0,
                                 "a manifest without Studio fields was refused with no vocabulary declared")
                self.assert_plan_refused(self.manifest(**{STAGE: "early"}), STAGE, "unknown-field")

    def test_a_declared_field_with_an_allowed_value_is_written_to_the_marker_and_its_mirror(self):
        self.declare()
        data = self.manifest(emails={LANE: LANE_VALUES[0]}, **{LANE: LANE_VALUES[1], STAGE: "draft one"})
        proc = self.studio.apply(data)
        self.assertEqual(proc.returncode, 0, f"apply refused declared fields:\n{proc.stdout[-2500:]}")
        marker, mirror = front_of(self.studio.marker(DEMO)), front_of(self.studio.entry(DEMO))
        for copy, front in (("marker", marker), ("mirror", mirror)):
            self.assertEqual((front.get(LANE), front.get(STAGE)), (LANE_VALUES[1], "draft one"),
                             f"the {copy} does not carry the declared fields the manifest set")
        proc, report = self.studio.verify(data)
        self.assertEqual(proc.returncode, 0, f"verify failed a run with declared fields:\n{proc.stdout[-2500:]}")
        self.assertEqual(check_of(report, "folder-vocabulary")["status"], "pass")

    def test_a_value_outside_the_declared_list_is_refused_naming_the_folder_the_field_and_the_value(self):
        self.declare()
        self.assert_plan_refused(self.manifest(**{LANE: "lane-unknown"}), LANE, "vocabulary-value-not-allowed",
                                 DEMO, "lane-unknown", LANE_VALUES[0])

    def test_a_folder_missing_a_required_field_is_refused_naming_the_folder(self):
        """The spec's control, required-ignored: the required flag ignored, the folder missing the field is accepted."""
        self.declare()
        data = self.manifest(emails={LANE: LANE_VALUES[0]})  # only the folder entry for DEMO lacks the field
        before = tree_bytes(self.root)
        self.assert_plan_refused(data, LANE, "vocabulary-required-missing", f"REFUSED: folders[0] ({DEMO}) key {LANE}")
        apply = self.studio.apply(data)
        self.assertEqual((apply.returncode, tree_bytes(self.root)), (1, before),
                         "apply wrote a folder missing a field the Studio requires")

    def test_a_folder_apply_would_create_is_refused_when_the_studio_requires_a_field(self):
        """A file's own folder no entry names would be created without the required field: refused, naming it."""
        self.declare()
        self.assert_plan_refused(self.manifest(**{LANE: LANE_VALUES[0]}), LANE, "vocabulary-required-missing", EMAILS)

    def test_a_field_the_studio_does_not_declare_is_an_unknown_field(self):
        self.declare()
        self.assert_plan_refused(self.manifest(**{LANE: LANE_VALUES[0], "colour-band": "x"}), "colour-band",
                                 "unknown-field")

    def test_a_vocabulary_that_cannot_be_used_is_refused_naming_it(self):
        for text, cause in (("fields: [a, b]\n", "vocabulary-malformed"),
                            ("fields:\n  owner: {required: true}\n", "vocabulary-malformed"),
                            ("fields:\n  x-y: {required: maybe}\n", "vocabulary-malformed"),
                            ("fields:\n  x-y: {values: []}\n", "vocabulary-malformed"),
                            ("fields: {a: 1\n", "vocabulary-unreadable")):
            with self.subTest(vocabulary=text):
                self.declare(text)
                proc = self.studio.plan(self.studio.manifest())
                self.assertTrue(proc.returncode == 1 and f": {cause}: " in proc.stdout and "import-vocabulary.yaml"
                                in proc.stdout, f"plan did not refuse the vocabulary ({cause}):\n{proc.stdout[-1500:]}")

    def test_no_fixture_label_word_appears_in_the_importers_files(self):
        files = [BATCH_TOOL, *sorted((TOOLS / "lib").glob("import_*.py")), TOOLS / "lib" / "legacy_home.py",
                 TOOLS / "lib" / "package_state_exclusions.py"]
        found = {path.name: word for path in files for word in FIXTURE_LABEL_WORDS
                 if word in path.read_text(encoding="utf-8")}
        self.assertEqual(found, {}, "a Studio's label word appears in a file the importer ships")

    def test_verify_reports_a_marker_that_lost_a_required_field_or_holds_a_value_outside_the_list(self):
        self.declare()
        data = self.manifest(emails={LANE: LANE_VALUES[0]}, **{LANE: LANE_VALUES[0]})
        proc = self.studio.apply(data)
        self.assertEqual(proc.returncode, 0, f"apply refused declared fields:\n{proc.stdout[-2500:]}")
        marker = self.studio.marker(DEMO)
        text = marker.read_text(encoding="utf-8")
        line = f'{LANE}: "{LANE_VALUES[0]}"\n'
        self.assertEqual(text.count(line), 1, "FIXTURE DID NOT PLANT: the marker's field line")
        marker.write_text(text.replace(line, f'{LANE}: "lane-unknown"\n'), encoding="utf-8")
        proc, report = self.studio.verify(data)
        self.assertTrue(proc.returncode == 1 and any("'lane-unknown', not one of" in detail for detail in
                                                     findings_of(report, "folder-vocabulary")),
                        f"verify did not report a value outside the list: {findings_of(report, 'folder-vocabulary')}")
        marker.write_text(text.replace(line, ""), encoding="utf-8")
        proc, report = self.studio.verify(data)
        self.assertTrue(proc.returncode == 1 and any(f"requires {LANE}" in detail for detail in
                                                     findings_of(report, "folder-vocabulary")),
                        f"verify did not report a marker missing a required field: "
                        f"{findings_of(report, 'folder-vocabulary')}")

    # -- phase 8, Talos T110's ruling 1: the vocabulary is the Studio's, and the box ships it empty ---------------- #

    VOCABULARY_REL = ".tropo-studio/import-vocabulary.yaml"

    def test_a_studios_own_vocabulary_is_studio_state_an_update_never_replaces(self):
        """The F7 row, read by tropo-apply-image's own plan (as it reads the list): an update image that carries the
        shipped empty vocabulary replaces an OS file and skips the Studio's own vocabulary."""
        exclusions = importlib.import_module("lib.package_state_exclusions")
        rel = self.VOCABULARY_REL
        image, target = self.studio.tmp / "update-image", self.studio.tmp / "update-target"
        for root, rel_path, text in ((image, rel, "# shipped empty\n"), (image, "vault/os-file.md", "os\n"),
                                     (target, rel, VOCABULARY)):
            (root / rel_path).parent.mkdir(parents=True, exist_ok=True)
            (root / rel_path).write_text(text, encoding="utf-8")
        spec = importlib.util.spec_from_file_location("apply_image_f0150d693472", TOOLS / "tropo-apply-image.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        plan = module.plan(image, target, None)
        self.assertIn("vault/os-file.md", plan["replace"])
        self.assertNotIn(rel, plan["replace"], "an update would replace the Studio's own vocabulary with the shipped "
                                               "empty one")
        self.assertIn(rel, plan["skip"])
        self.assertIn(rel, exclusions.F7_STATE_REASONS, "the Studio's vocabulary has no F7 row")
        self.assertIn("vocabulary", exclusions.why_excluded(rel))

    def test_the_skeleton_ships_the_vocabulary_empty_and_commented(self):
        """The box's .tropo-studio/ is the skeleton: its vocabulary declares nothing (comments only), names no Studio's
        label, and reads as an empty vocabulary."""
        shipped = REPO / "vault" / "templates" / ".tropo-studio-skeleton" / "import-vocabulary.yaml"
        self.assertTrue(shipped.is_file(), "the skeleton ships no import-vocabulary.yaml")
        text = shipped.read_text(encoding="utf-8")
        self.assertTrue(text.strip(), "the shipped vocabulary is empty: it should say, in comments, how to declare")
        self.assertEqual([line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")],
                         [], "the shipped vocabulary declares something")
        self.assertFalse([word for word in FIXTURE_LABEL_WORDS if word in text], "a fixture label word ships")
        self.vocabulary.write_bytes(shipped.read_bytes())
        manifest = importlib.import_module("lib.import_manifest")
        self.assertEqual(manifest.load_vocabulary(self.root), ({}, []),
                         "the shipped vocabulary does not read as an empty one")


# ---- phase 7, part 2: AC10's controls ------------------------------------------- #
_AC10 = f"{MODULE}.StudioDeclaresItsOwnFolderVocabulary"

CONTROLS.update({
    # The spec's AC10 control: the required flag ignored, the folder missing the field is accepted.
    "required-ignored": dict(
        file=_MANIFEST,
        old="            if rule[\"required\"]:\n                found.append(Refusal(entry.label, name, "
            "\"vocabulary-required-missing\",\n",
        new="            if False:\n                found.append(Refusal(entry.label, name, "
            "\"vocabulary-required-missing\",\n",
        tests=[f"{_AC10}.test_a_folder_missing_a_required_field_is_refused_naming_the_folder"],
        phrases=["plan did not refuse (vocabulary-required-missing)"]),
    "value-list-ignored": dict(
        file=_MANIFEST,
        old="        elif rule[\"values\"] is not None and value not in rule[\"values\"]:\n",
        new="        elif False:\n",
        tests=[f"{_AC10}.test_a_value_outside_the_declared_list_is_refused_naming_the_folder_the_field_and_the_value"],
        phrases=["plan did not refuse (vocabulary-value-not-allowed)"]),
    "declared-field-unknown": dict(
        file=_MANIFEST,
        old="        allowed = allowed + tuple(context.vocabulary)  # AC10: the fields the Studio declares, and no others\n",
        new="        pass\n",
        tests=[f"{_AC10}.test_a_declared_field_with_an_allowed_value_is_written_to_the_marker_and_its_mirror"],
        phrases=["apply refused declared fields"]),
    "declared-field-not-written": dict(
        file=_PAIR,
        old="            + _field_lines(meta, quote))\n",
        new=")\n",
        tests=[f"{_AC10}.test_a_declared_field_with_an_allowed_value_is_written_to_the_marker_and_its_mirror"],
        phrases=["does not carry the declared fields the manifest set"]),
    "vocabulary-accepts-reserved-names": dict(
        file=_MANIFEST,
        old=" or name in RESERVED_FIELD_NAMES:\n",
        new=":\n",
        tests=[f"{_AC10}.test_a_vocabulary_that_cannot_be_used_is_refused_naming_it"],
        phrases=["plan did not refuse the vocabulary (vocabulary-malformed)"]),
    "created-folder-unfielded": dict(
        file=_MANIFEST,
        old="        if entry.path is None or not required or entry.path.parent == context.studio_root:\n",
        new="        if True:\n",
        tests=[f"{_AC10}.test_a_folder_apply_would_create_is_refused_when_the_studio_requires_a_field"],
        phrases=["plan did not refuse (vocabulary-required-missing)"]),
    "verify-vocabulary-unchecked": dict(
        file=_VERIFY, **_skip("            self.check_folder_fields(record, holder)\n"),
        tests=[f"{_AC10}.test_verify_reports_a_marker_that_lost_a_required_field_or_holds_a_value_outside_the_list"],
        phrases=["verify did not report a value outside the list"]),
    "verify-values-unchecked": dict(
        file=_VERIFY,
        old="            elif stored and rule[\"values\"] is not None and stored not in rule[\"values\"]:\n",
        new="            elif False:\n",
        tests=[f"{_AC10}.test_verify_reports_a_marker_that_lost_a_required_field_or_holds_a_value_outside_the_list"],
        phrases=["verify did not report a value outside the list"]),
    "verify-required-unchecked": dict(
        file=_VERIFY,
        old="            if rule[\"required\"] and not stored:\n",
        new="            if False:\n",
        tests=[f"{_AC10}.test_verify_reports_a_marker_that_lost_a_required_field_or_holds_a_value_outside_the_list"],
        phrases=["verify did not report a marker missing a required field"]),
    # Phase 8, ruling 1: the vocabulary's F7 row removed, an update replaces the Studio's own vocabulary.
    "vocabulary-state-row-removed": dict(
        file=_STATE,
        old="    \".tropo-studio/import-vocabulary.yaml\":\n",
        new="    \".tropo-studio/import-vocabulary.yaml.not-this-one\":\n",
        tests=[f"{_AC10}.test_a_studios_own_vocabulary_is_studio_state_an_update_never_replaces"],
        phrases=["an update would replace the Studio's own vocabulary with the shipped empty one"]),
})


# --------------------------------------------------------------------------- #
# Phase 8, part 1: AC11, authored text is scanned for personal contact details. #
# The planted values are fixtures; the grading is the shared scan's alone       #
# (lib/personal_contact): this file carries no contact pattern of its own.      #
# --------------------------------------------------------------------------- #

PLANTED_EMAIL = "someone@example.org"
PLANTED_PHONE = "+44 20 7946 0958"
PLANTED_RUN = "ticket 48213907"


class AuthoredTextIsScannedForContactDetails(ApplyCase):
    """AC11. At plan time the manifest's authored text (descriptions, tags and relation notes, a folder's own, the
    batch's tags, and a folder's declared fields) goes through lib/personal_contact's shared scan: an email address or
    a phone number is an ERROR naming the entry and the key, a bare digit run a WARN; the contents of the source files
    are never scanned. verify's contact-scan reads the stored text of every copy (sidecar, entry, folder marker,
    mirror) through the same scan."""

    applied_on_setup = False

    def setUp(self) -> None:
        self.assertIsNotNone(load_apply(), "there is no lib/import_apply.py: apply is not built")
        self.studio = LegacyStudio(self, self.walker)
        self.root = self.studio.root

    def refusals(self, proc, cause="contact-detail"):
        return [line for line in proc.stdout.splitlines() if line.startswith("REFUSED:") and f": {cause}: " in line]

    def test_an_email_in_a_description_a_phone_in_a_tag_and_a_digit_run_in_a_note_give_error_error_and_warn(self):
        """The spec's evidence: ERROR, ERROR and WARN, each naming its entry and key, the detail never printed whole;
        and the refused plan and apply write nothing."""
        data = self.studio.manifest()
        data["files"][0]["description"] = f"Quarterly brief, questions to {PLANTED_EMAIL}"
        data["files"][1]["tags"] = ["email", PLANTED_PHONE]
        data["files"][1]["relations"][0]["note"] = f"answers {PLANTED_RUN}"
        before = tree_bytes(self.root)
        plan = self.studio.plan(data)
        self.assertEqual(tree_bytes(self.root), before, "plan wrote")
        lines = self.refusals(plan)
        self.assertTrue(plan.returncode == 1 and any(line.startswith(f"REFUSED: files[0] ({BRIEF}) key description: "
                                                                     "contact-detail: ") for line in lines),
                        f"an email in a description was not an ERROR naming its entry and key:\n{plan.stdout[-2000:]}")
        self.assertTrue(any(line.startswith(f"REFUSED: files[1] ({KICKOFF}) key tags[1]: contact-detail: ")
                            for line in lines), f"a phone in a tag was not an ERROR naming the tag:\n{plan.stdout}")
        self.assertFalse(any(": contact-detail: " in line and "relations[0].note" in line for line in lines),
                         "a bare digit run was graded an ERROR")
        for value in (PLANTED_EMAIL, PLANTED_PHONE, "48213907"):
            self.assertNotIn(value, plan.stdout, "a contact detail was printed whole")
        apply = self.studio.apply(data)
        self.assertEqual((apply.returncode, tree_bytes(self.root)), (1, before), "an apply with a contact detail wrote")
        # A refused plan prints its refusals and nothing else (AC1), so the WARN is read with the note alone.
        data = self.studio.manifest()
        data["files"][1]["relations"][0]["note"] = f"answers {PLANTED_RUN}"
        plan = self.studio.plan(data)
        self.assertTrue(plan.returncode == 0 and any(line.startswith("WARNING:") and f"files[1] ({KICKOFF}) key "
                                                     "relations[0].note" in line for line in plan.stdout.splitlines()),
                        f"a digit run in a note was not a WARN naming the note:\n{plan.stdout[-2000:]}")
        self.assertNotIn("48213907", plan.stdout, "a digit run was printed whole")

    def test_each_key_of_authored_text_is_scanned(self):
        """One planted email per key: a file's description, a tag, a relation note; a folder's description, tag and
        relation note; the batch's tags; a folder's declared field (AC10)."""
        cases = []
        for kind, index, key, label in (("files", 0, "description", f"files[0] ({BRIEF})"),
                                        ("files", 0, "tags", f"files[0] ({BRIEF})"),
                                        ("files", 1, "note", f"files[1] ({KICKOFF})"),
                                        ("folders", 0, "description", f"folders[0] ({DEMO})"),
                                        ("folders", 0, "tags", f"folders[0] ({DEMO})"),
                                        ("folders", 0, "note", f"folders[0] ({DEMO})"),
                                        ("batch", None, "tags", "batch")):
            cases.append((kind, index, key, label))
        for kind, index, key, label in cases:
            with self.subTest(where=f"{kind} {key}"):
                data = self.studio.manifest()
                target = data["batch"] if kind == "batch" else data[kind][index]
                if key == "description":
                    target["description"] = f"write to {PLANTED_EMAIL}"
                    expected = "description"
                elif key == "tags":
                    target["tags"] = list(target.get("tags") or []) + [PLANTED_EMAIL]
                    expected = f"tags[{len(target['tags']) - 1}]"
                else:
                    relations = target.setdefault("relations", [{"rel": "references", "to": self.studio.record_uid}])
                    relations[0]["note"] = f"cc {PLANTED_EMAIL}"
                    expected = "relations[0].note"
                proc = self.studio.plan(data)
                self.assertTrue(any(line.startswith(f"REFUSED: {label} key {expected}: contact-detail: ")
                                    for line in self.refusals(proc)),
                                f"{kind} {key} was not scanned:\n{proc.stdout[-1500:]}")
        vocabulary = self.root / ".tropo-studio" / "import-vocabulary.yaml"
        vocabulary.write_text(f"fields:\n  {STAGE}: {{required: false}}\n", encoding="utf-8")
        data = self.studio.manifest()
        data["folders"][0][STAGE] = f"owner {PLANTED_EMAIL}"
        proc = self.studio.plan(data)
        self.assertTrue(any(line.startswith(f"REFUSED: folders[0] ({DEMO}) key {STAGE}: contact-detail: ")
                            for line in self.refusals(proc)), f"a declared field was not scanned:\n{proc.stdout}")

    def test_a_clean_manifest_passes_and_the_source_files_are_never_scanned(self):
        (self.root / NOTES).write_bytes(f"call {PLANTED_PHONE} or write to {PLANTED_EMAIL}\n".encode("utf-8"))
        proc = self.studio.plan(self.studio.manifest())
        self.assertEqual(proc.returncode, 0, f"a clean manifest was refused (or a source's contents were scanned):\n"
                                             f"{proc.stdout[-2000:]}")
        self.assertNotIn("contact", proc.stdout.lower())

    def test_the_scan_is_the_shared_one_and_the_importer_carries_no_pattern_of_its_own(self):
        """Static: the manifest library calls lib/personal_contact's scan_text, and no file of the importer compiles
        a pattern of the shape a contact detail has (an @, or the shared module's own patterns)."""
        contact = importlib.import_module("lib.personal_contact")
        manifest_text = (TOOLS / "lib" / "import_manifest.py").read_text(encoding="utf-8")
        self.assertIn("personal_contact.scan_text(", manifest_text, "the manifest library does not call the shared scan")
        files = [BATCH_TOOL, *sorted((TOOLS / "lib").glob("import_*.py"))]
        shared = {contact.EMAIL.pattern} | {pattern.pattern for _shape, pattern in contact.PHONE_SHAPES}
        for path in files:
            text = path.read_text(encoding="utf-8")
            compiled = re.findall(r"re\.compile\((r?[\"'][^\n]*)", text)
            with self.subTest(file=path.name):
                self.assertFalse([p for p in compiled if "@" in p], "the importer compiles a pattern with an @ of its own")
                self.assertFalse([p for p in shared if p in text], "the importer copies the shared scan's pattern")

    def test_verify_reports_a_contact_detail_in_the_stored_text(self):
        """A planted defect: the sidecar and the entry of a record hand-edited to carry an email in the description,
        and a note to carry a digit run: contact-scan fails naming the copies and the field, the detail masked; the
        digit run alone is a WARN."""
        data = self.studio.manifest()
        self.assertEqual(self.studio.apply(data).returncode, 0)
        for path in (self.studio.sidecar(NOTES), self.studio.entry(NOTES)):
            text = path.read_text(encoding="utf-8")
            self.assertEqual(text.count('description: ""\n'), 1, f"FIXTURE DID NOT PLANT: {path.name}")
            path.write_text(text.replace('description: ""\n', f'description: "write to {PLANTED_EMAIL}"\n'),
                            encoding="utf-8")
        proc, report = self.studio.verify(data)
        details = findings_of(report, "contact-scan")
        self.assertTrue(proc.returncode == 1 and check_of(report, "contact-scan")["status"] == "fail"
                        and any("sidecar" in detail and "description" in detail for detail in details)
                        and any("entry" in detail and "description" in detail for detail in details),
                        f"verify did not report a contact detail in the stored text: {details}")
        self.assertFalse([detail for detail in details if PLANTED_EMAIL in detail],
                         "contact-scan printed the contact detail whole")

    def test_verify_never_prints_a_planted_contact_detail_whole(self):
        """Talos's ruling on phase 8 (MASK): every stored value verify prints (the metadata, pair and row findings as
        much as contact-scan's) goes through the shared scan's masking. An email and a phone planted by hand in a
        sidecar's description, an entry's tag and a sidecar's relation note: the checks see all three, and neither
        detail appears whole anywhere in verify's output, its text lines or its JSON report."""
        data = self.studio.manifest()
        self.assertEqual(self.studio.apply(data).returncode, 0)
        planted = f"{PLANTED_EMAIL} {PLANTED_PHONE}"
        sidecar, entry = self.studio.sidecar(KICKOFF), self.studio.entry(KICKOFF)
        for path, old, new in (
                (sidecar, 'description: "Kickoff email from the partner"\n',
                 f'description: "Kickoff email from the partner, {planted}"\n'),
                (entry, '  - "email"\n', f'  - "email {planted}"\n'),
                (sidecar, '    note: "the brief it answers"\n', f'    note: "the brief it answers, {planted}"\n')):
            text = path.read_text(encoding="utf-8")
            self.assertEqual(text.count(old), 1, f"FIXTURE DID NOT PLANT: {old.strip()} in {path.name}")
            path.write_text(text.replace(old, new), encoding="utf-8")
        proc, report = self.studio.verify(data)
        pair = findings_of(report, "sidecar-and-entry-agree")
        for field in ("description", "tags", "relations"):
            self.assertTrue(any(f"disagree on {field}:" in detail for detail in pair),
                            f"FIXTURE DID NOT PLANT: the pair check does not see the {field}: {pair}")
        self.assertTrue(findings_of(report, "metadata-matches-the-approved-record")
                        and findings_of(report, "entry-and-row-agree")
                        and check_of(report, "contact-scan")["status"] == "fail",
                        "FIXTURE DID NOT PLANT: the metadata, row and contact checks do not all see the plants")
        leaks = sorted({check["id"] for check in report["checks"] for item in check["findings"]
                        if PLANTED_EMAIL in item["detail"] or PLANTED_PHONE in item["detail"]})
        output = proc.stdout + proc.stderr
        self.assertFalse(PLANTED_EMAIL in output or PLANTED_PHONE in output,
                         f"a planted contact detail appears whole in verify's output (checks: {', '.join(leaks)})")
        self.assertTrue(any("disagree on description:" in detail and "@example.org" in detail for detail in pair),
                        f"the pair finding drops the value instead of masking it: {pair}")


# ---- phase 8, part 1: AC11's controls ------------------------------------------- #
_AC11 = f"{MODULE}.AuthoredTextIsScannedForContactDetails"
_EVIDENCE = f"{_AC11}.test_an_email_in_a_description_a_phone_in_a_tag_and_a_digit_run_in_a_note_give_error_error_and_warn"
_EACH_KEY = f"{_AC11}.test_each_key_of_authored_text_is_scanned"

CONTROLS.update({
    # The spec's AC11 control: the tags skipped, and the planted phone is accepted.
    "scan-tags-skipped": dict(
        file=_MANIFEST,
        old="            yield f\"tags[{index}]\", tag\n",
        new="            pass\n",
        tests=[_EVIDENCE],
        phrases=["a phone in a tag was not an ERROR naming the tag"]),
    "scan-description-skipped": dict(
        file=_MANIFEST,
        old="        yield \"description\", raw[\"description\"]\n",
        new="        pass\n",
        tests=[_EVIDENCE],
        phrases=["an email in a description was not an ERROR naming its entry and key"]),
    "scan-notes-skipped": dict(
        file=_MANIFEST,
        old="            yield f\"relations[{index}].note\", relation[\"note\"]\n",
        new="            pass\n",
        tests=[_EACH_KEY],
        phrases=["files note was not scanned"]),
    "scan-declared-fields-skipped": dict(
        file=_MANIFEST,
        old="                yield name, raw[name]\n",
        new="                pass\n",
        tests=[_EACH_KEY],
        phrases=["a declared field was not scanned"]),
    "scan-batch-tags-skipped": dict(
        file=_MANIFEST,
        old="DOCUMENT_CHECKS.append(check_batch_contact_details)\n",
        new="",
        tests=[_EACH_KEY],
        phrases=["batch tags was not scanned"]),
    "contact-error-graded-warn": dict(
        file=_MANIFEST,
        old="            if grade == personal_contact.ERROR:\n                found.append(",
        new="            if False:\n                found.append(",
        tests=[_EVIDENCE],
        phrases=["an email in a description was not an ERROR naming its entry and key"]),
    "contact-warn-graded-error": dict(
        file=_MANIFEST,
        old="            if grade == personal_contact.ERROR:\n                found.append(",
        new="            if grade in (personal_contact.ERROR, personal_contact.WARN):\n                found.append(",
        tests=[_EVIDENCE],
        phrases=["a bare digit run was graded an ERROR"]),
    "contact-scan-local-pattern": dict(
        file=_MANIFEST,
        old="        for grade, _path, message in personal_contact.scan_text(text, key, email_rule=CONTACT_EMAIL_RULE):\n",
        new="        for grade, _path, message in [(personal_contact.ERROR, key, 'an email address') for _ in "
            "re.compile(r'[^@ ]+@[^@ ]+').findall(text)]:\n",
        tests=[f"{_AC11}.test_the_scan_is_the_shared_one_and_the_importer_carries_no_pattern_of_its_own"],
        phrases=["the manifest library does not call the shared scan"]),
    "contact-warn-not-printed": dict(
        file=_BATCH,
        old="    for warning in context.contact_warnings:  # AC11: a WARN of the shared contact scan, named, never refusing\n"
            "        print(f\"WARNING: {warning.entry} key {warning.key}: {warning.detail}\")\n",
        new="",
        tests=[_EVIDENCE],
        phrases=["a digit run in a note was not a WARN naming the note"]),
    "verify-contact-scan-skipped": dict(
        file=_VERIFY, **_skip("            self.check_contact(record, holder, entry)\n"),
        tests=[f"{_AC11}.test_verify_reports_a_contact_detail_in_the_stored_text"],
        phrases=["verify did not report a contact detail in the stored text"]),
    # Talos's MASK ruling: the pair findings print the stored values raw, and the planted email shows.
    "verify-pair-findings-unmasked": dict(
        file=_VERIFY,
        old="                                                     f\"{_shown(held)} and {_shown(kept)}\"))\n",
        new="                                                     f\"{held!r} and {kept!r}\"))\n",
        tests=[f"{_AC11}.test_verify_never_prints_a_planted_contact_detail_whole"],
        phrases=["a planted contact detail appears whole in verify's output"]),
})


# --------------------------------------------------------------------------- #
# Phase 8, part 2: AC12, the validator's expectation and its one parity check.  #
# --------------------------------------------------------------------------- #

#: The census (phase 8): every reader of check_external_artifact_typing in code (vault/tools, tropo-app, docs, .tropo),
#: file -> what it does with it. The record lists the documents and fixtures that name it too.
EXTERNAL_ARTIFACT_TYPING_READERS = {
    "vault/tools/tropo-validate.py": "defines it, and main calls it once (the External-Artifact Typing section)",
    "vault/tools/tropo-import-walker.py": "names it in a comment of find_governed_folders (the walker is unchanged)",
    "vault/tools/tests/test_import_manifest_f0150d693472.py": "this class: the expectation, the census, the parity",
}


class ReadersOfTheWalkerAreUnmoved(unittest.TestCase):
    """AC12. The validator's check_external_artifact_typing expects the schema_version the walker has written since
    v1.0.6 (2), so a walker entry no longer WARNs; the validator gains the sidecar-to-entry parity check that verify
    reuses, as ONE function (lib/import_verify.pair_disagreements), imported, never a second copy; and the census of
    the check's readers holds. The reader sweep at both ends of the landing is the gate's own evidence (bulk)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.walker = load_walker()

    def setUp(self) -> None:
        self.studio = LegacyStudio(self, self.walker)
        self.root = self.studio.root
        self.validator = load_validator()

    def typing_findings(self) -> list:
        findings, _checked, _defects = self.validator.check_external_artifact_typing(self.root)
        return findings

    def test_a_walker_entry_is_well_formed_by_the_validators_expectation(self):
        """The walker writes schema_version 2; the expectation is 1 or 2, so its entry raises no schema WARN (the old
        expectation, 1 alone, WARNed on every walker entry)."""
        uid = self.studio.walker_record(CURRENT)
        entry = self.root / "vault" / "files" / f"{uid}.md"
        self.assertIn("schema_version: 2\n", entry.read_text(encoding="utf-8"), "FIXTURE DID NOT PLANT: schema 2")
        self.assertFalse([line for line in self.typing_findings() if "schema_version" in line],
                         "the validator WARNs on the schema version the walker writes")

    def test_another_schema_version_still_warns_naming_the_expected_one(self):
        uid = self.studio.walker_record(CURRENT)
        entry = self.root / "vault" / "files" / f"{uid}.md"
        text = entry.read_text(encoding="utf-8")
        entry.write_text(text.replace("schema_version: 2\n", "schema_version: 3\n"), encoding="utf-8")
        lines = [line for line in self.typing_findings() if "schema_version" in line]
        self.assertTrue(lines and "expected \"1\" or \"2\"" in lines[0],
                        f"a schema version the walker never wrote passed, or its WARN does not name both: {lines}")

    def test_schema_version_1_and_2_pass_and_anything_else_warns(self):
        """Argus's ruling on AC12 (evt 2498): an instance's schema_version is 1 (the manual scaffold, and the walker
        before v1.0.6) or 2 (the walker since v1.0.6), and both pass; 3, a value that is not an integer, an empty value
        and a missing field each WARN."""
        uid = self.studio.walker_record(CURRENT)
        entry = self.root / "vault" / "files" / f"{uid}.md"
        original = entry.read_text(encoding="utf-8")
        self.assertEqual(original.count("schema_version: 2\n"), 1, "FIXTURE DID NOT PLANT: the schema_version line")
        for line, warns in (("schema_version: 1\n", False), ('schema_version: "1"\n', False),
                            ("schema_version: 2\n", False), ("schema_version: 3\n", True),
                            ("schema_version: two\n", True), ("schema_version: 1.5\n", True),
                            ("schema_version:\n", True), ("", True)):
            with self.subTest(line=line.strip() or "missing"):
                entry.write_text(original.replace("schema_version: 2\n", line), encoding="utf-8")
                lines = [found for found in self.typing_findings() if "schema_version" in found]
                if warns:
                    self.assertTrue(lines, f"{line.strip() or 'a missing schema_version'} passed the validator")
                else:
                    self.assertFalse(lines, f"the validator WARNs on {line.strip()}, a schema_version an instance "
                                            f"carries: {lines}")

    def test_the_census_of_the_typing_checks_readers_holds(self):
        """Every reader in code of check_external_artifact_typing is in the census, and the validator calls it from
        one place: a new reader fails here until the census (and the record) name it."""
        found = {}
        for base in (TOOLS, REPO / "tropo-app", REPO / "docs", REPO / ".tropo"):
            if not base.is_dir():
                continue
            for path in base.rglob("*"):
                if path.suffix not in (".py", ".ts", ".tsx", ".js", ".md") or "node_modules" in path.parts:
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                if "check_external_artifact_typing" in text:
                    found[path.relative_to(REPO).as_posix()] = True
        self.assertEqual(sorted(found), sorted(EXTERNAL_ARTIFACT_TYPING_READERS),
                         "a reader of check_external_artifact_typing is not in the census")
        source = (TOOLS / "tropo-validate.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("check_external_artifact_typing(vault)"), 1, "the validator calls it more than once")

    def test_the_parity_check_is_verifys_one_function_imported_not_copied(self):
        """Static: the validator's parity check calls lib/import_verify's pair_disagreements and holds no comparison
        of its own (no copy of verify's derived-fields list, no field-by-field loop of its own)."""
        verify = importlib.import_module("lib.import_verify")
        self.assertTrue(callable(getattr(verify, "pair_disagreements", None)),
                        "lib/import_verify has no shared pair_disagreements")
        source = (TOOLS / "tropo-validate.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        function = next((node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                         and node.name == "check_sidecar_entry_parity"), None)
        self.assertIsNotNone(function, "the validator has no sidecar-to-entry parity check")
        body = ast.get_source_segment(source, function)
        self.assertIn("import_verify.pair_disagreements(", body, "the validator's parity check does not call verify's")
        for name in verify.DERIVED_FILE_FIELDS:
            self.assertNotIn(f"'{name}'", body, "the validator's parity check carries its own derived-fields list")
            self.assertNotIn(f'"{name}"', body, "the validator's parity check carries its own derived-fields list")
        verify_source = (TOOLS / "lib" / "import_verify.py").read_text(encoding="utf-8")
        check_pair = next(node for node in ast.walk(ast.parse(verify_source)) if isinstance(node, ast.FunctionDef)
                          and node.name == "check_pair")
        self.assertIn("pair_disagreements(", ast.get_source_segment(verify_source, check_pair),
                      "verify's own pair check does not call the shared function")

    def test_the_validator_and_verify_report_the_same_disagreement(self):
        """A walker pair whose entry's title alone was hand-edited: the validator's parity check names the field, and
        so does verify's sidecar-and-entry-agree, through the one function."""
        uid = self.studio.walker_record(CURRENT)
        entry = self.root / "vault" / "files" / f"{uid}.md"
        text = entry.read_text(encoding="utf-8")
        self.assertEqual(text.count('title: "current.txt"\n'), 1, "FIXTURE DID NOT PLANT: the title line")
        entry.write_text(text.replace('title: "current.txt"\n', 'title: "renamed by hand"\n'), encoding="utf-8")
        self.assertTrue(hasattr(self.validator, "check_sidecar_entry_parity"),
                        "the validator has no sidecar-to-entry parity check")
        findings, checked, defects = self.validator.check_sidecar_entry_parity(self.root)
        self.assertTrue(checked >= 1 and defects == 1 and any("disagree on title" in line and line.startswith("[WARN]")
                                                              for line in findings),
                        f"the validator did not report the sidecar and entry disagreeing on title: {findings}")
        verify = importlib.import_module("lib.import_verify")
        apply = load_apply()
        differ = verify.pair_disagreements(apply._frontmatter(self.studio.sidecar(CURRENT)), apply._frontmatter(entry),
                                           "file")
        self.assertEqual([field for field, _held, _kept in differ], ["title"])

    def test_the_validators_own_run_prints_the_parity_section(self):
        """The real validator as a program over the fixture Studio: its run prints the parity section with the WARN,
        and the walker entry raises no schema WARN in the typing section."""
        uid = self.studio.walker_record(CURRENT)
        entry = self.root / "vault" / "files" / f"{uid}.md"
        text = entry.read_text(encoding="utf-8")
        entry.write_text(text.replace('title: "current.txt"\n', 'title: "renamed by hand"\n'), encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="validator-telemetry-") as telemetry:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
            env.update(PYTHONHASHSEED="0", TROPO_ORIGIN="test", TROPO_TELEMETRY_ROOT=telemetry)
            done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-validate.py"), "--vault-path",
                                   str(self.root), "--no-emit"], cwd=str(self.root), env=env, capture_output=True,
                                  text=True, timeout=600)
        out = done.stdout
        self.assertIn("--- Sidecar↔Entry Parity (importer v2 AC12; lib/import_verify) ---", out,
                      f"the validator's run does not print the parity section:\n{out[-1500:]}{done.stderr[-800:]}")
        section = out.split("--- Sidecar↔Entry Parity", 1)[1].split("\n---", 1)[0]
        self.assertIn("disagree on title", section, "the validator's run does not report the disagreement")
        typing = out.split("--- External-Artifact Typing", 1)[1].split("\n---", 1)[0]
        self.assertNotIn("schema_version", typing, "the validator's run WARNs on the walker's schema version")

    def test_a_parity_library_that_fails_to_import_is_one_warn_and_the_validator_completes(self):
        """Talos's ruling on phase 8: the parity section is not the gate's reason to die. The real validator as a
        program, with lib.import_verify refused at import (a finder planted ahead of the others): the section prints ONE
        WARN naming the failure, and the validator runs on through the later sections to its summary."""
        self.studio.walker_record(CURRENT)
        planted = "planted: lib.import_verify refused at import"
        validator = str(TOOLS / "tropo-validate.py")
        wrapper = ("import runpy, sys\n"
                   "class Refuse:\n"
                   "    def find_spec(self, name, path=None, target=None):\n"
                   "        if name == 'lib.import_verify':\n"
                   f"            raise ImportError({planted!r})\n"
                   "        return None\n"
                   "sys.meta_path.insert(0, Refuse())\n"
                   f"sys.path.insert(0, {str(TOOLS)!r})\n"
                   f"sys.argv = [{validator!r}, '--vault-path', {str(self.root)!r}, '--no-emit']\n"
                   f"runpy.run_path({validator!r}, run_name='__main__')\n")
        with tempfile.TemporaryDirectory(prefix="validator-telemetry-") as telemetry:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
            env.update(PYTHONHASHSEED="0", TROPO_ORIGIN="test", TROPO_TELEMETRY_ROOT=telemetry)
            done = subprocess.run([sys.executable, "-B", "-c", wrapper], cwd=str(self.root), env=env,
                                  capture_output=True, text=True, timeout=600)
        out = done.stdout
        self.assertIn("--- Sidecar↔Entry Parity", out, f"FIXTURE DID NOT PLANT: the validator never reached the parity "
                                                        f"section:\n{out[-1500:]}{done.stderr[-1500:]}")
        self.assertTrue("\nSummary: " in out and "Traceback" not in done.stderr,
                        f"the validator did not complete when the parity check's library failed to import:\n"
                        f"{done.stderr[-1500:]}")
        section = out.split("--- Sidecar↔Entry Parity", 1)[1].split("\n---", 1)[0]
        warns = [line for line in section.splitlines() if "[WARN]" in line]
        self.assertTrue(len(warns) == 1 and planted in warns[0],
                        f"the parity section did not print ONE WARN naming the failed import:\n{section}")
        self.assertIn("--- Sidecar↔Source Pairing", out, "the sections after the parity check did not run")


# ---- phase 8, part 2: AC12's controls ------------------------------------------- #
_AC12 = f"{MODULE}.ReadersOfTheWalkerAreUnmoved"
_VALIDATE = "tropo-validate.py"

CONTROLS.update({
    # The spec's AC12 control, re-aimed at Argus's ruling (evt 2498): exactly the old 1-only set restored, and the
    # walker-entry fixture (schema_version 2) WARNs again.
    "validator-expects-schema-1": dict(
        file=_VALIDATE,
        old="EXTERNAL_ARTIFACT_SCHEMA_VERSIONS = frozenset({'1', '2'})\n",
        new="EXTERNAL_ARTIFACT_SCHEMA_VERSIONS = frozenset({'1'})\n",
        tests=[f"{_AC12}.test_a_walker_entry_is_well_formed_by_the_validators_expectation"],
        phrases=["the validator WARNs on the schema version the walker writes"]),
    # The other half of the set: 2 alone, and the instances at 1 (the manual scaffold, the walker before v1.0.6) WARN.
    "validator-expects-schema-2-only": dict(
        file=_VALIDATE,
        old="EXTERNAL_ARTIFACT_SCHEMA_VERSIONS = frozenset({'1', '2'})\n",
        new="EXTERNAL_ARTIFACT_SCHEMA_VERSIONS = frozenset({'2'})\n",
        tests=[f"{_AC12}.test_schema_version_1_and_2_pass_and_anything_else_warns"],
        phrases=["the validator WARNs on schema_version: 1, a schema_version an instance carries"]),
    # The pre-ruling guard: an empty schema_version read as nothing to check, and it passes.
    "validator-empty-schema-passes": dict(
        file=_VALIDATE,
        old="        if (sv or '').strip() not in EXTERNAL_ARTIFACT_SCHEMA_VERSIONS:\n",
        new="        if sv and sv.strip() not in EXTERNAL_ARTIFACT_SCHEMA_VERSIONS:\n",
        tests=[f"{_AC12}.test_schema_version_1_and_2_pass_and_anything_else_warns"],
        phrases=["schema_version: passed the validator"]),
    "validator-parity-own-comparison": dict(
        file=_VALIDATE,
        old="        differ = import_verify.pair_disagreements(holder, entry, 'file')\n",
        new="        differ = [(f, holder.get(f), entry.get(f)) for f in sorted(set(holder) | set(entry)) "
            "if f not in ('source_path', 'source_sidecar') and holder.get(f) != entry.get(f)]\n",
        tests=[f"{_AC12}.test_the_parity_check_is_verifys_one_function_imported_not_copied"],
        phrases=["the validator's parity check does not call verify's"]),
    "verify-pair-check-copied": dict(
        file=_VERIFY,
        old="        for field, held, kept in pair_disagreements(holder, entry, record.kind):\n",
        new="        for field, held, kept in [(f, holder.get(f), entry.get(f)) for f in sorted(set(holder) | set(entry)) "
            "if _field(f, holder.get(f)) != _field(f, entry.get(f))]:\n",
        tests=[f"{_AC12}.test_the_parity_check_is_verifys_one_function_imported_not_copied"],
        phrases=["verify's own pair check does not call the shared function"]),
    "parity-derived-fields-ignored": dict(
        file=_VERIFY,
        old="    derived = DERIVED_FOLDER_FIELDS if kind == \"folder\" else DERIVED_FILE_FIELDS\n    return [",
        new="    derived = ()\n    return [",
        tests=[f"{_AC12}.test_the_validator_and_verify_report_the_same_disagreement"],
        phrases=["the validator did not report the sidecar and entry disagreeing on title"]),
    "validator-parity-section-dropped": dict(
        file=_VALIDATE,
        old="    sp_findings, sp_checked, sp_defects = check_sidecar_entry_parity(vault)\n",
        new="    sp_findings, sp_checked, sp_defects = [], 0, 0\n",
        tests=[f"{_AC12}.test_the_validators_own_run_prints_the_parity_section"],
        phrases=["the validator's run does not report the disagreement"]),
    # Talos's guard ruling: the import unguarded, and a failed import ends the validator at the parity section.
    "parity-import-unguarded": dict(
        file=_VALIDATE,
        old="    try:  # the importer's libraries, loaded for this check only\n"
            "        from lib import import_apply, import_pair, import_verify\n"
            "    except Exception as exc:  # noqa: BLE001 -- any failure to load them is this section's one WARN, "
            "never the gate's end\n",
        new="    from lib import import_apply, import_pair, import_verify\n"
            "    if False:\n",
        tests=[f"{_AC12}.test_a_parity_library_that_fails_to_import_is_one_warn_and_the_validator_completes"],
        phrases=["the validator did not complete when the parity check's library failed to import"]),
})


# --------------------------------------------------------------------------- #
# Phase 9: AC14 as amended. The retained home is history, never live state.    #
# Argus 2682; Mike approved the amendment in the G152 chat ("I approve it"),   #
# Metis G152 applied the reviewed after-copy to the locked spec.               #
# --------------------------------------------------------------------------- #

PHASE9_LIVE_RECORD = "5a11ec0ffee1"      # a live record of this Studio that names three uids
PHASE9_NOWHERE_UID = "0badc0ffee77"      # a uid that exists nowhere: the positive control of the cross-reference test


class RetainedHomeIsHistoryNeverLiveState(ApplyCase):
    """AC14, amended. `<folder>/.legacy-sidecars/` holds the unchanged bytes of an identity a source carried: HISTORY. The
    walker ingests and governs nothing under it (no folder, no sidecar event, no index row comes from a retained copy), and
    the validator neither sweeps it as a sidecar nor admits a uid found there into the set its reference check resolves
    against: a retained foreign uid is never reference authority. The name is the one constant of lib/legacy_home, imported
    by both. Every scenario starts from what the product itself retained (a real replace through the real apply); the one
    thing the product cannot yet write, a retained FOLDER marker (apply refuses that replace until the home is ruled,
    `legacy-marker-home-unruled`), is planted from the bytes of a marker the walker's own writer made."""

    applied_on_setup = False

    def setUp(self) -> None:
        self.assertIsNotNone(load_apply(), "there is no lib/import_apply.py: apply is not built")
        self.studio = LegacyStudio(self, self.walker)
        self.root = self.studio.root
        self.home = legacy_home().LEGACY_SIDECARS
        self.validator = load_validator()

    # -- the Studio: both kinds of retained holder beside live records ------------------------------------------- #

    def plant(self) -> dict:
        studio, home = self.studio, self.home
        current = studio.walker_record(CURRENT)                 # a folder governed here, with its pair
        foreign = studio.foreign_sidecar(COPIED)
        done = studio.apply(studio.legacy_manifest(COPIED))     # the product retains the foreign sidecar
        self.assertEqual(done.returncode, 0,
                         f"FIXTURE DID NOT PLANT: the replace did not complete:\n{done.stdout[-1500:]}{done.stderr[-800:]}")
        file_copy = studio.retained(COPIED)
        self.assertEqual(file_copy.read_bytes(), foreign, "FIXTURE DID NOT PLANT: the retained file sidecar")
        with tempfile.TemporaryDirectory(prefix="elsewhere-") as other:
            folder = Path(other) / "elsewhere"
            folder.mkdir()
            with quiet():
                self.walker.write_folder_marker(folder, FOREIGN_MARKER_UID, "elsewhere", "projects/elsewhere", FOREIGN_PARENT, owner=TOOL_OWNER)
            marker_bytes = (folder / ".tropo-studio" / ".tropo-folder.md").read_bytes()
        marker_copy = studio.retained(LEGACY_DIR)               # <folder>/<home>/.tropo-studio/.tropo-folder.md
        marker_copy.parent.mkdir(parents=True, exist_ok=True)
        marker_copy.write_bytes(marker_bytes)
        # A retained copy of an identity this Studio still has an entry for, edited since: swept as a live sidecar it
        # would disagree with its entry.
        live = studio.sidecar(CURRENT).read_text(encoding="utf-8")
        self.assertEqual(live.count('title: "current.txt"\n'), 1, "FIXTURE DID NOT PLANT: the sidecar's title line")
        current_copy = self.root / LEGACY_DIR / home / ".tropo-studio" / "current.txt.tropo.md"
        current_copy.write_text(live.replace('title: "current.txt"\n', 'title: "an earlier title"\n'), encoding="utf-8")
        for copy in (file_copy, marker_copy, current_copy):
            self.assertIn(home, copy.relative_to(self.root).parts, f"FIXTURE DID NOT PLANT: {copy} is not in the home")
        return {"file": file_copy, "marker": marker_copy, "current_copy": current_copy, "current_uid": current}

    def governed(self):
        patterns = self.walker.parse_tropoignore(self.root)
        return patterns, [folder for folder, _marker in self.walker.find_governed_folders(self.root, patterns)]

    def mentions(self, findings) -> list:
        return [line for line in findings if self.home in line]

    # -- the walker ------------------------------------------------------------------------------------------------ #

    def test_the_walker_finds_no_governed_folder_in_a_retained_home(self):
        planted = self.plant()
        _patterns, governed = self.governed()
        inside = [folder for folder in governed if self.home in folder.relative_to(self.root).parts]
        self.assertEqual(inside, [], f"the walker found a governed folder in a retained home: {inside}")
        self.assertIn(self.root / LEGACY_DIR, governed, "the walker lost a live governed folder (the exclusion is too wide)")
        self.assertIn(self.root / "projects" / "copied", governed, "the walker lost the live folder whose sidecar was replaced")
        self.assertTrue(planted["marker"].is_file(), "a reader changed the retained folder marker")

    def test_the_walkers_enumeration_of_a_governed_folder_lists_nothing_from_its_retained_home(self):
        self.plant()
        patterns, governed = self.governed()
        sidecars, orphan_sources, orphan_sidecars = [], [], []
        for folder in governed:
            self.walker._enumerate_governed_folder(folder, self.root, patterns, sidecars, orphan_sources, orphan_sidecars)
        listed = self.mentions(json.dumps(item) for item in (*sidecars, *orphan_sources, *orphan_sidecars))
        self.assertEqual(listed, [], f"the walker's enumeration of a governed folder listed its retained home: {listed}")
        self.assertTrue(any("current.txt" in json.dumps(item) for item in sidecars),
                        "the enumeration lost the live pair (the exclusion is too wide)")

    def test_the_walkers_scan_lists_nothing_from_a_retained_home_at_the_studio_root(self):
        """The folder here is the Studio root itself: a retained home at <root>/.legacy-sidecars/."""
        planted = self.plant()
        at_root = self.root / self.home / ".tropo-studio"
        at_root.mkdir(parents=True)
        (at_root / "note.txt.tropo.md").write_bytes(planted["file"].read_bytes())
        with quiet() as sink:
            self.walker.cmd_scan(types.SimpleNamespace(), self.root)
        text = sink.getvalue()
        scan = json.loads(text[text.index("{"):])
        listed = self.mentions(json.dumps(item) for key in ("sidecars", "orphan_sources", "orphan_sidecars") for item in scan[key])
        self.assertEqual(listed, [], f"the walker's scan listed a retained home at the Studio root: {listed}")

    def test_the_walker_emits_no_sidecar_event_for_a_retained_copy(self):
        self.plant()
        (self.root / LEGACY_DIR / "fresh.txt").write_text("new\n", encoding="utf-8")   # live content, so events are not empty
        patterns, governed = self.governed()
        events = []
        with quiet():
            for folder in governed:
                self.walker._detect_deltas_in_folder(folder, self.root, patterns, events)
            self.walker._detect_deltas_at_root(self.root, patterns, events)
        self.assertTrue(any(event.get("type") == "new-uncompanioned-file" and "fresh.txt" in json.dumps(event) for event in events),
                        f"FIXTURE DID NOT PLANT: the walker emitted no event for a live uncompanioned file: {events}")
        self.assertEqual(self.mentions(json.dumps(event) for event in events), [],
                         f"the walker emitted an event from a retained copy: {events}")

    def test_the_ungoverned_pass_does_not_reach_a_retained_home_below_a_governed_parent(self):
        """Metis G152 1510 and A213 2724: `_detect_deltas_in_ungoverned_folders` skips a governed folder with `marker.exists() -> continue`, and
        that `continue` ran BEFORE the prune, so below a GOVERNED parent the walk descended into the retained home and emitted
        `new-uncompanioned-file`/`create_sidecar` for a plain file in it. The first form of this test used an UNGOVERNED parent, where the
        dot-directory rule drops the home anyway, and so could not see it. The exclusion now runs ahead of the shortcut, so nothing under the home
        is reached on any path; the live sibling must still emit."""
        parent = self.root / "04-external-work" / "drop"
        sibling = parent / "live-child" / "current.txt"
        sibling.parent.mkdir(parents=True)
        sibling.write_text("live\n", encoding="utf-8")
        anchor = parent / "anchor.txt"
        anchor.write_text("anchor\n", encoding="utf-8")
        with telemetry_redirected(), quiet():
            create_sidecar(self.walker, self.root, anchor)                  # `drop` now holds a marker: it is a GOVERNED parent
        self.assertTrue((parent / ".tropo-studio" / ".tropo-folder.md").is_file(), "FIXTURE DID NOT PLANT: the parent is not governed")
        history = parent / self.home / "history.txt"
        history.parent.mkdir()
        history.write_text("history\n", encoding="utf-8")
        patterns = self.walker.parse_tropoignore(self.root)
        events = []
        with quiet():
            self.walker._detect_deltas_in_ungoverned_folders(self.root, patterns, events)
        emitted = [json.dumps(event) for event in events]
        self.assertTrue(any("live-child/current.txt" in line for line in emitted),
                        f"FIXTURE DID NOT PLANT: the live sibling below the governed parent emitted nothing: {emitted}")
        self.assertEqual([line for line in emitted if "history.txt" in line or self.home in line], [],
                         f"the ungoverned-folder pass reached a retained home below a governed parent and emitted for it: {emitted}")

    def test_the_walkers_ingest_walk_prunes_a_retained_home_by_name_as_a_stated_redundancy(self):
        """AC15, as Mike approved it: the walker diff shows the reserved name "imported and used where the walk prunes and where it finds
        folder markers" (A213 2705). `cmd_ingest`'s `os.walk` is the one place that is a STATED REDUNDANCY: it prunes before anything can skip the
        prune, and the generic dot-directory rule also drops the home, so removing the name there alone changes nothing and a control there could
        not fail. (It is NOT true of the ungoverned-folder pass, whose marker shortcut skipped its prune: see the test above, which has a real
        control.) What can fail here is the PAIR, and a double-mutant control removes the name AND the dot rule from this walk and turns this red."""
        stray = self.root / "04-external-work" / "drop" / self.home / "stray.txt"
        stray.parent.mkdir(parents=True)
        stray.write_text("history\n", encoding="utf-8")
        live = self.root / "04-external-work" / "drop" / "live.txt"
        live.write_text("live\n", encoding="utf-8")
        with telemetry_redirected(), quiet():
            ingest(self.walker, self.root, self.root / "04-external-work" / "drop")
        self.assertTrue((live.parent / ".tropo-studio" / "live.txt.tropo.md").is_file(),
                        "FIXTURE DID NOT PLANT: ingest wrote no sidecar for a live file")
        self.assertFalse((stray.parent / ".tropo-studio" / "stray.txt.tropo.md").exists(),
                         "ingest walked into a retained home and wrote a sidecar there")
        # Direct create-sidecar now refuses a retained source (A213 2731), so the real run above stays green even when the WALK selects the file:
        # the entry guard is a third mechanism behind the prune pair. The dry run never reaches create-sidecar, so it shows what the walk itself
        # selects, and this is the assertion the double-mutant control turns red.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.walker.cmd_ingest(types.SimpleNamespace(root=str(self.root / "04-external-work" / "drop"), json=True, dry_run=True), self.root)
        selected = json.loads(out.getvalue())["created_files"]
        self.assertEqual([f for f in selected if self.home in f], [],
                         f"the ingest walk SELECTED a file in a retained home (dry run): {selected}")

    # -- the validator --------------------------------------------------------------------------------------------- #

    def test_the_validators_uid_stability_sweep_skips_a_retained_sidecar(self):
        self.plant()
        findings, _checked, _defects = self.validator.check_uid_stability_across_tier(self.root)
        self.assertEqual(self.mentions(findings), [],
                         f"the validator's uid-stability sweep swept a retained sidecar as a live one: {findings}")

    def test_the_validators_pairing_sweep_skips_a_retained_folder(self):
        self.plant()
        findings, _checked, _defects = self.validator.check_sidecar_source_pairing(self.root)
        self.assertEqual(self.mentions(findings), [],
                         f"the validator's pairing sweep swept a retained folder as a live one: {findings}")

    def test_the_validators_parity_sweep_skips_a_retained_sidecar(self):
        self.plant()
        findings, checked, _defects = self.validator.check_sidecar_entry_parity(self.root)
        self.assertEqual(self.mentions(findings), [],
                         f"the validator's parity sweep compared a retained sidecar with a live entry: {findings}")
        self.assertGreaterEqual(checked, 1, "the parity sweep read no live pair (the exclusion is too wide)")

    def test_a_live_record_whose_referenced_uid_exists_only_in_a_retained_copy_fails_the_cross_reference_check(self):
        """The validator as a program over the Studio. The live record names three uids: this Studio's own pair (resolves), the
        foreign uid that exists only in the retained copy of the sidecar another Studio wrote (must NOT resolve), and a uid that
        exists nowhere (the positive control: it must be reported, or a missing report for the foreign uid proves nothing)."""
        planted = self.plant()
        self.assertNotIn(FOREIGN_UID, self.studio.all_indexed(), "FIXTURE DID NOT PLANT: the foreign uid is indexed here")
        record = self.root / "vault" / "files" / f"{PHASE9_LIVE_RECORD}.md"
        record.write_text(f"---\nuid: '{PHASE9_LIVE_RECORD}'\ntype: note\ntitle: names two uids\nstatus: active\n"
                          f"state: active\nrefs:\n  - {planted['current_uid']}\n  - {FOREIGN_UID}\n  - {PHASE9_NOWHERE_UID}\n"
                          f"---\n\nA live record.\n", encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="validator-telemetry-") as telemetry:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
            env.update(PYTHONHASHSEED="0", TROPO_ORIGIN="test", TROPO_TELEMETRY_ROOT=telemetry)
            done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-validate.py"), "--vault-path", str(self.root),
                                   "--no-emit"], cwd=str(self.root), env=env, capture_output=True, text=True, timeout=600)
        out = done.stdout
        failed = [line.strip() for line in out.splitlines()
                  if line.strip().startswith("[FAIL]") and f"{PHASE9_LIVE_RECORD}.md" in line]
        # The positive control: a uid that exists nowhere IS reported, so a missing FAIL for the foreign uid is the retained
        # copy being admitted as authority, not the check saying nothing in this Studio.
        self.assertTrue(any(f"references {PHASE9_NOWHERE_UID}" in line for line in failed),
                        f"FIXTURE DID NOT PLANT: the cross-reference check did not report a uid that exists nowhere:\n"
                        f"{failed or out[-1200:]}{done.stderr[-600:]}")
        self.assertTrue(any(f"references {FOREIGN_UID}" in line for line in failed),
                        f"a foreign uid that exists only in a retained copy resolved as reference authority:\n"
                        f"{failed or out[-1500:]}{done.stderr[-600:]}")
        self.assertFalse(any(f"references {planted['current_uid']}" in line for line in failed),
                         f"the live record's reference to this Studio's own pair did not resolve: {failed}")


# ---- phase 9: the amended AC14's controls. Each removes ONE use of the reserved name and turns its own assertion red ---- #
_AC14_HOME = f"{MODULE}.RetainedHomeIsHistoryNeverLiveState"
_HOME_WALKER_GOVERNED = f"{_AC14_HOME}.test_the_walker_finds_no_governed_folder_in_a_retained_home"
_HOME_WALKER_ENUMERATION = f"{_AC14_HOME}.test_the_walkers_enumeration_of_a_governed_folder_lists_nothing_from_its_retained_home"
_HOME_WALKER_SCAN = f"{_AC14_HOME}.test_the_walkers_scan_lists_nothing_from_a_retained_home_at_the_studio_root"
_HOME_WALKER_EVENTS = f"{_AC14_HOME}.test_the_walker_emits_no_sidecar_event_for_a_retained_copy"
_HOME_VALIDATOR_STABILITY = f"{_AC14_HOME}.test_the_validators_uid_stability_sweep_skips_a_retained_sidecar"
_HOME_VALIDATOR_PAIRING = f"{_AC14_HOME}.test_the_validators_pairing_sweep_skips_a_retained_folder"
_HOME_VALIDATOR_PARITY = f"{_AC14_HOME}.test_the_validators_parity_sweep_skips_a_retained_sidecar"
_HOME_VALIDATOR_AUTHORITY = (f"{_AC14_HOME}.test_a_live_record_whose_referenced_uid_exists_only_in_a_retained_copy_fails_"
                             "the_cross_reference_check")
_FOLDER_TOOL = "tests.test_tropo_folder_retained_home_f0150d693472.TheFolderToolNeverReadsARetainedCopyAsLive"
_SCANNER = "tests.test_scan_import_state_retained_home_f0150d693472.ARetainedHomeIsNeitherAnOrphanNorAFinding"

CONTROLS.update({
    # The walker: where it finds folder markers, where it enumerates a governed folder, where it scans the root.
    "home-walker-marker-discovery": dict(
        file=_WALKER,
        old="        if legacy_home.LEGACY_SIDECARS in rel_parts:\n            continue\n", new="",
        tests=[_HOME_WALKER_GOVERNED, _HOME_WALKER_EVENTS],
        phrases=["the walker found a governed folder in a retained home"]),
    "home-walker-enumeration": dict(
        file=_WALKER,
        old=("        if entry.name == legacy_home.LEGACY_SIDECARS:\n            continue   # this folder's retained home: "
             "history, never a sub-folder or an orphan source (AC14, as amended)\n"), new="",
        tests=[_HOME_WALKER_ENUMERATION],
        phrases=["the walker's enumeration of a governed folder listed its retained home"]),
    "home-walker-root-scan": dict(
        file=_WALKER,
        old=("        if entry.name == legacy_home.LEGACY_SIDECARS:\n            continue   # a retained home at the Studio root "
             "is history, not an orphan source (AC14, as amended)\n"), new="",
        tests=[_HOME_WALKER_SCAN],
        phrases=["the walker's scan listed a retained home at the Studio root"]),
    # The validator: each sidecar sweep, and the reference-authority walk.
    "home-validator-parity-sweep": dict(
        file=_VALIDATE,
        old=("        if _in_retained_home(sidecar, vault):\n            continue   # a retained copy is history, not a live pair "
             "(AC14, as amended)\n"), new="",
        tests=[_HOME_VALIDATOR_PARITY],
        phrases=["the validator's parity sweep compared a retained sidecar with a live entry"]),
    "home-validator-pairing-sweep": dict(
        file=_VALIDATE,
        old=("        if _in_retained_home(tropo_studio, vault):\n            continue   # a retained folder is history, not a "
             "governed folder (AC14, as amended)\n"), new="",
        tests=[_HOME_VALIDATOR_PAIRING],
        phrases=["the validator's pairing sweep swept a retained folder as a live one"]),
    "home-validator-stability-sweep": dict(
        file=_VALIDATE,
        old=("        if _in_retained_home(sidecar, vault):\n            continue   # a retained copy is history: its uid has no "
             "projection here, by design (AC14, as amended)\n"), new="",
        tests=[_HOME_VALIDATOR_STABILITY],
        phrases=["the validator's uid-stability sweep swept a retained sidecar as a live one"]),
    "home-validator-reference-authority": dict(
        file=_VALIDATE,
        old="            if legacy_home.LEGACY_SIDECARS in rel.parts:\n                continue\n", new="",
        tests=[_HOME_VALIDATOR_AUTHORITY],
        phrases=["a foreign uid that exists only in a retained copy resolved as reference authority"]),
    # The ungoverned-folder pass (Metis G152 1510, A213 2724): its marker shortcut `continue`s past the prune, so the name must be applied AHEAD of
    # it. Here the name does real work and has REAL single-mutation controls: removed, and moved back after the shortcut.
    "home-ungoverned-pass-exclusion-removed": dict(
        file=_WALKER,
        old="        dirnames[:] = [d for d in dirnames if d != legacy_home.LEGACY_SIDECARS]\n", new="",
        tests=[f"{_AC14_HOME}.test_the_ungoverned_pass_does_not_reach_a_retained_home_below_a_governed_parent"],
        phrases=["the ungoverned-folder pass reached a retained home below a governed parent"]),
    "home-ungoverned-pass-exclusion-after-the-shortcut": dict(
        file=_WALKER,
        old=("        dirnames[:] = [d for d in dirnames if d != legacy_home.LEGACY_SIDECARS]\n"
             "        marker = folder / '.tropo-studio' / '.tropo-folder.md'\n        if marker.exists():\n            continue\n"),
        new=("        marker = folder / '.tropo-studio' / '.tropo-folder.md'\n        if marker.exists():\n            continue\n"
             "        dirnames[:] = [d for d in dirnames if d != legacy_home.LEGACY_SIDECARS]\n"),
        tests=[f"{_AC14_HOME}.test_the_ungoverned_pass_does_not_reach_a_retained_home_below_a_governed_parent"],
        phrases=["the ungoverned-folder pass reached a retained home below a governed parent"]),
    # tropo-folder.py (A213 2712, Metis G152 1499): ten rglob sites, ONE wrapper (_live_rglob), ONE shared predicate (lib/legacy_home.in_retained_home).
    # Argus's control: the predicate returns False and the tests that read a retained copy as live turn red. And one site put back to a raw rglob.
    "folder-tool-predicate-returns-false": dict(
        file="lib/legacy_home.py", old="    return LEGACY_SIDECARS in parts\n", new="    return False\n",
        tests=[f"{_FOLDER_TOOL}.test_the_sidecar_listing_holds_the_live_sidecar_and_not_the_retained_one",
               f"{_FOLDER_TOOL}.test_the_authority_snapshot_holds_no_uid_from_a_retained_copy",
               f"{_FOLDER_TOOL}.test_a_retained_copy_claiming_a_live_records_uid_does_not_collide_with_it",
               f"{_FOLDER_TOOL}.test_a_retained_marker_claiming_a_live_records_uid_does_not_collide_with_it",
               f"{_FOLDER_TOOL}.test_the_reconcile_pass_defers_no_event_about_a_retained_copy"],
        phrases=["the mounted folder's sidecar listing included a retained copy"]),
    "folder-tool-reconcile-site-back-to-a-raw-rglob": dict(
        file="tropo-folder.py",
        old="    for governed in sorted(_live_rglob(folder, \".tropo-studio/.tropo-folder.md\")):\n",
        new="    for governed in sorted(folder.rglob(\".tropo-studio/.tropo-folder.md\")):\n",
        tests=[f"{_FOLDER_TOOL}.test_the_reconcile_pass_defers_no_event_about_a_retained_copy",
               f"{_FOLDER_TOOL}.test_every_rglob_in_the_tool_goes_through_the_one_wrapper"],
        phrases=["the reconcile pass deferred an event about a retained copy"]),
    # The boot scan (tropo-scan-import-state.py), the fourth reader of 'a retained copy is never live' (A213 2726): the predicate returns False
    # (Argus's control), and the scan stops asking it.
    "scanner-predicate-returns-false": dict(
        file="lib/legacy_home.py", old="    return LEGACY_SIDECARS in parts\n", new="    return False\n",
        tests=[f"{_SCANNER}.test_a_retained_home_without_a_marker_is_not_an_orphan",
               f"{_SCANNER}.test_a_retained_home_holding_a_marker_is_not_a_governed_folder",
               f"{_SCANNER}.test_a_real_orphan_and_a_live_governed_folder_beside_a_retained_home_are_still_reported"],
        phrases=["the boot scan reported a retained home as an orphan"]),
    "scanner-stops-asking-the-predicate": dict(
        file="tropo-scan-import-state.py",
        old=("    if is_dir and legacy_home is not None and legacy_home.in_retained_home(entry, studio_root):\n"
             "        return 'kernel-or-ignored'\n"), new="",
        tests=[f"{_SCANNER}.test_a_retained_home_without_a_marker_is_not_an_orphan",
               f"{_SCANNER}.test_a_retained_home_holding_a_marker_is_not_a_governed_folder"],
        phrases=["the boot scan reported a retained home as an orphan"]),
    # cmd_ingest's walk prunes before anything can skip the prune, and the dot-directory rule also drops the home: a STATED REDUNDANCY (A213 2705),
    # so no single-mutation control exists there. This DOUBLE mutant removes the name AND the dot rule from that walk.
    "home-ingest-prune-pair-removed": dict(
        file=_WALKER,
        old=("                       if not d.startswith('.')\n                       and d != legacy_home.LEGACY_SIDECARS\n"
             "                       and d not in KERNEL_INGEST_NEVER\n"),
        new="                       if d not in KERNEL_INGEST_NEVER\n",
        tests=[f"{_AC14_HOME}.test_the_walkers_ingest_walk_prunes_a_retained_home_by_name_as_a_stated_redundancy"],
        phrases=["the ingest walk SELECTED a file in a retained home (dry run)"]),
})


# --------------------------------------------------------------------------- #
# AC13: it works in a stranger's Studio. A customer Studio is a genesis Studio    #
# (no Argo record in it) holding the SHIPPED tools only: a copy of vault/tools    #
# without its tests and of .tropo/scripts, as the box carries them. Every command  #
# runs from that copy, so a path into this checkout, a founder's name or an        #
# Argo layout the tools assumed shows as a failure, not as a pass.                #
# --------------------------------------------------------------------------- #

#: The files that ARE the importer's own source: the batch tool and the libraries it owns.
_STRANGER_SOURCES = ("tropo-import-batch.py", "lib/import_manifest.py", "lib/import_apply.py", "lib/import_verify.py",
                     "lib/import_pair.py", "lib/legacy_home.py")
#: Names that belong to the founder's or this Studio's own work and may not appear in a shipped importer (built from
#: pieces so this file does not itself match its own scan).
_NOT_IN_A_SHIPPED_IMPORTER = tuple(re.compile(p, re.IGNORECASE) for p in (
    "mind" + "bridge", "cos" + "mo", r"\bmi" + r"ke\b", r"\bma" + r"z\b", "mmazi" + "arz", "argo" + "-os", "/Us" + "ers/", "tropo" + "-ai/"))


class WorksInAStrangersStudio(unittest.TestCase):
    """AC13: the batch tool and the pair writer carry no founder or product name or path; every path is a manifest or
    command argument; the tool runs on the interpreter floor the box ships (Python 3.9); entries under a slug-prefixed
    filename resolve through lib/governed_path; and a customer-Studio fixture runs plan, apply, verify and refresh end to
    end from its own copy of the tools."""

    CUSTOMER = "Northwind Traders (customer)"        # a space and parentheses: nothing may split or quote a path by hand
    SOURCES = "clients/northwind/Q3 deliverables"    # no `projects/`, no `inbox/`: nothing may assume a layout
    EXECUTIVE = "pat"

    def setUp(self) -> None:
        tmp = tempfile.mkdtemp(prefix="stranger-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.tmp = Path(tmp).resolve()
        # a genesis Studio built the way a customer's is: the shipped tools are in place FIRST and the customer's OWN indexer builds and seals the
        # index (the index records the digests of the tools that derived it, so an index built by another copy of the tools would be a stranger to them)
        self.root = self.tmp / self.CUSTOMER
        (self.root / ".tropo").mkdir(parents=True)
        (self.root / ".tropo" / "studio-identity.md").write_text(STUDIO_IDENTITY, encoding="utf-8")
        (self.root / "vault" / "files").mkdir(parents=True)
        (self.root / "vault" / "capsules").mkdir()
        ignore = shutil.ignore_patterns("tests", "__pycache__", ".pytest_cache")
        shutil.copytree(TOOLS, self.root / "vault" / "tools", ignore=ignore)
        shutil.copytree(TOOLS.parents[1] / ".tropo" / "scripts", self.root / ".tropo" / "scripts", ignore=ignore)
        self.tool = self.root / "vault" / "tools" / "tropo-import-batch.py"
        built = self.customers_indexer("--apply", "--skip-rehydrate")
        self.assertEqual(built.returncode, 0, "the customer's own indexer could not build the genesis index" + self.tell(built))
        folder = self.root / self.SOURCES
        folder.mkdir(parents=True)
        self.bytes = {"offer.txt": b"the offer, version 3\n", "terms.md": b"# Terms\nnet 30\n"}
        for name, data in self.bytes.items():
            (folder / name).write_bytes(data)
        self.manifest_path = self.tmp / "northwind-batch.yaml"
        import yaml
        self.manifest_path.write_text(yaml.safe_dump(self.manifest(), sort_keys=False), encoding="utf-8")

    def manifest(self) -> dict:
        return {"batch": {"run": "nw1", "owner": self.EXECUTIVE, "scope": "private", "tags": ["northwind"]},
                "folders": [{"path": self.SOURCES, "class": "project", "description": "Northwind Q3 deliverables"}],
                "files": [{"source": f"{self.SOURCES}/{name}", "sha256": hashlib.sha256(data).hexdigest(),
                           "description": f"Northwind {name}", "tags": ["northwind"]} for name, data in self.bytes.items()]}

    def run_tool(self, *args) -> subprocess.CompletedProcess:
        """The CUSTOMER'S copy of the batch tool, as a program, from the customer's Studio; nothing of this checkout on its path."""
        return self._customers(self.tool, *args)

    def customers_indexer(self, *args) -> subprocess.CompletedProcess:
        return self._customers(self.root / "vault" / "tools" / "tropo-rebuild-index.py", *args, "--vault-path", str(self.root))

    def _customers(self, program: Path, *args) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory(prefix="stranger-telemetry-") as telemetry:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith(("GIT_", "TROPO_"))}
            env.update({"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"})
            return subprocess.run([sys.executable, "-B", str(program), *args], cwd=str(self.root), env=env,
                                  capture_output=True, text=True, timeout=300)

    def on_manifest(self, command: str, *extra) -> subprocess.CompletedProcess:
        return self.run_tool(command, "--studio-root", str(self.root), *extra, str(self.manifest_path))

    @staticmethod
    def tell(proc: subprocess.CompletedProcess) -> str:
        return f"\n--- stdout\n{proc.stdout[-1800:]}\n--- stderr\n{proc.stderr[-1800:]}"

    @staticmethod
    def verify_errors(proc: subprocess.CompletedProcess) -> list:
        report = json.loads(proc.stdout.splitlines()[0])
        return [check["id"] for check in report["checks"] if check["severity"] == "ERROR" and check["status"] == "fail"]

    def file_entries(self) -> dict:
        """{uid: entry path} of the file records the batch wrote (frontmatter `type: external-artifact`)."""
        found = {}
        for path in sorted((self.root / "vault" / "files").glob("*.md")):
            front = front_of(path)
            if front.get("type") == "external-artifact":
                found[str(front["uid"])] = path
        return found

    def test_plan_apply_verify_and_refresh_run_end_to_end_from_the_customers_own_tools(self) -> None:
        before = tree_bytes(self.root)
        plan = self.on_manifest("plan")
        self.assertEqual(plan.returncode, 0, "plan did not run in the customer Studio" + self.tell(plan))
        self.assertEqual(tree_difference(before, tree_bytes(self.root)), [], "plan wrote into the customer Studio")
        applied = self.on_manifest("apply", "--executive", self.EXECUTIVE)
        self.assertEqual(applied.returncode, 0, "apply did not run in the customer Studio" + self.tell(applied))
        entries = self.file_entries()
        self.assertEqual(len(entries), len(self.bytes), f"apply wrote {len(entries)} file entries, not {len(self.bytes)}: {sorted(entries.values())}")
        verified = self.on_manifest("verify")
        self.assertEqual(verified.returncode, 0, "verify failed in the customer Studio" + self.tell(verified))
        self.assertEqual(self.verify_errors(verified), [], "verify reported ERROR checks in the customer Studio")
        refreshed = self.run_tool("refresh", "--studio-root", str(self.root), "--executive", self.EXECUTIVE, "--manifest", str(self.manifest_path))
        self.assertEqual(refreshed.returncode, 0, "refresh failed in the customer Studio" + self.tell(refreshed))
        again = self.on_manifest("verify")
        self.assertEqual((again.returncode, self.verify_errors(again)), (0, []), "verify after refresh failed" + self.tell(again))
        # nothing of this checkout or of the Argo layout leaked into what the run wrote or printed
        after = tree_bytes(self.root)
        leaked = []
        for rel in sorted(rel for rel in after if before.get(rel) != after[rel]):
            path = self.root / rel
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")
                leaked += [f"{rel}: {needle}" for needle in (str(TOOLS.parents[1]), "projects/acme-demo") if needle in text]
        for proc in (plan, applied, verified, refreshed):
            leaked += [f"output: {needle}" for needle in (str(TOOLS.parents[1]),) if needle in proc.stdout + proc.stderr]
        self.assertEqual(leaked, [], "the run carried a path of this checkout into the customer Studio")

    def test_entries_under_slug_prefixed_names_are_found_where_they_are(self) -> None:
        applied = self.on_manifest("apply", "--executive", self.EXECUTIVE)
        self.assertEqual(applied.returncode, 0, "apply did not run in the customer Studio" + self.tell(applied))
        slugged = {}
        for uid, path in self.file_entries().items():
            slugged[uid] = path.with_name(f"northwind-record-{uid}.md")
            path.rename(slugged[uid])
        proc = self.customers_indexer("--apply", "--skip-rehydrate")
        self.assertEqual(proc.returncode, 0, "the customer's reindex failed" + self.tell(proc))
        refreshed = self.run_tool("refresh", "--studio-root", str(self.root), "--executive", self.EXECUTIVE, "--manifest", str(self.manifest_path))
        self.assertEqual(refreshed.returncode, 0, "refresh failed when the entries carry slug-prefixed names" + self.tell(refreshed))
        for uid, path in slugged.items():
            self.assertTrue(path.is_file(), f"the entry was not found where its slug-prefixed name puts it: {path.name} is gone")
            self.assertFalse((self.root / "vault" / "files" / f"{uid}.md").exists(),
                             f"a second entry was written at the hard-coded vault/files/{uid}.md beside {path.name}")
        verified = self.on_manifest("verify")
        self.assertEqual((verified.returncode, self.verify_errors(verified)), (0, []),
                         "verify did not find the entries under their slug-prefixed names" + self.tell(verified))

    def test_the_importer_carries_no_founder_or_product_name_and_nothing_above_python_3_9(self) -> None:
        for rel in _STRANGER_SOURCES:
            text = (TOOLS / rel).read_text(encoding="utf-8")
            for pattern in _NOT_IN_A_SHIPPED_IMPORTER:
                hit = pattern.search(text)
                if hit:
                    self.fail(f"{rel} carries a founder or product name or path ({pattern.pattern!r}): {text[max(0, hit.start() - 40):hit.end() + 40]!r}")
            try:
                tree = ast.parse(text, filename=rel, feature_version=(3, 9))
            except SyntaxError as exc:
                self.fail(f"{rel} does not parse as Python 3.9: {exc}")
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "write_text":
                    self.assertNotIn("newline", [k.arg for k in node.keywords],
                                     f"{rel}:{node.lineno}: Path.write_text(newline=) needs Python 3.10; the box ships 3.9")

    def test_every_link_the_importer_writes_is_one_a_customer_can_follow(self) -> None:
        """A customer Studio does not carry Argo's records. The folder mirror used to say `Per arch-spec [5a89297a v0.5](5a89297a.md)`, a link to Argo's
        architecture spec: the customer's indexer then printed a dead-link warning for it on every rebuild (A213 1630, 2774: strip it)."""
        before = tree_bytes(self.root)
        applied = self.on_manifest("apply", "--executive", self.EXECUTIVE)
        self.assertEqual(applied.returncode, 0, "apply did not run in the customer Studio" + self.tell(applied))
        after = tree_bytes(self.root)
        written = {rel: self.root / rel for rel in after if before.get(rel) != after[rel] and rel.endswith(".md")}
        self.assertTrue(written, "apply wrote no markdown record")
        have = {p.stem.rsplit("-", 1)[-1] for p in (self.root / "vault" / "files").glob("*.md")}
        dead = []
        for rel, path in sorted(written.items()):
            text = path.read_text(encoding="utf-8", errors="replace")
            for match in re.finditer(r"\]\((?:[./]*(?:vault/files/)?)([0-9a-f]{8}(?:[0-9a-f]{4})?)\.md\)", text):
                if match.group(1) not in have:
                    dead.append(f"{rel}: links to {match.group(1)}, which this Studio does not hold")
        self.assertEqual([], dead, "the importer wrote a link a customer Studio cannot follow:\n" + "\n".join(dead))
        warnings = [line for line in (self.customers_indexer("--apply", "--skip-rehydrate").stdout.splitlines()) if "dead link to" in line]
        ours = {front_of(p)["uid"] for rel, p in written.items() if p.parent.name == "files"}
        about_us = [line for line in warnings if any(f"found in {uid}" in line for uid in ours)]
        self.assertEqual([], about_us, "the customer's indexer reports dead links in what the importer wrote:\n" + "\n".join(about_us))


_AC13 = f"{MODULE}.WorksInAStrangersStudio"
CONTROLS.update({
    # AC13: an entry located by a hard-coded `vault/files/<uid>.md` join, ahead of the governed_path lookup. In a customer Studio whose entries carry
    # slug-prefixed names the refresh writes a SECOND entry at the bare name.
    "hard-coded-entry-path": dict(
        file=_PAIR,
        old=("    found = governed_path.resolve_governed_path(uid, root, home=ENTRY_HOME)\n"
             "    if found is not None:\n"
             "        return root / Path(found).relative_to(root.resolve())\n"),
        new=("    return root / default_entry_relpath(uid)\n"
             "    found = governed_path.resolve_governed_path(uid, root, home=ENTRY_HOME)\n"
             "    if found is not None:\n"
             "        return root / Path(found).relative_to(root.resolve())\n"),
        tests=[f"{_AC13}.test_entries_under_slug_prefixed_names_are_found_where_they_are"],
        phrases=["a second entry was written at the hard-coded vault/files/"]),
    # AC13: an Argo layout assumed: a source outside `projects/` is refused as missing. The customer's sources sit under clients/.
    "argo-layout-assumed": dict(
        file="lib/import_manifest.py",
        old=("    if not entry.path.exists():\n"
             "        return [Refusal(entry.label, entry.key, f\"{noun}-missing\", f\"{entry.rel} does not exist\")]\n"),
        new=("    if not entry.path.exists():\n"
             "        return [Refusal(entry.label, entry.key, f\"{noun}-missing\", f\"{entry.rel} does not exist\")]\n"
             "    if not entry.rel.startswith(\"projects/\"):\n"
             "        return [Refusal(entry.label, entry.key, f\"{noun}-missing\", f\"{entry.rel} is not under projects/\")]\n"),
        tests=[f"{_AC13}.test_plan_apply_verify_and_refresh_run_end_to_end_from_the_customers_own_tools"],
        phrases=["plan did not run in the customer Studio"]),
    # AC13: a founder's name in the shipped importer.
    "founder-name-in-the-importer": dict(
        file=_PAIR,
        old="ENTRY_HOME = \"vault/files\"\n",
        new="ENTRY_HOME = \"vault/files\"\n# the founder, Mike, keeps his entries here\n",
        tests=[f"{_AC13}.test_the_importer_carries_no_founder_or_product_name_and_nothing_above_python_3_9"],
        phrases=["carries a founder or product name or path"]),
    # AC13: the interpreter floor: Path.write_text(newline=) needs Python 3.10, the box ships 3.9 (never called: the scan reads the source).
    "write-text-newline-keyword": dict(
        file=_PAIR,
        old="ENTRY_HOME = \"vault/files\"\n",
        new="ENTRY_HOME = \"vault/files\"\n\n\ndef _planted_newline_keyword(path):\n    path.write_text(\"x\", newline=\"\\n\")\n\n\n",
        tests=[f"{_AC13}.test_the_importer_carries_no_founder_or_product_name_and_nothing_above_python_3_9"],
        phrases=["Path.write_text(newline=) needs Python 3.10"]),
    # AC13 and A213 2778: the link to the tool's own Studio's spec put back into the pair writer's mirror (the one text every create path writes): a customer cannot follow it, and the bytes measured
    # at the base (as amended) move. Both the AC2 golden test and the stranger's dead-link test turn red.
    "spec-link-in-the-pair-mirror": dict(
        file=_PAIR,
        old="MIRROR_UID_PARAGRAPH = \"folder-mirror UID-duplication sanctioned exception.\"\n",
        new=("MIRROR_UID_PARAGRAPH = (\"Per arch-spec [5a89297a v0.5](5a89297a.md) \\u00a73.5.5 Amendment 1 + \\u00a73.8\\n\"\n"
             "                         \"folder-mirror UID-duplication sanctioned exception.\")\n"),
        tests=[f"{_AC13}.test_every_link_the_importer_writes_is_one_a_customer_can_follow",
               f"{MODULE}.OnePairWriterOnEveryPath.test_the_paths_that_must_not_move_write_the_bytes_measured_at_the_base"],
        phrases=["links to 5a89297a", "the bytes measured at the base moved"]),
    # The paragraph written WITHOUT the phrase tropo-folder.py recognises a mirror by: the writer moved and its reader did not.
    "mirror-phrase-dropped": dict(
        file=_PAIR,
        old="MIRROR_UID_PARAGRAPH = \"folder-mirror UID-duplication sanctioned exception.\"\n",
        new="MIRROR_UID_PARAGRAPH = \"The shared UID is the one exception to unique UIDs.\"\n",
        tests=[f"{MODULE}.OnePairWriterOnEveryPath.test_tropo_folder_still_recognises_every_mirror_by_the_phrase_it_keys_on"],
        phrases=["lacks the phrase tropo-folder.py recognises a mirror by"]),
    # The walker's own renderer (the text reconcile compares a mirror with) is a second place the link can come back: only the generic scan sees it.
    "spec-link-in-the-walker-mirror": dict(
        file=_WALKER,
        old="{import_pair.MIRROR_UID_PARAGRAPH}\n\n{members_section}",
        new="Per arch-spec [5a89297a v0.5](5a89297a.md) §3.5.5 Amendment 1 + §3.8\nfolder-mirror UID-duplication sanctioned exception.\n\n{members_section}",
        tests=[f"{MODULE}.OnePairWriterOnEveryPath.test_no_shipped_mirror_text_names_a_record_it_was_not_given"],
        phrases=["names a record it was not given in its text"]),
})


if __name__ == "__main__":
    if "--pair-run" in sys.argv:
        sys.exit(_pair_run(sys.argv))
    if "--compare" in sys.argv:
        sys.exit(_compare(sys.argv))
    if "--measure-golden" in sys.argv:
        sys.exit(_measure_golden(sys.argv))
    if "--list-controls" in sys.argv:
        for key, spec in CONTROLS.items():
            print(f"{key}: {spec['file']} -> {', '.join(t.rsplit('.', 1)[-1] for t in spec['tests'])}")
        sys.exit(0)
    if "--controls" in sys.argv:
        results = {name: run_control(name) for name in CONTROLS}
        print("SUMMARY " + ", ".join(f"{n}={'CAUGHT' if r else 'NOT CAUGHT'}" for n, r in results.items()))
        sys.exit(1 if results and all(results.values()) else 0)
    if "--control" in sys.argv:
        at = sys.argv.index("--control")
        name = sys.argv[at + 1] if len(sys.argv) > at + 1 else ""
        if name not in CONTROLS:
            print(f"unknown control {name!r}; known: {', '.join(CONTROLS)}")
            sys.exit(2)
        sys.exit(run_control(name))
    unittest.main()
