#!/usr/bin/env python3
"""B5 (f015b9d7b01d, locked 2026-11-30, run f01555182b8d): a project's own material ranks first when an agent opens the
project, the index keeps every VERIFIED membership edge, and orient says when an original is not on this machine.

One module for the spec's acceptance criteria AC1 and AC3 to AC7 (AC2 is a peer-review run on this Studio's real index).
The criteria's verify commands select by `-k ac1`, `-k ac3` and so on, so every test's name carries its criterion's tag
and nothing else's.

What these tests drive, and why it is the real thing:

* AC1, AC4, AC6 run the production orient pipeline, `distiller.orient_deterministic`: the same function `tropo-orient.py`'s
  `orient()` calls, over a viewer projection, a circle index and a rank index planted from one graph. The assertion that
  orient adds no post-sort of its own reads the real `orient()` source.
* AC3 drives the real SQLite build, `build_sqlite_index`, through the mounted-content fixture the old pinned test used, and
  reads the real `edges` and `index_observations` tables and the rebuild's own report.
* AC5 drives orient's real marking helpers and its real text renderer.
* AC7 applies each mutation to a THROWAWAY COPY of the tools, runs the named tests there, and requires them to fail by
  assertion, then to pass again on the unmutated copy.
"""
from __future__ import annotations

