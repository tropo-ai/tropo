"""The one commit-backed row provider: the index's own collectors, run over a commit.

Built for dev-spec f01509d2252a by talos-t81, 2026-09-16, under Argus A182's two rulings:

* hole 1 — *one commit-backed row provider feeds `load_manifest_entries`,
  `load_ship_entries` and `build_resolver` alike*; and
* hole 4 — *the surface is the index's own collectors run over the export, not a path
  list, because a path list is a second definition of the indexed surface.*

HOW IT WORKS. `git archive` writes the commit into a scratch directory — the commit as a
filesystem, which is exactly what the release build already hands `rebuild-vault` inside
the box at step 9b. `tropo-rebuild-index.collect_all_records` then runs its fourteen
collectors over that export and returns records, writing nothing. The scratch directory
is removed on exit.

WHAT THIS REFUSES TO READ. No working tree, no `vault/00-index.jsonl`, no
`00-archive-index.jsonl`, no run journal, no activation record. A bare clone is a
first-class input and is AC2's and AC5's proof: against a bare clone there is no working
tree to read, so reading one is impossible rather than merely forbidden.

WHY NOT "EVERY FILE WHOSE FRONT MATTER SAYS SHIP". Measured at HEAD on 2026-09-16, before
this module existed: the whole tree carries 710 governed `.md` files declaring
`extraction_scope: ship`, against an index ship set of 506. The 344-file delta is old
release bundles under `updates/`, published-article history under `02-outbox/`,
`library/packs/`, a June playbook-run backup, and 84 archived entries — none of which has
ever been in a box (the shipped v1.98.0 zip holds 1,843 members and none of them). Those
files fall out here because **the collectors never walk those homes**, which is the same
reason they have never shipped — not because a list in this file says so.

THE ARCHIVE PARTITION IS THE INDEX'S OWN. `rebuild-index._derive_state` reads `state:`,
else maps `status: archived|superseded` to archived, else active; every record carries the
result. SELECTION takes the current partition; the RESOLVER takes current plus archive,
because *an archived record's withholding is still a withholding* — the asymmetry
`lib/ship_verdict.py` already implements one level up, preserved here rather than restated.
"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_LIB = Path(__file__).resolve().parent
_TOOLS = _LIB.parent


def _load_lib(module_name: str, file_name: str):
    spec = importlib.util.spec_from_file_location(module_name, _LIB / file_name)
    if spec is None or spec.loader is None:
        raise ImportError(f"{file_name} could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _load_index_tool():
    """Load `tropo-rebuild-index.py` for its collector seam.

    Loading the index TOOL is not reading the index FILE. Its module level touches no
    vault surface, and `collect_all_records` writes nothing — every write in that tool is
    gated behind `apply_writes`.
    """
    if str(_TOOLS) not in sys.path:
        sys.path.insert(0, str(_TOOLS))
    spec = importlib.util.spec_from_file_location(
        "commit_rows_index_tool", _TOOLS / "tropo-rebuild-index.py")
    if spec is None or spec.loader is None:
        raise ImportError("tropo-rebuild-index.py could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules["commit_rows_index_tool"] = module
    spec.loader.exec_module(module)
    return module


_index_tool = None
_gardener_module = None


def index_tool():
    global _index_tool
    if _index_tool is None:
        _index_tool = _load_index_tool()
    return _index_tool


def _manifest_walker():
    """The engine's manifest walker (`.tropo/scripts/lib/ship_extract`), for its own
    `load_manifest_entries`. One walker, two row sources — never a second walk."""
    scripts = _TOOLS.parent.parent / ".tropo" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from lib.ship_extract import manifest_walker  # noqa: PLC0415 — path set above
    return manifest_walker


def _gardener():
    """The Gardener, for its effective-scope precedence and nothing else.

    It imports siblings as `lib.<name>`, so `vault/tools` must be on the path first —
    the same reason `_load_index_tool` puts it there.
    """
    global _gardener_module
    if _gardener_module is None:
        if str(_TOOLS) not in sys.path:
            sys.path.insert(0, str(_TOOLS))
        _gardener_module = _load_lib("commit_rows_gardener", "gardener.py")
    return _gardener_module


def git(repo: str | Path, *args: str, binary: bool = False, stdin: bytes | None = None):
    """Run git against an explicit git directory. No cwd, no working tree, no inheritance."""
    proc = subprocess.run(
        ["git", "--git-dir", str(repo), *args],
        input=stdin, capture_output=True, check=True,
    )
    return proc.stdout if binary else proc.stdout.decode("utf-8", "replace")


def export_commit(repo: str | Path, commit: str, destination: str | Path) -> Path:
    """Write the commit into `destination` as a filesystem, via `git archive`.

    The export carries the clean-filter form of every governed file — nav-blocks stripped,
    because the clean filter runs at check-IN and the object store holds the stripped
    bytes. That is what a box should carry; the in-box rebuild regenerates the rest.

    Checked at HEAD before relying on it: `.gitattributes` declares no `export-ignore` and
    no `export-subst`, so `git archive` drops nothing and substitutes nothing.
    """
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    tar = git(repo, "archive", "--format=tar", commit, binary=True)
    subprocess.run(["tar", "-x", "-C", str(destination)], input=tar, check=True)
    return destination


class CommitRowSource:
    """Index records for one commit, collected from an export of it.

    `repo` is a git directory — a bare clone or a checkout's `.git`, indistinguishable
    here by design. `commit` is any revision git can resolve. Use as a context manager so
    the export is cleaned up; or call `close()`.
    """

    #: Two uids carry `extraction_scope: ship` by a terminal ruling and must never ship:
    #: the recipient mints its own at first index rebuild. Imported from the build's one
    #: constant rather than restated — see `tropo-build-release.SHIP_EXCLUDED_MINTED_LOCALLY`.
    _excluded_minted_locally = None

    def __init__(self, repo: str | Path, commit: str = "HEAD", export_root: str | Path | None = None):
        self.repo = str(repo)
        self.commit = git(self.repo, "rev-parse", commit).strip()
        self._owns_export = export_root is None
        self._export = Path(export_root) if export_root else Path(
            tempfile.mkdtemp(prefix="tropo-commit-rows-"))
        self._exported = False
        self._records: list[dict] | None = None
        self._blobs: dict[str, str] | None = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        if self._owns_export and self._export.exists():
            shutil.rmtree(self._export, ignore_errors=True)

    # ── the commit as a filesystem ──────────────────────────────────────────

    @property
    def export(self) -> Path:
        if not self._exported:
            export_commit(self.repo, self.commit, self._export)
            self._exported = True
        return self._export

    def blobs(self) -> dict[str, str]:
        """Every path at the commit → its blob sha, for the packing list's `git` column."""
        if self._blobs is None:
            out = {}
            for line in git(self.repo, "ls-tree", "-r", self.commit).splitlines():
                meta, _, path = line.partition("\t")
                parts = meta.split()
                if len(parts) == 3 and parts[1] == "blob":
                    out[path] = parts[2]
            self._blobs = out
        return self._blobs

    # ── records ─────────────────────────────────────────────────────────────

    def records(self) -> list[dict]:
        """Every record the index's collectors find at this commit, deduped as the index
        dedupes, archived included.

        THE DEDUPE IS NOT OPTIONAL AND IS NOT MINE. Collected raw, HEAD yields 517
        ship-selected rows for 504 uids: thirteen session-agent definitions exist at both
        `vault/session-agents/<uid>.md` and their `agents/sa/<slug>/` copy, and both
        declare ship. The index carries one row per uid, so a list built without this
        would put thirteen duplicate-uid files in the box at agent-private paths.

        `dedupe_by_source_precedence` is that rule and was extracted for f015bd6183c8
        expressly *so other readers keep and refuse exactly what the index keeps and
        refuses*: precedence `vault/files/` > `vault/session-agents/` > all others,
        first-seen within a tier, and a genuine cross-document uid collision raises
        rather than silently dropping a governed document — which is the failure that
        hardening was written for.
        """
        if self._records is None:
            collected, _discovered, _skipped = index_tool().collect_all_records(self.export)
            deduped, self.dup_log = index_tool().dedupe_by_source_precedence(collected)
            self._records = deduped
        return self._records

    @staticmethod
    def _is_archived(record: dict) -> bool:
        return str(record.get("state") or "") == "archived"

    def excluded_minted_locally(self) -> dict:
        """The build's own exclusion map, imported — never a second copy of the two uids."""
        if CommitRowSource._excluded_minted_locally is None:
            spec = importlib.util.spec_from_file_location(
                "commit_rows_build_release", _TOOLS / "tropo-build-release.py")
            module = importlib.util.module_from_spec(spec)
            sys.modules["commit_rows_build_release"] = module
            spec.loader.exec_module(module)
            CommitRowSource._excluded_minted_locally = module.SHIP_EXCLUDED_MINTED_LOCALLY
        return CommitRowSource._excluded_minted_locally

    def gardener(self):
        """The Gardener module, for callers that need its precedence directly."""
        return _gardener()

    def effective_scope(self, record: dict) -> str:
        """The scope the INDEX would carry for this record, not the one it declares.

        MEASURED, AND THE MEASUREMENT IS THE REASON THIS METHOD EXISTS. The spec's rule
        reads "a governed file ships if and only if its own front matter at that commit
        declares `extraction_scope: ship`". At HEAD that selects 431 current records. The
        index's ship set is 506. The 75-row difference is not drift: those files declare
        no scope anywhere, and `gardener.backfill_extraction_scope_by_path` derives one
        from their path — every `.tropo/` segment, and `vault/{tools,capsules,actions,
        agents,playbooks}/`, resolve to ship. Its own docstring says "derived index only".

        So a front-matter-only reading builds a box 75 files SMALLER than today's,
        missing capsules, actions and playbooks that have shipped for releases. That is
        the mirror of the 344-file over-selection that `selection_rows` guards against,
        and it is the direction AC8's member-name equality catches.

        `gardener.resolve_effective_scope` is where that precedence already lives —
        explicit front matter first, then authorship residency, then the path rule — and
        calling it is what keeps one reader. With `registry=None` it is byte-identical to
        today's behaviour by its own contract. Verified at HEAD: this reproduces the index
        ship set exactly, 506 against 506, zero missing and zero extra.
        """
        scope, _backfilled = _gardener().resolve_effective_scope(record)
        return str(scope or "")

    #: Why a record was or was not selected. One vocabulary, so the tool that prints the
    #: census and the function that selects cannot disagree about what a word means.
    SHIP = "ship"
    ARCHIVED = "excluded-archived"
    MINTED_LOCALLY = "excluded-minted-locally"
    NO_EFFECTIVE_SCOPE = "denied-no-effective-scope"
    PLACEHOLDER_SCOPE = "denied-placeholder"
    NOT_SHIP_SCOPE = "not-ship-scope"

    #: Values that name the absence of a decision rather than a decision.
    PLACEHOLDER_SCOPES = frozenset({"tbd", "todo", "placeholder", "unknown", "none", "-"})

    def classify(self) -> "list[tuple[dict, str, bool]]":
        """`(record, disposition, path_derived)` for every record at this commit.

        THE ONE SELECTION PATH, and it is one because a mutation test proved it was two.
        `selection_rows()` returned the selected records while `tropo-ship-list` looped
        over `records()` and re-applied the same rules to build its counts — so removing
        the archived exclusion here changed nothing the tool did, and the test that was
        supposed to pin it stayed green. Two implementations of one rule, inside the
        build whose whole purpose is to end that pattern, found only because the negative
        control was run. The selector and the census now read the same dispositions.

        Rules that belong to the ship list rather than to selection — the unwired-migration
        strip and the verdict gate — stay in the tool, applied on top of `SHIP`.
        """
        excluded = self.excluded_minted_locally()
        out = []
        for record in self.records():
            scope, derived = self.gardener().resolve_effective_scope(record)
            scope = str(scope or "")
            if self._is_archived(record):
                out.append((record, self.ARCHIVED, derived))
            elif not scope:
                out.append((record, self.NO_EFFECTIVE_SCOPE, derived))
            elif scope.strip().lower() in self.PLACEHOLDER_SCOPES:
                out.append((record, self.PLACEHOLDER_SCOPE, derived))
            elif scope != "ship":
                out.append((record, self.NOT_SHIP_SCOPE, derived))
            elif str(record.get("uid") or "") in excluded:
                out.append((record, self.MINTED_LOCALLY, derived))
            else:
                out.append((record, self.SHIP, derived))
        return out

    def selection_rows(self) -> list[dict]:
        """The rows selected for the box, through `classify` and nothing else."""
        return [r for r, disposition, _ in self.classify() if disposition == self.SHIP]

    def off_surface_ship_paths(self) -> list[str]:
        """Paths at the commit that DECLARE ship and produced no record. Census only.

        AC3 requires the count to be printed: a ship-declared file outside the surface the
        index rebuild walks is denied, and the denial must be visible rather than silent.
        The collectors cannot report it, because not walking those homes is exactly how
        they deny it — so the number has to come from a second, independent look at the
        tree.

        THIS IS A COUNTER AND NEVER A SELECTOR. It reads raw front matter from the object
        store and is used for one purpose: saying out loud how many ship-declared files
        the surface excluded. Nothing here may ever feed `selection_rows`; the moment it
        does, there are two definitions of what ships, which is the defect this whole
        spec exists to end. Measured at HEAD: 344 files, chiefly old update bundles under
        `updates/`, `02-outbox/`, `library/packs/` and a playbook-run backup.
        """
        collected = {str(r.get("path") or "") for r in self.records()}
        out = []
        md = [p for p in self.blobs() if p.endswith(".md") and p not in collected]
        for path, body in self._read_blobs(md).items():
            head = body[:16384]
            if not head.startswith(b"---"):
                continue
            end = head.find(b"\n---", 3)
            if end == -1:
                continue
            block = head[3:end]
            if b"extraction_scope:" not in block:
                continue
            for line in block.decode("utf-8", "replace").splitlines():
                key, sep, value = line.partition(":")
                if sep and key.strip() == "extraction_scope":
                    if value.split("#")[0].strip().strip("\"'") == "ship":
                        out.append(path)
                    break
        return sorted(out)

    def _read_blobs(self, paths) -> dict:
        """Bytes for the named paths through ONE `cat-file --batch` process."""
        blobs = self.blobs()
        wanted = [(p, blobs[p]) for p in paths if p in blobs]
        if not wanted:
            return {}
        stdin = "".join(sha + "\n" for _, sha in wanted).encode()
        buf = git(self.repo, "cat-file", "--batch", binary=True, stdin=stdin)
        out, pos = {}, 0
        for path, _sha in wanted:
            nl = buf.index(b"\n", pos)
            size = int(buf[pos:nl].split()[2])
            out[path] = buf[nl + 1: nl + 1 + size]
            pos = nl + 1 + size + 1
        return out

    def index_rows(self) -> tuple[list[dict], list[dict]]:
        """`(ship_artifact_rows, scope_declaring_rows)` — `load_index_rows`'s shape,
        over current AND archive, because withholding is read from both."""
        artifacts, scoped = [], []
        for row in self.records():
            if row.get("type") == "ship-artifact":
                artifacts.append(row)
            if row.get("extraction_scope"):
                scoped.append(row)
        return artifacts, scoped

    def manifest_entries(self, manifest_root_uid: str = "b2e7d4a9", target: str = "release"):
        """The manifest channel's entries, walked from this commit's rows (task f015063bf33c).

        The walker is the engine's own `load_manifest_entries` — the same hydration, the
        same target parsing, the same silent-skip counters — handed rows instead of an
        index file, with the export as the tree its `vault/files/<uid>.md` reads come from.
        Not a second collector: the rows are `records()`, which every other reader here
        already uses.
        """
        return _manifest_walker().load_manifest_entries(
            None, str(self.export), manifest_root_uid, target=target, rows=self.records())

    def governed_uids(self) -> set:
        """The uids the CURRENT index would carry at this commit — the doc-currency gate's set.

        That gate resolved this from the source tree's `vault/00-index.jsonl`, which is the
        reason the release program derived an index inside its export at all.

        ARCHIVED RECORDS ARE EXCLUDED, and the measurement is why. `vault/00-index.jsonl` is
        the CURRENT surface; archived records live in `00-archive-index.jsonl`, which that
        gate never reads. Handing the arm every record made a shipped playbook's reference to
        an archived uid — `40ff3db1.md:47` naming `adac1f10`, and two more — read as
        "governed by the source, absent from the box", and the v1.98.0 rebuild stopped on a
        finding that is an artifact of the wider set, not a defect in the box.

        THE PREDICATE IS THE INDEX'S OWN, AND THAT IS THE WHOLE POINT OF THIS METHOD.
        `is_archive_record` (ADR-047 Layer-1) is what the index build calls to decide
        whether a record is written to `00-index.jsonl` or `00-archive-index.jsonl`, and it
        ORs on the RAW status: archived when `state == "archived"` OR `status ==
        "superseded"`. This asked `self._is_archived` instead, which reads only the DERIVED
        `state` — and the state derivation lets an explicit front-matter `state:` override a
        superseded status. Eleven records at this commit carry exactly that contradiction
        (`status: superseded` with `state: active`): the index sends all eleven to the
        archive surface, this method kept all eleven, and the paragraph above claimed they
        were excluded. 4,234 against the index's 4,223.

        That is the same defect this method was written to cure, one field over, with the
        same consequence: a shipped instruction naming one of those uids reads as "governed
        by the source, absent from the box" and stops a build that is fine. Measured by
        talos-t84 on 2026-09-18, running down the residual talos-t83 left named but
        unexplained (11 extra, 1 short, no list).

        `self._is_archived` is deliberately NOT changed to match. It is also the SHIP
        SELECTION rule in `classify()`, where widening it would exclude those eleven records
        from the box and move `content_sha256`. Whether the ship list should also treat a
        superseded status as archived is a question about what ships — Argus's call, not
        this method's business. One word, two questions: this one asks what the index
        carries, so it asks the index.
        """
        is_archive_record = _load_lib(
            "commit_rows_index_surfaces", "index_surfaces.py").is_archive_record
        return {str(row["uid"]) for row in self.records()
                if row.get("uid") and not is_archive_record(row)}

    def root_manifest(self, manifest_root_uid: str = "b2e7d4a9"):
        """The ROOT MANIFEST triples from the manifest-root entry's body at the commit."""
        ship_verdict = _load_lib("commit_rows_ship_verdict", "ship_verdict.py")
        return ship_verdict.load_root_manifest(self.export, manifest_root_uid)

    def build_resolver(self, manifest_root_uid: str = "b2e7d4a9"):
        """A `ShipVerdictResolver` built from the commit, through the algebra's own seam.

        Nothing about the verdict rules changes here — only where their inputs come from.
        `from_sources` is the constructor `build_resolver` already uses.
        """
        ship_verdict = _load_lib("commit_rows_ship_verdict", "ship_verdict.py")
        artifacts, scoped = self.index_rows()
        return ship_verdict.ShipVerdictResolver.from_sources(
            artifacts, self.root_manifest(manifest_root_uid), scoped)
