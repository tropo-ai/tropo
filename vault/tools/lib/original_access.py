"""Shared original ownership and viewer decision, used by evidence and scoped body readers.

Ownership discovery is moved unchanged from the independently tested evidence route.
Unscoped maintenance readers remain explicit callers of their existing interface.
"""
from dataclasses import dataclass
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import unicodedata
from typing import Optional
from lib import governed_path

SF_DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)

@dataclass(frozen=True)
class Owners:
    """The uids a file belongs to, and whether some owner could not be known (which withholds it)."""

    uids: frozenset = frozenset()
    unknown: bool = False


NOBODY = Owners()
UNKNOWN = Owners(unknown=True)
_INDEXERS: dict = {}


def _indexer(studio_root):
    """The Studio's own indexer (vault/tools/tropo-rebuild-index.py), loaded once: its frontmatter cut, its scalar
    reader and its key scanner are the identity rule every index row was made by. None when it cannot be loaded."""
    path = Path(studio_root) / "vault" / "tools" / "tropo-rebuild-index.py"
    key = str(path)
    if key not in _INDEXERS:
        module = None
        try:
            spec = importlib.util.spec_from_file_location("tropo_rebuild_index_evidence_identity", path)
            if spec is not None and spec.loader is not None:
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                for name in ("split_frontmatter", "get_scalar", "get_all_top_level_keys",
                             "_parser_canonical_derivation_bytes", "_uses_parser_body_normalization",
                             "split_py_docstring_frontmatter", "split_json_tropo_metadata"):
                    if not callable(getattr(module, name, None)):
                        module = None
                        break
        except Exception:  # noqa: BLE001 - an indexer that cannot be loaded leaves every identity unknown
            module = None
        _INDEXERS[key] = module
    return _INDEXERS[key]


def _universal(raw: bytes) -> str:
    """The text as `Path.read_text(encoding="utf-8", errors="replace")` gives it (universal newlines): how the
    indexer's strict verdict and its tool family read a file."""
    return io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="replace", newline=None).read()


def _indexer_claims(indexer, path: Path, raw: bytes) -> tuple:
    """(uids, unknown) as the indexer reads the file: `process_file`'s cut of its canonical bytes and `get_scalar`
    (with `process_tool_file`'s docstring and JSON cuts for a .py or .json file), then the strict reader its verdict
    uses (lib/roadmap). Every non-empty uid either reads is a claim. A uid key a reader sees but cannot read as a
    uid leaves the owner unknown."""
    claims, unknown = set(), False
    try:
        text = indexer._parser_canonical_derivation_bytes(path, raw).decode("utf-8", errors="replace")
        universal = _universal(raw)
        cuts = [indexer.split_frontmatter(text)]
        suffix = path.suffix.lower()
        if suffix == ".py":
            cuts.append(indexer.split_py_docstring_frontmatter(universal))
        elif suffix == ".json":
            cuts.append(indexer.split_json_tropo_metadata(universal))
    except Exception:  # noqa: BLE001 - a file the indexer's reader cannot cut has an unknown owner
        return claims, True
    for front in cuts:
        if front is None:
            continue
        value = indexer.get_scalar(front, "uid")
        if value:
            claims.add(value)
        elif "uid" in indexer.get_all_top_level_keys(front):
            unknown = True  # an empty uid key names no one, and no one is not nobody
    from lib import roadmap
    try:
        front = roadmap.frontmatter_slice(universal)
    except roadmap.UnreadableRoadmap:
        front = None
    if front is not None:
        try:
            data = roadmap.parse_frontmatter_slice(front)
        except roadmap.UnreadableRoadmap:
            if "uid" in indexer.get_all_top_level_keys(front):
                unknown = True  # a uid key the strict reader cannot parse: its owner is unknown
        else:
            value = data.get("uid", "")
            if isinstance(value, str) and value:
                claims.add(value)
            elif isinstance(value, int) and not isinstance(value, bool) and claims:
                pass  # `uid: 12641852` is a number to YAML: the uid is the text the indexer read (f01540e9c045)
            elif "uid" in data:
                unknown = True  # null, a list or a mapping is no uid
    return claims, unknown


