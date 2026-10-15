"""verify: read-only, deterministic, and honest about what it checked (importer v2, dev-spec f0150d693472, AC8, and the
receipt-only verify of AC7). Handoff step 5 of 7.

    tropo-import-batch.py verify <manifest>        the run the manifest names, checked against its receipt
    tropo-import-batch.py verify --receipt <run>   the same comparisons rebuilt from the receipt alone

THE APPROVED RECORD IS THE RECEIPT'S (AC7): an entry's approved metadata is the latest amendment item that names it,
else its entries.jsonl line (the line baseline.json holds); a source's accepted plain sha256 is its latest re-baseline,
else the baseline's; its accepted expectation is the approved metadata's sha256. Both forms compare the stored copies
with that record, so `verify --receipt <run>`, with the manifest deleted or edited, gives the verdict `verify` gave on
the manifest the run applied. The manifest form adds two checks of the manifest itself (every entry imported; the
manifest's normalized metadata is the approved one, so an edit not yet applied is named); the receipt form reports
those two as not applicable.

THE CHECKS, each with its id, severity, the entries it covered and its evidence, in this order: the run is complete;
every entry is imported; the manifest is applied; the stored metadata matches the approved record in the sidecar (or
folder marker), the entry (or mirror) and the index row, field by field, so a writer that drops one description, tag
or relation from every downstream copy alike passes every pairwise check and fails this one; the source exists with
its accepted plain sha256 and its accepted expectation (the stored source_hash is a stable-identifier hash for Office
and PDF files, so it cannot see an edit that keeps the identifier: the receipt's plain sha256 can); the sidecar and the
entry agree field by field but for a named list of derived fields; the entry and its index row agree field by field;
the row is in SQLite and found by its title; every membership and relation edge exists; each folder chains to the
generic hub without a break or a cycle (a folder of the run parented straight to the hub is a WARN: AC9 allows it only
when declared, and its parenting rule is a later phase); the owner is not a tool and a public scope was confirmed;
the walker's `ingest --dry-run` over each destination reports no new file; the index seal is intact; each legacy
sidecar (AC14, phase 6) has the disposition the manifest named (the receipt form: its legacy.jsonl line's), a replaced
one its retained copy with the sha256 its line records and no foreign uid in the index (a replaced current record's
uid only in the archive, superseded by its successor), a preserved one its uid; each folder's marker carries the
Studio's declared fields as its approved record says, every required one, each value from its declared list (AC10,
phase 7); the stored text of every copy (the sidecar or marker, the entry or mirror: description, tags, relation notes
and declared fields) holds no contact detail by lib/personal_contact's shared scan, an email or phone an ERROR, a bare
digit run a WARN (AC11, phase 8). No check is NOT BUILT any longer (NOT_BUILT is empty, kept for a later deferral).

THE EXIT: 0 only when no ERROR was found and at least one entry was checked; zero entries checked is a refusal, never
a pass (exit 1). It writes nothing: no lock (taking it writes a file), SQLite opened read-only and immutable, the
walker's ingest in its dry run, no receipt line. Its output holds no time, so two runs print the same bytes.

Python 3.9 floor.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sqlite3
import types
from collections import namedtuple
from pathlib import Path

from lib import folder_ancestry
from lib import import_apply
from lib import import_manifest
from lib import import_pair
from lib import index_surfaces
from lib import personal_contact
from lib import private_scope

EXIT_PASS, EXIT_FAIL = 0, 1

ERROR, WARN, INFO = "ERROR", "WARN", "INFO"

#: The checks, in the order they are reported.
CHECKS = (
    ("run-is-complete", ERROR),
    ("entry-is-imported", ERROR),
    ("manifest-is-applied", ERROR),
    ("metadata-matches-the-approved-record", ERROR),
    ("source-bytes-are-accepted", ERROR),
    ("sidecar-and-entry-agree", ERROR),
    ("entry-and-row-agree", ERROR),
    ("row-in-sqlite-found-by-title", ERROR),
    ("edges-exist", ERROR),
    ("folder-chains-to-a-root", ERROR),
    ("owner-and-scope-are-decisions", ERROR),
    ("ingest-finds-nothing-new", ERROR),
    ("seal-intact", ERROR),
    ("legacy-disposition", ERROR),
    ("folder-vocabulary", ERROR),
    ("contact-scan", ERROR),
)

#: Checks named but not built (reported INFO, `not-built`, so nothing reads as a pass). Empty since phase 8.
NOT_BUILT = {}

#: Fields the sidecar (folder marker) and the entry (mirror) carry differently by design: derived, not compared.
DERIVED_FILE_FIELDS = ("source_path", "source_sidecar", "extraction_scope", "availability", "projection_authority",
                       "content_class", "subsystem_hub", "mount_uid", "mount_relpath")
DERIVED_FOLDER_FIELDS = ("mirror_of", "folder_marker_path", "availability", "projection_authority", "extraction_scope",
                         "subsystem_hub", "modified", "modified_by")

#: Fields an entry and its index row must hold alike.
ROW_FILE_FIELDS = ("title", "description", "owner", "status", "extraction_scope", "source_hash", "hash_function",
                   "source_size_bytes", "source_path", "original_path", "member_of", "tags", "relations", "created",
                   "created_by", "modified", "modified_by")
ROW_FOLDER_FIELDS = ("title", "description", "owner", "status", "extraction_scope", "original_path", "member_of",
                     "tags", "relationships", "class", "created", "created_by", "modified", "modified_by", "mirror_of",
                     "folder_marker_path")

#: An approved record: what verify holds the stored copies to.
Record = namedtuple("Record", ("kind", "path", "uid", "label", "metadata", "expected_sha256", "accepted_plain",
                               "history", "legacy", "parent_from"))


def _norm(value):
    """A value as the comparisons see it: a date or a number as its text, lists and mappings element by element."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [_norm(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _norm(item) for key, item in value.items()}
    return str(value)


