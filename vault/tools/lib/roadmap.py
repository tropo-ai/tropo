"""The one roadmap reader: populations, normalization, selection, predicates.

R1 development contract `f015bc9a82a5` §2, and roadmap capsule `f0152eaf5662`
governance rules 1, 3, 4, 5, 7 and 11. The contract's binding sentence is:

    "lib/roadmap.py owns ROADMAP_TYPES, normalize_release, active-roadmap
    selection, source resolution, closed/protected predicates and drift. Do
    not duplicate these populations across render/status/groom."

So grooming, rendering and Studio status all import from here. A private copy
of the work-type list or the release-spelling rule in any consumer is the
defect this module exists to prevent -- one fact, three readers, two updated.

Nothing here writes, mints, emits, or mutates. Warnings are RETURNED as data
rather than printed, so the same call is usable from a CLI that prints, a
renderer that shows a banner, and a status helper the contract forbids from
changing exit status. A reader that printed would force its presentation on
all three.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from lib import fast_yaml
from lib.governed_path import frontmatter_text, resolve_governed_path

#: The eligible placement population. Capsule f0152eaf5662, placement-row
#: `record` constraint. Consumers must not keep a private copy of this list.
ROADMAP_TYPES = ("task", "design-brief", "dev-spec", "design-spec", "test-spec")

#: The one bucket that always sorts last, whatever else is declared.
LATER = "later"

#: Row judgment vocabulary. `tier` is the row's SOLE judgment field -- adding a
#: second one requires a ruling (capsule §Placement rows).
TIERS = ("core", "extended")
SIZES = ("S", "M", "L")
_SIZE_WORDS = {"small": "S", "medium": "M", "large": "L"}

#: Terminal work. A closed placed record stays visible with its truthful
#: outcome (capsule rule 7); it is not drift and not built work.
#: Re-exported from lib/open_work.py -- the one declared source (task
#: f0154d5d9753, argus-a184 2026-09-18). Being open is not a roadmap concept, so
#: the definition moved out; this name stays so roadmap's own callers are
#: untouched. Do not redefine it here: a second literal is the defect the move
#: was made to remove.
from lib.open_work import CLOSED_STATUSES, is_closed  # noqa: F401

#: A dev-spec at either of these keeps its bytes through every placement
#: gesture (capsule rule 7).
PROTECTED_DEV_SPEC_STATUSES = frozenset({"locked", "done"})

_NUMERIC_RELEASE = re.compile(r"^\d+(?:\.\d+){0,2}$")


# --------------------------------------------------------------------------
# Normalization -- capsule rule 4, contract §2
# --------------------------------------------------------------------------

def normalize_release(value: object) -> tuple[str, bool]:
    """Return ``(normalized, is_numeric)`` for one release spelling.

    The rule, exactly as the capsule states it: trim outer whitespace; on
    parseable numeric input remove ONE leading ``v``/``V`` and pad one or two
    numeric components to three; casefold ``later``; preserve unknown
    nonnumeric spelling after the outer trim.

    ``is_numeric`` is False for ``later`` and for preserved unknown spellings.
    Callers use it to decide sorting and whether to warn -- this function does
    not warn, because the same input is a warning at groom time and simply a
    named bucket at render time.

    Only ONE leading v is stripped: "vv1.2" is not a version, it is an unknown
    bucket whose spelling the Studio chose, and rewriting it would be this
    module inventing intent.
    """

    if value is None:
        return "", False
    text = str(value).strip()
    if not text:
        return "", False

    if text.casefold() == LATER:
        return LATER, False

    candidate = text[1:] if text[:1] in ("v", "V") else text
    if not _NUMERIC_RELEASE.match(candidate):
        # Unknown, nonnumeric: preserved verbatim after the outer trim.
        return text, False

    parts = candidate.split(".")
    parts += ["0"] * (3 - len(parts))
    return ".".join(parts), True


def _numeric_tuple(normalized: str) -> tuple[int, ...]:
    return tuple(int(p) for p in normalized.split("."))


def sorted_horizon(releases: list) -> list["Release"]:
    """Return horizon entries in display order without losing declared order.

    Declared order is preserved in each entry's ``declared_index``; this only
    decides presentation. The underlying source list is never reordered
    (capsule rule 3: "Order belongs to the source").
    """

    def key(entry: "Release"):
        if entry.normalized == LATER:
            return (2, (), entry.declared_index)
        if entry.is_numeric:
            return (0, _numeric_tuple(entry.normalized), entry.declared_index)
        return (1, (), entry.declared_index)

    return sorted(releases, key=key)


def normalize_size(value: object) -> tuple[str | None, bool]:
    """Return ``(size, recognized)``. ``small/medium/large`` fold to S/M/L.

    An unrecognized size is preserved and flagged, never dropped and never
    corrected: planning-value drift is advisory forever (capsule rule 9), so
    the reader's job is to report it, not to repair it.
    """

    if value is None:
        return None, True
    text = str(value).strip()
    if not text:
        return None, True
    folded = _SIZE_WORDS.get(text.casefold())
    if folded:
        return folded, True
    upper = text.upper()
    if upper in SIZES:
        return upper, True
    return text, False


# --------------------------------------------------------------------------
# The roadmap document
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Release:
    version: str            # raw, as declared
    normalized: str
    is_numeric: bool
    declared_index: int
    theme: str | None = None
    auto_added: bool = False

    @property
    def prunable_when_empty(self) -> bool:
        """Only an UNTHEMED auto-added entry may vanish when its last row goes.

        Capsule rule 5. A themed entry, or one a person declared, is a
        statement about the Studio's intent and survives being empty -- "empty
        horizons tell the truth".
        """
        return self.auto_added and not (self.theme or "").strip()


@dataclass(frozen=True)
class Row:
    record: str
    release: str            # raw, as declared
    normalized_release: str
    release_is_numeric: bool
    tier: str = "core"
    builder: str | None = None
    size: str | None = None
    size_recognized: bool = True
    note: str | None = None
    source_index: int = 0


@dataclass
class Roadmap:
    uid: str
    path: Path
    title: str
    owner: str | None
    status: str
    state: str
    releases: list[Release] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def horizon_versions(self) -> set[str]:
        return {r.normalized for r in self.releases}

    def rows_for(self, normalized_release: str) -> list[Row]:
        """Rows in SOURCE order -- never re-sorted (capsule rule 3)."""
        return [r for r in self.rows if r.normalized_release == normalized_release]


class UnreadableRoadmap(Exception):
    """A roadmap source exists but cannot be parsed.

    Raised rather than swallowed: capsule rule 1 says an unreadable map is
    reported, never silently replaced with an empty map. An empty roadmap and
    a broken one are different facts and must never render the same.
    """


def frontmatter_slice(text: str) -> str:
    """The text between the opening fence and the first closing `\\n---`: exactly what is handed to the YAML
    parser. Raises UnreadableRoadmap when there is none. The ONE place this cut is made: the strict reader
    (`_split_frontmatter`) and the index's recorded verdict (`lib/frontmatter_verdict`, task f01565bfd042)
    both call it, so the bytes a verdict is taken on and the bytes a reader parses cannot differ."""
    if not text.startswith("---"):
        raise UnreadableRoadmap("no YAML frontmatter")
    end = text.find("\n---", 3)
    if end == -1:
        raise UnreadableRoadmap("unterminated YAML frontmatter")
    return text[3:end]


def parse_frontmatter_slice(front: str) -> dict:
    """The strict parse of a slice `frontmatter_slice` returned: a mapping, or UnreadableRoadmap."""
    try:
        data = fast_yaml.safe_load(front)
    except Exception as exc:  # noqa: BLE001 - loader dialect varies by backend
        # Every malformed shape becomes the ONE reported failure. Letting a
        # parser exception escape would take down whichever consumer asked --
        # a broken roadmap must be reported, not fatal, and above all not
        # silently empty (capsule f0152eaf5662 rule 1).
        raise UnreadableRoadmap(f"invalid YAML frontmatter: {exc}") from exc
    if not isinstance(data, dict):
        raise UnreadableRoadmap("frontmatter is not a mapping")
    return data


def _split_frontmatter(text: str) -> dict:
    """The strict reader: cut (`frontmatter_slice`), then parse (`parse_frontmatter_slice`). Unchanged in
    behaviour and in the messages it raises."""
    return parse_frontmatter_slice(frontmatter_slice(text))


def load_roadmap(path: Path) -> Roadmap:
    """Parse one roadmap source. Raises UnreadableRoadmap on any bad shape."""

    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise UnreadableRoadmap(f"cannot read {path}: {exc}") from exc

    fm = _split_frontmatter(text)
    warnings: list[str] = []

    releases: list[Release] = []
    for i, raw in enumerate(fm.get("releases") or []):
        if not isinstance(raw, dict):
            warnings.append(f"release entry {i} is not a mapping; skipped")
            continue
        version = str(raw.get("version", "")).strip()
        normalized, is_numeric = normalize_release(version)
        if not normalized:
            warnings.append(f"release entry {i} has no version; skipped")
            continue
        if not is_numeric and normalized != LATER:
            # invalid-release-number, WARN, no ratchet (capsule §Validation)
            warnings.append(
                f"release {version!r} does not normalize as a numeric release "
                f"or {LATER!r}; its text and declaration order are preserved"
            )
        releases.append(Release(
            version=version, normalized=normalized, is_numeric=is_numeric,
            declared_index=i, theme=raw.get("theme"),
            auto_added=bool(raw.get("auto_added", False)),
        ))

    horizon = {r.normalized for r in releases}
    rows: list[Row] = []
    for i, raw in enumerate(fm.get("rows") or []):
        if not isinstance(raw, dict):
            warnings.append(f"row {i} is not a mapping; skipped")
            continue
        record = str(raw.get("record", "")).strip()
        if not record:
            warnings.append(f"row {i} has no record UID; skipped")
            continue
        normalized, is_numeric = normalize_release(raw.get("release"))
        if normalized and normalized not in horizon:
            # row-outside-horizon, WARN, no ratchet
            warnings.append(
                f"row {record} names release {normalized!r}, which is not on "
                f"the declared horizon"
            )
        tier = str(raw.get("tier") or "core").strip().casefold() or "core"
        if tier not in TIERS:
            warnings.append(f"row {record} has unknown tier {tier!r}")
        size, size_ok = normalize_size(raw.get("size"))
        if not size_ok:
            warnings.append(f"row {record} has unknown size {size!r}")
        rows.append(Row(
            record=record, release=str(raw.get("release", "")).strip(),
            normalized_release=normalized, release_is_numeric=is_numeric,
            tier=tier, builder=raw.get("builder"), size=size,
            size_recognized=size_ok, note=raw.get("note"), source_index=i,
        ))

    status = str(fm.get("status", "")).strip()
    if status and status != "active":
        warnings.append(f"unknown roadmap status {status!r}")

    return Roadmap(
        uid=str(fm.get("uid", "")).strip(),
        path=path,
        title=str(fm.get("title", "")).strip(),
        owner=fm.get("owner"),
        status=status,
        state=str(fm.get("state", "")).strip(),
        releases=releases,
        rows=rows,
        warnings=warnings,
    )


# --------------------------------------------------------------------------
# Active selection -- capsule rule 1
# --------------------------------------------------------------------------

@dataclass
class Selection:
    """The result of asking a Studio for its roadmap.

    ``roadmap`` is None for BOTH "no roadmap" and "the only roadmap is
    unreadable", so callers must read ``unreadable`` before treating None as
    the quiet zero case. Zero is normal and silent; unreadable is neither.
    """

    roadmap: Roadmap | None = None
    others: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unreadable: list[tuple[Path, str]] = field(default_factory=list)

    @property
    def has_roadmap(self) -> bool:
        return self.roadmap is not None


def _governed_homes(studio_root: Path) -> list[Path]:
    root = Path(studio_root)
    return [p for p in (root / "vault" / "files", root / "vault" / "archive") if p.is_dir()]


def find_roadmap_sources(studio_root: Path) -> list[Path]:
    """Every ACTIVE roadmap source, found without needing an index.

    The index is a per-machine, gitignored derivation; a boxed Studio may have
    none at all, and one that is merely stale answers confidently and wrongly.
    Raw source is authoritative here (contract §2), so this scans governed
    homes and reads frontmatter.
    """

    found: list[Path] = []
    for home in _governed_homes(studio_root):
        for candidate in sorted(home.glob("*.md")):
            try:
                head = candidate.read_text(encoding="utf-8", errors="replace")[:4096]
            except OSError:
                continue
            if "type: roadmap" not in head:
                continue
            try:
                fm = _split_frontmatter(
                    candidate.read_text(encoding="utf-8", errors="replace")
                )
            except UnreadableRoadmap:
                found.append(candidate)   # surfaced by select_active_roadmap
                continue
            if str(fm.get("type", "")).strip() != "roadmap":
                continue
            if str(fm.get("state", "active")).strip() != "active":
                continue
            found.append(candidate)
    return found


def select_active_roadmap(studio_root: Path) -> Selection:
    """Pick the Studio's living roadmap, per capsule rule 1.

    Zero active maps is NORMAL and quiet. Multiple warn, and the winner is the
    newest actual source modification time with ties broken by canonical
    relative path -- a deterministic rule, so two machines reading one tree
    choose the same file. The losers are named with the `state: archived` cure
    rather than silently ignored.
    """

    selection = Selection()
    candidates = find_roadmap_sources(studio_root)

    parsed: list[Roadmap] = []
    for path in candidates:
        try:
            parsed.append(load_roadmap(path))
        except UnreadableRoadmap as exc:
            selection.unreadable.append((path, str(exc)))
            selection.warnings.append(
                f"roadmap source {path} could not be read ({exc}); it is NOT "
                f"being treated as empty"
            )

    if not parsed:
        return selection

    root = Path(studio_root)

    def rank(rm: Roadmap):
        try:
            mtime = rm.path.stat().st_mtime
        except OSError:
            mtime = 0.0
        try:
            rel = str(rm.path.relative_to(root))
        except ValueError:
            rel = str(rm.path)
        return (-mtime, rel)

    parsed.sort(key=rank)
    selection.roadmap = parsed[0]
    selection.others = [rm.path for rm in parsed[1:]]

    if selection.others:
        named = ", ".join(str(p) for p in selection.others)
        selection.warnings.append(
            f"{len(parsed)} active roadmaps; selected {selection.roadmap.path} "
            f"(newest source mtime). Set `state: archived` on: {named}"
        )
    selection.warnings.extend(selection.roadmap.warnings)
    return selection


# --------------------------------------------------------------------------
# Predicates -- capsule rule 7
# --------------------------------------------------------------------------

def _frontmatter_of(path: Path) -> dict:
    try:
        return _split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    except (UnreadableRoadmap, OSError):
        return {}


def release_plan_protected_uids(studio_root: Path) -> set[str]:
    """Every UID cited by ANY release plan's ``dev_spec_uids``.

    Current AND archived plans, because fan-in protection does not lapse when
    a plan is archived: the record it cites is still terminal work whose bytes
    a placement gesture must not touch.
    """

    protected: set[str] = set()
    for home in _governed_homes(studio_root):
        for candidate in home.glob("*.md"):
            # Read to the closing fence (f0151743324e). A 4 KB window skipped the v1.100 plan
            # f015f5b02200, whose `dev_spec_uids` key sits at byte 14,397, so its specs lost
            # their fan-in protection. A block still open at the ceiling raises by name: a
            # protection set is never silently short.
            head = frontmatter_text(candidate)
            if head is None or "dev_spec_uids" not in head:
                continue
            fm = _frontmatter_of(candidate)
            for uid in fm.get("dev_spec_uids") or []:
                if isinstance(uid, str) and uid.strip():
                    protected.add(uid.strip())
    return protected


def is_protected(uid: str, studio_root: Path, *,
                 plan_uids: set[str] | None = None) -> bool:
    """True when a placement gesture must not rewrite this record's label.

    Two independent grounds (capsule rule 7): a dev-spec at `locked` or `done`,
    or membership in any release plan's fan-in. Protection is about the
    RECORD's terminality, never about who is asking.

    ``plan_uids`` is accepted so a caller walking many rows computes the plan
    set once; recomputing it per row would scan every governed file per row.
    """

    uid = (uid or "").strip()
    if not uid:
        return False
    if plan_uids is None:
        plan_uids = release_plan_protected_uids(studio_root)
    if uid in plan_uids:
        return True

    path = resolve_governed_path(uid, Path(studio_root))
    if path is None:
        return False
    fm = _frontmatter_of(path)
    if str(fm.get("type", "")).strip() != "dev-spec":
        return False
    return str(fm.get("status", "")).strip().casefold() in PROTECTED_DEV_SPEC_STATUSES


def resolve_record(uid: str, studio_root: Path) -> Path | None:
    """Resolve a row's record UID to live source, index-free.

    Delegates to the governed resolver, which verifies frontmatter and
    containment rather than trusting a filename -- "Never infer identity
    solely from a filename" (contract §2).
    """

    uid = (uid or "").strip()
    if not uid:
        return None
    try:
        return resolve_governed_path(uid, Path(studio_root))
    except Exception:
        # An ambiguous resolution is a finding for the caller's WARN path, not
        # a reason to take the whole reader down.
        return None


# --------------------------------------------------------------------------
# Drift -- capsule rule 11, four DISTINCT observations
# --------------------------------------------------------------------------

@dataclass
class Drift:
    """Four separate observations. Collapsing them is the reported defect.

    ``protected_divergence`` in particular is INTENTIONAL and must never be
    presented as a broken writer -- the capsule names that confusion directly.
    """

    outside_horizon: list[tuple[str, str]] = field(default_factory=list)
    unplaced_labelled: list[tuple[str, str]] = field(default_factory=list)
    label_mismatch: list[tuple[str, str, str]] = field(default_factory=list)
    protected_divergence: list[tuple[str, str, str]] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.outside_horizon or self.unplaced_labelled
                    or self.label_mismatch or self.protected_divergence)

    def total(self) -> int:
        return (len(self.outside_horizon) + len(self.unplaced_labelled)
                + len(self.label_mismatch) + len(self.protected_divergence))


def open_work(studio_root: Path) -> list[tuple[str, dict, Path]]:
    """Every OPEN record of a placeable type, read from source.

    Lives here rather than in the renderer or the status helper because the
    contract's rule for this module is that no consumer keeps a private work
    population. Two walks that disagree by one predicate are how a board and a
    status line end up reporting different truths about the same Studio.

    A source walk, not an index query: the index is a per-machine, gitignored
    derivation, so a board or an advisory driven by it can silently omit work
    on one machine and not another -- and it must also work in a box with no
    index at all.
    """

    out: list[tuple[str, dict, Path]] = []
    files = Path(studio_root) / "vault" / "files"
    if not files.is_dir():
        return out
    for path in sorted(files.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not text.startswith("---"):
            continue
        try:
            fm = _split_frontmatter(text)
        except UnreadableRoadmap:
            continue
        if str(fm.get("type", "")).strip() not in ROADMAP_TYPES:
            continue
        if is_closed(fm):
            continue
        uid = str(fm.get("uid", "")).strip()
        if uid:
            out.append((uid, fm, path))
    return out


def compute_drift(studio_root: Path, selection: "Selection | None" = None) -> Drift:
    """Four DISTINCT observations, per capsule rule 11.

    Keeping them apart is the whole requirement. Collapsing (c) and (d) would
    report a protected record's intentional divergence as a broken writer, and
    send someone to fix a writer that is behaving exactly as designed.

    Deliberately NOT drift: a closed record placed off the horizon (its
    placement is history, and history does not drift), and unlabelled,
    unplaced work (that is simply ungroomed, and nagging about it would make a
    backlog permanent).
    """

    studio_root = Path(studio_root)
    drift = Drift()
    if selection is None:
        selection = select_active_roadmap(studio_root)
    roadmap = selection.roadmap

    placed = {row.record: row for row in (roadmap.rows if roadmap else [])}
    horizon = roadmap.horizon_versions() if roadmap else set()
    plan_uids = release_plan_protected_uids(studio_root)

    for uid, fm, _path in open_work(studio_root):
        label = str(fm.get("target_release", "") or "").strip()
        normalized_label = normalize_release(label)[0] if label else ""
        row = placed.get(uid)

        if row is None:
            if not label:
                continue                      # ungroomed, not drift
            if normalized_label not in horizon:
                drift.outside_horizon.append((uid, normalized_label))
            else:
                drift.unplaced_labelled.append((uid, normalized_label))
            continue

        if normalized_label == row.normalized_release:
            continue

        if is_protected(uid, studio_root, plan_uids=plan_uids):
            drift.protected_divergence.append(
                (uid, normalized_label or "(none)", row.normalized_release))
        else:
            drift.label_mismatch.append(
                (uid, normalized_label or "(none)", row.normalized_release))

    return drift
