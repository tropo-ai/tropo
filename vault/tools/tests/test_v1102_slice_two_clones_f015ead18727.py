"""v1.102 slice f015ead18727 — the composed two-clone cases (AC9 case 1, AC10 case 5).

One streams-mode surrogate Studio is committed to a BARE surrogate origin in a temp folder and
cloned twice; the clones meet only through push and pull, as the crew's copies do. The Studio's
own .git is never touched (every git call goes through tests/git_env.git_run, scrubbed and pinned).
A single-clone surrogate cannot show the review's blocking failures, which is why this module exists.

What each clone runs is ITS OWN copy of the tools, so the spec's controls mutate the clone's copy
(tests/mutate_v1102_slice_f015ead18727.py), never an environment switch.

    cd vault/tools && python3 -m unittest tests.test_v1102_slice_two_clones_f015ead18727 -v
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import list_rows  # noqa: E402

try:
    from .test_v1102_slice_f015ead18727 import (DEP, INBOX, LIST, PROJECT, TASK, SurrogateStudio,
                                                 _clean_env)
    from .test_customer_event_bus import EVIDENCE_UIDS, LEGACY_REL, event_identity, legacy_line, write_evidence
    from .git_env import git_run, init_repo
except ImportError:
    from test_v1102_slice_f015ead18727 import (DEP, INBOX, LIST, PROJECT, TASK, SurrogateStudio,
                                                _clean_env)
    from test_customer_event_bus import EVIDENCE_UIDS, LEGACY_REL, event_identity, legacy_line, write_evidence
    from git_env import git_run, init_repo


def _born(root: Path, slug: str) -> None:
    lineage = root / "agents" / slug / "lineage.jsonl"
    lineage.parent.mkdir(parents=True, exist_ok=True)
    lineage.write_text(json.dumps({"t": "born", "gen": "G1", "at": "2026-09-27T00:00:00Z",
                                   "by": "fixture"}) + "\n", encoding="utf-8")


class Clone:
    """One clone of the surrogate origin: its own tree, its own tool copies."""

    def __init__(self, origin: Path, path: Path):
        subprocess.run(["git", "clone", "-q", str(origin), str(path)], check=True, capture_output=True,
                       env=_clean_env())
        self.root = path
        git_run("config", "user.name", "Fixture", cwd=path)
        git_run("config", "user.email", "fixture@example.invalid", cwd=path)
        self.rebuild_graph()

    def rebuild_graph(self, *, reconcile: bool = False) -> None:
        """The viewer projection requires a local graph index. Event history
        remains stream-backed; rebuilding this graph does not substitute for it."""
        args = ["--vault-path", str(self.root), "--apply", "--skip-rehydrate"]
        if reconcile:
            args.append("--reconcile")
        self.tool("tropo-rebuild-index.py", *args)

    def tool(self, name: str, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        done = subprocess.run([sys.executable, "-B", str(self.root / "vault" / "tools" / name), *args],
                              cwd=self.root, capture_output=True, text=True, env=_clean_env(), timeout=300)
        if check and done.returncode != 0:
            raise AssertionError(f"{name} {args} exited {done.returncode}\n{done.stdout}\n{done.stderr}")
        return done

    def push(self, message: str) -> None:
        """Commit what a gesture writes (the list and the event streams) and push."""
        git_run("add", "vault/lists", "vault/events/streams", "vault/files", cwd=self.root)
        git_run("commit", "-q", "-m", message, cwd=self.root)
        git_run("push", "-q", "origin", "HEAD", cwd=self.root)

    def pull(self) -> None:
        git_run("pull", "-q", "--ff-only", cwd=self.root)
        # Per-clone derived state is disposable and lags; delete it so every reading below
        # is from what the fetch delivered (the spec's per-clone risk, ruled 2026-09-27:
        # the events index is never a basis source, so its absence must change nothing).
        index = self.root / "vault" / "events" / "00-events-index.sqlite"
        if index.exists():
            index.unlink()
        self.rebuild_graph()

    def position(self, agent: str = "alice") -> dict:
        from lib import orient_boot_current     # the boot block, built by the function boot uses
        return orient_boot_current._working_position(self.root, agent)

    def page(self, viewer: str = "alice") -> str:
        self.tool("tropo-render-roadmap.py", "--definition", "work-view", "--as", viewer)
        return (self.root / "boards" / "local" / "work.html").read_text(encoding="utf-8")


class _TwoClones(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="v1102-two-clones-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        seed = SurrogateStudio(self.tmp, "seed", plant_marker=False)
        seed.working_list()
        list_rows.write_rows(seed.root / "vault" / "lists" / f"{LIST}.jsonl",
                             [{"item_id": "r1", "item_rank": 1, "item_record": TASK, "item_text": "N1"}])
        for slug in ("alice", "bob"):
            _born(seed.root, slug)
        # Stage the native index support and real shipped view definition. The
        # old fixture had no graph index, so its viewer was unresolved and the
        # page assertions passed only through the fail-open row fallback.
        definition = "work-view-the-shipped-definition-f015f8a74a55.md"
        shutil.copy2(TOOLS.parent / "files" / definition, seed.root / "vault" / "files" / definition)
        local = seed.root / "boards" / "local"
        local.mkdir(parents=True)
        # The product's own ignore text (task f01523e2dd0a: the page commits, this machine's state does not), so a
        # clone's render is the untracked reading surface it would be in a real Studio, and nothing else.
        import importlib.util
        spec = importlib.util.spec_from_file_location("_render_roadmap_two_clones", TOOLS / "tropo-render-roadmap.py")
        renderer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(renderer)
        (local / ".gitignore").write_text(renderer.LOCAL_GITIGNORE, encoding="utf-8")
        seed.build_index()
        (seed.root / ".gitignore").write_text(
            "vault/00-index*\nvault/00-archive-index*\nvault/00-project-tree*\n"
            "vault/events/00-events-index.sqlite*\n", encoding="utf-8")
        # Streams mode, the fourth fixture rule: a cutover marker minted over three
        # COMMITTED evidence records and this Studio's own legacy epoch, bound to a real
        # commit (a planted all-zero baseline is refused in a Git work tree).
        write_evidence(seed.root)
        (seed.root / LEGACY_REL).write_text(legacy_line("00000001", "legacy epoch") + "\n", encoding="utf-8")
        init_repo(seed.root)
        git_run("add", "-A", cwd=seed.root)
        git_run("commit", "-q", "-m", "surrogate studio", cwd=seed.root)
        event_identity.mint_cutover_marker(seed.root, evidence_uids=EVIDENCE_UIDS, enabled_by="fixture")
        (seed.root / "vault" / "events" / "streams").mkdir(parents=True, exist_ok=True)
        (seed.root / "vault" / "events" / "streams" / ".gitkeep").write_text("", encoding="utf-8")
        git_run("add", "-A", cwd=seed.root)
        git_run("commit", "-q", "-m", "streams cutover", cwd=seed.root)
        self.origin = self.tmp / "origin.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(seed.root), str(self.origin)], check=True,
                       capture_output=True, env=_clean_env())
        self.one = Clone(self.origin, self.tmp / "clone-one")
        self.two = Clone(self.origin, self.tmp / "clone-two")

    def row(self, position: dict, item_id: str = "r1") -> dict:
        self.assertEqual(position["outcome"], "found", position)
        rows = [r for r in position["rows"] if r["item_id"] == item_id]
        self.assertEqual(len(rows), 1, position["rows"])
        return rows[0]


class CaseOne(_TwoClones):
    """AC9, case 1: ordinary work changes direction. N2 shows in the other clone whether or not
    the event exists, because both views read the row (Metis 785), so the criterion asserts
    PROVENANCE."""

    def change_direction(self):
        self.one.tool("tropo-list.py", "set", LIST, "r1", "--as", "alice", "--field", "item_text=N2",
                      "--field", "item_why=the plan moved", "--field", f"item_depends_on={DEP}")
        self.one.push("alice: r1 -> N2")
        self.two.pull()

    def test_n2_reaches_the_second_clone(self):
        self.change_direction()
        row = self.row(self.two.position())
        self.assertEqual((row["item_text"], row["item_why"]), ("N2", "the plan moved"))

    def test_missing_viewer_graph_withholds_rows_and_rebuild_restores_them(self):
        self.change_direction()
        graph = self.two.root / "vault" / "00-index.sqlite"
        self.assertTrue(graph.is_file())
        graph.unlink()
        withheld = self.two.page()
        self.assertNotIn("N2", withheld)
        self.assertIn("visibility is unavailable", withheld)
        self.two.rebuild_graph(reconcile=True)
        self.assertIn("N2", self.two.page())

    def test_provenance_present(self):
        self.change_direction()
        source_row = list_rows.read_rows(self.two.root / "vault" / "lists" / f"{LIST}.jsonl")[0]
        row = self.row(self.two.position())
        prov = row["provenance"]
        self.assertEqual(prov["state"], "recorded", f"the change arrived unrecorded: {prov}")
        self.assertEqual(prov["change_id"], source_row["item_change_id"])
        self.assertEqual(prov["author"], "alice")
        self.assertTrue(prov["event"].startswith("evt_"), prov)
        self.assertTrue(prov["time"])
        self.assertTrue(prov["basis"].startswith("write-time:"), prov)
        page = self.two.page()
        self.assertIn("N2", page)
        self.assertIn(prov["event"], page, "the page does not cite the change's event")

    def test_an_unrecorded_change_says_so_in_both_views(self):
        """The provenance line for a change whose event never reached the bus."""
        self.one.tool("tropo-list.py", "set", LIST, "r1", "--as", "alice", "--field", "item_text=N2")
        for stream in (self.one.root / "vault" / "events" / "streams").glob("*.jsonl"):
            stream.write_text("", encoding="utf-8")      # as if the emit never landed
        self.one.push("alice: r1 -> N2, event lost")
        self.two.pull()
        self.assertEqual(self.row(self.two.position())["provenance"]["state"], "unrecorded change")
        self.assertIn("unrecorded change", self.two.page())


class CaseFive(_TwoClones):
    """AC10, case 5: a prepared update goes stale. A record-only judgment scope (today's
    about()) passes the placement and inbox halves and misses the parent ruling."""

    def setUp(self):
        super().setUp()
        # alice reads r1's basis and decides against it: an AGENT basis, current when made.
        self.one.tool("tropo-list.py", "set", LIST, "r1", "--as", "alice", "--field", "item_text=N2")
        read = list_rows.read_rows(self.one.root / "vault" / "lists" / f"{LIST}.jsonl")[0]["item_basis"]
        self.one.tool("tropo-list.py", "set", LIST, "r1", "--as", "alice", "--basis", read,
                      "--field", "item_text=N3")
        self.one.push("alice: r1 -> N3 on what she read")
        self.two.pull()
        self.assertEqual(self.row(self.one.position())["basis_state"], "current")   # the control

    def from_clone_two(self, message: str, gesture) -> None:
        gesture()
        self.two.push(message)
        self.one.pull()

    def test_parent_ruling_marks_stale(self):
        ruling = {}
        self.from_clone_two("bob rules on the project",
                            lambda: ruling.update(self.two.tool("tropo-judgement.py", "ruling", "--as", "bob",
                                                                "--work", PROJECT, "--by", "mike",
                                                                "--words", "Reverse it.").__dict__))
        event_uid = json.loads(ruling["stdout"].strip().splitlines()[-1])["event_uid"]
        row = self.row(self.one.position())
        self.assertEqual(row["basis_state"], "stale", row)
        self.assertTrue(any(event_uid in change for change in row["basis_changes"]),
                        f"the stale mark does not cite the ruling {event_uid}: {row['basis_changes']}")
        page = self.one.page()
        self.assertIn("stale", page)
        self.assertIn(event_uid, page)

    def test_a_placement_of_the_same_record_does_not_mark_it_stale(self):
        def place():
            path = self.two.root / "vault" / "files" / f"{TASK}.md"
            path.write_text(path.read_text(encoding="utf-8").replace(
                "target_release: '1.102.0'", "target_release: '1.103.0'"), encoding="utf-8")
        self.from_clone_two("a placement wave", place)
        self.assertIn("1.103.0", (self.one.root / "vault" / "files" / f"{TASK}.md").read_text())
        self.assertEqual(self.row(self.one.position())["basis_state"], "current")

    def test_a_decision_on_the_inbox_project_does_not_mark_it_stale(self):
        self.from_clone_two("bob decides on the inbox",
                            lambda: self.two.tool("tropo-judgement.py", "decision", "--as", "bob", "--work",
                                                  INBOX, "--call", "triage", "--reason", "routine"))
        self.assertEqual(self.row(self.one.position())["basis_state"], "current")


if __name__ == "__main__":
    unittest.main()
