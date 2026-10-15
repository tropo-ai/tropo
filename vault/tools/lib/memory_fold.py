"""memory_fold.py: the post-close memory fold as four gestures the machine holds the rules for.

Dev-spec f0154b0493ed v0.5 (locked), step B; the procedure it mechanises is f01543be8238 §2.

WHY THIS EXISTS. The fold ran as prose. Its rules (fix the boundary first, snapshot first,
compare before replacing, one commit) were followed by hand, by an agent near the end of its
context, often while its successor was already booting. Nothing recorded that a fold published,
nothing stopped an older fold overwriting a newer boundary, and a session that died mid-fold
left no state anyone could read. Here the agent still writes the words; the tool does the rest.

THE FOUR GESTURES
  begin      under the lock: classify any publishing fold, fix N, assign the fold id, supersede an
             older begun fold, write the snapshot create-only, append the `begun` receipt. Then,
             outside the lock, show the unfolded log lines and the publish command.
  publish    under the lock, in one transition: classify first, terminal check, snapshot check,
             monotonic check, section-aware compare-and-swap, frozen prepared fields, links,
             the `publishing` receipt, one atomic replace, the `published` receipt.
  status     read-only, no lock: each fold's recorded state, and for a publishing fold the same
             classification without writing it.
  reconcile  under the lock: classify first, writing receipts only.

THE RULES THIS MODULE HOLDS (the spec's Invariants)
  - Every fold publishes at most once per fold id; a published fold is terminal.
  - Every transition and its receipt happen under one short lock (<memory dir>/.fold.lock),
    never held during boot reads or while the agent writes its draft.
  - The boundary never moves backwards; the tool writes it, whatever the draft says.
  - A missing receipt is never a reason to act again; durable evidence is. When the tool cannot
    tell whether a replace happened, the fold is `unknown`, never guessed.

N, THE BOUNDARY. The number of newline-terminated lines in the agent log at begin. Blank lines
count. A trailing partial line (a writer mid-append) is excluded and reported.

THE FOLD ID. fold:<slug>:<GEN>:<seq>. seq is one more than the highest seq in any receipt of
this generation (whatever its state) or in any snapshot named agent-memory-pre-<GEN>-fold-<n>.md,
so a snapshot an interrupted begin left behind reserves its number (an orphan: never rewritten,
resumed or deleted, and named under skipped_orphans by the next begin).

TEST HOOKS. Read only when TROPO_TEST_FAULTS=1: TROPO_FOLD_FAULT=<point> exits 75 at a named
point (a kill); TROPO_FOLD_PAUSE=<point> with TROPO_FOLD_PAUSE_DIR waits at a named point inside
a critical section until <dir>/<point>.go exists; TROPO_FOLD_NOW=<YYYY-MM-DDTHH:MM:SSZ> fixes the
clock. Points: begin-in-lock, after-allocate-before-snapshot, after-snapshot-before-begun,
after-publishing-before-replace, after-replace-before-published, publish-in-lock.

Built by the Step B sub-builder of talos-t106, 2026-10-05.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from . import fold_receipts, lifecycle_target, memory_surfaces
from .fold_receipts import DEBT_STATES, FOLD_RE, RECEIPTS_NAME, STATES, TERMINAL, folds_of

try:
    import fcntl
except ImportError:  # no fcntl on this host: every writing gesture refuses, by name
    fcntl = None

SCHEMA = "tropo-memory-fold/1"
#: How long begin, publish and reconcile wait for the fold lock before refusing. A holder that never
#: lets go (a stopped process, a debugger) must not hang an agent at the end of its context.
LOCK_WAIT_SECONDS = 30.0
#: A hidden temp file beside the surface older than this is debris from an interrupted publish
#: (atomic_write killed between its mkstemp and its replace). Reported, never deleted.
DEBRIS_AGE_SECONDS = 60
LOCK_NAME = ".fold.lock"
#: The receipt file's name, the states and the rule for fold debt are lib/fold_receipts.py's, imported above:
#: the freshness tool and the status tool read the same receipts through the same module (review 289, finding 3).
#: The fields the tool writes into the surface's frontmatter, in the order it appends them.
FIELD_ORDER = ("last_curated_boundary", "last_curated", "last_curated_generation", "curated_by",
               "last_fold")
FAULT_EXIT = 75

SLUG_RE = re.compile(r"[a-z][a-z0-9_-]*")
GEN_RE = re.compile(r"[A-Za-z]+[0-9]+")
HEADING_RE = re.compile(r"^#{1,6}\s")
KEY_RE = re.compile(r"^([A-Za-z0-9_]+):(.*)$")
PIN_RE = re.compile(r"^\s*(?:\d+\.|[-*])\s")
FRONTMATTER = "(frontmatter)"
PREAMBLE = "(before the first heading)"


class FoldRefused(Exception):
    """The tool decided not to act. A refused transition writes nothing."""

    def __init__(self, reason, details=()):
        super().__init__(reason)
        self.reason = reason
        self.details = list(details)


class FoldUnreadable(Exception):
    """The tool cannot tell the state (a receipt file it cannot read). It says so and acts on nothing."""


# ── test hooks: inert unless TROPO_TEST_FAULTS=1 ──────────────────────────────────────────────
def _testing() -> bool:
    return os.environ.get("TROPO_TEST_FAULTS") == "1"


def fault(point: str) -> None:
    """A kill at a named point, for the tests only: no cleanup, no receipt, the lock released by
    the kernel when the process dies."""
    if _testing() and os.environ.get("TROPO_FOLD_FAULT") == point:
        os._exit(FAULT_EXIT)


def pause(point: str) -> None:
    """Wait at a named point (inside a critical section) until the test says go."""
    if not (_testing() and os.environ.get("TROPO_FOLD_PAUSE") == point):
        return
    folder = Path(os.environ["TROPO_FOLD_PAUSE_DIR"])
    (folder / (point + ".reached")).write_text(str(os.getpid()), encoding="utf-8")
    deadline = time.monotonic() + float(os.environ.get("TROPO_FOLD_PAUSE_MAX", "60"))
    while not (folder / (point + ".go")).exists() and time.monotonic() < deadline:
        time.sleep(0.02)


def now() -> datetime:
    fixed = os.environ.get("TROPO_FOLD_NOW") if _testing() else None
    if fixed:
        return datetime.strptime(fixed, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc).replace(microsecond=0)


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── where things live ─────────────────────────────────────────────────────────────────────────
class Paths:
    """One agent's fold files: surface and log through memory_surfaces, receipts, snapshots, lock."""

    def __init__(self, root, slug: str):
        if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
            raise FoldRefused(f"invalid agent slug {slug!r}")
        self.root = Path(root).resolve()
        self.slug = slug
        self.memory = memory_surfaces.agent_memory_dir(self.root, slug)
        self.surface = memory_surfaces.agent_index(self.root, slug)
        self.log = memory_surfaces.agent_log(self.root, slug)
        self.receipts = self.memory / RECEIPTS_NAME
        self.history = self.memory / "history"
        self.lock = self.memory / LOCK_NAME

    def rel(self, path) -> str:
        path = Path(path)
        try:
            return path.resolve().relative_to(self.root).as_posix()
        except ValueError:
            return str(path)

    def snapshot(self, gen: str, seq: int) -> Path:
        return self.history / f"agent-memory-pre-{gen}-fold-{seq}.md"

    def snapshot_seqs(self, gen: str) -> set:
        pattern = re.compile(r"agent-memory-pre-%s-fold-([1-9][0-9]*)\.md" % re.escape(gen))
        if not self.history.is_dir():
            return set()
        found = set()
        for entry in self.history.iterdir():
            m = pattern.fullmatch(entry.name)
            if m:
                found.add(int(m.group(1)))
        return found


