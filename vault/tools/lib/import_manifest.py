"""An import manifest, parsed whole and validated whole before anything is written.

Importer v2, dev-spec f0150d693472: AC1 (a manifest is validated whole before anything is written) and the plan side of
AC3 (an imported record's owner and scope, and the warning for a scope outside the private names).

THE MANIFEST. YAML, one file, the existing sidecar fields only (the spec's Implementation Contract):
  batch:   run (required: the receipt directory's name), owner, scope, tags
  folders: path, class, description, parent (a uid, or the path of another folder entry), tags, relations
  files:   source (the governed home: the file is imported where it lives), original_path, sha256 (the expected
           plain hash), description, tags, relations, scope, legacy (preserve or replace), destination (accepted only
           when it is the source itself)
  a relation: rel, to (a uid in the current or archive index, or the path of an entry of the same manifest), note
Anything else is an unknown field and is refused. A Studio-declared folder field is AC10's (a later phase).

THE PARSER. A real YAML parser: PyYAML's SafeLoader, the parser this repo already depends on (requirements.txt,
PyYAML>=6.0; the validator and the indexer read YAML with it), never the walker's reduced reader (the spec's parser
rule). One difference, on purpose: a mapping that repeats a key is refused, where SafeLoader keeps the last value
silently, so a reviewer who read one value cannot be overruled by another the tool would use.

WHOLE, THEN ANSWER. validate() runs every check over the whole manifest and returns every refusal at once, each
naming its entry and its key; it writes nothing. A caller prints nothing but refusals unless there are none.

ONE LIST TO EXTEND. DOCUMENT_CHECKS run once over the manifest, ENTRY_CHECKS once per entry; each takes the context
(and the entry) and returns the refusals it finds. A later phase (the Studio's folder vocabulary, the contact scan, the
legacy-identity classification) appends one function to one list and changes nothing else.

REUSED, NOT REWRITTEN (the spec's Pre-flight). The walker's anchor_source_path, parse_tropoignore, matches_ignore and
_plain_sha256 (compute_hash's own fallback, whose SystemExit is how the walker says a file cannot be read);
tropo-folder.py's _preflight_index_authority; the validator's VALID_EXTRACTION_SCOPE_VALUES; lib/private_scope's
private names; lib/governed_path's uid shape; lib/index_surfaces' strict reader. The caller passes the walker, the
folder-mount tool and the scope set in (the batch tool loads them as tropo-folder loads the walker). The walker keeps
its ingest filename filter inline, so _ingest_skips_filename writes those five tests out; the suite holds the two
equal against the walker's real ingest.

THE RUN'S OWN RECORDS (phase 3). A run's receipt (`.tropo-studio/import-runs/<run>/`, written by lib/import_apply.py)
is read here, because plan and apply must agree on what a source that already carries a sidecar is. A source whose
sidecar uid (a folder whose marker uid) equals the uid the receipt records for that path is the run's own record
(Talos T110's rule, 2026-10-07); anything else keeps the interim AC14 refusal. A receipt line that cannot be read is
refused, naming it. resolve_actions then gives each entry its action, as plan prints it and apply does it: `create`
(no identity yet), `unchanged` (its normalized metadata is the approved one: the latest amendment's, else its
entries.jsonl line's) or `refresh` (it changed: an amendment, AC7), and marks an own record whose entries.jsonl line
is missing (a failure after its pair was committed) as unrecorded, for apply to finish.

NORMALIZED METADATA (AC7: stored by value, with the defaults resolved): owner and scope as AC3 resolves them; the
description (a file's, else its Office description as the walker reads it, else empty; a folder's, else the walker's
folder text); the batch's tags then the entry's, without repeats; each relation with its target resolved to a uid;
the parent's uid (a folder's explicit parent, else its nearest governed ancestor among the manifest's folders and the
markers on disk; a file's own folder); a file's original_path and expected sha256; a folder's class.

THE RE-BASELINE (phase 4). rebaselines.jsonl is read here too: a source's accepted plain sha256 is its latest
re-baseline's, else its entries.jsonl line's (the value baseline.json holds); `records_holding` finds the run whose
receipt records a uid, for `refresh --uid`.

A SOURCE THAT ALREADY CARRIES AN IDENTITY (phase 6, AC14). `settle` classifies the holder of each entry (a source's
sidecar, a folder's marker) and the marker of each file's own folder the manifest names no entry for, read with a real
YAML parser against the current-and-archive index: the run's own record (the receipt records its uid; it comes first,
so the run's own records are never reclassified), `current` (registered here, the registered record's type is
external-artifact for a source and project for a folder, it is registered to this path, and the holder's parent is the
record's), `foreign` (a readable holder whose uid is registered nowhere here), `inconsistent` (registered, but any of
those three disagrees) or `unusable` (unparseable, no uid, or a source_path that does not resolve to this source). An
inconsistent or unusable holder, a collision (a live record of this Studio registers the path under another uid; an
archived row does not), a current record that is only archived, preserve on a foreign identity, a retained path that
already holds other bytes, and the replace of a folder marker (Talos T110's 6b interim: its retained home is not
ruled) are refused before any write. `legacy: preserve` (a current identity's default) keeps the uid and the
holder's own values, overlaid only by what the manifest sets explicitly (`preserved`; Talos T110's ruling 3: the
executive as owner, the batch's default scope and tags and the description fallback are defaults and never overwrite).
`legacy: replace` (a foreign identity's default) is done by lib/import_apply.py: its receipt line in legacy.jsonl, the
holder's bytes retained under lib/legacy_home's one name, then a fresh uid. Replace on a current identity is refused
there without --confirm-replace-current, naming the inbound references counted here.

NOT THIS PHASE. The folder vocabulary (AC10: a Studio that declares one is refused until it is checked), the contact
scan (AC11), and an ancestor's marker used as an implicit parent (AC9's parenting rule).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import namedtuple
from pathlib import Path, PurePosixPath

import yaml

from lib import folder_ancestry
from lib import governed_path
from lib import import_owner
from lib import import_pair
from lib import index_surfaces
from lib import legacy_home
from lib import personal_contact
from lib import private_scope

TOP_KEYS = ("batch", "folders", "files")
BATCH_KEYS = ("run", "owner", "scope", "tags")
FOLDER_KEYS = ("path", "class", "description", "parent", "tags", "relations")
FILE_KEYS = ("source", "original_path", "sha256", "description", "tags", "relations", "scope", "legacy",
             "destination")
RELATION_KEYS = ("rel", "to", "note")
LEGACY_DISPOSITIONS = ("preserve", "replace")

#: The scope a record is imported with when nothing declares one (AC3): private, the Studio-neutral spelling.
DEFAULT_SCOPE = "private"
PRIVATE_SCOPES = private_scope.PRIVATE_EXTRACTION_SCOPES

#: Where a Studio declares its own folder fields (AC10; Studio-owned, shipped empty and commented).
VOCABULARY_RELPATH = ".tropo-studio/import-vocabulary.yaml"

#: The tools that may never be an imported record's owner (AC3: never `import-walker-<version>`).
BATCH_TOOL_NAME = "tropo-import-batch"

#: A run's receipts (AC7), one directory per run id; written by lib/import_apply.py, read here.
RECEIPTS_RELPATH = ".tropo-studio/import-runs"
ENTRIES_NAME = "entries.jsonl"
BASELINE_NAME = "baseline.json"
ATTEMPTS_NAME = "attempts.jsonl"
AMENDMENTS_NAME = "amendments.jsonl"
REBASELINES_NAME = "rebaselines.jsonl"
#: One line per legacy sidecar a run preserves or replaces, durable before anything is retained or written over
#: (AC14; Talos T110's ruling 1).
LEGACY_NAME = "legacy.jsonl"
#: One write-ahead line per record a run is about to commit (its path, uid and holder), durable before the pair or
#: the folder record is placed, so a run stopped before the record's index row still knows it as its own (phase 7,
#: Talos T110's ruling 2 on 6b).
INTENTS_NAME = "intents.jsonl"

#: AC14's classes of an identity a holder already carries, and the run's own record (which is not reclassified).
CURRENT, FOREIGN, INCONSISTENT, UNUSABLE, OWN = "current", "foreign", "inconsistent", "unusable", "own"
#: The type the registered record of each kind carries in the index (Talos T110's ruling 4).
REGISTERED_TYPE = {"file": "external-artifact", "folder": "project"}
#: The disposition a class takes when the manifest names none (AC14).
DEFAULT_DISPOSITION = {CURRENT: "preserve", FOREIGN: "replace"}

#: The description a folder is written with when its entry gives none: the walker's own folder text.
FOLDER_DEFAULT_DESCRIPTION = "Imported folder governed by Tropo."

#: A run id names the receipt directory, so it is one plain path segment.
_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_SHA256 = re.compile(r"[0-9a-fA-F]{64}")
_SURFACE = re.compile(r"vault/00-[a-z-]*index\.jsonl")

Refusal = namedtuple("Refusal", ("entry", "key", "cause", "detail"))
PlanWarning = namedtuple("PlanWarning", ("entry", "key", "scope", "detail"))
Loaded = namedtuple("Loaded", ("data", "refusals", "sha256"))
Report = namedtuple("Report", ("context", "entries", "refusals", "warnings"))


def _one_line(text) -> str:
    return " ".join(str(text).split())


# --------------------------------------------------------------------------- #
# Parsing                                                                       #
# --------------------------------------------------------------------------- #

class DuplicateKey(yaml.YAMLError):
    def __init__(self, key, line: int, first: int) -> None:
        super().__init__(f"duplicate key {key!r} at line {line} (first at line {first})")
        self.key, self.line, self.first = key, line, first


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader, except that a mapping repeating a key is refused instead of keeping the last value."""