def _not_to_open(status) -> Optional[Owners]:
    """The one placeholder guard before this tool opens any file to learn whose it is: UNKNOWN for a cloud
    placeholder (opening it downloads it), NOBODY for anything that is not a regular file, None to go on."""
    if getattr(status, "st_flags", 0) & SF_DATALESS:
        return UNKNOWN
    if not stat.S_ISREG(status.st_mode):
        return NOBODY
    return None


def file_identity(studio_root, path, status=None) -> Owners:
    """Every uid a file's own frontmatter declares, as the Studio's readers read it: the indexer's (`_indexer_claims`)
    and the landed resolver's (`lib.governed_path._frontmatter_uid`, the reader resolve_governed_path and Stage C
    use). The file name is not read here. Never opens a cloud placeholder: the landed guard (SF_DATALESS) runs on
    the stat before any read, and a placeholder's owner is unknown. A file that is not there, or is not a regular
    file, declares nothing."""
    path = Path(path)
    if status is None:
        try:
            status = os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            return NOBODY
        except (OSError, ValueError):
            return UNKNOWN
    closed = _not_to_open(status)
    if closed is not None:
        return closed
    indexer = _indexer(studio_root)
    if indexer is None:
        return UNKNOWN
    # A frontmatter starts at byte 0 with `---` for every reader; only the tool family's docstring and JSON cuts,
    # and the navblock clean the indexer applies to vault/files/*.md, need the whole file before that is known.
    whole = path.suffix.lower() in (".py", ".json") or indexer._uses_parser_body_normalization(path)
    try:
        with open(path, "rb") as handle:
            raw = handle.read(3)
            if raw != b"---" and not whole:
                return NOBODY
            raw += handle.read()
    except OSError:
        return UNKNOWN
    claims, unknown = _indexer_claims(indexer, path, raw)
    try:
        declared = governed_path._frontmatter_uid(path)
    except governed_path.FrontmatterTooLong:
        unknown = True  # an identity too long to read is unknown, never absent
    else:
        if declared:
            claims.add(declared)
    return Owners(frozenset(claims), unknown)


def _studio_path(studio_root, value) -> Optional[Path]:
    """A recorded path as the landed reader resolves it: `~` expanded, a relative path under the Studio."""
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else Path(studio_root) / path


def _jsonl_rows(path: Path, *, missing_ok: bool = False) -> list:
    try:
        handle = path.open(encoding="utf-8")
    except FileNotFoundError:
        if missing_ok:
            return []
        raise
    rows = []
    with handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def index_rows(studio_root) -> list:
    """Every row of the Studio's current index (vault/00-index.jsonl). Only current rows own: an archived row is
    history, and the current record is the person's present decision about a file's audience. Raises OSError when
    the index cannot be read."""
    return _jsonl_rows(Path(studio_root) / "vault" / "00-index.jsonl")


#: A recorded field that names an import's original.
ORIGINAL_KEYS = ("source_path", "original_path")


def _sidecar_relative(sidecar: Path, value) -> Optional[Path]:
    """A sidecar's spelling of its original (`../<name>`), resolved as the walker and the folder tools resolve it:
    against the sidecar's own folder (`sidecar.parent / source_path`), lexically, so a missing folder still names it."""
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else Path(os.path.normpath(sidecar.parent / path))


def _frontmatter_scalars(studio_root, path: Path, keys) -> dict:
    """{key: value} of a small governed file's top-level scalars, as the indexer reads them. A file that is not
    there, is not regular, or is a cloud placeholder (never opened) gives nothing."""
    try:
        status = os.stat(path)
    except (OSError, ValueError):
        return {}
    if _not_to_open(status) is not None:
        return {}
    indexer = _indexer(studio_root)
    if indexer is None:
        return {}
    try:
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return {}
    front = indexer.split_frontmatter(text)
    if front is None:
        return {}
    return {key: indexer.get_scalar(front, key) for key in keys}


