"""Concurrent list writes lose rows: the acceptance suite for task f01526afb440.

THE DEFECT, MEASURED BEFORE THIS SUITE EXISTED: in a scratch Studio with a list of 35
rows, eight concurrent `tropo-list.py add` processes each printed `[DONE] added`, and
the data file then held 36 rows, not 43. Each lost write still emitted its change
event, so the event journal and the file disagreed. `write_rows` rewrote the whole
file with `Path.write_text`, and nothing around the read-modify-write took a lock.

One class per property of the brief, each with a sibling that must stay green:

  1 NoLostRow          every writer's change lands; every [DONE] printed is true
  2 NoTornFile         a write killed at any point leaves the old file or the new one
  3 LockScope          the lock covers re-read, apply, replace, and nothing after
  4 BoundedWait        a writer that cannot get the lock fails loudly and writes nothing
  5 EventsMatchFile    an event goes out only for a write that landed
  6 OutputUnchanged    the gestures print what they printed before

Every concurrent test is a REAL concurrent run of the real tool in a scratch Studio
built from the real tools, never a mock. The lock the tests hold and probe is the
workspace lock file the tool takes (`lib/lock_transaction.exclusive_workspace_lock`).

Run from vault/tools:
    python3 -B -m unittest tests.test_list_concurrent_writes_f01526afb440 -v
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
sys.path[:0] = [str(TESTS), str(TOOLS)]

from lib import list_rows  # noqa: E402
from test_list_first_build import ListStudio  # noqa: E402
from test_v1102_slice_f015ead18727 import LIST, SurrogateStudio, _clean_env  # noqa: E402

#: The lock the tool takes is THIS LIST'S OWN, `list-<uid>.lock` beside lock_transaction's journal, and not the
#: workspace lock (`ignition.lock`) that the spec lock and the release lock take for a whole ignition: a list
#: write holding that one would make an ignition refuse outright, and an ignition would stall a list write.
LOCK_DIR_REL = Path(".tropo-studio") / "lock-transactions"
WORKSPACE_LOCK_REL = LOCK_DIR_REL / "ignition.lock"


def lock_rel(root: Path) -> Path:
    """The list lock of the one list a scratch Studio holds."""
    found = sorted((root / "vault" / "lists").glob("*.jsonl"))
    assert len(found) == 1, f"a scratch Studio here holds one list, so one lock; it holds {found}"
    return LOCK_DIR_REL / f"list-{found[0].stem}.lock"

SEED_ROWS = 35
WRITERS = 8

#: Runs tropo-list's own main() with a short lock timeout, so a test of the bounded wait
#: does not sit out the production bound. On a tool with no such constant, setting it
#: is harmless and the run is the plain command.
TIMEOUT_RUNNER = (
    "import importlib.util, sys\n"
    "path, timeout = sys.argv[1], float(sys.argv[2])\n"
    "spec = importlib.util.spec_from_file_location('_tropo_list_under_test', path)\n"
    "module = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(module)\n"
    "module.LIST_LOCK_TIMEOUT_S = timeout\n"
    "sys.argv = [path] + sys.argv[3:]\n"
    "raise SystemExit(module.main())\n"
)

#: The probe every instrumented site calls: can a SEPARATE open of the lock file take it
#: right now? flock conflicts between two opens even inside one process, so this answers
#: for the tool's own process as well as for a child it started.
PROBE_MODULE = '''
import fcntl, os
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
LOG = ROOT / "lock-probe.log"
LOCK_DIR = ROOT / ".tropo-studio" / "lock-transactions"


def note(site, state=None):
    if state is None:
        # The scratch Studio holds one list, so one `list-<uid>.lock`; "held" if any list lock is held.
        state = "free"
        for lock in sorted(LOCK_DIR.glob("list-*.lock")):
            fd = os.open(str(lock), os.O_RDWR, 0o644)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    state = "held"
                else:
                    fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
    with open(str(LOG), "a", encoding="utf-8") as handle:
        handle.write(f"{os.getpid()} {site} {state}\\n")
        if site == "write":
            # At the moment of the replace, is the WORKSPACE lock (the ignitions') free? It must be.
            workspace = "free"
            lock = LOCK_DIR / "ignition.lock"
            if lock.exists():
                fd = os.open(str(lock), os.O_RDWR, 0o644)
                try:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except OSError:
                        workspace = "held"
                    else:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)
            handle.write(f"{os.getpid()} write-workspace {workspace}\\n")
'''

SCRIPT_WRAPPER = '''import runpy, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from lib import _lock_probe
_lock_probe.note({site!r})
real = HERE / {real!r}
sys.argv[0] = str(real)
runpy.run_path(str(real), run_name="__main__")
'''


def _append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n" + text)


def instrument(root: Path, *, scripts: bool = True) -> None:
    """Plant the lock probes in a scratch Studio's OWN copies of the tools.

    write          lib/list_rows.write_rows         the file replace
    release-pages  lib/release_board_refresh.refresh_after_write
    emit           vault/tools/tropo-emit-event.py  (a wrapper, then the real script)
    index          vault/tools/tropo-rebuild-index.py
    lock-wait      lib/lock_transaction.exclusive_workspace_lock is ASKED for
    """
    lib = root / "vault" / "tools" / "lib"
    (lib / "_lock_probe.py").write_text(PROBE_MODULE, encoding="utf-8")
    _append(lib / "list_rows.py",
            "from lib import _lock_probe as _probe\n"
            "_probe_write_rows = write_rows\n"
            "def write_rows(path, rows):\n"
            "    _probe.note('write')\n"
            "    return _probe_write_rows(path, rows)\n")
    _append(lib / "release_board_refresh.py",
            "from lib import _lock_probe as _probe\n"
            "_probe_refresh_after_write = refresh_after_write\n"
            "def refresh_after_write(*args, **kwargs):\n"
            "    _probe.note('release-pages')\n"
            "    return _probe_refresh_after_write(*args, **kwargs)\n")
    _append(lib / "lock_transaction.py",
            "from lib import _lock_probe as _probe\n"
            "_probe_exclusive_workspace_lock = exclusive_workspace_lock\n"
            "def exclusive_workspace_lock(*args, **kwargs):\n"
            "    _probe.note('lock-wait', 'asked')\n"
            "    import os as _os, time as _time\n"
            "    # A writer started with LIST_TEST_LOCK_DELAY plans NOW and asks for the lock that many seconds\n"
            "    # later, so the rows it planned against are certainly stale by then: a deterministic order.\n"
            "    _time.sleep(float(_os.environ.get('LIST_TEST_LOCK_DELAY', '0')))\n"
            "    return _probe_exclusive_workspace_lock(*args, **kwargs)\n")
    if scripts:
        tools = root / "vault" / "tools"
        for script, site in (("tropo-emit-event.py", "emit"), ("tropo-rebuild-index.py", "index")):
            real = f"_probed_{script}"
            (tools / script).rename(tools / real)
            (tools / script).write_text(SCRIPT_WRAPPER.format(site=site, real=real),
                                        encoding="utf-8")


def probe_lines(root: Path) -> list[tuple[str, str]]:
    log = root / "lock-probe.log"
    if not log.is_file():
        return []
    out = []
    for line in log.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 3:
            out.append((parts[1], parts[2]))
    return out


@contextmanager
def holding_the_lock(root: Path):
    """Hold the tool's lock from the test process, as another writer would."""
    path = root / lock_rel(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        yield path
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def seed(data: Path, count: int = SEED_ROWS) -> list[dict]:
    """The starting rows, written here and not through the writer under test, so a broken
    writer cannot also break the fixture it is judged against."""
    rows = [{"item_id": f"r{i}", "item_text": f"seed {i}"} for i in range(1, count + 1)]
    data.parent.mkdir(parents=True, exist_ok=True)
    data.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
    return rows


class _Writers:
    """Launch real tropo-list processes at once and collect them."""

    def __init__(self, root: Path, env: dict | None = None):
        self.root = root
        self.env = env

    def start(self, *argv: str, timeout: float | None = None) -> subprocess.Popen:
        tool = str(self.root / "vault" / "tools" / "tropo-list.py")
        if timeout is None:
            cmd = [sys.executable, "-B", tool, *argv]
        else:
            cmd = [sys.executable, "-B", "-c", TIMEOUT_RUNNER, tool, str(timeout), *argv]
        return subprocess.Popen(cmd, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env=self.env)

    @staticmethod
    def finish(procs) -> list[tuple[int, str, str]]:
        out = []
        for proc in procs:
            stdout, stderr = proc.communicate(timeout=600)
            out.append((proc.returncode, stdout, stderr))
        return out

    def run(self, *argv: str, timeout: float | None = None) -> tuple[int, str, str]:
        return self.finish([self.start(*argv, timeout=timeout)])[0]


def wait_for_waiters(root: Path, procs, count: int, limit: float = 60.0) -> None:
    """Until `count` processes have asked for the lock, or every process has exited (a
    tool that never asks). Asking is logged by the lock-wait probe."""
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        asked = sum(1 for site, _ in probe_lines(root) if site == "lock-wait")
        if asked >= count or all(p.poll() is not None for p in procs):
            return
        time.sleep(0.05)


# ---------------------------------------------------------------------------
# Property 1 — no lost row.
# ---------------------------------------------------------------------------

class NoLostRow(unittest.TestCase):
    """N concurrent writers leave every writer's change in the file, and every [DONE] a
    process prints is true. The first test is the measured defect, as measured."""

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.writers = _Writers(self.root)
        code, out, err = self.writers.run("new", "--title", "race fixture", "--as", "researcher")
        self.assertEqual(code, 0, out + err)
        self.uid = out.splitlines()[0].split()[2]
        self.data = self.root / "vault" / "lists" / f"{self.uid}.jsonl"
        seed(self.data)

    def rows(self) -> list[dict]:
        return list_rows.read_rows(self.data)

    def assert_every_add_landed(self, results, texts):
        rows = self.rows()
        done = [out for code, out, _err in results if code == 0 and "[DONE] added" in out]
        self.assertEqual(len(done), len(texts),
                         f"not every writer printed [DONE]: {[(c, o, e[-300:]) for c, o, e in results]}")
        landed = [r.get("item_text") for r in rows]
        lost = [t for t in texts if t not in landed]
        self.assertEqual(lost, [], f"{len(lost)} row(s) printed [DONE] and are not in the file: "
                                   f"{len(rows)} rows, expected {SEED_ROWS + len(texts)}")
        self.assertEqual(len(rows), SEED_ROWS + len(texts))
        ids = [str(r.get("item_id")) for r in rows]
        self.assertEqual(len(ids), len(set(ids)), f"two rows share an item_id: {sorted(ids)}")
        for _code, out, _err in results:
            item = out.split("[DONE] added ", 1)[1].split()[0]
            self.assertIn(item, ids, f"a writer said it added {item} and the file has no such row")

    def test_eight_concurrent_adds_all_land(self):
        """The brief's measurement: 35 rows, eight concurrent adds, 43 rows after."""
        texts = [f"race row {n}" for n in range(WRITERS)]
        procs = [self.writers.start("add", self.uid, "--as", "researcher", "--text", t) for t in texts]
        self.assert_every_add_landed(_Writers.finish(procs), texts)

    def test_writers_queued_behind_the_lock_all_land(self):
        """The deterministic race: every writer has planned against the same 35 rows and
        is waiting on the lock when it is released. A writer that re-applies its add to
        rows it read before the lock loses every other writer's row."""
        instrument(self.root, scripts=False)
        texts = [f"queued row {n}" for n in range(WRITERS)]
        with holding_the_lock(self.root):
            procs = [self.writers.start("add", self.uid, "--as", "researcher", "--text", t)
                     for t in texts]
            wait_for_waiters(self.root, procs, WRITERS)
        self.assert_every_add_landed(_Writers.finish(procs), texts)

    def test_queued_adds_that_name_a_record_all_land(self):
        """An add whose row names a record read the world with its planned id as the row's
        own; when that id is taken it plans again rather than renumbering in place."""
        instrument(self.root, scripts=False)
        texts = [f"record row {n}" for n in range(4)]
        with holding_the_lock(self.root):
            procs = [self.writers.start("add", self.uid, "--as", "researcher", "--text", t,
                                        "--record", "f015ffffffff") for t in texts]
            wait_for_waiters(self.root, procs, len(texts))
        self.assert_every_add_landed(_Writers.finish(procs), texts)

    def test_mixed_gestures_on_one_list_all_land(self):
        """add, set, rank, done and drop at once on one list: every change is in the file."""
        instrument(self.root, scripts=False)
        gestures = [
            ("add", self.uid, "--as", "researcher", "--text", "mixed add 1"),
            ("add", self.uid, "--as", "researcher", "--text", "mixed add 2"),
            ("set", self.uid, "r1", "--as", "researcher", "--field", "item_owner=someone"),
            ("set", self.uid, "r2", "--as", "researcher", "--field", "item_note=noted"),
            ("rank", self.uid, "r10", "--to", "1", "--as", "researcher"),
            ("done", self.uid, "r3", "--as", "researcher"),
            ("drop", self.uid, "r4", "--as", "researcher"),
        ]
        with holding_the_lock(self.root):
            procs = [self.writers.start(*g) for g in gestures]
            wait_for_waiters(self.root, procs, len(gestures))
        results = _Writers.finish(procs)
        for gesture, (code, out, err) in zip(gestures, results):
            self.assertEqual(code, 0, f"{gesture[0]}: {out}{err}")
            self.assertIn("[DONE]", out, gesture[0])
        rows = {str(r["item_id"]): r for r in self.rows()}
        self.assertEqual(len(rows), SEED_ROWS + 2, sorted(rows))
        texts = [r.get("item_text") for r in rows.values()]
        self.assertIn("mixed add 1", texts)
        self.assertIn("mixed add 2", texts)
        self.assertEqual(rows["r1"].get("item_owner"), "someone", "a concurrent set was lost")
        self.assertEqual(rows["r2"].get("item_note"), "noted", "a concurrent set was lost")
        self.assertEqual(rows["r3"].get("item_status"), "done", "a concurrent done was lost")
        self.assertEqual(rows["r4"].get("item_status"), "dropped", "a concurrent drop was lost")
        self.assertEqual(rows["r10"].get("item_rank"), 1, "a concurrent rank was lost")
        ranks = [r["item_rank"] for r in rows.values() if r.get("item_rank") is not None]
        self.assertEqual(len(ranks), len(set(ranks)), f"two rows claim one rank: {sorted(ranks)}")

    # -- two writers on ONE row (Argus's gate: a mutant that re-plans only when the row is gone survived) --------

    LATE = "4.0"   # seconds a delayed writer waits, after planning, before it asks for the lock

    def late_writers(self) -> "_Writers":
        return _Writers(self.root, env=dict(os.environ, LIST_TEST_LOCK_DELAY=self.LATE))

    def one_row(self, item_id: str) -> dict:
        return {str(r["item_id"]): r for r in self.rows()}[item_id]

    def run_ordered(self, first: tuple, late: tuple) -> None:
        """`first` plans and writes at once; `late` planned against the same rows and asks for the lock only after
        `first` has written, so its plan is stale. Both must land."""
        instrument(self.root, scripts=False)
        procs = [self.writers.start(*first), self.late_writers().start(*late)]
        for gesture, (code, out, err) in zip((first, late), _Writers.finish(procs)):
            self.assertEqual(code, 0, f"{gesture[0]}: {out}{err}")
            self.assertIn("[DONE]", out, gesture[0])

    def test_two_sets_of_different_fields_on_one_row_keep_both(self):
        self.run_ordered(("set", self.uid, "r1", "--as", "researcher", "--field", "item_owner=ann"),
                         ("set", self.uid, "r1", "--as", "researcher", "--field", "item_note=noted"))
        row = self.one_row("r1")
        self.assertEqual(row.get("item_owner"), "ann", "the first writer's change on the row was overwritten")
        self.assertEqual(row.get("item_note"), "noted", "the late writer's change on the row was lost")

    def test_a_set_then_a_rank_of_the_same_row_keep_both(self):
        self.run_ordered(("set", self.uid, "r10", "--as", "researcher", "--field", "item_note=n"),
                         ("rank", self.uid, "r10", "--to", "1", "--as", "researcher"))
        row = self.one_row("r10")
        self.assertEqual(row.get("item_note"), "n", "the rank overwrote a set made while it waited")
        self.assertEqual(row.get("item_rank"), 1)

    def test_a_rank_then_a_set_of_the_same_row_keep_both(self):
        self.run_ordered(("rank", self.uid, "r10", "--to", "1", "--as", "researcher"),
                         ("set", self.uid, "r10", "--as", "researcher", "--field", "item_note=n2"))
        row = self.one_row("r10")
        self.assertEqual(row.get("item_rank"), 1, "the set overwrote a rank made while it waited")
        self.assertEqual(row.get("item_note"), "n2")

    def test_two_ranks_of_different_rows_leave_every_rank_once(self):
        self.run_ordered(("rank", self.uid, "r10", "--to", "1", "--as", "researcher"),
                         ("rank", self.uid, "r12", "--to", "1", "--as", "researcher"))
        ranks = sorted(r["item_rank"] for r in self.rows())
        self.assertEqual(ranks, list(range(1, SEED_ROWS + 1)), "the ranks are not 1..N, each once")
        first_two = {str(r["item_id"]) for r in self.rows() if r["item_rank"] in (1, 2)}
        self.assertEqual(first_two, {"r10", "r12"}, "a rank was lost")

    def test_CONTROL_a_delayed_writer_alone_still_lands(self):
        instrument(self.root, scripts=False)
        code, out, err = self.late_writers().run("set", self.uid, "r1", "--as", "researcher",
                                                 "--field", "item_note=alone")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.one_row("r1").get("item_note"), "alone")

    def test_CONTROL_a_single_writer_still_lands_and_is_fast(self):
        """The sibling: one writer, no contention, lands at once and never waits a bound."""
        started = time.monotonic()
        code, out, err = self.writers.run("add", self.uid, "--as", "researcher", "--text", "alone")
        elapsed = time.monotonic() - started
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out, f"[DONE] added r{SEED_ROWS + 1} to {self.uid}\n")
        self.assertEqual(len(self.rows()), SEED_ROWS + 1)
        self.assertLess(elapsed, 10.0, f"a lone writer took {elapsed:.1f}s")