def lock_wait() -> float:
    raw = os.environ.get("TROPO_FOLD_LOCK_WAIT") if _testing() else None
    return float(raw) if raw else LOCK_WAIT_SECONDS


@contextlib.contextmanager
def fold_lock(p: Paths):
    """The one short lock every transition and its receipt happen under.

    Not lifecycle_target.file_lock, whose blocking flock has no timeout (its other callers keep it):
    here the wait is bounded, and a gesture that cannot get the lock refuses, having written nothing."""
    if fcntl is None:
        raise FoldRefused("this host has no fcntl, so fold transitions cannot be serialized; nothing written")
    wait = lock_wait()
    with p.lock.open("a+") as handle:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise FoldRefused(f"another fold command has held {p.rel(p.lock)} for over {wait:g} s; "
                                      "nothing written")
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def stale_debris(p: Paths) -> list:
    """Hidden temp files an interrupted publish left beside the surface: `.<surface name>-` and
    mkstemp's eight characters, older than DEBRIS_AGE_SECONDS. Read-only: named, never deleted."""
    pattern = re.compile(re.escape("." + p.surface.name + "-") + r"[A-Za-z0-9_]{8}")
    folder = p.surface.parent
    if not folder.is_dir():
        return []
    found, moment = [], time.time()
    for entry in sorted(folder.iterdir()):
        if not pattern.fullmatch(entry.name) or not entry.is_file():
            continue
        try:
            age = moment - entry.stat().st_mtime
        except OSError:
            continue
        if age > DEBRIS_AGE_SECONDS:
            found.append(p.rel(entry))
    return found


def debris_note(paths: list) -> str:
    return ("NOTE: debris from an interrupted publish (a temp file the atomic replace never renamed), safe to "
            "delete; this tool deletes nothing: " + ", ".join(paths))


def generation_of(slug: str, by: str, generation=None) -> str:
    """The folding generation: --generation when given, else read from --by `<slug>-<gen>`."""
    if generation:
        if not GEN_RE.fullmatch(generation):
            raise FoldRefused(f"invalid generation {generation!r}; use the issued label, e.g. T106")
        return generation.upper()
    m = re.fullmatch(re.escape(slug) + r"-([A-Za-z]+[0-9]+)", by or "")
    if not m:
        raise FoldRefused(f"--by {by!r} is not <{slug}>-<generation>; pass --generation GEN")
    return m.group(1).upper()