def same_file_map(studio_root, rows) -> dict:
    """{(st_dev, st_ino): {"records", "imports", "names", "unknown"}} over the current `rows`: the uids whose own
    file it is (the row's `path`), the uids it is the original of, every path the index knows it by, and whether one
    of those owners could not be known.

    An import's original is known by every name its row gives it (G1): `source_path` and `original_path` as the
    landed reader resolves them (absolute, `~`, or Studio-relative), and, for a row that names its sidecar
    (`source_sidecar`), the same fields resolved against that sidecar's folder, which is how a sidecar spells them
    (`../<name>`), and the sidecar's own `source_path` and `original_path`. (The indexer never makes a row of a
    sidecar itself: tropo-rebuild-index.py skips every `*.tropo.md`.) The sidecar's declared uid owns the file too. Whatever the row's type. One stat per name; only
    a named sidecar is opened, after the placeholder guard."""
    root = Path(studio_root)
    table: dict = {}

    def entry_of(path: Optional[Path]):
        if path is None:
            return None
        try:
            status = os.stat(path)
        except (OSError, ValueError):
            return None  # nothing is there to be the same file
        entry = table.setdefault((status.st_dev, status.st_ino),
                                 {"records": set(), "imports": set(), "names": set(), "unknown": False})
        entry["names"].add(path)
        return entry

    def add(value, uid: str, kind: str) -> None:
        entry = entry_of(_studio_path(root, value))
        if entry is not None:
            entry[kind].add(uid)

    for row in rows:
        uid = row.get("uid") if isinstance(row, dict) else None
        if not isinstance(uid, str) or not uid:
            continue
        add(row.get("path"), uid, "records")
        names = [_studio_path(root, row.get(key)) for key in ORIGINAL_KEYS]
        owners, unknown = {uid}, False
        sidecar = _studio_path(root, row.get("source_sidecar"))
        if sidecar is not None:
            names += [_sidecar_relative(sidecar, row.get(key)) for key in ORIGINAL_KEYS]
            fields = _frontmatter_scalars(root, sidecar, ORIGINAL_KEYS)
            names += [_sidecar_relative(sidecar, fields.get("source_path")),
                      _studio_path(root, fields.get("original_path"))]
            paired = file_identity(root, sidecar)
            owners |= paired.uids
            unknown = unknown or paired.unknown
        for name in {path for path in names if path is not None}:
            entry = entry_of(name)
            if entry is not None:  # every name the row gives its original carries the row's owners
                entry["imports"].update(owners)
                entry["unknown"] = entry["unknown"] or unknown
    return table


def _archived_names(studio_root, status, archived) -> set:
    """The names rows of the archive index (vault/00-archive-index.jsonl) give the file `status` describes: their
    `path`, `source_path` and `original_path` that are that same file. Names only: an archived row owns nothing (G2).
    `archived` is those rows, a callable that returns them, or None to read them here; an absent archive index has
    none. Raises OSError or ValueError when the archive index is there but cannot be read."""
    if archived is None:
        rows = _jsonl_rows(Path(studio_root) / "vault" / "00-archive-index.jsonl", missing_ok=True)
    else:
        rows = archived() if callable(archived) else archived
    names = set()
    for row in rows:
        for key in ("path", *ORIGINAL_KEYS):
            name = _studio_path(studio_root, row.get(key))
            if name is None:
                continue
            try:
                other = os.stat(name)
            except (OSError, ValueError):
                continue  # nothing is there to be the same file
            if (other.st_dev, other.st_ino) == (status.st_dev, status.st_ino):
                names.add(name)
    return names