def _unique_mapping(loader, node, deep=False):
    loader.flatten_mapping(node)
    seen = {}
    for key_node, _value in node.value:
        key = loader.construct_object(key_node, deep=True)
        try:
            first = seen.get(key)
        except TypeError:
            continue  # an unhashable key: SafeLoader's own constructor refuses it below
        if first is not None:
            raise DuplicateKey(key, key_node.start_mark.line + 1, first)
        seen[key] = key_node.start_mark.line + 1
    return loader.construct_mapping(node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def load(manifest_path) -> Loaded:
    """The manifest parsed whole, or the refusal that says why it could not be."""
    path = Path(manifest_path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return Loaded(None, [Refusal("manifest", "-", "manifest-unreadable",
                                     f"{path} cannot be read ({exc.strerror or exc})")], None)
    digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return Loaded(None, [Refusal("manifest", "-", "manifest-unreadable", f"{path} is not UTF-8 text ({exc})")],
                      digest)
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506 -- a SafeLoader subclass
    except DuplicateKey as exc:
        return Loaded(None, [Refusal("manifest", str(exc.key), "duplicate-key",
                                     f"line {exc.line} repeats the key {exc.key!r} first given at line {exc.first}; "
                                     "a reviewer read one value and the tool would use the other")], digest)
    except yaml.YAMLError as exc:
        return Loaded(None, [Refusal("manifest", "-", "manifest-unparseable", _one_line(exc))], digest)
    if not isinstance(data, dict):
        return Loaded(None, [Refusal("manifest", "-", "manifest-not-a-mapping",
                                     f"the manifest is a {type(data).__name__}, not a mapping of batch, folders and "
                                     "files")], digest)
    return Loaded(data, [], digest)


# --------------------------------------------------------------------------- #
# The context and its entries                                                   #
# --------------------------------------------------------------------------- #

class Context:
    """One manifest in one Studio: its entries, the index's uids, and what the document checks resolved."""

    def __init__(self, studio_root, manifest_path, loaded: Loaded, *, walker, folder, allowed_scopes,
                 executive) -> None:
        self.studio_root = Path(studio_root).resolve()
        self.manifest_path = Path(manifest_path)
        self.manifest_sha256 = loaded.sha256
        self.data = loaded.data
        self.walker = walker
        self.folder = folder
        self.allowed_scopes = frozenset(allowed_scopes)
        self.executive = executive
        batch = self.data.get("batch")
        self.batch = batch if isinstance(batch, dict) else {}
        run = self.batch.get("run")
        self.run = run if isinstance(run, str) else None
        self.owner = None
        self.owner_from = None
        self.default_scope = DEFAULT_SCOPE
        self.default_scope_from = "default"
        self.patterns = walker.parse_tropoignore(self.studio_root)
        self.entries = []
        #: (kind, canonical path) -> the first entry naming it
        self.first_by_path = {}
        self.index_uids = set()
        #: uid -> (its row, the surface it is on): the current surface's row, else the archive's (AC14)
        self.index_rows = {}
        #: the rows of the current surface that are not archived: the live registrations (AC14)
        self.live_rows = []
        #: a studio-relative source path -> the uids of the live records registered to it (AC14's collision)
        self.live_sources = {}
        #: a folder marker's studio-relative path -> the uids of the live folder records registered to it
        self.live_markers = {}
        #: a folder's studio-relative path -> the Legacy of its marker, for a file's own folder no entry names
        self.folder_legacy = {}
        #: AC10: the Studio's declared folder fields, name -> {"required": bool, "values": list or None}
        self.vocabulary = {}
        #: AC10: the folders apply would create already refused for a required field (one refusal per folder)
        self.unfielded_folders = set()
        #: ruling 3 on phase 7: the folders apply would create whose ancestor marker was already classified
        self.climbed_folders = set()
        #: AC11: the WARN-grade findings of the contact scan (a bare digit run, an address shape), for plan to print
        self.contact_warnings = []
        #: the run's receipt as it stands (check_receipt), or None when the run id is not one
        self.receipt = None


class Entry:
    """One folder or file entry: where it points, and the owner and scope it resolves to."""

    def __init__(self, context: Context, kind: str, position: int, raw: dict) -> None:
        self.kind = kind
        self.position = position
        self.raw = raw
        self.key = "source" if kind == "file" else "path"
        written = raw.get(self.key)
        self.written = written if isinstance(written, str) and written else None
        self.label = f"{kind}s[{position}] ({written})" if self.written else f"{kind}s[{position}]"
        self.path = None       # the canonical absolute path (symlinks resolved)
        self.rel = None        # the path as the walker anchors it: relative to the Studio root
        self.outside = False
        if self.written:
            candidate = Path(self.written)
            if not candidate.is_absolute():
                candidate = context.studio_root / candidate
            self.path = candidate.resolve()
            try:
                self.rel = Path(context.walker.anchor_source_path(context.studio_root, self.path)).as_posix()
            except SystemExit:
                self.outside = True
        self.action = "create"
        self.owner = self.owner_from = self.scope = self.scope_from = None
        self.plain_sha256 = None
        self._hashed = False
        # Set by resolve_actions: the identity on disk, the normalized metadata and its digest, and whether the
        # action is an amendment (AC7) or finishes an own record whose receipt line is missing.
        self.disk_uid = None
        self.metadata = None
        self.digest = None
        self.amendment = False
        self.unrecorded = False
        # Set by settle (AC14): the identity its holder already carries (a Legacy, or None), the refusals it raised
        # (None until settled), whether its metadata is a preserve's overlay, whether this run adopts a current record
        # it does not hold yet or replaces a legacy identity, and the fields a preserve changes.
        self.legacy = None
        self.settled = None
        self.preserve = False
        self.adopting = False
        self.replacing = False
        self.changed = []


def _build_entries(context: Context, refusals: list) -> list:
    entries = []
    for section, kind in (("folders", "folder"), ("files", "file")):
        items = context.data.get(section)
        if items is None:
            continue
        if not isinstance(items, list):
            refusals.append(Refusal("manifest", section, "malformed",
                                    f"{section} is a {type(items).__name__}, not a list of entries"))
            continue
        for position, raw in enumerate(items):
            if not isinstance(raw, dict):
                refusals.append(Refusal(f"{section}[{position}]", "-", "malformed",
                                        f"an entry is a mapping of fields, not a {type(raw).__name__}"))
                continue
            entry = Entry(context, kind, position, raw)
            if entry.path is not None:
                context.first_by_path.setdefault((kind, entry.path), entry)
            entries.append(entry)
    return entries


class Receipt:
    """One run's receipt as it stands on disk, read only (AC7; written by lib/import_apply.py).

    entries.jsonl holds a line per entry the run finished (option C, Metis G151); amendments.jsonl the accepted edits
    under the same run id; attempts.jsonl a line per apply that changed something or failed, whose entries name the
    uid each entry was given, committed or only planned. A path's recorded uid is its entries.jsonl line's, else the
    latest attempt's, else its legacy.jsonl line's new uid (AC14), else its latest write-ahead intent line's (phase 7:
    a run killed between a commit and its index row or receipt line). Its approved metadata is its latest
    amendment's, else its entries.jsonl line's."""

    def __init__(self, studio_root, run: str) -> None:
        self.run = run
        self.directory = Path(studio_root) / RECEIPTS_RELPATH / run
        self.problems = []
        self.entries = self._jsonl(ENTRIES_NAME)
        self.attempts = self._jsonl(ATTEMPTS_NAME)
        self.amendments = self._jsonl(AMENDMENTS_NAME)
        self.rebaselines = self._jsonl(REBASELINES_NAME)
        #: AC14: read whole, as the other receipt files are (a line that cannot be read refuses receipt-unreadable)
        self.legacy = self._jsonl(LEGACY_NAME)
        #: path -> the latest legacy.jsonl line of that path: how a run recognises a legacy identity it replaced
        self.legacy_lines = {}
        for line in self.legacy:
            self.legacy_lines[line.get("path")] = line
        #: phase 7: the write-ahead intent lines, read whole the same way; path -> the latest intent line of that path
        self.intents = self._jsonl(INTENTS_NAME)
        self.intended = {}
        for line in self.intents:
            self.intended[line.get("path")] = line
        self.baseline_exists = (self.directory / BASELINE_NAME).is_file()
        #: path -> the latest re-baseline line of that source (AC7: its new plain sha256 is the accepted value)
        self.rebaselined = {}
        for line in self.rebaselines:
            self.rebaselined[line.get("path")] = line
        self.finished = {}
        for line in self.entries:
            self.finished.setdefault(line.get("path"), line)
        self.amended = {}
        for line in self.amendments:
            for item in line.get("entries") or []:
                if isinstance(item, dict):
                    self.amended[item.get("path")] = item
        self.attempted = {}
        self.folders_created = {}
        for line in self.attempts:
            if line.get("command") == "refresh":
                continue  # a refresh's attempt names finished records only; recognition reads apply's attempts
            for item in line.get("entries") or []:
                if isinstance(item, dict) and item.get("uid"):
                    self.attempted[item.get("path")] = item
            for item in line.get("folders_created") or []:
                if isinstance(item, dict) and item.get("uid"):
                    self.folders_created[item.get("path")] = str(item["uid"])

    def _jsonl(self, name: str) -> list:
        path = self.directory / name
        if not path.is_file():
            return []
        rows = []
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            self.problems.append(f"{name} cannot be read ({exc})")
            return []
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as exc:
                self.problems.append(f"{name} line {number} is not a JSON line ({exc}); a receipt is read whole or "
                                     "not at all, so nothing is recognised from it until it is mended by hand")
                continue
            if not isinstance(row, dict):
                self.problems.append(f"{name} line {number} is not a JSON object")
                continue
            rows.append(row)
        return rows

    def recorded_uid(self, path: str):
        for source in (self.finished, self.attempted):
            item = source.get(path)
            if item and item.get("uid"):
                return str(item["uid"])
        if path not in self.legacy_lines:
            return self.intent_uid(path)
        return self.legacy_uid(path)

    def intent_uid(self, path: str):
        """The uid this run's write-ahead intent line gave a path (phase 7): a record committed and then stopped
        before its index row (or its receipt line) is still the run's own, recognised from the line and its holder's
        uid, never classified foreign and replaced."""
        line = self.intended.get(path)
        return str(line["uid"]) if line and line.get("uid") else None

    def legacy_uid(self, path: str):
        """The uid the run gave a path whose legacy identity it preserved or replaced (its legacy.jsonl line's new
        uid): a run stopped after that line, or after its new pair, finishes the same record on resume (AC14)."""
        line = self.legacy_lines.get(path)
        return str(line["new_uid"]) if line and line.get("new_uid") else None

    def legacy_of(self, path: str):
        """The legacy record of a path: its approved line's (entries.jsonl or an amendment), else its legacy.jsonl
        line; None when the run met no legacy identity there."""
        approved = self.approved(path)
        if approved and approved.get("legacy"):
            return approved["legacy"]
        return self.legacy_lines.get(path)

    def approved(self, path: str):
        """The entry's approved record: its latest amendment, else its entries.jsonl line; None when unfinished."""
        return self.amended.get(path) or self.finished.get(path)

    def accepted_plain_sha256(self, path: str):
        """AC7: the accepted plain sha256 of a source, its latest re-baseline's, else its entries.jsonl line's (the
        value baseline.json holds); None when the run has not finished it."""
        line = self.rebaselined.get(path)
        if line is not None:
            return line.get("new_plain_sha256")
        finished = self.finished.get(path)
        return finished.get("plain_sha256") if finished is not None else None

    def next_attempt(self) -> int:
        numbers = [row.get("attempt") for row in self.attempts + self.entries + self.amendments + self.rebaselines
                   + self.legacy + self.intents if isinstance(row.get("attempt"), int)]
        return max(numbers, default=0) + 1


def records_holding(studio_root, uid: str) -> list:
    """(run, entries.jsonl line) for every run whose receipt records `uid` as one of its finished entries."""
    found = []
    runs = Path(studio_root) / RECEIPTS_RELPATH
    if not runs.is_dir():
        return found
    for directory in sorted(runs.iterdir()):
        if not (directory.is_dir() and _RUN.fullmatch(directory.name)):
            continue
        for line in Receipt(studio_root, directory.name).entries:
            if str(line.get("uid")) == uid:
                found.append((directory.name, line))
    return found


def _read_index(context: Context) -> None:
    """The uids and rows of both index surfaces, and the live registrations of each path, read strictly.

    A surface that is absent or empty holds nothing yet. One that cannot be read strictly is refused by
    check_index_authority (tropo-folder's own preflight), so it holds nothing here."""
    vault = context.studio_root / "vault"
    for name in (index_surfaces.CURRENT_INDEX_NAME, index_surfaces.ARCHIVE_INDEX_NAME):
        surface = vault / name
        try:
            if not surface.is_file() or not surface.read_bytes().strip():
                continue
            rows = index_surfaces.read_jsonl_strict(surface)
        except Exception:  # noqa: BLE001 -- check_index_authority names it
            continue
        for row in rows:
            uid = row.get("uid")
            if not uid:
                continue
            context.index_uids.add(str(uid))
            context.index_rows.setdefault(str(uid), (row, name))
            if name == index_surfaces.CURRENT_INDEX_NAME and not _archived(row):
                _register_live(context, row, str(uid))


def _archived(row: dict) -> bool:
    """The indexer's archive predicate: a row archived, or superseded, is not a live registration of its path."""
    return row.get("state") == "archived" or row.get("status") == "superseded"


def _register_live(context: Context, row: dict, uid: str) -> None:
    context.live_rows.append(row)
    for key, home in (("source_path", context.live_sources), ("folder_marker_path", context.live_markers)):
        value = row.get(key)
        if isinstance(value, str) and value:
            home.setdefault(value, set()).add(uid)


def _resolve(context: Context) -> None:
    for entry in context.entries:
        entry.owner, entry.owner_from = context.owner, context.owner_from
        scope = entry.raw.get("scope") if entry.kind == "file" else None
        if isinstance(scope, str) and scope:
            entry.scope, entry.scope_from = scope, "entry"
        else:
            entry.scope, entry.scope_from = context.default_scope, context.default_scope_from


# --------------------------------------------------------------------------- #
# Helpers the checks share                                                      #
# --------------------------------------------------------------------------- #

def _ingest_skips_filename(name: str) -> bool:
    """The walker's ingest filename filter, written out (the walker keeps it inline in cmd_ingest and again in
    _detect_deltas_in_ungoverned_folders): hidden, an Office lock or an editor backup, a temporary file, a sidecar.
    test_the_ignore_rules_are_the_walkers_own holds this equal to the walker's real ingest."""
    return (name.startswith(".") or name.startswith("~$") or name.startswith("~")
            or name.endswith(".tmp") or name.endswith(".tropo.md"))


def _ignored(context: Context, entry: Entry):
    """Why the walker's ingest would never import this path, or None."""
    parts = PurePosixPath(entry.rel).parts
    folders = parts if entry.kind == "folder" else parts[:-1]
    for part in folders:
        if part.startswith(".") or context.walker.matches_ignore(part, True, context.patterns):
            return (f"it is under {part}/, a folder the walker's ingest never enters (hidden, a kernel folder or "
                    ".tropoignore)")
    if entry.kind == "file":
        name = parts[-1]
        if _ingest_skips_filename(name):
            return f"{name} is a hidden, lock, temporary or sidecar file name the walker's ingest skips"
        if context.walker.matches_ignore(name, False, context.patterns):
            return f"{name} matches .tropoignore or a kernel never-ingest name"
    return None


def plain_sha256(context: Context, entry: Entry):
    """The source's plain sha256 by the walker's reader, or None when it is not a readable file."""
    if not entry._hashed:
        entry._hashed = True
        if entry.path is not None and entry.path.is_file():
            try:
                entry.plain_sha256 = context.walker._plain_sha256(entry.path)
            except SystemExit:
                entry.plain_sha256 = None
    return entry.plain_sha256


def _target(context: Context, text: str):
    """What a relation's `to` or a folder's `parent` names: ('uid', uid), ('folder', entry), ('file', entry), or None."""
    if text in context.index_uids:
        return ("uid", text)
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = context.studio_root / candidate
    candidate = candidate.resolve()
    for kind in ("folder", "file"):
        entry = context.first_by_path.get((kind, candidate))
        if entry is not None:
            return (kind, entry)
    return None


def _in_a_parent_cycle(context: Context, entry: Entry) -> bool:
    seen = set()
    current = entry
    while True:
        parent = current.raw.get("parent")
        if not (isinstance(parent, str) and parent):
            return False
        found = _target(context, parent)
        if found is None or found[0] != "folder":
            return False
        current = found[1]
        if current is entry:
            return True
        if id(current) in seen:
            return False
        seen.add(id(current))


def _is_a_tool(context: Context, value: str) -> bool:
    """A tool's name, with or without a version: lib/import_owner's list (the walker and this tool), the one."""
    return import_owner.is_tool(value)


def _owner_shape(value: str) -> bool:
    """A slug or a uid of at most thirty characters: lib/import_owner's rule, the one."""
    return import_owner.shape_ok(value)


# --------------------------------------------------------------------------- #
# Document checks                                                               #
# --------------------------------------------------------------------------- #

def check_manifest_shape(context: Context) -> list:
    """The top level and the batch: known keys only, a run id, tags, and at least one entry."""
    found = []
    data = context.data
    for key in data:
        if key not in TOP_KEYS:
            found.append(Refusal("manifest", str(key), "unknown-field",
                                 f"the manifest's sections are {', '.join(TOP_KEYS)}"))
    if "batch" not in data:
        found.append(Refusal("manifest", "batch", "missing-field", "a manifest needs a batch with at least its run id"))
    elif not isinstance(data["batch"], dict):
        found.append(Refusal("manifest", "batch", "malformed", "batch is a mapping of run, owner, scope and tags"))
    else:
        for key in data["batch"]:
            if key not in BATCH_KEYS:
                found.append(Refusal("batch", str(key), "unknown-field",
                                     f"the batch's fields are {', '.join(BATCH_KEYS)}"))
        run = data["batch"].get("run")
        if run is None:
            found.append(Refusal("batch", "run", "missing-field", "the run id is required: it names the run's receipts"))
        elif not (isinstance(run, str) and _RUN.fullmatch(run)):
            found.append(Refusal("batch", "run", "malformed",
                                 f"{run!r} is not a run id: one path segment of letters, digits, dot, dash or "
                                 "underscore, starting with a letter or digit"))
        tags = data["batch"].get("tags")
        if tags is not None and not (isinstance(tags, list) and all(isinstance(t, str) and t for t in tags)):
            found.append(Refusal("batch", "tags", "malformed", "tags is a list of words"))
    if not data.get("folders") and not data.get("files"):
        found.append(Refusal("manifest", "files", "empty-manifest", "the manifest names no folder and no file"))
    return found


def check_batch_scope(context: Context) -> list:
    """The batch's default scope: one of the allowed values; it is every entry's scope unless the entry declares one."""
    if "scope" not in context.batch:
        return []
    scope = context.batch["scope"]
    if not (isinstance(scope, str) and scope):
        return [Refusal("batch", "scope", "malformed", "scope is a word (quote it if YAML reads it as something else)")]
    if scope not in context.allowed_scopes:
        return [Refusal("batch", "scope", "scope-not-allowed",
                        f"{scope!r} is not an extraction scope; allowed: {', '.join(sorted(context.allowed_scopes))}")]
    context.default_scope, context.default_scope_from = scope, "batch"
    return []


def check_owner(context: Context) -> list:
    """AC3: the manifest's owner, else the executive that runs the import, else the Studio's sole active human principal (lib/import_owner, L4: the ONE
    resolver); never a tool."""
    if "owner" in context.batch:
        value = context.batch["owner"]
        if not (isinstance(value, str) and value):
            return [Refusal("batch", "owner", "malformed", "owner is a slug or a uid")]
        if _is_a_tool(context, value):
            return [Refusal("batch", "owner", "owner-is-the-tool",
                            f"{value!r} names a tool; an imported record's owner is the principal or the executive "
                            "that runs the import, never a tool and its version")]
        if not _owner_shape(value):
            return [Refusal("batch", "owner", "malformed",
                            f"{value!r} is not a slug (lowercase letters, digits, dashes, at most 30) or a uid")]
        context.owner, context.owner_from = value, "manifest"
        return []
    if context.executive is not None:
        value = context.executive
        if _is_a_tool(context, value):
            return [Refusal("command", "--executive", "owner-is-the-tool",
                            f"{value!r} names a tool, not the executive running the import")]
        if not _owner_shape(value):
            return [Refusal("command", "--executive", "malformed",
                            f"{value!r} is not a slug (lowercase letters, digits, dashes, at most 30) or a uid")]
        context.owner, context.owner_from = value, "--executive"
        return []
    try:
        value, _source = import_owner.resolve_owner(context.studio_root)
    except import_owner.OwnerUnresolved as exc:
        return [Refusal("batch", "owner", "owner-unresolved", str(exc))]       # L4's message names the cure: batch.owner, or --executive
    context.owner, context.owner_from = value, "principal"
    return []


def check_index_authority(context: Context) -> list:
    """tropo-folder.py's _preflight_index_authority, reused: an import ends in an index write, so a surface that
    cannot be read now refuses before anything is written."""
    try:
        context.folder._preflight_index_authority(context.studio_root, f"manifest run {context.run!r}")
    except Exception as exc:  # noqa: BLE001 -- every unreadable surface refuses
        match = _SURFACE.search(str(exc))
        return [Refusal("index", match.group(0) if match else "vault", "index-unreadable", _one_line(exc))]
    return []


#: A declared folder field's name: a plain YAML key, written into the marker as it is.
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_-]{0,39}")
#: Names a Studio cannot declare: the manifest's own folder fields and every key a folder marker or mirror carries.
RESERVED_FIELD_NAMES = frozenset(FOLDER_KEYS + (
    "uid", "type", "status", "title", "owner", "state", "lifecycle", "source_folder_name", "original_path",
    "governance", "member_of", "relationships", "created", "created_by", "modified", "modified_by", "schema_version",
    "mirror_of", "folder_marker_path", "availability", "projection_authority", "extraction_scope", "stage",
    "file_ext", "mount_uid", "mount_relpath", "content_class", "superseded_by", "source", "legacy", "scope", "fields"))


def load_vocabulary(studio_root):
    """AC10: the Studio's declared folder fields, read from `.tropo-studio/import-vocabulary.yaml` with the manifest's
    own parser (a repeated key refused), as (fields, problems). No file, an empty one or one of comments only declares
    nothing. The shape: `fields:` maps a field name to `{required: true|false, values: [allowed, ...]}`, both optional.
    Each problem is (key, cause, detail); a vocabulary with any problem declares nothing (it is refused)."""
    path = Path(studio_root) / VOCABULARY_RELPATH
    if not path.is_file():
        return {}, []
    try:
        data = yaml.load(path.read_bytes().decode("utf-8"), Loader=_UniqueKeyLoader)  # noqa: S506 -- SafeLoader
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return {}, [(VOCABULARY_RELPATH, "vocabulary-unreadable", f"{VOCABULARY_RELPATH} cannot be read: "
                                                                  f"{_one_line(exc)}")]
    if data is None:
        return {}, []
    problems = []

    def bad(key, detail):
        problems.append((f"{VOCABULARY_RELPATH} {key}", "vocabulary-malformed", detail))

    if not isinstance(data, dict) or set(data) - {"fields"}:
        bad("-", "a vocabulary is a mapping with one key, `fields`, mapping each folder field to its rule")
        return {}, problems
    fields = data.get("fields") or {}
    if not isinstance(fields, dict):
        bad("fields", "`fields` maps each field name to {required: true|false, values: [...]}")
        return {}, problems
    declared = {}
    for name, rule in fields.items():
        rule = {} if rule is None else rule
        if not (isinstance(name, str) and _FIELD_NAME.fullmatch(name)) or name in RESERVED_FIELD_NAMES:
            bad(f"fields.{name}", f"{name!r} is not a field a Studio can declare: lowercase letters, digits, dash or "
                                  "underscore, and not a key the manifest or a folder marker already uses")
            continue
        if not isinstance(rule, dict) or set(rule) - {"required", "values"}:
            bad(f"fields.{name}", "a field's rule is {required: true|false, values: [...]}, both optional")
            continue
        required = rule.get("required", False)
        values = rule.get("values")
        if not isinstance(required, bool):
            bad(f"fields.{name}.required", f"required is true or false, not {required!r}")
            continue
        if values is not None and not (isinstance(values, list) and values and all(_is_text(v) for v in values)):
            bad(f"fields.{name}.values", "values is a non-empty list of allowed words (omit it to allow any text)")
            continue
        declared[name] = {"required": required, "values": list(values) if values is not None else None}
    return ({} if problems else declared), problems


def check_vocabulary(context: Context) -> list:
    """AC10: the Studio's own folder vocabulary, read once for the whole manifest; a vocabulary that cannot be used is
    refused naming it, never ignored (a Studio's required fields must not pass unchecked)."""
    context.vocabulary, problems = load_vocabulary(context.studio_root)
    return [Refusal("vocabulary", key, cause, detail) for key, cause, detail in problems]


# --------------------------------------------------------------------------- #
# Entry checks                                                                  #
# --------------------------------------------------------------------------- #

def _is_text(value) -> bool:
    return isinstance(value, str) and bool(value)


def check_entry_fields(context: Context, entry: Entry) -> list:
    """Known fields only, each of the shape the manifest defines."""
    found = []
    allowed = FILE_KEYS if entry.kind == "file" else FOLDER_KEYS
    if entry.kind == "folder":
        allowed = allowed + tuple(context.vocabulary)  # AC10: the fields the Studio declares, and no others
    raw = entry.raw
    for key in raw:
        if key not in allowed:
            found.append(Refusal(entry.label, str(key), "unknown-field",
                                 f"a {entry.kind} entry's fields are {', '.join(allowed)}"))
    if entry.key not in raw:
        found.append(Refusal(entry.label, entry.key, "missing-field", f"a {entry.kind} entry names its {entry.key}"))
    elif not _is_text(raw[entry.key]):
        found.append(Refusal(entry.label, entry.key, "malformed", f"{entry.key} is a path"))
    for key in ("description", "class", "parent", "original_path", "scope", "destination"):
        if key in raw and key in allowed and not _is_text(raw[key]):
            found.append(Refusal(entry.label, key, "malformed",
                                 f"{key} is text (quote it if YAML reads it as a number, a date or a list)"))
    if "sha256" in raw and not (isinstance(raw["sha256"], str) and _SHA256.fullmatch(raw["sha256"])):
        found.append(Refusal(entry.label, "sha256", "malformed", "sha256 is 64 hexadecimal digits"))
    if "legacy" in raw and raw["legacy"] not in LEGACY_DISPOSITIONS:
        found.append(Refusal(entry.label, "legacy", "malformed",
                             f"legacy is one of {', '.join(LEGACY_DISPOSITIONS)}"))
    if "tags" in raw and not (isinstance(raw["tags"], list) and all(_is_text(t) for t in raw["tags"])):
        found.append(Refusal(entry.label, "tags", "malformed", "tags is a list of words"))
    if "relations" in raw:
        relations = raw["relations"]
        if not isinstance(relations, list):
            found.append(Refusal(entry.label, "relations", "malformed", "relations is a list of {rel, to}"))
        else:
            for index, relation in enumerate(relations):
                where = f"relations[{index}]"
                if not isinstance(relation, dict):
                    found.append(Refusal(entry.label, where, "malformed", "a relation is a mapping of rel, to, note"))
                    continue
                for key in relation:
                    if key not in RELATION_KEYS:
                        found.append(Refusal(entry.label, f"{where}.{key}", "unknown-field",
                                             f"a relation's fields are {', '.join(RELATION_KEYS)}"))
                for key in ("rel", "to"):
                    if key not in relation:
                        found.append(Refusal(entry.label, f"{where}.{key}", "missing-field",
                                             "a relation names its type (rel) and its target (to)"))
                    elif not _is_text(relation[key]):
                        found.append(Refusal(entry.label, f"{where}.{key}", "malformed", f"{key} is text"))
                if "note" in relation and not _is_text(relation["note"]):
                    found.append(Refusal(entry.label, f"{where}.note", "malformed", "note is text"))
    return found


def check_location(context: Context, entry: Entry) -> list:
    """The path is inside the Studio, exists, is the right kind, is one the walker would import, and can be read."""
    if entry.written is None:
        return []  # refused by check_entry_fields
    noun = "source" if entry.kind == "file" else "folder"
    if entry.outside:
        return [Refusal(entry.label, entry.key, f"{noun}-outside-studio",
                        f"{entry.written} resolves to {entry.path}, outside the Studio {context.studio_root}; a "
                        "manifest imports files where they live, inside the Studio")]
    if entry.kind == "folder" and entry.path == context.studio_root:
        return [Refusal(entry.label, entry.key, "folder-is-the-studio-root",
                        "the Studio root is not a folder-project; a root-level file belongs to the Tropo Work hub")]
    if not entry.path.exists():
        return [Refusal(entry.label, entry.key, f"{noun}-missing", f"{entry.rel} does not exist")]
    if entry.kind == "file" and not entry.path.is_file():
        return [Refusal(entry.label, entry.key, "source-not-a-file", f"{entry.rel} is not a regular file")]
    if entry.kind == "folder" and not entry.path.is_dir():
        return [Refusal(entry.label, entry.key, "folder-not-a-directory", f"{entry.rel} is not a folder")]
    reason = _ignored(context, entry)
    if reason:
        return [Refusal(entry.label, entry.key, f"{noun}-ignored", reason)]
    if entry.kind == "file" and plain_sha256(context, entry) is None:
        return [Refusal(entry.label, entry.key, "source-unreadable",
                        f"{entry.rel} cannot be read (the walker's reader refused it)")]
    return []


def check_sha256(context: Context, entry: Entry) -> list:
    """The source's plain sha256 is the one the manifest expects."""
    expected = entry.raw.get("sha256")
    if entry.kind != "file" or not (isinstance(expected, str) and _SHA256.fullmatch(expected)):
        return []
    actual = plain_sha256(context, entry)
    if actual is None:
        return []  # missing or unreadable: refused by check_location
    if actual != expected.lower():
        return [Refusal(entry.label, "sha256", "sha256-mismatch",
                        f"the source's plain sha256 is {actual}; the manifest expects {expected}")]
    return []


def check_destination(context: Context, entry: Entry) -> list:
    """A destination is accepted only when it is the source itself: the importer imports a file where it lives."""
    destination = entry.raw.get("destination")
    if entry.kind != "file" or not _is_text(destination) or entry.path is None:
        return []
    candidate = Path(destination)
    if not candidate.is_absolute():
        candidate = context.studio_root / candidate
    if candidate.resolve() != entry.path:
        return [Refusal(entry.label, "destination", "destination-not-source",
                        f"{destination} is not the source {entry.rel}; this importer never copies or moves a file, so "
                        "a destination must canonically be the source itself")]
    return []


def check_duplicate(context: Context, entry: Entry) -> list:
    """Two entries never name one source, or one folder."""
    if entry.path is None:
        return []
    first = context.first_by_path.get((entry.kind, entry.path))
    if first is not None and first is not entry:
        cause = "duplicate-source" if entry.kind == "file" else "duplicate-folder"
        return [Refusal(entry.label, entry.key, cause, f"{first.label} already names {entry.rel or entry.path}")]
    return []


def check_targets(context: Context, entry: Entry) -> list:
    """Every relation's target and a folder's parent is a uid in the current or archive index, or an entry of this
    manifest; a parent is a folder, and no folder is its own ancestor."""
    found = []
    if entry.kind == "folder":
        parent = entry.raw.get("parent")
        if _is_text(parent):
            target = _target(context, parent)
            kind = target[0] if target is not None else None
            if kind is None:
                found.append(Refusal(entry.label, "parent", "parent-not-found",
                                     f"{parent} is neither a uid in the index nor a folder entry of this manifest"))
            elif kind == "file":
                found.append(Refusal(entry.label, "parent", "parent-not-a-folder",
                                     f"{parent} is {target[1].label}, a file; a folder's parent is a folder"))
            elif kind == "folder" and _in_a_parent_cycle(context, entry):
                found.append(Refusal(entry.label, "parent", "parent-cycle",
                                     f"following parents from {parent} comes back to this folder"))
    relations = entry.raw.get("relations")
    if isinstance(relations, list):
        for index, relation in enumerate(relations):
            if not isinstance(relation, dict) or not _is_text(relation.get("to")):
                continue  # refused by check_entry_fields
            if _target(context, relation["to"]) is None:
                found.append(Refusal(entry.label, f"relations[{index}].to", "target-not-found",
                                     f"{relation['to']} is neither a uid in the current or archive index nor an "
                                     "entry of this manifest"))
    return found


class Legacy:
    """The identity a holder (a source's sidecar, a folder's marker) already carries, as plan classifies it (AC14)."""

    def __init__(self, context: Context, kind: str, rel: str, holder: Path) -> None:
        self.kind = kind
        self.rel = rel
        self.holder = holder
        self.holder_rel = _rel(context, holder)
        self.data = holder.read_bytes()
        #: the plain sha256 of the holder's bytes as found: what legacy.jsonl records and the retained copy must hold
        self.sha256 = hashlib.sha256(self.data).hexdigest()
        self.cls = None
        self.uid = None
        self.front = {}
        self.row = None
        self.surface = None
        self.detail = ""
        self.archived = False
        self.disposition = None
        self.inbound = 0
        #: <folder>/<the home>/<the holder's path under the folder>: where `replace` retains the bytes (AC14)
        folder = holder.parent.parent
        self.retained = folder / legacy_home.LEGACY_SIDECARS / holder.relative_to(folder)
        self.retained_rel = _rel(context, self.retained)

    def classed(self, cls: str, detail: str = "") -> "Legacy":
        self.cls, self.detail = cls, detail
        return self

    def names(self) -> str:
        return f"{self.holder_rel} (uid {self.uid or 'none'})"


def _holder_front(data: bytes):
    """A holder's frontmatter by a real YAML parser: (the mapping, None), or (None, why it cannot be read)."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return None, f"it is not UTF-8 text ({exc})"
    if not text.startswith("---\n"):
        return None, "it has no frontmatter"
    end = text.find("\n---", 4)
    if end < 0:
        return None, "its frontmatter is not closed"
    try:
        front = yaml.safe_load(text[4:end + 1])
    except yaml.YAMLError as problem:  # (named apart from load()'s clause, which the phase-2 controls anchor on)
        return None, _one_line(problem)
    if not isinstance(front, dict):
        return None, "its frontmatter is not a mapping"
    return front, None


def _text(value) -> str:
    return "" if value is None else str(value)


def _first(value) -> str:
    """The first item of a member_of list, as text ('' when there is none)."""
    if isinstance(value, list):
        return _text(value[0]) if value else ""
    return _text(value)


def _disagreements(kind: str, rel: str, front: dict, row: dict) -> list:
    """How a registered record and the holder that carries its uid disagree (AC14's inconsistent): the record's type,
    the path it is registered to, the parent the holder names. Empty when they agree."""
    found = []
    want = REGISTERED_TYPE[kind]
    if _text(row.get("type")) != want:
        found.append(f"the registered record's type is {row.get('type')!r}, not {want!r}")
    registered = row.get("source_path") if kind == "file" else row.get("folder_marker_path")
    expected = rel if kind == "file" else f"{rel}/.tropo-studio/{import_pair.MARKER_NAME}"
    # A project made with `tropo-project.py new` names its folder as original_path and carries no marker path. The folder
    # tool reads the one when the other is absent; refusing here meant such a project could not take imports (f015717656eb).
    if kind == "folder" and not registered and row.get("original_path") == rel:
        registered = expected
    if registered != expected:
        found.append(f"it is registered to {registered!r}, not {expected!r}")
    if _first(front.get("member_of")) != _first(row.get("member_of")):
        holder = "sidecar" if kind == "file" else "marker"
        found.append(f"the {holder} names the parent {_first(front.get('member_of'))}, its registered record "
                     f"{_first(row.get('member_of'))}")
    return found


def classify(context: Context, kind: str, rel: str, holder: Path, recorded=None):
    """The identity `holder` already carries (AC14), or None when there is no holder. `recorded` is the uid the run's
    receipt gives the path: a holder that carries it is the run's own record and is not classified further."""
    if not holder.is_file():
        return None
    legacy = Legacy(context, kind, rel, holder)
    front, problem = _holder_front(legacy.data)
    if front is None:
        return legacy.classed(UNUSABLE, f"it cannot be parsed: {problem}")
    legacy.front = front
    uid = context.walker.parse_frontmatter(holder).get("uid") or front.get("uid")
    if not uid:
        return legacy.classed(UNUSABLE, "it holds no uid")
    legacy.uid = str(uid)
    if recorded is not None and legacy.uid == recorded:
        return legacy.classed(OWN)
    if kind == "file":
        written = front.get("source_path")
        target = None
        if isinstance(written, str) and written:
            candidate = Path(written)
            target = (candidate if candidate.is_absolute() else holder.parent / candidate).resolve()
        if target is None or not target.exists():
            return legacy.classed(UNUSABLE, f"its source_path {written!r} does not resolve to an existing file (the "
                                            f"source is {rel})")
        if target != (context.studio_root / rel).resolve():
            return legacy.classed(UNUSABLE, f"its source_path {written!r} resolves to {target}, not to the source "
                                            f"{rel}")
    found = context.index_rows.get(legacy.uid)
    if found is None:
        return legacy.classed(FOREIGN)
    legacy.row, legacy.surface = found
    disagree = _disagreements(kind, rel, front, legacy.row)
    if disagree:
        return legacy.classed(INCONSISTENT, "; ".join(disagree))
    legacy.archived = legacy.surface != index_surfaces.CURRENT_INDEX_NAME or _archived(legacy.row)
    return legacy.classed(CURRENT)


def inbound_references(context: Context, uid: str) -> int:
    """The references to `uid` from the other live records of the index: their member_of, relations and
    relationships (what a replace on a current identity would orphan)."""
    count = 0
    for row in context.live_rows:
        if _text(row.get("uid")) == uid:
            continue
        names = [_text(parent) for parent in row.get("member_of") or []]
        for key in ("relations", "relationships"):
            names += [_text(item.get("to")) for item in row.get(key) or [] if isinstance(item, dict)]
        count += names.count(uid)
    return count


def _identity_refusal(label: str, key: str, legacy: Legacy):
    """An unusable or inconsistent holder, or a current record that is only archived: refused, naming the file, the
    uid and what disagrees; the way forward is a correction by hand, never an automatic one (AC14)."""
    if legacy.cls == UNUSABLE:
        return Refusal(label, key, "identity-unusable",
                       f"{legacy.names()}: {legacy.detail}; correct the sidecar or remove it by hand, then plan again")
    if legacy.cls == INCONSISTENT:
        return Refusal(label, key, "identity-inconsistent",
                       f"{legacy.names()} is registered in this Studio, but {legacy.detail}; correct the sidecar or the "
                       "registration by hand, then plan again")
    if legacy.cls == CURRENT and legacy.archived:
        return Refusal(label, key, "registered-record-archived",
                       f"{legacy.names()} resolves only to an archived record (status "
                       f"{legacy.row.get('status')!r}, superseded_by {legacy.row.get('superseded_by')!r}); preserving it "
                       "would bring it back, so it is refused (Talos T110's ruling 5): correct it by hand")
    return None


def _collisions(context: Context, entry: Entry, legacy, recorded) -> list:
    """AC14: a live record of this Studio already registers the path under another uid (an archived row does not)."""
    if entry.kind == "file":
        live = context.live_sources.get(entry.rel, set())
    else:
        live = context.live_markers.get(f"{entry.rel}/.tropo-studio/{import_pair.MARKER_NAME}", set())
    allowed = {recorded}
    if legacy is not None:
        allowed.add(legacy.uid)
    line = context.receipt.legacy_lines.get(entry.rel) if context.receipt is not None else None
    if line and line.get("class") == CURRENT and line.get("disposition") == "replace":
        allowed.add(line.get("legacy_uid"))  # the current record this run is replacing (until its archive lands)
    others = sorted(live - allowed)
    if not others:
        return []
    holder = "sidecar" if entry.kind == "file" else "marker"
    held = f"its {holder} holds uid {legacy.uid}" if legacy is not None else f"it has no {holder}"
    return [Refusal(entry.label, entry.key, "identity-collision",
                    f"this Studio already registers {entry.rel} to uid {', '.join(others)}, and {held}; a second "
                    "record for one path is refused: correct the sidecar or the registration by hand")]


def _existing_scope(context: Context, legacy: Legacy):
    """(scope, where): the scope a registered record's entry (a folder's mirror) carries, else its index row's."""
    entry_file = import_pair.entry_path(context.studio_root, legacy.uid)
    if entry_file.is_file():
        front, _problem = _holder_front(entry_file.read_bytes())
        if front and _text(front.get("extraction_scope")):
            return _text(front.get("extraction_scope")), "existing entry"
    if legacy.row is not None and _text(legacy.row.get("extraction_scope")):
        return _text(legacy.row.get("extraction_scope")), "index row"
    return None, None


def _preserved_owner_and_scope(context: Context, entry: Entry, legacy: Legacy) -> list:
    """Talos T110's ruling 3, for owner and scope: the manifest's explicit owner (batch.owner) and the entry's explicit
    scope overlay the record's own; the executive and the batch's default scope are defaults and never overwrite it.
    AC3 never lets a tool own a record, so a tool owner the manifest does not overlay is refused, naming the cure."""
    found = []
    holder = "sidecar" if entry.kind == "file" else "marker"
    if context.owner_from == "manifest":
        entry.owner, entry.owner_from = context.owner, "manifest"
    else:
        entry.owner, entry.owner_from = _text(legacy.front.get("owner")), holder
        if not entry.owner or _is_a_tool(context, entry.owner):
            found.append(Refusal(entry.label, "owner", "owner-is-the-tool",
                                 f"the {holder} {legacy.holder_rel} names the owner {entry.owner!r}, a tool or nobody "
                                 "(AC3: never a tool), and the manifest names no owner; the executive is a default and "
                                 "never overwrites a current record's value (Talos T110's ruling 3). Cure: set "
                                 "batch.owner"))
    scope = entry.raw.get("scope") if entry.kind == "file" else None
    if _is_text(scope):
        entry.scope, entry.scope_from = scope, "entry"
        return found
    existing, where = _existing_scope(context, legacy)
    if existing is None:
        found.append(Refusal(entry.label, "scope", "scope-unknown",
                             f"{legacy.names()}: neither its entry nor its index row says its scope, which its {holder} "
                             "does not hold, and the batch's default scope never overwrites one; set the entry's scope"))
    else:
        entry.scope, entry.scope_from = existing, where
    return found


def _folder_marker_refusals(context: Context, entry: Entry) -> list:
    """The marker of a file's own folder the manifest names no entry for, classified as the entry holders are (AC14),
    once per folder: kept as it is when current, refused when unusable, inconsistent or only archived, and replaced
    when foreign: its bytes retained under the home like a file sidecar's (the amended AC14: the walker and the validator
    treat the retained home as history, so a retained marker draws nothing live)."""
    folder = entry.path.parent
    if folder == context.studio_root or ("folder", folder) in context.first_by_path:
        return []
    rel = _rel(context, folder)
    if rel in context.folder_legacy:
        return []
    receipt = context.receipt
    recorded = None
    if receipt is not None:
        recorded = receipt.folders_created.get(rel) or receipt.recorded_uid(rel)
    legacy = classify(context, "folder", rel, folder / ".tropo-studio" / import_pair.MARKER_NAME, recorded)
    context.folder_legacy[rel] = legacy
    if legacy is None or legacy.cls == OWN:
        return []
    refusal = _identity_refusal(entry.label, "folder", legacy)
    if refusal is not None:
        return [refusal]
    legacy.disposition = "replace" if legacy.cls == FOREIGN else "preserve"
    return []


def settle(context: Context, entry: Entry) -> list:
    """AC14 for one entry, once: its holder classified, its disposition (the manifest's, else the class's default),
    and for a preserved identity the owner and scope its own values give it; every refusal, which plan and apply
    both raise before any write."""
    if entry.settled is not None:
        return entry.settled
    found = entry.settled = []
    if entry.path is None or entry.rel is None:
        return found
    if not (entry.path.is_file() if entry.kind == "file" else entry.path.is_dir()):
        return found  # refused by check_location
    receipt = context.receipt
    recorded = receipt.recorded_uid(entry.rel) if receipt is not None else None
    if entry.kind == "file":
        found += _folder_marker_refusals(context, entry)
    legacy = entry.legacy = classify(context, entry.kind, entry.rel, holder_of(entry), recorded)
    found += _collisions(context, entry, legacy, recorded)
    if legacy is None:
        return found
    refusal = _identity_refusal(entry.label, entry.key, legacy)
    if refusal is not None:
        found.append(refusal)
        return found
    if legacy.cls == OWN:
        record = receipt.legacy_of(entry.rel) if receipt is not None else None
        if record and record.get("disposition") == "preserve":
            entry.preserve = True
            found += _preserved_owner_and_scope(context, entry, legacy)
        return found
    named = entry.raw.get("legacy") if entry.kind == "file" else None
    legacy.disposition = named if named in LEGACY_DISPOSITIONS else DEFAULT_DISPOSITION[legacy.cls]
    if legacy.disposition == "preserve":
        if legacy.cls == FOREIGN:
            found.append(Refusal(entry.label, "legacy", "legacy-preserve-foreign",
                                 f"{legacy.names()} is foreign: its uid is registered nowhere in this Studio, and a "
                                 "foreign uid cannot join this Studio's index; use legacy: replace (its bytes retained, "
                                 "a fresh uid minted)"))
            return found
        entry.preserve = entry.adopting = True
        found += _preserved_owner_and_scope(context, entry, legacy)
        return found
    entry.replacing = True
    if legacy.cls == CURRENT:
        legacy.inbound = inbound_references(context, legacy.uid)
    if legacy.retained.exists():
        held = hashlib.sha256(legacy.retained.read_bytes()).hexdigest() if legacy.retained.is_file() else "(a folder)"
        if held != legacy.sha256:
            found.append(Refusal(entry.label, "legacy", "retained-copy-exists",
                                 f"{legacy.retained_rel} already exists with sha256 {held}, not the legacy sidecar's "
                                 f"sha256 {legacy.sha256}; a retained copy is never overwritten or deleted, so nothing was "
                                 "written: move it aside by hand"))
    return found


def check_identity(context: Context, entry: Entry) -> list:
    """AC14: a source or folder that already carries an identity is classified and kept or retained by defined
    rules (settle); what cannot be done by those rules is refused before any write."""
    return list(settle(context, entry))


def check_entry_scope(context: Context, entry: Entry) -> list:
    """A file's declared scope is an extraction scope (whether it is private is a warning, not a refusal: AC3)."""
    scope = entry.raw.get("scope")
    if entry.kind != "file" or not _is_text(scope):
        return []
    if scope not in context.allowed_scopes:
        return [Refusal(entry.label, "scope", "scope-not-allowed",
                        f"{scope!r} is not an extraction scope; allowed: {', '.join(sorted(context.allowed_scopes))}")]
    return []


def check_receipt(context: Context) -> list:
    """The run's receipt, read whole (AC7): what it records is how plan and apply recognise the run's own records. A
    line that cannot be read is refused, naming the file and the line, rather than read past."""
    context.receipt = None
    if not (isinstance(context.run, str) and _RUN.fullmatch(context.run)):
        return []  # refused by check_manifest_shape
    context.receipt = Receipt(context.studio_root, context.run)
    return [Refusal("receipt", f"{RECEIPTS_RELPATH}/{context.run}", "receipt-unreadable", problem)
            for problem in context.receipt.problems]


#: Run once over the manifest, in this order (check_owner and check_batch_scope resolve what entries inherit).
DOCUMENT_CHECKS = [check_manifest_shape, check_batch_scope, check_owner, check_index_authority, check_vocabulary]
#: Phase 3 appends the receipt, as the docstring says a later phase does: one function to one list. The line above is
#: left as it was, because the phase-2 controls vocabulary-ignored and index-authority-skipped anchor on it.
DOCUMENT_CHECKS.append(check_receipt)

#: Run once per entry. A later phase appends a check here and changes nothing else.
ENTRY_CHECKS = [check_entry_fields, check_location, check_sha256, check_destination, check_duplicate, check_targets,
                check_identity, check_entry_scope]


def check_folder_fields(context: Context, entry: Entry) -> list:
    """AC10: a folder entry's declared fields hold a text value from the declared list, and every field the Studio
    requires is set, refused naming the folder. A file whose own folder apply would create (no entry names it, no
    marker) gives that folder no field, so it is refused too when the Studio requires one, naming that folder."""
    found = []
    required = [name for name, rule in context.vocabulary.items() if rule["required"]]
    if entry.kind == "file":
        if entry.path is None or not required or entry.path.parent == context.studio_root:
            return found
        folder = entry.path.parent
        rel = _rel(context, folder) if context.studio_root in folder.parents else None
        if (rel is None or ("folder", folder) in context.first_by_path or rel in context.unfielded_folders
                or _uid_held_by(context, folder / ".tropo-studio" / import_pair.MARKER_NAME) is not None):
            return found
        context.unfielded_folders.add(rel)
        return [Refusal(entry.label, name, "vocabulary-required-missing",
                        f"apply would create the folder {rel} for this file with no entry naming it, and the Studio "
                        f"requires {name} on every folder ({VOCABULARY_RELPATH}); name {rel} as a folder entry with it")
                for name in required]
    for name, rule in context.vocabulary.items():
        value = entry.raw.get(name)
        if value is None:
            if rule["required"]:
                found.append(Refusal(entry.label, name, "vocabulary-required-missing",
                                     f"the Studio requires {name} on every folder ({VOCABULARY_RELPATH}) and the folder "
                                     f"{entry.rel} names none"))
            continue
        if not _is_text(value):
            found.append(Refusal(entry.label, name, "malformed", f"{name} is text"))
        elif rule["values"] is not None and value not in rule["values"]:
            found.append(Refusal(entry.label, name, "vocabulary-value-not-allowed",
                                 f"the folder {entry.rel} sets {name} to {value!r}; the Studio allows "
                                 f"{', '.join(rule['values'])} ({VOCABULARY_RELPATH})"))
    return found


#: Phase 7 appends AC10's check, as the docstring says a later phase does (the line above anchors earlier controls).
ENTRY_CHECKS.append(check_folder_fields)


# --------------------------------------------------------------------------- #
# Validation                                                                    #
# --------------------------------------------------------------------------- #

def prepare(studio_root, manifest_path, *, walker, folder, allowed_scopes, executive=None):
    """(context, refusals): the manifest parsed, its entries built, the document checks run, the index read and the
    owner and scope each entry inherits resolved. The context is None when the manifest cannot be parsed."""
    loaded = load(manifest_path)
    if loaded.data is None:
        return None, list(loaded.refusals)
    context = Context(studio_root, manifest_path, loaded, walker=walker, folder=folder,
                      allowed_scopes=allowed_scopes, executive=executive)
    refusals = []
    context.entries = _build_entries(context, refusals)
    for check in DOCUMENT_CHECKS:
        refusals.extend(check(context))
    _read_index(context)
    _resolve(context)
    return context, refusals


def check_entry(context: Context, entry: Entry) -> list:
    found = []
    for check in ENTRY_CHECKS:
        found.extend(check(context, entry))
    return found


def scope_warnings(context: Context) -> list:
    """AC3: every entry whose scope is outside the private names, each named."""
    return [PlanWarning(entry.label, "scope", entry.scope,
                        f"scope {entry.scope!r} is outside the private names ({', '.join(sorted(PRIVATE_SCOPES))})")
            for entry in context.entries if entry.scope not in PRIVATE_SCOPES]


def validate(studio_root, manifest_path, *, walker, folder, allowed_scopes, executive=None) -> Report:
    """The whole manifest, every check, every refusal at once. Writes nothing."""
    context, refusals = prepare(studio_root, manifest_path, walker=walker, folder=folder,
                                allowed_scopes=allowed_scopes, executive=executive)
    if context is None:
        return Report(None, (), tuple(refusals), ())
    for entry in context.entries:
        refusals.extend(check_entry(context, entry))
    return Report(context, tuple(context.entries), tuple(refusals), tuple(scope_warnings(context)))


# --------------------------------------------------------------------------- #
# Actions: what apply will do with each entry of a manifest that passed whole   #
# --------------------------------------------------------------------------- #

def holder_of(entry: Entry):
    """The file that holds an entry's governed identity: a source's sidecar, a folder's marker."""
    if entry.kind == "file":
        return entry.path.parent / ".tropo-studio" / f"{entry.path.name}.tropo.md"
    return entry.path / ".tropo-studio" / ".tropo-folder.md"


def _uid_held_by(context: Context, holder):
    """The uid in a sidecar or marker, read by the walker's reader, or None when there is no such file."""
    if not holder.is_file():
        return None
    uid = context.walker.parse_frontmatter(holder).get("uid")
    return str(uid) if uid else None


def identity_on_disk(context: Context, entry: Entry):
    return _uid_held_by(context, holder_of(entry))


def _rel(context: Context, path) -> str:
    return Path(path).relative_to(context.studio_root).as_posix()


def intermediate_folders(context: Context) -> list:
    """The folders apply creates although the manifest names no entry for them: a file's own folder that is not the
    Studio root, not a folder entry and not governed yet (the walker gives such a folder its marker when it imports a
    file into it, and so does apply, with the executive, never the tool, as owner, creator and editor). AC14: a folder
    whose marker is replaced is one of them too (a fresh uid; its replace is refused until its home is ruled)."""
    found = []
    for entry in context.entries:
        if entry.kind != "file" or entry.path is None:
            continue
        folder = entry.path.parent
        if folder == context.studio_root or ("folder", folder) in context.first_by_path:
            continue
        if (_uid_held_by(context, folder / ".tropo-studio" / ".tropo-folder.md") is None
                or _replacing_folder(context, _rel(context, folder))):
            rel = _rel(context, folder)
            if rel not in found:
                found.append(rel)
    return found


def _replacing_folder(context: Context, rel: str) -> bool:
    """True when the marker of a file's own folder (no entry names it) carries an identity this run replaces."""
    legacy = context.folder_legacy.get(rel)
    return legacy is not None and legacy.disposition == "replace"


def _merged_tags(*lists) -> list:
    merged = []
    for tags in lists:
        for tag in tags or []:
            if tag not in merged:
                merged.append(tag)
    return merged


def _uid_of_target(context: Context, text: str, uid_of):
    found = _target(context, text)
    if found is None:
        # check_targets refuses such a manifest, so a manifest that passed never gets here; resolve_actions still
        # names the target rather than fail on it.
        return f"(not found) {text}"
    return found[1] if found[0] == "uid" else uid_of(found[1].rel)


def parent_of(context: Context, entry: Entry, uid_of) -> str:
    """The uid an entry is a member of. A file: its own folder (a folder entry's uid, the marker's, the hub at the
    Studio root, else the folder apply creates for it). A folder: its explicit parent, else its nearest governed
    ancestor among the manifest's folders and the markers on disk, else the hub."""
    root = context.studio_root
    hub = context.walker.TROPO_WORK_L0_UID
    if entry.kind == "file":
        folder = entry.path.parent
        if folder == root:
            return hub
        folder_entry = context.first_by_path.get(("folder", folder))
        if folder_entry is not None:
            return uid_of(folder_entry.rel)
        if _replacing_folder(context, _rel(context, folder)):
            return uid_of(_rel(context, folder))
        return _uid_held_by(context, folder / ".tropo-studio" / ".tropo-folder.md") or uid_of(_rel(context, folder))
    explicit = entry.raw.get("parent")
    if _is_text(explicit):
        return _uid_of_target(context, explicit, uid_of)
    held, nearest_entry, _below = _climb(context, entry.path)
    if held:
        return held
    if nearest_entry is not None:
        return uid_of(nearest_entry.rel)
    return hub


def _climb(context: Context, folder: Path):
    """AC9: (the uid of `folder`'s nearest governed ancestor by L2's resolver, lib/folder_ancestry, imported, never
    copied, or None; the nearest folder entry of this manifest above it, or None; the highest folder the resolver
    read). The resolver reads the marker of every ancestor up to that folder entry (not on disk yet, or about to be
    written), else up to the folder just under the Studio root."""
    root = context.studio_root
    nearest_entry, below, current = None, None, folder.parent
    while current != root and root in current.parents:
        if ("folder", current) in context.first_by_path:
            nearest_entry = context.first_by_path[("folder", current)]
            break
        below, current = current, current.parent
    held = None
    if below is not None:
        held = folder_ancestry.nearest_governed_folder_uid(folder, boundary=below,
                                                           read_frontmatter=context.walker.parse_frontmatter)
    return held, nearest_entry, below


def _marker_holding(context: Context, folder: Path, below: Path, uid: str):
    """The marker, between `folder`'s parent and `below`, that holds `uid` (the one L2's resolver chose)."""
    current = folder.parent
    while True:
        marker = current / ".tropo-studio" / import_pair.MARKER_NAME
        if marker.is_file() and str(context.walker.parse_frontmatter(marker).get("uid") or "") == uid:
            return marker
        if current == below or current == context.studio_root:
            return None
        current = current.parent


def check_ancestor_marker(context: Context, entry: Entry) -> list:
    """Talos T110's ruling 3 on phase 7: the marker AC9's climb would parent a folder to must be this Studio's current
    record (or this run's own). One from another Studio (its uid registered nowhere here) is refused, never climbed
    past; one that is unusable, inconsistent or only archived takes AC14's own refusal. For a folder entry with no
    explicit parent, and for the folder apply would create for a file; each names the marker, its uid and the
    folder, with the ways forward."""
    if entry.path is None or entry.rel is None:
        return []
    if entry.kind == "folder":
        if _is_text(entry.raw.get("parent")) or not entry.path.is_dir():
            return []
        folder, key, named = entry.path, "parent", entry.rel
    else:
        folder = entry.path.parent
        if not entry.path.is_file() or folder == context.studio_root or ("folder", folder) in context.first_by_path:
            return []
        named = _rel(context, folder)
        own_marker = _uid_held_by(context, folder / ".tropo-studio" / import_pair.MARKER_NAME)
        if (own_marker is not None and not _replacing_folder(context, named)) or named in context.climbed_folders:
            return []  # its own marker is its parent (classified by settle), or this folder was climbed already
        context.climbed_folders.add(named)
        key = "folder"
    held, _nearest, below = _climb(context, folder)
    marker = _marker_holding(context, folder, below, held) if held else None
    if marker is None:
        return []
    ancestor = _rel(context, marker.parent.parent)
    receipt = context.receipt
    recorded = (receipt.folders_created.get(ancestor) or receipt.recorded_uid(ancestor)) if receipt is not None else None
    legacy = classify(context, "folder", ancestor, marker, recorded)
    if legacy is None or legacy.cls == OWN:
        return []
    refusal = _identity_refusal(entry.label, key, legacy)
    if refusal is not None:
        return [refusal]
    if legacy.cls != FOREIGN:
        return []
    return [Refusal(entry.label, key, "ancestor-marker-foreign",
                    f"the folder {named} would be parented to {legacy.holder_rel} (uid {legacy.uid}), the nearest "
                    "governed-looking ancestor, but that marker is another Studio's (its uid is registered nowhere "
                    f"here), so the parent is not climbed past and nothing was written. Ways forward: name {ancestor} "
                    f"as a folder entry of the manifest (its disposition is then decided), give {named} an explicit "
                    "parent, or correct the marker by hand")]


#: Phase 8 appends the ancestor marker's classification (Talos T110's ruling 3 on phase 7), once it is defined.
ENTRY_CHECKS.append(check_ancestor_marker)


# --------------------------------------------------------------------------- #
# AC11: authored text is scanned for personal contact details (phase 8)         #
# --------------------------------------------------------------------------- #

#: What a refusal says of an email address the manifest authored (the shared scan's own rule names a person's field).
CONTACT_EMAIL_RULE = "the manifest's authored text holds no email address (AC11)"


def authored_texts(context: Context, raw: dict, kind: str):
    """(key, text) for every piece of text an entry of the manifest authors: its description, each tag, each relation
    note, and a folder's declared fields (AC10). Never a source file's contents, never a path."""
    if _is_text(raw.get("description")):
        yield "description", raw["description"]
    for index, tag in enumerate(raw.get("tags") or [] if isinstance(raw.get("tags"), list) else []):
        if _is_text(tag):
            yield f"tags[{index}]", tag
    for index, relation in enumerate(raw.get("relations") or [] if isinstance(raw.get("relations"), list) else []):
        if isinstance(relation, dict) and _is_text(relation.get("note")):
            yield f"relations[{index}].note", relation["note"]
    if kind == "folder":
        for name in context.vocabulary:
            if _is_text(raw.get(name)):
                yield name, raw[name]


def scan_authored(context: Context, label: str, texts) -> list:
    """AC11: each authored text through lib/personal_contact's shared scan (B1): an email address or a phone number is
    an ERROR, refused naming the entry and the key, the detail masked as the scan masks it; a WARN (a bare digit run,
    an address shape) is kept for plan to print, and does not refuse."""
    found = []
    for key, text in texts:
        for grade, _path, message in personal_contact.scan_text(text, key, email_rule=CONTACT_EMAIL_RULE):
            if grade == personal_contact.ERROR:
                found.append(Refusal(label, key, "contact-detail", f"{message}; a manifest's descriptions, tags and "
                                                                    "notes carry no contact detail: remove it"))
            else:
                context.contact_warnings.append(PlanWarning(label, key, None, message))
    return found


def check_contact_details(context: Context, entry: Entry) -> list:
    """AC11 for one entry: its authored text through the shared scan."""
    return scan_authored(context, entry.label, authored_texts(context, entry.raw, entry.kind))


def check_batch_contact_details(context: Context) -> list:
    """AC11 for the batch: its tags (the batch has no description and no relations)."""
    tags = context.batch.get("tags")
    texts = [(f"tags[{index}]", tag) for index, tag in enumerate(tags if isinstance(tags, list) else [])
             if _is_text(tag)]
    return scan_authored(context, "batch", texts)


ENTRY_CHECKS.append(check_contact_details)
DOCUMENT_CHECKS.append(check_batch_contact_details)


def parent_from(entry: Entry) -> str:
    """How a folder entry's parent was decided (AC9), for the receipt and verify: `manifest` (declared), `kept` (a
    preserved marker's own parent, AC14) or `ancestor` (the nearest governed ancestor, else the hub)."""
    if _is_text(entry.raw.get("parent")):
        return "manifest"
    return "kept" if entry.preserve else "ancestor"


def normalized(context: Context, entry: Entry, uid_of) -> dict:
    """The entry's metadata by value, every default resolved (AC7): what the receipt stores and the pair carries."""
    raw = entry.raw
    relations = []
    for relation in raw.get("relations") or []:
        if not isinstance(relation, dict):
            continue  # refused by check_entry_fields: a manifest that passed has none
        to = relation.get("to")
        item = {"rel": relation.get("rel"), "to": _uid_of_target(context, to, uid_of) if _is_text(to) else None}
        if _is_text(relation.get("note")):
            item["note"] = relation["note"]
        relations.append(item)
    description = raw.get("description")
    if not _is_text(description):
        if entry.kind == "file":
            description = context.walker._extract_office_description(entry.path) or ""
        else:
            description = FOLDER_DEFAULT_DESCRIPTION
    metadata = {
        "owner": entry.owner, "description": description,
        "tags": _merged_tags(context.batch.get("tags"), raw.get("tags")), "relations": relations,
        "scope": entry.scope, "parent": parent_of(context, entry, uid_of),
    }
    if entry.kind == "file":
        original = raw.get("original_path")
        metadata["original_path"] = original if _is_text(original) else entry.rel
        expected = raw.get("sha256")
        metadata["sha256"] = expected.lower() if isinstance(expected, str) else None
    else:
        metadata["class"] = raw.get("class") if _is_text(raw.get("class")) else None
        fields = {name: raw[name] for name in context.vocabulary if _is_text(raw.get(name))}
        if fields:
            metadata["fields"] = fields  # AC10: the Studio's declared fields the folder sets (absent when none)
    return metadata


def metadata_digest(metadata: dict) -> str:
    """The digest of normalized metadata: sha256 of its canonical JSON (sorted keys, no spaces, UTF-8)."""
    canonical = json.dumps(metadata, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def receipt_uid_of(context: Context):
    """The uid of a manifest path as plan knows it: the receipt's, else a placeholder naming the record apply will
    create (plan mints nothing)."""
    def uid_of(rel: str) -> str:
        recorded = context.receipt.recorded_uid(rel) if context.receipt is not None else None
        if recorded is None and context.receipt is not None:
            recorded = context.receipt.folders_created.get(rel)
        if recorded is None:
            recorded = next((entry.legacy.uid for entry in context.entries if entry.adopting and entry.rel == rel),
                            None)  # a current record this run preserves keeps its uid (AC14)
        return recorded or f"(new) {rel}"
    return uid_of


def _relation(item) -> dict:
    """A relation as a holder's frontmatter (read by a real YAML parser) carries it, in the manifest's shape."""
    relation = {"rel": _text(item.get("rel")), "to": _text(item.get("to"))}
    if item.get("note"):
        relation["note"] = _text(item["note"])
    return relation


def _holder_values(entry: Entry, vocabulary=None) -> dict:
    """The metadata a preserved holder carries now, in the normalized shape (what a preserve compares against); a
    marker's declared fields (AC10) under `fields` when it carries any."""
    front = entry.legacy.front
    edges = "relations" if entry.kind == "file" else "relationships"
    values = {
        "owner": _text(front.get("owner")), "description": _text(front.get("description")),
        "tags": [_text(tag) for tag in front.get("tags") or []],
        "relations": [_relation(item) for item in front.get(edges) or [] if isinstance(item, dict)],
        "parent": _first(front.get("member_of")),
    }
    if entry.kind == "file":
        values["original_path"] = _text(front.get("original_path"))
    else:
        values["class"] = _text(front.get("class")) or None
        fields = {name: _text(front[name]) for name in (vocabulary or {}) if _text(front.get(name))}
        if fields:
            values["fields"] = fields
    return values


def preserved(context: Context, entry: Entry, uid_of) -> dict:
    """A preserved identity's metadata (AC14; Talos T110's ruling 3): the holder's own values, overlaid ONLY by what the
    manifest sets explicitly. The manifest's owner and the entry's scope were settled; the entry's description,
    original_path, a folder's class and explicit parent replace the holder's; the entry's tags and relations are added
    to the holder's. The batch's default tags and scope, the executive and the description fallback are defaults and
    never overwrite a current record's value; a field set to the holder's own value is no change."""
    raw = entry.raw
    values = _holder_values(entry, context.vocabulary)
    manifest = normalized(context, entry, uid_of)
    relations = list(values["relations"])
    for relation in manifest["relations"]:
        if relation not in relations:
            relations.append(relation)
    metadata = {
        "owner": entry.owner, "scope": entry.scope,
        "description": raw["description"] if _is_text(raw.get("description")) else values["description"],
        "tags": _merged_tags(values["tags"], raw.get("tags")), "relations": relations, "parent": values["parent"],
    }
    if entry.kind == "file":
        metadata["original_path"] = (raw["original_path"] if _is_text(raw.get("original_path"))
                                     else values["original_path"])
        metadata["sha256"] = manifest["sha256"]
    else:
        if _is_text(raw.get("parent")):
            metadata["parent"] = manifest["parent"]
        metadata["class"] = raw["class"] if _is_text(raw.get("class")) else values["class"]
        fields = dict(values.get("fields") or {}, **(manifest.get("fields") or {}))
        if fields:
            metadata["fields"] = fields  # AC10: the marker's declared fields, the manifest's explicit ones overlaid
    return metadata


def preserve_changes(context: Context, entry: Entry) -> list:
    """The fields a preserve changes on the holder (and, for the scope, on its entry): what plan and the refresh's
    journal row name."""
    values = _holder_values(entry, context.vocabulary)
    keys = set(values) | ({"fields"} & set(entry.metadata))
    changed = [key for key in keys if entry.metadata.get(key) != values.get(key)]
    existing, _where = _existing_scope(context, entry.legacy)
    if existing != entry.metadata.get("scope"):
        changed.append("scope")
    return sorted(changed)


def legacy_record_of(context: Context, entry: Entry):
    """The legacy record a receipt line carries for an entry (AC7's 'any legacy uid, retained path and sha256', AC14):
    its class, disposition, legacy uid, holder, retained path and the holder's plain sha256, and for a replaced current
    record its old uid and inbound references; None when the entry met no legacy identity."""
    legacy = entry.legacy
    if legacy is not None and (entry.adopting or entry.replacing):
        record = {"class": legacy.cls, "disposition": legacy.disposition, "legacy_uid": legacy.uid,
                  "holder": legacy.holder_rel, "retained_path": legacy.retained_rel if entry.replacing else None,
                  "plain_sha256": legacy.sha256}
        if entry.replacing and legacy.cls == CURRENT:
            record.update(old_uid=legacy.uid, inbound_references=legacy.inbound)
        return record
    if context.receipt is None or entry.rel is None:
        return None
    found = context.receipt.legacy_of(entry.rel)
    if not found:
        return None
    keys = ("class", "disposition", "legacy_uid", "holder", "retained_path", "plain_sha256", "old_uid",
            "inbound_references")
    return {key: found[key] for key in keys if key in found}


def legacy_note(context: Context, entry: Entry) -> str:
    """What plan prints of an entry's legacy identity (AC14: the plan prints each classification)."""
    legacy = entry.legacy
    if legacy is None or legacy.cls == OWN or not (entry.adopting or entry.replacing):
        return ""
    note = f"legacy: {legacy.cls} uid {legacy.uid} ({legacy.holder_rel}), {legacy.disposition}"
    if entry.adopting:
        return (note + f": keeps the uid; changes: {', '.join(entry.changed) or 'none'}; tags and relations are added, "
                       "never removed (a removal is by hand)")
    note += (f": retained to {legacy.retained_rel} (its sha256 in the receipt's {LEGACY_NAME} first); a fresh uid is "
             "minted")
    if legacy.cls == CURRENT:
        note += (f"; the old entry archived with superseded_by; {legacy.inbound} inbound reference(s) would be "
                 "orphaned (apply requires --confirm-replace-current)")
    return note


def folder_notes(context: Context) -> list:
    """What plan prints of the markers of the folders the manifest names no entry for that carry an identity."""
    return [f"plan: folder {rel} (no entry) holds a marker: legacy: {legacy.cls} uid {legacy.uid}, "
            + ("kept as it is" if legacy.cls == CURRENT else legacy.disposition or "refused")
            for rel, legacy in sorted(context.folder_legacy.items()) if legacy is not None and legacy.cls != OWN]


def replace_warnings(context: Context) -> list:
    """AC14: each replace of a current identity, named with the inbound references it would orphan (warn, name,
    explicit confirm: apply requires --confirm-replace-current)."""
    return [f"WARNING: {entry.label}: replaces this Studio's current record uid {entry.legacy.uid} "
            f"({entry.legacy.holder_rel}); {entry.legacy.inbound} inbound reference(s) would be orphaned; apply will "
            "require --confirm-replace-current"
            for entry in context.entries if entry.replacing and entry.legacy.cls == CURRENT]


def resolve_actions(context: Context, uid_of=None) -> None:
    """Each entry's action, from the identity on disk and the run's receipt (call only on a manifest that passed
    whole): `create` when it has no identity yet, or when its legacy identity is replaced (AC14); for the run's own
    record, `unchanged` when its normalized metadata has the approved digest, else `refresh` (an amendment, AC7). An
    own record the receipt holds only from an attempt (its pair committed, its entries.jsonl line never written) is
    `unrecorded`: apply finishes it. A current record this run preserves (AC14) is `unrecorded` too: `refresh` when
    the manifest changes it, else `unchanged`; its metadata is the preserve's overlay, not the manifest's alone."""
    uid_of = uid_of or receipt_uid_of(context)
    receipt = context.receipt
    for entry in context.entries:
        settle(context, entry)
    for entry in context.entries:
        entry.disk_uid = identity_on_disk(context, entry)
        entry.metadata = (preserved if entry.preserve else normalized)(context, entry, uid_of)
        entry.digest = metadata_digest(entry.metadata)
        entry.amendment = entry.unrecorded = False
        if entry.preserve:
            entry.changed = preserve_changes(context, entry)
        if entry.disk_uid is None or entry.replacing:
            entry.action = "create"
            continue
        if entry.adopting:
            entry.unrecorded = True
            entry.action = "refresh" if entry.changed else "unchanged"
            continue
        approved = receipt.approved(entry.rel) if receipt is not None else None
        if approved is None:
            entry.unrecorded = True
            attempted = receipt.attempted.get(entry.rel) if receipt is not None else None
            same = attempted is not None and attempted.get("metadata_digest") == entry.digest
            entry.action = "unchanged" if same else "refresh"
        else:
            entry.amendment = approved.get("metadata_digest") != entry.digest
            entry.action = "refresh" if entry.amendment else "unchanged"
