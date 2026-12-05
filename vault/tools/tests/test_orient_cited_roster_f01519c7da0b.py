"""f01519c7da0b: the plain Orient route lists a project's visible cited records (v1.104 blocker).

Argus A222's ruling (`agents/argus/.tropo-capsule/workspace/a222/ruling-t11-cited-context-on-return.md`):
a returning agent runs plain `tropo-orient.py --task <project-uid>`, and its ONE HOP roster says it is
"complete for this viewer". A project that cites a record (`tropo-project.py cite`, a `refs` relation)
had that record left out, so the claim was false and the cited speaker of the v1.104 return walk was
never shown. The repair lists the task record's own outgoing `refs` relations, the registry alias
`references` included, as nodes with the relation "cited", through the same viewer filter; nothing
else moves (no ranking change, no new index, no change to --packet).

Every case runs the real command line, the Studio's own copy of tropo-orient.py inside a fixture
Studio, because the text path reads the Studio beside its own file and refuses --root. The fixture is
invented: a project that cites a speaker profile, cites a card through the alias, cites one of its own
members, lists a record in a scalar `refs:` field, and cites a record only another principal may see.
Visibility is the real on-disk audience policy (test_b4a_audience_integration's installer, as
test_orient_adoption's BootFixture uses it): records written `extraction_scope: ship` are seen by every
viewer, `argo-reference` records only by the personal group, and re-installing the policy with another
principal as that group's only member takes them away from the viewer.

    python3 -m pytest vault/tools/tests/test_orient_cited_roster_f01519c7da0b.py -q
"""
from __future__ import annotations