def _relations(value) -> list:
    return [_norm(item) for item in (value or [])]


#: List fields a file may omit when they are empty (the sidecar writes no `relations:` for none, the entry writes
#: `relations: []`): absent and empty compare equal.
_LIST_FIELDS = ("tags", "relations", "relationships")


def _field(field: str, value):
    return _norm(value or []) if field in _LIST_FIELDS else _norm(value)


def masked(text) -> str:
    """Text as verify prints it: each email address and phone number in it masked as the shared scan masks what it
    finds (lib/personal_contact: its patterns, its order, its mask), so verify's output, its lines and its JSON report
    alike, never becomes a second copy of a contact detail a stored copy holds (Talos's ruling on phase 8). Anything
    else is printed as it is."""
    text = str(text)
    spans, work = [], text
    for match in personal_contact.EMAIL.finditer(text):
        spans.append((match.start(), match.end(), match.group(0)))
        work = work[:match.start()] + " " * (match.end() - match.start()) + work[match.end():]
    spans += [(start, end, matched) for _shape, start, end, matched in personal_contact.find_phones(work)]
    for start, end, matched in sorted(spans, reverse=True):
        text = text[:start] + personal_contact._mask(matched) + text[end:]
    return text


def _shown(value) -> str:
    """A stored value as a finding prints it: its repr, masked."""
    return masked(repr(value))


def pair_disagreements(holder: dict, entry: dict, kind: str = "file") -> list:
    """The sidecar-to-entry parity comparison (AC8's sidecar-and-entry-agree), ONE function that verify's check_pair
    and the validator's check_sidecar_entry_parity (AC12) both call: every field either copy carries, but for the named
    derived fields, compared as `_field` reads it (absent equals empty for a list field). [(field, the holder's value,
    the entry's value)] for each field that differs, in name order. `kind` is "file" (a sidecar and its entry) or
    "folder" (a marker and its mirror)."""
    derived = DERIVED_FOLDER_FIELDS if kind == "folder" else DERIVED_FILE_FIELDS
    return [(field, holder.get(field), entry.get(field)) for field in sorted((set(holder) | set(entry)) - set(derived))
            if _field(field, holder.get(field)) != _field(field, entry.get(field))]