def fold_id(slug: str, gen: str, seq: int) -> str:
    return f"fold:{slug}:{gen}:{seq}"


def _seq_of(fold, slug: str, gen: str):
    m = FOLD_RE.fullmatch(str(fold or ""))
    if m and m.group("slug") == slug and m.group("gen").upper() == gen.upper():
        return int(m.group("seq"))
    return None


# ── reading the log, the surface and the receipts ─────────────────────────────────────────────
def log_prefix(data: bytes):
    """(N, the bytes of the first N lines, the length of a trailing partial line)."""
    cut = data.rfind(b"\n") + 1
    return data.count(b"\n"), data[:cut], len(data) - cut


def first_lines(data: bytes, n: int) -> bytes:
    """The bytes of the first n newline-terminated lines (all of them when there are fewer)."""
    end = 0
    for _ in range(n):
        nxt = data.find(b"\n", end)
        if nxt < 0:
            break
        end = nxt + 1
    return data[:end]


def read_bytes(path: Path) -> bytes:
    """A file's bytes; an absent file reads as empty (an agent with no surface or no log yet)."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return b""


def split_frontmatter(text: str):
    """(frontmatter lines or None, body lines), each without its newline."""
    lines = text.split("\n")
    if lines and lines[0].rstrip() == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip() == "---":
                return lines[1:i], lines[i + 1:]
    return None, lines


def _scalar(raw: str) -> str:
    value = raw.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        if end > 0:
            return value[1:end]
    return re.split(r"\s+#", value, maxsplit=1)[0].strip().strip("\"'")


def frontmatter(text: str) -> dict:
    """Top-level scalar fields; a repeated key keeps its LAST value, as YAML does."""
    block, _ = split_frontmatter(text)
    fields = {}
    for line in block or ():
        m = KEY_RE.match(line)
        if m:
            fields[m.group(1)] = _scalar(m.group(2))
    return fields


#: A boundary value as YAML would read a number: bare or quoted digits, a comment only after whitespace.
_BOUNDARY_VALUE = re.compile(r"""\s*(?:'([0-9]+)'|"([0-9]+)"|([0-9]+))(?:\s+#.*)?\s*""")


def surface_boundary(text: str):
    """The frontmatter `last_curated_boundary`, or None. The LAST occurrence of the key wins even when
    its value is not a number (as YAML reads a repeated key); `5'` and `5#c` are strings, not 5.
    tropo-validate.py's _fold_boundary reads the same fact; BoundaryReadersAgree holds them equal."""
    block, _ = split_frontmatter(text)
    raw = None
    for line in block or ():
        m = KEY_RE.match(line)
        if m and m.group(1) == "last_curated_boundary":
            raw = m.group(2)
    value = _BOUNDARY_VALUE.fullmatch(raw) if raw is not None else None
    return int(next(g for g in value.groups() if g is not None)) if value else None


def prior_boundary(surface_text: str, log_data: bytes):
    """(boundary, basis). One owner: frontmatter `last_curated_boundary`. jsonl marker rows
    (`boundary_marker: true`) are a read-only fallback for a surface that carries none."""
    found = surface_boundary(surface_text)
    if found is not None:
        return found, "frontmatter last_curated_boundary"
    _, first_n, _ = log_prefix(log_data)
    marker = 0
    for i, raw in enumerate(first_n.split(b"\n")[:-1], 1):
        try:
            row = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(row, dict) and row.get("boundary_marker"):
            marker = i
    if marker:
        return marker, "jsonl boundary_marker row (legacy fallback)"
    return 0, "none (no frontmatter boundary and no marker row)"


def read_receipts(p: Paths) -> list:
    """The receipts, through lib/fold_receipts.py (the one reader); an unreadable file is FoldUnreadable."""
    try:
        data = p.receipts.read_bytes()
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise FoldUnreadable(f"{p.rel(p.receipts)}: cannot be read ({exc})")
    try:
        return fold_receipts.parse(data, p.rel(p.receipts))
    except fold_receipts.ReceiptsUnreadable as exc:
        raise FoldUnreadable(str(exc))


def _append(p: Paths, row: dict) -> None:
    """Append one receipt line and fsync it. Called only under the lock."""
    data = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(p.receipts, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
    finally:
        os.close(fd)


def _receipt(fold: str, state: str, by, **fields) -> dict:
    row = {"schema": SCHEMA, "fold": fold, "state": state, "by": by, "at": stamp(now())}
    row.update(fields)
    return row


# ── classify first ────────────────────────────────────────────────────────────────────────────
def classify(f: dict, surface_bytes: bytes):
    """(state, label, detail) for a fold whose recorded state is `publishing`.

    Only durable evidence decides: the surface's `last_fold` naming this fold, or the surface's
    sha equal to what this fold proposed, means it was replaced; the surface still at the sha the
    compare-and-swap ran against (the publishing receipt's base_sha256, which is NOT the begin-time
    prior when a successor edited in between), or at the fold's prior sha, means it was not.
    Anything else is unknown, because a later replacement may have hidden it. A matching boundary,
    curator or generation is never evidence: an earlier fold by the same hand writes the same three."""
    sha = sha256(surface_bytes)
    publishing = f["publishing"] or {}
    begun = f["begun"] or {}
    if frontmatter(surface_bytes.decode("utf-8", "replace")).get("last_fold") == f["fold"]:
        return "published", "published-unreceipted", "the surface's last_fold names this fold"
    if sha == publishing.get("proposed_sha256"):
        return "published", "published-unreceipted", "the surface's sha256 is this fold's proposed sha256"
    if publishing.get("base_sha256") and sha == publishing["base_sha256"]:
        return "begun", "begun-not-published", ("the surface is still at the sha256 this fold's compare-and-swap "
                                                "ran against: not replaced")
    if sha == begun.get("prior_sha256"):
        return "begun", "begun-not-published", "the surface is still at this fold's prior sha256: not replaced"
    return "unknown", "unknown", ("the surface is neither this fold's proposed revision nor its prior one; "
                                  "a later replacement may have hidden it")


def _classify_publishing(p: Paths, table, surface_bytes: bytes, by, write: bool = True) -> list:
    """Classify every fold still `publishing`. With write, append each outcome as a receipt."""
    out = []
    for f in table.values():
        if f["state"] != "publishing":
            continue
        state, label, detail = classify(f, surface_bytes)
        out.append({"fold": f["fold"], "from": "publishing", "to": state, "label": label, "detail": detail})
        if not write:
            continue
        fields = {"reconciled": True, "detail": detail}
        if state == "published":
            publishing = f["publishing"]
            fields.update(new_sha256=publishing.get("proposed_sha256"),
                          observed_sha256=sha256(surface_bytes),
                          boundary=(f["begun"] or {}).get("boundary"),
                          concurrent_carried=publishing.get("concurrent_carried"),
                          concurrent_removed=publishing.get("concurrent_removed"))
        row = _receipt(f["fold"], state, by, **fields)
        _append(p, row)
        f["state"] = state
        if state == "published":
            f["published"] = row
    return out


# ── the surface's sections, for the compare-and-swap ──────────────────────────────────────────
def sections(text: str) -> "OrderedDict":
    """Non-blank lines per section: the frontmatter (less the fields the tool writes), the text
    before the first heading, and each heading's lines. A heading names its section."""
    block, body = split_frontmatter(text)
    out: OrderedDict = OrderedDict()
    fm_lines, skipping = [], False
    for line in block or ():
        m = KEY_RE.match(line)
        if m:
            skipping = m.group(1) in FIELD_ORDER
            if not skipping and line.strip():
                fm_lines.append(line)
        elif line[:1] in (" ", "\t") and skipping:
            continue
        elif line.strip():
            skipping = False
            fm_lines.append(line)
    out[FRONTMATTER] = fm_lines
    current = PREAMBLE
    out[current] = []
    for line in body:
        if HEADING_RE.match(line):
            current = line.strip()
            out.setdefault(current, [])
        elif line.strip():
            out[current].append(line)
    return out


def compare_and_swap(snapshot_text: str, current_text: str, draft_text: str):
    """(carried, removed, problems): what the successor changed since begin, and what the draft
    must change to keep it. Every added line must appear verbatim in the draft in the section of
    the same heading; every removed line must be gone (the draft may hold no more copies of it
    than the successor left); a reworded line is both."""
    snap, cur, draft = sections(snapshot_text), sections(current_text), sections(draft_text)
    cur_total = Counter(line for lines in cur.values() for line in lines)
    draft_total = Counter(line for lines in draft.values() for line in lines)
    carried, removed, problems = [], [], []
    for sec in OrderedDict.fromkeys(list(snap) + list(cur)):
        before, after = Counter(snap.get(sec, [])), Counter(cur.get(sec, []))
        added, gone = after - before, before - after
        in_draft = Counter(draft.get(sec, []))
        for line in OrderedDict.fromkeys(l for l in cur.get(sec, []) if added[l]):
            carried.append({"section": sec, "line": line})
            if not in_draft[line]:
                problems.append(f"ADD under {sec}: {line}   (the successor added it after begin; carry it "
                                f"verbatim in that section)")
        for line in OrderedDict.fromkeys(l for l in snap.get(sec, []) if gone[l]):
            removed.append({"section": sec, "line": line})
            if draft_total[line] > cur_total[line]:
                problems.append(f"REMOVE from {sec}: {line}   (the successor removed it after begin; the "
                                f"draft must not carry it)")
    return carried, removed, problems


# ── the draft: prepared fields, links, bounds ─────────────────────────────────────────────────
def apply_fields(draft_text: str, fields: dict) -> str:
    """The draft with the tool's fields written into its frontmatter, whatever the draft says."""
    block, body = split_frontmatter(draft_text)
    if block is None:
        head = ["---"] + [f"{k}: {fields[k]}" for k in FIELD_ORDER] + ["---", ""]
        return "\n".join(head) + "\n" + draft_text if draft_text else "\n".join(head)
    out, seen, skipping = [], set(), False
    for line in block:
        m = KEY_RE.match(line)
        if m and m.group(1) in fields:
            skipping = True
            key = m.group(1)
            if key not in seen:
                seen.add(key)
                out.append(f"{key}: {fields[key]}")
            continue
        if skipping and line[:1] in (" ", "\t"):
            continue
        skipping = False
        out.append(line)
    out += [f"{k}: {fields[k]}" for k in FIELD_ORDER if k not in seen]
    return "\n".join(["---"] + out + ["---"] + body)


_FENCE = re.compile(r"^```.*?^```", re.S | re.M)
_CODE = re.compile(r"`[^`\n]*`")
_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^\"']*[\"'])?\s*\)")
_REF = re.compile(r"^\s*\[[^\]\n]+\]:\s*<?([^\s>]+)>?", re.M)
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def broken_links(text: str, base: Path) -> list:
    """Every link target in `text` that is not on disk, resolved against the surface's folder.
    External links and in-page anchors are not checked; code is not read for links."""
    from urllib.parse import unquote
    prose = _CODE.sub("", _FENCE.sub("", text))
    missing = []
    for target in _LINK.findall(prose) + _REF.findall(prose):
        if target.startswith("#") or _SCHEME.match(target):
            continue
        path = unquote(target.split("#", 1)[0].split("?", 1)[0])
        if not path:
            continue
        if not (base / path).exists() and target not in missing:
            missing.append(target)
    return missing


def bound_warnings(prepared: bytes, text: str) -> list:
    warnings = []
    if len(prepared) > memory_surfaces.SURFACE_HARD_BYTES:
        warnings.append(f"WARN: the surface is {len(prepared)} bytes, past the {memory_surfaces.SURFACE_HARD_BYTES}"
                        f"-byte bound the validator errors on")
    elif len(prepared) > memory_surfaces.SURFACE_WARN_BYTES:
        warnings.append(f"WARN: the surface is {len(prepared)} bytes, past the "
                        f"{memory_surfaces.SURFACE_WARN_BYTES}-byte warning band")
    pins = [l for sec, lines in sections(text).items() if "top-of-mind" in sec.lower() for l in lines
            if PIN_RE.match(l)]
    if len(pins) > memory_surfaces.TOP_OF_MIND_TARGET:
        warnings.append(f"WARN: {len(pins)} Top-of-Mind pins, past the target of "
                        f"{memory_surfaces.TOP_OF_MIND_TARGET}")
    return warnings


def prepared_fields(f: dict, n: int, gen: str) -> dict:
    """Recorded on the fold's first publish attempt, reused on every later one, so an identical
    draft prepares identical bytes on any day."""
    first = f["first_publishing"]
    if first:
        return dict(first["prepared_fields"])
    return {"last_curated_boundary": n, "last_curated": now().date().isoformat(),
            "last_curated_generation": gen, "curated_by": f["begun"]["by"], "last_fold": f["fold"]}


# ── begin ─────────────────────────────────────────────────────────────────────────────────────
def allocate_seq(receipt_seqs, snapshot_seqs) -> int:
    """One more than the highest seq named in any receipt of this generation or any snapshot file name. A snapshot
    that exists reserves its number even when no receipt names it (an interrupted begin wrote it first), and the
    count of receipts is not the rule: it would hand the retry the orphan's own path."""
    return max(set(receipt_seqs) | set(snapshot_seqs), default=0) + 1


def begin(root, slug: str, by: str, generation=None) -> dict:
    p = Paths(root, slug)
    gen = generation_of(slug, by, generation)
    if not p.memory.is_dir():
        raise FoldRefused(f"no memory folder at {p.rel(p.memory)}; nothing to fold")
    warnings = []
    with fold_lock(p):
        rows = read_receipts(p)
        table = folds_of(rows)
        surface_bytes = read_bytes(p.surface)
        classified = _classify_publishing(p, table, surface_bytes, by)
        log_data = read_bytes(p.log)
        n, first_n, partial = log_prefix(log_data)
        prior, basis = prior_boundary(surface_bytes.decode("utf-8", "replace"), log_data)
        older = [f["fold"] for f in table.values() if f["state"] == "begun"]
        receipt_seqs = {s for s in (_seq_of(r["fold"], slug, gen) for r in rows) if s is not None}
        snapshot_seqs = p.snapshot_seqs(gen)
        seq = allocate_seq(receipt_seqs, snapshot_seqs)
        orphans = sorted(s for s in snapshot_seqs if s > max(receipt_seqs, default=0))
        pause("begin-in-lock")
        fault("after-allocate-before-snapshot")
        collisions = []
        while os.path.lexists(p.snapshot(gen, seq)):   # the allocation was wrong: take the next seq
            collisions.append({"seq": seq, "path": p.rel(p.snapshot(gen, seq))})
            seq += 1
        new_id = fold_id(slug, gen, seq)
        superseded = []
        for old in older:
            _append(p, _receipt(old, "superseded", by, superseded_by=new_id,
                                detail="an older begun fold, superseded by a newer begin"))
            superseded.append(old)
        p.history.mkdir(parents=True, exist_ok=True)
        while True:
            snap = p.snapshot(gen, seq)
            try:
                fd = os.open(snap, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            except FileExistsError:                    # never open an existing snapshot for writing
                collisions.append({"seq": seq, "path": p.rel(snap)})
                seq += 1
                new_id = fold_id(slug, gen, seq)
                continue
            with os.fdopen(fd, "wb") as handle:
                handle.write(surface_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            break
        fault("after-snapshot-before-begun")
        skipped = [{"path": p.rel(p.snapshot(gen, s)), "sha256": sha256(p.snapshot(gen, s).read_bytes())}
                   for s in orphans]
        receipt = _receipt(new_id, "begun", by, prior_sha256=sha256(surface_bytes), prior_boundary=prior,
                           boundary=n, snapshot={"path": p.rel(snap), "sha256": sha256(surface_bytes)},
                           log={"path": p.rel(p.log), "sha256_first_n": sha256(first_n)},
                           skipped_orphans=skipped)
        _append(p, receipt)
    if collisions:
        warnings.append("WARN: the allocated snapshot path already existed (the allocation was wrong); "
                        "took the next seq: " + ", ".join(c["path"] for c in collisions))
    if partial:
        warnings.append(f"NOTE: the log ends in a partial line of {partial} byte(s), excluded from N")
    if prior > n:
        warnings.append(f"WARN: the prior boundary {prior} is above N={n}; publish will refuse this fold as stale")
    debris = stale_debris(p)
    if debris:
        warnings.append(debris_note(debris))
    lines = first_n.split(b"\n")[:-1]
    window = [{"line": i, "text": lines[i - 1].decode("utf-8", "replace")} for i in range(prior + 1, n + 1)]
    return {"status": "begun", "fold": new_id, "seq": seq, "agent": slug, "generation": gen, "by": by,
            "boundary": n, "prior_boundary": prior, "prior_boundary_basis": basis,
            "partial_tail_bytes": partial, "surface": p.rel(p.surface), "prior_sha256": sha256(surface_bytes),
            "snapshot": receipt["snapshot"], "log": receipt["log"], "skipped_orphans": skipped,
            "allocation_collisions": collisions, "superseded": superseded, "classified": classified,
            "window": window, "warnings": warnings,
            "publish_command": f"python3 vault/tools/tropo-memory-fold.py publish --fold {new_id} --draft <path>"}


# ── publish ───────────────────────────────────────────────────────────────────────────────────
def publish(root, fold: str, draft_path) -> dict:
    m = FOLD_RE.fullmatch(fold or "")
    if not m:
        raise FoldRefused(f"not a fold id: {fold!r} (want fold:<slug>:<GEN>:<seq>)")
    slug, gen = m.group("slug"), m.group("gen")
    p = Paths(root, slug)
    if not p.memory.is_dir():
        raise FoldRefused(f"no memory folder at {p.rel(p.memory)}")
    try:
        draft_text = Path(draft_path).read_bytes().decode("utf-8")
    except FileNotFoundError:
        raise FoldRefused(f"no draft at {draft_path}")
    except UnicodeDecodeError:
        raise FoldRefused(f"the draft {draft_path} is not UTF-8")
    warnings = []
    with fold_lock(p):
        table = folds_of(read_receipts(p))
        f = table.get(fold)
        if f is None or f["begun"] is None:
            raise FoldRefused(f"no begun receipt for {fold} in {p.rel(p.receipts)}; run begin first")
        begun = f["begun"]
        surface_bytes = read_bytes(p.surface)
        classified = _classify_publishing(p, table, surface_bytes, begun["by"])
        n = begun["boundary"]
        fields = prepared_fields(f, n, gen)
        prepared = apply_fields(draft_text, fields).encode("utf-8")
        proposed = sha256(prepared)
        base = {"fold": fold, "classified": classified, "proposed_sha256": proposed}
        if f["state"] == "published":
            if proposed == f["published"].get("new_sha256"):
                return dict(base, status="already-published", new_sha256=proposed, warnings=warnings,
                            detail="this draft prepares the published bytes; nothing written")
            raise FoldRefused(f"{fold} is already published, and this draft prepares different bytes "
                              f"({proposed[:12]} vs published {str(f['published'].get('new_sha256'))[:12]}); "
                              "a published fold is terminal: begin a new fold to change the surface")
        if f["state"] in ("superseded", "unknown"):
            raise FoldRefused(f"{fold} is {f['state']}, a terminal state; begin a new fold")
        snapshot_problem = _snapshot_problem(p, begun)
        if snapshot_problem:
            raise FoldRefused(snapshot_problem)
        current = surface_boundary(surface_bytes.decode("utf-8", "replace"))
        if current is not None and current > n:
            raise FoldRefused(f"stale: the surface's last_curated_boundary is {current}, above this fold's N={n} "
                              "(a newer fold published first); nothing written")
        moved, _basis = prior_boundary(surface_bytes.decode("utf-8", "replace"), read_bytes(p.log))
        if moved != begun["prior_boundary"]:
            raise FoldRefused(f"the surface's boundary is {moved}, not the {begun['prior_boundary']} it held when "
                              f"{fold} began: another fold or a hand edit folded lines since, and this draft would "
                              "fold them again; begin a new fold from the surface as it is; nothing written")
        snapshot_text = (p.root / begun["snapshot"]["path"]).read_bytes().decode("utf-8", "replace")
        carried, removed, problems = compare_and_swap(
            snapshot_text, surface_bytes.decode("utf-8", "replace"), draft_text)
        if problems:
            raise FoldRefused("the successor changed the surface after begin, and the draft does not keep "
                              "every change; nothing written", problems)
        missing = broken_links(prepared.decode("utf-8"), p.surface.parent)
        if missing:
            raise FoldRefused("the draft links files not on disk; nothing written",
                              [f"LINK does not resolve: {t}" for t in missing])
        warnings += bound_warnings(prepared, prepared.decode("utf-8"))
        if sha256(first_lines(read_bytes(p.log), n)) != begun["log"]["sha256_first_n"]:
            warnings.append(f"WARN: the log's first {n} lines changed since begin ({begun['log']['path']})")
        _append(p, _receipt(fold, "publishing", begun["by"], proposed_sha256=proposed,
                            base_sha256=sha256(surface_bytes), prepared_fields=fields,
                            concurrent_carried=carried, concurrent_removed=removed))
        fault("after-publishing-before-replace")
        lifecycle_target.atomic_write(p.surface, prepared.decode("utf-8"))
        fault("after-replace-before-published")
        pause("publish-in-lock")
        _append(p, _receipt(fold, "published", begun["by"], new_sha256=proposed, boundary=n,
                            concurrent_carried=carried, concurrent_removed=removed))
    return dict(base, status="published", new_sha256=proposed, boundary=n, prior_boundary=begun["prior_boundary"],
                surface=p.rel(p.surface), snapshot=begun["snapshot"]["path"], receipts=p.rel(p.receipts),
                concurrent_carried=carried, concurrent_removed=removed, prepared_fields=fields,
                linked=_linked_files(prepared.decode("utf-8"), p), warnings=warnings,
                prior_bytes=len(surface_bytes), new_bytes=len(prepared))


def _snapshot_problem(p: Paths, begun: dict):
    snap = p.root / begun["snapshot"]["path"]
    if not snap.is_file():
        return f"the snapshot {begun['snapshot']['path']} is missing; nothing written"
    if sha256(snap.read_bytes()) != begun["snapshot"]["sha256"]:
        return (f"the snapshot {begun['snapshot']['path']} does not match its recorded sha256 "
                f"{begun['snapshot']['sha256'][:12]}; nothing written")
    return None


def _linked_files(text: str, p: Paths) -> list:
    """Studio-relative paths of the files the draft links that sit inside this Studio."""
    from urllib.parse import unquote
    prose = _CODE.sub("", _FENCE.sub("", text))
    out = []
    for target in _LINK.findall(prose) + _REF.findall(prose):
        if target.startswith("#") or _SCHEME.match(target):
            continue
        path = (p.surface.parent / unquote(target.split("#", 1)[0].split("?", 1)[0])).resolve()
        try:
            rel = path.relative_to(p.root).as_posix()
        except ValueError:
            continue
        if path.is_file() and rel not in out:
            out.append(rel)
    return out


# ── status and reconcile ──────────────────────────────────────────────────────────────────────
def _audit(f: dict) -> dict:
    """What a fold's receipts say beyond its state, for status: the reader of every field the tool records (review
    289 finding 10: skipped_orphans, superseded_by, the published receipt's boundary, carried and removed lines and
    the sha a reconcile observed were written and read by nothing but tests and one print)."""
    audit = {}
    begun = f["begun"] or {}
    if begun.get("skipped_orphans"):
        audit["skipped_orphans"] = [o.get("path") for o in begun["skipped_orphans"]]
    if f["superseded"]:
        audit["superseded_by"] = f["superseded"].get("superseded_by")
    published = f["published"]
    if published:
        audit["published"] = {"boundary": published.get("boundary"), "new_sha256": published.get("new_sha256"),
                              "reconciled": bool(published.get("reconciled")),
                              "observed_sha256": published.get("observed_sha256"),
                              "concurrent_carried": len(published.get("concurrent_carried") or []),
                              "concurrent_removed": len(published.get("concurrent_removed") or [])}
    return audit


def status(root, slug: str) -> dict:
    """Read-only and lock-free: writes nothing, creates nothing."""
    p = Paths(root, slug)
    result = {"agent": slug, "surface": p.rel(p.surface), "receipts": p.rel(p.receipts), "folds": [],
              "debt": [], "notes": []}
    debris = stale_debris(p)
    if debris:
        result["notes"].append(debris_note(debris))
    try:
        rows = read_receipts(p)
    except FoldUnreadable as exc:
        result["unreadable"] = str(exc)
        return result
    table = folds_of(rows)
    surface_bytes = read_bytes(p.surface)
    labels = {c["fold"]: c for c in _classify_publishing(p, table, surface_bytes, None, write=False)}
    for f in table.values():
        begun = f["begun"] or {}
        entry = {"fold": f["fold"], "state": f["state"], "status": f["state"], "boundary": begun.get("boundary"),
                 "prior_boundary": begun.get("prior_boundary"), "by": begun.get("by"), "begun_at": begun.get("at"),
                 "snapshot": (begun.get("snapshot") or {}).get("path")}
        if f["fold"] in labels:
            entry["status"] = labels[f["fold"]]["label"]
            entry["detail"] = labels[f["fold"]]["detail"]
        entry["audit"] = _audit(f)
        result["folds"].append(entry)
    result["debt"] = [f["fold"] for f in fold_receipts.debt(table)]
    return result


def reconcile(root, slug: str, by=None) -> dict:
    p = Paths(root, slug)
    if not p.memory.is_dir():
        raise FoldRefused(f"no memory folder at {p.rel(p.memory)}")
    with fold_lock(p):
        table = folds_of(read_receipts(p))
        classified = _classify_publishing(p, table, read_bytes(p.surface), by or "tropo-memory-fold reconcile")
    return {"status": "reconciled", "agent": slug, "classified": classified}


# ── --commit: one commit by pathspec through tropo-commit.py ──────────────────────────────────
def _dirty(root: Path, rels: list) -> set:
    """Which of these Studio-relative paths git sees as new or changed."""
    if not rels:
        return set()
    changed = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all", "--", *rels],
                             cwd=str(root), capture_output=True, text=True, timeout=60)
    return {line[3:].strip() for line in changed.stdout.splitlines() if len(line) > 3}


def check_includes(root, include) -> list:
    """The Studio-relative paths of the files `--include` names. Refuses a path outside the Studio or not on disk;
    the CLI calls this BEFORE publish, so a bad --include never leaves a published fold and a refused commit."""
    root = Path(root).resolve()
    found = []
    for rel in include:
        target = (root / rel).resolve()
        try:
            shown = target.relative_to(root).as_posix()
        except ValueError:
            raise FoldRefused(f"--include {rel}: not inside the Studio; nothing written")
        if not target.is_file():
            raise FoldRefused(f"--include {rel}: not a file on disk; nothing written")
        found.append(shown)
    return found


def commit(root, result: dict, tools_dir, include=()) -> dict:
    """Run tropo-commit.py by pathspec, with the trailer Tropo-Fold: <id>. It commits only bytes this tool wrote:
    the surface, folds.jsonl, and every snapshot a receipt names (this fold's, an older superseded fold's, and the
    orphans a begin skipped) that git does not have yet. A file the draft links is committed only when the caller
    names it with `include` (the entries the folder wrote); any other linked file that is new or changed is named
    under `not_committed` and left for its owner: a successor's untracked entry that a pin the draft had to carry
    links to is theirs (review 289, finding 7)."""
    root = Path(root).resolve()
    m = FOLD_RE.fullmatch(result["fold"])
    slug, gen = m.group("slug"), m.group("gen")
    p = Paths(root, slug)
    table = folds_of(read_receipts(p))
    begun = table[result["fold"]]["begun"]
    paths = [p.rel(p.surface), begun["snapshot"]["path"], p.rel(p.receipts)]
    mine = []
    for f in table.values():
        b = f["begun"] or {}
        mine += [(b.get("snapshot") or {}).get("path")] + [o.get("path") for o in b.get("skipped_orphans") or []]
    mine = [rel for rel in dict.fromkeys(mine) if rel and rel not in paths]
    snapshots = sorted(rel for rel in _dirty(root, mine) if (root / rel).is_file())
    paths += snapshots
    included = []
    for rel in check_includes(root, include):
        if rel not in paths:
            paths.append(rel)
            included.append(rel)
    text = read_bytes(p.surface).decode("utf-8", "replace")
    linked = [rel for rel in _linked_files(text, p) if rel not in paths]
    not_committed = sorted(_dirty(root, linked))
    before = (root / begun["snapshot"]["path"]).stat().st_size
    after = p.surface.stat().st_size
    subject = (f"{slug} {gen} (retired): memory fold, boundary {begun['prior_boundary']}->{begun['boundary']}, "
               f"surface {before / 1024:.1f} KB -> {after / 1024:.1f} KB")
    run = subprocess.run([sys.executable, str(Path(tools_dir) / "tropo-commit.py"), "--root", str(root),
                          "-m", subject, "-m", f"Tropo-Fold: {result['fold']}", "--", *paths],
                         cwd=str(root), capture_output=True, text=True, timeout=300)
    return {"exit": run.returncode, "paths": paths, "subject": subject, "snapshots": snapshots,
            "included": included, "not_committed": not_committed,
            "output": (run.stdout + run.stderr).strip()}