def _every_link_known(names, links: int) -> bool:
    """True when `names` account for every one of a file's `links` hard links, never counting one link twice.

    Each name is resolved (symlinks followed) and keyed by its folder's (st_dev, st_ino) and its base name,
    NFC-normalized and case-folded, so a letter-case variant, a symlink and a firmlink spelling of one link are one
    key. Folding can only merge two names into one key, never split one link into two, so the count can only come
    out low, and a low count leaves the owner unknown: the safe side. A count above `links` (which keying should
    never give) is unknown too, and so is a name whose folder cannot be read. Nothing is listed or searched: only the
    names the index gives are counted (Argus and Metis,
    evt_3de66338db051fc4_00000639, evt_18a966e2925916eb_00002342)."""
    keys = set()
    for name in names:
        real = Path(os.path.realpath(name))
        try:
            folder = os.stat(real.parent)
        except (OSError, ValueError):
            return False
        keys.add((folder.st_dev, folder.st_ino, unicodedata.normalize("NFC", real.name).casefold()))
    return len(keys) == links


def original_owners(studio_root, import_uid: str, original_path, rows=None, *, same_file=None,
                    archived=None) -> Owners:
    """Every record an imported record's original belongs to, other than the import itself, wherever the file lives
    and however its path is spelled; or unknown. Self-contained: it reads `studio_root`'s index (or the given index
    `rows`, or a `same_file_map` already built from them) and the files themselves, and nothing else.

    The owners of the file the path names:
      1. the uids its own frontmatter declares (`file_identity`: the indexer's own reader, its strict reader, and
         the resolver's reader);
      2. its pair's companion sidecar (`lib.pair_move.sidecar`), read the same way as 1, under every name the file
         has: the path as given, its real path, and every path the index knows the same file by;
      3. every current record whose own file is the same file (st_dev, st_ino);
      4. every current row that names the same file as its original, by any name it gives it (`same_file_map`),
         and the uid that row's sidecar declares.
    A bare anchored file name owns nothing (Argus's ruling at 24080f531a): a name is not an identity, and another
    name for the file is never indexed. Only current rows own (G2). A file with more than one hard link is known
    only when every link is a name the index gives it (`_every_link_known`: the path as given, the names the
    same-file map holds, and the names rows of the archive index give it, which own nothing); otherwise its owner is
    unknown, since a link no row names may sit beside a companion naming a hidden record. Nothing is listed or
    searched for other names (`archived`: the archive's rows, a callable that returns them, or None to read them
    here only when the file has more than one link). A path where nothing is has no owner (there is
    nothing to show). Nothing here opens a cloud placeholder: identity is read only after the landed SF_DATALESS
    guard, and a placeholder's owner is unknown; a caller runs the placeholder guard first, as the landed reader
    does (`is_placeholder`), so a placeholder refuses as it always has."""
    root = Path(studio_root)
    path = _studio_path(root, os.fspath(original_path))
    if path is None:
        return NOBODY
    try:
        status = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return NOBODY
    except (OSError, ValueError):
        return UNKNOWN
    if same_file is None:
        try:
            same_file = same_file_map(root, index_rows(root) if rows is None else rows)
        except (OSError, ValueError):
            return UNKNOWN
    known = same_file.get((status.st_dev, status.st_ino), {})
    content = file_identity(root, path, status)
    uids, unknown = set(content.uids), content.unknown or known.get("unknown", False)
    uids |= known.get("records", set())
    uids |= known.get("imports", set())
    names = {path, Path(os.path.realpath(path)), *known.get("names", ())}
    if status.st_nlink > 1:
        # A file with more than one link reads only when every link is a name the index gives, current or archived,
        # and the companions of all those names are consulted below; otherwise its owner is unknown. A file with
        # one name takes no step here (the archive index is not even read).
        try:
            names |= _archived_names(root, status, archived)
        except (OSError, ValueError):
            unknown = True
        if not _every_link_known(names, status.st_nlink):
            unknown = True
    from lib import pair_move  # the pair's companion rule
    # A name may be a symlink: counting follows it, so the companion beside the name it points at is evidence too.
    for name in sorted(names | {Path(os.path.realpath(name)) for name in names}):
        paired = file_identity(root, pair_move.sidecar(name))
        uids |= paired.uids
        unknown = unknown or paired.unknown
    uids.discard(import_uid)
    return Owners(frozenset(uids), unknown)


