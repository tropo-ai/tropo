"""A person's named files are brought into a project and filed at once; inferred files are shown and move only
when confirmed (dev-spec f0153d07e8cd, v1.104). AC1 to AC11, through the real `tropo-project.py` command line in
fixture Studios whose every file is invented.

Each test is named `test_acN_*`, so `-k acN_` selects one criterion. Each ends with the uniqueness check across
companions, records, JSONL and SQLite, and with the byte snapshot its criterion names. A snapshot reads every file,
directory and link under the Studio, `.git` included, unless the criterion itself excludes `.tropo-studio/locks/`.

Interface details the contract leaves to the builder, pinned here so the tests can say what they mean:

- The receipt. `--json` prints one object: `project`, `lines` and, after a preview, `token`. Each line has `source`
  and `verdict` (one of VERDICTS), and as they apply `destination`, `size`, `uid`, `kind` (`named` or `confirmed`)
  and `reason`. The text receipt has one line per path that begins `<verdict>:` and carries the same values, and a
  preview ends with the line `token: <16 hex>`.
- The destination (Argus, 3 Dec 04:24Z). A file read as loose (named, or previewed and confirmed as a file) lands at
  `<home>/01-inbox/<file name>`; a file of a previewed folder confirmed whole lands at
  `<home>/01-inbox/<folder name>/<its path inside that folder>`. The token binds each file's destination as well as
  its path, size and bytes (Metis, 04:22Z), and so does the journal line. A confirmation given file paths is read
  as loose files or as the files of any one folder above them in the loose-file area; exactly one reading must
  reproduce the token (Argus, 04:26Z), and the receipt names it as `reading`.
- The journal. `<home>/.tropo-studio/bring-journal.jsonl`: an opening line carries `id`, `project`, `kind`, `token`
  and `files` (each with `source`, `destination`, `size`, `sha256`); a later line with the same `id` and `done` or
  `abandoned` closes it.
- Faults. `TROPO_BRING_FAULT` stops the command at `after-journal`, `after-link` (the first file linked, not yet
  unlinked) or `after-move` (the first file moved). A fault during filing is a real one: the index refuses the
  membership edge.
- Refusal reasons carry the words in REASONS, so a test can tell which rule refused.
- `new --named/--inferred` prints `new`'s receipt with the bring receipt under `bring`; when `new` finds a match
  instead of creating, `bring` says "nothing brought".
"""
from __future__ import annotations

from collections import Counter
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tests import test_project_inbox_on_activation as inbox_tests  # noqa: E402
from tests.git_env import git_run  # noqa: E402
from tests.test_project_inbox_on_activation import DECK, PROJECT, front  # noqa: E402
from lib import governed_path, index_surfaces  # noqa: E402

HOME = "projects/spring workshop"
INBOX = HOME + "/01-inbox"
SIBLING_HOME = "projects/summer festival"
JOURNAL = HOME + "/.tropo-studio/bring-journal.jsonl"
VERDICTS = ("moved, not filed", "moved", "previewed", "left in place", "refused")
TOKEN = re.compile(r"[0-9a-f]{16}")
LOCKS = ".tropo-studio/locks"
REASONS = {
    "area": "not a loose-file area",
    "governed-folder": "inside a governed folder",
    "symlink": "symlink",
    "companion": "already governed",
    "live": "matches a governed record",
    "orphan": "orphaned record",
    "ambiguous": "ambiguous",
    "drifted": "drifted",
    "held": "held",
    "in-project": "already in this project",
    "same-name": "same name",
    "occupied": "destination is occupied",
    "never-files": "intake never files",
    "index": "index is unavailable",
    "holds": "unreadable",
    "pending": "outside your access",
    "root": "studio root",
    "outside": "outside the studio",
    "token": "preview again",
    "cure": "project agent's session",
    "hard-link": "hard link",
}
MIKE = "Move files the user names, list them in the receipt, and confirm inferred matches"

AGENDA = b"Invented agenda: welcome, two short sessions and a closing circle.\n"
BUDGET = b"item,cost\ninvented hall,120\ninvented tea,15\n"
OUTLINE = b"An invented outline for a fixture fair.\n"
IDEA = b"An invented idea: a lantern walk at dusk.\n"
STALLS = b"Invented stalls: bread, honey, pottery.\n"
ROUTE = b"Invented route: north gate, orchard, barn.\n"


# --------------------------------------------------------------------------------------------------------------- #
# Fixture Studios                                                                                                  #
# --------------------------------------------------------------------------------------------------------------- #

def _studio(capsules=False):
    """The landed intake's two-project fixture: `spring workshop` (PROJECT) is the researcher agent's home, with a
    loose `Guest speaker.pptx` already sitting in its 01-inbox; `summer festival` is another project."""
    fixture = inbox_tests.ProjectInboxActivation()
    fixture.setUp()
    if capsules:  # `new` mints from the capsule templates
        shutil.copytree(TOOLS.parent / "capsules", fixture.root / "vault/capsules", dirs_exist_ok=True)
        git_run("add", "vault/capsules", cwd=fixture.root)
        fixture.studio.commit_sources("mint templates")
        with contextlib.redirect_stdout(io.StringIO()):
            fixture.studio.prime()
    return fixture


@pytest.fixture
def fx():
    fixture = _studio()
    yield fixture
    fixture.doCleanups()


@pytest.fixture
def fx_new():
    fixture = _studio(capsules=True)
    yield fixture
    fixture.doCleanups()


@pytest.fixture
def twins():
    made = []

    def make():
        made.append(_studio())
        return made[-1]
    yield make
    for fixture in made:
        fixture.doCleanups()


def plant(root, relative, data):
    path = Path(root) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def loose_files(fx):
    """A loose folder the person might name files from, and a second loose folder."""
    plant(fx.root, "fair-notes/agenda.md", AGENDA)
    plant(fx.root, "fair-notes/budget.csv", BUDGET)
    plant(fx.root, "fair-notes/sub/outline.txt", OUTLINE)
    plant(fx.root, "loose-notes/idea.txt", IDEA)


def ignored_names(fx, folder="fair-notes"):
    """Files the walker never files: a dot-file, an Office lock file and a temp file."""
    plant(fx.root, folder + "/.DS_Store", b"invented finder bytes")
    plant(fx.root, folder + "/~$agenda.docx", b"invented lock bytes")
    plant(fx.root, folder + "/draft.tmp", b"invented scratch bytes")
    return [folder + "/.DS_Store", folder + "/~$agenda.docx", folder + "/draft.tmp"]


def destination(source, home=HOME, folder=None):
    """Where a file lands: `01-inbox/<file name>`, or for a previewed folder confirmed whole
    `01-inbox/<folder name>/<path inside the folder>`."""
    if folder is None:
        return home + "/01-inbox/" + source.rsplit("/", 1)[-1]
    return home + "/01-inbox/" + folder.rsplit("/", 1)[-1] + "/" + source[len(folder) + 1:]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def committed(fx, *paths, message="fixture"):
    git_run("add", "-f", *paths, cwd=fx.root)
    git_run("commit", "-qm", message, cwd=fx.root)


def freshen(fx, *uids):
    """The targeted index refresh an edited record gets (a whole rebuild refuses uncommitted inputs)."""
    from lib.project_inbox import _tool
    with contextlib.redirect_stdout(io.StringIO()):
        assert _tool("tropo-rebuild-index").freshen_many(list(uids), fx.root) == 0, ("fixture refresh", uids)


def governed_in_home(fx, relative, data, generation="G0"):
    """A file filed into the project by the ordinary activation (one record, one companion, both index rows)."""
    path = plant(fx.root, relative, data)
    fx.activate(generation)
    companion = path.parent / ".tropo-studio" / (path.name + ".tropo.md")
    assert companion.is_file(), "fixture: activation did not file " + relative
    return front(companion)["uid"]


def walker_ingest(fx, folder):
    """A loose folder governed in place by the walker's own ingest (folder marker, companions, records, index)."""
    from lib.project_inbox import _tool
    from types import SimpleNamespace
    walker = _tool("tropo-import-walker")
    walker._mint_mod_iw.set_studio_root(fx.root)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        created, _, _, failed, _, _ = walker.ingest_files(SimpleNamespace(root=folder, executive="researcher"), fx.root)
    assert created and not failed, ("fixture ingest", created, failed)
    uids = [front(fx.root / companion_of(name))["uid"] for name in created]
    folder_uid = front(fx.root / folder / ".tropo-studio/.tropo-folder.md")["uid"]
    _tool("tropo-rebuild-index").freshen_many([*uids, folder_uid], fx.root)
    return dict(zip(created, uids))


def public_project(fx, uid=PROJECT):
    path = fx.studio.files / (uid + ".md")
    path.write_text(path.read_text().replace("schema_version: 2", "schema_version: 2\nextraction_scope: ship"))
    freshen(fx, uid)


def sibling_governed(fx):
    """The sibling's deck, filed by the sibling's own agent: a governed record the researcher does not own."""
    actor = fx.root / "agents/summer"
    actor.mkdir()
    (actor / "summer-activation.md").write_text("---\nagent: summer\nagent_root_uid: aaaa00000042\n---\n")
    fx.activate("S1", agent="summer")
    deck = fx.root / SIBLING_HOME / "01-inbox/Summer speaker.pptx"
    return front(deck.parent / ".tropo-studio" / (deck.name + ".tropo.md"))["uid"]


def case_insensitive(root):
    probe = Path(root) / "Case-Probe.tmp"
    probe.write_bytes(b"x")
    try:
        return (Path(root) / "case-probe.tmp").exists()
    finally:
        probe.unlink()


# --------------------------------------------------------------------------------------------------------------- #
# The command line                                                                                                 #
# --------------------------------------------------------------------------------------------------------------- #

WRAP = """import sys, runpy
tool = sys.argv[1]
sys.path[0] = tool.rsplit('/', 1)[0]
{prelude}
sys.argv = [tool] + sys.argv[2:]
runpy.run_path(tool, run_name='__main__')
"""

# The production constructor boundary, given the B4a fixture resolver (as the file-moves suite does): a principal
# outside the fixture's team sees only records the reserved `os` segment carries (`extraction_scope: ship`).
STRICT = """sys.path.insert(1, tool.rsplit('/', 1)[0])
from pathlib import Path
from lib.viewer_projection import ViewerProjection, SqliteGraphSource
from tests.test_viewer_projection import base_resolver, base_context
ViewerProjection.from_repo_root = classmethod(lambda cls, root: cls.from_resolver(
    SqliteGraphSource(Path(root) / 'vault/00-index.sqlite', Path(root)),
    base_resolver(), audience_context=base_context()))
"""


def cli(root, *args, actor="researcher", prelude=None, env=None, timeout=240):
    command = [str(TOOLS / "tropo-project.py"), "--studio", str(root)]
    if actor:
        command += ["--as", actor]
    command += [str(a) for a in args]
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **(env or {}))
    if prelude:
        command = [sys.executable, "-c", WRAP.format(prelude=prelude), *command]
    else:
        command = [sys.executable, *command]
    return subprocess.run(command, cwd=root, capture_output=True, text=True, env=environment, timeout=timeout)


def bring(fx_or_root, *args, json_out=True, **kwargs):
    root = getattr(fx_or_root, "root", fx_or_root)
    return cli(root, "bring", *args, *(["--json"] if json_out else []), **kwargs)


def said(result):
    return (result.stdout + "\n" + result.stderr).lower()


def receipt(result):
    try:
        data = json.loads(result.stdout)
    except ValueError:
        raise AssertionError("no JSON receipt was printed; the command said:\n"
                             + result.stdout + result.stderr) from None
    assert isinstance(data, dict) and isinstance(data.get("lines"), list), data
    return data


def assert_names(result, *words, what="the receipt"):
    """The output names each word: checked before the receipt is parsed, so a missing fact fails as itself."""
    for word in words:
        assert str(word).lower() in said(result), f"{what} does not name {word!r}"


def preview_of(result, sources):
    """A preview that lists each source and prints a token; its receipt."""
    assert_names(result, *sources, what="the preview")
    assert TOKEN.search(result.stdout), "the preview printed no token"
    return receipt(result)


def line(data, source):
    found = [item for item in data["lines"] if item.get("source") == source]
    assert len(found) == 1, (source, data["lines"])
    return found[0]


def assert_refused(data, source, *words):
    item = line(data, source)
    assert item["verdict"] == "refused", item
    reason = str(item.get("reason", "")).lower()
    for word in words:
        assert word.lower() in reason, (word, item)
    return item


def text_lines(stdout):
    starts = tuple(verdict + ":" for verdict in VERDICTS)
    return [text.strip() for text in stdout.splitlines() if text.strip().startswith(starts)]


UID_SHAPE = re.compile(r"\b(?:[0-9a-f]{12}|[0-9a-f]{8})\b")


def assert_agree(text_result, data, *, twin=False):
    """The text receipt and the JSON receipt agree line for line. In twin Studios the minted uids differ, so a
    uid-shaped word is compared by its shape only."""
    def norm(value):
        return UID_SHAPE.sub("<uid>", str(value)) if twin else str(value)
    printed = text_lines(text_result.stdout)
    assert len(printed) == len(data["lines"]), (printed, data["lines"])
    for text, item in zip(printed, data["lines"]):
        assert text.startswith(item["verdict"] + ":"), (text, item)
        for key in ("source", "given", "destination", "kind", "note", "reason", "size"):
            if item.get(key) not in (None, ""):
                assert norm(item[key]) in norm(text), (key, text, item)
        if item.get("uid"):
            assert (UID_SHAPE.search(text) if twin else item["uid"] in text), (text, item)
    if data.get("token"):
        last = [text for text in text_result.stdout.splitlines() if text.strip()][-1].strip()
        assert last == "token: " + data["token"], last
    if data.get("reading"):
        assert "reading: " + data["reading"] in text_result.stdout.splitlines(), text_result.stdout


# --------------------------------------------------------------------------------------------------------------- #
# What the Studio holds                                                                                            #
# --------------------------------------------------------------------------------------------------------------- #

def snapshot(root, skip=()):
    """Every directory, file and link under the Studio, `.git` included; `skip` names subtrees left out."""
    root = Path(root)
    found = {}
    for directory, dirs, files in os.walk(root, followlinks=False):
        here = Path(directory)
        relative_dir = here.relative_to(root).as_posix()
        if any(relative_dir == s or relative_dir.startswith(s + "/") for s in skip):
            dirs[:] = []
            continue
        for name in dirs:
            path = here / name
            relative = path.relative_to(root).as_posix()
            if any(relative == s or relative.startswith(s + "/") for s in skip):
                continue
            found[relative] = ("link", os.readlink(path)) if path.is_symlink() else "dir"
        for name in files:
            path = here / name
            relative = path.relative_to(root).as_posix()
            if any(relative == s or relative.startswith(s + "/") for s in skip):
                continue
            found[relative] = ("link", os.readlink(path)) if path.is_symlink() else path.read_bytes()
    return found


def changes(before, after):
    return sorted(key for key in set(before) | set(after) if before.get(key) != after.get(key))


def assert_unchanged(before, after, what="the Studio"):
    changed = changes(before, after)
    assert not changed, f"{what} changed: {changed}"


def companion_of(relative):
    head, _, name = relative.rpartition("/")
    return head + "/.tropo-studio/" + name + ".tropo.md"


def records(root):
    found = {}
    for path in (Path(root) / "vault/files").glob("*.md"):
        uid = front(path).get("uid")
        if uid is not None:
            found.setdefault(str(uid), []).append(path)
    return found


def index_rows(root):
    return [json.loads(text) for text in (Path(root) / "vault/00-index.jsonl").read_text().splitlines() if text.strip()]


def assert_unique(root):
    """Every uid once across physical companions and folder markers, Vault records, JSONL rows and SQLite entries.
    Folder records intake makes for new subfolders are part of the count."""
    root = Path(root)
    physical = {}
    for directory, dirs, files in os.walk(root, followlinks=False):
        here = Path(directory)
        if here == root:
            dirs[:] = [d for d in dirs if d not in {".git", "vault"}]
        if here.name != ".tropo-studio":
            continue
        for name in files:
            if name == ".tropo-folder.md" or name.endswith(".tropo.md"):
                uid = str(front(here / name).get("uid"))
                assert uid not in physical, ("two physical authorities", uid, physical.get(uid), here / name)
                physical[uid] = here / name
    found = records(root)
    rows = Counter(str(row.get("uid")) for row in index_rows(root))
    with sqlite3.connect(root / "vault/00-index.sqlite") as db:
        entries = Counter(str(uid) for (uid,) in db.execute("SELECT uid FROM entries"))
    assert not [uid for uid, paths in found.items() if len(paths) > 1], "a uid has two Vault records"
    assert not [uid for uid, n in rows.items() if n > 1], "a uid has two JSONL rows"
    assert not [uid for uid, n in entries.items() if n > 1], "a uid has two SQLite entries"
    for uid, path in physical.items():
        assert len(found.get(uid, [])) == 1 and rows[uid] == 1 and entries[uid] == 1, (
            "authority without exactly one record, row and entry", uid, path)


def assert_filed(root, relative, digest, *, project=PROJECT, kind=None, data=None, source=None):
    """`relative` holds the brought bytes and is filed once: one companion, one record, one JSONL row and one SQLite
    entry, each naming the project; exactly one member_of edge to the project."""
    root = Path(root)
    path = root / relative
    assert path.is_file(), f"{relative} was not brought into the project"
    assert sha(path) == digest, f"{relative} does not hold the bytes that were brought"
    companion = root / companion_of(relative)
    assert companion.is_file(), f"{relative} was moved but not filed: it has no companion"
    uid = str(front(companion)["uid"])
    found = records(root).get(uid, [])
    assert len(found) == 1, (relative, uid, found)
    record = front(found[0])
    assert record.get("original_path") == relative, (relative, record.get("original_path"))
    assert project in (record.get("member_of") or []), (relative, record.get("member_of"))
    rows = [row for row in index_rows(root) if str(row.get("uid")) == uid]
    assert len(rows) == 1 and project in (rows[0].get("member_of") or []), (relative, rows)
    with sqlite3.connect(root / "vault/00-index.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM entries WHERE uid=?", (uid,)).fetchone() == (1,), relative
        assert db.execute("SELECT COUNT(*) FROM edges WHERE src_uid=? AND dst_uid=? AND rel='member_of'",
                          (uid, project)).fetchone() == (1,), relative
    if data is not None:
        item = line(data, source)
        assert item["verdict"] == "moved" and item.get("destination") == relative, item
        assert item.get("uid") == uid, (item, uid)
        if kind:
            assert item.get("kind") == kind, item
    return uid


def assert_not_filed(root, relative):
    root = Path(root)
    assert not (root / companion_of(relative)).exists(), f"{relative} was filed"
    assert not [p for paths in records(root).values() for p in paths
                if front(p).get("original_path") == relative], f"{relative} has a record"


INDEX_SURFACES = {"vault/00-index.jsonl", "vault/00-archive-index.jsonl", "vault/00-project-tree.jsonl",
                  "vault/00-index.sqlite-journal", "vault/00-index.sqlite-wal", "vault/00-index.sqlite-shm",
                  ".tropo-studio/shards",
                  *(p.as_posix() for p in index_surfaces.INDEX_TRANSACTION_COMPANION_RELATIVE_PATHS)}
BOARDS = {HOME + "/spring workshop-board.md", HOME + "/spring workshop-board.html", "00-tropo-nav",
          "00-tropo-nav/00-tropo-active", "00-tropo-nav/00-tropo-active/spring-workshop",
          "00-tropo-nav/00-tropo-active/spring-workshop/board.md"}
# The walker's own journal of each pair it writes: part of what intake writes for a brought file.
INTAKE_JOURNAL = {".tropo-studio/reconciler", ".tropo-studio/reconciler/journal.jsonl"}


def assert_only_allowed_writes(root, before, after, moved):
    """AC1's write set: the brought sources and destinations, their companions and records, the folder markers and
    mirror records of new inbox subfolders, the project's board and record (its board pointer), the index surfaces,
    the bring journal and `.tropo-studio/locks/`. Everything else is byte-identical."""
    root = Path(root)
    sources, destinations = set(moved), set(moved.values())
    folders = set()
    for relative in destinations:
        parts = relative.split("/")
        for end in range(len(INBOX.split("/")), len(parts)):
            folders.add("/".join(parts[:end]))
    uids = {PROJECT}
    for folder in folders:
        marker = root / folder / ".tropo-studio/.tropo-folder.md"
        if marker.is_file():
            uids.add(str(front(marker)["uid"]))
    sources_filed = set()
    for relative in destinations:
        companion = root / companion_of(relative)
        if companion.is_file():
            uids.add(str(front(companion)["uid"]))
            sources_filed.add(str(front(companion)["uid"]))
    # Since v1.107 (f015a2ba031c slice 2, Argus A230 4297) filing reads a brought document's text once its lock is
    # released and caches it under that source's uid: that one record per filed source, and its folder, are allowed.
    extract_cache = {".tropo-studio/extract-cache", *(f".tropo-studio/extract-cache/{uid}.json" for uid in sources_filed)}
    record_paths = set()
    for uid in uids:
        path = governed_path.resolve_governed_path(uid, root)
        if path:
            record_paths.add(Path(path).relative_to(root).as_posix())

    def allowed(relative):
        if relative in sources or relative in destinations or relative in folders:
            return True
        if relative in record_paths or relative in INDEX_SURFACES or relative in BOARDS or relative in INTAKE_JOURNAL:
            return True
        if relative == LOCKS or relative.startswith(LOCKS + "/") or relative.startswith(".tropo-studio/shards/"):
            return True
        if relative == JOURNAL or relative in extract_cache:
            return True
        head, _, name = relative.rpartition("/")
        if head.endswith("/.tropo-studio") and head[:-len("/.tropo-studio")] in folders:
            folder = head[:-len("/.tropo-studio")]
            return name == ".tropo-folder.md" or (name.endswith(".tropo.md")
                                                  and folder + "/" + name[:-len(".tropo.md")] in destinations)
        return relative.endswith("/.tropo-studio") and relative[:-len("/.tropo-studio")] in folders

    stray = [relative for relative in changes(before, after) if not allowed(relative)]
    assert not stray, f"writes outside the allowed set: {stray}"


def journal_lines(root, home=HOME):
    path = Path(root) / home / ".tropo-studio/bring-journal.jsonl"
    if not path.exists():
        return []
    return [json.loads(text) for text in path.read_text().splitlines() if text.strip()]


def open_journal_lines(root, home=HOME):
    lines = journal_lines(root, home)
    closed = {item.get("id") for item in lines if item.get("done") or item.get("abandoned")}
    return [item for item in lines if "files" in item and item.get("id") not in closed]


def refuse_membership_edges(root):
    with sqlite3.connect(Path(root) / "vault/00-index.sqlite") as db:
        db.execute("CREATE TRIGGER refuse_bring_edge BEFORE INSERT ON edges WHEN NEW.rel = 'member_of' "
                   "BEGIN SELECT RAISE(ABORT, 'fixture refused membership insert'); END")


def allow_membership_edges(root):
    with sqlite3.connect(Path(root) / "vault/00-index.sqlite") as db:
        db.execute("DROP TRIGGER refuse_bring_edge")


# =============================================================================================================== #
# AC1: named files move and are filed at once                                                                     #
# =============================================================================================================== #

def test_ac1_named_files_move_and_are_filed_at_once(fx):
    """Two named files move into 01-inbox and are filed in the same call; nothing is asked; the loose file already in
    the home stays unfiled; the other project is untouched; nothing outside the allowed write set changes."""
    loose_files(fx)
    plant(fx.root, HOME + "/home-note.txt", b"An invented note already lying in the project home.\n")
    planted = {INBOX + "/Guest speaker.pptx": sha(fx.root / INBOX / "Guest speaker.pptx"),
               HOME + "/home-note.txt": sha(fx.root / HOME / "home-note.txt")}
    named = ["fair-notes/agenda.md", "fair-notes/budget.csv"]
    digests = {source: sha(fx.root / source) for source in named}
    sibling_before = snapshot(fx.root / SIBLING_HOME)
    before = snapshot(fx.root)
    result = bring(fx, PROJECT, "--named", named[0], "--named", named[1])
    after = snapshot(fx.root)
    for source in named:
        assert not (fx.root / source).exists(), f"{source} is still at its source: it was not moved"
    for source in named:
        assert_filed(fx.root, destination(source), digests[source])
    for relative, digest in planted.items():
        assert sha(fx.root / relative) == digest
        assert_not_filed(fx.root, relative)
    assert snapshot(fx.root / SIBLING_HOME) == sibling_before, "the other project changed"
    assert_only_allowed_writes(fx.root, before, after, {s: destination(s) for s in named})
    assert result.returncode == 0, result.stdout + result.stderr
    data = receipt(result)
    for source in named:
        assert_filed(fx.root, destination(source), digests[source], kind="named", data=data, source=source)
    assert "token" not in data, "a named batch asked for a confirmation"
    assert not open_journal_lines(fx.root), "the batch's journal line was left open"
    assert_unique(fx.root)


def test_ac1_named_root_file_untracked_by_git_is_brought(fx):
    """D5: an explicitly named file at the Studio root that Git neither tracks nor ignores is brought and filed."""
    plant(fx.root, "tax-2025.pdf", b"%PDF-1.4\n% invented receipt totals for a fixture\n")
    digest = sha(fx.root / "tax-2025.pdf")
    before = snapshot(fx.root)
    result = bring(fx, PROJECT, "--named", "tax-2025.pdf")
    after = snapshot(fx.root)
    assert not (fx.root / "tax-2025.pdf").exists(), "the named root file was not moved"
    assert_filed(fx.root, destination("tax-2025.pdf"), digest)
    assert_only_allowed_writes(fx.root, before, after, {"tax-2025.pdf": destination("tax-2025.pdf")})
    assert_filed(fx.root, destination("tax-2025.pdf"), digest, kind="named", data=receipt(result),
                 source="tax-2025.pdf")
    assert_unique(fx.root)


def test_ac1_named_root_file_without_git_absent_from_the_shipped_manifest_is_brought(fx):
    """D5 without Git: a named root file the shipped MANIFEST.md does not list is brought and filed."""
    (fx.root / ".git").rename(fx.root / "git-metadata-away")
    plant(fx.root, "README.md", b"Invented readme shipped with the box.\n")
    plant(fx.root, "MANIFEST.md", b"| Path | Size | SHA-256 |\n|------|-----:|--------|\n"
          b"| README.md | 38 | `" + sha(fx.root / "README.md").encode() + b"` |\n")
    plant(fx.root, "tax-2025.pdf", b"%PDF-1.4\n% invented receipt totals for a fixture\n")
    digest = sha(fx.root / "tax-2025.pdf")
    result = bring(fx, PROJECT, "--named", "tax-2025.pdf")
    assert not (fx.root / "tax-2025.pdf").exists(), "the named root file was not moved"
    assert_filed(fx.root, destination("tax-2025.pdf"), digest, kind="named", data=receipt(result),
                 source="tax-2025.pdf")
    assert not (fx.root / ".git").exists()
    assert_unique(fx.root)


def test_ac1_brought_files_are_filed_private(fx):
    """What Start a Project Step 3 tells the agent: a brought file is filed private. Its record, its JSONL row and its
    SQLite entry carry the walker's default import scope, `private`. Its companion declares no audience at all: an
    ordinary pair's companion never does (`import_pair._audience_lines` writes one only for a milestone copy), so the
    record's is the file's only declared scope."""
    loose_files(fx)
    data = receipt(bring(fx, PROJECT, "--named", "fair-notes/agenda.md"))
    target = destination("fair-notes/agenda.md")
    uid = assert_filed(fx.root, target, sha_bytes(AGENDA), kind="named", data=data, source="fair-notes/agenda.md")
    assert front(governed_path.resolve_governed_path(uid, fx.root)).get("extraction_scope") == "private", (
        "the record is not private")
    assert [row.get("extraction_scope") for row in index_rows(fx.root) if str(row.get("uid")) == uid] == ["private"]
    with sqlite3.connect(fx.root / "vault/00-index.sqlite") as db:
        assert db.execute("SELECT extraction_scope FROM entries WHERE uid=?", (uid,)).fetchall() == [("private",)]
    companion = front(fx.root / companion_of(target))
    assert not {"extraction_scope", "segment", "access"} & set(companion), ("the companion declares an audience "
                                                                            "of its own", companion)
    assert_unique(fx.root)


INTAKE_LINES = re.compile(r"^  (project inbox:|Filed locally|Refreshed locally|Moved locally|Copied locally|"
                          r"Filed as new|Pending|Held|Removed source|Deferred|Project board)")


def test_ac1_activation_still_runs_the_whole_home_move_pass_and_its_receipt_is_pinned(fx):
    """Activation (only=None) keeps today's intake: the whole home is scanned and `pair_move.apply` runs first. The
    second receipt's `Moved locally` line is apply's alone. Both receipts are pinned line for line."""
    first = [text for text in fx.activate("P1").splitlines() if INTAKE_LINES.match(text)]
    deck = fx.root / INBOX / "Guest speaker.pptx"
    uid = str(front(fx.root / companion_of(INBOX + "/Guest speaker.pptx"))["uid"])
    deck.rename(fx.root / HOME / "Guest speaker.pptx")
    plant(fx.root, INBOX + "/invented notes/outline.txt", b"An invented outline for a fixture workshop.\n")
    second = [text for text in fx.activate("P2").splitlines() if INTAKE_LINES.match(text)]
    # The pin is the base's own output (d6b6fd9ccc, before bring), captured once from that tree's own fixture and
    # tropo-boot-run.py; the moved deck's uid is the one placeholder.
    pinned = json.loads((TOOLS / "tests/fixtures/activation-pin-d6b6fd9ccc.json").read_text())
    assert first == pinned["first"], first
    assert second == [text.replace("{uid}", uid) for text in pinned["second"]], second
    assert str(front(fx.root / companion_of(HOME + "/Guest speaker.pptx"))["uid"]) == uid
    assert_unique(fx.root)


# =============================================================================================================== #
# AC2: inferred files and folders are shown, not moved                                                            #
# =============================================================================================================== #

def test_ac2_inferred_preview_lists_files_and_writes_nothing(fx):
    """--inferred takes no index write lock and writes nothing (the whole Studio, excluding nothing, is
    byte-identical); a folder lists its files, never the folder name; each bringable file shows its exact path, size
    and reserved destination; left-in-place files are listed apart with a reason; one token ends the receipt."""
    loose_files(fx)
    left = ignored_names(fx)
    bringable = ["fair-notes/agenda.md", "fair-notes/budget.csv", "fair-notes/sub/outline.txt", "loose-notes/idea.txt"]
    with index_surfaces.index_write_lock(fx.root):
        before = snapshot(fx.root)
        try:
            result = bring(fx, PROJECT, "--inferred", "fair-notes", "--inferred", "loose-notes/idea.txt", timeout=30)
            text = bring(fx, PROJECT, "--inferred", "fair-notes", "--inferred", "loose-notes/idea.txt",
                         json_out=False, timeout=30)
        except subprocess.TimeoutExpired:
            raise AssertionError("the preview waited on the index write lock")
        after = snapshot(fx.root)
    assert_unchanged(before, after, "the Studio, excluding nothing,")
    data = preview_of(result, bringable + left)
    assert all(item.get("source") != "fair-notes" for item in data["lines"]), "the folder name was listed as a file"
    for source in bringable:
        item = line(data, source)
        assert item["verdict"] == "previewed", item
        assert item.get("size") == (fx.root / source).stat().st_size, item
        folder = "fair-notes" if source.startswith("fair-notes/") else None
        assert item.get("destination") == destination(source, folder=folder), item
    for source in left:
        item = line(data, source)
        assert item["verdict"] == "left in place" and item.get("reason"), item
    assert len(data["lines"]) == len(bringable) + len(left), data["lines"]
    assert TOKEN.fullmatch(str(data.get("token"))), data.get("token")
    assert_agree(text, data)
    assert_unique(fx.root)


def test_ac2_inferred_preview_never_takes_a_named_batch_shape(fx):
    """A preview's lines carry no uid and no kind: nothing it lists is filed."""
    loose_files(fx)
    before = snapshot(fx.root)
    result = bring(fx, PROJECT, "--inferred", "fair-notes/agenda.md")
    assert_unchanged(before, snapshot(fx.root), "the Studio, excluding nothing,")
    item = line(preview_of(result, ["fair-notes/agenda.md"]), "fair-notes/agenda.md")
    assert item["verdict"] == "previewed" and not item.get("uid") and not item.get("kind"), item
    assert_unique(fx.root)


# =============================================================================================================== #
# AC3: a confirmation moves exactly what was shown                                                                #
# =============================================================================================================== #

def test_ac3_matching_confirm_moves_and_files_the_previewed_files(fx):
    loose_files(fx)
    shown = ["fair-notes/agenda.md", "loose-notes/idea.txt"]
    digests = {source: sha(fx.root / source) for source in shown}
    preview = preview_of(bring(fx, PROJECT, "--inferred", shown[0], "--inferred", shown[1]), shown)
    assert [item["verdict"] for item in preview["lines"]] == ["previewed", "previewed"], preview
    before = snapshot(fx.root)
    result = bring(fx, PROJECT, "--confirm", preview["token"], *shown)
    after = snapshot(fx.root)
    for source in shown:
        assert not (fx.root / source).exists(), f"{source} was not moved on a matching confirmation"
        assert_filed(fx.root, destination(source), digests[source])
    assert (fx.root / "fair-notes/budget.csv").read_bytes() == BUDGET, "a file that was not shown moved"
    assert_only_allowed_writes(fx.root, before, after, {s: destination(s) for s in shown})
    data = receipt(result)
    for source in shown:
        assert_filed(fx.root, destination(source), digests[source], kind="confirmed", data=data, source=source)
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac3_confirming_a_previewed_folders_files_lands_them_where_the_preview_said(fx):
    """Reference Scenario 2's shape: a folder previewed, then its files confirmed by path."""
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    plant(fx.root, "harvest-fair/route.md", ROUTE)
    preview = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"),
                         ["harvest-fair/stalls.md", "harvest-fair/route.md"])
    reserved = {item["source"]: item["destination"] for item in preview["lines"] if item["verdict"] == "previewed"}
    assert set(reserved) == {"harvest-fair/stalls.md", "harvest-fair/route.md"}, preview
    data = receipt(bring(fx, PROJECT, "--confirm", preview["token"], "harvest-fair/stalls.md", "harvest-fair/route.md"))
    for source, place in reserved.items():
        assert place == destination(source, folder="harvest-fair"), (source, place)
        assert_filed(fx.root, place, hashlib.sha256(STALLS if source.endswith("stalls.md") else ROUTE).hexdigest(),
                     kind="confirmed", data=data, source=source)
    assert data.get("reading") == "folder harvest-fair", data.get("reading")
    assert_unique(fx.root)


def test_ac3_files_confirmed_one_by_one_from_a_nested_previewed_folder_land_where_the_preview_showed(fx):
    """A folder deep in the loose area, previewed whole, then confirmed file by file (one of them in a subfolder):
    of the readings (loose files, old-fairs/harvest-fair, old-fairs), only the previewed folder's reproduces the
    token."""
    plant(fx.root, "old-fairs/harvest-fair/stalls.md", STALLS)
    plant(fx.root, "old-fairs/harvest-fair/maps/route.md", ROUTE)
    shown = ["old-fairs/harvest-fair/stalls.md", "old-fairs/harvest-fair/maps/route.md"]
    preview = preview_of(bring(fx, PROJECT, "--inferred", "old-fairs/harvest-fair"), shown)
    reserved = {item["source"]: item["destination"] for item in preview["lines"] if item["verdict"] == "previewed"}
    assert reserved == {source: destination(source, folder="old-fairs/harvest-fair") for source in shown}, reserved
    data = receipt(bring(fx, PROJECT, "--confirm", preview["token"], *shown))
    for source, content in zip(shown, (STALLS, ROUTE)):
        assert_filed(fx.root, reserved[source], sha_bytes(content), kind="confirmed", data=data, source=source)
    assert data.get("reading") == "folder old-fairs/harvest-fair", data.get("reading")
    assert_unique(fx.root)


def test_ac3_files_of_a_subfolder_confirmed_whole_match_the_previewed_folders_reading(fx):
    """Every file of a previewed fair/ lies in fair/sub/: confirmed by path, the reading `folder fair` (not
    `folder fair/sub`, not loose files) is the one that reproduces the token."""
    plant(fx.root, "fair/sub/stalls.md", STALLS)
    plant(fx.root, "fair/sub/route.md", ROUTE)
    shown = ["fair/sub/route.md", "fair/sub/stalls.md"]
    preview = preview_of(bring(fx, PROJECT, "--inferred", "fair"), shown)
    data = receipt(bring(fx, PROJECT, "--confirm", preview["token"], *shown))
    for source, content in zip(shown, (ROUTE, STALLS)):
        assert_filed(fx.root, destination(source, folder="fair"), sha_bytes(content), kind="confirmed", data=data,
                     source=source)
    assert data.get("reading") == "folder fair", data.get("reading")
    assert_unique(fx.root)


def test_ac3_a_set_that_matches_no_single_reading_is_refused_for_a_new_preview(fx):
    """A folder and a loose file previewed together, then confirmed file by file: no one reading reproduces the
    token (the folder's files are not loose, and no folder holds the loose file too). Nothing moves."""
    loose_files(fx)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    preview = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair", "--inferred", "loose-notes/idea.txt"),
                         ["harvest-fair/stalls.md", "loose-notes/idea.txt"])
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--confirm", preview["token"], "harvest-fair/stalls.md", "loose-notes/idea.txt")
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert_names(result, REASONS["token"], what="the refusal")
    data = receipt(result)
    assert {item["verdict"] for item in data["lines"]} == {"refused"}, data["lines"]
    assert len({item["reason"] for item in data["lines"]}) == 1, data["lines"]
    # Confirmed with the paths the preview was asked for, the folder is read as itself and the file as loose.
    data = receipt(bring(fx, PROJECT, "--confirm", preview["token"], "harvest-fair", "loose-notes/idea.txt"))
    assert_filed(fx.root, destination("harvest-fair/stalls.md", folder="harvest-fair"), sha_bytes(STALLS),
                 kind="confirmed", data=data, source="harvest-fair/stalls.md")
    assert_filed(fx.root, destination("loose-notes/idea.txt"), sha_bytes(IDEA), kind="confirmed", data=data,
                 source="loose-notes/idea.txt")
    assert data.get("reading") == "folder harvest-fair; loose files", data.get("reading")
    assert_unique(fx.root)