import difflib
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
for _entry in (str(TOOLS), str(ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from lib import distiller  # noqa: E402
from lib import viewer_projection as vp  # noqa: E402
from lib.distiller_ranker import SqliteRankIndex  # noqa: E402
from lib.task_circle import SqliteStructuralIndex  # noqa: E402

try:
    from . import test_b4a_audience_integration as auth
    from .git_env import child_env_keeping_telemetry
except ImportError:
    import test_b4a_audience_integration as auth  # noqa: E402
    from git_env import child_env_keeping_telemetry  # noqa: E402

#: The viewer: the personal group's only member until the policy is re-installed. The text path
#: resolves --as through vault/agents/*.md, which this fixture does not write, so it takes the uid.
VIEWER = auth.MIKE_PRINCIPAL_UID
#: The principal the re-installed policy makes the personal group's only member.
OTHER = "12345678"
#: A fixed reference time, so two --packet runs differ only in their request bookkeeping.
RANKING_TIME = "2026-12-01T00:00:00+00:00"

WORK = "abcdc1000000"       # the parent project
PROJECT = "abcdc1000001"    # the project the return visit opens
VENUE = "abcdc1000011"      # a member that the project also cites
ORDER = "abcdc1000012"      # a member
SPEAKER = "abcdc1000021"    # cited with `rel: refs`: the walk's speaker profile
CARD = "abcdc1000022"       # cited through the registry alias `rel: references`
GAUGE = "abcdc1000023"      # listed in the project's scalar `refs:` field
HIDDEN = "abcdc1000031"     # cited, but private to the personal group
ALMANAC = "abcdc1000041"    # a sibling project
ROPEWALK = "abcdc1000051"   # a project with no relation of its own beyond member_of
TALLY = "abcdc1000052"      # its member
GANNETRY = "abcdc1000061"   # a task with no relations at all
SLIPWAY = "abcdc1000071"    # a project with no membership, so it changes no other roster
CITER = "abcdc1000072"      # cites the slipway project: an incoming relation, not the project's citation
DRAFT = "abcdc1000073"      # the slipway project is derived_from it: a relation that is not `refs`
SHELVED = "abcdc1000074"    # cited by the slipway project and archived

HIDDEN_TITLE = "Private fee negotiation"
HIDDEN_CITATION = "  - rel: refs\n    to: abcdc1000031\n    why: The fee we agreed\n"


def _record(root: Path, uid: str, title: str, type_: str, modified: str, *, scope: str = "ship",
            member_of=(), extra: str = "") -> None:
    parents = "".join(f'\n  - "{parent}"' for parent in member_of)
    (root / "vault" / "files" / f"{uid}.md").write_text(
        f"---\nuid: '{uid}'\ntitle: \"{title}\"\ntype: {type_}\nstatus: active\nstate: active\n"
        f"owner: sage\nextraction_scope: {scope}\ncreated: '{modified}'\nmodified: '{modified}'\n"
        + (f"member_of:{parents}\n" if member_of else "") + extra
        + f"---\n\n# {title}\n\nInvented fixture body for {title}.\n", encoding="utf-8")


def _plant(root: Path) -> None:
    _record(root, WORK, "Harbour programme", "project", "2026-11-01")
    _record(root, PROJECT, "Lantern fair", "project", "2026-11-10", member_of=[WORK], extra=(
        f"refs:\n  - {GAUGE}\n"
        "relationships:\n"
        f"  - rel: refs\n    to: {SPEAKER}\n    why: The speaker the fair is built around\n"
        f"  - rel: references\n    to: {CARD}\n"
        f"  - rel: refs\n    to: {VENUE}\n    why: Where the fair is booked\n"
        + HIDDEN_CITATION))
    _record(root, VENUE, "Quayside hall booking page", "document", "2026-11-12", member_of=[PROJECT])
    _record(root, ORDER, "Lantern fair running order", "document", "2026-11-13", member_of=[PROJECT])
    _record(root, SPEAKER, "Speaker profile: Ione Varga", "document", "2026-10-02")
    _record(root, CARD, "Tide-table reference card", "document", "2026-10-03")
    _record(root, GAUGE, "Harbour gauge readings", "document", "2026-10-05")
    _record(root, HIDDEN, HIDDEN_TITLE, "document", "2026-10-04", scope="argo-reference")
    _record(root, ALMANAC, "Winter almanac", "project", "2026-11-05", member_of=[WORK])
    _record(root, ROPEWALK, "Ropewalk quillmark", "project", "2026-11-07", member_of=[WORK])
    _record(root, TALLY, "Quillmark tally sheet", "document", "2026-11-08", member_of=[ROPEWALK])
    _record(root, GANNETRY, "Gannetry skerrow", "task", "2026-11-09")
    _record(root, SLIPWAY, "Slipway repair", "project", "2026-11-06", extra=(
        "relationships:\n"
        f"  - rel: refs\n    to: {SHELVED}\n    why: The earlier survey\n"
        f"  - rel: derived_from\n    to: {DRAFT}\n"))
    _record(root, CITER, "Note about the slipway", "document", "2026-10-06",
            extra=f"refs:\n  - {SLIPWAY}\n")
    _record(root, DRAFT, "Slipway first draft", "document", "2026-10-07")
    _record(root, SHELVED, "Slipway survey of last year", "document", "2026-10-08")
    shelved = root / "vault" / "files" / f"{SHELVED}.md"
    text = shelved.read_text(encoding="utf-8")
    if text.count("status: active\nstate: active\n") != 1:
        raise RuntimeError("fixture: the shelved record's state is not written exactly once")
    shelved.write_text(text.replace("status: active\nstate: active\n", "status: done\nstate: archived\n"),
                       encoding="utf-8")


#: Runs the Studio's copy of tropo-orient.py with its one-hop roster replaced by a refusal, so a
#: --packet run that consulted the roster would fail instead of printing a packet.
_ROSTER_REFUSED = (
    "import importlib.util, sys\n"
    "path = sys.argv[1]\n"
    "spec = importlib.util.spec_from_file_location('orient_roster_refused', path)\n"
    "module = importlib.util.module_from_spec(spec)\n"
    "sys.modules['orient_roster_refused'] = module\n"
    "spec.loader.exec_module(module)\n"
    "def refused(*args, **kwargs):\n"
    "    raise AssertionError('the --packet path consulted the one-hop roster')\n"
    "module._one_hop_roster = refused\n"
    "sys.argv = [path] + sys.argv[2:]\n"
    "raise SystemExit(module.main())\n"
)


class _Studio:
    """One fixture Studio with its own copy of vault/tools, driven through its command line."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="orient-cited-roster-")
        self.root = Path(self._tmp.name).resolve()
        self.tool = self.root / "vault" / "tools" / "tropo-orient.py"
        self.env = child_env_keeping_telemetry(strip=("GIT_", "TROPO_"))
        root = self.root
        (root / "vault" / "files").mkdir(parents=True)
        (root / "vault" / "capsules" / "templates").mkdir(parents=True)
        for name in ("task", "design-brief", "dev-spec"):
            shutil.copy2(TOOLS.parent / "capsules" / f"tropo-{name}.capsule.md", root / "vault" / "capsules")
            shutil.copy2(TOOLS.parent / "capsules" / "templates" / f"{name}.template.md",
                         root / "vault" / "capsules" / "templates")
        (root / ".tropo").mkdir()
        (root / ".tropo" / "studio-identity.md").write_text(
            "---\nstudio_id: abcd1234\nmint_prefix: abcd\nentity_name: Fixture\nminted_by: fixture\n"
            "hq_registered: false\nschema_version: 1\ncreated: 2026-09-13\n---\n", encoding="utf-8")
        (root / "agents" / "sage").mkdir(parents=True)
        (root / "agents" / "sage" / "activate.md").write_text(f"---\nparty_uid: {VIEWER}\n---\n", encoding="utf-8")
        auth._install_on_disk(root, [auth._group(auth.MIKE_GROUP_UID, "personal", members=[VIEWER], owner=VIEWER)],
                              [auth._claim(VIEWER)])
        shutil.copytree(TOOLS, root / "vault" / "tools", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("tests", "__pycache__", "node_modules"))
        _plant(root)
        self.rebuild()

    def cleanup(self) -> None:
        self._tmp.cleanup()

    def _run(self, argv: list) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", *argv], cwd=self.root, env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)

    def rebuild(self) -> None:
        done = self._run([str(self.root / "vault" / "tools" / "tropo-rebuild-index.py"),
                          "--vault-path", str(self.root), "--apply", "--skip-rehydrate"])
        if done.returncode:
            raise RuntimeError("fixture rebuild failed:\n" + done.stdout + done.stderr)

    def orient(self, *args: str) -> subprocess.CompletedProcess:
        return self._run([str(self.tool), *args])

    def orient_without_roster(self, *args: str) -> subprocess.CompletedProcess:
        return self._run(["-c", _ROSTER_REFUSED, str(self.tool), *args])

    def reinstall(self) -> None:
        """Another principal the personal group's only member: the viewer keeps the ship records only."""
        auth._install_on_disk(self.root, [auth._group(auth.MIKE_GROUP_UID, "personal", members=[OTHER], owner=OTHER)],
                              [auth._claim(OTHER), auth._claim(VIEWER)])

    def ranker_order(self, task: str, budget: int = 256) -> list:
        """The governed ranker's own order for `task`, computed here over the fixture's index."""
        index = self.root / "vault" / "00-index.sqlite"
        result = distiller.orient_deterministic(
            task, vp.Viewer(principal_uid=VIEWER), budget,
            projection=vp.ViewerProjection.from_repo_root(self.root),
            circle_index=SqliteStructuralIndex(index, index_as_of="tropo-orient"),
            rank_index=SqliteRankIndex(index))
        if not result.ok:
            raise RuntimeError(f"ranker refused: {result.error}")
        return [item.uid for item in result.value.items]

    def normalized(self, text: str) -> str:
        """The output with the fixture's own tool path named <TOOL>: the only machine-specific bytes."""
        return text.replace(shlex.quote(str(self.tool)), "<TOOL>")


def _one_hop_section(text: str) -> str:
    """The ONE HOP block of a text answer, from its heading to the blank line that closes it."""
    start = text.find("  ONE HOP FROM THIS")
    if start < 0:
        return ""
    end = text.find("\n\n", text.find("\n\n", start) + 2)
    return text[start:end]


def _volatile_free(packet_text: str) -> str:
    """A --packet print with the per-request bookkeeping (request id, start time, duration) blanked."""
    def blank(value):
        if isinstance(value, dict):
            return {key: ("<volatile>" if key in {"request_id", "invoked_at", "duration_seconds"} else blank(item))
                    for key, item in value.items()}
        if isinstance(value, list):
            return [blank(item) for item in value]
        return value
    return json.dumps(blank(json.loads(packet_text)), indent=1, sort_keys=True)


#: One Studio and its captured runs for the whole module: building it costs two index rebuilds.
_CAPTURE: dict = {}


def _capture() -> dict:
    """Builds the Studio once and captures every run the tests read, in the order the states need:
    first with the viewer seeing everything, then after the re-install, then with the hidden
    citation removed from the project and the index rebuilt. A run is kept whatever its exit, so a
    failing run fails its test by assertion rather than erroring every test."""
    if _CAPTURE:
        return _CAPTURE
    studio = _Studio()
    unittest.addModuleCleanup(studio.cleanup)
    runs = {}
    as_viewer = ("--as", VIEWER)
    runs["text"] = studio.orient("--task", PROJECT, *as_viewer)
    runs["json"] = studio.orient("--task", PROJECT, *as_viewer, "--json")
    runs["narrow-text"] = studio.orient("--task", PROJECT, *as_viewer, "--k", "1", "--draw-budget", "1")
    runs["narrow-json"] = studio.orient("--task", PROJECT, *as_viewer, "--k", "1", "--draw-budget", "1", "--json")
    runs["ropewalk"] = studio.orient("--task", ROPEWALK, *as_viewer)
    runs["gannetry"] = studio.orient("--task", GANNETRY, *as_viewer)
    runs["slipway-json"] = studio.orient("--task", SLIPWAY, *as_viewer, "--json")
    packet =("--task", PROJECT, *as_viewer, "--packet", "--ranking-time", RANKING_TIME)
    runs["packet"] = studio.orient(*packet)
    runs["packet-without-roster"] = studio.orient_without_roster(*packet)
    ranked = studio.ranker_order(PROJECT)
    studio.reinstall()
    runs["hidden-text"] = studio.orient("--task", PROJECT, *as_viewer)
    runs["hidden-json"] = studio.orient("--task", PROJECT, *as_viewer, "--json")
    project = studio.root / "vault" / "files" / f"{PROJECT}.md"
    source = project.read_text(encoding="utf-8")
    if source.count(HIDDEN_CITATION) != 1:
        raise RuntimeError("fixture: the hidden citation is not written exactly once")
    project.write_text(source.replace(HIDDEN_CITATION, ""), encoding="utf-8")
    studio.rebuild()
    runs["uncited-text"] = studio.orient("--task", PROJECT, *as_viewer)
    runs["uncited-json"] = studio.orient("--task", PROJECT, *as_viewer, "--json")
    _CAPTURE.update(studio=studio, runs=runs, ranked=ranked)
    return _CAPTURE


class _Captured(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        capture = _capture()
        cls.studio, cls.runs, cls.ranked = capture["studio"], capture["runs"], capture["ranked"]

    def stdout(self, name: str) -> str:
        done = self.runs[name]
        self.assertEqual(0, done.returncode, f"{name} exited {done.returncode}:\n{done.stdout}\n{done.stderr}")
        return done.stdout

    def answer(self, name: str) -> dict:
        answer = json.loads(self.stdout(name))
        self.assertTrue(answer.get("ok"), answer)
        return answer

    def nodes(self, name: str) -> dict:
        """uid -> roster rows, so a uid listed twice shows as two rows."""
        rows: dict = {}
        for node in self.answer(name)["one_hop"]["nodes"]:
            rows.setdefault(node["uid"], []).append(node)
        return rows


class CitedRecordsAreListed(_Captured):
    """The walk's gap: the project's own citation is one hop away and must be in ONE HOP."""

    def assert_cited(self, run: str, uid: str, title: str) -> None:
        rows = self.nodes(run).get(uid, [])
        self.assertEqual(["cited"], [row["relation"] for row in rows],
                         f"{uid} ({title}) is not listed once as cited in the --json roster")
        section = _one_hop_section(self.stdout(run.replace("json", "text")))
        self.assertIn(f"  - {uid}  cited    document · active", section,
                      f"the plain text ONE HOP section does not name {uid} as cited:\n{section}")
        self.assertIn(f"\n      {title}", section)

    def test_the_cited_speaker_is_listed_as_cited(self):
        self.assert_cited("json", SPEAKER, "Speaker profile: Ione Varga")
        rank = self.ranked.index(SPEAKER) + 1
        self.assertEqual(rank, self.nodes("json")[SPEAKER][0]["governed_rank"])
        self.assertIn(f"  - {SPEAKER}  cited    document · active · 2026-10-02 · governed rank {rank}\n",
                      _one_hop_section(self.stdout("text")))

    def test_a_record_cited_through_the_references_alias_is_listed_as_cited(self):
        self.assert_cited("json", CARD, "Tide-table reference card")

    def test_a_record_in_the_scalar_refs_field_is_listed_as_cited(self):
        self.assert_cited("json", GAUGE, "Harbour gauge readings")

    def test_the_cited_speaker_is_listed_when_the_ranked_picture_leaves_it_out(self):
        """The walk's own shape: the speaker is outside the ranked picture (there at k=8 and k=32 of
        a large Studio; here at k=1 of a draw of 1), and ONE HOP still names it."""
        narrow = self.answer("narrow-json")
        self.assertNotIn(SPEAKER, [item["uid"] for item in narrow["items"]],
                         "fixture premise: the narrow run's ranked picture leaves the speaker out")
        self.assertEqual(["cited"], [row["relation"] for row in self.nodes("narrow-json").get(SPEAKER, [])],
                         "the speaker the ranked picture left out is not listed once as cited")
        section = _one_hop_section(self.stdout("narrow-text"))
        self.assertIn(f"  - {SPEAKER}  cited    document · active · 2026-10-02 · unranked (outside the draw)",
                      section)

    def test_the_total_counts_the_cited_records(self):
        answer = self.answer("json")
        self.assertEqual(len(answer["one_hop"]["nodes"]), answer["one_hop"]["total"])
        self.assertIn(f"ONE HOP FROM THIS — all {answer['one_hop']['total']} nodes", self.stdout("text"))
        self.assertTrue({SPEAKER, CARD, GAUGE} <= set(self.nodes("json")),
                        "the roster's total does not include the cited records")


class CitedMeansTheRecordsOwnRefsOnly(_Captured):
    """Talos T123's review slips: widenings of "cited" that passed every other case here."""

    def cited(self) -> set:
        return {uid for uid, rows in self.nodes("slipway-json").items() if rows[0]["relation"] == "cited"}

    def test_a_record_that_cites_the_project_is_not_one_it_cites(self):
        self.assertNotIn(CITER, self.nodes("slipway-json"), "an incoming relation was listed")

    def test_another_declared_relation_is_not_a_citation(self):
        self.assertNotIn(DRAFT, self.cited(), "a derived_from target was listed as cited")

    def test_an_archived_cited_record_is_still_listed_and_marked(self):
        rows = self.nodes("slipway-json").get(SHELVED, [])
        self.assertEqual(["cited"], [row["relation"] for row in rows],
                         "the roster says it is complete, so an archived citation belongs in it")
        self.assertTrue(rows[0]["archived"], rows[0])


class AMemberIsNotListedTwice(_Captured):
    def test_a_cited_member_is_listed_once_as_a_child(self):
        self.assertEqual(["child"], [row["relation"] for row in self.nodes("json").get(VENUE, [])],
                         "the cited member is not listed exactly once, as the member it is")
        section = _one_hop_section(self.stdout("text"))
        self.assertEqual(1, section.count(f"  - {VENUE}  "), section)
        self.assertIn(f"  - {VENUE}  child    document", section)

    def test_no_uid_is_listed_twice(self):
        doubled = {uid: rows for uid, rows in self.nodes("json").items() if len(rows) > 1}
        self.assertEqual({}, doubled)


class AHiddenCitationIsNeverNamed(_Captured):
    """A cited record the viewer may not see is never named, and changes nothing observable."""

    def test_the_viewer_who_may_see_it_finds_it_cited(self):
        """Premise: before the re-install the private record is indexed, cited and named, so its
        absence afterwards is the audience rule and not an accident of the fixture."""
        self.assertEqual(["cited"], [row["relation"] for row in self.nodes("json").get(HIDDEN, [])],
                         "fixture premise: before the re-install the private cited record is listed as cited")

    def test_after_the_reinstall_it_is_named_nowhere(self):
        for run in ("hidden-text", "hidden-json"):
            output = self.stdout(run)
            self.assertNotIn(HIDDEN, output, f"{run} names the hidden uid")
            self.assertNotIn(HIDDEN_TITLE, output, f"{run} names the hidden title")
        roster = self.answer("hidden-json")["one_hop"]
        self.assertEqual(roster["total"], len(roster["nodes"]))
        self.assertEqual({"nodes", "total"}, set(roster), "a count or marker would make the hidden citation observable")
        self.assertIn(SPEAKER, {node["uid"] for node in roster["nodes"]},
                      "the visible cited speaker is not in the roster after the re-install")

    def test_after_the_reinstall_the_answer_is_byte_identical_without_the_citation(self):
        """The same Studio with the hidden citation removed from the project prints the same bytes."""
        for cited, uncited in (("hidden-text", "uncited-text"), ("hidden-json", "uncited-json")):
            with_citation, without_citation = self.stdout(cited), self.stdout(uncited)
            self.assertEqual(without_citation, with_citation, "".join(difflib.unified_diff(
                without_citation.splitlines(True), with_citation.splitlines(True), "without", "with")))


class NoRelationsPrintsAsToday(_Captured):
    """Records with no refs relation print, byte for byte, what the unchanged tool printed
    (fb9b232c9, captured from this fixture with the fixture's tool path named <TOOL>)."""

    def assert_unchanged(self, run: str, expected: str) -> None:
        actual = self.studio.normalized(self.stdout(run))
        self.assertEqual(expected, actual, "".join(difflib.unified_diff(
            expected.splitlines(True), actual.splitlines(True), "today", "now")))

    def test_a_project_with_members_and_no_citation(self):
        self.assert_unchanged("ropewalk", ROPEWALK_TODAY)

    def test_a_task_with_no_relations_at_all(self):
        self.assert_unchanged("gannetry", GANNETRY_TODAY)


class PacketIsUnchanged(_Captured):
    def test_the_packet_path_never_consults_the_roster(self):
        """The --packet print is the same packet when the roster refuses to run, so nothing the
        roster lists can reach it."""
        normal = _volatile_free(self.stdout("packet"))
        refused = self.runs["packet-without-roster"]
        self.assertEqual(0, refused.returncode, refused.stdout + refused.stderr)
        self.assertEqual(normal, _volatile_free(refused.stdout), "".join(difflib.unified_diff(
            normal.splitlines(True), _volatile_free(refused.stdout).splitlines(True), "packet", "without roster")))
        self.assertNotIn('"one_hop"', self.stdout("packet"))


class RankingIsUnchanged(_Captured):
    def test_the_picture_is_the_governed_rankers_order(self):
        answer = self.answer("json")
        self.assertEqual(self.ranked[:answer["k"]], [item["uid"] for item in answer["items"]])
        self.assertEqual(len(self.ranked), answer["ranked_total"])

    def test_every_roster_row_discloses_the_rankers_own_rank(self):
        answer = self.answer("json")
        expected = {uid: n for n, uid in enumerate(self.ranked, 1)}
        for node in answer["one_hop"]["nodes"]:
            self.assertEqual(expected.get(node["uid"]), node["governed_rank"], node)


#: What the unchanged tool (fb9b232c9) printed for the fixture's project with no citation.
ROPEWALK_TODAY = """
  WHERE THIS STANDS — Ropewalk quillmark
  abcdc1000051

  Optional model-assisted reading
  Model-assisted reading may help select relevant passages from these 8 readable source(s). Preview availability, exact documents and estimated cost first; a model runs only after you approve.
  Preview: python3 <TOOL> --as 7b921d17 --read --json --task abcdc1000051 --k 8 --body-budget 400000

  drew up to 256 candidates, ranked 10, showing top 8 — deterministic tiers only — 0 model calls
  orientation evidence only — selecting evidence does not answer the caller's task

  8 documents make up the picture, best first.

   1. Quillmark tally sheet
      document  ·  active  ·  2026-11-08  ·  sits inside it · 1 hop away
      vault/files/abcdc1000052.md

   2. Harbour programme
      project  ·  active  ·  2026-11-01  ·  sits directly under it · 1 hop away
      vault/files/abcdc1000000.md

   3. Quayside hall booking page
      document  ·  active  ·  2026-11-12  ·  reachable through the graph · 3 hops away
      vault/files/abcdc1000011.md

   4. Speaker profile: Ione Varga
      document  ·  active  ·  2026-10-02  ·  reachable through the graph · 3 hops away
      vault/files/abcdc1000021.md

   5. Tide-table reference card
      document  ·  active  ·  2026-10-03  ·  reachable through the graph · 3 hops away
      vault/files/abcdc1000022.md

   6. Harbour gauge readings
      document  ·  active  ·  2026-10-05  ·  reachable through the graph · 3 hops away
      vault/files/abcdc1000023.md

   7. Lantern fair
      project  ·  active  ·  2026-11-10  ·  another document of the same kind · 2 hops away
      vault/files/abcdc1000001.md

   8. Lantern fair running order
      document  ·  active  ·  2026-11-13  ·  reachable through the graph · 3 hops away
      vault/files/abcdc1000012.md

  ONE HOP FROM THIS — all 4 nodes, complete for this viewer and
  newest first, with governed rank disclosed when drawn.
  The ranked picture above is a selection; this is the whole neighbourhood this viewer may see.

  - abcdc1000001  sibling  project · active · 2026-11-10 · governed rank 7
      Lantern fair
  - abcdc1000052  child    document · active · 2026-11-08 · governed rank 1
      Quillmark tally sheet
  - abcdc1000041  sibling  project · active · 2026-11-05 · governed rank 10
      Winter almanac
  - abcdc1000000  parent   project · active · 2026-11-01 · governed rank 2
      Harbour programme


  WORKING-LIST ROWS POINTING HERE — working lists on this clone, as --as may see them
  none: no unfinished row on a working list you may see points here

  KEYWORD HITS — deterministic, unranked. 1 rows
  match the task's own words; showing 1.
  terms: quillmark, ropewalk

  - abcdc1000052  document · active · 2026-11-08 · governed rank 1  (quillmark)
      Quillmark tally sheet

  This says where to look and why. It does not say what they say —
  that is Stage C, and it runs on --read. Checkpoint 5e6652ac.

"""

#: What the unchanged tool (fb9b232c9) printed for the fixture's task with no relations at all.
GANNETRY_TODAY = """
  WHERE THIS STANDS — Gannetry skerrow
  abcdc1000061
  drew up to 256 candidates, ranked 0, showing top 0 — deterministic tiers only — 0 model calls
  orientation evidence only — selecting evidence does not answer the caller's task

  0 documents make up the picture, best first.


  WORKING-LIST ROWS POINTING HERE — working lists on this clone, as --as may see them
  none: no unfinished row on a working list you may see points here

  KEYWORD HITS — deterministic, unranked. 0 rows
  match the task's own words; showing 0.
  terms: gannetry, skerrow


  This says where to look and why. It does not say what they say —
  that is Stage C, and it runs on --read. Checkpoint 5e6652ac.

"""


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