# ---------------------------------------------------------------------------
# Property 2 — no torn file.
# ---------------------------------------------------------------------------

#: Kills its own process at the K-th call or return of a file-writing builtin, inside
#: write_rows. Counts the points when K is 0 and nothing is killed.
KILLER = (
    "import json, os, signal, sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from lib import list_rows\n"
    "K, path = int(sys.argv[2]), sys.argv[3]\n"
    "rows = json.loads(sys.argv[4])\n"
    "NAMES = {'open', 'write', 'writelines', 'flush', 'close', '__exit__', 'fsync', 'replace',\n"
    "         'rename', 'truncate', 'ftruncate', 'fdopen', 'unlink', 'chmod', 'mkstemp'}\n"
    "seen = [0]\n"
    "def profile(frame, event, arg):\n"
    "    if event in ('c_call', 'c_return') and getattr(arg, '__name__', '') in NAMES:\n"
    "        seen[0] += 1\n"
    "        if seen[0] == K:\n"
    "            os.kill(os.getpid(), signal.SIGKILL)\n"
    "sys.setprofile(profile)\n"
    "list_rows.write_rows(path, rows)\n"
    "sys.setprofile(None)\n"
    "print(seen[0])\n"
)


class NoTornFile(unittest.TestCase):
    """A process killed at any point during a write leaves the previous file whole and
    parseable, and a reader never sees a half-written file."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="list-torn-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = self.tmp / "vault" / "lists" / "11570009.jsonl"
        self.old = seed(self.data)
        self.new = self.old + [{"item_id": f"r{SEED_ROWS + 1}", "item_text": "the new row " * 20}]

    def kill_at(self, k: int) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", "-c", KILLER, str(TOOLS), str(k),
                               str(self.data), json.dumps(self.new)],
                              capture_output=True, text=True, timeout=120)

    def test_a_write_killed_at_any_point_leaves_the_old_file_or_the_new_one(self):
        old_bytes = self.data.read_bytes()
        counted = self.kill_at(0)
        self.assertEqual(counted.returncode, 0, counted.stderr)
        points = int(counted.stdout.strip().splitlines()[-1])
        self.assertGreaterEqual(points, 2, "the write made no file call the sweep could kill at")
        self.assertEqual(list_rows.read_rows(self.data), self.new,
                         "a write that ran to the end did not leave the new rows in the file")
        for k in range(1, points + 1):
            with self.subTest(kill_point=k):
                self.data.write_bytes(old_bytes)
                done = self.kill_at(k)
                self.assertEqual(done.returncode, -signal.SIGKILL, f"point {k} was not reached")
                try:
                    rows = list_rows.read_rows(self.data)
                except list_rows.ListRowError as exc:
                    self.fail(f"killed at point {k} of {points}: the file is torn ({exc})")
                self.assertTrue(rows in (self.old, self.new),
                                f"killed at point {k} of {points}: the file holds {len(rows)} rows, "
                                f"neither the old {len(self.old)} nor the new {len(self.new)}")

    def test_a_reader_during_writes_never_sees_a_partial_file(self):
        """`show` reads through read_rows; it must only ever see a whole old or new file."""
        writer = subprocess.Popen(
            [sys.executable, "-B", "-c",
             "import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom lib import list_rows\n"
             "a, b = json.loads(sys.argv[3]), json.loads(sys.argv[4])\n"
             "for i in range(400):\n    list_rows.write_rows(sys.argv[2], a if i % 2 else b)\n",
             str(TOOLS), str(self.data), json.dumps(self.old), json.dumps(self.new)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        seen = bad = 0
        while writer.poll() is None:
            try:
                rows = list_rows.read_rows(self.data)
            except list_rows.ListRowError:
                rows = None
            seen += 1
            bad += rows not in (self.old, self.new)
        _out, err = writer.communicate()
        self.assertEqual(writer.returncode, 0, err)
        self.assertGreater(seen, 0)
        self.assertEqual(bad, 0, f"{bad} of {seen} reads saw neither the old nor the new file")

    def test_CONTROL_a_finished_write_leaves_one_file_and_no_temporary(self):
        list_rows.write_rows(self.data, self.new)
        self.assertEqual(list_rows.read_rows(self.data), self.new)
        self.assertEqual(sorted(p.name for p in self.data.parent.iterdir()), [self.data.name],
                         "a finished write left something beside the data file")


# ---------------------------------------------------------------------------
# Properties 3, 4, 5 — on a working list, where a gesture also sends an event.
# ---------------------------------------------------------------------------

class _Working(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="list-lock-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = SurrogateStudio(self.tmp)
        self.root = self.studio.root
        self.data = self.studio.working_list()
        seed(self.data)
        self.writers = _Writers(self.root, env=_clean_env())

    def rows(self) -> list[dict]:
        return self.studio.rows()


class LockScope(_Working):
    """The lock covers re-reading the rows, applying the one gesture and replacing the
    file. Never the event emit, the index refresh or the release-page refresh: a real
    write spends 43 to 75 seconds in those, and the workspace lock is shared with the
    spec lock, the release lock and recycle."""

    GESTURES = (
        ("add", LIST, "--as", "alice", "--text", "scoped"),
        ("set", LIST, "r1", "--as", "alice", "--field", "item_text=changed"),
        ("rank", LIST, "r2", "--to", "1", "--as", "alice"),
        ("done", LIST, "r3", "--as", "alice"),
        ("drop", LIST, "r4", "--as", "alice"),
    )

    def setUp(self):
        super().setUp()
        instrument(self.root)
        for gesture in self.GESTURES:
            code, out, err = self.writers.run(*gesture)
            self.assertEqual(code, 0, f"{gesture[0]}: {out}{err}")
        self.probes = probe_lines(self.root)

    def test_the_lock_is_free_during_the_event_the_index_refresh_and_the_release_pages(self):
        for site in ("emit", "index", "release-pages"):
            with self.subTest(site=site):
                states = [state for s, state in self.probes if s == site]
                self.assertGreaterEqual(len(states), len(self.GESTURES),
                                        f"{site} ran {len(states)} times for {len(self.GESTURES)} "
                                        f"gestures; the probe proves nothing: {self.probes}")
                self.assertEqual(set(states), {"free"},
                                 f"the lock was held during {site}: {self.probes}")

    def test_CONTROL_the_lock_is_held_while_the_file_is_replaced(self):
        states = [state for s, state in self.probes if s == "write"]
        self.assertEqual(len(states), len(self.GESTURES), self.probes)
        self.assertEqual(set(states), {"held"},
                         f"a gesture replaced the file without holding the lock: {self.probes}")

    def test_the_workspace_lock_is_free_while_the_file_is_replaced(self):
        """The lock held for the replace is the list's own. The workspace lock, the ignitions', is not taken:
        a list write must never make a spec lock or a release lock refuse."""
        states = [state for s, state in self.probes if s == "write-workspace"]
        self.assertEqual(len(states), len(self.GESTURES), self.probes)
        self.assertEqual(set(states), {"free"}, f"a list write held the workspace lock: {self.probes}")


class BoundedWait(_Working):
    """A writer that cannot get the lock in a bounded time fails loudly, writes nothing,
    prints an error and exits non-zero. No false [DONE]."""

    BOUND = 1.0
    GESTURES = LockScope.GESTURES

    def test_a_writer_that_cannot_get_the_lock_fails_loudly_and_writes_nothing(self):
        before = self.data.read_bytes()
        events_before = len(self.studio.row_events())
        with holding_the_lock(self.root):
            for gesture in self.GESTURES:
                with self.subTest(gesture=gesture[0]):
                    started = time.monotonic()
                    code, out, err = self.writers.run(*gesture, timeout=self.BOUND)
                    elapsed = time.monotonic() - started
                    self.assertNotEqual(code, 0, f"{gesture[0]} exited 0 without the lock: {out}{err}")
                    self.assertNotIn("[DONE]", out, f"{gesture[0]} printed a false [DONE]")
                    self.assertIn("ERROR", err, f"{gesture[0]} failed without saying so: {err}")
                    self.assertEqual(self.data.read_bytes(), before,
                                     f"{gesture[0]} changed the file without the lock")
                    self.assertLess(elapsed, self.BOUND + 15.0, f"{gesture[0]} waited {elapsed:.1f}s")
        self.assertEqual(len(self.studio.row_events()), events_before,
                         "a write that did not land sent a change event")

    def test_CONTROL_the_same_writer_lands_once_the_lock_is_freed(self):
        """Waiting is not failing: a lock released inside the bound is taken."""
        def release_after(hold):
            with holding_the_lock(self.root):
                hold.set()
                time.sleep(1.5)
        hold = threading.Event()
        holder = threading.Thread(target=release_after, args=(hold,))
        holder.start()
        hold.wait(10)
        code, out, err = self.writers.run("add", LIST, "--as", "alice", "--text", "patient")
        holder.join()
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"[DONE] added r{SEED_ROWS + 1} to {LIST}", out)
        self.assertIn("patient", [r.get("item_text") for r in self.rows()])


class EventsMatchFile(_Working):
    """The file and the event journal agree: a change event is emitted only for a write
    that landed."""

    def assert_journal_matches_file(self, expected_new_events: int):
        rows = {str(r["item_id"]): r for r in self.rows()}
        events = self.studio.row_events()
        self.assertEqual(len(events), expected_new_events,
                         f"{len(events)} change events for {expected_new_events} landed writes")
        for event in events:
            data = event["data"]
            row = rows.get(str(data["row"]))
            self.assertIsNotNone(row, f"event for row {data['row']} and the file has no such row")
            self.assertEqual(row.get("item_change_id"), data["change_id"],
                             f"the event for {data['row']} carries a change the file does not hold")

    def test_concurrent_writers_leave_one_event_per_landed_row(self):
        texts = [f"evented row {n}" for n in range(WRITERS)]
        procs = [self.writers.start("add", LIST, "--as", "alice", "--text", t) for t in texts]
        results = _Writers.finish(procs)
        for code, out, err in results:
            self.assertEqual(code, 0, out + err)
        landed = [r.get("item_text") for r in self.rows()]
        self.assertEqual([t for t in texts if t not in landed], [], "an added row was lost")
        self.assert_journal_matches_file(WRITERS)

    def test_a_write_refused_at_the_lock_sends_no_event(self):
        with holding_the_lock(self.root):
            code, out, err = self.writers.run("set", LIST, "r1", "--as", "alice",
                                              "--field", "item_text=never landed",
                                              timeout=BoundedWait.BOUND)
        self.assertNotEqual(code, 0, out + err)
        self.assertEqual(self.studio.row_events(), [],
                         "an event went out for a write that never landed")
        self.assertEqual(self.rows()[0].get("item_text"), "seed 1")

    def test_CONTROL_one_landed_write_sends_exactly_one_matching_event(self):
        code, out, err = self.writers.run("set", LIST, "r1", "--as", "alice",
                                          "--field", "item_text=landed")
        self.assertEqual(code, 0, out + err)
        self.assert_journal_matches_file(1)


# ---------------------------------------------------------------------------
# Property 6 — everything else unchanged.
# ---------------------------------------------------------------------------

class OutputUnchanged(unittest.TestCase):
    """Output text and exit codes of the existing gestures, exactly as before. The suites
    that pin list behaviour carry the rest (fields, ordering, event content)."""

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.writers = _Writers(self.root)
        code, out, err = self.writers.run("new", "--title", "output fixture", "--as", "researcher")
        self.assertEqual(code, 0, out + err)
        self.uid = out.splitlines()[0].split()[2]

    def test_each_gesture_prints_what_it_printed_before(self):
        uid = self.uid
        expected = [
            (("add", uid, "--as", "a", "--text", "alpha"), 0, f"[DONE] added r1 to {uid}\n"),
            (("add", uid, "--as", "a", "--text", "beta"), 0, f"[DONE] added r2 to {uid}\n"),
            (("set", uid, "r1", "--as", "a", "--field", "item_note=n"), 0, f"[DONE] set r1 on {uid}\n"),
            (("rank", uid, "r2", "--to", "1", "--as", "a"), 0,
             f"[DONE] r2 is now rank 1 on {uid}; 2 row(s) renumbered\n"),
            (("done", uid, "r1", "--as", "a"), 0, f"[DONE] r1 is done on {uid} (row kept)\n"),
            (("drop", uid, "r2", "--as", "a"), 0, f"[DONE] r2 is dropped on {uid} (row kept)\n"),
        ]
        for argv, code_expected, out_expected in expected:
            with self.subTest(gesture=argv[0]):
                code, out, err = self.writers.run(*argv)
                self.assertEqual((code, out), (code_expected, out_expected), err)

    def test_CONTROL_refusals_keep_their_words_and_exit_codes(self):
        uid = self.uid
        self.assertEqual(self.writers.run("add", uid, "--as", "a", "--text", "alpha")[0], 0)
        code, out, err = self.writers.run("set", uid, "r9", "--as", "a", "--field", "item_note=n")
        self.assertEqual((code, out, err), (1, "", "ERROR: no row 'r9' on this list\n"))
        code, out, err = self.writers.run("add", uid, "--as", "a", "--item-id", "r1", "--text", "x")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertTrue(err.startswith("ERROR: --item-id r1 already names a row on this list"), err)


# ---------------------------------------------------------------------------
# The lock is the list's own (Talos T127, lead's ruling on the builder's question 1).
# ---------------------------------------------------------------------------

class TheLockIsThisListsOwn(unittest.TestCase):
    """The workspace lock (`ignition.lock`) is the spec lock's and the release lock's: they take it non-blocking
    for a whole ignition, on the premise that ignitions are rare and short. A list write on that lock would make
    an ignition refuse outright for the length of the write, and an ignition would stall a list write. So the
    list write takes `list-<uid>.lock`, and the two never meet."""

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.writers = _Writers(self.root)
        code, out, err = self.writers.run("new", "--title", "lock fixture", "--as", "researcher")
        self.assertEqual(code, 0, out + err)
        self.uid = out.splitlines()[0].split()[2]
        self.data = self.root / "vault" / "lists" / f"{self.uid}.jsonl"
        seed(self.data)

    def texts(self) -> list:
        return [r.get("item_text") for r in list_rows.read_rows(self.data)]

    def test_a_held_workspace_lock_does_not_stop_a_list_write(self):
        path = self.root / WORKSPACE_LOCK_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            code, out, err = self.writers.run("add", self.uid, "--as", "researcher", "--text", "during an ignition",
                                              timeout=2.0)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(code, 0, f"a list write waited on the ignition lock: {out}{err}")
        self.assertIn("[DONE] added", out)
        self.assertIn("during an ignition", self.texts())

    def test_two_lists_do_not_wait_on_each_other(self):
        code, out, err = self.writers.run("new", "--title", "second list", "--as", "researcher")
        self.assertEqual(code, 0, out + err)
        other = out.splitlines()[0].split()[2]
        seed(self.root / "vault" / "lists" / f"{other}.jsonl")
        path = self.root / LOCK_DIR_REL / f"list-{self.uid}.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            code, out, err = self.writers.run("add", other, "--as", "researcher", "--text", "the other list",
                                              timeout=2.0)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        self.assertEqual(code, 0, f"a write to one list waited on another list's lock: {out}{err}")
        self.assertIn("[DONE] added", out)

    def test_control_the_same_list_does_wait_on_its_own_lock(self):
        with holding_the_lock(self.root):
            code, out, err = self.writers.run("add", self.uid, "--as", "researcher", "--text", "same list",
                                              timeout=1.0)
        self.assertEqual(code, 1, out + err)
        self.assertNotIn("[DONE]", out)
        self.assertNotIn("same list", self.texts())


# ---------------------------------------------------------------------------
# A rewritten file keeps its mode (the same lead's ruling: the replace must not widen a private list).
# ---------------------------------------------------------------------------

class TheFileKeepsItsMode(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "vault" / "lists" / "11570001.jsonl"

    def mode(self) -> int:
        return stat.S_IMODE(self.path.stat().st_mode)

    def test_an_existing_files_mode_is_kept_by_a_rewrite(self):
        list_rows.write_rows(self.path, [{"item_id": "r1", "item_text": "one"}])
        os.chmod(self.path, 0o600)
        list_rows.write_rows(self.path, [{"item_id": "r1", "item_text": "one"}, {"item_id": "r2", "item_text": "two"}])
        self.assertEqual(self.mode(), 0o600)
        self.assertEqual(len(list_rows.read_rows(self.path)), 2)

    def test_control_a_new_file_gets_the_mode_a_plain_write_gave(self):
        umask = os.umask(0)
        os.umask(umask)
        list_rows.write_rows(self.path, [{"item_id": "r1", "item_text": "one"}])
        self.assertEqual(self.mode(), 0o666 & ~umask)

    def test_control_no_temporary_file_is_left_beside_it(self):
        list_rows.write_rows(self.path, [{"item_id": "r1", "item_text": "one"}])
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), [self.path.name])


# ---------------------------------------------------------------------------
# Independent review R2 and R3: the replace must not change what the plain write did to a link or a read-only file.
# ---------------------------------------------------------------------------

class TheReplaceKeepsWhatThePlainWriteKept(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.lists = self.dir / "vault" / "lists"
        self.lists.mkdir(parents=True)

    def test_a_symlinked_data_file_is_written_through_and_the_link_stays(self):
        target = self.dir / "elsewhere" / "real.jsonl"
        target.parent.mkdir()
        list_rows.write_rows(target, [{"item_id": "r1", "item_text": "one"}])
        link = self.lists / "11570001.jsonl"
        link.symlink_to(target)
        list_rows.write_rows(link, [{"item_id": "r1", "item_text": "one"}, {"item_id": "r2", "item_text": "two"}])
        self.assertTrue(link.is_symlink(), "the replace swapped the link for a regular file")
        self.assertEqual([r["item_id"] for r in list_rows.read_rows(target)], ["r1", "r2"],
                         "the change did not reach the link's target")
        self.assertEqual(sorted(p.name for p in target.parent.iterdir()), ["real.jsonl"])
        self.assertEqual(sorted(p.name for p in self.lists.iterdir()), ["11570001.jsonl"])

    def test_control_a_plain_file_is_still_replaced_not_linked(self):
        path = self.lists / "11570002.jsonl"
        list_rows.write_rows(path, [{"item_id": "r1", "item_text": "one"}])
        self.assertFalse(path.is_symlink())
        self.assertEqual(len(list_rows.read_rows(path)), 1)

    def test_a_read_only_data_file_is_refused_and_left_alone(self):
        path = self.lists / "11570003.jsonl"
        list_rows.write_rows(path, [{"item_id": "r1", "item_text": "one"}])
        os.chmod(path, 0o444)
        before = path.read_bytes()
        with self.assertRaises(PermissionError):
            list_rows.write_rows(path, [{"item_id": "r1", "item_text": "one"}, {"item_id": "r2", "item_text": "two"}])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o444)
        self.assertEqual(sorted(p.name for p in self.lists.iterdir()), ["11570003.jsonl"])

    def test_control_a_writable_file_still_takes_the_rewrite(self):
        path = self.lists / "11570004.jsonl"
        list_rows.write_rows(path, [{"item_id": "r1", "item_text": "one"}])
        list_rows.write_rows(path, [{"item_id": "r1", "item_text": "one"}, {"item_id": "r2", "item_text": "two"}])
        self.assertEqual(len(list_rows.read_rows(path)), 2)


# ---------------------------------------------------------------------------
# Independent review R1: the bound runs from when the lock is asked for, not from the start of planning.
# ---------------------------------------------------------------------------

#: Loads tropo-list from a scratch Studio, plans for 2 s against a 1.5 s bound, then asks for the list's lock.
WAIT_RUNNER = (
    "import importlib.util, pathlib, sys, time, types\n"
    "path, data, marker = sys.argv[1], pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])\n"
    "spec = importlib.util.spec_from_file_location('_tropo_list_wait', path)\n"
    "module = importlib.util.module_from_spec(spec)\n"
    "spec.loader.exec_module(module)\n"
    "module.LIST_LOCK_TIMEOUT_S = 1.5\n"
    "args = types.SimpleNamespace()\n"
    "def plan():\n"
    "    time.sleep(2.0)\n"
    "    marker.write_text('asking')\n"
    "    with module._list_lock(args, data):\n"
    "        pass\n"
    "    return 0\n"
    "raise SystemExit(module._replanning(args, plan))\n"
)


class TheBoundRunsFromTheLockRequest(unittest.TestCase):
    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        writers = _Writers(self.root)
        code, out, err = writers.run("new", "--title", "wait fixture", "--as", "researcher")
        self.assertEqual(code, 0, out + err)
        self.uid = out.splitlines()[0].split()[2]
        self.data = self.root / "vault" / "lists" / f"{self.uid}.jsonl"
        seed(self.data)
        self.marker = self.root / "asked.marker"

    def run_waiting(self, release_after: float):
        """Hold the list lock, start a gesture that plans for 2 s and then asks for it, and release the lock
        `release_after` seconds after the ask."""
        path = self.root / lock_rel(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        released = threading.Event()

        def release():
            deadline = time.monotonic() + 60
            while not self.marker.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            time.sleep(release_after)
            fcntl.flock(fd, fcntl.LOCK_UN)
            released.set()

        thread = threading.Thread(target=release, daemon=True)
        thread.start()
        try:
            proc = subprocess.run(
                [sys.executable, "-B", "-c", WAIT_RUNNER, str(self.root / "vault" / "tools" / "tropo-list.py"),
                 str(self.data), str(self.marker)],
                cwd=self.root, capture_output=True, text=True, timeout=120)
        finally:
            thread.join(timeout=60)
            if not released.is_set():
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        return proc

    def test_planning_time_does_not_come_out_of_the_lock_wait(self):
        proc = self.run_waiting(release_after=0.7)   # inside the 1.5 s bound, counted from the ask
        self.assertEqual(proc.returncode, 0,
                         f"the 2 s of planning used up the bound before the lock was asked for: {proc.stdout}{proc.stderr}")

    def test_control_the_bound_still_ends_a_wait_that_runs_too_long(self):
        proc = self.run_waiting(release_after=3.0)   # longer than the 1.5 s bound
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("was not written", proc.stderr + proc.stdout)


# ---------------------------------------------------------------------------
# Argus's gate: the temporary file a killed writer leaves must stay out of `git status`.
# ---------------------------------------------------------------------------

class TheLeftoverTemporaryFileIsGitIgnored(unittest.TestCase):
    """A process killed between the temporary file and the rename leaves `vault/lists/.<uid>.jsonl.<pid>.<hex>.tmp`.
    Both homes of the ignore rules name it: this Studio's `.gitignore` and the template a customer's box gets
    (`test_customer_git_defaults_f01576beb22e` keeps the two agreeing line for line)."""

    LEFTOVER = "vault/lists/.11570001.jsonl.15922.f3936d30.tmp"
    DATA = "vault/lists/11570001.jsonl"
    HOMES = {"the Studio's own .gitignore": TOOLS.parents[1] / ".gitignore",
             "the customer template": TOOLS.parent / "templates" / "root-docs" / "gitignore"}

    def ignored(self, home: Path, relative: str) -> bool:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            (repo / ".gitignore").write_text(home.read_text(encoding="utf-8"), encoding="utf-8")
            path = repo / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
            return subprocess.run(["git", "check-ignore", "-q", relative], cwd=repo).returncode == 0

    def test_both_homes_ignore_a_leftover_temporary_file(self):
        for name, home in self.HOMES.items():
            with self.subTest(home=name):
                self.assertTrue(self.ignored(home, self.LEFTOVER), f"{name} does not ignore {self.LEFTOVER}")

    def test_control_neither_home_ignores_a_real_list_data_file(self):
        for name, home in self.HOMES.items():
            with self.subTest(home=name):
                self.assertFalse(self.ignored(home, self.DATA), f"{name} ignores a real list data file")


if __name__ == "__main__":
    unittest.main()