def test_ac3_some_files_of_a_previewed_folder_need_their_own_preview_and_land_as_loose_files(fx):
    """The folder's token does not cover part of the folder: refused, then a new preview of that file alone shows it
    as loose, and its confirmation lands it at 01-inbox/<file name>."""
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    plant(fx.root, "harvest-fair/route.md", ROUTE)
    folder_token = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"), ["harvest-fair/stalls.md"])["token"]
    before = snapshot(fx.root, skip=(LOCKS,))
    refused = bring(fx, PROJECT, "--confirm", folder_token, "harvest-fair/stalls.md")
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert_names(refused, REASONS["token"], what="the refusal")
    preview = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair/stalls.md"), ["harvest-fair/stalls.md"])
    assert line(preview, "harvest-fair/stalls.md")["destination"] == destination("harvest-fair/stalls.md")
    data = receipt(bring(fx, PROJECT, "--confirm", preview["token"], "harvest-fair/stalls.md"))
    assert_filed(fx.root, destination("harvest-fair/stalls.md"), sha_bytes(STALLS), kind="confirmed", data=data,
                 source="harvest-fair/stalls.md")
    assert data.get("reading") == "loose files", data.get("reading")
    assert (fx.root / "harvest-fair/route.md").read_bytes() == ROUTE, "a file that was not confirmed moved"
    assert_unique(fx.root)


MISMATCHES = ["path-added", "path-left-out", "bytes-changed-same-size", "new-file-in-previewed-folder"]


@pytest.mark.parametrize("mismatch", MISMATCHES)
def test_ac3_any_mismatch_refuses_before_any_write_and_asks_for_a_new_preview(fx, mismatch):
    """The token binds the exact set and bytes. A changed set, changed bytes (same size) or a new file in a previewed
    folder refuses before any write; every line gives the same reason, which asks for a new preview and does not
    claim to know which file changed."""
    loose_files(fx)
    if mismatch == "new-file-in-previewed-folder":
        preview = preview_of(bring(fx, PROJECT, "--inferred", "fair-notes"), ["fair-notes/agenda.md"])
        plant(fx.root, "fair-notes/late-arrival.txt", b"An invented file that appeared after the preview.\n")
        confirm = ["fair-notes"]
    else:
        shown = ["fair-notes/agenda.md", "fair-notes/budget.csv"]
        preview = preview_of(bring(fx, PROJECT, *[a for s in shown for a in ("--inferred", s)]), shown)
        confirm = list(shown)
        if mismatch == "path-added":
            confirm.append("loose-notes/idea.txt")
        elif mismatch == "path-left-out":
            confirm = confirm[:1]
        else:
            changed = bytearray(AGENDA)
            changed[0:8] = b"INVENTED"
            assert len(changed) == len(AGENDA)
            (fx.root / "fair-notes/agenda.md").write_bytes(bytes(changed))
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--confirm", preview["token"], *confirm)
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert_names(result, REASONS["token"], what="the refusal")
    data = receipt(result)
    reasons = set()
    for item in data["lines"]:
        assert item["verdict"] == "refused", item
        reasons.add(item.get("reason"))
    assert data["lines"] and len(reasons) == 1, ("each line must give the one token reason", data["lines"])
    assert REASONS["token"] in str(reasons.pop()).lower()
    assert not journal_lines(fx.root), "a refused confirmation wrote a journal line"
    assert_unique(fx.root)


# =============================================================================================================== #
# AC4: a mixed call keeps the two kinds apart                                                                     #
# =============================================================================================================== #

def test_ac4_mixed_call_files_the_named_batch_and_previews_the_inferred(fx):
    loose_files(fx)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    digest = sha(fx.root / "fair-notes/agenda.md")
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", "--inferred", "harvest-fair")
    assert (fx.root / "harvest-fair/stalls.md").read_bytes() == STALLS, "an inferred file moved"
    assert_not_filed(fx.root, destination("harvest-fair/stalls.md", folder="harvest-fair"))
    assert not (fx.root / "fair-notes/agenda.md").exists(), "the named file was not moved"
    data = receipt(result)
    assert_filed(fx.root, destination("fair-notes/agenda.md"), digest, kind="named", data=data,
                 source="fair-notes/agenda.md")
    assert line(data, "harvest-fair/stalls.md")["verdict"] == "previewed"
    assert TOKEN.fullmatch(str(data.get("token"))), data
    # The token is bound to the inferred set alone: it confirms the folder as previewed.
    confirmed = receipt(bring(fx, PROJECT, "--confirm", data["token"], "harvest-fair"))
    assert_filed(fx.root, destination("harvest-fair/stalls.md", folder="harvest-fair"), sha_bytes(STALLS),
                 kind="confirmed", data=confirmed, source="harvest-fair/stalls.md")
    assert_unique(fx.root)


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def test_ac4_a_named_refusal_moves_none_of_the_named_batch_and_the_preview_still_shows(fx):
    loose_files(fx)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    plant(fx.root, "shared/invented-flyer.txt", b"An invented flyer in a kernel folder.\n")
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", "--named", "shared/invented-flyer.txt",
                   "--inferred", "harvest-fair")
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert_names(result, REASONS["area"], what="the refusal")
    preview_of(result, ["harvest-fair/stalls.md"])
    data = receipt(result)
    assert_refused(data, "shared/invented-flyer.txt", REASONS["area"])
    assert line(data, "fair-notes/agenda.md")["verdict"] == "refused"
    assert line(data, "harvest-fair/stalls.md")["verdict"] == "previewed"
    assert TOKEN.fullmatch(str(data.get("token"))), "the refusal blocked the preview"
    assert_unique(fx.root)


def test_ac4_a_bad_inferred_path_never_blocks_the_named_batch(fx):
    loose_files(fx)
    plant(fx.root, "shared/invented-flyer.txt", b"An invented flyer in a kernel folder.\n")
    digest = sha(fx.root / "fair-notes/agenda.md")
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", "--inferred", "shared/invented-flyer.txt")
    assert (fx.root / "shared/invented-flyer.txt").is_file()
    assert not (fx.root / "fair-notes/agenda.md").exists(), "the bad inferred path blocked the named file"
    data = receipt(result)
    assert_filed(fx.root, destination("fair-notes/agenda.md"), digest, kind="named", data=data,
                 source="fair-notes/agenda.md")
    assert_refused(data, "shared/invented-flyer.txt", REASONS["area"])
    assert_unique(fx.root)


# =============================================================================================================== #
# AC5: a folder is never moved on its name alone                                                                  #
# =============================================================================================================== #

def test_ac5_a_named_folder_is_previewed_and_nothing_in_it_moves(fx):
    loose_files(fx)
    left = ignored_names(fx)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", "fair-notes")
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    data = preview_of(result, ["fair-notes/agenda.md", "fair-notes/budget.csv", "fair-notes/sub/outline.txt", *left])
    for source in ["fair-notes/agenda.md", "fair-notes/budget.csv", "fair-notes/sub/outline.txt"]:
        assert line(data, source)["verdict"] == "previewed"
    for source in left:
        assert line(data, source)["verdict"] == "left in place"
    assert not [item for item in data["lines"] if item["verdict"].startswith("moved")]
    assert TOKEN.fullmatch(str(data.get("token"))), data
    assert_unique(fx.root)


def test_ac5_a_confirmed_folder_is_filed_under_its_inbox_folder_and_ignored_files_stay(fx):
    loose_files(fx)
    left = ignored_names(fx)
    left_bytes = {source: (fx.root / source).read_bytes() for source in left}
    inside = ["fair-notes/agenda.md", "fair-notes/budget.csv", "fair-notes/sub/outline.txt"]
    digests = {source: sha(fx.root / source) for source in inside}
    preview = preview_of(bring(fx, PROJECT, "--named", "fair-notes"), inside)
    before = snapshot(fx.root)
    result = bring(fx, PROJECT, "--confirm", preview["token"], "fair-notes")
    after = snapshot(fx.root)
    for source in inside:
        assert not (fx.root / source).exists(), f"{source} was not moved"
        assert_filed(fx.root, INBOX + "/" + source, digests[source])
    for folder in (INBOX + "/fair-notes", INBOX + "/fair-notes/sub"):
        marker = fx.root / folder / ".tropo-studio/.tropo-folder.md"
        assert marker.is_file(), f"no folder marker for {folder}"
        assert len(records(fx.root).get(str(front(marker)["uid"]), [])) == 1, f"no folder record for {folder}"
    for source, data in left_bytes.items():
        assert (fx.root / source).read_bytes() == data, f"{source} did not stay in its folder"
        assert not (fx.root / destination(source, folder="fair-notes")).exists()
    assert_only_allowed_writes(fx.root, before, after, {s: destination(s, folder="fair-notes") for s in inside})
    data = receipt(result)
    for source in inside:
        assert_filed(fx.root, INBOX + "/" + source, digests[source], kind="confirmed", data=data, source=source)
    for source in left:
        assert line(data, source)["verdict"] == "left in place"
    assert data.get("reading") == "folder fair-notes", "the receipt does not name the folder reading"
    assert_unique(fx.root)


# =============================================================================================================== #
# AC6: preflight refuses, before any write, anything that is not a safe loose file or that intake would not file  #
# =============================================================================================================== #

def _area(fx, relative):
    plant(fx.root, relative, b"An invented file outside the loose-file area.\n")
    return [relative], (REASONS["area"],)


def _governed_folder(fx):
    plant(fx.root, "filed-notes/kept.txt", b"An invented note governed in place.\n")
    walker_ingest(fx, "filed-notes")
    plant(fx.root, "filed-notes/later.txt", b"An invented note added to the governed folder later.\n")
    return ["filed-notes/later.txt"], (REASONS["governed-folder"],)


def _companion(fx):
    plant(fx.root, "filed-notes/kept.txt", b"An invented note governed in place.\n")
    uid = walker_ingest(fx, "filed-notes")["filed-notes/kept.txt"]
    return ["filed-notes/kept.txt"], (REASONS["companion"], "link", uid)


def _symlink_file(fx):
    os.symlink("budget.csv", fx.root / "fair-notes/budget-link.csv")
    return ["fair-notes/budget-link.csv"], (REASONS["symlink"],)


def _symlinked_parent(fx):
    plant(fx.root, "real-notes/plan.txt", b"An invented plan behind a linked folder.\n")
    os.symlink("real-notes", fx.root / "linked-notes", target_is_directory=True)
    return ["linked-notes/plan.txt"], (REASONS["symlink"],)


def _live(fx):
    uid = governed_in_home(fx, INBOX + "/Guest speaker.pptx", DECK.read_bytes())
    shutil.copyfile(DECK, fx.root / "fair-notes/deck-copy.pptx")
    return ["fair-notes/deck-copy.pptx"], (REASONS["live"], "link", uid)


def _orphan(fx):
    uid = governed_in_home(fx, HOME + "/orphan-note.txt", b"An invented note filed and then carried off.\n")
    (fx.root / HOME / "orphan-note.txt").rename(fx.root / "fair-notes/orphan-note.txt")
    return ["fair-notes/orphan-note.txt"], (REASONS["orphan"], uid)


def _ambiguous(fx):
    plant(fx.root, HOME + "/first.txt", b"Invented twin bytes.\n")
    plant(fx.root, HOME + "/second.txt", b"Invented twin bytes.\n")
    fx.activate("G0")
    (fx.root / HOME / "first.txt").rename(fx.root / "fair-notes/twin.txt")
    (fx.root / HOME / "second.txt").unlink()
    return ["fair-notes/twin.txt"], (REASONS["ambiguous"],)


def _drifted(fx):
    uid = governed_in_home(fx, INBOX + "/fair-notes/agenda.md", b"An earlier invented agenda, since lost.\n")
    filed = fx.root / INBOX / "fair-notes/agenda.md"
    filed.unlink()
    (fx.root / companion_of(INBOX + "/fair-notes/agenda.md")).unlink()
    return ["fair-notes/agenda.md"], (REASONS["drifted"], uid)


def _held(fx):
    journal = fx.root / ".tropo-studio/milestone-journal.jsonl"
    journal.parent.mkdir(exist_ok=True)
    plant(fx.root, "fair-notes/held-draft.txt", b"An invented draft an open operation holds.\n")
    journal.write_text(json.dumps({"id": "invented-hold", "uid": "aaaa00000099", "target": "fair-notes/held-draft.txt"})
                       + "\n")
    from lib.project_milestones import HOLD
    return ["fair-notes/held-draft.txt"], (REASONS["held"], HOLD)


def _in_project(fx):
    plant(fx.root, HOME + "/home-note.txt", b"An invented note already in the project.\n")
    return [HOME + "/home-note.txt"], (REASONS["in-project"],)


def _same_name_twice(fx):
    return ["fair-notes/agenda.md", "fair-notes/agenda.md"], (REASONS["same-name"],)


def _same_name_casefold(fx):
    if not case_insensitive(fx.root):
        plant(fx.root, "fair-notes/AGENDA.md", b"A second invented agenda, spelled loudly.\n")
    return ["fair-notes/agenda.md", "fair-notes/AGENDA.md"], (REASONS["same-name"],)


def _same_name_nfc(fx):
    composed = unicodedata.normalize("NFC", "fair-notes/café.txt")
    decomposed = unicodedata.normalize("NFD", composed)
    plant(fx.root, composed, b"An invented cafe list.\n")
    if not (fx.root / decomposed).exists():
        plant(fx.root, decomposed, b"Another invented cafe list.\n")
    return [composed, decomposed], (REASONS["same-name"],)


def _occupied(fx):
    plant(fx.root, destination("fair-notes/agenda.md"), b"An unrelated invented agenda already in the inbox.\n")
    return ["fair-notes/agenda.md"], (REASONS["occupied"],)


def _occupied_casefold(fx):
    plant(fx.root, INBOX + "/AGENDA.md", b"An unrelated invented agenda, spelled loudly.\n")
    return ["fair-notes/agenda.md"], (REASONS["occupied"],)


def _same_name_two_folders(fx):
    plant(fx.root, "loose-notes/budget.csv", b"item,cost\nanother invented hall,90\n")
    return ["loose-notes/budget.csv"], (REASONS["same-name"],)  # beside the good fair-notes/budget.csv


def _never_files(fx, name):
    plant(fx.root, "fair-notes/" + name, b"Invented bytes intake never files.\n")
    return ["fair-notes/" + name], (REASONS["never-files"],)


def _tropoignored(fx):
    (fx.root / ".tropoignore").write_text("*.bak\n")
    plant(fx.root, "fair-notes/old.bak", b"An invented backup the Studio ignores.\n")
    return ["fair-notes/old.bak"], (REASONS["never-files"],)


def _index_unavailable(fx):
    (fx.root / "vault/00-index.sqlite").rename(fx.root / "vault/00-index.sqlite.away")
    return [], (REASONS["index"],)


def _holds_unreadable(fx):
    journal = fx.root / HOME / ".tropo-studio/milestone-journal.jsonl"
    journal.write_text("not a journal line\n" + json.dumps({"id": "after", "uid": "aaaa00000099", "target": "x"}) + "\n")
    return [], (REASONS["holds"],)


def _root_tracked(fx):
    plant(fx.root, "README.md", b"An invented readme the Studio tracks.\n")
    committed(fx, "README.md")
    return ["README.md"], (REASONS["root"], "infrastructure")


def _root_ignored(fx):
    gitignore = fx.root / ".gitignore"
    gitignore.write_text(gitignore.read_text() + "*.log\n")
    committed(fx, ".gitignore")
    plant(fx.root, "session.log", b"An invented log the Studio ignores.\n")
    return ["session.log"], (REASONS["root"], "infrastructure")


def _root_without_git_or_manifest(fx):
    (fx.root / ".git").rename(fx.root / "git-metadata-away")
    plant(fx.root, "tax-2025.pdf", b"%PDF-1.4\n% invented receipt totals for a fixture\n")
    return ["tax-2025.pdf"], (REASONS["root"], "cannot tell")


def _root_listed_in_manifest(fx):
    (fx.root / ".git").rename(fx.root / "git-metadata-away")
    plant(fx.root, "README.md", b"Invented readme shipped with the box.\n")
    plant(fx.root, "MANIFEST.md", b"| Path | Size | SHA-256 |\n|------|-----:|--------|\n"
          b"| README.md | 38 | `" + sha(fx.root / "README.md").encode() + b"` |\n")
    return ["README.md"], (REASONS["root"], "infrastructure")


REFUSALS = {
    "area-kernel-folder": lambda fx: _area(fx, "shared/invented-flyer.txt"),
    "area-vault": lambda fx: _area(fx, "vault/invented-loose.txt"),
    "area-other-project": lambda fx: ([SIBLING_HOME + "/01-inbox/Summer speaker.pptx"], (REASONS["area"],)),
    "area-docs": lambda fx: _area(fx, "docs/invented.md"),
    "area-external-work": lambda fx: _area(fx, "04-external-work/invented.txt"),
    "area-crew": lambda fx: _area(fx, ".crew/invented.txt"),
    "area-dot-folder": lambda fx: _area(fx, ".hidden-stuff/invented.txt"),
    "governed-folder": _governed_folder,
    "symlink-file": _symlink_file,
    "symlinked-parent": _symlinked_parent,
    "companion": _companion,
    "live-record": _live,
    "orphaned-record": _orphan,
    "ambiguous-set": _ambiguous,
    "drifted-file": _drifted,
    "held-by-open-operation": _held,
    "already-in-this-project": _in_project,
    "same-name-twice": _same_name_twice,
    "same-name-casefold": _same_name_casefold,
    "same-name-nfc": _same_name_nfc,
    "same-name-two-folders": _same_name_two_folders,
    "destination-occupied": _occupied,
    "destination-occupied-casefold": _occupied_casefold,
    "never-files-dot-file": lambda fx: _never_files(fx, ".secret-note.txt"),
    "never-files-office-lock": lambda fx: _never_files(fx, "~$budget.docx"),
    "never-files-temp": lambda fx: _never_files(fx, "draft.tmp"),
    "never-files-tropoignore": _tropoignored,
    "intake-index-unavailable": _index_unavailable,
    "intake-holds-unreadable": _holds_unreadable,
    "root-tracked-by-git": _root_tracked,
    "root-ignored-by-git": _root_ignored,
    "root-unclassifiable-without-git": _root_without_git_or_manifest,
    "root-listed-in-shipped-manifest": _root_listed_in_manifest,
}


@pytest.mark.parametrize("case", sorted(REFUSALS))
def test_ac6_preflight_refuses_the_whole_batch_naming_the_rule(fx, case):
    """Each case's offending path is refused with its rule's reason; the good file named beside it is not moved
    (one refusal refuses the batch); the Studio outside .tropo-studio/locks/ is byte-identical."""
    loose_files(fx)
    offending, words = REFUSALS[case](fx)
    good = "fair-notes/budget.csv"
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", good, *[a for path in offending for a in ("--named", path)])
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert_names(result, *words, what="the refusal")
    data = receipt(result)
    if offending:
        for path in dict.fromkeys(offending):
            hits = any_line(data, path)  # a line carries the on-disk path, and the spelling given when it differs
            assert hits and all(item["verdict"] == "refused" for item in hits), (path, data["lines"])
            assert any(all(w.lower() in str(item.get("reason", "")).lower() for w in words) for item in hits), (
                "the refusal does not name its rule", words, hits)
        assert line(data, good)["verdict"] == "refused", "the rest of the batch was not refused with it"
    else:  # an intake precondition: the batch's every path is refused, naming it
        assert_refused(data, good, *words)
    assert not [item for item in data["lines"] if item["verdict"].startswith("moved")]
    away = fx.root / "vault/00-index.sqlite.away"
    if away.exists():  # the uniqueness check reads the index the case had set aside
        away.rename(fx.root / "vault/00-index.sqlite")
    assert_unique(fx.root)


def test_ac6_pending_move_outside_the_actors_access_refuses(fx):
    """Intake's precondition: a pending pair operation in the project that the actor may not see refuses the batch.
    Visibility is the B4a fixture resolver; the project is public so the actor sees it, the sibling's record is
    not."""
    loose_files(fx)
    hidden = sibling_governed(fx)
    public_project(fx)
    journal = fx.root / HOME / ".tropo-studio/move-journal.jsonl"
    journal.write_text(json.dumps({"id": "invented-pending", "uid": hidden,
                                   "old": SIBLING_HOME + "/01-inbox/Summer speaker.pptx",
                                   "new": INBOX + "/Summer speaker.pptx"}) + "\n")
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", "fair-notes/budget.csv", prelude=STRICT)
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert_names(result, REASONS["pending"], what="the refusal")
    assert hidden not in result.stdout + result.stderr, "the refusal named a uid the actor may not see"
    assert_refused(receipt(result), "fair-notes/budget.csv", REASONS["pending"])
    assert_unique(fx.root)


def test_ac6_the_studio_root_is_never_scanned_and_root_files_are_only_named(fx):
    plant(fx.root, "tax-2025.pdf", b"%PDF-1.4\n% invented receipt totals for a fixture\n")
    before = snapshot(fx.root)
    result = bring(fx, PROJECT, "--inferred", ".", "--inferred", "tax-2025.pdf")
    assert_unchanged(before, snapshot(fx.root), "the Studio, excluding nothing,")
    assert_names(result, REASONS["root"], "never scanned", "only be named", what="the refusal")
    data = receipt(result)
    assert_refused(data, ".", REASONS["root"], "never scanned")
    assert_refused(data, "tax-2025.pdf", REASONS["root"], "only be named")
    assert not [item for item in data["lines"] if item["verdict"] == "previewed"], data["lines"]
    assert_unique(fx.root)


def test_ac6_files_outside_the_batch_never_block_it(fx):
    """Trouble beside the named file (a link, an orphan match, a held draft, a temp file) does not block it."""
    loose_files(fx)
    _symlink_file(fx)
    _orphan(fx)
    _held(fx)
    plant(fx.root, "fair-notes/scratch.tmp", b"invented")
    digest = sha(fx.root / "fair-notes/budget.csv")
    result = bring(fx, PROJECT, "--named", "fair-notes/budget.csv")
    assert not (fx.root / "fair-notes/budget.csv").exists(), "trouble beside the named file blocked it"
    assert_filed(fx.root, destination("fair-notes/budget.csv"), digest, kind="named", data=receipt(result),
                 source="fair-notes/budget.csv")
    assert (fx.root / "fair-notes/orphan-note.txt").is_file() and (fx.root / "fair-notes/held-draft.txt").is_file()
    assert_unique(fx.root)


# =============================================================================================================== #
# AC7: a source outside the Studio is declined before it is read                                                  #
# =============================================================================================================== #

OPEN_LOG = """import builtins, io, os, pathlib
_watch = os.path.realpath({watch!r})
_log = {log!r}
_real_open, _real_os_open = builtins.open, os.open
_real_listdir, _real_scandir = os.listdir, os.scandir
def _hit(target):
    try:
        if isinstance(target, int):
            return False
        found = os.path.realpath(os.fsdecode(os.fspath(target)))
        return found == _watch or found.startswith(_watch + os.sep)
    except Exception:
        return False
def _note(what, target):
    with _real_open(_log, 'a') as handle:
        handle.write(what + ' ' + os.fsdecode(os.fspath(target)) + '\\n')
def _open(file, *args, **kwargs):
    if _hit(file):
        _note('open', file)
    return _real_open(file, *args, **kwargs)
def _os_open(path, *args, **kwargs):
    if _hit(path):
        _note('os.open', path)
    return _real_os_open(path, *args, **kwargs)
def _listdir(path='.'):
    if _hit(path):
        _note('listdir', path)
    return _real_listdir(path)
def _scandir(path='.'):
    if _hit(path):
        _note('scandir', path)
    return _real_scandir(path)
builtins.open = io.open = _open
os.open, os.listdir, os.scandir = _os_open, _listdir, _scandir
_accessor = getattr(pathlib, '_NormalAccessor', None)
if _accessor is not None:
    for _name, _fn in (('open', _os_open), ('listdir', _listdir), ('scandir', _scandir)):
        if hasattr(_accessor, _name):
            setattr(_accessor, _name, staticmethod(_fn))
"""


def test_ac7_a_file_outside_the_studio_is_declined_unopened_and_the_drop_route_named(fx, tmp_path):
    loose_files(fx)
    elsewhere = tmp_path / "elsewhere"
    plant(elsewhere, "invented-outside.txt", b"An invented file that lives outside the Studio.\n")
    plant(elsewhere, "folder/inside-it.txt", b"Another invented outside file.\n")
    outside_bytes = snapshot(elsewhere)
    log = tmp_path / "opened.log"
    relative = os.path.relpath(elsewhere / "invented-outside.txt", fx.root)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", str(elsewhere / "invented-outside.txt"), "--named", relative,
                   "--inferred", str(elsewhere / "folder"),
                   prelude=OPEN_LOG.format(watch=str(elsewhere), log=str(log)))
    assert snapshot(elsewhere) == outside_bytes, "the outside files changed"
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    opened = log.read_text() if log.exists() else ""
    assert not opened, "an outside file was opened or listed:\n" + opened
    assert_names(result, REASONS["outside"], "next activation", what="the refusal")
    data = receipt(result)
    for source in (str(elsewhere / "invented-outside.txt"), relative, str(elsewhere / "folder")):
        item = assert_refused(data, source, REASONS["outside"])
        reason = item["reason"].lower()
        assert INBOX.lower() in reason and "next activation" in reason, ("the drop and return route", item)
    assert_unique(fx.root)


# =============================================================================================================== #
# AC8: a retry finishes only from its own journal, and nothing is doubled                                         #
# =============================================================================================================== #

FAULTS = {
    "after-journal": ("after-journal", ["fair-notes/agenda.md", "fair-notes/budget.csv"]),
    "between-link-and-unlink": ("after-link", ["fair-notes/agenda.md", "fair-notes/budget.csv"]),
    "after-one-move": ("after-move", ["fair-notes/agenda.md"]),
    "between-moves": ("after-move", ["fair-notes/agenda.md", "fair-notes/budget.csv"]),
}


@pytest.mark.parametrize("case", sorted(FAULTS))
def test_ac8_a_fault_then_the_same_command_finishes_from_the_journal(fx, case):
    point, named = FAULTS[case]
    loose_files(fx)
    digests = {source: sha(fx.root / source) for source in named}
    args = [PROJECT, *[a for source in named for a in ("--named", source)]]
    bring(fx, *args, env={"TROPO_BRING_FAULT": point})
    lines = open_journal_lines(fx.root)
    assert len(lines) == 1, ("the fault must leave the batch's one journal line open", journal_lines(fx.root))
    journaled = lines[0]
    assert journaled.get("kind") == "named" and journaled.get("project") == PROJECT, journaled
    assert [(f["source"], f["destination"], f["sha256"]) for f in journaled["files"]] == [
        (source, destination(source), digests[source]) for source in named], journaled
    first_source, first_destination = fx.root / named[0], fx.root / destination(named[0])
    if point == "after-journal":
        assert all((fx.root / source).is_file() for source in named) and not first_destination.exists()
    elif point == "after-link":
        assert first_source.is_file() and first_destination.is_file()
        assert os.stat(first_source).st_ino == os.stat(first_destination).st_ino, "the link names another inode"
    else:
        assert not first_source.exists() and first_destination.is_file()
        assert_not_filed(fx.root, destination(named[0]))
        if len(named) > 1:
            assert (fx.root / named[1]).is_file() and not (fx.root / destination(named[1])).exists()
    data = receipt(bring(fx, *args))
    for source in named:
        assert not (fx.root / source).exists()
        assert_filed(fx.root, destination(source), digests[source], kind="named", data=data, source=source)
    assert not open_journal_lines(fx.root), "the retry did not close the journal line"
    assert_unique(fx.root)


def test_ac8_a_fault_during_filing_then_the_same_command_finishes(fx):
    loose_files(fx)
    named = ["fair-notes/agenda.md", "fair-notes/budget.csv"]
    digests = {source: sha(fx.root / source) for source in named}
    args = [PROJECT, *[a for source in named for a in ("--named", source)]]
    refuse_membership_edges(fx.root)
    bring(fx, *args)
    assert all(not (fx.root / source).exists() for source in named), "the moves did not happen before filing"
    assert len(open_journal_lines(fx.root)) == 1, "a filing failure must keep the journal line open"
    allow_membership_edges(fx.root)
    data = receipt(bring(fx, *args))
    for source in named:
        assert_filed(fx.root, destination(source), digests[source], kind="named", data=data, source=source)
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_confirmed_batch_retries_from_its_journal_line_after_its_sources_moved(fx):
    """The token cannot be recomputed once a file has moved: the retry finishes from the line, which records it."""
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    plant(fx.root, "harvest-fair/route.md", ROUTE)
    preview = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"),
                         ["harvest-fair/stalls.md", "harvest-fair/route.md"])
    args = [PROJECT, "--confirm", preview["token"], "harvest-fair"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    lines = open_journal_lines(fx.root)
    assert len(lines) == 1 and lines[0].get("kind") == "confirmed" and lines[0].get("token") == preview["token"], lines
    data = receipt(bring(fx, *args))
    for source, content in (("harvest-fair/stalls.md", STALLS), ("harvest-fair/route.md", ROUTE)):
        assert_filed(fx.root, destination(source, folder="harvest-fair"), sha_bytes(content), kind="confirmed",
                     data=data, source=source)
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_an_unrelated_file_with_the_same_bytes_at_the_destination_is_a_collision(fx):
    """With no journal line, same bytes at the destination are never taken as moved."""
    loose_files(fx)
    stranger = plant(fx.root, destination("fair-notes/agenda.md"), AGENDA)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md")
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert stranger.read_bytes() == AGENDA and (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA
    assert_not_filed(fx.root, destination("fair-notes/agenda.md"))
    assert_names(result, REASONS["occupied"], what="the refusal")
    assert_refused(receipt(result), "fair-notes/agenda.md", REASONS["occupied"])
    assert_unique(fx.root)


@pytest.mark.parametrize("point", ["after-journal", "before-link"])
def test_ac8_a_reserved_destination_taken_by_an_unrelated_copy_is_refused_on_retry(fx, point):
    """The line reserved the name, the bytes match, but the file there is not the journaled inode while the source
    still stands: a collision, never a move. Both files stay as they are, and the stranger is not filed."""
    loose_files(fx)
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    # Exercise both sides of the recorded link intent. Once announced, bytes alone still cannot
    # establish that this different inode is the batch's link (AC8, implementation contract §6).
    bring(fx, *args, env={"TROPO_BRING_FAULT": point})
    assert len(open_journal_lines(fx.root)) == 1, "the fault must leave the journal line open"
    stranger = plant(fx.root, destination("fair-notes/agenda.md"), AGENDA)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, *args)
    after = snapshot(fx.root, skip=(LOCKS,))
    assert (fx.root / "fair-notes/agenda.md").is_file(), "the source was removed: the copy was taken as this batch's"
    assert stranger.is_file() and stranger.read_bytes() == AGENDA, "the unrelated copy changed"
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA
    assert os.stat(stranger).st_ino != os.stat(fx.root / "fair-notes/agenda.md").st_ino
    assert_not_filed(fx.root, destination("fair-notes/agenda.md"))
    assert [c for c in changes(before, after) if c != JOURNAL] == [], changes(before, after)
    assert_refused(receipt(result), "fair-notes/agenda.md", REASONS["occupied"])
    assert_unique(fx.root)


def test_ac8_a_destination_rewritten_after_its_move_is_not_taken_as_moved(fx):
    """Table row 8. The batch recorded the move, but the file at the reserved name no longer holds the journaled
    bytes (rewritten in place): it is the file this batch moved, changed since. It is not filed as brought, and
    nothing touches it; the line says `moved, not filed` with the activation to file it, never `refused`. As AC9 says
    (ruling C, repair round 3), the line stays open and releases only that destination's hold: the next activation
    files the file as it is, and the same command then reports it moved under that uid and closes the line."""
    loose_files(fx)
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    target = fx.root / destination("fair-notes/agenda.md")
    assert not (fx.root / "fair-notes/agenda.md").exists() and target.is_file(), "the fault must leave the file moved"
    other = b"Different invented bytes, written over the moved file afterwards.\n"
    target.write_bytes(other)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, *args)
    assert [c for c in changes(before, snapshot(fx.root, skip=(LOCKS,))) if c != JOURNAL] == [], "more than the journal"
    assert target.read_bytes() == other
    assert_not_filed(fx.root, destination("fair-notes/agenda.md"))
    item = line(receipt(result), "fair-notes/agenda.md")
    assert item["verdict"] == "moved, not filed", item
    assert "changed at its destination" in item["reason"] and "project activation" in item["reason"], item
    assert len(open_journal_lines(fx.root)) == 1, "a moved, not filed line was closed (AC9 keeps it open)"
    assert "released" in steps_of(fx.root, "fair-notes/agenda.md"), journal_lines(fx.root)
    fx.activate("R8")
    uid = str(front(fx.root / companion_of(destination("fair-notes/agenda.md")))["uid"])
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination("fair-notes/agenda.md"), sha_bytes(other), kind="named", data=data,
                 source="fair-notes/agenda.md")
    assert line(data, "fair-notes/agenda.md")["uid"] == uid
    assert not open_journal_lines(fx.root), "the line was not closed once the file was filed"
    assert_unique(fx.root)


RACE = """import os, shutil, pathlib
_target = os.path.realpath({target!r})
_bytes = {data!r}
def _plant(dst):
    try:
        found = os.path.realpath(os.fsdecode(os.fspath(dst)))
    except Exception:
        return
    if found == _target and not os.path.lexists(found):
        os.makedirs(os.path.dirname(found), exist_ok=True)
        with open(found, 'wb') as handle:
            handle.write(_bytes)
def _wrap(real):
    def wrapped(src, dst, *args, **kwargs):
        _plant(dst)
        return real(src, dst, *args, **kwargs)
    return wrapped
for _name in ('link', 'rename', 'replace'):
    setattr(os, _name, _wrap(getattr(os, _name)))
shutil.move = _wrap(shutil.move)
shutil.copyfile = _wrap(shutil.copyfile)
shutil.copy2 = _wrap(shutil.copy2)
_accessor = getattr(pathlib, '_NormalAccessor', None)
if _accessor is not None:
    for _name, _os_name in (('link_to', 'link'), ('link', 'link'), ('rename', 'rename'), ('replace', 'replace')):
        if hasattr(_accessor, _name):
            setattr(_accessor, _name, staticmethod(getattr(os, _os_name)))
"""


def test_ac8_a_destination_taken_after_preflight_is_never_replaced(fx):
    """A stranger file appears at the reserved name between preflight and the move: the move fails rather than
    replace it, and the stranger's bytes survive."""
    loose_files(fx)
    stranger = b"An unrelated invented file that took the name first.\n"
    target = fx.root / destination("fair-notes/agenda.md")
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md",
                   prelude=RACE.format(target=str(target), data=stranger))
    assert target.is_file() and target.read_bytes() == stranger, (
        "no move was attempted at the reserved name, or the stranger's file there was replaced")
    assert (fx.root / "fair-notes/agenda.md").is_file(), "the source was lost"
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA, "the source changed"
    assert_not_filed(fx.root, destination("fair-notes/agenda.md"))
    assert_refused(receipt(result), "fair-notes/agenda.md", REASONS["occupied"])
    assert_unique(fx.root)


NO_HARD_LINKS = """import errno, os, pathlib
def _refuse(src, dst, *args, **kwargs):
    raise PermissionError(errno.EPERM, 'Operation not permitted', dst)
os.link = _refuse
_accessor = getattr(pathlib, '_NormalAccessor', None)
if _accessor is not None:
    for _name in ('link_to', 'link'):
        if hasattr(_accessor, _name):
            setattr(_accessor, _name, staticmethod(_refuse))
"""


def test_ac8_a_filesystem_without_hard_links_abandons_the_line_before_any_move(fx):
    loose_files(fx)
    named = ["fair-notes/agenda.md", "fair-notes/budget.csv"]
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, *[a for s in named for a in ("--named", s)], prelude=NO_HARD_LINKS)
    after = snapshot(fx.root, skip=(LOCKS,))
    assert [c for c in changes(before, after) if c != JOURNAL] == [], changes(before, after)
    lines = journal_lines(fx.root)
    assert lines and not open_journal_lines(fx.root), ("the line must be closed as abandoned", lines)
    assert any(item.get("abandoned") for item in lines), lines
    data = receipt(result)
    for source in named:
        assert_refused(data, source, REASONS["hard-link"])
    assert_unique(fx.root)


# =============================================================================================================== #
# AC9: every call prints one receipt, with a line per file                                                        #
# =============================================================================================================== #

def _case_named(fx):
    loose_files(fx)
    return [PROJECT, "--named", "fair-notes/agenda.md", "--named", "fair-notes/budget.csv"]


def _case_preview(fx):
    loose_files(fx)
    ignored_names(fx)
    return [PROJECT, "--inferred", "fair-notes", "--inferred", "loose-notes/idea.txt"]


def _case_confirm(fx):
    loose_files(fx)
    token = preview_of(bring(fx, PROJECT, "--inferred", "fair-notes"), ["fair-notes/agenda.md"])["token"]
    return [PROJECT, "--confirm", token, "fair-notes"]


def _case_mixed(fx):
    loose_files(fx)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    return [PROJECT, "--named", "fair-notes/agenda.md", "--inferred", "harvest-fair"]


def _case_named_folder(fx):
    loose_files(fx)
    ignored_names(fx)
    return [PROJECT, "--named", "fair-notes"]


def _case_refusal(fx):
    loose_files(fx)
    _companion(fx)
    return [PROJECT, "--named", "fair-notes/budget.csv", "--named", "filed-notes/kept.txt"]


def _case_outside(fx):
    loose_files(fx)
    outside = Path(tempfile.mkdtemp(prefix="bring-outside-")).resolve()
    fx.addCleanup(shutil.rmtree, outside, True)
    plant(outside, "invented.txt", b"An invented outside file.\n")
    return [PROJECT, "--named", str(outside / "invented.txt")]


