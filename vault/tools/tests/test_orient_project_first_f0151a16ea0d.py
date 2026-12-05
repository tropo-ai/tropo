"""B5 (f0151a16ea0d): orient on a PROJECT target surfaces the project's own
members ahead of generic Studio machinery.

The red observation (T121, 2026-11-29, real index, ``tropo-orient.py --task``):
project ``d2e344c1`` has 32 directly linked members; all 32 are drawn and none
ranks above 207 of 2000, while the top 12 are capsule definitions and a playbook
two to three hops away. The ranker's layer prior (governance 1.0 against work
0.55) plus the machinery's inbound-edge count outweigh the member's one
structural relation, which is worth at most 0.5 * 0.35.

This file plants that shape on the SAME composed pipeline orient runs
(``distiller.orient_deterministic`` over a viewer projection, a circle index and
a rank index), so the order it prints is the order ``orient()`` would display.
It does not reproduce the second cause measured on the real index (a member with
no ``member_of`` edge row never enters the circle at all); that is an index
question and has its own test when it has an owner.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TOOLS = ROOT / "vault" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from vault.tools.tests import test_distiller as td  # noqa: E402

PROJECT = "b5000001"
ORIGINAL = "b5000002"      # a document the project directly holds
IMPORTED = "b5000003"      # an imported file the project directly holds
CAPSULE = "b5000010"       # governance, two hops away, heavily referenced
PLAYBOOK = "b5000011"
TOOL = "b5000012"
HUB = "b5000013"
FILLERS = tuple(f"b50000{n}" for n in range(20, 26))   # what makes machinery popular

MEMBERS = (ORIGINAL, IMPORTED)
MACHINERY = (CAPSULE, PLAYBOOK, TOOL, HUB)


def build(roots, *, target_type="project"):
    """A project with two direct members and well-connected governance records
    further out, in the shape the real index showed. ``target_type`` lets the
    same graph be asked about as a task, for the unchanged-behaviour control."""
    fx = td._OrientFixture(roots)
    team, os_ = td.TEAM, td.OS
    fx.node(PROJECT, team, type_=target_type, status="active", state="active")
    fx.node(ORIGINAL, team, type_="document", status="active", state="active")
    fx.node(IMPORTED, team, type_="external-artifact", status="active", state="active")
    fx.node(CAPSULE, os_, type_="capsule-definition", status="locked", state="locked")
    fx.node(PLAYBOOK, os_, type_="playbook", status="active", state="active")
    fx.node(TOOL, os_, type_="tool", status="active", state="active")
    fx.node(HUB, os_, type_="subsystem-hub", status="locked", state="locked")
    for uid in FILLERS:
        fx.node(uid, os_, type_="task", status="active", state="active")

    fx.rel(ORIGINAL, PROJECT, "member_of")
    fx.rel(IMPORTED, PROJECT, "member_of")
    fx.rel(PROJECT, CAPSULE, "governed_by")
    fx.rel(CAPSULE, PLAYBOOK, "refs")
    fx.rel(PLAYBOOK, TOOL, "refs")
    fx.rel(CAPSULE, HUB, "refs")
    for uid in FILLERS:                      # machinery is what everything points at
        for target in (CAPSULE, PLAYBOOK, TOOL, HUB):
            fx.rel(uid, target, "refs")
    return fx


class ProjectFirstRetrieval(unittest.TestCase):
    def setUp(self):
        self.roots = td._RootFactory()
        self.addCleanup(self.roots.cleanup)

    def order(self, fx, target=PROJECT, budget=256):
        result = td.orient_deterministic(
            target, td.alice(), budget,
            projection=fx.projection(), circle_index=fx.circle_index(),
            rank_index=fx.rank_index(),
        )
        self.assertTrue(result.ok, getattr(result, "error", None))
        return [item.uid for item in result.value.items]

    def test_fixture_reaches_the_members_and_the_machinery(self):
        """Not vacuous: every planted member and every machinery record is IN the
        drawn picture, so the ordering test below measures rank, not absence."""
        order = self.order(build(self.roots))
        for uid in MEMBERS + MACHINERY:
            self.assertIn(uid, order, f"{uid} never entered the picture: {order}")

    def test_project_members_rank_ahead_of_machinery(self):
        order = self.order(build(self.roots))
        worst_member = max(order.index(uid) for uid in MEMBERS)
        best_machinery = min(order.index(uid) for uid in MACHINERY)
        self.assertLess(
            worst_member, best_machinery,
            "a project's own members must surface ahead of generic machinery; "
            f"member positions {[order.index(u) for u in MEMBERS]}, "
            f"machinery positions {[order.index(u) for u in MACHINERY]}; order {order}",
        )


if __name__ == "__main__":
    unittest.main()