import ast
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
for _p in (str(ROOT), str(TOOLS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import lib.distiller_ranker as dr  # noqa: E402
import lib.task_circle as tc  # noqa: E402
from vault.tools.tests import test_distiller as td  # noqa: E402
from vault.tools.tests import test_mounted_content_phase2 as mc  # noqa: E402


def _load_orient():
    spec = importlib.util.spec_from_file_location("orient_b5_under_test", TOOLS / "tropo-orient.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["orient_b5_under_test"] = module        # dataclasses with deferred annotations resolve their module here
    spec.loader.exec_module(module)
    return module


orient = _load_orient()

# --------------------------------------------------------------------------- the AC1 graph
# A project P with three direct members (a note, a document, an imported file whose original is present), and
# non-members reachable from it at distance 1 to 4: the capsule that governs it, its parent project, a sibling project,
# a pipeline that references it, and a chain of machinery behind the capsule. Machinery is well connected on purpose: every
# filler task points at it, so a ranker that weighs layer and inbound edges puts it first unless the project tier applies.
P = "b5000001"
NOTE, DOC, FILE = "b5000011", "b5000012", "b5000013"
MEMBERS = (NOTE, DOC, FILE)
CAPSULE, PARENT, SIBLING, PIPELINE = "b5000020", "b5000021", "b5000022", "b5000023"
PLAYBOOK, TOOL, HUB = "b5000030", "b5000031", "b5000032"
FILLERS = tuple(f"b50000{n}" for n in range(40, 46))
NON_MEMBERS = (CAPSULE, PARENT, SIBLING, PIPELINE, PLAYBOOK, TOOL, HUB)


def build_graph(roots, *, target_type="project", hidden_member=False):
    fx = td._OrientFixture(roots)
    team, os_ = td.TEAM, td.OS
    fx.node(P, team, type_=target_type, status="active", state="active")
    fx.node(NOTE, team, type_="note", status="active", state="active")
    fx.node(DOC, team, type_="document", status="active", state="active")
    fx.node(FILE, team, type_="external-artifact", status="active", state="active")
    fx.node(CAPSULE, os_, type_="capsule-definition", status="locked", state="locked")
    fx.node(PARENT, team, type_="project", status="active", state="active")
    fx.node(SIBLING, team, type_="project", status="active", state="active")
    fx.node(PIPELINE, team, type_="pipeline", status="active", state="active")
    fx.node(PLAYBOOK, os_, type_="playbook", status="active", state="active")
    fx.node(TOOL, os_, type_="tool", status="active", state="active")
    fx.node(HUB, os_, type_="subsystem-hub", status="locked", state="locked")
    for uid in FILLERS:
        fx.node(uid, os_, type_="task", status="active", state="active")
    for member in MEMBERS:
        fx.rel(member, P, "member_of")
    fx.rel(P, CAPSULE, "governed_by")
    fx.rel(P, PARENT, "member_of")
    fx.rel(SIBLING, PARENT, "member_of")
    fx.rel(PIPELINE, P, "refs")
    fx.rel(CAPSULE, PLAYBOOK, "refs")
    fx.rel(PLAYBOOK, TOOL, "refs")
    fx.rel(CAPSULE, HUB, "refs")
    for uid in FILLERS:
        for target in (CAPSULE, PLAYBOOK, TOOL, HUB):
            fx.rel(uid, target, "refs")
    if hidden_member:
        fx.node("b5000014", td.PRIV_BOB, type_="note", status="active", state="active")      # bob's private segment
        fx.rel("b5000014", P, "member_of")
    return fx


def run_pipeline(fx, target=P, viewer=None, budget=256):
    result = td.orient_deterministic(
        target, viewer or td.alice(), budget,
        projection=fx.projection(), circle_index=fx.circle_index(), rank_index=fx.rank_index(),
    )
    assert result.ok, getattr(result, "error", None)
    return list(result.value.items)


class _Roots(unittest.TestCase):
    def setUp(self):
        self.roots = td._RootFactory()
        self.addCleanup(self.roots.cleanup)


# =========================================================================== #
# AC1: members first, in the ranker's own order, with no post-sort in orient   #
# =========================================================================== #
class AC1ProjectMembersFirst(_Roots):
    def test_ac1_fixture_reaches_every_member_and_every_non_member(self):
        """Not vacuous: everything planted is in the picture, so the ordering test measures rank, not absence."""
        uids = [i.uid for i in run_pipeline(build_graph(self.roots))]
        for uid in MEMBERS + NON_MEMBERS:
            self.assertIn(uid, uids, f"{uid} never entered the picture: {uids}")

    def test_ac1_the_first_three_items_are_exactly_the_member_set(self):
        uids = [i.uid for i in run_pipeline(build_graph(self.roots))]
        self.assertEqual(set(MEMBERS), set(uids[:3]), f"a non-member outranks a member: {uids}")

    def test_ac1_members_keep_the_rankers_own_order_among_themselves(self):
        items = run_pipeline(build_graph(self.roots))[:3]
        by_ranker = sorted(items, key=lambda i: (-i.ranked_member.score, i.uid))
        self.assertEqual([i.uid for i in by_ranker], [i.uid for i in items],
                         "the tier reordered members among themselves: inside a tier the order is the ranker's own")

    def test_ac1_non_members_keep_the_rankers_own_order_among_themselves(self):
        items = run_pipeline(build_graph(self.roots))[3:]
        by_ranker = sorted(items, key=lambda i: (-i.ranked_member.score, i.uid))
        self.assertEqual([i.uid for i in by_ranker], [i.uid for i in items])

    def test_ac1_each_member_is_labelled_member_of_child_and_no_other_item_is(self):
        labels = {i.uid: i.circle_member.relation for i in run_pipeline(build_graph(self.roots))}
        for member in MEMBERS:
            self.assertEqual(tc.REL_MEMBER_CHILD, labels[member])
        self.assertEqual(set(MEMBERS), {u for u, r in labels.items() if r == tc.REL_MEMBER_CHILD})

    def test_ac1_a_member_that_is_also_a_reference_keeps_the_stronger_label(self):
        """governed_by > ref > member_of-parent > member_of-child > neighbor: the label of the strongest relation wins."""
        fx = build_graph(self.roots)
        fx.rel(P, NOTE, "refs")                                  # the project references one of its own members
        labels = {i.uid: i.circle_member.relation for i in run_pipeline(fx)}
        self.assertEqual(tc.REL_REF, labels[NOTE])
        self.assertEqual(tc.REL_MEMBER_CHILD, labels[DOC])

    def test_ac1_the_relation_priority_puts_member_of_child_between_parent_and_ancestor(self):
        pri = tc._REL_PRIORITY
        self.assertLess(pri[tc.REL_MEMBER_PARENT], pri[tc.REL_MEMBER_CHILD])
        self.assertLess(pri[tc.REL_MEMBER_CHILD], pri[tc.REL_NEIGHBOR])
        self.assertEqual(tc.REL_MEMBER_CHILD, dr.PROJECT_MEMBER_RELATION, "the ranker and the circle must name the same relation")

    def test_ac1_the_audit_surface_names_the_member_tier_and_the_weights_are_untouched(self):
        fx = build_graph(self.roots)
        circle = td.draw_circle(P, td.alice(), 256, projection=fx.projection(), index=fx.circle_index())
        ranked = td.rank_circle(circle.value, P, td.alice(), projection=fx.projection(), index=fx.rank_index()).value
        audit = json.loads(ranked.canonical())
        self.assertEqual(dr.PROJECT_MEMBER_TIER, audit["member_tier"]["rule"])
        self.assertEqual(set(MEMBERS), set(audit["member_tier"]["members"]))
        self.assertEqual(dr.DEFAULT_WEIGHTS, ranked.weights, "the tier is not a weight: effective weights are unchanged")
        for m in ranked.members:                                  # breakdown . weights == score still holds
            self.assertAlmostEqual(sum(getattr(ranked.weights, n) * getattr(m.breakdown, n) for n in dr.FEATURE_NAMES), m.score, places=9)

    def test_ac1_orient_applies_no_post_sort_of_its_own(self):
        """4883fa94 AC1: what the ranker ordered is what orient displays. Read the real `orient()` source."""
        tree = ast.parse((TOOLS / "tropo-orient.py").read_text(encoding="utf-8"))
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "orient")
        sorters = [ast.unparse(c)[:70] for c in ast.walk(fn) if isinstance(c, ast.Call)
                   and ((isinstance(c.func, ast.Name) and c.func.id == "sorted") or (isinstance(c.func, ast.Attribute) and c.func.attr == "sort"))]
        self.assertEqual([], sorters, f"orient() sorts what the ranker ordered: {sorters}")


# =========================================================================== #
# AC3: membership by proof, four cases tested separately                        #
# =========================================================================== #
class AC3MembershipByProof(unittest.TestCase):
    MOUNT, OTHER = "f3000001", "f3000002"
    TARGET, MEMBER = "a3000001", "a3000010"

    def scenario(self, *, mount_state="adopted", target_mount=None, target_relpath="work", provenance=True,
                 availability="unavailable", extra_relations=False, member_relpath="work/a.docx", original_text=None):
        fx = mc.MountedFixture()
        self.addCleanup(fx.close)
        cloud = fx.root / "cloud"
        (cloud / "work").mkdir(parents=True)                      # the mount's folder is here; the ORIGINAL file is not
        fx.add_mount(self.MOUNT, cloud)
        fx.mounts[self.MOUNT]["state"] = mount_state
        other = fx.root / "other-cloud"
        (other / "work").mkdir(parents=True)
        fx.add_mount(self.OTHER, other)
        fx.mounts[self.MOUNT]["state"] = mount_state
        fx.write_registry()
        fx.add_record(self.TARGET, target_mount or self.MOUNT, target_relpath, title="work", record_type="project")
        member = fx.add_record(self.MEMBER, self.MOUNT, member_relpath, title=Path(member_relpath).name, availability=availability)
        if original_text is not None:
            (cloud / member_relpath).write_text(original_text, encoding="utf-8")   # the original IS on disk, though the record says offline
        member["member_of"] = [self.TARGET]
        if provenance:
            member["source_hash"] = "ab" * 32
        if extra_relations:
            member["refs"] = [self.TARGET]
            member["governed_by"] = ["8dd772a0"]
        return fx

    def build(self, fx):
        report = io.StringIO()
        with contextlib.redirect_stderr(report):
            fx.build()
        return report.getvalue()

    def edges_from(self, fx, uid):
        with sqlite3.connect(fx.root / "vault/00-index.sqlite") as con:
            return sorted(con.execute("SELECT rel, dst_uid FROM edges WHERE src_uid=?", (uid,)).fetchall())

    def observations_of(self, fx, uid):
        with sqlite3.connect(fx.root / "vault/00-index.sqlite") as con:
            return sorted(r[0] for r in con.execute("SELECT kind FROM index_observations WHERE src_uid=?", (uid,)).fetchall())

    # (a) OFFLINE WITH RETAINED PROOF ------------------------------------------------------------------------------
    def test_ac3_a_offline_with_retained_proof_keeps_member_of_and_nothing_else(self):
        fx = self.scenario(extra_relations=True)
        report = self.build(fx)
        self.assertEqual([("member_of", self.TARGET)], self.edges_from(fx, self.MEMBER),
                         "one member_of edge, and every other relation (refs, governed_by) still dropped")
        self.assertEqual("", fx.body(self.MEMBER), "no body is ever recovered from an unavailable source")
        self.assertEqual([], self.observations_of(fx, self.MEMBER), "an offline record keeps no source-derived observation")
        self.assertIn("1 record(s) keep their member_of edge", report, "the rebuild must count the offline members it kept")

    def test_ac3_a_a_record_that_declares_itself_offline_never_has_its_body_read_even_when_the_file_is_here(self):
        """A record can say `unavailable` while its original sits on this machine's disk (a label stamped elsewhere). The
        label decides: the edge is kept by proof, and the file's text is never indexed. Body text arrives only through an
        AVAILABLE source, which is what makes the empty body a property of the branch and not of the fixture."""
        fx = self.scenario(member_relpath="work/a.md", original_text="OFFLINE-RECORD BODY WORDS xyzzyplugh")
        self.assertTrue((fx.root / "cloud" / "work" / "a.md").is_file(), "premise: the original is on disk")
        self.build(fx)
        self.assertEqual([("member_of", self.TARGET)], self.edges_from(fx, self.MEMBER))
        self.assertEqual("", fx.body(self.MEMBER))
        self.assertEqual([], fx.content_search("xyzzyplugh"), "the text of an offline record's file is searchable nowhere")

    # (a') OFFLINE WITHOUT PROOF: each fixture fails exactly one condition ----------------------------------------------
    def test_ac3_a_prime_a_mount_that_is_not_adopted_gets_no_edge_and_is_named(self):
        fx = self.scenario(mount_state="paused")
        report = self.build(fx)
        self.assertEqual([], self.edges_from(fx, self.MEMBER))
        self.assertIn("UNVERIFIED", report)
        self.assertIn(self.MEMBER, report)
        self.assertIn("(i)", report, "the report names the condition it failed")

    def test_ac3_a_prime_a_target_from_another_mount_gets_no_edge_and_is_named(self):
        fx = self.scenario(target_mount=self.OTHER)
        report = self.build(fx)
        self.assertEqual([], self.edges_from(fx, self.MEMBER))
        self.assertIn("(ii)", report)
        self.assertIn(self.MEMBER, report)

    def test_ac3_a_prime_a_target_that_is_not_the_parent_folder_gets_no_edge_and_is_named(self):
        fx = self.scenario(target_relpath="elsewhere")
        report = self.build(fx)
        self.assertEqual([], self.edges_from(fx, self.MEMBER))
        self.assertIn("(ii)", report)

    def test_ac3_a_prime_a_record_without_the_importers_provenance_gets_no_edge_and_is_named(self):
        fx = self.scenario(provenance=False)
        report = self.build(fx)
        self.assertEqual([], self.edges_from(fx, self.MEMBER))
        self.assertIn("(iii)", report)

    # (b) UNTRUSTED ---------------------------------------------------------------------------------------------------
    def test_ac3_b_untrusted_gets_no_edge_at_all_keeps_its_observation_and_is_named(self):
        """A record that declares itself available while its mount is not adopted has provenance nobody verified:
        no edge, member_of included, the inspectable observation kept, and the rebuild names it."""
        fx = self.scenario(mount_state="paused", availability="available")
        report = self.build(fx)
        self.assertEqual([], self.edges_from(fx, self.MEMBER), "an untrusted claim makes no edge, member_of included")
        self.assertIn("mounted-source-provenance-invalid", self.observations_of(fx, self.MEMBER))
        self.assertIn("untrusted mounted source", report)
        self.assertIn(self.MEMBER, report)
        self.assertEqual("", fx.body(self.MEMBER))

    # the other half of the same table: a record whose source IS here keeps every edge it always had -----------------
    def test_ac3_a_record_whose_source_is_available_is_unchanged(self):
        fx = self.scenario(availability="available")
        (fx.root / "cloud" / "work" / "a.docx").write_bytes(b"not text")      # an opaque original, present
        self.build(fx)
        self.assertIn(("member_of", self.TARGET), self.edges_from(fx, self.MEMBER))

    # (c) ACCESS-HIDDEN is decided by the viewer projection: see AC4 -------------------------------------------------

    # the Studio-wide counts, on this Studio's own rebuilt corpus ----------------------------------------------------
    def test_ac3_studio_wide_counts_on_the_measured_corpus(self):
        index = ROOT / "vault" / "00-index.jsonl"
        if not index.is_file() or not (ROOT / ".tropo-studio" / "folder-mounts.json").is_file():
            self.skipTest("this Studio has no index or no mount registry: the Studio-wide check measures nothing here")
        records = []
        for line in index.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                records.append(json.loads(line))
            except ValueError:
                pass
        measured = [r for r in records if r.get("uid") == "f5aa7745"]
        if not measured:
            self.skipTest("the measured corpus (record f5aa7745) is not in this Studio: a SKIP validates nothing")
        catalog = mc.rebuild._MountedSourceCatalog(ROOT, records)
        bodies = 0
        for rec in records:
            if rec.get("mount_uid"):
                status = catalog.source(rec).get("status")
                _e, _edges, fts, _o = mc.rebuild._record_to_derived_rows(rec, ROOT / "vault" / "files", catalog=catalog)
                if status in ("unavailable", "untrusted") and fts[2]:
                    bodies += 1
        m = catalog.membership
        self.assertEqual(95, len(m["kept"]), "offline records that keep their member_of edge")
        self.assertEqual(["f5aa7745"], sorted(m["unverified"]), "the one offline record whose membership is unverified")
        self.assertEqual(3, len(m["untrusted"]), "the untrusted notes")
        self.assertEqual(0, bodies, "no unavailable or untrusted source contributes body text")


# =========================================================================== #
# AC4: a member the viewer may not see stays absent                              #
# =========================================================================== #
class AC4HiddenMemberStaysAbsent(_Roots):
    HIDDEN = "b5000014"

    def test_ac4_a_member_outside_the_viewers_audience_is_absent_from_the_items(self):
        uids = [i.uid for i in run_pipeline(build_graph(self.roots, hidden_member=True), viewer=td.alice())]
        self.assertNotIn(self.HIDDEN, uids)
        self.assertEqual(set(MEMBERS), set(uids[:3]), "the visible members still lead")

    def test_ac4_the_same_member_is_present_for_the_viewer_who_may_see_it(self):
        uids = [i.uid for i in run_pipeline(build_graph(self.roots, hidden_member=True), viewer=td.bob())]
        self.assertIn(self.HIDDEN, uids, "premise: the member exists, so its absence for alice is the audience rule and not an accident")

    def test_ac4_the_one_hop_roster_drops_it_uncounted(self):
        records = {
            P: {"uid": P, "type": "project", "title": "P", "member_of": []},
            NOTE: {"uid": NOTE, "type": "note", "title": "visible", "member_of": [P], "modified": "2026-11-29"},
            self.HIDDEN: {"uid": self.HIDDEN, "type": "note", "title": "hidden", "member_of": [P], "modified": "2026-11-28"},
        }
        with mock.patch.object(orient, "_all_records", lambda: records), mock.patch.object(orient, "_records", lambda: records):
            # `visible` is the adapter's contract: it takes the set of uids and returns the subset the viewer may see
            roster = orient._one_hop_roster(P, {}, visible=lambda uids: {u for u in uids if u != self.HIDDEN})
        self.assertEqual([NOTE], [n["uid"] for n in roster["nodes"]])
        self.assertEqual(1, roster["total"], "a node the viewer may not see is dropped uncounted")


# =========================================================================== #
# AC5: a member whose original is not on this machine says so                     #
# =========================================================================== #
class AC5MissingOriginalsAreMarked(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="b5-ac5-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, True))
        self.present = self.tmp / "here.docx"
        self.present.write_bytes(b"x")

    def rec(self, **kw):
        return {"uid": "a5000001", "type": "external-artifact", **kw}

    def test_ac5_an_absolute_original_that_is_absent_is_marked(self):
        self.assertEqual(orient.ORIGINAL_NOT_HERE, orient._original_mark(self.rec(source_path=str(self.tmp / "gone.docx"))))

    def test_ac5_an_absolute_original_that_is_present_carries_no_mark(self):
        self.assertIsNone(orient._original_mark(self.rec(source_path=str(self.present))))

    def test_ac5_a_relative_original_is_resolved_against_the_studio_root(self):
        with mock.patch.object(orient, "ROOT", self.tmp):
            self.assertIsNone(orient._original_mark(self.rec(source_path="here.docx")))
            self.assertEqual(orient.ORIGINAL_NOT_HERE, orient._original_mark(self.rec(source_path="gone.docx")))

    def test_ac5_the_other_recorded_pointer_is_used_when_there_is_no_source_path(self):
        self.assertEqual(orient.ORIGINAL_NOT_HERE, orient._original_mark(self.rec(original_path=str(self.tmp / "gone.docx"))))

    def test_ac5_only_imported_files_are_marked_and_a_record_with_no_pointer_makes_no_claim(self):
        self.assertIsNone(orient._original_mark({"uid": "a5000002", "type": "note", "source_path": str(self.tmp / "gone.docx")}))
        self.assertIsNone(orient._original_mark(self.rec()))

    def test_ac5_a_path_that_cannot_be_checked_is_never_called_present_or_absent(self):
        with mock.patch.object(orient.os, "stat", side_effect=PermissionError(13, "denied")):
            self.assertEqual(orient.ORIGINAL_UNCHECKED, orient._original_mark(self.rec(source_path=str(self.present))))

    def test_ac5_the_mark_is_added_only_when_there_is_one_and_a_member_is_labelled_how_it_was_verified(self):
        absent = orient._with_original_mark({"uid": "a5000001"}, self.rec(source_path=str(self.tmp / "gone.docx")), member=True)
        self.assertEqual("not on this machine", absent["original"])
        self.assertEqual(orient.OFFLINE_MEMBERSHIP_LABEL, absent["membership"])
        non_member = orient._with_original_mark({"uid": "a5000001"}, self.rec(source_path=str(self.tmp / "gone.docx")), member=False)
        self.assertNotIn("membership", non_member)
        here = orient._with_original_mark({"uid": "a5000001"}, self.rec(source_path=str(self.present)), member=True)
        self.assertEqual({"uid": "a5000001"}, here, "a present original leaves the item byte-identical: no key at all")

    def test_ac5_the_one_hop_roster_marks_an_absent_original_and_not_a_present_one(self):
        records = {
            P: {"uid": P, "type": "project", "title": "P", "member_of": []},
            "a5000001": {"uid": "a5000001", "type": "external-artifact", "title": "gone.docx", "member_of": [P],
                         "source_path": str(self.tmp / "gone.docx"), "modified": "2026-11-29"},
            "a5000002": {"uid": "a5000002", "type": "external-artifact", "title": "here.docx", "member_of": [P],
                         "source_path": str(self.present), "modified": "2026-11-28"},
        }
        with mock.patch.object(orient, "_all_records", lambda: records), mock.patch.object(orient, "_records", lambda: records):
            nodes = {n["uid"]: n for n in orient._one_hop_roster(P, {})["nodes"]}
        self.assertEqual("not on this machine", nodes["a5000001"]["original"])
        self.assertNotIn("original", nodes["a5000002"])

    def test_ac5_the_text_output_says_it_and_a_present_original_gets_no_line(self):
        def item(uid, **kw):
            return {"uid": uid, "title": uid, "type": "external-artifact", "status": "active", "modified": "2026-11-29",
                    "why": "sits inside it · 1 hop away", "stale": False, **kw}
        answer = {"ok": True, "task": P, "task_title": "P", "items": [
            item("a5000001", original="not on this machine", membership=orient.OFFLINE_MEMBERSHIP_LABEL), item("a5000002")],
            "one_hop": {"nodes": [{"uid": "a5000001", "relation": "child", "type": "external-artifact", "status": "active",
                                   "modified": "2026-11-29", "title": "gone", "archived": False, "governed_rank": 1,
                                   "catalog_age_days": None, "original": "not on this machine"}], "total": 1}}
        text = orient.render_text(answer)
        self.assertIn("original not on this machine", text)
        self.assertIn(orient.OFFLINE_MEMBERSHIP_LABEL, text)
        self.assertEqual(2, text.count("original not on this machine"), "once for the item, once for the roster row")
        self.assertNotIn("a5000002  ", text.split("original not on this machine")[0].rsplit("a5000002", 1)[-1], "the present original is unmarked")


# =========================================================================== #
# AC6: a non-project target is unchanged                                         #
# =========================================================================== #
class AC6NonProjectTargetsUnchanged(_Roots):
    def test_ac6_a_task_target_over_the_same_graph_ranks_by_score_alone(self):
        """The members are labelled member_of-child for a task too (a fact about the graph), but no tier applies: the order is
        exactly score-descending, uid-ascending, with the members wherever their scores put them."""
        items = run_pipeline(build_graph(self.roots, target_type="task"))
        self.assertEqual([i.uid for i in sorted(items, key=lambda i: (-i.ranked_member.score, i.uid))], [i.uid for i in items])
        self.assertNotEqual(set(MEMBERS), {i.uid for i in items[:3]},
                            "premise: on this graph a score-only ranking does NOT put the members first, so the test can tell a tier from none")

    def test_ac6_a_task_target_emits_no_member_tier_and_default_weights(self):
        fx = build_graph(self.roots, target_type="task")
        circle = td.draw_circle(P, td.alice(), 256, projection=fx.projection(), index=fx.circle_index())
        ranked = td.rank_circle(circle.value, P, td.alice(), projection=fx.projection(), index=fx.rank_index()).value
        self.assertNotIn("member_tier", json.loads(ranked.canonical()))
        self.assertNotIsInstance(ranked, dr.ProjectRankedCircle)

    def test_ac6_the_effective_weights_of_every_other_type_are_exactly_todays(self):
        for target_type in ("task", "note", "document", "dev-spec", "design-brief", "release-plan", "decision", "pipeline", "capsule-definition"):
            with self.subTest(target_type=target_type):
                weights, tilt = dr.apply_task_tilt(dr.DEFAULT_WEIGHTS, target_type)
                expected_tilt = dr.task_tilt_kind(target_type)
                self.assertEqual(expected_tilt, tilt)
                self.assertNotIn(target_type, dr.PROJECT_TIER_TASK_TYPES)

    def test_ac6_the_project_tier_is_the_only_thing_a_project_target_changes(self):
        """A project target's weights are today's; its tilt label names the tier (Argus's B5 verdict, finding 2: it said `none`, which
        reads as "nothing was applied"). The ranker's own neutral test moved to a type that really has no tilt."""
        weights, tilt = dr.apply_task_tilt(dr.DEFAULT_WEIGHTS, "project")
        self.assertEqual(dr.DEFAULT_WEIGHTS, weights)
        self.assertEqual(dr.PROJECT_MEMBER_TIER, tilt)

    def test_ac6_three_real_task_targets_rank_by_score_alone_when_the_index_is_here(self):
        index = ROOT / "vault" / "00-index.sqlite"
        if not index.is_file():
            self.skipTest("no index in this tree: the real-uid check measures nothing here")
        con = sqlite3.connect(f"file:{index}?mode=ro", uri=True)
        try:
            uids = [r[0] for r in con.execute("select uid from entries where type='task' order by uid limit 3")]
        finally:
            con.close()
        if len(uids) < 3:
            self.skipTest("fewer than three tasks in the index: a SKIP validates nothing")
        for uid in uids:
            with self.subTest(task=uid):
                answer = orient.orient(uid, 8, "7c017d1f")
                scores = [i["score"] for i in answer["items"]]
                self.assertEqual(sorted(scores, reverse=True), scores, "a task target's items are in score order")


# =========================================================================== #
# AC7: each part is load-bearing (mutations in a throwaway copy)                  #
# =========================================================================== #
def _clean_env():
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(Path.home()), "PYTHONDONTWRITEBYTECODE": "1"}


class AC7EachPartIsLoadBearing(unittest.TestCase):
    """Applies each mutation to a THROWAWAY COPY of the tools, runs the named tests there, and requires them to fail by
    assertion (a mutant that dies by error counts as missed), then requires the same tests to pass on the unmutated copy."""

    MODULE = Path(__file__).name
    #: (name, file, old, new, the pytest -k expression that must go red)
    MUTATIONS = {
        "a": ("someone restores the old classification and forgets the members, so members are neighbor-of-task again",
              "lib/task_circle.py",
              'if task_uid and neighbor_struct and task_uid in (neighbor_struct.get("member_of") or ()):', "if False:",
              "ac1_the_first_three_items_are_exactly_the_member_set"),
        "b": ("someone removes the project tier but keeps the classification",
              "lib/distiller_ranker.py",
              "project_tier = is_project_target(task_type)", "project_tier = False",
              "ac1_the_first_three_items_are_exactly_the_member_set"),
        "c": ("someone restores the old unavailable branch that returns no edges",
              "tropo-rebuild-index.py",
              "return entry_row, sorted(set(kept)), (uid, fts_row[1], ''), []", "return entry_row, [], (uid, fts_row[1], ''), []",
              "ac3_a_offline_with_retained_proof"),
        "d": ("someone applies the tier to every target type",
              "lib/distiller_ranker.py",
              "project_tier = is_project_target(task_type)", "project_tier = True",
              "ac6_a_task_target_over_the_same_graph_ranks_by_score_alone"),
        "e": ("someone copies the member_of rule into the untrusted branch too",
              "tropo-rebuild-index.py",
              "return entry_row, [], (uid, fts_row[1], ''), [observation]",
              "return entry_row, [r for r in edge_rows if r[1] == 'member_of'], (uid, fts_row[1], ''), [observation]",
              "ac3_b_untrusted"),
        # (f) as the spec words it ("lets its body text through") cannot be made by editing the empty string alone: a mounted row's
        # body is already blanked upstream (`_fts_body_with_mounted_source`) unless its source is `available-text`, so returning
        # the unchanged row leaks nothing (measured: an equivalent mutant). The fault a person makes is this one: seeing the
        # original on disk, they read it for a record that says it is offline.
        "f": ("someone keeps member_of for an unavailable source and, seeing the file on disk, lets its body text through as well",
              "tropo-rebuild-index.py",
              "return entry_row, sorted(set(kept)), (uid, fts_row[1], ''), []",
              "return entry_row, sorted(set(kept)), (uid, fts_row[1], next((p.read_text(encoding='utf-8', errors='replace') "
              "for p in [Path(str((catalog.mounts.get(str(rec.get('mount_uid'))) or {}).get('path') or '')) / str(rec.get('mount_relpath') or '')] "
              "if p.is_file()), '')), []",
              "ac3_a_a_record_that_declares_itself_offline"),
        "g": ("someone keeps the edge for every unavailable record and skips the retained-proof check, trusting the label",
              "tropo-rebuild-index.py",
              "ok, failed = catalog.membership_proof(rec, row[2])", "ok, failed = True, ()",
              "ac3_a_prime"),
    }

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="b5-ac7-"))
        cls.studio = cls.tmp / "studio"
        tools = cls.studio / "vault" / "tools"
        shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc"))
        scripts = ROOT / ".tropo" / "scripts"          # tropo-validate.py (loaded by the mounted-content tests) imports lib._identity from here
        if scripts.is_dir():
            shutil.copytree(scripts, cls.studio / ".tropo" / "scripts", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (tools / "tests").mkdir()
        for rel in ("vault/__init__.py", "vault/tools/__init__.py", "vault/tools/tests/__init__.py"):
            if (ROOT / rel).is_file():
                shutil.copy2(ROOT / rel, cls.studio / rel)
        for name in ("test_distiller.py", "test_mounted_content_phase2.py", cls.MODULE):
            shutil.copy2(TOOLS / "tests" / name, tools / "tests" / name)
        cls.baseline = cls.run_named(cls, "ac1 or ac3_a or ac3_b or ac6_a")
        if cls.baseline.returncode != 0:
            raise AssertionError("the UNMUTATED copy is not green, so no mutation result would mean anything:\n" + cls.baseline.stdout[-1500:])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_named(self, expr):
        return subprocess.run(
            [sys.executable, "-B", "-m", "pytest", str(self.studio / "vault" / "tools" / "tests" / self.MODULE), "-q",
             "-p", "no:cacheprovider", "-k", expr, "--no-header", "-rf"],
            cwd=self.studio, capture_output=True, text=True, env=_clean_env(), timeout=600)

    def check_mutation(self, key):
        name, rel, old, new, expr = self.MUTATIONS[key]
        target = self.studio / "vault" / "tools" / rel
        original = target.read_bytes()
        text = original.decode("utf-8")
        self.assertEqual(1, text.count(old), f"the mutation anchor drifted in {rel}: {old[:60]!r}")
        target.write_bytes(text.replace(old, new).encode("utf-8"))
        try:
            mutated = self.run_named(expr)
        finally:
            target.write_bytes(original)
        self.assertEqual(original, target.read_bytes(), "the copy was not restored byte for byte")
        tail = mutated.stdout.strip().splitlines()[-1] if mutated.stdout.strip() else ""
        self.assertEqual(1, mutated.returncode, f"({key}) {name}: the named tests stayed green:\n{mutated.stdout[-800:]}")
        self.assertIn("failed", tail, f"({key}) {name}: no assertion failure reported: {tail}")
        self.assertNotIn("error", tail, f"({key}) {name}: it died by ERROR, which counts as missed: {tail}")
        self.assertIn("FAILED", mutated.stdout, f"({key}) {name}: no named test failed")
        restored = self.run_named(expr)
        self.assertEqual(0, restored.returncode, f"({key}) {name}: still red after the restore:\n{restored.stdout[-800:]}")

    def test_ac7_a_old_classification_restored_goes_red(self):
        self.check_mutation("a")

    def test_ac7_b_tier_removed_but_classification_kept_goes_red(self):
        self.check_mutation("b")

    def test_ac7_c_old_unavailable_branch_restored_goes_red(self):
        self.check_mutation("c")

    def test_ac7_d_tier_applied_to_every_target_type_goes_red(self):
        self.check_mutation("d")

    def test_ac7_e_member_of_rule_copied_into_the_untrusted_branch_goes_red(self):
        self.check_mutation("e")

    def test_ac7_f_body_text_let_through_with_the_edge_goes_red(self):
        self.check_mutation("f")

    def test_ac7_g_retained_proof_skipped_goes_red(self):
        self.check_mutation("g")


if __name__ == "__main__":
    unittest.main(verbosity=2)