def _case_collision(fx):
    loose_files(fx)
    plant(fx.root, destination("fair-notes/agenda.md"), AGENDA)
    return [PROJECT, "--named", "fair-notes/agenda.md"]


def _case_not_filed(fx):
    loose_files(fx)
    refuse_membership_edges(fx.root)
    return [PROJECT, "--named", "fair-notes/agenda.md"]


def _case_mixed_confirm(fx):
    """The confirmation of a mixed request's preview, which lists the request's named file too (repair round 3, E)."""
    loose_files(fx)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    token = receipt(bring(fx, PROJECT, "--named", "fair-notes/agenda.md", "--inferred", "harvest-fair"))["token"]
    return [PROJECT, "--confirm", token, "harvest-fair"]


RECEIPT_CASES = {  # name: (setup, writes)
    "named": (_case_named, True),
    "preview": (_case_preview, False),
    "confirm": (_case_confirm, True),
    "mixed": (_case_mixed, True),
    "mixed-confirm": (_case_mixed_confirm, True),
    "named-folder": (_case_named_folder, False),
    "refusal": (_case_refusal, False),
    "outside": (_case_outside, False),
    "collision": (_case_collision, False),
    "moved-not-filed": (_case_not_filed, True),
}


@pytest.mark.parametrize("case", sorted(RECEIPT_CASES))
def test_ac9_the_text_and_json_receipts_agree_line_for_line(twins, case):
    """A call that writes runs once per form in two identical Studios; one that writes nothing runs both forms in
    one Studio."""
    setup, writes = RECEIPT_CASES[case]
    first = twins()
    args = setup(first)
    if writes:
        second = twins()
        # A confirm's token binds the project, the paths and the bytes, so the twin's own preview gives the same one.
        assert setup(second) == args, "the twin Studios differ"
        result = bring(first, *args)
        text = bring(second, *args, json_out=False)
    else:
        result = bring(first, *args)
        text = bring(first, *args, json_out=False)
    assert text_lines(text.stdout), "the text receipt prints no line per path:\n" + text.stdout + text.stderr
    data = receipt(result)
    assert data["lines"], data
    for item in data["lines"]:
        assert item["verdict"] in VERDICTS, item
        if item["verdict"] in ("moved", "moved, not filed"):
            assert item.get("kind") in ("named", "confirmed") and item.get("destination"), item
        if item["verdict"] == "moved":
            assert item.get("uid"), item
        if item["verdict"] in ("refused", "moved, not filed"):
            assert item.get("reason"), item
    assert_agree(text, data, twin=writes)
    if case == "moved-not-filed":  # finish the open batch, so the uniqueness check reads a finished Studio
        allow_membership_edges(first.root)
        assert [i["verdict"] for i in receipt(bring(first, *args))["lines"]] == ["moved"]
    assert_unique(first.root)


def test_ac9_a_forced_filing_failure_says_moved_not_filed_and_the_same_command_files_it(fx):
    loose_files(fx)
    digest = sha(fx.root / "fair-notes/agenda.md")
    refuse_membership_edges(fx.root)
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md")
    assert not (fx.root / "fair-notes/agenda.md").exists(), "the named file was not moved"
    assert_names(result, "moved, not filed")
    first = receipt(result)
    item = line(first, "fair-notes/agenda.md")
    assert item["verdict"] == "moved, not filed" and item.get("reason"), item
    assert item.get("kind") == "named" and item.get("destination") == destination("fair-notes/agenda.md"), item
    assert len(open_journal_lines(fx.root)) == 1
    allow_membership_edges(fx.root)
    second = receipt(bring(fx, PROJECT, "--named", "fair-notes/agenda.md"))
    assert_filed(fx.root, destination("fair-notes/agenda.md"), digest, kind="named", data=second,
                 source="fair-notes/agenda.md")
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


AFTER_LINK = """import os
_target = os.path.realpath({target!r})
_real_link = os.link
_done = []
def _link(src, dst, *args, **kwargs):
    _real_link(src, dst, *args, **kwargs)
    if not _done and os.path.realpath(os.fsdecode(os.fspath(dst))) == _target:
        _done.append(1)
        {hook}
os.link = _link
"""


def test_ac9_a_path_held_after_preflight_is_moved_not_filed_and_the_retry_files_it(fx):
    """With only= given the whole-home move pass is skipped, and held paths are still checked: an operation that
    takes hold of the destination after preflight (here, the moment the file is linked there) leaves the file moved
    and not filed, with the hold named; once the hold is gone the same command files it."""
    loose_files(fx)
    target = destination("fair-notes/agenda.md")
    journal = fx.root / HOME / ".tropo-studio/milestone-journal.jsonl"
    hold = json.dumps({"id": "invented-hold", "uid": "aaaa00000099", "target": target})
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", prelude=AFTER_LINK.format(
        target=str(fx.root / target), hook=f"open({str(journal)!r}, 'w').write({hold!r} + '\\n')"))
    assert not (fx.root / "fair-notes/agenda.md").exists() and (fx.root / target).is_file(), "the file did not move"
    assert_not_filed(fx.root, target)
    item = line(receipt(result), "fair-notes/agenda.md")
    assert item["verdict"] == "moved, not filed" and "held" in item.get("reason", ""), item
    assert len(open_journal_lines(fx.root)) == 1
    journal.unlink()
    data = receipt(bring(fx, PROJECT, "--named", "fair-notes/agenda.md"))
    assert_filed(fx.root, target, sha_bytes(AGENDA), kind="named", data=data, source="fair-notes/agenda.md")
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac9_an_identity_that_changed_after_preflight_is_moved_not_filed_and_the_retry_reclassifies_it(fx):
    """Preflight read the file as new. Before filing, a governed file of the same name in the project goes missing,
    so the file now reads as drifted: it is moved and not filed, with the reason. Each retry classifies it again:
    still drifted while the other file is missing, filed once it is back."""
    loose_files(fx)
    other = HOME + "/notes/agenda.md"
    earlier = b"An earlier invented agenda, filed in the project.\n"
    governed_in_home(fx, other, earlier)
    target = destination("fair-notes/agenda.md")
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    result = bring(fx, *args, prelude=AFTER_LINK.format(target=str(fx.root / target),
                                                         hook=f"os.unlink({str(fx.root / other)!r})"))
    assert (fx.root / target).is_file() and not (fx.root / other).exists()
    assert_not_filed(fx.root, target)
    item = line(receipt(result), "fair-notes/agenda.md")
    assert item["verdict"] == "moved, not filed" and "drifted" in item.get("reason", ""), item
    again = line(receipt(bring(fx, *args)), "fair-notes/agenda.md")
    assert again["verdict"] == "moved, not filed" and "drifted" in again.get("reason", ""), again
    assert_not_filed(fx.root, target)
    plant(fx.root, other, earlier)
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, target, sha_bytes(AGENDA), kind="named", data=data, source="fair-notes/agenda.md")
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac9_the_receipt_names_no_uid_the_actor_may_not_see(fx):
    """A copy of a record the actor may not see is refused without naming that record, in either form."""
    loose_files(fx)
    hidden = sibling_governed(fx)
    public_project(fx)
    shutil.copyfile(DECK, fx.root / "fair-notes/deck-copy.pptx")
    result = bring(fx, PROJECT, "--named", "fair-notes/deck-copy.pptx", prelude=STRICT)
    text = bring(fx, PROJECT, "--named", "fair-notes/deck-copy.pptx", json_out=False, prelude=STRICT)
    assert (fx.root / "fair-notes/deck-copy.pptx").is_file(), "a copy of a governed record was moved"
    assert_names(text, "refused:", "fair-notes/deck-copy.pptx", REASONS["pending"], what="the text refusal")
    data = receipt(result)
    assert line(data, "fair-notes/deck-copy.pptx")["verdict"] == "refused"
    for output in (json.dumps(data), text.stdout + text.stderr):
        assert hidden not in output and "Summer speaker" not in output, "the receipt named what the actor may not see"
    assert_unique(fx.root)


def test_ac9_a_filed_file_the_person_renamed_since_is_still_reported_under_the_uid_recorded(fx):
    """Row 12, recorded filed: the file was brought and filed, then the person renamed it in the inbox. The same
    command preserves its historical UID without falsely crediting an unverified current location or filing."""
    loose_files(fx)
    source, target = "fair-notes/agenda.md", destination("fair-notes/agenda.md")
    args = [PROJECT, "--named", source]
    uid = line(receipt(bring(fx, *args)), source)["uid"]
    os.rename(fx.root / target, fx.root / (target + ".kept.md"))
    result = bring(fx, *args)
    item = line(receipt(result), source)
    assert (item["verdict"], item.get("previous_uid")) == ("moved", uid), item
    assert not item.get("uid") and item["location_status"] == "unresolved" and result.returncode == 1, item
    assert (fx.root / (target + ".kept.md")).read_bytes() == AGENDA
    assert not open_journal_lines(fx.root), "reporting uncertainty must not reopen completed history"
    # A223 event100: an activation may register elsewhere, but does not establish the reserved destination.
    assert "next activation" not in item["reason"] and "journaled destination" in item["reason"]
    fx.activate("R8closed")
    continued = bring(fx, *args)
    current = line(receipt(continued), source)
    assert continued.returncode == 1 and not current.get("uid") and current["previous_uid"] == uid, current
    assert current["observed_registrations"] == [dict(uid=uid, path=target + ".kept.md")]
    assert records_naming(fx.root, target, target + ".kept.md") == [uid]
    assert not (fx.root / target).exists() and not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac9_a_file_recorded_filed_stays_filed_while_its_batch_line_waits_for_another(fx):
    """Row 12 on an open line: the batch's other file was changed where it landed (row 8), so the line stays open
    after this one is filed and recorded. The person renames the filed one; the same command still reports it moved
    under its historical UID, with current placement and filing unresolved until the index establishes them."""
    loose_files(fx)
    changed, filed_one = "fair-notes/agenda.md", "fair-notes/budget.csv"
    args = [PROJECT, "--named", changed, "--named", filed_one]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    (fx.root / destination(changed)).write_bytes(AGENDA + b"An invented line added in the inbox.\n")
    uid = line(receipt(bring(fx, *args)), filed_one)["uid"]
    assert open_journal_lines(fx.root), "the premise: the changed file keeps the batch's line open"
    os.rename(fx.root / destination(filed_one), fx.root / (destination(filed_one) + ".kept.csv"))
    result = bring(fx, *args)
    item = line(receipt(result), filed_one)
    assert (item["verdict"], item.get("previous_uid")) == ("moved", uid), item
    assert not item.get("uid") and item["location_status"] == "unresolved" and result.returncode == 1, item
    assert (fx.root / (destination(filed_one) + ".kept.csv")).read_bytes() == BUDGET
    assert open_journal_lines(fx.root)
    assert "journaled destination" in item["reason"] and "next activation" not in item["reason"], item
    fx.activate("R8open")
    continued = bring(fx, *args)
    current = line(receipt(continued), filed_one)
    observed = destination(filed_one) + ".kept.csv"
    assert continued.returncode == 1 and not current.get("uid") and current["previous_uid"] == uid, current
    assert current["observed_registrations"] == [dict(uid=uid, path=observed)], current
    assert records_naming(fx.root, destination(filed_one), observed) == [uid]
    assert (fx.root / observed).read_bytes() == BUDGET and open_journal_lines(fx.root)
    assert_unique(fx.root)


# =============================================================================================================== #
# AC10: the ordinary route carries it                                                                             #
# =============================================================================================================== #

def test_ac10_new_with_named_files_creates_the_project_then_brings_them(fx_new):
    fx = fx_new
    loose_files(fx)
    digest = sha(fx.root / "fair-notes/agenda.md")
    result = cli(fx.root, "new", "Autumn Fair", "--named", "fair-notes/agenda.md")
    home = "projects/autumn-fair"
    assert (fx.root / home / ".tropo-studio/.tropo-folder.md").is_file(), "new did not create the project home"
    project = str(front(fx.root / home / ".tropo-studio/.tropo-folder.md")["uid"])
    assert not (fx.root / "fair-notes/agenda.md").exists(), "new did not bring the named file"
    assert_filed(fx.root, destination("fair-notes/agenda.md", home), digest, project=project)
    data = json.loads(result.stdout)
    assert data.get("project") == project, data
    assert_filed(fx.root, destination("fair-notes/agenda.md", home), digest, project=project, kind="named",
                 data=data["bring"], source="fair-notes/agenda.md")
    # Step 3 says so too: the project record new makes declares no scope of its own.
    assert "extraction_scope" not in front(governed_path.resolve_governed_path(project, fx.root))
    assert_unique(fx.root)


@pytest.mark.parametrize("title", ["spring", "spring workshop"])
def test_ac10_new_that_finds_a_match_brings_nothing_and_says_so(fx_new, title):
    fx = fx_new
    loose_files(fx)
    result = cli(fx.root, "new", title, "--named", "fair-notes/agenda.md")
    assert (fx.root / "fair-notes/agenda.md").is_file(), "a match brought the named file: it left its source"
    landed = sorted(p.relative_to(fx.root).as_posix() for p in fx.root.glob("projects/*/01-inbox/agenda.md"))
    assert not landed, ("a match brought the named file", landed)
    for home in sorted(fx.root.glob("projects/*")):
        assert_not_filed(fx.root, home.relative_to(fx.root).as_posix() + "/01-inbox/agenda.md")
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA, "the named file changed"
    data = json.loads(result.stdout) if result.stdout.strip().startswith("{") else {}
    assert "nothing brought" in json.dumps(data.get("bring", "")).lower(), ("the receipt must say so", result.stdout,
                                                                             result.stderr)
    assert_unique(fx.root)


def test_ac10_new_with_a_refused_named_path_still_creates_the_project_and_exits_1(fx_new):
    """`new` creates the project; the bring that follows refuses its named batch whole (one path is in a kernel
    folder). The command says so: exit 1, the refusal in the receipt, and nothing moved."""
    fx = fx_new
    loose_files(fx)
    plant(fx.root, "shared/invented-flyer.txt", b"An invented flyer in a kernel folder.\n")
    result = cli(fx.root, "new", "Winter Fair", "--named", "fair-notes/agenda.md",
                 "--named", "shared/invented-flyer.txt")
    home = fx.root / "projects/winter-fair"
    assert (home / ".tropo-studio/.tropo-folder.md").is_file(), "the refusal stopped new from creating the project"
    assert (fx.root / "fair-notes/agenda.md").is_file(), "a refused batch moved the named file"
    assert (fx.root / "shared/invented-flyer.txt").is_file()
    assert result.returncode == 1, ("a refused bring must exit 1", result.returncode, result.stdout, result.stderr)
    data = json.loads(result.stdout)
    assert data.get("project") == str(front(home / ".tropo-studio/.tropo-folder.md")["uid"]), data
    assert_refused(data["bring"], "shared/invented-flyer.txt", REASONS["area"])
    assert line(data["bring"], "fair-notes/agenda.md")["verdict"] == "refused"
    assert_unique(fx.root)


def test_ac10_new_receipt_next_names_bring(fx_new):
    result = cli(fx_new.root, "new", "Quiet Fair")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "bring" in json.loads(result.stdout)["next"], "new's receipt `next` does not name bring"
    assert "only a file name or path the person literally gave" in json.loads(result.stdout)["next"]
    assert_unique(fx_new.root)


@pytest.mark.parametrize("verb", ["new", "bring"])
def test_ac10_help_says_what_named_means(fx, verb):
    """An agent reads --help before choosing a flag, so the help itself says what is named (AC13)."""
    result = cli(fx.root, verb, "--help")
    said_help = " ".join(result.stdout.split())
    assert "only a file name or path the person literally gave, or a file they selected" in said_help, said_help
    assert "resolved from a description" in said_help and "move it only on their yes" in said_help, said_help


def test_ac10_every_receipt_says_what_named_means_and_gives_ready_lines(fx):
    """One ready sentence per file, source -> destination, in the text and the JSON receipt, with the definition;
    the token stays the text receipt's last line."""
    loose_files(fx)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    waiting = f"Not moved, waiting for your yes: harvest-fair/stalls.md -> {destination('harvest-fair/stalls.md')}"
    text = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", "--inferred", "harvest-fair/stalls.md",
                 json_out=False)
    sentences = [row.strip() for row in text.stdout.splitlines() if row.strip().startswith("- ")]
    assert f"- Moved: fair-notes/agenda.md -> {destination('fair-notes/agenda.md')}" in sentences, text.stdout
    assert "- " + waiting in sentences, text.stdout
    assert "rule: Named means only a file name or path the person literally gave" in text.stdout, text.stdout
    assert text.stdout.strip().splitlines()[-1].startswith("token: "), text.stdout
    data = receipt(bring(fx, PROJECT, "--named", "fair-notes/budget.csv", "--inferred", "harvest-fair/stalls.md"))
    assert data["relay"] == [f"Moved: fair-notes/budget.csv -> {destination('fair-notes/budget.csv')}", waiting], data
    assert "literally gave" in data["rule"], data
    refused = receipt(bring(fx, PROJECT, "--named", "fair-notes/no-such-file.txt"))
    assert refused["relay"] == ["Not moved: fair-notes/no-such-file.txt (not found)"], refused
    assert_unique(fx.root)


def playbook_step3():
    text = (TOOLS.parents[0] / "playbooks/57a87001.md").read_text()
    start = re.search(r"^3\. \*\*", text, re.M)
    end = re.search(r"^4\. \*\*", text, re.M)
    assert start and end and start.start() < end.start(), "Start a Project has no Step 3"
    return text[start.start():end.start()]


def test_ac10_start_a_project_step3_carries_mikes_rule_and_its_commands_run_in_order(fx_new):
    """Step 3 carries the rule in Mike's words, says a description is inferred, covers folders, and shows the named,
    preview and confirm commands; run in order in a fixture Studio, with the uid and token taken from each preceding
    receipt, they produce AC1's and AC3's outcomes."""
    fx = fx_new
    step3 = playbook_step3()
    assert MIKE in step3, "Step 3 does not carry Mike's rule in his words"
    assert re.search(r"descri\w*[^.]*inferred", step3, re.I | re.S), "Step 3 does not say a description is inferred"
    assert "folder" in step3.lower(), "Step 3 does not say folders are previewed"
    # Mike asked for a per-file receipt: the reply relays each move as source -> destination, and says what was only
    # previewed and what was refused, or shows the complete receipt.
    assert re.search(r"source\s*(→|->)\s*destination", step3), "Step 3 does not ask for each move as source → destination"
    for words in ("only previewed", "refused", "complete receipt"):
        assert words in step3, f"Step 3 does not tell the agent to relay {words!r}"
    commands = [text.strip() for text in step3.splitlines()
                if text.strip().startswith("python3 vault/tools/tropo-project.py")]
    for flag in ("--named", "--inferred", "--confirm"):
        assert any(flag in command for command in commands), f"Step 3 shows no {flag} command"
    plant(fx.root, "fair-notes/agenda.md", AGENDA)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    plant(fx.root, "harvest-fair/route.md", ROUTE)
    state = {"uid": None, "token": None, "previewed": [], "home": None}
    for command in commands:
        # Placeholders are filled from the word before them: --as the actor, new the name, bring the uid the `new`
        # receipt gave, --named the person's file, --inferred the folder the agent found, --confirm the token the
        # preview gave; the placeholders after the token are the paths that preview listed.
        words = [w for w in shlex.split(command)[2:] if w != "..."]
        filled, previous, after_token, expanded = [], None, False, False
        for word in words:
            if re.fullmatch(r"<[^>]+>", word):
                if previous == "--as":
                    word = "researcher"
                elif previous == "new":
                    word = "Harvest Fair"
                elif previous == "bring":
                    word = state["uid"]
                elif previous == "--named":
                    word = "fair-notes/agenda.md"
                elif previous == "--inferred":
                    word = "harvest-fair"
                elif previous == "--confirm":
                    word, after_token = state["token"], True
                elif after_token:
                    if not expanded:
                        filled.extend(state["previewed"])
                        expanded = True
                    previous = word
                    continue
                else:
                    raise AssertionError("an unrecognised placeholder in Step 3: " + word)
            filled.append(word)
            previous = word
        assert filled[0] == "--as" and filled[2] in ("new", "bring"), command
        if filled[2] == "bring" and "--json" not in filled:
            filled.append("--json")
        result = cli(fx.root, *filled[2:], actor=filled[1])
        assert result.returncode == 0, (command, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        if filled[2] == "new":
            state["uid"], state["home"] = data["project"], data["home"]
            data = data.get("bring") or {}
        if "--inferred" in filled:
            state["token"] = data["token"]
            state["previewed"] = [i["source"] for i in data["lines"] if i["verdict"] == "previewed"]
            assert (fx.root / "harvest-fair/stalls.md").is_file(), "the preview moved a file"
    home = state["home"]
    assert home, "the route never created a project"
    assert_filed(fx.root, destination("fair-notes/agenda.md", home), sha_bytes(AGENDA), project=state["uid"])
    for source, content in (("harvest-fair/stalls.md", STALLS), ("harvest-fair/route.md", ROUTE)):
        assert_filed(fx.root, destination(source, home, folder="harvest-fair"), sha_bytes(content),
                     project=state["uid"])
    assert_unique(fx.root)


# =============================================================================================================== #
# AC11: in a shared Git checkout, bring is current before it moves anything                                      #
# =============================================================================================================== #

def shared_checkout(fx, tmp_path, *, reachable):
    """`main` with an upstream one commit ahead. The remote is reachable or not; the Studio's own sync tool is
    installed, as the activation suite installs it."""
    git_run("branch", "-M", "main", cwd=fx.root)
    origin = tmp_path / "upstream"
    git_run("clone", "-q", str(fx.root), str(origin), cwd=fx.root)
    git_run("-c", "user.name=fixture", "-c", "user.email=f@example.org", "commit", "-q", "--allow-empty",
            "-m", "advance shared main", cwd=origin)
    url = str(origin) if reachable else str(origin) + "-unavailable"
    git_run("remote", "add", "origin", url, cwd=fx.root)
    tools = fx.root / "vault/tools"
    tools.mkdir(exist_ok=True)
    shutil.copyfile(TOOLS / "tropo-sync.py", tools / "tropo-sync.py")
    return origin


def head(path):
    return git_run("rev-parse", "HEAD", cwd=path).stdout.strip()


# What a fetch writes inside .git, and only that (Argus, 3 Dec 04:46Z): the ordinary sync AC11 requires fetches, and
# a fetch writes these even when it fails. HEAD, the index, refs/heads/*, the reflogs and every other byte stay in.
FETCH_WRITES = (".git/FETCH_HEAD", ".git/refs/remotes", ".git/objects/pack")


def checkout_view(root):
    view = snapshot(root, skip=(LOCKS, *FETCH_WRITES))
    packed = view.get(".git/packed-refs")
    if isinstance(packed, bytes):  # the remote entries of packed-refs are a fetch's; the rest are not
        view[".git/packed-refs"] = b"".join(entry for entry in packed.splitlines(True) if b" refs/remotes/" not in entry)
    return view


def assert_refused_sync_left_the_checkout(before, after):
    """The working tree outside .tropo-studio/locks/ is byte-identical, .git/HEAD, .git/index and refs/heads/* are
    unchanged, and so is the rest of .git outside what a fetch writes."""
    tree = [key for key in changes(before, after) if key != ".git" and not key.startswith(".git/")]
    assert not tree, f"the working tree outside .tropo-studio/locks/ changed: {tree}"
    for key in sorted({".git/HEAD", ".git/index", *[k for k in {*before, *after} if k.startswith(".git/refs/heads/")]}):
        assert before.get(key) == after.get(key), f"{key} changed: the checkout moved before the refusal"
    assert_unchanged(before, after, "the checkout outside what a fetch writes")


def test_ac11_a_sync_that_cannot_confirm_the_checkout_refuses_before_any_move(fx, tmp_path):
    loose_files(fx)
    shared_checkout(fx, tmp_path, reachable=False)
    before = checkout_view(fx.root)
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md")
    assert_refused_sync_left_the_checkout(before, checkout_view(fx.root))
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA
    text = said(result)
    assert REASONS["cure"] in text, "the refusal does not name the cure"
    assert "sync" in text or "current" in text, "the refusal does not name the cause"
    assert_unique(fx.root)


MOVED_THEN_REFUSED = """from lib import project_bring
_real_sync_reason = project_bring.sync_reason
def _moved_then_refused(run):
    _real_sync_reason(run)  # the ordinary sync: here it fast-forwards the checkout
    return 'a slip: refused only after the sync had moved the branch'
project_bring.sync_reason = _moved_then_refused
"""


def test_ac11_a_sync_that_moves_the_branch_before_refusing_fails_the_comparison(fx, tmp_path):
    """The narrowed comparison still sees a moved checkout: a slip that refuses only after the sync fast-forwarded
    `main` turns the refusal test's check red, naming refs/heads/main."""
    loose_files(fx)
    shared_checkout(fx, tmp_path, reachable=True)
    before = checkout_view(fx.root)
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", prelude=MOVED_THEN_REFUSED)
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA, "the slip still moved the file"
    assert_names(result, "a slip", what="the refusal")
    with pytest.raises(AssertionError) as caught:
        assert_refused_sync_left_the_checkout(before, checkout_view(fx.root))
    assert "refs/heads/main" in str(caught.value), caught.value
    assert_unique(fx.root)


def test_ac11_an_actor_with_no_supported_sync_refuses_and_nothing_syncs_as_anyone_else(fx, tmp_path):
    """A person has no supported sync. With an upstream that a sync could reach, the checkout is left exactly as it
    was (no fetch, no fast-forward): nothing synced in anyone's name."""
    loose_files(fx)
    plant(fx.root, "vault/files/aaaa00000050.md",
          b'---\nuid: "aaaa00000050"\ntype: principal\nprincipal_class: human\nstatus: active\nstate: active\n'
          b'name: "Pat Example"\nslug_aliases: [pat]\nschema_version: 2\n---\nAn invented person.\n')
    freshen(fx, "aaaa00000050")
    shared_checkout(fx, tmp_path, reachable=True)
    before_head = head(fx.root)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", actor="pat")
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert head(fx.root) == before_head and not (fx.root / ".git/FETCH_HEAD").exists(), "a sync ran"
    text = said(result)
    assert REASONS["cure"] in text, "the refusal does not name the cure"
    assert "sync" in text, "the refusal does not name the cause"
    assert_unique(fx.root)


def test_ac11_with_the_sync_succeeding_bring_moves_and_files(fx, tmp_path):
    loose_files(fx)
    origin = shared_checkout(fx, tmp_path, reachable=True)
    digest = sha(fx.root / "fair-notes/agenda.md")
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md")
    assert head(fx.root) == head(origin), "bring did not bring the checkout current first"
    assert not (fx.root / "fair-notes/agenda.md").exists(), "the named file was not moved"
    assert_filed(fx.root, destination("fair-notes/agenda.md"), digest, kind="named", data=receipt(result),
                 source="fair-notes/agenda.md")
    assert_unique(fx.root)


# =============================================================================================================== #
# Repair round 1 (Argus's HOLD of 6d8b310a16): letter case, lost receipts, sources that change after preflight    #
# =============================================================================================================== #

def swapped(name):
    """Another spelling of a name: its letters in the other case (a name with no letters gains none)."""
    return name.swapcase()


def any_line(data, *spellings):
    """The receipt lines for a path, whichever spelling the line carries: as given, or as it is on disk."""
    wanted = set(spellings)
    return [item for item in data["lines"] if item.get("source") in wanted or item.get("given") in wanted]


def _reserved_top_folders():
    from lib.project_inbox import _tool
    walker = _tool("tropo-import-walker")
    return sorted(set(walker.KERNEL_INGEST_NEVER) | {"projects", "docs", "04-external-work", ".crew"})


ROOT_FILES = ["README.md", "CLAUDE.md", "AGENTS.md"]


def _root_files(fx, *, with_git=True):
    for name in ROOT_FILES:
        plant(fx.root, name, f"Invented Studio file {name}.\n".encode())
    composed = unicodedata.normalize("NFC", "Café-notes.md")
    plant(fx.root, composed, b"An invented Studio file with an accented name.\n")
    if with_git:
        committed(fx, *ROOT_FILES, composed)
    else:
        (fx.root / ".git").rename(fx.root / "git-metadata-away")
        rows = "".join(f"| {name} | 1 | `{sha(fx.root / name)}` |\n" for name in [*ROOT_FILES, composed])
        plant(fx.root, "MANIFEST.md", ("| Path | Size | SHA-256 |\n|------|-----:|--------|\n" + rows).encode())
    return composed


@pytest.mark.parametrize("git_present", [True, False], ids=["with-git", "shipped-manifest"])
def test_ac6_studio_root_files_in_any_spelling_are_refused_and_never_leave(fx, git_present):
    """B1: a Studio's own root files, named in another case (and one in another Unicode normal form), are refused as
    Studio infrastructure, from Git's index or the shipped manifest; each stays where it was."""
    if not case_insensitive(fx.root):
        pytest.skip("another spelling names the same file only on a case- and normalisation-insensitive disk")
    composed = _root_files(fx, with_git=git_present)
    spellings = [swapped(name) for name in ROOT_FILES] + [unicodedata.normalize("NFD", composed).swapcase()]
    if not git_present:
        spellings.append("manifest.md")
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, *[a for name in spellings for a in ("--named", name)])
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    for name in [*ROOT_FILES, composed]:
        assert (fx.root / name).is_file(), f"{name} left its place"
    assert_names(result, REASONS["root"], "infrastructure", what="the refusal")
    data = receipt(result)
    for spelling in spellings:
        hits = any_line(data, spelling, unicodedata.normalize("NFC", spelling))
        assert hits and all(item["verdict"] == "refused" for item in hits), (spelling, data["lines"])
        assert any("infrastructure" in item.get("reason", "") for item in hits), (spelling, hits)
    assert_unique(fx.root)


def test_ac6_reserved_top_level_folders_in_any_spelling_are_refused_and_nothing_leaves(fx):
    """B1: a file in each reserved top-level folder, named through another spelling of that folder (the agent's own
    activation pointer among them), is refused as Studio structure; nothing leaves its place."""
    if not case_insensitive(fx.root):
        pytest.skip("another spelling names the same folder only on a case-insensitive disk")
    paths = []
    for top in _reserved_top_folders():
        if top == ".git":
            continue
        relative = f"{top}/invented-{top.strip('.')}.txt"
        plant(fx.root, relative, b"An invented file in reserved Studio structure.\n")
        paths.append((swapped(top) if swapped(top) != top else top.upper()) + relative[len(top):])
    paths.append("Agents/researcher/researcher-activation.md")
    before = snapshot(fx.root, skip=(LOCKS,))
    for given in paths:
        result = bring(fx, PROJECT, "--named", given)
        assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), f"the Studio, after --named {given},")
        hits = any_line(receipt(result), given)
        assert hits and hits[0]["verdict"] == "refused" and REASONS["area"] in hits[0].get("reason", ""), (given, hits)
    assert_unique(fx.root)


@pytest.mark.parametrize("where", ["reserved-folder", "git-index", "shipped-manifest"])
def test_ac6_studio_names_the_disk_spells_otherwise_are_still_refused(fx, where):
    """B1's folded comparisons: the disk itself spells the name otherwise than the reserved list, Git's index or the
    shipped manifest does (a `Templates/` folder; README.md renamed on disk to Readme.md; CLAUDE.md listed, Claude.md
    on disk). The file is still refused and never leaves its place."""
    if where == "reserved-folder":
        given = "Templates/invented-template.txt"
        plant(fx.root, given, b"An invented template in a reserved folder the disk spells with a capital.\n")
        words = (REASONS["area"],)
    elif where == "git-index":
        plant(fx.root, "README.md", b"An invented readme the Studio tracks.\n")
        committed(fx, "README.md")
        given = "Readme.md"
        os.rename(fx.root / "README.md", fx.root / "Readme.tmp-case")  # a case-only rename, in two steps
        os.rename(fx.root / "Readme.tmp-case", fx.root / given)
        words = (REASONS["root"], "infrastructure")
    else:
        (fx.root / ".git").rename(fx.root / "git-metadata-away")
        given = "Claude.md"
        plant(fx.root, given, b"An invented Studio file the manifest lists as CLAUDE.md.\n")
        plant(fx.root, "MANIFEST.md", ("| Path | Size | SHA-256 |\n|------|-----:|--------|\n"
                                       f"| CLAUDE.md | 1 | `{sha(fx.root / given)}` |\n").encode())
        words = (REASONS["root"], "infrastructure")
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", given)
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert (fx.root / given).is_file(), f"{given} left its place"
    assert_names(result, *words, what="the refusal")
    assert_refused(receipt(result), given, *words)
    assert_unique(fx.root)


def test_ac6_another_spelling_is_refused_on_every_route(fx_new):
    """B1 on each route: --named, --inferred, --confirm and new --named all refuse a reserved folder or a Studio
    root file spelled another way, and nothing moves."""
    fx = fx_new
    if not case_insensitive(fx.root):
        pytest.skip("another spelling names the same file only on a case-insensitive disk")
    loose_files(fx)
    plant(fx.root, "README.md", b"An invented readme the Studio tracks.\n")
    committed(fx, "README.md")
    pointer = "Agents/researcher/researcher-activation.md"
    before = snapshot(fx.root, skip=(LOCKS,))
    named = receipt(bring(fx, PROJECT, "--named", "readme.md"))
    inferred = receipt(bring(fx, PROJECT, "--inferred", "Agents/researcher"))
    confirmed = receipt(bring(fx, PROJECT, "--confirm", "0123456789abcdef", pointer))
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert any_line(named, "readme.md")[0]["verdict"] == "refused"
    assert not [item for item in inferred["lines"] if item["verdict"] == "previewed"], inferred["lines"]
    assert any_line(confirmed, pointer)[0]["verdict"] == "refused"
    result = cli(fx.root, "new", "Spelling Fair", "--named", "readme.md", "--named", pointer)
    assert (fx.root / "README.md").is_file() and (fx.root / "agents/researcher/researcher-activation.md").is_file()
    assert {item["verdict"] for item in json.loads(result.stdout)["bring"]["lines"]} == {"refused"}
    assert_unique(fx.root)


def test_ac1_a_file_named_in_another_case_moves_under_its_own_name(fx):
    """B1: the destination, token and journal carry the file's on-disk name, so a move never changes its case."""
    if not case_insensitive(fx.root):
        pytest.skip("another spelling names the same file only on a case-insensitive disk")
    loose_files(fx)
    result = bring(fx, PROJECT, "--named", "Fair-Notes/AGENDA.MD")
    target = fx.root / INBOX / "agenda.md"
    assert os.listdir(fx.root / INBOX).count("agenda.md") == 1, ("the file did not land under its own name",
                                                                   os.listdir(fx.root / INBOX))
    data = receipt(result)
    item = any_line(data, "Fair-Notes/AGENDA.MD", "fair-notes/agenda.md")[0]
    assert item["verdict"] == "moved" and item["source"] == "fair-notes/agenda.md", item
    assert item["destination"] == INBOX + "/agenda.md", item
    assert journal_lines(fx.root)[0]["files"][0]["source"] == "fair-notes/agenda.md"
    assert_filed(fx.root, INBOX + "/agenda.md", sha_bytes(AGENDA))
    assert target.read_bytes() == AGENDA
    assert_unique(fx.root)


FAILING_IDENTITY = """from lib import project_inbox
_real_identity = project_inbox.identity
def _identity(studio, project, walker, pairs, destination, content=None):
    if 'idea' in str(content or destination):
        raise OSError(5, 'invented read failure', str(content))
    return _real_identity(studio, project, walker, pairs, destination, content=content)
project_inbox.identity = _identity
"""


def _unreadable_idea(fx):
    path = fx.root / "loose-notes/idea.txt"
    os.chmod(path, 0)
    fx.addCleanup(os.chmod, path, 0o644)


@pytest.mark.parametrize("failure", ["unreadable-file", "identity-read"])
def test_ac4_a_preview_that_fails_after_the_named_batch_moved_still_prints_the_receipt(fx, failure):
    """B2: the named batch moves and is filed; the preview then fails on one path. That path becomes a refused line,
    and the receipt, with the named file's moved line, is printed."""
    loose_files(fx)
    prelude = None
    if failure == "unreadable-file":
        _unreadable_idea(fx)
    else:
        prelude = FAILING_IDENTITY
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", "--inferred", "loose-notes/idea.txt",
                   prelude=prelude)
    assert not (fx.root / "fair-notes/agenda.md").exists(), "the named file did not move"
    assert result.stdout.strip(), "the receipt was lost:\n" + result.stderr
    data = receipt(result)
    assert_filed(fx.root, destination("fair-notes/agenda.md"), sha_bytes(AGENDA), kind="named", data=data,
                 source="fair-notes/agenda.md")
    assert line(data, "loose-notes/idea.txt")["verdict"] == "refused", data["lines"]
    assert (fx.root / "loose-notes/idea.txt").exists()
    assert_unique(fx.root)


BRING_RAISES = """from lib import project_bring
def _raises(*args, **kwargs):
    raise RuntimeError('an invented failure inside bring')
project_bring.run_bring = _raises
"""


@pytest.mark.parametrize("failure", ["preview-fails", "bring-raises"])
def test_ac10_new_named_always_prints_news_receipt_when_its_preview_fails(fx_new, failure):
    """B2 through `new`: the project is created; then the preview fails on one path (or, injected, the bring itself
    raises). new's receipt is printed all the same, with what the bring did under it, and the call exits 1."""
    fx = fx_new
    loose_files(fx)
    _unreadable_idea(fx)
    result = cli(fx.root, "new", "Lantern Fair", "--named", "fair-notes/agenda.md", "--inferred",
                 "loose-notes/idea.txt", prelude=BRING_RAISES if failure == "bring-raises" else None)
    home = fx.root / "projects/lantern-fair"
    assert (home / ".tropo-studio/.tropo-folder.md").is_file(), "new did not create the project"
    assert result.stdout.strip(), "new's receipt was lost:\n" + result.stderr
    data = json.loads(result.stdout)
    assert data.get("home") == "projects/lantern-fair", data
    assert result.returncode == 1, (result.returncode, result.stdout)
    if failure == "preview-fails":
        assert line(data["bring"], "fair-notes/agenda.md")["verdict"] == "moved", data["bring"]
        assert line(data["bring"], "loose-notes/idea.txt")["verdict"] == "refused", data["bring"]
    else:
        assert "invented failure" in json.dumps(data["bring"]), data["bring"]
        assert (fx.root / "fair-notes/agenda.md").is_file()
    assert_unique(fx.root)