def is_placeholder(path) -> bool:
    """True when the file a path names is a cloud placeholder (the landed SF_DATALESS guard, on the stat alone)."""
    try:
        return bool(getattr(os.stat(path), "st_flags", 0) & SF_DATALESS)
    except (OSError, ValueError):
        return False


class OriginalAccess:
    """Request-local ownership facts; every admission rechecks the current viewer."""
    def __init__(self, root, visible, rows=None):
        self.root = Path(root)
        self.visible = visible
        self._rows_source = rows
        self._rows = None
        self._same_file = None
        self._same_file_built = False
        self._owners = {}
        self._archived = None

    def rows(self):
        if self._rows is None:
            values = self._rows_source() if callable(self._rows_source) else self._rows_source
            if values is None:
                values = index_rows(self.root)
            self._rows = values if isinstance(values, dict) else {
                row['uid']: row for row in values if isinstance(row.get('uid'), str)}
        return self._rows

    def same_file(self) -> Optional[dict]:
        """The same-file map over every current row (`same_file_map`), built once per run and only when an import's
        original is judged; None when the index cannot be read (every owner is then unknown)."""
        if not self._same_file_built:
            self._same_file_built = True
            try:
                self._same_file = same_file_map(self.root, index_rows(self.root))
            except (OSError, ValueError):
                self._same_file = None
        return self._same_file

    def archived_rows(self) -> list:
        """vault/00-archive-index.jsonl, read once per run and only when a file with more than one link is judged
        (an absent one is empty; one that cannot be read raises, and that file's owner is unknown)."""
        if self._archived is None:
            self._archived = _jsonl_rows(self.root / "vault" / "00-archive-index.jsonl", missing_ok=True)
        return self._archived

    def owners(self, uid: str, original: str) -> "Owners":
        """`original_owners` for this import, once per run."""
        key = (uid, original)
        if key not in self._owners:
            same = self.same_file()
            self._owners[key] = UNKNOWN if same is None else original_owners(self.root, uid, original, same_file=same,
                                                                             archived=self.archived_rows)
        return self._owners[key]

    def original_withheld(self, uid: str, original: Optional[str]) -> bool:
        """True unless every record an import's original belongs to, other than the import, is a current record this
        viewer may see. The owners are `original_owners`'s, wherever the file lives; an owner that cannot be known
        withholds it."""
        if original is None:
            return False
        if is_placeholder(original):
            return False  # the placeholder guard runs first: the landed reader refuses it, a picture shows its wrapper
        found = self.owners(uid, original)
        if found.unknown:
            return True
        owners = set(found.uids)
        if not owners:
            return False
        rows = self.rows()
        current = {owner for owner in owners if owner in rows}
        return current != owners or not owners <= self.visible(current)


    def withheld(self, uid, row):
        if row.get('type') != 'external-artifact':
            return False
        original = next((_studio_path(self.root, row.get(key)) for key in ORIGINAL_KEYS
                         if isinstance(row.get(key), str) and row[key].strip()), None)
        if original is None:
            return False
        if uid not in self.visible((uid,)):
            return True
        try:
            return self.original_withheld(uid, str(original) if original is not None else None)
        except (OSError, ValueError):
            return True


def for_viewer(root, projection, viewer):
    """Bind the existing total viewer policy; a failed decision never admits text."""
    def visible(uids):
        result = projection.filter_visible_uids(tuple(uids), viewer)
        return set(result.value) if result.ok else set()
    return OriginalAccess(root, visible)