class Verify:
    """One `tropo-import-batch.py verify`."""

    def __init__(self, studio_root, *, walker, folder, allowed_scopes, manifest_path=None, run=None, executive=None,
                 refusal_line, out=None) -> None:
        self.studio_root = Path(studio_root).resolve()
        self.walker = walker
        self.folder = folder
        self.allowed_scopes = allowed_scopes
        self.manifest_path = Path(manifest_path) if manifest_path is not None else None
        self.run_id = run
        self.executive = executive
        self.refusal_line = refusal_line
        self.out = out
        self.findings = {name: [] for name, _ in CHECKS}
        self.covered = {name: set() for name, _ in CHECKS}
        self.evidence = {name: [] for name, _ in CHECKS}
        self.status_override = {}
        self._rows = None
        self._archive_rows = None
        self._db = None
        #: path -> the disposition the manifest names for it (the manifest form only; AC14)
        self.named_dispositions = {}
        #: how many of the run's records carry a legacy identity (the legacy check's evidence)
        self.legacy_seen = 0
        #: AC10: the Studio's declared folder fields, and what kept them from being read (None until first read)
        self._vocabulary = None

    def say(self, line: str) -> None:
        print(line, file=self.out)

    # -- where the records come from ------------------------------------------ #

    def _approved_records(self, receipt) -> list:
        """The run's finished entries, each with its approved metadata, accepted plain sha256 and expectation, and
        the history of both, from the receipt alone."""
        baseline = {}
        path = receipt.directory / import_manifest.BASELINE_NAME
        if path.is_file():
            try:
                for line in json.loads(path.read_text(encoding="utf-8")).get("entries") or []:
                    baseline[line.get("path")] = line
            except ValueError:
                baseline = {}
        records = []
        for line in sorted(receipt.finished.values(), key=lambda item: str(item.get("path"))):
            rel = line.get("path")
            approved = receipt.approved(rel) or line
            metadata = approved.get("metadata") or {}
            first = baseline.get(rel, line)
            plain = [first.get("plain_sha256")] + [item.get("new_plain_sha256") for item in receipt.rebaselines
                                                   if item.get("path") == rel]
            expected = [(first.get("metadata") or {}).get("sha256")]
            for amendment in receipt.amendments:
                for item in amendment.get("entries") or []:
                    if isinstance(item, dict) and item.get("path") == rel:
                        expected.append((item.get("metadata") or {}).get("sha256"))
            history = {"plain_sha256": _distinct(plain), "expected_sha256": _distinct(expected)}
            records.append(Record(line.get("kind"), rel, str(line.get("uid")), line.get("entry") or rel, metadata,
                                  metadata.get("sha256"), receipt.accepted_plain_sha256(rel), history,
                                  approved.get("legacy") or line.get("legacy"), line.get("parent_from")))
        return records

    def _from_manifest(self):
        """(receipt, records, refusals): the manifest read and checked for shape (a defect verify reports is not a
        refusal: a missing source, a changed one), its run's receipt, and the two checks of the manifest itself."""
        context, refusals = import_manifest.prepare(
            self.studio_root, self.manifest_path, walker=self.walker, folder=self.folder,
            allowed_scopes=self.allowed_scopes, executive=self.executive)
        # An index that does not pass the seal is a finding of the seal check, not a reason not to verify.
        refusals = [refusal for refusal in refusals if refusal.cause != "index-unreadable"]
        if context is not None:
            for entry in context.entries:
                refusals.extend(import_manifest.check_entry_fields(context, entry))
        if refusals:
            return None, [], refusals
        import_manifest.resolve_actions(context)
        receipt = context.receipt
        records = self._approved_records(receipt)
        by_path = {record.path: record for record in records}
        held = []
        for entry in context.entries:
            self.covered["entry-is-imported"].add(entry.rel)
            if entry.raw.get("legacy") in import_manifest.LEGACY_DISPOSITIONS:
                self.named_dispositions[entry.rel] = entry.raw["legacy"]
            record = by_path.get(entry.rel)
            if record is None:
                self.findings["entry-is-imported"].append(
                    (entry.rel, f"{entry.label}: run {context.run} has not imported it (no entries.jsonl line)"))
                continue
            held.append(record)
            self.covered["manifest-is-applied"].add(entry.rel)
            approved = receipt.approved(entry.rel) or {}
            if approved.get("metadata_digest") != entry.digest:
                differ = sorted(key for key in set(entry.metadata) | set(record.metadata)
                                if _norm(entry.metadata.get(key)) != _norm(record.metadata.get(key)))
                self.findings["manifest-is-applied"].append(
                    (entry.rel, f"{entry.label}: the manifest changes {', '.join(differ)}, an edit not applied (apply "
                                "it: an amendment); the stored copies are held to the approved record"))
        self.evidence["entry-is-imported"].append(f"manifest {self.manifest_path} (sha256 {context.manifest_sha256})")
        self.evidence["manifest-is-applied"].append("each entry's normalized manifest metadata against its approved "
                                                    "record (latest amendment, else entries.jsonl)")
        return receipt, held, []

    # -- the checks ------------------------------------------------------------ #

    def _rows_by_uid(self) -> dict:
        if self._rows is None:
            self._rows = {}
            index = self.studio_root / "vault" / index_surfaces.CURRENT_INDEX_NAME
            if index.is_file():
                for text in index.read_text(encoding="utf-8").splitlines():
                    try:
                        row = json.loads(text)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and row.get("uid"):
                        self._rows[str(row["uid"])] = row
        return self._rows

    def _sqlite(self):
        if self._db is None:
            path = self.studio_root / "vault" / "00-index.sqlite"
            if not path.is_file():
                return None
            self._db = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        return self._db

    def _copies(self, record):
        """(holder, entry, row): the frontmatter of the sidecar (a folder's marker), of the entry (its mirror), and
        the index row, each {} when absent."""
        root = self.studio_root
        source = root / record.path
        if record.kind == "folder":
            holder_path = source / ".tropo-studio" / import_pair.MARKER_NAME
        else:
            holder_path = source.parent / ".tropo-studio" / f"{source.name}.tropo.md"
        entry_path = import_pair.entry_path(root, record.uid)
        holder = import_apply._frontmatter(holder_path) if holder_path.is_file() else {}
        entry = import_apply._frontmatter(entry_path) if entry_path.is_file() else {}
        return holder, entry, self._rows_by_uid().get(record.uid, {})

    def check_metadata(self, record, holder, entry, row) -> None:
        """The stored copies against the approved record, field by field (AC8's first check)."""
        name = "metadata-matches-the-approved-record"
        self.covered[name].add(record.path)
        meta = record.metadata
        edges = "relationships" if record.kind == "folder" else "relations"
        expected = {
            "owner": _norm(meta.get("owner")), "description": _norm(meta.get("description")),
            "tags": _norm(meta.get("tags") or []), edges: _relations(meta.get("relations")),
            "member_of": _norm([meta.get("parent")]),
        }
        if record.kind == "file":
            expected["original_path"] = _norm(meta.get("original_path"))
        else:
            expected["class"] = _norm(meta.get("class"))
        labels = (("marker" if record.kind == "folder" else "sidecar", holder),
                  ("mirror" if record.kind == "folder" else "entry", entry), ("index row", row))
        for copy, front in labels:
            if not front:
                self.findings[name].append((record.path, f"{record.label}: the {copy} is missing"))
                continue
            for field, want in expected.items():
                have = _field(field, front.get(field))
                if have != want:
                    self.findings[name].append((record.path, f"{record.label}: the {copy}'s {field} is {_shown(have)}; "
                                                             f"the approved record says {_shown(want)}"))
        scope = _norm(meta.get("scope"))
        for copy, front in labels[1:]:
            if front and _norm(front.get("extraction_scope")) != scope:
                self.findings[name].append((record.path, f"{record.label}: the {copy}'s extraction_scope is "
                                                         f"{_shown(front.get('extraction_scope'))}; approved "
                                                         f"{_shown(scope)}"))

    def check_source(self, record) -> None:
        name = "source-bytes-are-accepted"
        if record.kind != "file":
            return
        self.covered[name].add(record.path)
        source = self.studio_root / record.path
        if not source.is_file():
            self.findings[name].append((record.path, f"{record.label}: the source is missing at {record.path}"))
            return
        plain = hashlib.sha256(source.read_bytes()).hexdigest()
        if plain != record.accepted_plain:
            self.findings[name].append((record.path, f"{record.label}: source changed since baseline: {record.path} "
                                                     f"is plain sha256 {plain}; the accepted value is "
                                                     f"{record.accepted_plain} (accept it with refresh --rebaseline "
                                                     "--reason)"))
        if record.expected_sha256 is not None and plain != record.expected_sha256:
            self.findings[name].append((record.path, f"{record.label}: the source is not its expected sha256: plain "
                                                     f"{plain}, expected {record.expected_sha256}"))

    def check_pair(self, record, holder, entry) -> None:
        name = "sidecar-and-entry-agree"
        if not (holder and entry):
            return  # named missing by the metadata check
        self.covered[name].add(record.path)
        copy = "marker and mirror" if record.kind == "folder" else "sidecar and entry"
        for field, held, kept in pair_disagreements(holder, entry, record.kind):
            self.findings[name].append((record.path, f"{record.label}: the {copy} disagree on {field}: "
                                                     f"{_shown(held)} and {_shown(kept)}"))

    def check_row(self, record, entry, row) -> None:
        name = "entry-and-row-agree"
        if not entry:
            return
        self.covered[name].add(record.path)
        if not row:
            self.findings[name].append((record.path, f"{record.label}: the index has no row for {record.uid}"))
            return
        fields = ROW_FOLDER_FIELDS if record.kind == "folder" else ROW_FILE_FIELDS
        for field in fields:
            if _field(field, entry.get(field)) != _field(field, row.get(field)):
                self.findings[name].append((record.path, f"{record.label}: the entry and its index row disagree on "
                                                         f"{field}: {_shown(entry.get(field))} and "
                                                         f"{_shown(row.get(field))}"))

    def check_sqlite(self, record, entry) -> None:
        name = "row-in-sqlite-found-by-title"
        self.covered[name].add(record.path)
        db = self._sqlite()
        if db is None:
            self.findings[name].append((record.path, f"{record.label}: there is no vault/00-index.sqlite"))
            return
        if db.execute("SELECT 1 FROM entries WHERE uid = ?", (record.uid,)).fetchone() is None:
            self.findings[name].append((record.path, f"{record.label}: {record.uid} is not in SQLite"))
            return
        title = str(entry.get("title") or "")
        query = 'title : "' + title.replace('"', '""') + '"'
        try:
            found = {row[0] for row in db.execute("SELECT uid FROM entries_fts WHERE entries_fts MATCH ?", (query,))}
        except sqlite3.Error as exc:
            found = set()
            self.evidence[name].append(f"the title query for {record.path} failed: {exc}")
        if record.uid not in found:
            self.findings[name].append((record.path, f"{record.label}: full-text search by its title {_shown(title)} "
                                                     f"does not find {record.uid}"))

    def check_edges(self, record) -> None:
        name = "edges-exist"
        self.covered[name].add(record.path)
        db = self._sqlite()
        if db is None:
            self.findings[name].append((record.path, f"{record.label}: there is no vault/00-index.sqlite"))
            return
        wanted = [("member_of", record.metadata.get("parent"))]
        wanted += [(item.get("rel"), item.get("to")) for item in record.metadata.get("relations") or []
                   if isinstance(item, dict)]
        for rel, to in wanted:
            if db.execute("SELECT 1 FROM edges WHERE src_uid = ? AND rel = ? AND dst_uid = ?",
                          (record.uid, rel, to)).fetchone() is None:
                self.findings[name].append((record.path, f"{record.label}: the edge {record.uid} {rel} {to} is not in "
                                                         "SQLite"))

    def check_chain(self, record) -> None:
        """Each folder of the run, and each file's folder, chains to the generic hub with no break and no cycle."""
        name = "folder-chains-to-a-root"
        hub = self.walker.TROPO_WORK_L0_UID
        rows = self._rows_by_uid()
        self.covered[name].add(record.path)
        start = record.metadata.get("parent")
        if record.kind == "folder" and record.parent_from == "ancestor":
            stored = (rows.get(record.uid) or {}).get("member_of") or [start]
            self._hold_to_the_nearest_ancestor(record.path, record.label, str(stored[0]))
        if record.kind == "folder" and start == hub:
            why = {"manifest": "the manifest declares it", "kept": "the preserved marker names it"}.get(
                record.parent_from, "no governed ancestor exists")
            self.findings.setdefault(name + ":warn", []).append(
                (record.path, f"{record.label}: its chain reaches the generic hub {hub} directly ({why}; AC9 allows "
                              "the hub only then)"))
        seen, current = [], start
        while current and current != hub:
            if current in seen or len(seen) > 64:
                self.findings[name].append((record.path, f"{record.label}: its folder chain cycles at {current}"))
                return
            seen.append(current)
            row = rows.get(current)
            if row is None:
                self.findings[name].append((record.path, f"{record.label}: its folder chain breaks at {current}, which "
                                                         "is not in the index"))
                return
            parents = row.get("member_of") or []
            current = str(parents[0]) if parents else None

    def _hold_to_the_nearest_ancestor(self, rel: str, label: str, parent) -> None:
        """AC9: a folder whose parent the run decided (not declared, not kept) parents to its nearest governed
        ancestor by L2's resolver (lib/folder_ancestry, the function plan and the walker use), else the hub; a parent
        that is not it (the hub by accident above all) is reported."""
        hub = self.walker.TROPO_WORK_L0_UID
        parts = Path(rel).parts
        nearest = None
        if len(parts) > 1:
            nearest = folder_ancestry.nearest_governed_folder_uid(
                self.studio_root / rel, boundary=self.studio_root / parts[0], read_frontmatter=self.walker.parse_frontmatter)
        expected = nearest or hub
        if parent != expected:
            self.findings["folder-chains-to-a-root"].append(
                (rel, f"{label}: parented to {parent}; its nearest governed ancestor is {expected} (AC9: a folder "
                      "parents to its nearest governed ancestor unless the manifest declares its parent)"))

    def check_created_folders(self, receipt, records) -> None:
        """AC9 for the folders this run created although the manifest names no entry for them (its intent lines of
        kind folder): each parents to its nearest governed ancestor, as its index row says."""
        name = "folder-chains-to-a-root"
        entries = {record.path for record in records}
        rows = self._rows_by_uid()
        for rel, line in sorted(receipt.intended.items()):
            if line.get("kind") != "folder" or rel in entries:
                continue
            self.covered[name].add(rel)
            row = rows.get(str(line.get("uid")))
            if row is None:
                self.findings[name].append((rel, f"folder {rel}: the folder this run created ({line.get('uid')}) is "
                                                 "not in the index"))
                continue
            parents = row.get("member_of") or []
            self._hold_to_the_nearest_ancestor(rel, f"folder {rel} (no entry)", str(parents[0]) if parents else None)

    def check_decisions(self, record, holder, entry, row, receipt) -> None:
        """AC3: the owner a record carries is never a tool, and a public scope was confirmed by the apply that wrote
        it (the attempt records --confirm-public)."""
        name = "owner-and-scope-are-decisions"
        self.covered[name].add(record.path)
        tools = (self.walker.TOOL_NAME, import_manifest.BATCH_TOOL_NAME)
        for copy, front in (("sidecar or marker", holder), ("entry", entry), ("index row", row)):
            owner = str(front.get("owner") or "")
            if any(owner == tool or owner.startswith(tool + "-") for tool in tools):
                self.findings[name].append((record.path, f"{record.label}: the {copy}'s owner is the tool "
                                                         f"{_shown(owner)}"))
        scope = record.metadata.get("scope")
        if scope in private_scope.PRIVATE_EXTRACTION_SCOPES:
            return
        writes = [line for line in receipt.attempts if line.get("command") != "refresh"
                  and any(isinstance(item, dict) and item.get("path") == record.path
                          and item.get("outcome") in ("created", "refreshed", "amended", "recorded")
                          for item in line.get("entries") or [])]
        if not writes:
            self.findings[name].append((record.path, f"{record.label}: scope {_shown(scope)} is public and no apply "
                                                     "in the receipt wrote it"))
        elif not all(line.get("confirm_public") is True for line in writes):
            self.findings[name].append((record.path, f"{record.label}: scope {_shown(scope)} is public and an apply "
                                                     "that wrote it does not record --confirm-public"))

    def check_ingest(self, records) -> None:
        """AC8: the walker's `ingest --dry-run` over each destination reports no new file (in its dry run, which
        writes nothing). The Studio root is not a destination: a root-level file's folder is the whole Studio."""
        name = "ingest-finds-nothing-new"
        roots = set()
        for record in records:
            folder = record.path if record.kind == "folder" else str(Path(record.path).parent)
            if folder not in ("", "."):
                roots.add(folder)
        top = sorted(root for root in roots if not any(root != other and root.startswith(other + "/")
                                                       for other in roots))
        for root in top:
            self.covered[name].add(root)
            out = io.StringIO()
            args = types.SimpleNamespace(root=root, dry_run=True, json=True, run_uid=None, executive=None,
                                         mount_uid=None, mount_root=None)
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    self.walker.cmd_ingest(args, self.studio_root)
                report = json.loads(out.getvalue().strip().splitlines()[-1])
            except (SystemExit, ValueError, IndexError) as exc:
                self.findings[name].append((root, f"the walker's ingest --dry-run over {root} could not run: {exc}"))
                continue
            for new in report.get("created_files") or []:
                self.findings[name].append((root, f"the walker's ingest --dry-run over {root} finds a new file: {new}"))
        self.evidence[name].append(f"ingest --dry-run over {', '.join(top) or 'no destination'}")

    def _archived_by_uid(self) -> dict:
        if self._archive_rows is None:
            self._archive_rows = {}
            surface = self.studio_root / "vault" / index_surfaces.ARCHIVE_INDEX_NAME
            if surface.is_file():
                for text in surface.read_text(encoding="utf-8").splitlines():
                    try:
                        row = json.loads(text)
                    except ValueError:
                        continue
                    if isinstance(row, dict) and row.get("uid"):
                        self._archive_rows[str(row["uid"])] = row
        return self._archive_rows

    def check_legacy(self, record, receipt) -> None:
        """AC14: a legacy sidecar has the disposition the manifest named (the receipt form: the one its legacy.jsonl
        line recorded); a replaced one its retained copy, whose plain sha256 is the one its line records, and no
        foreign uid in the index (a replaced current record's uid only in the archive, superseded by its successor);
        a preserved one its uid."""
        name = "legacy-disposition"
        self.covered[name].add(record.path)
        legacy = record.legacy
        if not legacy:
            return
        self.legacy_seen += 1
        label, disposition, old = record.label, legacy.get("disposition"), legacy.get("legacy_uid")
        line = receipt.legacy_lines.get(record.path)
        if line is None:
            self.findings[name].append((record.path, f"{label}: no legacy.jsonl line records its legacy identity"))
        elif (line.get("disposition"), line.get("legacy_uid")) != (disposition, old):
            self.findings[name].append((record.path, f"{label}: its legacy.jsonl line says {line.get('disposition')} of "
                                                     f"{line.get('legacy_uid')}; its receipt line {disposition} of {old}"))
        if self.manifest_path is not None:
            named = (self.named_dispositions.get(record.path)
                     or import_manifest.DEFAULT_DISPOSITION.get(legacy.get("class")))
            if named != disposition:
                self.findings[name].append((record.path, f"{label}: the manifest names {named}; the run recorded "
                                                         f"{disposition} of {old}"))
        if disposition == "preserve":
            if old != record.uid:
                self.findings[name].append((record.path, f"{label}: preserved, yet its uid is {record.uid}, not the "
                                                         f"legacy uid {old}"))
            return
        retained = self.studio_root / str(legacy.get("retained_path"))
        if not retained.is_file():
            self.findings[name].append((record.path, f"{label}: the retained copy {legacy.get('retained_path')} is "
                                                     "missing"))
        elif hashlib.sha256(retained.read_bytes()).hexdigest() != legacy.get("plain_sha256"):
            self.findings[name].append((record.path, f"{label}: the retained copy {legacy.get('retained_path')} was "
                                                     f"altered: sha256 {hashlib.sha256(retained.read_bytes()).hexdigest()}"
                                                     f"; the receipt's line says {legacy.get('plain_sha256')}"))
        current, archived = self._rows_by_uid(), self._archived_by_uid()
        if legacy.get("class") == import_manifest.FOREIGN:
            if old in current or old in archived:
                self.findings[name].append((record.path, f"{label}: the foreign uid {old} is in the index; a foreign "
                                                         "uid never joins this Studio's index"))
            return
        if old in current:
            self.findings[name].append((record.path, f"{label}: the replaced uid {old} is still in the current index"))
        elif str((archived.get(old) or {}).get("superseded_by")) != record.uid:
            self.findings[name].append((record.path, f"{label}: the replaced uid {old} is not archived with "
                                                     f"superseded_by {record.uid}"))

    def _declared(self):
        if self._vocabulary is None:
            self._vocabulary = import_manifest.load_vocabulary(self.studio_root)
        return self._vocabulary

    def check_folder_fields(self, record, holder) -> None:
        """AC10: a folder's marker carries the Studio's declared fields as its approved record says, every field the
        Studio requires, and each value from the field's declared list (the vocabulary as it stands)."""
        name = "folder-vocabulary"
        if record.kind != "folder":
            return
        self.covered[name].add(record.path)
        declared, problems = self._declared()
        for key, cause, detail in problems:
            self.findings[name].append((key, f"{cause}: {detail}"))
        approved = record.metadata.get("fields") or {}
        for field, rule in declared.items():
            stored = holder.get(field)
            stored = None if stored is None else str(stored)
            if rule["required"] and not stored:
                self.findings[name].append((record.path, f"{record.label}: the Studio requires {field}; the marker "
                                                         "holds none"))
            elif stored and rule["values"] is not None and stored not in rule["values"]:
                self.findings[name].append((record.path, f"{record.label}: the marker's {field} is {_shown(stored)}, "
                                                         f"not one of {', '.join(rule['values'])}"))
            if approved.get(field) != stored and (approved.get(field) or stored):
                self.findings[name].append((record.path, f"{record.label}: the marker's {field} is {_shown(stored)}; "
                                                         f"the approved record says {_shown(approved.get(field))}"))

    def check_contact(self, record, holder, entry) -> None:
        """AC11 over the stored text: each copy's description, tags, relation notes and declared folder fields through
        the shared scan (the manifest side's own key list, import_manifest.authored_texts); an email or phone is an
        ERROR naming the copy and the field, a bare digit run or an address shape a WARN; details stay masked."""
        name = "contact-scan"
        self.covered[name].add(record.path)
        declared, _problems = self._declared()
        holder_name = "marker" if record.kind == "folder" else "sidecar"
        entry_name = "mirror" if record.kind == "folder" else "entry"
        for copy, front in ((holder_name, holder), (entry_name, entry)):
            if not front:
                continue
            raw = dict(front)
            if record.kind == "folder":
                raw["relations"] = front.get("relationships")
            context = types.SimpleNamespace(vocabulary=declared)
            for key, text in import_manifest.authored_texts(context, raw, record.kind):
                for grade, _path, message in personal_contact.scan_text(
                        str(text), key, email_rule=import_manifest.CONTACT_EMAIL_RULE):
                    where = name if grade == personal_contact.ERROR else name + ":warn"
                    self.findings.setdefault(where, []).append(
                        (record.path, f"{record.label}: the {copy}'s {message}"))

    def check_seal(self) -> None:
        name = "seal-intact"
        for surface in (index_surfaces.CURRENT_INDEX_NAME, index_surfaces.ARCHIVE_INDEX_NAME):
            self.covered[name].add(f"vault/{surface}")
            try:
                index_surfaces.read_jsonl_strict(self.studio_root / "vault" / surface)
            except Exception as exc:  # noqa: BLE001 -- every refusal of the seal is reported
                self.findings[name].append((f"vault/{surface}", f"the seal check refuses vault/{surface}: "
                                                                f"{' '.join(str(exc).split())[:400]}"))

    # -- the run ----------------------------------------------------------------- #

    def run(self) -> int:
        if self.manifest_path is not None:
            receipt, records, refusals = self._from_manifest()
            if refusals:
                for refusal in refusals:
                    self.say(self.refusal_line(refusal))
                self.say(f"verify: refused: {len(refusals)} refusal(s); the manifest cannot be read for verify")
                return EXIT_FAIL
            source = "manifest"
        else:
            receipt = import_manifest.Receipt(self.studio_root, self.run_id)
            if not receipt.directory.is_dir():
                self.say(f"verify: refused: no receipt at {import_manifest.RECEIPTS_RELPATH}/{self.run_id}")
                return EXIT_FAIL
            if receipt.problems:
                for problem in receipt.problems:
                    self.say(f"REFUSED: receipt key {import_manifest.RECEIPTS_RELPATH}/{self.run_id}: "
                             f"receipt-unreadable: {problem}")
                return EXIT_FAIL
            records = self._approved_records(receipt)
            source = "receipt"
            for name in ("entry-is-imported", "manifest-is-applied"):
                self.status_override[name] = "not-applicable"
                self.evidence[name].append("the receipt form: the approved record is the receipt's; no manifest read")
        self.covered["run-is-complete"].add(receipt.run)
        if not receipt.baseline_exists:
            self.findings["run-is-complete"].append((receipt.run, f"run {receipt.run} has no baseline.json: it has "
                                                                  "never completed"))
        for record in records:
            holder, entry, row = self._copies(record)
            self.check_metadata(record, holder, entry, row)
            self.check_source(record)
            self.check_pair(record, holder, entry)
            self.check_row(record, entry, row)
            self.check_sqlite(record, entry)
            self.check_edges(record)
            self.check_chain(record)
            self.check_decisions(record, holder, entry, row, receipt)
            self.check_legacy(record, receipt)
            self.check_folder_fields(record, holder)
            self.check_contact(record, holder, entry)
        self.evidence["contact-scan"].append("each record's sidecar or marker and entry or mirror: description, tags, "
                                             "relation notes and declared fields, through lib/personal_contact")
        declared, _problems = self._declared()
        self.evidence["folder-vocabulary"].append(
            f"each folder record's marker against the Studio's {len(declared)} declared field(s)" if declared else
            "the Studio declares no folder fields (each folder record was checked against none)")
        seen = self.legacy_seen
        self.evidence["legacy-disposition"].append(
            f"{seen} record(s) of the run carry a legacy identity, each held to its disposition, its retained bytes "
            "and the index" if seen else "no record of the run carries a legacy identity (each record was checked)")
        self.check_created_folders(receipt, records)
        self.check_ingest(records)
        self.check_seal()
        return self._report(receipt, records, source)

    def _report(self, receipt, records, source) -> int:
        checks = []
        errors = warnings = 0
        for name, severity in CHECKS:
            findings = sorted(set(self.findings[name]))
            warn = sorted(set(self.findings.get(name + ":warn", [])))
            if name in NOT_BUILT:
                status, evidence = "not-built", [NOT_BUILT[name]]
            elif name in self.status_override:
                status, evidence = self.status_override[name], list(self.evidence[name])
            else:
                status = "fail" if findings else ("warn" if warn else "pass")
                evidence = list(self.evidence[name])
            if status == "fail" and severity == ERROR:
                errors += len(findings)
            warnings += len(warn)
            checks.append({"id": name, "severity": severity if status != "warn" else WARN, "status": status,
                           "covered": sorted(self.covered[name]), "evidence": evidence,
                           "findings": [{"path": path, "detail": detail} for path, detail in findings + warn]})
        history = {record.path: record.history for record in records if record.kind == "file"}
        checked = len(records)
        verdict = "fail" if errors else "pass"
        if checked == 0:
            verdict = "refused"
        report = {"verify": {"form": source, "run": receipt.run, "tool": import_apply.TOOL_NAME,
                             "tool_version": import_apply.TOOL_VERSION},
                  "entries_checked": checked, "errors": errors, "warnings": warnings, "verdict": verdict,
                  "checks": checks, "history": history}
        self.say(json.dumps(report, sort_keys=True, ensure_ascii=False))
        for check in checks:
            if check["status"] in ("fail", "warn", "not-built"):
                self.say(f"verify: {check['status']:<9} {check['id']}: "
                         + ("; ".join(item["detail"] for item in check["findings"]) or check["evidence"][0]))
        for path, item in sorted(history.items()):
            if len(item["plain_sha256"]) > 1 or len(item["expected_sha256"]) > 1:
                self.say(f"verify: history {path}: plain sha256 {' then '.join(map(str, item['plain_sha256']))}; "
                         f"expected sha256 {' then '.join(map(str, item['expected_sha256']))}")
        if verdict == "refused":
            self.say(f"verify: refused: no entry was checked (run {receipt.run}); zero checked is never a pass")
        else:
            self.say(f"verify: {verdict}: {checked} entries checked, {errors} error(s), {warnings} warning(s); "
                     "nothing was written")
        return EXIT_PASS if verdict == "pass" else EXIT_FAIL


def _distinct(values) -> list:
    """The values in order, a repeat of the one before dropped (a history of changes, not of lines)."""
    out = []
    for value in values:
        if not out or out[-1] != value:
            out.append(value)
    return out