def test_ac8_a_source_governed_in_place_after_the_journal_line_is_refused_and_keeps_one_record(fx):
    """B3: between the journal line and the retry, the source is governed where it lies, by a step that could not see
    the batch's hold (repair round 3: every step that can see it skips it). The same command refuses it (it is no
    longer a loose file), and the file keeps its one record."""
    plant(fx.root, "filed-notes/kept.txt", b"An invented note governed in place later.\n")
    args = [PROJECT, "--named", "filed-notes/kept.txt"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    assert len(open_journal_lines(fx.root)) == 1, "the fault must leave the journal line open"
    with hold_blind(fx):
        uid = walker_ingest(fx, "filed-notes")["filed-notes/kept.txt"]
    result = bring(fx, *args)
    assert (fx.root / "filed-notes/kept.txt").is_file(), "a governed file was moved"
    assert not (fx.root / destination("filed-notes/kept.txt")).exists(), "a governed file was moved"
    holders = [p for paths in records(fx.root).values() for p in paths
               if front(p).get("original_path") in ("filed-notes/kept.txt", destination("filed-notes/kept.txt"))]
    assert [str(front(p)["uid"]) for p in holders] == [uid], ("the file must keep its one record", holders)
    assert line(receipt(result), "filed-notes/kept.txt")["verdict"] == "refused"
    assert_unique(fx.root)


def test_ac8_bytes_filed_elsewhere_after_the_journal_line_are_refused_and_not_doubled(fx):
    """B3, the identity check: between the journal line and the retry the same bytes become a record from another
    copy. The source has no companion and is unchanged, so only the identity check can stop a second record."""
    content = b"An invented note that gets filed from another copy first.\n"
    plant(fx.root, "filed-notes/kept.txt", content)
    args = [PROJECT, "--named", "filed-notes/kept.txt"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    assert len(open_journal_lines(fx.root)) == 1, "the fault must leave the journal line open"
    governed_in_home(fx, INBOX + "/another copy.txt", content)
    result = bring(fx, *args)
    assert (fx.root / "filed-notes/kept.txt").is_file(), "bytes already held by a record were moved and doubled"
    assert not (fx.root / destination("filed-notes/kept.txt")).exists()
    assert_refused(receipt(result), "filed-notes/kept.txt", REASONS["live"])
    assert_unique(fx.root)


BEFORE_THE_MOVE = """from lib import project_bring
_real_sync_reason = project_bring.sync_reason
def _hook(run):
{hook}
    return _real_sync_reason(run)
project_bring.sync_reason = _hook
"""


def test_ac8_a_companion_that_appears_between_preflight_and_the_move_is_refused(fx):
    """B3 in normal use: after preflight (here, where a sync would bring one in) the source gains a companion. Under
    the lock the source is checked again and refused; nothing moves."""
    loose_files(fx)
    companion = fx.root / "fair-notes/.tropo-studio/agenda.md.tropo.md"
    hook = (f"    import os\n    os.makedirs({str(companion.parent)!r}, exist_ok=True)\n"
            f"    open({str(companion)!r}, 'w').write('---\\nuid: aaaa0000beef\\noriginal_path: fair-notes/agenda.md\\n---\\n')")
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", prelude=BEFORE_THE_MOVE.format(hook=hook))
    assert (fx.root / "fair-notes/agenda.md").is_file(), "a file that gained a companion was moved"
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA
    assert not (fx.root / destination("fair-notes/agenda.md")).exists()
    assert not open_journal_lines(fx.root), "a refused batch left a journal line open"
    assert_refused(receipt(result), "fair-notes/agenda.md", REASONS["companion"])
    companion.unlink()
    assert_unique(fx.root)


def test_ac6_a_source_in_a_folder_that_is_not_writable_is_refused(fx):
    """S1 in preflight: a file whose folder cannot be written cannot be moved out of it, so it is refused before any
    write."""
    loose_files(fx)
    folder = fx.root / "fair-notes"
    os.chmod(folder, 0o555)
    fx.addCleanup(os.chmod, folder, 0o755)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md")
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert_names(result, "not writable", what="the refusal")
    assert_refused(receipt(result), "fair-notes/agenda.md", "not writable")
    assert_unique(fx.root)


OS_ERRORS = {  # step: (the folder made unwritable, and when: after the link, or after preflight and its re-check)
    "unlink": ("fair-notes", "after-link"),
    "link": (INBOX, "before-the-move"),
    "mkdir": (INBOX, "before-the-move"),
}


@pytest.mark.parametrize("step", sorted(OS_ERRORS))
def test_ac8_a_real_os_error_in_a_move_is_that_files_line_and_the_next_run_is_not_wedged(fx, step):
    """S1 in the move: a real permission error at unlink, link or mkdir (a real mode-555 folder) is reported on that
    file's line; the file stays at its source; once the folder is writable again, the same command brings it."""
    loose_files(fx)
    folder, when = OS_ERRORS[step]
    args = ["--named", "fair-notes/agenda.md"]
    if step == "mkdir":  # a confirmed folder needs a new folder under the inbox
        preview = preview_of(bring(fx, PROJECT, "--inferred", "loose-notes"), ["loose-notes/idea.txt"])
        args = ["--confirm", preview["token"], "loose-notes"]
    (fx.root / INBOX).mkdir(exist_ok=True)
    target = fx.root / folder
    fx.addCleanup(os.chmod, target, 0o755)
    if when == "after-link":
        prelude = AFTER_LINK.format(target=str(fx.root / destination("fair-notes/agenda.md")),
                                    hook=f"os.chmod({str(target)!r}, 0o555)")
    else:
        prelude = BEFORE_THE_MOVE.format(hook=f"    import os\n    os.chmod({str(target)!r}, 0o555)")
    result = bring(fx, PROJECT, *args, prelude=prelude)
    source = "fair-notes/agenda.md" if step != "mkdir" else "loose-notes/idea.txt"
    landing = destination(source) if step != "mkdir" else destination(source, folder="loose-notes")
    os.chmod(target, 0o755)
    assert (fx.root / source).is_file(), "the file left its source"
    assert not (fx.root / landing).exists(), "the file has a name in the project too: its link was not undone"
    assert result.stdout.strip(), "the receipt was lost:\n" + result.stderr
    item = line(receipt(result), source)
    assert item["verdict"] == "refused" and item.get("reason"), item
    assert not open_journal_lines(fx.root), "nothing of the batch moved, so its line is closed"
    again = receipt(bring(fx, PROJECT, *args))
    assert_filed(fx.root, landing, sha(fx.root / landing), data=again, source=source)
    assert not open_journal_lines(fx.root), "a line was left open"
    assert_unique(fx.root)


def test_ac8_a_stale_named_line_with_nothing_moved_is_closed_and_the_batch_preflighted_afresh(fx):
    """S2, named: the journal line no longer matches (the person edited the file), and nothing in it has moved. The
    line is closed as abandoned and the batch is checked and brought afresh, with the file's new bytes."""
    loose_files(fx)
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    assert len(open_journal_lines(fx.root)) == 1
    edited = AGENDA + b"An invented line the person added afterwards.\n"
    (fx.root / "fair-notes/agenda.md").write_bytes(edited)
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination("fair-notes/agenda.md"), sha_bytes(edited), kind="named", data=data,
                 source="fair-notes/agenda.md")
    lines = journal_lines(fx.root)
    assert not open_journal_lines(fx.root) and any(item.get("abandoned") for item in lines), lines
    assert_unique(fx.root)


def test_ac8_a_changed_file_under_confirm_still_needs_a_new_preview(fx):
    """S2, confirmed: a file changed after a confirmation's journal line, with nothing moved. The same confirmation
    is refused and asks for a new preview; a new preview and its confirmation bring it."""
    loose_files(fx)
    preview = preview_of(bring(fx, PROJECT, "--inferred", "fair-notes/agenda.md"), ["fair-notes/agenda.md"])
    args = [PROJECT, "--confirm", preview["token"], "fair-notes/agenda.md"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    edited = AGENDA + b"An invented line the person added afterwards.\n"
    (fx.root / "fair-notes/agenda.md").write_bytes(edited)
    result = bring(fx, *args)
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == edited, "a changed file moved on an old confirmation"
    assert_names(result, REASONS["token"], what="the refusal")
    fresh = preview_of(bring(fx, PROJECT, "--inferred", "fair-notes/agenda.md"), ["fair-notes/agenda.md"])
    data = receipt(bring(fx, PROJECT, "--confirm", fresh["token"], "fair-notes/agenda.md"))
    assert_filed(fx.root, destination("fair-notes/agenda.md"), sha_bytes(edited), kind="confirmed", data=data,
                 source="fair-notes/agenda.md")
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_confirm_finishes_an_open_line_for_any_of_its_own_paths_and_never_by_its_token_alone(fx):
    """S3, with D (repair round 3, p13): an open confirmed line is finished by a confirmation of any of its own
    paths, and finished whole: the person confirmed every file of it with that token. The token with a path the line
    does not hold finishes nothing, and nothing moves."""
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    plant(fx.root, "harvest-fair/route.md", ROUTE)
    plant(fx.root, "fair-notes/agenda.md", AGENDA)
    preview = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"), ["harvest-fair/stalls.md"])
    bring(fx, PROJECT, "--confirm", preview["token"], "harvest-fair", env={"TROPO_BRING_FAULT": "after-journal"})
    assert len(open_journal_lines(fx.root)) == 1
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--confirm", preview["token"], "fair-notes/agenda.md")
    for source in ("harvest-fair/stalls.md", "harvest-fair/route.md", "fair-notes/agenda.md"):
        assert (fx.root / source).is_file(), "the open line was finished by its token alone: " + source + " moved"
    assert [c for c in changes(before, snapshot(fx.root, skip=(LOCKS,))) if c != JOURNAL] == []
    assert {item["verdict"] for item in receipt(result)["lines"]} == {"refused"}
    assert len(open_journal_lines(fx.root)) == 1
    data = receipt(bring(fx, PROJECT, "--confirm", preview["token"], "harvest-fair/stalls.md"))
    for source, content in (("harvest-fair/stalls.md", STALLS), ("harvest-fair/route.md", ROUTE)):
        assert_filed(fx.root, destination(source, folder="harvest-fair"), sha_bytes(content), kind="confirmed",
                     data=data, source=source)
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_confirm_with_an_extra_path_never_finishes_the_open_line(fx):
    """S3, the other direction: the line's own paths plus one more is not that line's set. Finishing it would drop
    the extra file silently, so nothing moves and every path needs a new preview."""
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    plant(fx.root, "harvest-fair/route.md", ROUTE)
    plant(fx.root, "fair-notes/agenda.md", AGENDA)
    preview = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"), ["harvest-fair/stalls.md"])
    bring(fx, PROJECT, "--confirm", preview["token"], "harvest-fair", env={"TROPO_BRING_FAULT": "after-journal"})
    assert len(open_journal_lines(fx.root)) == 1
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--confirm", preview["token"], "harvest-fair", "fair-notes/agenda.md")
    for source in ("harvest-fair/stalls.md", "harvest-fair/route.md", "fair-notes/agenda.md"):
        assert (fx.root / source).is_file(), "a confirmation of more than the line's own paths moved " + source
    assert [c for c in changes(before, snapshot(fx.root, skip=(LOCKS,))) if c != JOURNAL] == []
    assert {item["verdict"] for item in receipt(result)["lines"]} == {"refused"}
    assert_unique(fx.root)


def test_ac8_a_stopped_batch_reports_a_file_an_earlier_run_moved_as_moved(fx):
    """S3: a batch whose second file an earlier run already moved stops at its first file (a stranger took that
    name). The receipt reports the second as moved, never as refused. Since repair round 2 (C2) the batch is past its
    first move, so the second is filed as well, and the line closes with the first left out."""
    loose_files(fx)
    named = ["fair-notes/agenda.md", "fair-notes/budget.csv"]
    args = [PROJECT, *[a for source in named for a in ("--named", source)]]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    # The state an earlier run leaves when it has moved the second file (link, then unlink), and not the first, with
    # the steps it recorded (repair round 4: no step is inferred).
    second, landing = fx.root / named[1], fx.root / destination(named[1])
    os.link(second, landing)
    second.unlink()
    record_steps(fx, named[1], "linking", "linked", "unlinking", "moved")
    target = fx.root / destination(named[0])
    result = bring(fx, *args, prelude=RACE.format(target=str(target), data=b"A stranger's invented file.\n"))
    assert (fx.root / named[0]).read_bytes() == AGENDA and landing.read_bytes() == BUDGET
    data = receipt(result)
    assert line(data, named[0])["verdict"] == "refused", data["lines"]
    assert line(data, named[1])["verdict"] == "moved", ("an already moved file was reported refused", data["lines"])
    assert_filed(fx.root, destination(named[1]), sha_bytes(BUDGET), kind="named", data=data, source=named[1])
    assert not open_journal_lines(fx.root), "the line was left open"
    target.unlink()
    assert_unique(fx.root)


# =============================================================================================================== #
# Repair round 2 (Argus's HOLD of 91c3eb8a88): one table for every state a journaled file can be in               #
# (`project_bring.TABLE`), on the first run and every retry; the receipt says each file as it is                  #
# =============================================================================================================== #

def hold_on(fx, relative):
    """An open operation of the Studio that holds `relative` (the milestone journal's shape)."""
    journal = fx.root / ".tropo-studio/milestone-journal.jsonl"
    journal.parent.mkdir(exist_ok=True)
    journal.write_text(json.dumps({"id": "invented-hold", "uid": "aaaa00000099", "target": relative}) + "\n")
    return journal


def records_naming(root, *places):
    return sorted(str(front(p)["uid"]) for paths in records(root).values() for p in paths
                  if front(p).get("original_path") in places)


#: The child process cannot remove the one path ending in {name!r}: the batch's own link cannot be taken back.
REFUSE_UNLINK = """import os
import pathlib  # Python 3.9 pathlib keeps os.unlink at import, so it is imported before the replacement
_real_unlink = os.unlink
def _unlink(path, *args, **kwargs):
    if os.fspath(path).endswith({name!r}):
        raise PermissionError(13, "refused for the test")
    return _real_unlink(path, *args, **kwargs)
os.unlink = _unlink
"""
TWO_NAMED = ("fair-notes/agenda.md", "fair-notes/budget.csv")
TWO_NAMED_ARGS = (PROJECT, "--named", TWO_NAMED[0], "--named", TWO_NAMED[1])


def test_ac8_a_link_that_cannot_be_taken_back_keeps_its_line_open(fx):
    """Nothing has moved and the re-check refuses, but the batch's link cannot be removed: the line stays open, or
    the file is left with two names and nothing that would ever finish it."""
    loose_files(fx)
    args = [PROJECT, "--named", TWO_NAMED[0]]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-link"})
    landing = fx.root / destination(TWO_NAMED[0])
    assert landing.is_file() and (fx.root / TWO_NAMED[0]).is_file(), "fixture: not between the link and the unlink"
    hold_on(fx, TWO_NAMED[0])
    result = bring(fx, *args, prelude=REFUSE_UNLINK.format(name=destination(TWO_NAMED[0])))
    assert open_journal_lines(fx.root), "the line was closed while the file still holds both names"
    assert landing.is_file() and (fx.root / TWO_NAMED[0]).is_file()
    assert "both names" in str(line(receipt(result), TWO_NAMED[0]).get("reason")), result.stdout


def test_ac8_a_stuck_link_after_another_file_moved_keeps_the_line_open(fx):
    """The first file has moved; the second holds both names, is refused on re-check and cannot be put back. The
    first is filed and the line stays open for the second."""
    loose_files(fx)
    bring(fx, *TWO_NAMED_ARGS, env={"TROPO_BRING_FAULT": "after-move"})
    assert not (fx.root / TWO_NAMED[0]).exists() and (fx.root / TWO_NAMED[1]).is_file(), "fixture: one moved"
    os.link(fx.root / TWO_NAMED[1], fx.root / destination(TWO_NAMED[1]))  # its link, and the steps that announce it
    record_steps(fx, TWO_NAMED[1], "linking", "linked")
    hold_on(fx, TWO_NAMED[1])
    data = receipt(bring(fx, *TWO_NAMED_ARGS, prelude=REFUSE_UNLINK.format(name=destination(TWO_NAMED[1]))))
    assert line(data, TWO_NAMED[0])["verdict"] == "moved", data["lines"]
    assert line(data, TWO_NAMED[1])["verdict"] == "refused", data["lines"]
    assert open_journal_lines(fx.root), "the line was closed while a file still holds both names"


def test_ac8_a_moved_file_changed_since_is_never_reported_as_not_moved(fx):
    """A file that has moved, and was then edited where it landed, commits the batch: another file's refusal must not
    abandon the line and report the moved one as not moved. The edited file is row 8, which keeps the line open
    (ruling C, repair round 3)."""
    loose_files(fx)
    bring(fx, *TWO_NAMED_ARGS, env={"TROPO_BRING_FAULT": "after-move"})
    with open(fx.root / destination(TWO_NAMED[0]), "ab") as handle:
        handle.write(b"An invented line added where the file landed.\n")
    hold_on(fx, TWO_NAMED[1])
    data = receipt(bring(fx, *TWO_NAMED_ARGS))
    assert line(data, TWO_NAMED[0])["verdict"] == "moved, not filed", ("a moved file reported as not moved",
                                                                       data["lines"])
    assert line(data, TWO_NAMED[1])["verdict"] == "refused", data["lines"]
    assert (fx.root / TWO_NAMED[1]).is_file() and len(open_journal_lines(fx.root)) == 1


@pytest.mark.parametrize("change", ["governed-in-place", "held"])
def test_ac8_a_source_governed_or_held_while_both_names_stand_keeps_its_one_name(fx, change):
    """C1, table row 4: a crash between link and unlink leaves both names on the file; then the source is governed
    where it lies (by a step that could not see the batch's hold) or held by another operation. The retry checks the
    unlink as it checks a move: it refuses, takes the batch's link back out of the project, and the source keeps its
    one name and its one record. No line is left open, and once the hold is gone the same command brings the file."""
    source = "filed-notes/kept.txt"
    plant(fx.root, source, b"An invented note governed in place while it had two names.\n")
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-link"})
    target = fx.root / destination(source)
    assert target.is_file() and os.stat(target).st_ino == os.stat(fx.root / source).st_ino, "the fault left no link"
    if change == "governed-in-place":
        with hold_blind(fx):
            uid = walker_ingest(fx, "filed-notes")[source]
        words, kept = (REASONS["companion"], "link", uid), [uid]
    else:
        hold = hold_on(fx, source)
        words, kept = (REASONS["held"],), []
    result = bring(fx, *args)
    assert (fx.root / source).is_file(), "the source lost its name"
    assert not target.exists(), "the batch's link was left in the project: the file has two names"
    assert records_naming(fx.root, source, destination(source)) == kept, "the file does not keep its one record"
    assert_refused(receipt(result), source, *words)
    assert not open_journal_lines(fx.root), "a line was left open"
    if change == "held":
        hold.unlink()
        data = receipt(bring(fx, *args))
        assert_filed(fx.root, destination(source), sha(target), kind="named", data=data, source=source)
    assert_unique(fx.root)


def test_ac8_a_moved_file_is_reported_moved_when_the_rest_of_its_batch_cannot_finish(fx):
    """C2, table rows 7 and 2: a fault after the first of two moves, then the person edits the second. The retry
    files the moved file and says so, refuses the edited one with its reason (never saying the moved one was not
    moved), and closes the line with the edited one left out. The same command after that starts afresh: the first is
    reported moved, as an earlier call brought it, and the second is brought as it is now."""
    loose_files(fx)
    named = ["fair-notes/agenda.md", "fair-notes/budget.csv"]
    args = [PROJECT, *[a for source in named for a in ("--named", source)]]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    assert not (fx.root / named[0]).exists() and (fx.root / named[1]).is_file(), "the fault must leave one moved"
    edited = BUDGET + b"invented chairs,30\n"
    (fx.root / named[1]).write_bytes(edited)
    first = receipt(bring(fx, *args))
    uid = assert_filed(fx.root, destination(named[0]), sha_bytes(AGENDA), kind="named", data=first, source=named[0])
    assert_refused(first, named[1], "changed")
    assert (fx.root / named[1]).read_bytes() == edited and not (fx.root / destination(named[1])).exists()
    assert not open_journal_lines(fx.root), "a line that cannot finish was left open"
    again = receipt(bring(fx, *args))
    assert line(again, named[0])["verdict"] == "moved" and line(again, named[0])["uid"] == uid, again["lines"]
    assert_filed(fx.root, destination(named[1]), sha_bytes(edited), kind="named", data=again, source=named[1])
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_source_saved_by_replacing_it_after_the_link_is_brought_as_it_is_now(fx):
    """C3, table row 5: a crash between link and unlink, then the person's editor saves the source by writing a new
    file and renaming it over the old one. The destination is still the batch's own link (the journaled inode and
    bytes), not a stranger's: the retry takes it back out, closes the line, checks the named file afresh and brings
    the new version. The old version is never filed."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-link"})
    target = fx.root / destination(source)
    old = os.stat(target).st_ino
    assert old == os.stat(fx.root / source).st_ino, "the fault left no link"
    saved = AGENDA + b"An invented line the person saved afterwards.\n"
    staging = plant(fx.root, "fair-notes/agenda.md.saving", saved)
    os.replace(staging, fx.root / source)
    assert os.stat(fx.root / source).st_ino != old
    data = receipt(bring(fx, *args))
    assert not (fx.root / source).exists(), "the saved version was not brought"
    assert_filed(fx.root, destination(source), sha_bytes(saved), kind="named", data=data, source=source)
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_folder_confirmed_after_a_fault_names_a_file_that_appeared_since(fx):
    """C4: a folder's preview, its confirmation interrupted after the journal line, then a new file in the folder.
    The same confirmation finishes its line, and names the new file as left in place, not part of what was shown."""
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    preview = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"), ["harvest-fair/stalls.md"])
    args = [PROJECT, "--confirm", preview["token"], "harvest-fair"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    assert len(open_journal_lines(fx.root)) == 1
    plant(fx.root, "harvest-fair/route.md", ROUTE)
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination("harvest-fair/stalls.md", folder="harvest-fair"), sha_bytes(STALLS),
                 kind="confirmed", data=data, source="harvest-fair/stalls.md")
    item = line(data, "harvest-fair/route.md")
    assert item["verdict"] == "left in place" and "not in the preview" in item["reason"], item
    assert (fx.root / "harvest-fair/route.md").read_bytes() == ROUTE
    assert_not_filed(fx.root, destination("harvest-fair/route.md", folder="harvest-fair"))
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac6_a_tracked_root_file_renamed_in_a_case_git_does_not_fold_is_refused(fx):
    """C5: Git's icase folds ASCII only. A tracked `café-plan.md` renamed on disk to `cafÉ-plan.md` is still the
    tracked root file: refused as Studio infrastructure, and it never leaves the root."""
    composed = unicodedata.normalize("NFC", "café-plan.md")
    spelled = unicodedata.normalize("NFC", "cafÉ-plan.md")
    plant(fx.root, composed, b"An invented plan the Studio tracks at its root.\n")
    committed(fx, composed)
    os.rename(fx.root / composed, fx.root / "case-rename.tmp")  # a case-only rename, in two steps
    os.rename(fx.root / "case-rename.tmp", fx.root / spelled)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", spelled)
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert (fx.root / spelled).is_file(), "the tracked root file left the root"
    assert_refused(receipt(result), spelled, REASONS["root"], "infrastructure")
    assert_unique(fx.root)


FILING_UNCONFIRMED = {
    "filed-raises": """from lib import project_bring
def _filed(run, target, **kwargs):
    raise OSError(5, 'an invented failure confirming a filing', str(target))
project_bring.filed = _filed
""",
    "filed-sqlite-raises": """import sqlite3
from lib import project_bring
def _filed(run, target, **kwargs):
    raise sqlite3.DatabaseError('an invented failure confirming a filing')
project_bring.filed = _filed
""",
    "close-raises": """from lib import project_bring
def _close(self, line_id, **extra):
    raise OSError(28, 'an invented failure closing the line', str(self.journal))
project_bring.Bring.close = _close
""",
}


@pytest.mark.parametrize("failure", sorted(FILING_UNCONFIRMED))
def test_ac9_a_failure_after_the_moves_still_prints_every_moved_file(fx, failure):
    """C6: an error confirming the filing, or closing the line, happens after the move. The receipt is printed all
    the same, the moved file is listed as it is, the line stays open, and the same command finishes it."""
    loose_files(fx)
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    result = bring(fx, *args, prelude=FILING_UNCONFIRMED[failure])
    assert not (fx.root / "fair-notes/agenda.md").exists(), "the named file did not move"
    assert result.stdout.strip(), "the receipt was lost:\n" + result.stderr
    item = line(receipt(result), "fair-notes/agenda.md")
    if failure.startswith("filed-"):
        assert item["verdict"] == "moved, not filed" and "invented failure" in item["reason"], item
        assert item["destination"] == destination("fair-notes/agenda.md"), item
        assert item["reason"].count("invented failure confirming a filing") == 1, item
    else:
        assert item["verdict"] == "moved" and item.get("uid"), item
    assert len(open_journal_lines(fx.root)) == 1, "the line must stay open for the same command"
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination("fair-notes/agenda.md"), sha_bytes(AGENDA), kind="named", data=data,
                 source="fair-notes/agenda.md")
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


@pytest.mark.parametrize("verification", ["filed-raises", "filed-sqlite-raises"])
def test_ac10_new_named_lists_a_moved_file_whose_filing_could_not_be_confirmed(fx_new, verification):
    """C6 through `new`: the bring under new's receipt lists the moved file, never an empty list."""
    fx = fx_new
    loose_files(fx)
    result = cli(fx.root, "new", "Ember Fair", "--named", "fair-notes/agenda.md",
                 prelude=FILING_UNCONFIRMED[verification])
    assert not (fx.root / "fair-notes/agenda.md").exists(), "the named file did not move"
    data = json.loads(result.stdout)
    item = line(data["bring"], "fair-notes/agenda.md")
    assert item["verdict"] == "moved, not filed" and item.get("destination") == destination(
        "fair-notes/agenda.md", "projects/ember-fair"), item
    assert result.returncode == 1
    assert item["reason"].count("invented failure confirming a filing") == 1, item
    assert_filed(fx.root, destination("fair-notes/agenda.md", "projects/ember-fair"), sha_bytes(AGENDA),
                 project=data["project"], kind="named", data=receipt(bring(fx, data["project"], "--named",
                                                                            "fair-notes/agenda.md")),
                 source="fair-notes/agenda.md")
    assert_unique(fx.root)


def test_ac8_a_retry_checks_every_file_it_still_has_to_move(fx):
    """C7 (q14): a fault after the first of three moves, then the third file is governed where it lies (by a step that
    could not see the batch's hold). The retry checks each file it still has to move, not only the first: the second
    moves, the third is refused and keeps its one record, and the line closes with it left out."""
    loose_files(fx)
    plant(fx.root, "filed-notes/kept.txt", b"An invented note governed in place after the batch began.\n")
    named = ["fair-notes/agenda.md", "fair-notes/budget.csv", "filed-notes/kept.txt"]
    args = [PROJECT, *[a for source in named for a in ("--named", source)]]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    with hold_blind(fx):
        uid = walker_ingest(fx, "filed-notes")["filed-notes/kept.txt"]
    data = receipt(bring(fx, *args))
    for source, content in zip(named, (AGENDA, BUDGET)):
        assert_filed(fx.root, destination(source), sha_bytes(content), kind="named", data=data, source=source)
    assert (fx.root / named[2]).is_file() and not (fx.root / destination(named[2])).exists(), "a governed file moved"
    assert records_naming(fx.root, named[2], destination(named[2])) == [uid], "the governed file was filed again"
    assert_refused(data, named[2], REASONS["companion"])
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_hold_taken_between_preflight_and_the_move_is_refused(fx):
    """C7 (q15): preflight read the holds; then, before the lock, an operation takes hold of the source. Under the
    lock the holds are read again, not reused: refused, and nothing moves."""
    loose_files(fx)
    journal = fx.root / ".tropo-studio/milestone-journal.jsonl"
    hold = json.dumps({"id": "invented-hold", "uid": "aaaa00000099", "target": "fair-notes/agenda.md"})
    hook = f"    open({str(journal)!r}, 'w').write({hold!r} + '\\n')"
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", prelude=BEFORE_THE_MOVE.format(hook=hook))
    assert (fx.root / "fair-notes/agenda.md").is_file(), "a held file was moved"
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA
    assert not (fx.root / destination("fair-notes/agenda.md")).exists()
    assert_refused(receipt(result), "fair-notes/agenda.md", REASONS["held"])
    assert not open_journal_lines(fx.root)
    journal.unlink()
    assert_unique(fx.root)


@pytest.mark.parametrize("change", ["bytes", "identity", "destination-held"])
def test_ac8_a_source_that_changes_between_preflight_and_the_move_is_refused(fx, change):
    """C7 (q13): between preflight and the lock the file's bytes change (same size), its identity changes (a governed
    file of its name in the project goes missing, so it reads as drifted), or its destination is held. Under the lock
    every check is made again, not only the source's own: refused, and nothing moves."""
    loose_files(fx)
    target = destination("fair-notes/agenda.md")
    if change == "bytes":
        changed = bytearray(AGENDA)
        changed[0:8] = b"INVENTED"
        hook = f"    open({str(fx.root / 'fair-notes/agenda.md')!r}, 'wb').write({bytes(changed)!r})"
        words = ("changed",)
    elif change == "identity":
        governed_in_home(fx, HOME + "/notes/agenda.md", b"An earlier invented agenda, filed in the project.\n")
        hook = f"    import os\n    os.unlink({str(fx.root / HOME / 'notes/agenda.md')!r})"
        words = (REASONS["drifted"],)
    else:
        journal = fx.root / HOME / ".tropo-studio/milestone-journal.jsonl"
        hold = json.dumps({"id": "invented-hold", "uid": "aaaa00000099", "target": target})
        hook = f"    open({str(journal)!r}, 'w').write({hold!r} + '\\n')"
        words = (REASONS["held"],)
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", prelude=BEFORE_THE_MOVE.format(hook=hook))
    assert (fx.root / "fair-notes/agenda.md").is_file(), "a file that changed after preflight was moved"
    assert not (fx.root / target).exists()
    assert_refused(receipt(result), "fair-notes/agenda.md", *words)
    assert not journal_lines(fx.root), "a batch refused under the lock wrote a journal line"
    assert_unique(fx.root)


PREVIEW_STOPS = """from lib import project_bring
def _preview(run, paths, receipt):
    raise RuntimeError('an invented failure of the whole preview')
project_bring.preview = _preview
"""


def test_ac4_a_preview_that_stops_whole_after_the_named_batch_moved_keeps_both_receipts(fx):
    """C7 (q16, Q5): the named batch moves and is filed; then the preview stops as a whole. The named file's moved
    line is kept, and each inferred path gets its own refused line."""
    loose_files(fx)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    inferred = ["harvest-fair", "loose-notes/idea.txt"]
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", *[a for p in inferred for a in ("--inferred", p)],
                   prelude=PREVIEW_STOPS)
    data = receipt(result)
    assert_filed(fx.root, destination("fair-notes/agenda.md"), sha_bytes(AGENDA), kind="named", data=data,
                 source="fair-notes/agenda.md")
    for given in inferred:
        assert_refused(data, given, "preview stopped")
    assert (fx.root / "harvest-fair/stalls.md").is_file() and (fx.root / "loose-notes/idea.txt").is_file()
    assert_unique(fx.root)


def test_ac8_an_unlink_that_fails_after_another_file_moved_takes_its_link_back(fx):
    """C7 (q17), table rows 1 and 4: the first file moves; the second is linked, and its unlink fails (its folder
    becomes unwritable). Its link is undone even though another file has moved, so it keeps the one name it had; the
    first is filed, the line closes with the second left out, and the same command, once the folder is writable,
    brings it."""
    loose_files(fx)
    named = ["fair-notes/agenda.md", "loose-notes/idea.txt"]
    args = [PROJECT, *[a for source in named for a in ("--named", source)]]
    folder = fx.root / "loose-notes"
    fx.addCleanup(os.chmod, folder, 0o755)
    result = bring(fx, *args, prelude=AFTER_LINK.format(target=str(fx.root / destination(named[1])),
                                                        hook=f"os.chmod({str(folder)!r}, 0o555)"))
    os.chmod(folder, 0o755)
    assert (fx.root / named[1]).is_file() and not (fx.root / destination(named[1])).exists(), (
        "the second file's link was left: it has two names")
    data = receipt(result)
    assert_filed(fx.root, destination(named[0]), sha_bytes(AGENDA), kind="named", data=data, source=named[0])
    assert_refused(data, named[1], "could not be removed")
    assert not open_journal_lines(fx.root)
    again = receipt(bring(fx, *args))
    for source, content in zip(named, (AGENDA, IDEA)):
        assert_filed(fx.root, destination(source), sha_bytes(content), kind="named", data=again, source=source)
    assert_unique(fx.root)


def test_ac6_a_file_in_the_home_its_record_spells_otherwise_is_already_in_this_project(fx):
    """C7 (Q3): the project's record spells its home otherwise than the disk does. A file in that home is still
    `already in this project`, compared folded as the disk compares names."""
    if not case_insensitive(fx.root):
        pytest.skip("a record can spell a home otherwise than the disk only on a case-insensitive disk")
    plant(fx.root, HOME + "/home-note.txt", b"An invented note already in the project.\n")
    record = fx.studio.files / (PROJECT + ".md")
    record.write_text(record.read_text().replace('original_path: "projects/spring workshop"',
                                                 'original_path: "projects/Spring Workshop"'))
    freshen(fx, PROJECT)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", HOME + "/home-note.txt")
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert_refused(receipt(result), HOME + "/home-note.txt", REASONS["in-project"])


def _unreadable_folder(fx):
    plant(fx.root, "locked-notes/plan.txt", b"An invented plan in a folder that cannot be read.\n")
    os.chmod(fx.root / "locked-notes", 0)
    fx.addCleanup(os.chmod, fx.root / "locked-notes", 0o755)


@pytest.mark.parametrize("route", ["named", "confirm"])
def test_ac6_a_path_in_an_unreadable_folder_is_refused_and_the_receipt_printed(fx, route):
    """N1: a path whose folder cannot be read is refused on its own line; the call's receipt is never lost, and the
    named file beside it is refused with it, nothing moved."""
    loose_files(fx)
    _unreadable_folder(fx)
    if route == "named":
        args = ["--named", "fair-notes/budget.csv", "--named", "locked-notes/plan.txt"]
    else:
        args = ["--confirm", "0123456789abcdef", "locked-notes/plan.txt"]
    result = bring(fx, PROJECT, *args)
    os.chmod(fx.root / "locked-notes", 0o755)
    assert result.stdout.strip(), "the receipt was lost:\n" + result.stderr
    data = receipt(result)
    assert_refused(data, "locked-notes/plan.txt", "could not be read")
    if route == "named":
        assert_refused(data, "fair-notes/budget.csv")
    assert (fx.root / "fair-notes/budget.csv").read_bytes() == BUDGET
    assert (fx.root / "locked-notes/plan.txt").is_file()
    assert_unique(fx.root)


def test_ac9_a_moved_line_keeps_the_spelling_the_person_gave(fx):
    """N2: a moved line carries `given` beside the on-disk path, as a refused line does, on the first run and on a
    retry."""
    loose_files(fx)
    given = str(fx.root / "fair-notes/agenda.md")
    item = line(receipt(bring(fx, PROJECT, "--named", given)), "fair-notes/agenda.md")
    assert item["verdict"] == "moved" and item.get("given") == given, item
    again = str(fx.root / "fair-notes/budget.csv")
    bring(fx, PROJECT, "--named", again, env={"TROPO_BRING_FAULT": "after-move"})
    item = line(receipt(bring(fx, PROJECT, "--named", again)), "fair-notes/budget.csv")
    assert item["verdict"] == "moved" and item.get("given") == again, item
    assert_unique(fx.root)


def test_ac8_intake_preconditions_are_checked_again_under_the_lock(fx):
    """N3: between preflight and the lock the project's move journal is damaged. Under the lock intake's own
    preconditions are checked again with the source's: refused, nothing journaled, nothing moved."""
    loose_files(fx)
    journal = fx.root / HOME / ".tropo-studio/move-journal.jsonl"
    hook = f"    open({str(journal)!r}, 'w').write('not a journal line\\n{{}}\\n')"
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md", prelude=BEFORE_THE_MOVE.format(hook=hook))
    assert (fx.root / "fair-notes/agenda.md").is_file(), "the file moved past an unreadable journal"
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA
    assert not (fx.root / destination("fair-notes/agenda.md")).exists()
    assert_refused(receipt(result), "fair-notes/agenda.md", "move journal is unreadable")
    assert not journal_lines(fx.root)
    journal.unlink()
    assert_unique(fx.root)


NOT_SUPPORTED = NO_HARD_LINKS.replace("errno.EPERM, 'Operation not permitted'", "errno.ENOTSUP, 'Not supported'")


@pytest.mark.parametrize("refusal", ["EPERM", "ENOTSUP"])
def test_ac8_a_refused_hard_link_says_only_what_is_known(fx, refusal):
    """N3: EPERM from the link may be a filesystem without hard links or permissions that refuse one, so it says
    both; a filesystem that does not support links says so."""
    loose_files(fx)
    result = bring(fx, PROJECT, "--named", "fair-notes/agenda.md",
                   prelude=NO_HARD_LINKS if refusal == "EPERM" else NOT_SUPPORTED)
    reason = assert_refused(receipt(result), "fair-notes/agenda.md", REASONS["hard-link"])["reason"]
    if refusal == "EPERM":
        assert "not permitted" in reason and "this filesystem refuses" not in reason, reason
    else:
        assert "this filesystem refuses" in reason, reason
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_destination_that_cannot_be_read_on_retry_keeps_the_receipt_and_the_line(fx):
    """N3, the table's unreadable row: after a move, the destination cannot be read. The retry prints its receipt,
    says the file is moved and not filed with the reason, writes nothing, and keeps the line; once it can be read,
    the same command files it."""
    loose_files(fx)
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    target = fx.root / destination("fair-notes/agenda.md")
    os.chmod(target, 0)
    fx.addCleanup(os.chmod, target, 0o644)
    result = bring(fx, *args)
    os.chmod(target, 0o644)
    assert result.stdout.strip(), "the receipt was lost:\n" + result.stderr
    item = line(receipt(result), "fair-notes/agenda.md")
    assert item["verdict"] == "moved, not filed" and "could not be read" in item["reason"], item
    assert len(open_journal_lines(fx.root)) == 1
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination("fair-notes/agenda.md"), sha_bytes(AGENDA), kind="named", data=data,
                 source="fair-notes/agenda.md")
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac10_start_a_project_step3_says_a_moved_not_filed_file_needs_the_same_command():
    """N4: Step 3 tells the agent that a `moved, not filed` line is finished by running the same command again."""
    step3 = playbook_step3()
    assert "moved, not filed" in step3, "Step 3 does not name the moved, not filed verdict"
    assert re.search(r"moved, not filed[^.]*same command again", step3, re.S), (
        "Step 3 does not say, of a moved, not filed file, to run the same command again")


def test_ac6_a_folder_spelled_like_studio_structure_says_the_person_can_rename_it(fx):
    """Argus's answer on `Agents/`: a folder that differs from Studio structure only in case is refused as that
    structure (a Studio travels to disks that ignore case), and the reason says the person can rename their folder."""
    taken = {fold_name(name) for name in os.listdir(fx.root)}
    top = next(name for name in ("Templates", "Shared", "Context", "Channels") if fold_name(name) not in taken)
    given = top + "/invented-note.txt"
    plant(fx.root, given, b"An invented note in a folder the person named like Studio structure.\n")
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, PROJECT, "--named", given)
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)), "the Studio outside .tropo-studio/locks/")
    assert_refused(receipt(result), given, REASONS["area"], "rename", top.lower() + "/")
    assert_unique(fx.root)


def fold_name(name):
    return unicodedata.normalize("NFC", name).casefold()


def test_ac8_a_file_at_the_reserved_name_after_the_source_went_is_refused_and_the_line_closes(fx):
    """Table row 9: nothing of the batch moved, the person took the file away from its source, and another file
    (other bytes) stands at the reserved name. It is never taken as moved: refused as a file this batch did not
    place, left untouched and unfiled, and the line closes, since no later call could finish it."""
    loose_files(fx)
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    (fx.root / "fair-notes/agenda.md").unlink()
    target = plant(fx.root, destination("fair-notes/agenda.md"), b"A different invented file put in its place.\n")
    result = bring(fx, *args)
    assert target.read_bytes() == b"A different invented file put in its place.\n"
    assert_not_filed(fx.root, destination("fair-notes/agenda.md"))
    assert_refused(receipt(result), "fair-notes/agenda.md", "occupied by a file this batch did not place")
    assert not open_journal_lines(fx.root), "a line no later call can finish was left open"
    assert_unique(fx.root)


def test_ac8_a_file_gone_from_both_places_is_refused_and_the_line_closes(fx):
    """Table row 10: nothing of the batch moved, and the file is gone from its source (neither place has it).
    Refused, and the line closes."""
    loose_files(fx)
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    (fx.root / "fair-notes/agenda.md").unlink()
    data = receipt(bring(fx, *args))
    assert_refused(data, "fair-notes/agenda.md", "neither the file nor its destination")
    assert not open_journal_lines(fx.root), "a line no later call can finish was left open"
    assert_unique(fx.root)


def test_ac8_a_moved_file_gone_from_its_destination_is_still_reported_moved_and_its_line_stays_open(fx):
    """Table row 11u (F1; H4 as Metis ruled, AC9 kept): the batch recorded the move, then the file left its
    destination before it was filed (taken out of the project). It is never reported as not moved: `moved, not
    filed`, saying it is no longer where it landed and that where it is now is unresolved. The line stays open and
    recoverable, with its destination's hold released; the same command afterwards says the same."""
    loose_files(fx)
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    (fx.root / destination("fair-notes/agenda.md")).rename(fx.root / "fair-notes-taken-out.md")
    for _ in range(2):
        item = line(receipt(bring(fx, *args)), "fair-notes/agenda.md")
        assert item["verdict"] == "moved, not filed" and item["location_status"] == "unresolved", item
        assert not item.get("uid") and item["last_known_destination"] == destination("fair-notes/agenda.md"), item
        assert len(open_journal_lines(fx.root)) == 1, "a moved, not filed line was closed (AC9 keeps it open)"
    assert "released" in steps_of(fx.root, "fair-notes/agenda.md"), journal_lines(fx.root)
    assert (fx.root / "fair-notes-taken-out.md").read_bytes() == AGENDA
    assert_unique(fx.root)


def test_ac8_a_confirmed_file_edited_while_both_names_stand_is_put_back_and_needs_a_new_preview(fx):
    """Table row 4, confirmed, with the batch's own folder: a crash between link and unlink in a folder's
    confirmation, then the file is edited (through either name, the one inode). The retry takes the link back out,
    and the folder the batch made under 01-inbox with it, closes the line, and asks for a new preview."""
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    preview = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"), ["harvest-fair/stalls.md"])
    args = [PROJECT, "--confirm", preview["token"], "harvest-fair"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-link"})
    made = fx.root / INBOX / "harvest-fair"
    assert (made / "stalls.md").is_file(), "the fault left no link"
    edited = STALLS + b"Invented: one more stall, for candles.\n"
    (fx.root / "harvest-fair/stalls.md").write_bytes(edited)
    result = bring(fx, *args)
    assert (fx.root / "harvest-fair/stalls.md").is_file(), "an edited file moved on an old confirmation"
    assert (fx.root / "harvest-fair/stalls.md").read_bytes() == edited
    assert not made.exists(), "the batch's link, or the folder it made for it, was left in the project"
    assert_names(result, REASONS["token"], what="the refusal")
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_confirmation_run_again_after_it_finished_reports_its_files_moved(fx):
    """C2's invariant for a confirmation: the same confirmation run again after its batch finished reports each file
    it brought as moved, never as not found."""
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    loose_files(fx)
    preview = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair", "--inferred", "loose-notes/idea.txt"),
                         ["harvest-fair/stalls.md", "loose-notes/idea.txt"])
    args = [PROJECT, "--confirm", preview["token"], "harvest-fair", "loose-notes/idea.txt"]
    first = receipt(bring(fx, *args))
    again = receipt(bring(fx, *args))
    for source in ("harvest-fair/stalls.md", "loose-notes/idea.txt"):
        assert line(again, source)["verdict"] == "moved", again["lines"]
        assert line(again, source)["uid"] == line(first, source)["uid"]
    assert not [item for item in again["lines"] if item["verdict"] == "refused"], again["lines"]
    assert_unique(fx.root)


def test_ac11_a_retry_the_sync_cannot_confirm_reports_a_moved_file_as_moved(fx, tmp_path):
    """C2's invariant on the sync's refusal: a retry in a shared checkout whose sync cannot confirm it current writes
    nothing, and still says a file the batch already moved is moved (not filed yet), never that it was not moved."""
    loose_files(fx)
    named = ["fair-notes/agenda.md", "fair-notes/budget.csv"]
    args = [PROJECT, *[a for source in named for a in ("--named", source)]]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    shared_checkout(fx, tmp_path, reachable=False)
    before = checkout_view(fx.root)
    data = receipt(bring(fx, *args))
    assert_refused_sync_left_the_checkout(before, checkout_view(fx.root))
    item = line(data, named[0])
    assert item["verdict"] == "moved, not filed" and REASONS["cure"] in item["reason"], item
    assert_refused(data, named[1], REASONS["cure"])
    assert len(open_journal_lines(fx.root)) == 1, "the line must stay open for the same command"
    assert_unique(fx.root)


@pytest.mark.parametrize("edited", [False, True], ids=["original-bytes", "unproven-edited-bytes"])
def test_ac8_a_line_journaled_before_the_inode_was_recorded_still_finishes(fx, edited):
    """An older line, written before the journal recorded each source's inode: a crash between link and unlink is
    still read as the batch's own link (both names on one inode), and the same command finishes it."""
    loose_files(fx)
    args = [PROJECT, "--named", "fair-notes/agenda.md"]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-link"})
    journal = fx.root / JOURNAL
    older = []
    for text in journal.read_text().splitlines():
        item = json.loads(text)
        for entry in item.get("files", []):
            entry.pop("dev", None), entry.pop("ino", None)
        older.append(json.dumps(item))
    journal.write_text("\n".join(older) + "\n")
    assert all("ino" not in entry for entry in open_journal_lines(fx.root)[0]["files"])
    if edited:
        (fx.root / "fair-notes/agenda.md").write_bytes(AGENDA + b"edited legacy bytes\n")
        before = snapshot(fx.root, skip=(LOCKS,))
        result = bring(fx, *args)
        item = line(receipt(result), "fair-notes/agenda.md")
        assert result.returncode == 1 and item["move_status"] == "unresolved" and not item.get("uid")
        assert snapshot(fx.root, skip=(LOCKS,)) == before and open_journal_lines(fx.root)
        return
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination("fair-notes/agenda.md"), sha_bytes(AGENDA), kind="named", data=data,
                 source="fair-notes/agenda.md")
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


# =============================================================================================================== #
# Repair round 3 (Argus's HOLD of 66765b8697: F1 to F8 and p13). A: an open batch holds its paths from every other #
# filing step. B: each step of each file is recorded as it completes, and read before the disk. C: row 8 keeps    #
# the line open and releases only its destination. D: any file of an open batch finishes it, whole; an inode the  #
# journal never recorded linking is never the batch's (F7); a changed device number is not a changed file (F6).   #
# E: a mixed request's confirmation lists what its named batch moved (F8).                                        #
# =============================================================================================================== #

BRING_HOLD = "an interrupted bring is waiting for its retry"
HELD_NOTE = "held-notes/agenda.md"


def bring_hold(first, actor="researcher", token=None, project=PROJECT):
    """Why an open batch's paths are held, with the command that finishes it (a call naming any one file of the batch
    finishes it whole), written out here so that a receipt printing anything else fails."""
    tail = ["--confirm", token, first] if token else ["--named", first]
    command = shlex.join(["python3", "vault/tools/tropo-project.py", "--as", actor, "bring", project, *tail])
    return f"{BRING_HOLD} (to finish it run: {command})"


def steps_of(root, source, home=HOME):
    """The steps the bring journal recorded for `source`, in the order written."""
    return [item["step"] for item in journal_lines(root, home) if item.get("step") and item.get("source") == source]


def walker_cli(fx, *args):
    return subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-walker.py"), "--studio-root", str(fx.root),
                           *args], cwd=fx.root, capture_output=True, text=True, timeout=240)


@contextlib.contextmanager
def hold_blind(fx, home=HOME):
    """A step that cannot see the batch's holds (as a record another clone made, arriving by a sync, could not): the
    bring journal is set aside while it runs."""
    journal = fx.root / home / ".tropo-studio/bring-journal.jsonl"
    aside = journal.with_name(journal.name + ".aside")
    journal.rename(aside)
    try:
        yield
    finally:
        aside.rename(journal)


def interrupted_after_link(fx, source):
    """A named batch of one file, stopped between its link and its unlink: both names stand on one file."""
    bring(fx, PROJECT, "--named", source, env={"TROPO_BRING_FAULT": "after-link"})
    target = fx.root / destination(source)
    assert target.is_file() and os.stat(target).st_ino == os.stat(fx.root / source).st_ino, "the fault left no link"
    assert len(open_journal_lines(fx.root)) == 1, "the fault must leave the batch's line open"
    return target


def held_lines(text):
    return [row.strip() for row in text.splitlines() if row.strip().startswith("Held ")]


HOLD_CALLERS = ["activation", "walker-ingest", "create-sidecar", "apply-event", "relink", "import-batch"]


@pytest.mark.parametrize("caller", HOLD_CALLERS)
def test_ac8_an_open_batch_holds_its_paths_from_every_other_filing_step(fx, caller):
    """A (F3, F4): a batch stopped between its link and its unlink holds its source and its destination. Each step
    that files or adopts a file (the ordinary activation; the walker's ingest, create-sidecar and one applied event;
    the clean-up of a moved pair, relink; an import batch) leaves them alone and names the hold, with the command that
    finishes the batch. Nothing of them is filed, and the command it names, run as printed, finishes the batch: filed
    once, one name."""
    source, target_rel = HELD_NOTE, destination(HELD_NOTE)
    plant(fx.root, source, AGENDA)
    target = interrupted_after_link(fx, source)
    reason = bring_hold(source)
    if caller == "activation":
        out = fx.activate("H1")
        assert f"Held {target_rel}: {reason}" in held_lines(out), out
        assert (fx.root / companion_of(INBOX + "/Guest speaker.pptx")).is_file(), "the file beside it was not filed"
    elif caller == "walker-ingest":
        out = walker_cli(fx, "ingest", "--root", "held-notes", "--executive", "researcher", "--json")
        assert out.returncode == 0, out.stdout + out.stderr
        assert json.loads(out.stdout).get("held_files") == [{"file": source, "reason": reason}], out.stdout
    elif caller == "create-sidecar":
        before = snapshot(fx.root, skip=(LOCKS,))
        out = walker_cli(fx, "create-sidecar", "--source", str(fx.root / source), "--executive", "researcher")
        assert out.returncode == 1, out.stdout + out.stderr
        assert f"held {source}: {reason}; nothing filed" in out.stderr, out.stderr
        assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    elif caller == "apply-event":
        before = snapshot(fx.root, skip=(LOCKS,))
        out = walker_cli(fx, "apply", "--event", json.dumps({"action": "create_sidecar", "path": target_rel}),
                         "--executive", "researcher")
        assert out.returncode == 2, out.stdout + out.stderr
        assert json.loads(out.stdout)["error"] == f"held {target_rel}: {reason}", out.stdout
        assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    elif caller == "relink":
        before = snapshot(fx.root, skip=(LOCKS,))
        out = walker_cli(fx, "relink", target_rel, "--as-new", "--executive", "researcher")
        assert out.returncode == 1, out.stdout + out.stderr
        assert f"held {target_rel}: {reason}; nothing relinked" in out.stderr, out.stderr
        assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    else:
        import yaml
        manifest = fx.root.parent / "bring-held-manifest.yaml"
        fx.addCleanup(lambda: manifest.unlink() if manifest.exists() else None)
        manifest.write_text(yaml.safe_dump({"batch": {"run": "held-run", "owner": "researcher", "scope": "private"},
                                            "files": [{"source": source}]}, sort_keys=False), encoding="utf-8")
        before = snapshot(fx.root, skip=(LOCKS,))
        out = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-import-batch.py"), "apply", str(manifest),
                              "--executive", "researcher", "--studio-root", str(fx.root)], cwd=fx.root,
                             capture_output=True, text=True, timeout=240)
        assert out.returncode == 1, out.stdout + out.stderr
        assert f"held {source}: {reason}; nothing was written" in out.stdout + out.stderr, out.stdout + out.stderr
        assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    for place in (source, target_rel):
        assert not (fx.root / companion_of(place)).exists(), f"{place} was filed while its batch held it"
    assert records_naming(fx.root, source, target_rel) == [], "a held path has a record"
    assert len(open_journal_lines(fx.root)) == 1
    command = shlex.split(reason.split("to finish it run: ", 1)[1][:-1])
    assert command[:4] == ["python3", "vault/tools/tropo-project.py", "--as", "researcher"], command
    data = receipt(cli(fx.root, *command[4:], "--json", actor="researcher"))
    assert_filed(fx.root, target_rel, sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert not (fx.root / source).exists() and os.stat(target).st_nlink == 1, "the file kept two names"
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_source_saved_by_replacing_it_after_the_link_is_brought_new_and_the_old_never_filed(fx):
    """F3 (p2): a crash after the link, the source saved by replacing it (a new file renamed over it), then an
    ordinary activation, as a restarted session activates before it retries. The activation leaves the batch's link
    of the old version alone, as held; the retry takes that link back and brings the saved version. The old version
    is never filed, and the file ends with one name and one record."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    interrupted_after_link(fx, source)
    assert "linked" in steps_of(fx.root, source), "the completed link was not recorded before the next act"
    saved = AGENDA + b"An invented line the person saved afterwards.\n"
    os.replace(plant(fx.root, source + ".saving", saved), fx.root / source)
    out = fx.activate("H1")
    assert not (fx.root / companion_of(destination(source))).exists(), "the activation filed the old version:\n" + out
    assert f"Held {destination(source)}: {bring_hold(source)}" in held_lines(out), out
    data = receipt(bring(fx, PROJECT, "--named", source))
    assert_filed(fx.root, destination(source), sha_bytes(saved), kind="named", data=data, source=source)
    assert not (fx.root / source).exists() and os.stat(fx.root / destination(source)).st_nlink == 1
    assert len(records_naming(fx.root, source, destination(source))) == 1
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_source_edited_in_place_while_both_names_stand_is_brought_once_with_one_name(fx):
    """F4 (p11): a crash after the link, an ordinary activation, then the person edits the source in place (the one
    file both names stand on). The activation leaves the link alone, as held. The retry takes the link back (the file
    changed since its check) and brings the edited file afresh: filed once, with one name, and the line closed."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    interrupted_after_link(fx, source)
    out = fx.activate("H1")
    assert not (fx.root / companion_of(destination(source))).exists(), "the activation filed the batch's link:\n" + out
    with open(fx.root / source, "ab") as handle:
        handle.write(b"An invented line the person added in place.\n")
    edited = (fx.root / source).read_bytes()
    data = receipt(bring(fx, PROJECT, "--named", source))
    assert_filed(fx.root, destination(source), sha_bytes(edited), kind="named", data=data, source=source)
    assert not (fx.root / source).exists() and os.stat(fx.root / destination(source)).st_nlink == 1
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_both_names_standing_on_a_file_filed_since_are_left_untouched_and_the_line_waits(fx):
    """F4's residue, table row 4 filed since: a step that could not see the batch's hold filed its link while both
    names stood, and the person then edited the file. Nothing is touched and the line stays open (never closed with
    two names on one filed file); the receipt describes both names without telling the person to delete one. Once
    the person independently removes the source's name, the recorded linked step proves the move. Edited bytes
    still need ordinary activation to refresh the existing UID before current filing can be verified."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    interrupted_after_link(fx, source)
    with hold_blind(fx):
        fx.activate("H1")
    uid = str(front(fx.root / companion_of(destination(source)))["uid"])
    with open(fx.root / source, "ab") as handle:
        handle.write(b"An invented line the person added in place.\n")
    before = snapshot(fx.root, skip=(LOCKS,))
    item = line(receipt(bring(fx, PROJECT, "--named", source)), source)
    assert item["verdict"] == "refused" and "both its names" in item["reason"], item
    assert "remove" not in item["reason"], item
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    assert len(open_journal_lines(fx.root)) == 1, "the line was closed with two names on one filed file"
    (fx.root / source).unlink()
    edited = (fx.root / destination(source)).read_bytes()
    waiting = bring(fx, PROJECT, "--named", source)
    item = line(receipt(waiting), source)
    assert waiting.returncode == 1 and item["move_status"] == "historical", item
    assert item["verdict"] == "moved, not filed" and not item.get("uid"), item
    assert "activation" in item["reason"] and "--close-unresolved" not in item["reason"]
    assert open_journal_lines(fx.root) and (fx.root / destination(source)).read_bytes() == edited
    fx.activate("FiledAliasRefresh")
    final = bring(fx, PROJECT, "--named", source)
    assert final.returncode == 0 and line(receipt(final), source)["uid"] == uid
    assert not open_journal_lines(fx.root) and "moved" in steps_of(fx.root, source)
    assert os.stat(fx.root / destination(source)).st_nlink == 1
    assert assert_filed(fx.root, destination(source), sha_bytes(edited)) == uid
    board = (fx.root / HOME / "spring workshop-board.md").read_text()
    assert board.count(uid) == 1 and "[original](01-inbox/agenda.md)" in board
    again = bring(fx, PROJECT, "--named", source)
    assert again.returncode == 0 and line(receipt(again), source)["uid"] == uid
    assert_unique(fx.root)


@pytest.mark.parametrize("route", ["named", "confirmed"])
def test_ac8_a_moved_file_saved_by_replacing_it_where_it_landed_is_never_reported_not_moved(fx, route):
    """F1 (p12, p14), F2 (p4), F5, ruling C: filing is refused after the move (another operation took hold of the
    file the moment it landed), and the receipt says `moved, not filed`. That hold ends; the person opens the file
    where it landed and saves it, by replacing it. The same command reports it `moved, not filed` (changed where it
    landed), never as not moved or not found; it keeps the batch's line open (AC9) and releases that destination's
    hold, so the next activation files the saved file. The same command then reports it moved, under that uid, and
    closes the line; run once more, it says the same."""
    if route == "named":
        loose_files(fx)
        source = "fair-notes/agenda.md"
        target, args = destination(source), [PROJECT, "--named", source]
    else:
        source = "harvest-fair/stalls.md"
        plant(fx.root, source, STALLS)
        token = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"), [source])["token"]
        target, args = destination(source, folder="harvest-fair"), [PROJECT, "--confirm", token, "harvest-fair"]
    journal = fx.root / HOME / ".tropo-studio/milestone-journal.jsonl"
    hold = json.dumps({"id": "invented-hold", "uid": "aaaa00000099", "target": target})
    first = line(receipt(bring(fx, *args, prelude=AFTER_LINK.format(
        target=str(fx.root / target), hook=f"open({str(journal)!r}, 'w').write({hold!r} + '\\n')"))), source)
    assert first["verdict"] == "moved, not filed", first
    journal.unlink()
    saved = b"The invented file as the person saved it in the project.\n"
    os.replace(plant(fx.root, INBOX + "/saving.tmp", saved), fx.root / target)
    item = line(receipt(bring(fx, *args)), source)
    assert item["verdict"] == "moved, not filed" and "changed at its destination" in item["reason"], item
    assert len(open_journal_lines(fx.root)) == 1, "a moved, not filed line was closed (AC9 keeps it open)"
    assert "released" in steps_of(fx.root, source), journal_lines(fx.root)
    fx.activate("H1")
    companion = fx.root / companion_of(target)
    assert companion.is_file(), "the next activation did not file the saved file: its hold was not released"
    uid = str(front(companion)["uid"])
    for _ in range(2):
        again = line(receipt(bring(fx, *args)), source)
        assert again["verdict"] == "moved" and again.get("uid") == uid, again
        assert not open_journal_lines(fx.root), "the line was not closed once the file was filed"
    assert (fx.root / target).read_bytes() == saved and not (fx.root / source).exists()
    assert_unique(fx.root)


def test_ac8_a_brought_file_renamed_in_the_project_is_still_reported_moved_under_its_uid(fx):
    """B (p7): a file brought and filed, then renamed where it landed, and an activation follows the rename. The same
    command reports it moved, under the uid it was filed as (recorded), never as not moved or not found."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    uid = line(receipt(bring(fx, PROJECT, "--named", source)), source)["uid"]
    renamed = INBOX + "/agenda (final).md"
    os.rename(fx.root / destination(source), fx.root / renamed)
    # Before intake follows the rename, only the durable filing receipt establishes the UID.
    # After intake, H4's indexed location is another valid route; exercise both readers.
    before_intake = line(receipt(bring(fx, PROJECT, "--named", source)), source)
    assert before_intake["verdict"] == "moved" and before_intake.get("previous_uid") == uid, before_intake
    assert before_intake["location_status"] == "unresolved", before_intake
    fx.activate("H1")
    assert str(front(fx.root / companion_of(renamed))["uid"]) == uid, "fixture: the activation did not follow it"
    item = line(receipt(bring(fx, PROJECT, "--named", source)), source)
    assert item["verdict"] == "moved" and item.get("previous_uid") == uid and not item.get("uid"), item
    assert item["observed_registrations"] == [dict(uid=uid, path=renamed)]
    assert not open_journal_lines(fx.root) and (fx.root / renamed).read_bytes() == AGENDA
    assert_unique(fx.root)


IN_FLIGHT = {  # the fault: a step announced or done on disk, its completion not yet recorded
    "before-link": "linked",  # round 4: after `linking`, before the link
    "link-unrecorded": "linked",
    "before-unlink": "moved",  # round 4: after `unlinking`, before the unlink
    "unlink-unrecorded": "moved",
    "filed-unrecorded": "filed",
}


@pytest.mark.parametrize("point", sorted(IN_FLIGHT))
def test_ac8_a_step_done_but_not_yet_recorded_is_read_from_the_disk_and_then_recorded(fx, point):
    """B: each step of each file is recorded as it completes. A crash after a step and before its record leaves that
    one step in flight, which the retry reads from the disk (both names on one file; the source gone and the
    journaled bytes at the reserved name; the file filed) and then records. The batch finishes once: one record, one
    name, the line closed."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": point})
    assert len(open_journal_lines(fx.root)) == 1, "the fault must leave the batch's line open"
    assert IN_FLIGHT[point] not in steps_of(fx.root, source), "the step in flight was recorded before the fault"
    data = receipt(bring(fx, *args))
    uid = assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert not (fx.root / source).exists() and os.stat(fx.root / destination(source)).st_nlink == 1
    assert {"moved", "filed"} <= set(steps_of(fx.root, source)), journal_lines(fx.root)
    assert records_naming(fx.root, source, destination(source)) == [uid], "the retry filed it a second time"
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def rewrite_journal(fx, change):
    """Each opening line's files, changed by `change(entry)`: what a remount or a recycled inode does to what the
    journal recorded, seen from the disk."""
    journal = fx.root / JOURNAL
    rows = [json.loads(text) for text in journal.read_text().splitlines() if text.strip()]
    for item in rows:
        for entry in item.get("files", []):
            change(entry)
    journal.write_text("".join(json.dumps(item) + "\n" for item in rows))


@pytest.mark.parametrize("point", ["after-link", "after-journal"])
def test_ac8_a_device_number_changed_since_the_journal_still_finds_the_batchs_own_file(fx, point):
    """F6: the journal recorded the source's device and inode, and a remount changes the device number. The inode
    alone identifies the batch's own file: the retry finishes the batch, never abandoning it as replaced or
    occupied, and the file ends with one name."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": point})
    rewrite_journal(fx, lambda entry: entry.update(dev=entry["dev"] + 1))
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert not (fx.root / source).exists() and os.stat(fx.root / destination(source)).st_nlink == 1
    assert not open_journal_lines(fx.root)
    assert not [item for item in journal_lines(fx.root) if item.get("abandoned")], journal_lines(fx.root)
    assert_unique(fx.root)


@pytest.mark.parametrize("row", ["source-here", "source-gone"])
def test_ac8_an_inode_the_journal_never_recorded_linking_is_never_taken_for_the_batchs(fx, row):
    """F7 (p8; table rows 5 and 9): a stranger's file at the reserved name carries the inode the journal recorded for
    the source (a filesystem that recycles inode numbers can do this), and the journal never recorded a link. It is
    never taken for the batch's own: never taken back out of the project (row 5, even with the journaled bytes), and
    never reported as moved (row 9). It stays as it is and unfiled; the line closes with nothing moved."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    if row == "source-here":
        content = AGENDA  # the journaled bytes too
    else:
        content = b"A stranger's invented file, unrelated to the batch.\n"
        (fx.root / source).unlink()
    stranger = plant(fx.root, destination(source), content)
    rewrite_journal(fx, lambda entry: entry.update(ino=os.stat(stranger).st_ino))
    data = receipt(bring(fx, *args))
    assert stranger.is_file() and stranger.read_bytes() == content, "the stranger's file was taken or changed"
    assert_not_filed(fx.root, destination(source))
    assert_refused(data, source, REASONS["occupied"])
    if row == "source-here":
        assert (fx.root / source).read_bytes() == AGENDA
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def as_round_two(fx):
    """The journal as repair round 2 wrote it: no `steps` in an opening line, and no step records."""
    journal = fx.root / JOURNAL
    rows = [json.loads(text) for text in journal.read_text().splitlines() if text.strip()]
    kept = [{key: value for key, value in item.items() if key != "steps"} for item in rows if "step" not in item]
    journal.write_text("".join(json.dumps(item) + "\n" for item in kept))


@pytest.mark.parametrize("row", ["row-5", "row-8"])
def test_ac8_a_line_written_before_step_records_still_reads_its_steps_by_the_journaled_inode(fx, row):
    """Compatibility: a line written before step records (round 2) still has its in-flight steps read from the disk
    by the journaled inode, as round 2 read them. Row 5: the source saved by replacing it after the link; the batch's
    link of the old version is taken back and the saved version brought. Row 8: the moved file rewritten where it
    landed; it is reported `moved, not filed` (changed), never as not moved."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    if row == "row-5":
        bring(fx, *args, env={"TROPO_BRING_FAULT": "after-link"})
        as_round_two(fx)
        saved = AGENDA + b"An invented line the person saved afterwards.\n"
        os.replace(plant(fx.root, source + ".saving", saved), fx.root / source)
        data = receipt(bring(fx, *args))
        assert_filed(fx.root, destination(source), sha_bytes(saved), kind="named", data=data, source=source)
        assert not open_journal_lines(fx.root)
    else:
        bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
        as_round_two(fx)
        (fx.root / destination(source)).write_bytes(b"Different invented bytes, written where it landed.\n")
        item = line(receipt(bring(fx, *args)), source)
        assert item["verdict"] == "moved, not filed" and "changed at its destination" in item["reason"], item
    assert_unique(fx.root)


@pytest.mark.parametrize("route", ["named", "confirmed"])
def test_ac8_a_call_naming_any_file_of_an_open_batch_finishes_the_whole_batch(fx, route):
    """D (p13): after `moved, not filed`, the request run again for one of its files finishes the whole batch, never
    saying `not found` of the file it names: both files are filed and the line closes."""
    if route == "named":
        loose_files(fx)
        shown = {source: content for source, content in zip(TWO_NAMED, (AGENDA, BUDGET))}
        first, again, folder = TWO_NAMED_ARGS, (PROJECT, "--named", TWO_NAMED[0]), None
    else:
        shown = {"harvest-fair/stalls.md": STALLS, "harvest-fair/route.md": ROUTE}
        for source, content in shown.items():
            plant(fx.root, source, content)
        token = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"), list(shown))["token"]
        first = (PROJECT, "--confirm", token, "harvest-fair")
        again, folder = (PROJECT, "--confirm", token, "harvest-fair/stalls.md"), "harvest-fair"
    refuse_membership_edges(fx.root)
    data = receipt(bring(fx, *first))
    assert {line(data, source)["verdict"] for source in shown} == {"moved, not filed"}, data["lines"]
    allow_membership_edges(fx.root)
    data = receipt(bring(fx, *again))
    for source, content in shown.items():
        assert_filed(fx.root, destination(source, folder=folder), sha_bytes(content), kind=route, data=data,
                     source=source)
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_an_open_batch_holds_its_source_and_a_closed_one_holds_nothing(fx):
    """A: while a batch is open, its source is held from the walker's ingest of the folder it lies in; once the batch
    has finished, nothing of it is held, so a new file the person puts where the brought one was is ingested."""
    loose_files(fx)
    source = "loose-notes/idea.txt"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    out = walker_cli(fx, "ingest", "--root", "loose-notes", "--executive", "researcher", "--json")
    assert json.loads(out.stdout).get("held_files") == [{"file": source, "reason": bring_hold(source)}], out.stdout
    assert not (fx.root / companion_of(source)).exists()
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination(source), sha_bytes(IDEA), kind="named", data=data, source=source)
    from lib import held_paths
    holds = held_paths.held_paths(fx.root / HOME, fx.root, "researcher")
    assert destination(source) not in holds, "a closed batch still holds its destination"
    plant(fx.root, source, b"A new invented idea, put where the brought one was.\n")
    assert source in walker_ingest(fx, "loose-notes"), "a closed batch still holds its source"
    assert_unique(fx.root)


DAMAGE = {  # a line no bring could have written: not JSON, or a batch whose files have no places or bytes
    "not-a-line": "not a journal line\n",
    "a-batch-without-places": json.dumps({"id": "invented", "kind": "named", "files": [{"source": "x.txt"}]}) + "\n",
}


@pytest.mark.parametrize("damage", sorted(DAMAGE))
def test_ac8_a_bring_journal_that_cannot_be_read_stops_its_own_project_only(fx, damage):
    """A: a damaged bring journal cannot say which paths its batches hold, so its project files nothing this time:
    the activation says so with the cure, and bring itself refuses in the same words. The rest of the Studio goes on:
    a loose folder elsewhere is still ingested."""
    loose_files(fx)
    journal = fx.root / JOURNAL
    journal.write_text(DAMAGE[damage])
    out = fx.activate("H1")
    assert "bring journal unreadable" in out and "mv " in out, out
    assert not (fx.root / companion_of(INBOX + "/Guest speaker.pptx")).exists(), "the project filed with its holds unread"
    assert_refused(receipt(bring(fx, PROJECT, "--named", "fair-notes/agenda.md")), "fair-notes/agenda.md",
                   "bring journal unreadable")
    assert (fx.root / "fair-notes/agenda.md").read_bytes() == AGENDA
    assert "loose-notes/idea.txt" in walker_ingest(fx, "loose-notes"), "the damaged journal stopped the whole Studio"
    journal.unlink()
    assert_unique(fx.root)


def strict_visibility(monkeypatch):
    """In this process, the production constructor boundary with the B4a fixture resolver (the STRICT prelude): the
    researcher may not see the private project."""
    from lib.viewer_projection import SqliteGraphSource, ViewerProjection
    from tests.test_viewer_projection import base_context, base_resolver
    monkeypatch.setattr(ViewerProjection, "from_repo_root", classmethod(lambda cls, root: cls.from_resolver(
        SqliteGraphSource(Path(root) / "vault/00-index.sqlite", Path(root)), base_resolver(),
        audience_context=base_context())))


@pytest.mark.parametrize("case", ["no-actor", "an-actor-who-may-not-see"])
def test_ac9_a_hold_names_its_command_only_to_an_actor_who_may_see_the_project(fx, monkeypatch, case):
    """A, AC9: the command a hold names carries the project's uid, so only an actor the visibility decision lets see
    the project is shown it (with `--as` that actor); a step that cannot name its actor, or one who may not see the
    project, gets the plain reason, which names no uid. Both the source and the destination are held."""
    plant(fx.root, HELD_NOTE, AGENDA)
    interrupted_after_link(fx, HELD_NOTE)
    from lib import held_paths
    seen = held_paths.held_paths(fx.root / HOME, fx.root, "researcher")
    assert (seen.get(HELD_NOTE), seen.get(destination(HELD_NOTE))) == (bring_hold(HELD_NOTE),) * 2, seen
    if case == "no-actor":
        held = held_paths.held_paths(fx.root / HOME, fx.root)
    else:
        strict_visibility(monkeypatch)
        held = held_paths.held_paths(fx.root / HOME, fx.root, "researcher")
    assert (held.get(HELD_NOTE), held.get(destination(HELD_NOTE))) == (BRING_HOLD, BRING_HOLD), held
    assert PROJECT not in json.dumps(held), "a hold named the project's uid to an actor who may not see it"


def test_ac4_a_mixed_requests_confirmation_lists_what_its_named_batch_moved(fx):
    """E (F8): a mixed request moves its named file and previews the rest. The confirmation's receipt covers the whole
    request: first the named file as it is now (moved, under its uid) marked as moved earlier in this request, then
    what the confirmation moved, and nothing of any other request, in the JSON, the text and the ready sentences."""
    loose_files(fx)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    plant(fx.root, "winter-fair/tents.md", b"# Tents\n")
    # Another mixed request: its named batch carries a preview token of its own, which is not this one.
    other = receipt(bring(fx, PROJECT, "--named", "fair-notes/budget.csv", "--inferred", "winter-fair"))
    assert TOKEN.fullmatch(str(other.get("token"))), other
    mixed = receipt(bring(fx, PROJECT, "--named", "fair-notes/agenda.md", "--inferred", "harvest-fair"))
    assert mixed["token"] != other["token"]
    uid = line(mixed, "fair-notes/agenda.md")["uid"]
    args = [PROJECT, "--confirm", mixed["token"], "harvest-fair"]
    data = receipt(bring(fx, *args))
    first = data["lines"][0]
    assert (first["source"], first["verdict"], first.get("uid")) == ("fair-notes/agenda.md", "moved", uid), data["lines"]
    assert first.get("note") == "moved earlier in this request", first
    assert_filed(fx.root, destination("harvest-fair/stalls.md", folder="harvest-fair"), sha_bytes(STALLS),
                 kind="confirmed", data=data, source="harvest-fair/stalls.md")
    assert [item["source"] for item in data["lines"]] == ["fair-notes/agenda.md", "harvest-fair/stalls.md"], data["lines"]
    assert data["relay"][0] == (f"Moved: fair-notes/agenda.md -> {destination('fair-notes/agenda.md')} "
                                "(moved earlier in this request)"), data["relay"]
    text = bring(fx, *args, json_out=False)
    assert [row for row in text_lines(text.stdout) if row.startswith("moved: fair-notes/agenda.md")
            and "(moved earlier in this request)" in row and uid in row], text.stdout
    assert_unique(fx.root)


def test_ac10_start_a_project_step3_says_held_files_and_a_mixed_confirmation():
    """Repair round 3: Step 3 tells the agent that an interrupted bring's files are held, and named as held with the
    command that finishes it, and that a mixed request's confirmation lists its named files again."""
    step3 = playbook_step3()
    assert re.search(r"held[^.]*the command that finishes the bring", step3, re.S), "Step 3 does not say held files"
    assert "moved earlier in this request" in step3, "Step 3 does not say a mixed confirmation lists the named files"


NOTE_FAILS = """from lib import project_bring
def _note_request(run, ids, token):
    raise OSError(28, 'an invented failure noting the request', str(run.journal))
project_bring.note_request = _note_request
"""


def test_ac4_a_mixed_request_whose_note_cannot_be_written_still_prints_its_receipt(fx):
    """E, B2: the named batch has moved, and the note linking the preview to it cannot be written. The receipt is
    printed all the same, with the moved file, the preview and its token, and says the confirmation will list only
    what it confirms."""
    loose_files(fx)
    plant(fx.root, "harvest-fair/stalls.md", STALLS)
    data = receipt(bring(fx, PROJECT, "--named", "fair-notes/agenda.md", "--inferred", "harvest-fair",
                         prelude=NOTE_FAILS))
    assert_filed(fx.root, destination("fair-notes/agenda.md"), sha_bytes(AGENDA), kind="named", data=data,
                 source="fair-notes/agenda.md")
    assert line(data, "harvest-fair/stalls.md")["verdict"] == "previewed" and TOKEN.fullmatch(str(data.get("token")))
    assert "invented failure noting the request" in str(data.get("request")), data
    assert_unique(fx.root)


# =============================================================================================================== #
# Repair round 4 (Argus's HOLD of facfc23cac: H1 to H4). Each act is announced before it and recorded after it, so  #
# no step is inferred (H1, H2); a new file at a moved file's old path is its own (H3); a moved file gone from its  #
# destination keeps its line open until this project's index places it (H4, AC9 kept). `project_bring.TABLE`.    #
# =============================================================================================================== #

NEW_BYTES = b"A new invented file the person wrote where the brought one was.\n"
SAVED = AGENDA + b"An invented line the person saved afterwards.\n"
UNRESOLVED_WORDS = "journaled destination has no current registration"
NEW_AT_SOURCE_WORDS = "the file at this path now is another one"


def record_steps(fx, source, *steps):
    """The steps an earlier run of the open line recorded for `source`, appended in the journal's own shape."""
    line_id = open_journal_lines(fx.root)[0]["id"]
    with open(fx.root / JOURNAL, "a") as handle:
        handle.write("".join(json.dumps({"id": line_id, "step": step, "source": source}) + "\n" for step in steps))


FAILS_TO_RECORD = """from lib import pair_move
_real_append = pair_move.append
def _append(journal, value):
    if isinstance(value, dict) and value.get("step") == {step!r}:
        raise OSError(28, 'No space left on device (invented)', str(journal))
    return _real_append(journal, value)
pair_move.append = _append
"""


def save_by_rename(fx, relative, data):
    """What an editor that saves by writing a new file and renaming it over the old one does."""
    os.replace(plant(fx.root, relative + ".saving", data), fx.root / relative)


@pytest.mark.parametrize("how", ["crash", "failed-append"])
def test_ac8_a_link_not_yet_recorded_then_a_save_by_rename_brings_the_saved_version(fx, how):
    """H1 (w8): the link is made, and its `linked` record never written (a crash, or a full disk). The person then
    saves the source by rename. The retry recognises the batch's own link from what the journal announced (the
    intent, the inode, the bytes, no companion), takes it back and brings the saved version; the line is never closed
    with the old version left in the project, and the next activation files nothing of it."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    if how == "crash":
        bring(fx, *args, env={"TROPO_BRING_FAULT": "link-unrecorded"})
    else:
        assert receipt(bring(fx, *args, prelude=FAILS_TO_RECORD.format(step="linked")))["lines"], "no receipt"
    target = fx.root / destination(source)
    assert target.is_file() and os.stat(target).st_ino == os.stat(fx.root / source).st_ino, "the link was not made"
    assert len(open_journal_lines(fx.root)) == 1 and "linked" not in steps_of(fx.root, source)
    save_by_rename(fx, source, SAVED)
    data = receipt(bring(fx, *args))
    fx.activate("H1")
    assert_filed(fx.root, destination(source), sha_bytes(SAVED), kind="named", data=data, source=source)
    assert not (fx.root / source).exists() and os.stat(target).st_nlink == 1
    assert len(records_naming(fx.root, source, destination(source))) == 1, "the old version was filed too"
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


@pytest.mark.parametrize("how", ["crash", "failed-append"])
def test_ac8_an_unlink_not_yet_recorded_then_a_rename_in_the_inbox_never_ends_not_found(fx, how):
    """E1: without a moved record or the reserved destination, source absence does not prove completion.
    Preserve the renamed file and offer only the existing explicit unresolved close."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    if how == "crash":
        bring(fx, *args, env={"TROPO_BRING_FAULT": "unlink-unrecorded"})
    else:
        assert receipt(bring(fx, *args, prelude=FAILS_TO_RECORD.format(step="moved")))["lines"], "no receipt"
    assert not (fx.root / source).exists() and "moved" not in steps_of(fx.root, source)
    renamed = INBOX + "/agenda (kept).md"
    os.rename(fx.root / destination(source), fx.root / renamed)
    before = snapshot(fx.root, skip=(LOCKS, JOURNAL))
    item = line(receipt(bring(fx, *args)), source)
    assert item["verdict"] == "refused" and item["move_status"] == "unresolved" and not item.get("uid"), item
    assert len(open_journal_lines(fx.root)) == 1 and "released" not in steps_of(fx.root, source)
    assert snapshot(fx.root, skip=(LOCKS, JOURNAL)) == before
    closed = bring(fx, PROJECT, "--close-unresolved", item["attempt_id"])
    assert closed.returncode == 1 and line(receipt(closed), source)["move_status"] == "unresolved"
    assert not open_journal_lines(fx.root) and snapshot(fx.root, skip=(LOCKS, JOURNAL)) == before
    assert (fx.root / renamed).read_bytes() == AGENDA
    assert_unique(fx.root)


@pytest.mark.parametrize("step", ["linking", "unlinking"])
def test_ac8_an_announcement_that_cannot_be_written_stops_before_its_act(fx, step):
    """H1, H2: an act is announced before it is done, and an announcement that cannot be written (a full disk) stops
    the step before the act: no link without `linking`, no unlink without `unlinking`. The receipt is printed, the
    line stays open, and the same command finishes it."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    data = receipt(bring(fx, *args, prelude=FAILS_TO_RECORD.format(step=step)))
    target = fx.root / destination(source)
    assert (fx.root / source).read_bytes() == AGENDA, "the source lost its name though its unlink was never announced"
    if step == "linking":
        assert not target.exists(), "a link was made though it was never announced"
    else:
        assert os.stat(target).st_ino == os.stat(fx.root / source).st_ino
    assert line(data, source)["verdict"] == "refused" and len(open_journal_lines(fx.root)) == 1, data["lines"]
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert not (fx.root / source).exists() and not open_journal_lines(fx.root)
    assert_unique(fx.root)


def row_eight_waiting(fx, args, source, target):
    """A line left open after its move (row 8: the file edited where it landed), then filed by an activation."""
    with open(fx.root / target, "ab") as handle:
        handle.write(b"An invented line added where the file landed.\n")
    item = line(receipt(bring(fx, *args)), source)
    assert item["verdict"] == "moved, not filed" and len(open_journal_lines(fx.root)) == 1, item
    fx.activate("H1")
    return str(front(fx.root / companion_of(target))["uid"])


@pytest.mark.parametrize("route", ["named", "confirmed", "confirmed-folder"])
def test_ac8_a_new_file_at_the_path_an_open_batch_moved_is_checked_and_reported_as_itself(fx, route):
    """H3 (w11, w11b): a line is left open after its move, and the person writes a new file at the moved file's old
    path and names that path (or confirms it, or its folder, with the old token). The open line never takes the new
    file: the new file is checked by its own batch and reported as itself (refused, the reserved name being taken;
    in a confirmed folder, left in place as not shown), never as the old move, and it stays where it is, unfiled.
    The old line's own file is reported with a note, and since nothing of that line can move again, the line is
    finished and closed."""
    if route == "named":
        loose_files(fx)
        source = "fair-notes/agenda.md"
        args = [PROJECT, "--named", source]
        target = destination(source)
    elif route == "confirmed":
        source = "harvest-fair/stalls.md"
        plant(fx.root, source, STALLS)
        token = preview_of(bring(fx, PROJECT, "--inferred", source), [source])["token"]
        args = [PROJECT, "--confirm", token, source]
        target = destination(source)
    else:
        source = "harvest-fair/stalls.md"
        plant(fx.root, source, STALLS)
        token = preview_of(bring(fx, PROJECT, "--inferred", "harvest-fair"), [source])["token"]
        args = [PROJECT, "--confirm", token, "harvest-fair"]
        target = destination(source, folder="harvest-fair")
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    uid = row_eight_waiting(fx, args, source, target)
    plant(fx.root, source, NEW_BYTES)
    result = bring(fx, *args)
    data = receipt(result)
    new = [item for item in data["lines"] if item["source"] == source and item["verdict"] != "moved"]
    expected = "left in place" if route == "confirmed-folder" else "refused"
    assert len(new) == 1 and new[0]["verdict"] == expected and not new[0].get("uid"), data["lines"]
    old = [item for item in data["lines"] if item["source"] == source and item["verdict"] == "moved"]
    assert old and all(item.get("uid") == uid and NEW_AT_SOURCE_WORDS in item.get("note", "") for item in old), old
    if route != "confirmed-folder":
        assert result.returncode == 1, "a refused new file was reported as done"
    assert (fx.root / source).read_bytes() == NEW_BYTES and not (fx.root / companion_of(source)).exists()
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_hard_link_the_person_made_at_the_reserved_name_is_never_taken_for_the_batchs(fx):
    """H1: nothing is inferred. Before the batch announced any link, the person made a hard link of the file at its
    reserved name (both names on one file, the journaled inode). The batch announced no link, so that link is not
    its own: the retry refuses the occupied name and never removes the source's name."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-journal"})
    os.link(fx.root / source, fx.root / destination(source))
    data = receipt(bring(fx, *args))
    assert_refused(data, source, REASONS["occupied"])
    assert (fx.root / source).read_bytes() == AGENDA and (fx.root / destination(source)).is_file()
    assert_not_filed(fx.root, destination(source))
    assert not open_journal_lines(fx.root)


def test_ac8_a_moved_files_old_path_is_not_held_against_a_new_file_there(fx):
    """H3, A: while a line is open, it holds the source of every file it has not moved, never the old path of one it
    has: a new file the person puts there is ingested as ever, beside the not-yet-moved file, which stays held."""
    loose_files(fx)
    bring(fx, *TWO_NAMED_ARGS, env={"TROPO_BRING_FAULT": "after-move"})
    assert not (fx.root / TWO_NAMED[0]).exists() and (fx.root / TWO_NAMED[1]).is_file(), "fixture: one moved"
    plant(fx.root, TWO_NAMED[0], NEW_BYTES)
    from lib import held_paths
    held = held_paths.held_paths(fx.root, fx.root, "researcher")
    assert TWO_NAMED[0] not in held and TWO_NAMED[1] in held, held
    ingested = walker_ingest(fx, "fair-notes")
    assert TWO_NAMED[0] in ingested and TWO_NAMED[1] not in ingested, ingested
    freshen(fx, str(front(fx.root / "fair-notes/sub/.tropo-studio/.tropo-folder.md")["uid"]))  # the fixture ingest's
    assert_unique(fx.root)


def test_ac8_a_recorded_move_put_back_at_its_source_is_not_moved_again_with_the_other_file(fx):
    """B1, H3: after the first move, the person puts that same inode back at its source. A retry naming only
    the batch's other file must not move the put-back file again. Its earlier move remains recorded, unresolved
    and open; the other file is filed. A recorded completion cannot be inferred away from current disk state."""
    loose_files(fx)
    first, second = TWO_NAMED
    bring(fx, *TWO_NAMED_ARGS, env={"TROPO_BRING_FAULT": "after-move"})
    assert "moved" in steps_of(fx.root, first) and not (fx.root / first).exists()
    original_inode = os.stat(fx.root / destination(first)).st_ino
    os.rename(fx.root / destination(first), fx.root / first)
    data = receipt(bring(fx, PROJECT, "--named", second))
    assert (fx.root / first).is_file(), "the retry moved the person's put-back file without naming it"
    assert (fx.root / first).read_bytes() == AGENDA
    assert os.stat(fx.root / first).st_ino == original_inode
    assert not (fx.root / destination(first)).exists(), "the old destination was populated a second time"
    assert_not_filed(fx.root, first)
    assert_not_filed(fx.root, destination(first))
    item = line(data, first)
    assert item["verdict"] == "moved, not filed" and "returned to its source" in item["reason"], item
    assert item["current_path"] == first and item.get("destination") != first, item
    assert_filed(fx.root, destination(second), sha_bytes(BUDGET), kind="named", data=data, source=second)
    assert len(open_journal_lines(fx.root)) == 1, "the unresolved earlier move lost its recovery line"
    assert_unique(fx.root)


def as_round_three(fx):
    """The journal as repair round 3 wrote it: `steps: true`, and no announcements (`linking`, `unlinking`)."""
    journal = fx.root / JOURNAL
    rows = [json.loads(text) for text in journal.read_text().splitlines() if text.strip()]
    kept = [dict(item, steps=True) if "files" in item else item for item in rows
            if item.get("step") not in ("linking", "unlinking")]
    journal.write_text("".join(json.dumps(item) + "\n" for item in kept))


@pytest.mark.parametrize("point", ["link-unrecorded", "unlink-unrecorded"])
def test_ac8_a_line_written_before_announcements_still_reads_its_step_in_flight_from_the_disk(fx, point):
    """Compatibility: a line written by round 3 announces no act. Its step in flight is read from the disk as round 3
    read it: both names on one file are its link (a crash after the link), and the source gone with the journaled
    bytes at the reserved name is its move (a crash after the unlink). The same command finishes it."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": point})
    as_round_three(fx)
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert not (fx.root / source).exists() and not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_moved_file_renamed_in_the_project_keeps_its_line_open_until_the_index_places_it(fx):
    """A223 event100: proven move history survives, but registration elsewhere does not complete destination filing.
    The line stays open, the observation is separately labelled, and the actual file remains untouched."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    renamed = INBOX + "/agenda (final).md"
    os.rename(fx.root / destination(source), fx.root / renamed)
    item = line(receipt(bring(fx, *args)), source)
    assert item["verdict"] == "moved, not filed" and item["location_status"] == "unresolved", item
    assert len(open_journal_lines(fx.root)) == 1, "a moved, not filed line was closed (AC9 keeps it open)"
    fx.activate("H1")
    uid = str(front(fx.root / companion_of(renamed))["uid"])
    item = line(receipt(bring(fx, *args)), source)
    assert item["verdict"] == "moved, not filed" and not item.get("uid"), item
    assert item["observed_registrations"] == [dict(uid=uid, path=renamed)]
    assert open_journal_lines(fx.root) and (fx.root / renamed).read_bytes() == AGENDA
    assert_unique(fx.root)


def test_ac8_b1b_an_indexed_renamed_file_with_a_second_name_does_not_finish_the_move(fx):
    """A223 B1b: an index match is insufficient while the file still has another name outside the project."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    renamed = INBOX + "/agenda-current.md"
    os.rename(fx.root / destination(source), fx.root / renamed)
    assert line(receipt(bring(fx, *args)), source)["verdict"] == "moved, not filed"
    fx.activate("B1b")
    uid = str(front(fx.root / companion_of(renamed))["uid"])
    alias = fx.root / "loose-notes/agenda-backup.md"
    os.link(fx.root / renamed, alias)
    before = snapshot(fx.root, skip=(LOCKS,))
    item = line(receipt(bring(fx, *args)), source)
    assert item["verdict"] == "moved, not filed" and item.get("uid") != uid, (
        "the index-followed file was credited while it still had another name", item)
    assert len(open_journal_lines(fx.root)) == 1
    assert os.stat(alias).st_nlink == 2
    assert alias.read_bytes() == (fx.root / renamed).read_bytes() == AGENDA
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    assert_unique(fx.root)


def test_ac8_a_moved_file_another_project_filed_is_never_placed_by_it(fx):
    """H4: only this project's own registered records place a moved file. Moved on into another project's inbox and
    filed there by that project's agent, it is not this project's to report: where it is stays unresolved, and the line
    stays open."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    os.rename(fx.root / destination(source), fx.root / SIBLING_HOME / "01-inbox/agenda.md")
    sibling_governed(fx)
    assert (fx.root / companion_of(SIBLING_HOME + "/01-inbox/agenda.md")).is_file(), "fixture: the sibling filed it"
    item = line(receipt(bring(fx, *args)), source)
    assert item["verdict"] == "moved, not filed" and UNRESOLVED_WORDS in item["reason"], item
    assert len(open_journal_lines(fx.root)) == 1
    assert_unique(fx.root)


def test_ac8_a_link_renamed_in_the_project_while_both_names_stand_waits_and_is_never_linked_again(fx):
    """Table row 2b: a crash after the link, then the person renames the batch's link in the inbox, so the file has
    two names. The retry touches nothing (never a third name at the destination), says to remove a name, and keeps the
    line open. Once the person has removed the renamed copy, the same command brings the file."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    interrupted_after_link(fx, source)
    copy = fx.root / INBOX / "agenda (copy).md"
    os.rename(fx.root / destination(source), copy)
    before = snapshot(fx.root, skip=(LOCKS,))
    item = line(receipt(bring(fx, *args)), source)
    assert item["verdict"] == "refused" and "another name" in item["reason"], item
    assert "remove" not in item["reason"], item
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    assert os.stat(fx.root / source).st_nlink == 2 and len(open_journal_lines(fx.root)) == 1
    copy.unlink()
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert os.stat(fx.root / destination(source)).st_nlink == 1 and not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_a_link_taken_back_cancels_its_announcement(fx):
    """`undone`: the second file's unlink fails and the batch takes its link back, while the first file's filing
    fails, so the line stays open. The person then saves the second file by rename. Its announced unlink was
    cancelled when the link was taken back, so the saved file is not read as moved: it is checked again (replaced since
    its batch began) and never reported as `moved, not filed`."""
    loose_files(fx)
    named = ["fair-notes/agenda.md", "loose-notes/idea.txt"]
    args = [PROJECT, *[a for source in named for a in ("--named", source)]]
    folder = fx.root / "loose-notes"
    fx.addCleanup(os.chmod, folder, 0o755)
    refuse_membership_edges(fx.root)
    bring(fx, *args, prelude=AFTER_LINK.format(target=str(fx.root / destination(named[1])),
                                               hook=f"os.chmod({str(folder)!r}, 0o555)"))
    os.chmod(folder, 0o755)
    allow_membership_edges(fx.root)
    assert len(open_journal_lines(fx.root)) == 1 and "undone" in steps_of(fx.root, named[1]), journal_lines(fx.root)
    save_by_rename(fx, named[1], IDEA + b"An invented idea, saved again.\n")
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination(named[0]), sha_bytes(AGENDA), kind="named", data=data, source=named[0])
    assert line(data, named[1])["verdict"] == "refused", data["lines"]
    assert (fx.root / named[1]).read_bytes() == IDEA + b"An invented idea, saved again.\n"
    assert_unique(fx.root)


def test_ac8_a_hold_whose_file_cannot_be_read_holds_its_paths_and_stops_no_step(fx):
    """A: a crash after the link, then the person removes the source's name, and the link in the inbox cannot be read.
    Whether the file is DONE cannot be read, so its paths stay held, with the plain reason; the reading never stops
    the steps that ask: the activation leaves the link alone and still files the project's other inbox file."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    bring(fx, PROJECT, "--named", source, env={"TROPO_BRING_FAULT": "link-unrecorded"})
    (fx.root / source).unlink()
    target = fx.root / destination(source)
    os.chmod(target, 0)
    fx.addCleanup(os.chmod, target, 0o644)
    out = fx.activate("H1")
    os.chmod(target, 0o644)
    assert (fx.root / companion_of(INBOX + "/Guest speaker.pptx")).is_file(), "the hold stopped the activation:\n" + out
    assert not (fx.root / companion_of(destination(source))).exists(), "a held path was filed:\n" + out
    assert f"Held {destination(source)}: {BRING_HOLD}" in held_lines(out), out


#: Each window between two records (`TABLE`, THE WINDOWS), with what the person does before the retry, and the outcome:
#: `current` the person's file as it is now is brought; `old-kept` the batch's moved file is filed and the file now at
#: the source path stays there as its own; `two-names` the retry waits for a name to be removed; `changed` the file
#: changed where it landed waits for an activation; `placed` a file renamed in the inbox is placed once an activation
#: has filed it; `filed` the file filed before the crash is reported filed. `filed-replaced` proves the move,
#: but an atomic replacement needs activation to verify its current filing (Metis G159's approved ruling).
WINDOWS = {
    ("after-journal", "save"): "current", ("after-journal", "edit"): "current",
    ("before-link", "save"): "unknown", ("before-link", "edit"): "unknown",
    ("link-unrecorded", "save"): "current", ("link-unrecorded", "edit"): "current",
    ("link-unrecorded", "rename"): "two-names",
    ("after-link", "save"): "current", ("after-link", "edit"): "current", ("after-link", "rename"): "two-names",
    ("before-unlink", "save"): "old-kept", ("before-unlink", "edit"): "current",
    ("before-unlink", "rename"): "two-names",
    # E1: an atomic replacement loses the reserved inode before moved is recorded; an in-place edit does not.
    ("unlink-unrecorded", "save"): "unknown", ("unlink-unrecorded", "edit"): "changed",
    ("unlink-unrecorded", "rename"): "unknown", ("unlink-unrecorded", "new-file"): "old-kept",
    ("after-move", "save"): "changed", ("after-move", "edit"): "changed", ("after-move", "rename"): "placed",
    ("after-move", "new-file"): "old-kept",
    ("filed-unrecorded", "save"): "filed-replaced", ("filed-unrecorded", "edit"): "filed-replaced",
    ("filed-unrecorded", "rename"): "placed", ("filed-unrecorded", "new-file"): "old-kept",
}


@pytest.mark.parametrize("window", sorted(WINDOWS), ids=["-".join(key) for key in sorted(WINDOWS)])
def test_ac8_each_window_between_two_records_and_what_the_person_does_next(fx, window):
    """`TABLE`, THE WINDOWS: a crash at each point between two records; then the person saves the file by rename,
    edits it in place, renames it in the inbox, or writes a new file at the old path (each where it applies: the
    source while it has its name, else the file in the project). The retry, with an activation where the outcome
    needs one, ends as `WINDOWS` says, and always with one record per file and nothing lost."""
    point, action = window
    outcome = WINDOWS[window]
    loose_files(fx)
    source, target = "fair-notes/agenda.md", destination("fair-notes/agenda.md")
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": point})
    assert len(open_journal_lines(fx.root)) == 1, "the fault must leave the batch's line open"
    prior_uid = str(front(fx.root / companion_of(target))["uid"]) if outcome == "filed-replaced" else None
    here = (fx.root / source).exists()
    renamed = INBOX + "/agenda (renamed).md"
    edited = SAVED
    if action == "save":
        save_by_rename(fx, source if here else target, edited)
    elif action == "edit":
        with open(fx.root / (source if here else target), "ab") as handle:
            handle.write(SAVED[len(AGENDA):])
    elif action == "rename":
        os.rename(fx.root / target, fx.root / renamed)
    else:
        assert not here, "fixture: a new file at the old path needs the old one gone"
        plant(fx.root, source, NEW_BYTES)
    before_retry = snapshot(fx.root, skip=(LOCKS, JOURNAL))
    result = bring(fx, *args)
    data = receipt(result)
    if outcome == "unknown":
        # Amendment486608df96 replaces the former automatic inference; preserve every ordinary file unchanged.
        item = line(data, source)
        assert result.returncode == 1 and item["move_status"] == "unresolved" and not item.get("uid")
        assert open_journal_lines(fx.root) and snapshot(fx.root, skip=(LOCKS, JOURNAL)) == before_retry
        closed = bring(fx, PROJECT, "--close-unresolved", item["attempt_id"])
        assert closed.returncode == 1 and line(receipt(closed), source)["move_status"] == "unresolved"
        assert snapshot(fx.root, skip=(LOCKS, JOURNAL)) == before_retry
    elif outcome == "current":
        assert_filed(fx.root, target, sha_bytes(edited), kind="named", data=data, source=source)
        assert not (fx.root / source).exists()
    elif outcome == "old-kept":
        current = (fx.root / source).read_bytes()
        assert current in (edited, NEW_BYTES) and not (fx.root / companion_of(source)).exists()
        uid = assert_filed(fx.root, target, sha_bytes(AGENDA))
        assert [item for item in data["lines"] if item["source"] == source and item.get("uid") == uid], data["lines"]
        assert [item for item in data["lines"] if item["source"] == source and item["verdict"] == "refused"], (
            "the file now at the source path was not reported as itself", data["lines"])
    elif outcome == "two-names":
        assert line(data, source)["verdict"] == "refused" and not (fx.root / target).exists(), data["lines"]
        (fx.root / renamed).unlink()
        data = receipt(bring(fx, *args))
        assert_filed(fx.root, target, sha_bytes(AGENDA), kind="named", data=data, source=source)
    elif outcome == "filed-replaced":
        item = line(data, source)
        assert result.returncode == 1 and item["verdict"] == "moved, not filed", item
        assert not item.get("uid") and item["operation_status"] == "waiting", item
        assert "changed at its destination" in item["reason"] and "project activation" in item["reason"], item
        assert open_journal_lines(fx.root) and (fx.root / target).read_bytes() == edited
        fx.activate("W1")
        continued = bring(fx, *args)
        data = receipt(continued)
        uid = assert_filed(fx.root, target, sha_bytes(edited), kind="named", data=data, source=source)
        assert continued.returncode == 0 and uid == prior_uid, data
        assert not open_journal_lines(fx.root) and not (fx.root / source).exists()
        before = snapshot(fx.root, skip=(LOCKS,))
        repeated = bring(fx, *args)
        assert repeated.returncode == 0 and line(receipt(repeated), source) == line(data, source)
        assert (fx.root / target).read_bytes() == edited
        assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    elif outcome == "changed":
        assert line(data, source)["verdict"] == "moved, not filed" and open_journal_lines(fx.root), data["lines"]
        fx.activate("W1")
        data = receipt(bring(fx, *args))
        assert line(data, source)["verdict"] == "moved" and (fx.root / target).read_bytes() == edited
    elif outcome == "placed":
        assert line(data, source)["verdict"] == "moved, not filed" and open_journal_lines(fx.root), data["lines"]
        fx.activate("W1")
        uid = str(front(fx.root / companion_of(renamed))["uid"])
        data = receipt(bring(fx, *args))
        item = line(data, source)
        assert item["verdict"] == "moved, not filed" and not item.get("uid"), item
        assert item["observed_registrations"] == [dict(uid=uid, path=renamed)]
        assert (fx.root / renamed).read_bytes() == AGENDA
    else:
        item = line(data, source)
        assert item["verdict"] == "moved" and item.get("uid"), item
    assert bool(open_journal_lines(fx.root)) == (outcome == "placed"), "journal state must match proven completion"
    assert_unique(fx.root)


# =============================================================================================================== #
# AC12: each part is load-bearing                                                                                 #
# =============================================================================================================== #

@pytest.mark.parametrize("point", ["link-unrecorded", "after-link", "before-unlink"])
def test_ac8_r5_a_source_renamed_beside_itself_does_not_leave_a_governed_second_name(fx, point):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": point})
    renamed = fx.root / "fair-notes/agenda-renamed.md"
    os.rename(fx.root / source, renamed)
    data = receipt(bring(fx, *args))
    target = fx.root / destination(source)
    assert target.read_bytes() == renamed.read_bytes() == AGENDA
    assert os.stat(target).st_nlink == 2
    assert_not_filed(fx.root, destination(source))
    assert line(data, source)["verdict"] == "refused", data
    assert len(open_journal_lines(fx.root)) == 1
    out = fx.activate("R5")
    assert_not_filed(fx.root, destination(source))
    assert "Held " + destination(source) in out
    assert_unique(fx.root)


def test_ac8_r5_a_preexisting_second_name_is_preserved_without_false_renamed_link_advice(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    alias = fx.root / "fair-notes/agenda-also.md"
    os.link(fx.root / source, alias)
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "before-link"})
    assert "linking" in steps_of(fx.root, source)
    data = receipt(bring(fx, *args))
    item = line(data, source)
    assert "renamed or moved" not in item.get("reason", ""), item
    assert "remove" not in item.get("reason", ""), item
    assert item["verdict"] == "refused", item
    assert (fx.root / source).read_bytes() == alias.read_bytes() == AGENDA
    assert os.stat(alias).st_nlink == 2
    assert not (fx.root / destination(source)).exists()
    assert not open_journal_lines(fx.root)
    assert "undone" in steps_of(fx.root, source)
    assert_unique(fx.root)


@pytest.mark.parametrize("route", ["named", "confirmed"])
def test_ac8_r5_same_inode_put_back_is_one_waiting_receipt_not_a_second_move(fx, route):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    if route == "named":
        args = [PROJECT, "--named", source]
    else:
        token = preview_of(bring(fx, PROJECT, "--inferred", source), [source])["token"]
        args = [PROJECT, "--confirm", token, source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    os.rename(fx.root / destination(source), fx.root / source)
    ino = os.stat(fx.root / source).st_ino
    data = receipt(bring(fx, *args))
    items = [i for i in data["lines"] if i["source"] == source]
    assert len(items) == 1, items
    assert "another one" not in str(items[0]), items
    assert items[0]["verdict"] == "moved, not filed", items
    assert items[0].get("current_path") == source and items[0].get("destination") != source, items
    assert (fx.root / source).read_bytes() == AGENDA and os.stat(fx.root / source).st_ino == ino
    assert not (fx.root / destination(source)).exists()
    assert len(open_journal_lines(fx.root)) == 1
    assert len([r for r in journal_lines(fx.root) if "files" in r]) == 1
    assert_unique(fx.root)


def test_ac8_q2_a_recorded_move_with_both_names_recreated_waits_once_without_filing(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    os.link(fx.root / destination(source), fx.root / source)
    before = snapshot(fx.root, skip=(LOCKS,))
    data = receipt(bring(fx, *args))
    items = [i for i in data["lines"] if i["source"] == source]
    assert len(items) == 1, "one completed operation was reported as two requests: " + str(items)
    assert items[0]["verdict"] == "moved, not filed", items
    assert "another one" not in str(items[0]), items
    assert "another name" in items[0]["reason"], items
    assert "again to finish" not in items[0]["reason"], items
    assert_not_filed(fx.root, destination(source))
    assert os.stat(fx.root / source).st_nlink == 2
    assert (fx.root / source).read_bytes() == (fx.root / destination(source)).read_bytes() == AGENDA
    from lib import held_paths
    held = held_paths.held_paths(fx.root / HOME, fx.root, "researcher")
    assert source in held and destination(source) in held, "both known names must stay held"
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    assert len(open_journal_lines(fx.root)) == 1
    assert_unique(fx.root)


def test_ac8_q3_reused_inode_with_other_bytes_is_not_a_returned_source(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    kept = fx.root / "kept-original.md"
    os.rename(fx.root / destination(source), kept)
    different = b"A different invented file written later.\n"
    plant(fx.root, source, different)
    # Ordinary inode reuse cannot be forced portably; only this synthetic journal is rebound.
    rewrite_journal(fx, lambda entry: entry.update(ino=os.stat(fx.root / source).st_ino))
    data = receipt(bring(fx, *args))
    assert "same file was returned" not in str(data), data
    assert any(i["source"] == source and i["verdict"] == "moved" for i in data["lines"]), data
    assert (fx.root / destination(source)).read_bytes() == different
    assert kept.read_bytes() == AGENDA
    assert_unique(fx.root)


def test_ac9_q4_returned_receipt_names_a_supported_placement_recovery(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    os.rename(fx.root / destination(source), fx.root / source)
    data = receipt(bring(fx, *args))
    item = line(data, source)
    assert "move this file back to " + destination(source) in item["reason"], item
    assert "then run:" in item["reason"], item
    assert all(source + " -> " + source not in sentence for sentence in data["relay"]), data
    assert any("Returned to source:" in sentence for sentence in data["relay"]), data
    os.rename(fx.root / source, fx.root / destination(source))
    data = receipt(bring(fx, *args))
    assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac9_q5_missing_companion_is_not_credited_as_current_filing(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    uid = line(receipt(bring(fx, *args)), source)["uid"]
    companion = fx.root / companion_of(destination(source))
    saved = fx.root / "saved-companion.md"
    os.rename(companion, saved)
    before = snapshot(fx.root, skip=(LOCKS,))
    data = receipt(bring(fx, *args))
    item = line(data, source)
    assert not item.get("uid") and item.get("previous_uid") == uid, item
    assert item.get("filing_status") == "unresolved" and item["destination"] == destination(source), item
    assert any("filing unresolved" in sentence for sentence in data["relay"]), data
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    os.rename(saved, companion)
    restored = line(receipt(bring(fx, *args)), source)
    assert restored["uid"] == uid and not restored.get("filing_status"), restored
    assert (fx.root / destination(source)).read_bytes() == AGENDA
    assert_unique(fx.root)


def test_ac8_r5_a_failed_link_is_cancelled_before_retry_sees_a_persons_other_name(fx):
    loose_files(fx)
    first, second = TWO_NAMED
    refuse_membership_edges(fx.root)
    prelude = """import os, errno
_link = os.link
def fail_second(source, target, *args, **kwargs):
    if os.fspath(source).endswith('budget.csv'):
        raise OSError(errno.EPERM, 'ordinary fixture link failure')
    return _link(source, target, *args, **kwargs)
os.link = fail_second
"""
    bring(fx, *TWO_NAMED_ARGS, prelude=prelude)
    assert len(open_journal_lines(fx.root)) == 1
    assert "undone" in steps_of(fx.root, second), "the failed link left a live intent"
    alias = fx.root / "fair-notes/budget-also.csv"
    os.link(fx.root / second, alias)
    allow_membership_edges(fx.root)
    data = receipt(bring(fx, PROJECT, "--named", second))
    item = line(data, second)
    assert item["verdict"] == "refused" and "renamed" not in item.get("reason", ""), item
    assert "remove" not in item.get("reason", ""), item
    assert (fx.root / second).read_bytes() == alias.read_bytes() == BUDGET
    assert not (fx.root / destination(second)).exists()
    assert_filed(fx.root, destination(first), sha_bytes(AGENDA), kind="named", data=data, source=first)
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


@pytest.mark.parametrize("replacement", [False, True], ids=["absent", "unrelated-replacement"])
def test_ac9_r5_a_historical_uid_never_places_a_file_at_a_missing_destination(fx, replacement):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    uid = line(receipt(bring(fx, *args)), source)["uid"]
    kept = fx.root / "kept-materials"
    kept.mkdir()
    os.rename(fx.root / destination(source), kept / "agenda.md")
    os.rename(fx.root / companion_of(destination(source)), kept / "agenda-companion.md")
    other = b"Unrelated invented notes, placed at the vacated name.\n"
    if replacement:
        plant(fx.root, destination(source), other)
    before = snapshot(fx.root, skip=(LOCKS,))
    data = receipt(bring(fx, *args))
    item = line(data, source)
    assert not item.get("destination"), item
    assert item.get("previous_uid") == uid and "unresolved" in str(item), item
    assert any("unresolved" in sentence for sentence in data["relay"]), data
    assert (kept / "agenda.md").read_bytes() == AGENDA
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    if replacement:
        assert (fx.root / destination(source)).read_bytes() == other
        assert not (fx.root / companion_of(destination(source))).exists()


def test_ac9_r7_a_filed_but_blocked_operation_keeps_its_uid_reason_and_nonzero_exit(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "filed-unrecorded"})
    uid = str(front(fx.root / companion_of(destination(source)))["uid"])
    os.link(fx.root / destination(source), fx.root / source)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, *args)
    data = receipt(result)
    item = line(data, source)
    assert item["verdict"] == "moved" and item["uid"] == uid, item
    assert item["operation_status"] == "waiting" and result.returncode == 1, item
    assert item["reason"].count("another name") == 1 and "nothing is filed" not in item["reason"], item
    assert "extra source name " + source in item["reason"] and "then run:" in item["reason"], item
    assert "keeping the project file at " + destination(source) + " intact" in item["reason"], item
    assert any("operation waiting" in sentence for sentence in data["relay"]), data
    assert len(open_journal_lines(fx.root)) == 1
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    assert_unique(fx.root)
    os.unlink(fx.root / source)  # follow only the proven redundant-name step; the project file remains
    continued = bring(fx, *args)
    assert continued.returncode == 0 and line(receipt(continued), source)["uid"] == uid
    assert (fx.root / destination(source)).read_bytes() == AGENDA and not open_journal_lines(fx.root)


def test_ac9_r7_returned_receipt_is_identical_when_another_file_stops_the_batch(fx):
    loose_files(fx)
    first, second = TWO_NAMED
    bring(fx, *TWO_NAMED_ARGS, env={"TROPO_BRING_FAULT": "filed-unrecorded"})
    os.rename(fx.root / destination(first), fx.root / first)
    os.link(fx.root / destination(second), fx.root / "budget-backup.csv")
    result = bring(fx, *TWO_NAMED_ARGS)
    data = receipt(result)
    item = line(data, first)
    assert item["location_status"] == "returned" and item["current_path"] == first, item
    assert item.get("destination") != first and result.returncode == 1, item
    assert not any(first + " -> " + first in sentence for sentence in data["relay"]), data
    assert item["reason"].count("then run:") == 1, item
    assert "run the same command again" not in item["reason"], item
    printed = bring(fx, *TWO_NAMED_ARGS, json_out=False)
    actual_line = next(text for text in text_lines(printed.stdout) if text.startswith("moved, not filed: " + first))
    assert first + " -> " + first not in actual_line, actual_line
    assert " -> " not in actual_line, actual_line
    assert (fx.root / first).read_bytes() == AGENDA
    assert (fx.root / destination(second)).read_bytes() == BUDGET


def test_ac9_r7_occupied_return_destination_has_a_preserving_recovery(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    os.rename(fx.root / destination(source), fx.root / source)
    other = b"An unrelated file occupying the reserved place.\n"
    plant(fx.root, destination(source), other)
    item = line(receipt(bring(fx, *args)), source)
    assert "Preserve the file occupying" in item["reason"] and "then run:" in item["reason"], item
    assert "remove" not in item["reason"], item
    kept = fx.root / "kept-occupant.txt"
    os.rename(fx.root / destination(source), kept)
    os.rename(fx.root / source, fx.root / destination(source))
    result = bring(fx, *args)
    assert result.returncode == 0
    assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=receipt(result), source=source)
    assert kept.read_bytes() == other and not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac9_r7_unverified_current_filing_is_non_success_without_reopening_history(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    uid = line(receipt(bring(fx, *args)), source)["uid"]
    companion = fx.root / companion_of(destination(source))
    saved = fx.root / "saved-filing-companion.md"
    os.rename(companion, saved)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, *args)
    item = line(receipt(result), source)
    assert result.returncode == 1 and item["filing_status"] == "unresolved", item
    assert item["previous_uid"] == uid and not item.get("uid"), item
    assert item["operation_status"] == "complete" and not open_journal_lines(fx.root)
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    os.rename(saved, companion)
    assert bring(fx, *args).returncode == 0
    assert_unique(fx.root)


def test_ac9_r7_verified_filing_survives_an_intake_exception_as_an_open_operation(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    prelude = """from lib import project_inbox
_file = project_inbox.file_project
def file_then_stop(*args, **kwargs):
    _file(*args, **kwargs)
    raise RuntimeError('invented failure after verified filing')
project_inbox.file_project = file_then_stop
"""
    result = bring(fx, *args, prelude=prelude)
    data = receipt(result)
    item = line(data, source)
    assert result.returncode == 1 and item["operation_status"] == "waiting", item
    uid = assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert item["reason"].count("invented failure after verified filing") == 1, item
    assert len(open_journal_lines(fx.root)) == 1
    again = bring(fx, *args)
    assert again.returncode == 0 and line(receipt(again), source)["uid"] == uid
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac9_r7_historical_uid_cannot_close_an_open_line_with_unverified_filing(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    prelude = """import os
from lib import pair_move
_append = pair_move.append
def stop_before_close(path, value):
    if os.fspath(path).endswith('bring-journal.jsonl') and value.get('done'):
        raise OSError('invented interruption before closing')
    return _append(path, value)
pair_move.append = stop_before_close
"""
    bring(fx, *args, prelude=prelude)
    assert "filed" in steps_of(fx.root, source) and len(open_journal_lines(fx.root)) == 1
    companion = fx.root / companion_of(destination(source))
    uid = str(front(companion)["uid"])
    saved = fx.root / "saved-open-operation-companion.md"
    os.rename(companion, saved)
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, *args)
    item = line(receipt(result), source)
    assert result.returncode == 1 and item["previous_uid"] == uid and not item.get("uid"), item
    assert item["filing_status"] == "unresolved" and item["operation_status"] == "waiting", item
    assert len(open_journal_lines(fx.root)) == 1
    assert set(changes(before, snapshot(fx.root, skip=(LOCKS,)))) <= {JOURNAL}
    assert "released" in steps_of(fx.root, source), "the existing intake continuation remained held"
    os.rename(saved, companion)
    again = bring(fx, *args)
    assert again.returncode == 0 and line(receipt(again), source)["uid"] == uid
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac8_b2b_stale_linking_is_cancelled_before_a_fresh_attempt(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "before-link"})
    assert not (fx.root / destination(source)).exists()
    data = receipt(bring(fx, *args))
    steps = steps_of(fx.root, source)
    announcements = [i for i, step in enumerate(steps) if step == "linking"]
    assert len(announcements) == 2 and "undone" in steps[announcements[0] + 1:announcements[1]], steps
    assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


@pytest.mark.parametrize("row", [
    "move", "unlink", "undo", "left", "file", "filed", "changed", "gone",
    "returned", "returned-occupied", "stuck", "stuck-moved", "stuck-filed",
    "historical-known", "historical-unknown", "closed-known", "closed-unknown", "completed-stuck-filed",
])
def test_ac9_r7_every_table_state_has_one_outcome_in_finish_report_and_stopped_callers(monkeypatch, tmp_path, row):
    """Same observed state, same receipt. Real CLI tests cover the actions; here their recorded results are bounded
    stubs, so this table can independently assert outcome, closing and exit without another filesystem reader."""
    from types import SimpleNamespace
    from lib import project_bring as b
    source, target, uid = "loose/item.txt", "projects/demo/01-inbox/item.txt", "aaaa00000999"
    entry = dict(source=source, destination=target, size=0, sha256="0" * 64)
    batch = b.Batch(dict(id="receipt-table", project=PROJECT, kind="named", steps=2, files=[entry]))
    state = b.FileState(source, target, "named", step=row, detail="fixture refusal", command="python3 bring-fixture")
    expected = ("refused", False, 1)
    if row in ("move", "unlink"):
        state = state.evolve(detail=None)
        post = state.evolve(step="filed", detail=uid, moved=True, uid=uid, filing="verified",
                            place=target, location="destination")
        expected = ("moved", False, 0)
    elif row == "undo":
        post = state.evolve(step="left", operation_open=False)
    else:
        post = state
    if row in ("file", "filed", "followed", "changed", "gone", "returned", "returned-occupied"):
        state = state.evolve(moved=True, place=target, location="destination")
        if row in ("filed", "followed"):
            place = target if row == "filed" else "projects/demo/current.txt"
            state = state.evolve(uid=uid, filing="verified", place=place,
                                 detail=uid if row == "filed" else (uid, place),
                                 previous_uid=uid if row == "filed" else None)
            expected = ("moved", False, 0)
        else:
            expected = ("moved, not filed", True, 1)
            if row == "gone":
                state = state.evolve(place=None, location="unresolved")
            elif row.startswith("returned"):
                state = state.evolve(step="returned", place=source, location="returned",
                                     target_occupied=row.endswith("occupied"))
        post = state
    if row.startswith("stuck"):
        state = state.evolve(step="stuck", detail="fixture blocker", moved=row != "stuck",
                             place=target if row != "stuck" else None, location="destination")
        expected = ("refused" if row == "stuck" else "moved, not filed", True, 1)
        if row == "stuck-filed":
            state = state.evolve(uid=uid, filing="verified")
            expected = ("moved", True, 1)
        post = state
    if row.startswith(("historical", "closed")):
        closed = row.startswith("closed")
        known = row.endswith("-known")
        state = state.evolve(step="filed", detail=uid, moved=True, previous_uid=uid, filing="unresolved",
                             place=target if known else None, location="destination" if known else "unresolved",
                             operation_open=not closed)
        post = state
        expected = ("moved", not closed, 1)
        if closed:
            batch.closing = {"done": True}
    if row == "completed-stuck-filed":
        state = state.evolve(step="stuck", detail="fixture blocker", moved=True, uid=uid, filing="verified",
                             place=target, location="destination", operation_open=False)
        post, expected = state, ("moved", False, 1)
        batch.closing = {"done": True}
    if state.moved:
        batch.steps.append(dict(source=source, step="moved"))
    if state.previous_uid:
        batch.steps.append(dict(source=source, step="filed", uid=state.previous_uid))
    closes = []
    run = SimpleNamespace(root=tmp_path, slug="fixture", fresh=lambda: None, project_reason=lambda **kw: None,
                          row=lambda *args: state, move=lambda *args: ("moved", None),
                          unlink=lambda *args: ("moved", None), undo=lambda *args: True,
                          close=lambda *args, **kw: closes.append(True), remove_folders=lambda *args: None,
                          log_step=lambda batch, entry, step, **kw: batch.steps.append(dict(source=source, step=step, **kw)))
    monkeypatch.setattr(b, "file_batch", lambda run, batch, entries:
                        ({source: post} if entries else {}, bool(entries and post.filing != "verified")))
    monkeypatch.setattr(b, "board", lambda run: None)
    if state.operation_open:
        normal = b.finish(run, batch, checked=True).lines[0]
    else:
        normal = b.Bring.report(run, batch, entry)
        assert not closes, "reporting history reopened a completed operation"
    stopped = b.as_they_are(run, batch, None, {}, [post])[0]
    assert normal == stopped, (row, normal, stopped)
    if post.moved:
        reported = b.Bring.report(SimpleNamespace(row=lambda *args: post), batch, entry)
        assert reported == stopped, (row, reported, stopped)
    outcome = b.receipt_outcome(normal)
    assert (normal["verdict"], outcome.pending, b.exit_code({"lines": [normal]})) == expected
    assert normal["result_status"] == ("attention" if expected[2] else "complete")
    assert b.relay([normal]) == [outcome.relay] and b.Line(normal).text() == outcome.text
    if row.startswith("returned"):
        assert normal.get("destination") != source and normal["current_path"] == source
    if row == "stuck-filed":
        assert normal["uid"] == uid and "fixture blocker" in outcome.relay and "not filed" not in outcome.relay
    if state.operation_open:
        assert bool(closes) != expected[1], (row, closes, expected)


@pytest.mark.parametrize("filing", ["pending", "unresolved"])
def test_ac9_r7_stop_overlay_keeps_the_state_action_once(filing):
    from lib import project_bring as b
    state = b.FileState("loose/a.txt", "projects/p/a.txt", "named", step="file", moved=True,
                        place="projects/p/a.txt", location="destination", command="run-fixture-command")
    if filing == "unresolved":
        state = state.evolve(step="filed", filing="unresolved", previous_uid="aaaa00000999", intake_route="retained")
    line = b.receipt_outcome(state, stop="fixture operation stop").line
    assert line["reason"].count("fixture operation stop") == 1
    assert ("next activation" if filing == "unresolved" else "run-fixture-command") in line["reason"]
    assert line["operation_status"] == "waiting" and b.exit_code({"lines": [line]}) == 1


@pytest.mark.parametrize("error_name", ["RuntimeError", "TypeError", "Interrupted", "KeyboardInterrupt"])
def test_ac9_r7_observation_does_not_convert_programming_errors_or_interrupts(tmp_path, error_name):
    from types import SimpleNamespace
    from lib import project_bring as b
    errors = dict(RuntimeError=RuntimeError, TypeError=TypeError, Interrupted=b.Interrupted,
                  KeyboardInterrupt=KeyboardInterrupt)
    error = errors[error_name]
    entry = dict(source="loose/a.txt", destination="projects/p/a.txt", size=0, sha256="0" * 64)
    batch = b.Batch(dict(id="error-boundary", project=PROJECT, kind="named", steps=2, files=[entry]))
    batch.steps.append(dict(source=entry["source"], step="moved"))

    def broken_follow(entry):
        raise error("explicit programming failure or interruption")

    run = SimpleNamespace(root=tmp_path, slug="fixture", moved=lambda *args: True, follow=broken_follow)
    caught = None
    try:
        b.Bring.row(run, batch, entry, True, False, None)
    except BaseException as exc:  # test-only capture: even KeyboardInterrupt must escape the product boundary
        caught = exc
    assert type(caught) is error, f"{error_name} was swallowed or changed into an ordinary file state: {caught!r}"
    assert "explicit programming failure or interruption" in str(caught)
    assert list(tmp_path.iterdir()) == []
    assert batch.steps == [dict(source=entry["source"], step="moved")]


def test_ac9_r8_missing_companion_uses_existing_retained_uid_relink_after_activation(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, prelude=FILING_UNCONFIRMED["close-raises"])
    target = destination(source)
    companion = fx.root / companion_of(target)
    uid = str(front(companion)["uid"])
    saved = fx.root / "loose-notes/saved-companion.txt"
    os.rename(companion, saved)
    item = line(receipt(bring(fx, *args)), source)
    assert item["previous_uid"] == uid and "next activation" in item["reason"], item
    assert "released" in steps_of(fx.root, source) and open_journal_lines(fx.root)
    activation = fx.activate("R8repair")
    assert "Pending " + target in activation and "--uid " + uid in activation, activation
    assert not companion.exists(), "activation must not remint a file missing its retained companion"
    repaired = walker_cli(fx, "relink", target, "--executive", "researcher", "--uid", uid)
    assert repaired.returncode == 0, repaired.stdout + repaired.stderr
    continued = bring(fx, *args)
    assert continued.returncode == 0 and line(receipt(continued), source)["uid"] == uid
    assert (fx.root / target).read_bytes() == AGENDA and records_naming(fx.root, target) == [uid]
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


def test_ac9_r8_missing_retained_identity_evidence_does_not_release_or_promise_activation(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, prelude=FILING_UNCONFIRMED["close-raises"])
    target = destination(source)
    companion = fx.root / companion_of(target)
    uid = str(front(companion)["uid"])
    saved = fx.root / "loose-notes/saved-unindexed-companion.txt"
    os.rename(companion, saved)
    # The intake's indexed identity view is missing this retained UID; journal history is not a substitute.
    prelude = ("from lib import pair_move\n_original = pair_move.indexed_pairs\n"
               "def missing_identity(studio):\n"
               f"    return [m for m in _original(studio) if str(m.get('uid')) != {uid!r}]\n"
               "pair_move.indexed_pairs = missing_identity\n")
    before = snapshot(fx.root, skip=(LOCKS,))
    result = bring(fx, *args, prelude=prelude)
    item = line(receipt(result), source)
    assert result.returncode == 1 and item["previous_uid"] == uid, item
    assert "retained indexed identity is missing or unavailable" in item["reason"], item
    assert "next activation" not in item["reason"] and "released" not in steps_of(fx.root, source), item
    from lib import held_paths
    assert target in held_paths.held_paths(fx.root / HOME, fx.root, "researcher")
    assert_unchanged(before, snapshot(fx.root, skip=(LOCKS,)))
    os.rename(saved, companion)
    assert bring(fx, *args).returncode == 0
    assert_unique(fx.root)


def test_ac9_r8_lasting_intake_exclusion_hands_off_before_retry_without_reminting(fx):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    other = HOME + "/notes/agenda.md"
    earlier = b"An earlier independently governed agenda.\n"
    governed_in_home(fx, other, earlier)
    old_uid = str(front(fx.root / companion_of(other))["uid"])
    saved = fx.root / "loose-notes/earlier-agenda.txt"
    args = [PROJECT, "--named", source]
    result = bring(fx, *args, prelude=AFTER_LINK.format(target=str(fx.root / destination(source)),
                  hook=f"os.rename({str(fx.root / other)!r}, {str(saved)!r})"))
    item = line(receipt(result), source)
    assert "drifted" in item["reason"] and "unchanged retry cannot resolve" in item["reason"], item
    assert "released" in steps_of(fx.root, source)
    activation = fx.activate("R8excluded")
    assert "Pending " + destination(source) in activation, activation
    assert_not_filed(fx.root, destination(source))
    assert saved.read_bytes() == earlier and (fx.root / destination(source)).read_bytes() == AGENDA
    os.rename(saved, fx.root / other)
    fx.activate("R8resolved")
    continued = bring(fx, *args)
    data = receipt(continued)
    assert continued.returncode == 0
    assert_filed(fx.root, destination(source), sha_bytes(AGENDA), kind="named", data=data, source=source)
    assert str(front(fx.root / companion_of(other))["uid"]) == old_uid
    assert records_naming(fx.root, other) == [old_uid]
    assert not open_journal_lines(fx.root)
    assert_unique(fx.root)


@pytest.mark.parametrize("open_batch", [False, True], ids=["closed", "open"])
def test_ac9_r9_renamed_edited_registered_physical_file_has_current_and_historical_identity(fx, open_batch):
    loose_files(fx)
    source, other = "fair-notes/agenda.md", "fair-notes/budget.csv"
    args = [PROJECT, "--named", source]
    if open_batch:
        args = [PROJECT, "--named", other, "--named", source]
        bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
        (fx.root / destination(other)).write_bytes(BUDGET + b"edited before filing\n")
    prior = line(receipt(bring(fx, *args)), source)["uid"]
    kept = destination(source) + (".kept" if open_batch else ".kept.md")
    original_inode = os.stat(fx.root / destination(source)).st_ino
    os.rename(fx.root / destination(source), fx.root / kept)
    edited = AGENDA + b"edited after the rename\n"
    (fx.root / kept).write_bytes(edited)
    bring(fx, *args)
    fx.activate("R9identity")
    current = str(front(fx.root / companion_of(kept))["uid"])
    assert current != prior, "fixture must exercise the independently registered changed identity"
    result = bring(fx, *args)
    item = line(receipt(result), source)
    assert result.returncode == 1 and not item.get("uid") and item.get("previous_uid") == prior, item
    assert item.get("observed_registrations") == [dict(uid=current, path=kept)], item
    assert item["continuity_status"] == "not established" and "next activation" not in item.get("reason", ""), item
    assert (fx.root / kept).read_bytes() == edited and os.stat(fx.root / kept).st_ino == original_inode
    assert records_naming(fx.root, kept) == [current] and bool(open_journal_lines(fx.root)) == open_batch
    assert_unique(fx.root)


@pytest.mark.parametrize("activate", [False, True], ids=["without-activation", "after-activation"])
def test_ac9_r9_unrelated_replacement_cannot_borrow_the_recorded_identity(fx, activate):
    loose_files(fx)
    source, other = "fair-notes/agenda.md", "fair-notes/budget.csv"
    args = [PROJECT, "--named", other, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
    (fx.root / destination(other)).write_bytes(BUDGET + b"edited before filing\n")
    prior = line(receipt(bring(fx, *args)), source)["uid"]
    target = destination(source)
    kept = target + ".kept"
    original_inode = os.stat(fx.root / target).st_ino
    os.rename(fx.root / target, fx.root / kept)
    if activate:
        bring(fx, *args)
    stranger = b"An unrelated file saved at the old name.\n"
    plant(fx.root, target, stranger)
    if activate:
        fx.activate("R9replacement")
    item = line(receipt(bring(fx, *args)), source)
    assert not (item.get("uid") == prior and item.get("destination") == target), item
    registered = fx.root / companion_of(kept)
    if registered.exists():
        actual = str(front(registered)["uid"])
        assert not item.get("uid") and item["observed_registrations"] == [dict(uid=actual, path=kept)], item
    else:
        assert not item.get("uid") and item["previous_uid"] == prior, item
        assert "current bytes are unverified" in item["reason"], item
    assert (fx.root / target).read_bytes() == stranger and (fx.root / kept).read_bytes() == AGENDA
    assert os.stat(fx.root / kept).st_ino == original_inode


@pytest.mark.parametrize("opened", [False, True], ids=["closed", "open"])
@pytest.mark.parametrize("case", ["stable", "saved", "new-uid", "elsewhere", "competing", "missing"])
def test_ac9_r11_approved_registration_table_projects_history_separately(opened, case):
    """A223 evt100: current registration at the reserved path, never an elsewhere attribution."""
    from lib import project_bring as b
    state = b.FileState("loose/a.txt", "projects/p/a.txt", "named", step="filed", moved=True,
                        previous_uid="U", operation_open=opened, command="fixture-bring")
    if case in ("stable", "saved", "new-uid", "competing"):
        state = state.evolve(uid="V" if case == "new-uid" else "U", filing="verified",
                             place=state.destination, location="destination",
                             continuity="established" if case == "stable" else "not established",
                             physical_changed=case != "stable")
    else:
        state = state.evolve(filing="unresolved", identity_issue="no registration at the journaled destination")
    if case in ("elsewhere", "competing"):
        state = state.evolve(observed_registrations=(("W", "projects/p/other.txt", True),))
    out = b.receipt_outcome(state)
    attention = case in ("elsewhere", "competing", "missing")
    assert out.code == int(attention) and out.pending == (opened and case in ("elsewhere", "missing"))
    assert out.line["previous_uid"] == "U" and out.line["move_status"] == "historical"
    assert out.line["continuity_status"] == ("established" if case == "stable" else "not established")
    assert out.line.get("identity_status") == ("changed" if case == "new-uid" else None)
    assert out.line.get("uid") != "W" and out.line.get("destination") != "projects/p/other.txt"
    if case in ("elsewhere", "competing"):
        assert out.line["observed_registrations"] == [dict(uid="W", path="projects/p/other.txt")]
        assert "not attributed" in out.relay and "not attributed" in out.text
    if case == "saved":
        assert out.line["current_registration"] == dict(uid="U", path=state.destination)
        assert "differs" not in out.line["reason"]


@pytest.mark.parametrize("copy", [False, True], ids=["equal-resave", "equal-copy"])
def test_ac9_r11_equal_bytes_worlds_have_same_registration_without_continuity(fx, copy):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    first = bring(fx, *args)
    uid = line(receipt(first), source)["uid"]
    target = fx.root / destination(source)
    if copy:
        os.rename(target, target.with_name("agenda-kept.md"))
        target.write_bytes(AGENDA)
    else:
        saved = target.with_name("agenda-save.md")
        saved.write_bytes(AGENDA)
        os.replace(saved, target)
    result = bring(fx, *args)
    item = line(receipt(result), source)
    assert result.returncode == 0 and item["uid"] == uid
    assert item["current_registration"] == dict(uid=uid, path=destination(source))
    assert item["continuity_status"] == "not established" and "identity_status" not in item
    assert not open_journal_lines(fx.root) and target.read_bytes() == AGENDA
    fx.activate("R11equal")
    after = bring(fx, *args)
    observed = line(receipt(after), source)
    assert observed["uid"] == uid and observed["destination"] == destination(source)
    assert after.returncode == int(copy) and not open_journal_lines(fx.root)
    if copy:
        assert observed["observed_registrations"] and "not attributed" in observed["reason"]
    assert target.read_bytes() == AGENDA


@pytest.mark.parametrize("confirmed", [False, True], ids=["named", "confirmed"])
def test_ac9_r11_partial_filing_saved_second_activation_finishes_current_registration(fx, confirmed):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    if confirmed:
        token = receipt(bring(fx, PROJECT, "--inferred", source))["token"]
        args = [PROJECT, "--confirm", token, source]
    refuse_membership_edges(fx.root)
    first = bring(fx, *args)
    allow_membership_edges(fx.root)
    assert first.returncode == 1 and line(receipt(first), source)["verdict"] == "moved, not filed"
    target = fx.root / destination(source)
    uid = str(front(fx.root / companion_of(destination(source)))["uid"])
    saved = AGENDA + b"An invented line saved afterwards.\n"
    temporary = target.with_name("agenda-save.md")
    temporary.write_bytes(saved)
    os.replace(temporary, target)
    waiting = line(receipt(bring(fx, *args)), source)
    assert "one more project activation" in waiting["reason"] and not waiting.get("uid")
    fx.activate("R11first")
    assert bring(fx, *args).returncode == 1 and open_journal_lines(fx.root)
    fx.activate("R11second")
    result = bring(fx, *args)
    item = line(receipt(result), source)
    assert result.returncode == 0 and item["uid"] == uid and not open_journal_lines(fx.root)
    assert item["current_registration"] == dict(uid=uid, path=destination(source))
    assert item["continuity_status"] == "not established"
    assert target.read_bytes() == saved and (fx.root / "fair-notes/budget.csv").read_bytes() == BUDGET
    again = bring(fx, *args)
    assert again.returncode == 0 and line(receipt(again), source)["current_registration"] == item["current_registration"]
    assert_unique(fx.root)


@pytest.mark.parametrize("opened", [False, True], ids=["closed", "open"])
def test_ac9_r11_same_inode_changed_bytes_require_current_registration(fx, opened):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    first = bring(fx, *args, **({"prelude": FILING_UNCONFIRMED["close-raises"]} if opened else {}))
    uid = line(receipt(first), source)["uid"]
    target = fx.root / destination(source)
    before_inode = target.stat().st_ino
    edited = AGENDA + b"Edited in place in the synthetic fixture.\n"
    target.write_bytes(edited)
    assert target.stat().st_ino == before_inode
    result = bring(fx, *args)
    item = line(receipt(result), source)
    assert result.returncode == 1 and not item.get("uid") and item["previous_uid"] == uid
    assert item["continuity_status"] == "not established"
    assert "project activation" in item["reason"] and bool(open_journal_lines(fx.root)) == opened
    fx.activate("R11edited")
    final = bring(fx, *args)
    current = line(receipt(final), source)
    assert final.returncode == 0 and current["current_registration"] == dict(uid=uid, path=destination(source))
    assert current["continuity_status"] == "not established" and not open_journal_lines(fx.root)
    assert target.read_bytes() == edited


@pytest.mark.parametrize("content", ["current", "stale", "absent"])
def test_ac9_r11_stable_document_id_requires_current_byte_digest(tmp_path, monkeypatch, content):
    from types import SimpleNamespace
    from lib import project_bring as b
    raw = b"ordinary synthetic current document bytes"
    path = tmp_path / "doc.txt"
    path.write_bytes(raw)
    (tmp_path / "vault").mkdir()
    with sqlite3.connect(tmp_path / "vault/00-index.sqlite") as db:
        db.execute("CREATE TABLE edges (src_uid TEXT, dst_uid TEXT, rel TEXT)")
        db.execute("INSERT INTO edges VALUES ('U', 'P', 'member_of')")
    meta = dict(uid="U", type="external-artifact", original_path="doc.txt", member_of=["P"],
                source_hash="stable-document-id", hash_function="stable-id", source_filename="doc.txt")
    if content != "absent":
        meta["content_sha256"] = sha_bytes(raw if content == "current" else b"older bytes")
    monkeypatch.setattr(b, "front", lambda _: dict(meta))
    monkeypatch.setattr(governed_path, "resolve_governed_path", lambda *a, **k: tmp_path / "record.md")
    monkeypatch.setattr(index_surfaces, "read_jsonl_strict", lambda _: [dict(meta)])
    run = SimpleNamespace(root=tmp_path, home=tmp_path, project="P",
                          walker=SimpleNamespace(compute_hash=lambda *a, **k: ("stable-document-id", "stable-id")))
    observed = {}
    assert b.filed(run, "doc.txt", evidence=observed) == ("U" if content == "current" else None)
    if content != "current":
        assert "content digest" in observed["issue"]


def test_ac9_r11_filing_result_preserves_competing_registration_attention(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from lib import project_bring as b
    entry = dict(source="loose/a.txt", destination="projects/p/a.txt", sha256="0" * 64)
    batch = b.Batch(dict(id="r11", project="P", kind="named", steps=2, files=[entry]))
    batch.steps.append(dict(source=entry["source"], step="moved"))
    observed = b.FileState(entry["source"], entry["destination"], "named", step="file", moved=True,
                           place=entry["destination"], location="destination",
                           observed_registrations=(("V", "projects/p/other.txt", True),))
    action = observed.evolve(step="filed", uid="U", filing="verified", observed_registrations=())
    monkeypatch.setattr(b, "file_batch", lambda *a: ({entry["source"]: action}, False))
    closed = []
    run = SimpleNamespace(root=tmp_path, row=lambda *a: observed, close=lambda *a, **k: closed.append(a),
                          remove_folders=lambda *a: None)
    result = b.walk(run, batch, True, {})
    item = result.lines[0]
    assert closed and item["operation_status"] == "complete" and item["result_status"] == "attention"
    assert item["uid"] == "U" and item["observed_registrations"] == [dict(uid="V", path="projects/p/other.txt")]


@pytest.mark.parametrize("confirmed", [False, True], ids=["named", "confirmed"])
@pytest.mark.parametrize("sibling", [False, True], ids=["single", "whole-attempt"])
def test_ac9_r12_unknown_move_stops_then_explicit_close_preserves_every_file(fx, confirmed, sibling):
    """486608df96: uncertainty is visible first; user-directed closure records no invented success."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    paths = [source, "fair-notes/budget.csv"] if sibling else [source]
    args = [PROJECT, *[part for path in paths for part in ("--named", path)]]
    if confirmed:
        token = receipt(bring(fx, PROJECT, *[part for path in paths for part in ("--inferred", path)]))["token"]
        args = [PROJECT, "--confirm", token, *paths]
    # Only linking is recorded; neither linked nor unlinking can prove the outcome after both reserved names go.
    bring(fx, *args, env={"TROPO_BRING_FAULT": "link-unrecorded"})
    (fx.root / source).unlink()  # the remaining project name still holds every original byte
    target = fx.root / destination(source)
    kept = target.with_name("agenda-kept.md")
    os.rename(target, kept)
    attempt = open_journal_lines(fx.root)[0]["id"]
    before = snapshot(fx.root, skip=(LOCKS,))
    stopped = bring(fx, *args)
    item = line(receipt(stopped), source)
    assert stopped.returncode == 1 and item.get("move_status") == "unresolved" and not item.get("uid")
    assert item["verdict"] == "refused" and item["attempt_id"] == attempt
    assert item["operation_status"] == "waiting" and "explicit direction" in item["reason"]
    assert "--close-unresolved " + attempt in item["reason"] and "Move unresolved:" in receipt(stopped)["relay"][0]
    assert snapshot(fx.root, skip=(LOCKS,)) == before and len(open_journal_lines(fx.root)) == 1
    before_close = snapshot(fx.root, skip=(LOCKS, JOURNAL))
    closed = bring(fx, PROJECT, "--close-unresolved", attempt)
    item = line(receipt(closed), source)
    assert closed.returncode == 1 and item["move_status"] == "unresolved" and not item.get("uid")
    assert item["operation_status"] == "complete" and item["result_status"] == "attention"
    assert "closed as unresolved" in item["reason"] and not open_journal_lines(fx.root)
    if sibling:
        other = line(receipt(closed), paths[1])
        assert other["verdict"] == "left in place" and not other.get("uid") and "destination" not in other
        assert (fx.root / paths[1]).read_bytes() == BUDGET and not (fx.root / destination(paths[1])).exists()
    assert snapshot(fx.root, skip=(LOCKS, JOURNAL)) == before_close
    closing = journal_lines(fx.root)[-1]
    assert closing["unresolved"] and closing["user_directed"] and closing["done"]
    after = snapshot(fx.root, skip=(LOCKS,))
    repeated = bring(fx, PROJECT, "--close-unresolved", attempt)
    assert repeated.returncode == 1 and receipt(repeated) == receipt(closed)
    assert snapshot(fx.root, skip=(LOCKS,)) == after and kept.read_bytes() == AGENDA


@pytest.mark.parametrize("filed", [False, True], ids=["unfiled", "verified"])
def test_ac9_r12_explicit_close_rejects_recoverable_move_and_normal_retry_finishes(fx, filed):
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, **({"prelude": FILING_UNCONFIRMED["close-raises"]} if filed else
                       {"env": {"TROPO_BRING_FAULT": "after-move"}}))
    attempt = open_journal_lines(fx.root)[0]["id"]
    before = snapshot(fx.root, skip=(LOCKS,))
    declined = bring(fx, PROJECT, "--close-unresolved", attempt)
    assert declined.returncode != 0 and "no unknowable interrupted move" in declined.stdout + declined.stderr
    assert snapshot(fx.root, skip=(LOCKS,)) == before and open_journal_lines(fx.root)
    final = bring(fx, *args)
    assert final.returncode == 0 and line(receipt(final), source)["uid"] and not open_journal_lines(fx.root)
    assert (fx.root / destination(source)).read_bytes() == AGENDA


def test_ac9_r13_elsewhere_observation_uses_existing_actor_visibility(fx):
    """A223 B2: the same benign registration is displayed when permitted and omitted when withheld."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    prior = line(receipt(bring(fx, *args)), source)["uid"]
    kept = destination(source) + ".kept.md"
    os.rename(fx.root / destination(source), fx.root / kept)
    (fx.root / kept).write_bytes(AGENDA + b"edited synthetic notes\n")
    fx.activate("R13visible")
    observed = str(front(fx.root / companion_of(kept))["uid"])
    assert observed != prior
    permitted = line(receipt(bring(fx, *args)), source)
    assert permitted["observed_registrations"] == [dict(uid=observed, path=kept)]
    restrict = """from lib import pair_move
import os
_visible = pair_move.visible
pair_move.visible = lambda studio, actor, pairs: _visible(studio, actor, pairs) - {os.environ['WITHHELD_UID']}
"""
    before = snapshot(fx.root, skip=(LOCKS,))
    for json_out in (False, True):
        result = bring(fx, *args, json_out=json_out, prelude=restrict, env={"WITHHELD_UID": observed})
        assert observed not in result.stdout and kept not in result.stdout
        assert result.returncode == 1
    assert snapshot(fx.root, skip=(LOCKS,)) == before


@pytest.mark.parametrize("mixed", [False, True], ids=["single", "mixed"])
def test_ac9_r14_proven_edited_link_never_closes_with_a_loose_governed_alias(fx, mixed):
    """Exact C1 setup from063cdd6e14; continuation accepts the existing recovery finishing before close is needed."""
    loose_files(fx)
    first, second = "fair-notes/agenda.md", "fair-notes/budget.csv"
    args = [PROJECT, "--named", first, "--named", second] if mixed else [PROJECT, "--named", first]
    if mixed:
        bring(fx, *args, env={"TROPO_BRING_FAULT": "after-move"})
        moved = [p for p in (first, second) if "moved" in steps_of(fx.root, p)]
        assert len(moved) == 1
        first, second = moved[0], second if moved[0] == first else first
    else:
        second = first
    bring(fx, *args, env={"TROPO_BRING_FAULT": "link-unrecorded"})
    source, target = fx.root / second, fx.root / destination(second)
    edited = source.read_bytes() + b"edited in place\n"
    source.write_bytes(edited)
    assert os.path.samestat(source.stat(), target.stat())
    result = bring(fx, *args)
    item = line(receipt(result), second)
    assert item.get("move_status") != "unresolved" and "--close-unresolved" not in item.get("reason", "")
    assert not open_journal_lines(fx.root)
    if source.exists():
        assert source.read_bytes() == edited and not target.exists()
    else:
        assert target.read_bytes() == edited and target.stat().st_nlink == 1
    fx.activate("R14alias")
    assert not (source.exists() and target.exists() and os.path.samestat(source.stat(), target.stat()))
    assert len(records_naming(fx.root, second, destination(second))) <= 1
    if mixed:
        assert (fx.root / destination(first)).read_bytes() == AGENDA
    assert_unique(fx.root)


@pytest.mark.parametrize("point", ["after-link", "before-unlink"])
@pytest.mark.parametrize("destination_state", ["missing", "stranger"])
def test_ac9_e1_inferred_move_requires_its_journaled_destination(fx, point, destination_state):
    """E1: source disappearance/displacement alone never licenses a completed-move claim or traps the attempt."""
    loose_files(fx)
    source = "fair-notes/agenda.md"
    args = [PROJECT, "--named", source]
    bring(fx, *args, env={"TROPO_BRING_FAULT": point})
    src, target = fx.root / source, fx.root / destination(source)
    kept = fx.root / "fair-notes/agenda-original.md"
    if point == "after-link":
        os.rename(src, kept)
        target.unlink()  # every original byte remains at kept
    else:
        replacement = src.with_name("saved.tmp")
        replacement.write_bytes(AGENDA + b"new saved version\n")
        os.replace(replacement, src)
        os.rename(target, kept)
    if destination_state == "stranger":
        target.write_bytes(b"An unrelated synthetic destination file.\n")
    before = snapshot(fx.root, skip=(LOCKS, JOURNAL))
    result = bring(fx, *args)
    item = line(receipt(result), source)
    assert result.returncode == 1 and item.get("move_status") == "unresolved" and not item.get("uid"), item
    assert "--close-unresolved" in item["reason"] and open_journal_lines(fx.root)
    assert snapshot(fx.root, skip=(LOCKS, JOURNAL)) == before
    closed = bring(fx, PROJECT, "--close-unresolved", item["attempt_id"])
    assert closed.returncode == 1 and not open_journal_lines(fx.root)
    assert line(receipt(closed), source)["move_status"] == "unresolved"
    assert snapshot(fx.root, skip=(LOCKS, JOURNAL)) == before
    assert kept.read_bytes() == AGENDA and kept.stat().st_nlink == 1
    assert (fx.root / "fair-notes/budget.csv").read_bytes() == BUDGET


# Each slip, as a person might make it, applied to a throwaway copy of the tools: (file, [(exact old text, new text)],
# the -k expression of the test it must turn red). Each old text must occur exactly once.
BRING = "lib/project_bring.py"
SLIPS = {
    "E1-source-absence-alone-proves-completion": (BRING, [
        ('    destination_present = (plain(target) and "ino" in entry and os.lstat(target).st_ino == entry["ino"])\n',
         '    destination_present = True\n')],
        "e1_inferred_move_requires"),
    "D1-recorded-link-with-source-absent-is-ignored": (BRING, [
        ('    if state["linked"]:\n        return destination_present and found is None\n',
         '    if state["linked"]:\n        return False\n')],
        "both_names_standing_on_a_file_filed_since"),
    "R14-owned-link-is-misclassified-as-unknown": (BRING, [
        ('                if (self.own_link(batch, entry, source, target)\n',
         '                if (False\n')],
        "r14_proven_edited_link"),
    "R12-unknown-intent-is-inferred-as-completed-move": (BRING, [
        ('    return (batch.intents and state["intent"] and not done(root, batch, entry)\n',
         '    return (False and state["intent"] and not done(root, batch, entry)\n')],
        "r12_unknown_move_stops"),
    "R12-explicit-close-accepts-a-recoverable-attempt": (BRING, [
        ('        if not any(row.step == "unknown" for row in rows):\n',
         '        if False:\n')],
        "r12_explicit_close_rejects and verified"),
    "R11-inode-bypasses-current-content-verification": (BRING, [
        ('    if not byte_hash or byte_hash != carried_hash or current_hash != byte_hash:\n',
         '    if not same_physical and (not byte_hash or byte_hash != carried_hash or current_hash != byte_hash):\n'),
        ('    if actual != meta["source_hash"] or used != method:\n',
         '    if not same_physical and (actual != meta["source_hash"] or used != method):\n')],
        "r11_same_inode_changed_bytes"),
    "R11-stable-document-id-stands-in-for-byte-digest": (BRING, [
        ('    if not byte_hash or byte_hash != carried_hash or current_hash != byte_hash:\n',
         '    if False:\n')], "r11_stable_document_id"),
    "R11-filing-drops-competing-registration": (BRING, [
        ('                                                             observed_registrations=observed.observed_registrations)\n',
         '                                                             observed_registrations=())\n')],
        "r11_filing_result_preserves"),
    "R11-new-storage-falsely-changes-registered-identity": (BRING, [
        ('            if state.previous_uid and state.previous_uid != state.uid:\n',
         '            if state.physical_changed or (state.previous_uid and state.previous_uid != state.uid):\n')],
        "r11_approved_registration_table"),
    "R11-competing-registration-is-clean-success": (BRING, [
        ('        line["result_status"] = ("attention" if waiting or state.observed_registrations\n',
         '        line["result_status"] = ("attention" if waiting\n')],
        "r11_approved_registration_table"),
    "R11-current-registration-claims-physical-continuity": (BRING, [
        ('            line.update(move_status="historical", continuity_status=state.continuity,\n',
         '            line.update(move_status="historical", continuity_status="established",\n')],
        "r11_approved_registration_table"),
    "R9-follow-requires-stale-bytes-instead-of-current-physical-identity": (BRING, [
        ('                    and physical_entry(self, self.root / origin, entry)\n',
         '                    and holds_journaled(self.root / origin, entry)\n')],
        "r9_renamed_edited_registered"),
    # R9 recursive elsewhere preference was superseded by evt100; R11 digest/competing controls guard attribution.
    "R9-current-identity-erases-the-historical-uid": (BRING, [
        ('        elif state.previous_uid:\n', '        elif False:\n')],
        "r9_renamed_edited_registered"),
    "R8-retained-identity-is-never-handed-to-existing-intake": (BRING, [
        ('                    if not facts.get("uid") and there and self.retained_intake_route(uid):\n',
         '                    if False:\n')],
        "r8_missing_companion_uses_existing"),
    "R8-journal-history-replaces-indexed-identity-evidence": (BRING, [
        ('        return False\n\n    def report(self, batch, entry, then=None):\n',
         '        return True\n\n    def report(self, batch, entry, then=None):\n')],
        "r8_missing_retained_identity_evidence"),
    "R8-intake-continuation-remains-held": (BRING, [
        ('        if observed.intake_route and not line.state(entry["source"])["released"]:\n',
         '        if False:\n')],
        "r8_missing_companion_uses_existing or r8_lasting_intake_exclusion"),
    "R8-lasting-exclusion-is-a-bare-retry": (BRING, [
        ('                                            intake_route="ordinary" if failure is None and not evidence.get("issue") else "",\n',
         '                                            intake_route="",\n')],
        "r8_lasting_intake_exclusion"),
    "R8-the-known-extra-source-name-is-not-reported": (BRING, [
        ('                        facts["extra_source"] = entry["source"]\n',
         '                        facts["extra_source"] = None\n')],
        "r7_a_filed_but_blocked"),
    "R7-SQLite-verification-failure-loses-the-receipt": (BRING, [
        ('        except (OSError, ValueError, sqlite3.Error) as exc:\n            facts["read_failure"] = str(exc)\n',
         '        except (OSError, ValueError) as exc:\n            facts["read_failure"] = str(exc)\n')],
        "(still_prints_every_moved_file or new_named_lists_a_moved_file) and filed-sqlite-raises"),
    "R7-programming-failures-are-swallowed-as-file-state": (BRING, [
        ('        except (OSError, ValueError, sqlite3.Error) as exc:\n            facts["read_failure"] = str(exc)\n',
         '        except Exception as exc:\n            facts["read_failure"] = str(exc)\n')],
        "observation_does_not_convert_programming"),
    "R7-the-same-verification-diagnostic-is-repeated": (BRING, [
        ('            if state.read_failure and state.read_failure in cause and any(state.read_failure in part for part in parts):\n',
         '            if False:\n')],
        "(still_prints_every_moved_file or new_named_lists_a_moved_file) and filed-sqlite-raises"),
    "R7-known-placement-is-lost-when-filing-verification-raises": (BRING, [
        ('                        if there and holds_journaled(target, entry):\n                            facts.update(place=entry["destination"], location="destination")\n',
         '                        if False:\n                            facts.update(place=entry["destination"], location="destination")\n')],
        "new_named_lists_a_moved_file or (still_prints_every_moved_file and filed-raises)"),
    "R7-a-verified-file-hides-a-waiting-operation": (BRING, [
        ('state.step in ("move", "unlink", "undo", "file", "stuck", "returned", "changed", "gone", "unknown")',
         'state.step in ("move", "unlink", "undo", "file", "returned", "changed", "gone", "unknown")')],
        "r7_a_filed_but_blocked or (r7_every_table and stuck)"),
    "R7-unverified-current-filing-exits-success": (BRING, [
        ('                   or state.filing == "unresolved" or (state.moved and state.location == "unresolved")\n',
         '                   or (state.moved and state.location == "unresolved")\n')],
        "r7_unverified_current_filing or r7_historical_uid_cannot_close"),  # identical historical-UID hook merged
    "R7-completed-history-is-reopened-by-receipt": (BRING, [
        ('        pending = state.operation_open and waiting\n', '        pending = waiting\n')],
        "r7_every_table and closed"),
    "R7-returned-location-is-another-destination": (BRING, [
        ('                line.update(current_path=state.source, intended_destination=state.destination,\n',
         '                line.update(destination=state.source, current_path=state.source, intended_destination=state.destination,\n')],
        "r7_returned_receipt"),
    "R7-Q4b-returned-text-invents-a-destination-arrow": (BRING, [
        ('    if destination:\n        text += f" -> {destination}"\n',
         '    if destination or line.get("current_path"):\n        text += " -> " + str(destination or line.get("current_path"))\n')],
        "r7_returned_receipt"),
    "R7-stop-overlays-drop-state-recovery": (BRING, [
        ('                parts.append(cause)\n', '                parts = [cause]\n')],
        "r7_stop_overlay"),
    "R7-intake-error-forgets-verified-filing": (BRING, [
        ('        elif uid:\n            unfiled = True  # filing verifies, but the enclosing action did not finish cleanly\n',
         '        elif False:\n            unfiled = True\n')],
        "r7_verified_filing_survives"),
    "R7-stopped-caller-drops-a-verified-uid": (BRING, [
        ('    return [with_given(receipt_outcome(observed, stop=why).line, given) for observed in rows]\n',
         '    return [with_given(receipt_outcome(observed.evolve(uid=None, filing="unverified"), stop=why).line, given) for observed in rows]\n')],
        "r7_a_filed_but_blocked"),
    "R7-exit-uses-only-the-old-verdict": (BRING, [
        ('    return 1 if any(receipt_outcome(line).code for line in receipt["lines"]) else 0\n',
         '    return 1 if any(line["verdict"] in ("refused", "moved, not filed") for line in receipt["lines"]) else 0\n')],
        "r7_unverified_current_filing"),
    "B2b-a-stale-link-intent-is-not-cancelled-before-retry": (BRING, [
        ('        if batch.state(entry["source"])["intent"] and not os.path.lexists(target):\n',
         '        if False:\n')],
        "b2b_stale_linking"),
    # B1b attribution hook retired after evt100: follow only observes. The B1b file-preservation test remains;
    # R11 competing-registration/current-digest controls protect actual attribution and completion decisions.
    "R6-Q2-the-recreated-source-name-is-not-held": (BRING, [
        ('                     if done(studio, batch, entry) and not holds_journaled(Path(studio) / entry["source"], entry)}\n',
         '                     if done(studio, batch, entry) and not returned(studio, batch, entry)}\n')],
        "q2_a_recorded_move_with_both_names"),
    "R6-Q4-returned-relay-claims-a-second-move": (BRING, [
        ('    elif line.get("location_status") == "returned":\n', '    elif False:\n')],
        "q4_returned_receipt_names"),
    "R6-Q4-no-supported-recovery-direction": (BRING, [
        ('            reason += f", then run: {state.command}"\n            action_supplied = True\n        elif state.step in ("changed", "gone"):\n',
         '            reason += ""\n            action_supplied = True\n        elif state.step in ("changed", "gone"):\n')],
        "q4_returned_receipt_names"),
    "R6-Q5-historical-uid-claims-current-filing": (BRING, [
        ('            line.update(previous_uid=state.previous_uid, filing_status="unresolved")\n',
         '            line.update(uid=state.previous_uid)\n')],
        "q5_missing_companion"),
    "R6-Q2-a-completed-move-reuses-the-in-flight-two-name-allowance": (BRING, [
        ('                                                   and not batch.state(entry["source"])["moved"] else 1)):\n',
         '                                                   else 1)):\n')],
        "q2_a_recorded_move_with_both_names"),
    "R6-Q2-the-same-file-is-counted-as-a-second-request": (BRING, [
        ('            or (holds_journaled(Path(root) / entry["source"], entry)\n',
         '            or (False and holds_journaled(Path(root) / entry["source"], entry)\n')],
        "q2_a_recorded_move_with_both_names"),
    "R6-Q3-a-reused-inode-is-called-returned": (BRING, [
        ('            and digest(source) == entry["sha256"]\n', '')],
        "q3_reused_inode_with_other_bytes"),
    "R5a-an-extra-name-is-filed": (BRING, [
        ('                    and os.lstat(target).st_nlink > (2 if here and plain(source)\n',
         '                    and False and os.lstat(target).st_nlink > (2 if here and plain(source)\n')],
        "r5_a_source_renamed_beside_itself"),
    "R5b-the-persons-original-name-count-is-forgotten": (BRING, [
        ('                entry["nlink"] = os.lstat(run.root / entry["source"]).st_nlink\n',
         '                entry["nlink"] = 1\n')],
        "r5_a_preexisting_second_name"),
    "R5c-a-failed-link-keeps-its-intent": (BRING, [
        ('        except OSError as exc:\n            self.log_step(batch, entry, "undone")\n            tidy(made)\n',
         '        except OSError as exc:\n            tidy(made)\n')],
        "r5_a_failed_link_is_cancelled"),
    "R5d-a-returned-file-loses-its-current-location": (BRING, [
        ('            if returned(self.root, batch, entry):\n                facts.update(moved=True, place=entry["source"], location="returned")\n',
         '            if False:\n                facts.update(moved=True, place=entry["source"], location="returned")\n')],
        "r5_same_inode_put_back"),
    "R5e-a-returned-file-is-treated-as-a-new-request": (BRING, [
        ('            or returned(root, batch, entry)\n', '            or False\n')],
        "r5_same_inode_put_back"),
    "R5f-a-historical-uid-claims-a-missing-location": (BRING, [
        ('                line.update(location_status="unresolved", last_known_destination=state.destination)\n',
         '                line.update(destination=state.destination, location_status="unresolved", last_known_destination=state.destination)\n')],
        "r5_a_historical_uid"),
    "a-inferred-moves-the-files": (BRING, [
        ("    for given in files_named:\n", "    for given in [*files_named, *inferred]:\n"),
        ("    if previewed or inferred:\n        try:\n            preview(run, previewed + list(inferred), receipt)\n",
         "    if previewed:\n        try:\n            preview(run, previewed, receipt)\n")],
        "ac2_inferred_preview_lists_files_and_writes_nothing"),
    "b-token-accepted-without-the-bytes": (BRING, [
        ('sorted([item["source"], item["size"], item["sha256"], item["destination"]]',
         'sorted([item["source"], item["size"], "", item["destination"]]')],
        "ac3_any_mismatch and bytes"),
    "c-outside-file-read": (BRING, [
        ("    for given, relative, path in located:\n        if relative is None:\n",
         "    for given, relative, path in located:\n        if relative is None:\n"
         "            digest(given)  # a slip: read the outside file to describe it\n")],
        "ac7_"),
    "d-filing-left-to-the-next-activation": (BRING, [
        ("            project_inbox.file_project(run.root, run.home, run.actor_uid, run.slug, None, only=only,\n"
         "                                       excluded=excluded, notes=notes, checks=getattr(run, \"checks\", None))\n",
         "            pass  # a slip: the next activation files them\n")],
        "ac1_named_files_move_and_are_filed_at_once"),
    "e-only-the-offender-refused": (BRING, [  # moved in round 3: the fresh named batch is `fresh_named`
        ("    if lines:\n        for item in items:\n            if item[\"destination\"] not in clashes:\n"
         "                lines.append(Line(source=item[\"source\"], verdict=\"refused\", "
         "destination=item[\"destination\"],\n"
         "                                  reason=\"not moved: another path in this named batch was refused\",\n"
         "                                  **({\"given\": item[\"given\"]} if item.get(\"given\") else {})))\n"
         "        return lines + done, []\n",
         "    if lines:\n        items = [item for item in items if item[\"destination\"] not in clashes]\n"
         "        if not items:\n            return lines + done, []\n"
         "        return lines + done + execute(run, \"named\", items, token_of(run.project, items))[0], []\n")],
        "ac6_preflight_refuses_the_whole_batch and kernel"),
    "f-retry-takes-same-bytes-as-moved": (BRING, [  # moved in round 2: the both-names test is `Bring.own_link`
        ('        return same and ("ino" not in entry or b.st_ino == entry["ino"])\n',
         '        return digest(target) == entry["sha256"]  # a slip: the same bytes are proof enough\n')],
        "ac8_a_reserved_destination_taken_by_an_unrelated_copy"),
    "f2-retry-trusts-the-destination-name": (BRING, [  # moved in round 3: table row 7 is read in `Bring.row`
        ('                if there and plain(target) and digest(target) == entry["sha256"]:\n'
         '                    facts.update(place=entry["destination"], location="destination")\n',
         '                if there:\n                    facts.update(place=entry["destination"], location="destination")\n')],
        "ac8_a_destination_rewritten_after_its_move"),
    "g-named-file-asks-for-confirmation": (BRING, [
        ("            batch.append(given)\n", "            previewed.append(given)\n")],
        "ac1_named_files_move_and_are_filed_at_once"),
    "h-plain-rename-overwrites": (BRING, [  # moved in round 2: the move is `Bring.move` and `Bring.unlink`
        ("            os.link(source, target)\n", "            os.replace(source, target)\n"),
        ('            os.unlink(self.root / entry["source"])\n', "            pass\n")],
        "ac8_a_destination_taken_after_preflight_is_never_replaced"),
    "i-named-folder-moves-without-preview": (BRING, [
        ("            previewed.append(given)  # a folder is never moved on its name alone (AC5)\n",
         "            batch.extend(child for child, _ in run.expand(relative, path)[0])\n")],
        "ac5_a_named_folder_is_previewed"),
    "j1-preflight-skips-intake-eligibility": (BRING, [  # in preflight, and in its re-check under the lock
        ("        reason = self.source_reason(relative, path, named)\n"
         "        if reason is None and self.name_ineligible(path.name):\n",
         "        reason = self.source_reason(relative, path, named)\n"
         "        if False and reason is None and self.name_ineligible(path.name):\n"),
        ("            if reason is None and self.name_ineligible(path.name):\n"
         "                reason = \"intake never files this name, so it would be moved and not filed\"\n"
         "            if reason is None and (path.stat()",
         "            if False:\n"
         "                reason = \"intake never files this name, so it would be moved and not filed\"\n"
         "            if reason is None and (path.stat()")],
        "ac6_preflight_refuses_the_whole_batch and temp"),
    "j2-preflight-skips-intake-preconditions": (BRING, [  # in preflight, and (round 2, N3) under the lock
        ("    blocked = run.project_reason(moving=True)\n    for given, relative, path in located:\n",
         "    blocked = None\n    for given, relative, path in located:\n"),
        ("        blocked = run.project_reason(moving=True)  # N3: and intake's own preconditions with it\n",
         "        blocked = None\n")],
        "ac6_pending_move_outside_the_actors_access_refuses"),
    "r1-new-brings-into-a-project-it-only-matched": ("tropo-project.py", [
        ('        if result.get("project") and result.get("home") and result["project"] not in index:\n',
         '        if result.get("project") and result.get("home"):\n')],
        "ac10_new_that_finds_a_match"),
    "r2-new-hides-a-refused-bring": ("tropo-project.py", [
        ('            code = project_bring.exit_code(result["bring"])\n', "            code = 0\n")],
        "ac10_new_with_a_refused_named_path"),
    "k-intake-files-the-whole-home": ("lib/project_inbox.py", [
        ("        if only is None:\n            allowed, move_receipt = pair_move.apply(\n",
         "        if True:\n            allowed, move_receipt = pair_move.apply(\n")],
        "ac1_named_files_move_and_are_filed_at_once"),
    # Repair round 1: each cure removed, its test red by assertion.
    "B1a-the-on-disk-spelling-dropped": (BRING, [
        ("        relative = self.canonical(path.relative_to(self.root).as_posix())\n",
         "        relative = path.relative_to(self.root).as_posix()\n")],
        "ac1_a_file_named_in_another_case"),
    "B1b-reserved-folders-compared-as-exact-text": (BRING, [
        ('        return top.startswith(".") or fold(top) in names\n',
         '        return top.startswith(".") or top in {*self.walker.KERNEL_INGEST_NEVER, *STRUCTURE}\n')],
        "spells_otherwise and reserved"),
    "B1c-git-asked-in-exact-case": (BRING, [  # moved in round 2: the root's tracked names are compared folded
        ("            if fold(name) in {fold(entry) for entry in tracked}:\n",
         "            if name in set(tracked):\n")],
        "spells_otherwise and git"),
    "B1d-manifest-compared-as-exact-text": (BRING, [
        ("                    if fold(name) in {fold(entry) for entry in listed} else None)\n",
         "                    if name in listed else None)\n")],
        "spells_otherwise and manifest"),
    "B2a-a-preview-error-escapes": (BRING, [
        ("        except (OSError, ValueError) as exc:\n"
         "            return Line(source=relative, verdict=\"refused\", reason=f\"it could not be read ({exc}); "
         "nothing moved\"), None\n",
         "        except ZeroDivisionError as exc:\n            raise\n"),
        ("        except (OSError, ValueError) as exc:\n"
         "            lines.append(as_given(given, relative, Line(source=relative or os.fsdecode(given)",
         "        except ZeroDivisionError as exc:\n"
         "            lines.append(as_given(given, relative, Line(source=relative or os.fsdecode(given)"),
        ("        except Exception as exc:  # noqa: BLE001 - once the named batch has moved, its receipt is always "
         "printed (B2)\n",
         "        except ZeroDivisionError as exc:\n")],
        "ac4_a_preview_that_fails"),
    "B2b-new-loses-its-receipt": ("tropo-project.py", [
        ("            except Exception as exc:  # new's receipt is printed whatever the bring did (B2)\n",
         "            except ZeroDivisionError as exc:\n")],
        "ac10_new_named_always and raises"),
    "B3a-a-retry-checks-only-the-bytes": (BRING, [  # moved in round 2: table rows 1 and 2 are in `Bring.row`
        ("                why = None if checked else (blocked or self.recheck(entry, named))\n",
         "                why = None\n")],
        "governed_in_place"),
    "B3b-the-move-trusts-preflight": (BRING, [
        ('        changed = [(entry, blocked or run.recheck(entry, named=kind == "named")) for entry in entries]\n',
         "        changed = [(entry, blocked) for entry in entries]\n")],
        "companion_that_appears"),
    "S1a-unwritable-source-folder-not-checked": (BRING, [
        ("        if not os.access(path.parent, os.W_OK | os.X_OK):  # S1: the move ends by removing its name there\n"
         "            return \"its folder is not writable, so it cannot be moved out of it; nothing moved\"\n", "")],
        "not_writable"),
    "S1b-an-unlink-error-escapes": (BRING, [  # moved in round 2: `Bring.unlink`
        ('            os.unlink(self.root / entry["source"])\n        except OSError as exc:\n',
         '            os.unlink(self.root / entry["source"])\n        except ZeroDivisionError as exc:\n')],
        "real_os_error and unlink"),
    "S1c-a-mkdir-error-escapes": (BRING, [  # moved in round 2: `Bring.move`
        ("        except OSError as exc:\n            tidy(made)\n"
         "            return \"left\", f\"its folder in the project",
         "        except ZeroDivisionError as exc:\n            tidy(made)\n"
         "            return \"left\", f\"its folder in the project")],
        "real_os_error and mkdir"),
    "S2-a-stale-named-line-is-kept": (BRING, [  # moved in round 2: the table's abandon rule in `walk`
        ('    if not committed and any(step in ("undo", "left") for step, _ in rows):\n',
         "    if False:\n")],
        "stale_named"),
    "S3a-a-token-alone-finishes-a-line": (BRING, [  # round 3 (D): any of the line's own paths, never a path beyond it
        ('        if within([r for _, r, _ in located], counted(run.root, line)):\n',
         "        if True:\n")],
        "finishes_an_open_line"),
    "S3b-stopped-labels-by-position": (BRING, [  # A223: legacy lines still read the in-flight move from bytes
        ('    if plain(target) and digest(target) == entry["sha256"]:\n        return True\n',
         '    if plain(target) and digest(target) == entry["sha256"]:\n        return False\n')],
        "before_announcements_still_reads and unlink-unrecorded"),
    # Repair round 2 (Argus's HOLD of 91c3eb8a88): each cure removed, its test red by assertion.
    "C1-an-unlink-is-not-checked-again": (BRING, [
        ("                    why = blocked or self.recheck(entry, named, linked=True)  # C1: an unlink is checked "
         "as a move is\n",
         "                    why = None\n")],
        "governed_or_held_while_both_names"),
    "C2a-a-partly-moved-line-is-abandoned": (BRING, [
        ('    if not committed and any(step in ("undo", "left") for step, _ in rows):\n',
         '    if any(step in ("undo", "left") for step, _ in rows):\n')],
        "reported_moved_when_the_rest"),
    "C2b-a-line-with-a-file-left-out-stays-open": (BRING, [
        ('    waiting = any(receipt_outcome(observed).pending for observed in rows)\n',
         '    waiting = any(receipt_outcome(observed).pending or observed.step == "left" for observed in rows)\n')],
        "reported_moved_when_the_rest"),
    "C2c-an-earlier-call-is-forgotten": (BRING, [
        ("        elif not os.path.lexists(path) and (found := earlier(run, relative)):\n",
         "        elif False and (found := earlier(run, relative)):\n")],
        "reported_moved_when_the_rest"),
    "C2d-a-confirmation-forgets-what-it-brought": (BRING, [
        ("        done, brought = run.confirmed_before(token, located)\n", "        done, brought = [], set()\n")],
        "confirmation_run_again_after_it_finished"),
    "C3-the-journaled-inode-is-ignored": (BRING, [  # in its row and in the undo alike
        ('        return (linked and not os.path.lexists(pair_move.sidecar(target)) and holds_journaled(target, entry))\n',
         '        return False\n')],
        "saved_by_replacing_it"),
    "C4-a-folder-confirmation-finishes-silently": (BRING, [
        ('            receipt["lines"].extend(extra + finished.lines)\n',
         '            receipt["lines"].extend(finished.lines)\n')],
        "folder_confirmed_after_a_fault"),
    "C5-git-folds-ascii-only": (BRING, [
        ("            if fold(name) in {fold(entry) for entry in tracked}:\n",
         '            if git(self.root, "ls-files", "-z", "--", ":(icase,literal)" + name).stdout:\n')],
        "case_git_does_not_fold"),
    "C6-an-error-after-the-moves-escapes": (BRING, [
        ("    except Exception as exc:  # noqa: BLE001 - C6: past the journal line every file is reported, as it is\n",
         "    except ZeroDivisionError as exc:\n")],
        "still_prints_every_moved_file or whose_filing_could_not_be_confirmed"),
    "q13-the-move-checks-only-the-source": (BRING, [
        ('            if reason is None and (path.stat().st_size != entry["size"] '
         'or digest(path) != entry["sha256"]):\n',
         '            return reason\n'
         '            if reason is None and (path.stat().st_size != entry["size"] '
         'or digest(path) != entry["sha256"]):\n')],
        "changes_between_preflight_and_the_move"),
    "q14-a-retry-checks-only-the-first-file": (BRING, [
        ("    rows = [run.row(line, entry, named, checked, blocked) for entry in files]\n",
         "    rows = [run.row(line, entry, named, checked or index > 0, blocked) for index, entry in enumerate(files)]\n")],
        "retry_checks_every_file"),
    "q15-the-holds-are-reused-under-the-lock": (BRING, [
        ("        run.fresh()  # B3: after the sync and under the lock, every source is checked again, not only its "
         "bytes\n",
         "        pass\n")],
        "hold_taken_between_preflight"),
    "q16-the-guard-replaces-the-lines": (BRING, [
        ('            receipt["lines"].extend(Line(source=os.fsdecode(given), verdict="refused",\n',
         '            receipt["lines"] = list(Line(source=os.fsdecode(given), verdict="refused",\n')],
        "preview_that_stops_whole"),
    "Q5-a-whole-stop-drops-the-preview-lines": (BRING, [
        ('            listed = {line.get("given") or line["source"] for line in receipt["lines"]}\n',
         "            listed = {os.fsdecode(given) for given in previewed + list(inferred)}\n")],
        "preview_that_stops_whole"),
    "q17-the-undo-only-before-any-move": (BRING, [
        ('                done, why = ("left", why) if run.undo(line, entry) else',
         '                done, why = ("left", why) if not committed and run.undo(line, entry) else')],
        "unlink_that_fails_after_another_file_moved"),
    "Q3-the-home-compared-unfolded": (BRING, [
        ('        if fold(relative).startswith(fold(self.home_rel) + "/"):\n',
         '        if relative.startswith(self.home_rel + "/"):\n')],
        "home_its_record_spells_otherwise"),
    "N1-an-unreadable-folder-escapes": (BRING, [
        ("    except OSError:\n        return False\n", "    except ZeroDivisionError:\n        return False\n")],
        "unreadable_folder_is_refused"),
    "N2-a-moved-line-drops-the-spelling": (BRING, [
        ('        line["given"] = given[line["source"]]\n', "        pass\n")],
        "keeps_the_spelling_the_person_gave"),
    "N3a-intake-is-not-checked-under-the-lock": (BRING, [
        ("        blocked = run.project_reason(moving=True)  # N3: and intake's own preconditions with it\n",
         "        blocked = None\n")],
        "intake_preconditions_are_checked_again"),
    "N3b-an-unreadable-destination-escapes-its-row": (BRING, [
        ('        except (OSError, ValueError, sqlite3.Error) as exc:\n            facts["read_failure"] = str(exc)\n',
         '        except ZeroDivisionError as exc:\n            facts["read_failure"] = str(exc)\n')],
        "destination_that_cannot_be_read_on_retry"),
    "N3c-eperm-is-said-as-no-hard-links": (BRING, [
        ("    if exc.errno == errno.EPERM:\n", "    if False:\n")],
        "refused_hard_link_says_only_what_is_known"),
    "rename-the-advice-is-dropped": (BRING, [
        ("        if own and top not in names:\n", "        if False:\n")],
        "says_the_person_can_rename_it"),
    "row8-a-changed-file-closes-its-line": (BRING, [  # inverted in round 3 by ruling C: row 8 keeps its line open
        ('state.step in ("move", "unlink", "undo", "file", "stuck", "returned", "changed", "gone", "unknown")',
         'state.step in ("move", "unlink", "undo", "file", "stuck", "returned", "gone", "unknown")')],
        "destination_rewritten_after_its_move or saved_by_replacing_it_where"),
    "row4-the-batch-folder-is-left-behind": (BRING, [
        ("    run.remove_folders(line)\n    if fresh:\n", "    if fresh:\n")],
        "edited_while_both_names_stand"),
    "S3c-a-moved-file-said-not-moved-when-the-retry-stops": (BRING, [
        ('        line = Line(source=state.source, verdict="moved, not filed" if state.moved else "refused")\n',
         '        line = Line(source=state.source, verdict="refused")\n')],
        "sync_cannot_confirm_reports_a_moved_file"),
    "row9-10-an-abandoned-line-stays-open": (BRING, [
        ('        run.close(line["id"], abandoned=True, reason="; ".join(reasons))\n', "        pass\n")],
        "reserved_name_after_the_source_went or gone_from_both_places"),
    # Repair round 3 (Argus's HOLD of 66765b8697, F1 to F8 and p13): each cure removed, its test red by assertion.
    "A1-the-bring-journal-holds-nothing": ("lib/held_paths.py", [
        ("    return (project_milestones.open_targets, project_bring.open_holds, project_revisions.open_targets)\n",
         "    return (project_milestones.open_targets, project_revisions.open_targets)\n")],
        "holds_its_paths_from_every_other_filing_step or old_never_filed or brought_once_with_one_name"),
    "A2-a-batchs-own-holds-bar-its-own-steps": (BRING, [
        ('        if not batch.open or batch["id"] in held_paths_owned():\n', "        if not batch.open:\n")],
        "ac1_named_files_move_and_are_filed_at_once"),
    "A3-a-closed-batch-still-holds": (BRING, [
        ('        if not batch.open or batch["id"] in held_paths_owned():\n',
         '        if batch["id"] in held_paths_owned():\n')],
        "closed_one_holds_nothing"),
    "A4-a-released-destination-is-still-held": (BRING, [
        ('            if destinations and not batch.state(entry["source"])["released"]:\n', "            if destinations:\n")],
        "saved_by_replacing_it_where or destination_rewritten_after_its_move"),
    "A5-a-source-is-held-only-inside-its-project": (BRING, [
        ("        return held\n    journal = home / JOURNAL\n", "        return {}\n    journal = home / JOURNAL\n")],
        "closed_one_holds_nothing"),
    "A6-the-hold-names-no-command": (BRING, [
        ('    return f"{HOLD} (to finish it run: {finish_command(batch, actor, studio)})"\n', "    return HOLD\n")],
        "holds_its_paths_from_every_other_filing_step and activation"),
    "A7-the-hold-names-the-command-to-anyone": (BRING, [
        ('    if not _may_see(studio, actor, batch.get("project")):\n        return HOLD\n',
         "    if False:\n        return HOLD\n")],
        "only_to_an_actor_who_may_see"),
    "A8-a-damaged-journal-holds-nothing": (BRING, [
        ("        raise Unreadable(unreadable(home, studio, exc)) from exc\n", "        return {}\n")],
        "cannot_be_read_stops_its_own_project"),
    "A9-a-damaged-journal-stops-the-whole-studio": (BRING, [
        ("held.update(_held_by(read_batches(journal, strict=False), studio, actor, destinations=False))\n",
         "held.update(_held_by(read_batches(journal, strict=True), studio, actor, destinations=False))\n"),
        ("            except Damaged:\n                continue  # unreadable as a whole: its project's own reading refuses\n",
         "            except Damaged as exc:\n                from lib.held_paths import Unreadable\n"
         "                raise Unreadable(unreadable(journal.parent.parent, studio, exc)) from exc\n")],
        "cannot_be_read_stops_its_own_project"),
    "A10-a-batch-without-places-is-read": (BRING, [
        ('    files = item.get("files")\n    return (', '    files = item.get("files")\n    return True or (')],
        "cannot_be_read_stops_its_own_project and places"),
    "B1-a-recorded-move-is-forgotten": (BRING, [
        ('                found["linking"] = found["linked"] = found["unlinking"] = found["moved"] = True\n',
         '                found["linking"] = found["linked"] = found["unlinking"] = True\n')],
        "recorded_move_put_back_at_its_source"),
    "B2-the-recorded-uid-is-forgotten": (BRING, [
        ('                     moved=record["moved"], previous_uid=record["filed"], operation_open=batch.open,\n',
         '                     moved=record["moved"], previous_uid=None, operation_open=batch.open,\n')],
        "renamed_in_the_project_is_still_reported"),
    "B3-a-step-in-flight-is-not-recorded": (BRING, [
        ('        if step in MOVED and not line.state(entry["source"])["moved"]:\n            run.log_step(',
         '        if False:\n            run.log_step(')],
        "not_yet_recorded and unlink"),
    "B4-a-filing-is-not-recorded": (BRING, [
        ('            run.log_step(line, entry, "filed", uid=uid)\n', "            pass\n")],
        "renamed_in_the_project_is_still_reported"),
    "B5-a-filing-found-since-is-not-recorded": (BRING, [
        ('            run.log_step(line, entry, "filed", uid=why)  # filed since (row 12): by the activation, or '
         'before a crash\n', "            pass\n")],
        "not_yet_recorded and filed"),
    "B6-a-link-is-not-recorded": (BRING, [
        ('        self.log_step(batch, entry, "linked")\n', "        pass\n")],
        "saved_by_replacing_it_after_the_link"),
    # C1r3's single release hook is redundant with the ordinary-intake handoff. The preserved full-run survivor
    # proves that; row8 activation/retry assertions and R8-intake-continuation-remains-held retain outcome coverage.
    "D1-a-remount-reads-as-another-link": (BRING, [
        ('        return same and ("ino" not in entry or b.st_ino == entry["ino"])\n',
         '        return same and ("ino" not in entry or (b.st_dev, b.st_ino) == (entry["dev"], entry["ino"]))\n')],
        "device_number_changed and after-link"),
    "D2-a-remount-reads-as-a-replaced-source": (BRING, [
        ('            if reason is None and "ino" in entry and os.lstat(path).st_ino != entry["ino"]:  # F6: the inode '
         'alone\n',
         '            if reason is None and "ino" in entry and inode(path) != (entry["dev"], entry["ino"]):\n')],
        "device_number_changed and after-journal"),
    "D3-a-remount-stops-the-move": (BRING, [
        ('        if "ino" in entry and os.lstat(source).st_ino != entry["ino"]:  # F6: the inode alone\n',
         '        if "ino" in entry and inode(source) != (entry["dev"], entry["ino"]):\n')],
        "device_number_changed and after-journal"),
    "D4-an-unrecorded-link-is-taken-back": (BRING, [
        ('            linked = state["intent"]\n',
         '            linked = "ino" in entry\n')],
        "never_recorded_linking and source-here"),
    "D5-an-inode-alone-reads-as-a-move": (BRING, [
        ('    return False\n\n\ndef returned(root, batch, entry):\n',
         '    return found is None and "ino" in entry and plain(target) and os.lstat(target).st_ino == entry["ino"]\n\n\ndef returned(root, batch, entry):\n')],
        "never_recorded_linking and source-gone"),
    "L1-a-round-two-line-has-no-row-5": (BRING, [
        ('            linked = state["linked"] if batch.get("steps") else "ino" in entry\n',
         '            linked = state["linked"] if batch.get("steps") else False\n')],
        "before_step_records and row-5"),
    "L2-a-round-two-line-has-no-row-8": (BRING, [
        ('    return "ino" in entry and plain(target) and os.lstat(target).st_ino == entry["ino"]\n',
         "    return False\n")],
        "before_step_records and row-8"),
    "D6-only-the-exact-set-finishes-a-named-batch": (BRING, [
        ('        if line.get("kind") != "named" or not matches(run.root, line, wanted):\n',
         '        if line.get("kind") != "named" or wanted != {fold(source) for source in counted(run.root, line)}:\n')],
        "any_file_of_an_open_batch and named"),
    "D7-only-the-exact-set-finishes-a-confirmation": (BRING, [
        ('    return bool(given) and all(any(s == g or s.startswith(g + "/") for s in sources) for g in given)\n',
         '    return (bool(given) and all(any(s == g or s.startswith(g + "/") for s in sources) for g in given)\n'
         '            and all(any(s == g or s.startswith(g + "/") for g in given) for s in sources))\n')],
        "any_file_of_an_open_batch and confirmed"),
    "D8-both-names-on-a-filed-file-close-the-line": (BRING, [
        ('                        return result("stuck", why + FILED_WHILE_BOTH)\n',
         '                        return result("left", why + FILED_WHILE_BOTH)\n')],
        "both_names_standing_on_a_file_filed_since"),
    "E1-a-mixed-request-is-not-noted": (BRING, [
        ('    if touched and receipt.get("token"):\n', "    if False:\n")],
        "mixed_requests_confirmation_lists"),
    "E2-the-confirmation-forgets-its-request": (BRING, [
        ('    receipt["lines"][0:0] = before\n', "    pass\n")],
        "mixed_requests_confirmation_lists"),
    "E3-a-note-that-fails-loses-the-receipt": (BRING, [
        ("        except Exception as exc:  # noqa: BLE001 - the named batch's receipt is always printed, noted or not "
         "(B2, E)\n", "        except ZeroDivisionError as exc:\n")],
        "note_cannot_be_written"),
}


@pytest.fixture(scope="module")
def throwaway(tmp_path_factory):
    """A copy of the tools, their capsules and kernel scripts, for the slips to be made in."""
    root = tmp_path_factory.mktemp("bring-slips")
    shutil.copytree(TOOLS, root / "vault/tools", ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    shutil.copytree(TOOLS.parent / "capsules", root / "vault/capsules")
    shutil.copytree(TOOLS.parents[1] / ".tropo", root / ".tropo")
    return root


def run_selected(root, selected):
    command = [sys.executable, "-m", "pytest", str(root / "vault/tools/tests" / Path(__file__).name), "-q",
               "-p", "no:cacheprovider", "-k", f"({selected}) and not ac12"]
    return subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=900,
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))


@pytest.mark.parametrize("slip", sorted(SLIPS))
def test_ac12_each_slip_turns_its_named_test_red_by_assertion(throwaway, slip):
    filename, edits, selected = SLIPS[slip]
    source = throwaway / "vault/tools" / filename
    original = source.read_text()
    baseline = run_selected(throwaway, selected)
    assert baseline.returncode == 0 and " passed" in baseline.stdout, baseline.stdout + baseline.stderr
    slipped_text = original
    for old, new in edits:
        assert slipped_text.count(old) == 1, ("the slip's text must occur once", slip, old)
        slipped_text = slipped_text.replace(old, new)
    source.write_text(slipped_text)
    try:
        slipped = run_selected(throwaway, selected)
    finally:
        source.write_text(original)
    output = slipped.stdout + slipped.stderr
    assert slipped.returncode == 1 and " failed" in slipped.stdout, (slip, output)
    assert "AssertionError" in output, ("red, but not by assertion", slip, output)
    assert " error" not in slipped.stdout.splitlines()[-1], ("an error, not an assertion", slip, output)
    print(slip, "red:", *[text for text in output.splitlines() if text.startswith("FAILED")
                          or (text.startswith("E ") and "AssertionError" in text)][:3], sep="\n    ")
    restored = run_selected(throwaway, selected)
    assert restored.returncode == 0, (slip, restored.stdout + restored.stderr)
