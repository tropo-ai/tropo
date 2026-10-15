#!/usr/bin/env python3
"""Automatic release boards: the adapter core, the publisher and the audience (dev-spec f015075f4be2).

Builder A's classes, one per criterion (Talos T110 brief): AC3, AC4, AC5 and AC6.
Run each alone, as the spec's verify commands do::

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_release_board_refresh_f015075f4be2.py PlannedFrozenAndEvidenceStayApart -v
    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_release_board_refresh_f015075f4be2.py UnchangedFingerprintWritesNothing -v
    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_release_board_refresh_f015075f4be2.py FailureNeverUndoesTheWrite -v
    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_release_board_refresh_f015075f4be2.py AudienceIsADeclaredVerifiedGroup -v

and each control alone (exit 1 = CAUGHT; 0 = MISSED or VOID)::

    python3 -B vault/tools/tests/test_release_board_refresh_f015075f4be2.py --control <name>

WHAT THESE TESTS CALL. Every page is produced through `refresh_after_write` (exactly as a
caller will call it) or `refresh_plans` (the repair command's entry), never through the
renderer. The real call sites are builder B's (Handoff step 4) and are NOT wired here:
nothing in the Studio calls the adapter yet but this file. Two AC5 controls,
`roadmap-render-gates-release` and `generic-failure-silent`, mutate those call sites and
are builder B's; they are not in this table.

THE FIXTURES are real temporary Studios: copied tools and lib, a streams-mode bus, a real
full index built by `tropo-rebuild-index.py --apply`, and for AC6 an installed, signed
group authority built from the locked AV1 TEST seed (the same test-only signing input
`test_b4a_audience_integration.py` uses). Nothing touches the checkout's own state; the
module checks git status at both ends. A fixture that did not reach the state a test
needs fails with ``FIXTURE DID NOT PLANT``.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import index_surfaces, lock_transaction, work_view  # noqa: E402
from lib import release_board_refresh as adapter  # noqa: E402

try:
    from .test_customer_event_bus import _clean_env, make_studio, plant_v2_marker
except ImportError:
    from test_customer_event_bus import _clean_env, make_studio, plant_v2_marker

# --------------------------------------------------------------------------- #
# The honest sentences, verbatim from the contract (spelled here, not imported, #
# so a renamed constant cannot make an assertion vacuous).                     #
# --------------------------------------------------------------------------- #
NO_WORK_PLACED = "no work placed"
PLAN_NOT_LOCKED = "plan not locked: no frozen membership"
EVIDENCE_NOT_ESTABLISHED = "evidence not established"
WITHHELD = "withheld: not visible to this audience"
UNCONFIGURED = "publication audience not declared; nothing about this plan&#x27;s records is shown here"

# --------------------------------------------------------------------------- #
# Fixture uids (8-hex, disjoint from the bus fixture's agents and evidence).    #
# --------------------------------------------------------------------------- #
ENTITY, INBOX = "e0e00001", "1b0c0001"
PRINCIPAL = "7b921d17"               # the human principal (type: principal, principal_class: human)
PLAN = "9a0a0001"
PLAN_DRAFT, PLAN_EMPTY, PLAN_A, PLAN_B, PLAN2 = "9a0a0002", "9a0a0003", "9a0a0004", "9a0a0005", "9a0a0006"
SPEC_DONE, SPEC_PASS, MISSING = "5bec0001", "5bec0002", "5bec0009"
CONTEXT, PLACED, SHARED, ASK, UNRELATED = "c0e10001", "7a5c0101", "7a5c0301", "7a5c0201", "7a5c0901"
M1, M2, M3 = "3e3b0001", "3e3b0002", "3e3b0003"
NARROW, SHIPPED = "3e3b0004", "3e3b0005"
ACT, RUN = "ac7a0001", "f0a10001"
ROADMAP, LIST, DECISION, DEFINITION = "0ad00001", "11570001", "dec00001", "def00001"

FIXTURE_TOOLS = ("tropo-generate-relations-header.py", "tropo-navblock-strip.py",
                 "tropo-generate-mint-registry.py", "tropo-rebuild-index.py", "tropo-lineage.py")


def _planted(condition, message: str) -> None:
    if not condition:
        raise AssertionError(f"FIXTURE DID NOT PLANT: {message}")


_GIT_AT_START = ""


def _git_status() -> str:
    return subprocess.run(["git", "status", "--porcelain"], cwd=str(REPO),
                          capture_output=True, text=True).stdout


def setUpModule():
    global _GIT_AT_START
    _GIT_AT_START = _git_status()


def tearDownModule():
    after = _git_status()
    if after != _GIT_AT_START:
        raise AssertionError("this suite changed the checkout's git state; every call must resolve "
                             f"paths from the fixture root.\nbefore:\n{_GIT_AT_START}\nafter:\n{after}")


def _yaml_value(value) -> str:
    return json.dumps(value) if isinstance(value, str) else str(value)


def _front(uid: str, body: str = "Fixture record.\n", **fields) -> str:
    lines = [f"uid: '{uid}'"]
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, list):
            if not value:
                lines.append(f"{key}: []")
                continue
            lines.append(f"{key}:")
            for item in value:
                lines.append(f"  - {_yaml_value(item)}")
        else:
            lines.append(f"{key}: {_yaml_value(value)}")
    return "---\n" + "\n".join(lines) + "\n---\n\n" + body


class ReleaseStudio:
    """A real temporary Studio the adapter is called against."""

    def __init__(self, base: Path, name: str = "studio"):
        self.root = make_studio(base, name)
        for tool in FIXTURE_TOOLS:
            shutil.copy2(TOOLS / tool, self.root / "vault" / "tools" / tool)
        plant_v2_marker(self.root)
        self.write(ENTITY, type="entity", subtype="vault-entity", state="active", inbox_project=INBOX,
                   modified="2026-09-01")
        self.write(INBOX, type="project", title="Inbox", status="active", state="active", modified="2026-09-01")
        self.write(PRINCIPAL, type="principal", principal_class="human", title="The principal",
                   status="active", state="active", modified="2026-09-01")

    # -- records ---------------------------------------------------------------
    def path(self, uid: str) -> Path:
        return self.root / "vault" / "files" / f"{uid}.md"

    def write(self, uid: str, **fields) -> Path:
        path = self.path(uid)
        path.write_text(_front(uid, **fields), encoding="utf-8")
        return path

    def edit(self, uid: str, key: str, value) -> None:
        """Set one top-level scalar in place (appended when absent); None removes it."""
        path = self.path(uid)
        text = path.read_text(encoding="utf-8")
        head, _sep, body = text[4:].partition("\n---\n")
        lines = [line for line in head.splitlines() if not line.startswith(f"{key}:")]
        if value is not None:
            lines.append(f"{key}: {_yaml_value(value)}")
        path.write_text("---\n" + "\n".join(lines) + "\n---\n" + body, encoding="utf-8")

    def roadmap(self, releases, rows) -> None:
        lines = [f"uid: '{ROADMAP}'", "type: roadmap", "title: Fixture roadmap", "status: active",
                 "state: active", "modified: '2026-09-01'", "releases:"]
        lines += [f"  - version: '{version}'" for version in releases]
        lines.append("rows:" if rows else "rows: []")
        for record, release in rows:
            lines += [f"  - record: '{record}'", f"    release: '{release}'"]
        self.path(ROADMAP).write_text("---\n" + "\n".join(lines) + "\n---\n\nFixture roadmap.\n",
                                      encoding="utf-8")

    def working_list(self, rows) -> None:
        self.path(LIST).write_text(
            f"---\nuid: '{LIST}'\ntype: list\ntitle: working to-do\nowner: alice\nlist_kind: working\n"
            f"list_order: item_rank\ndata_path: vault/lists/{LIST}.jsonl\nstate: active\nmodified: '2026-09-01'\n"
            "---\n\n## Purpose\nFixture working list.\n", encoding="utf-8")
        data = self.root / "vault" / "lists" / f"{LIST}.jsonl"
        data.parent.mkdir(parents=True, exist_ok=True)
        data.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def passing_receipt(self, spec: str) -> None:
        """A dev-spec with a real run journal holding one passing verification receipt."""
        self.write(ACT, type="activation", title="Activation", status="active", state="active",
                   dev_spec_uid=spec, pipeline_run_uid=RUN, modified="2026-09-20")
        folder = self.root / "vault" / "pipeline-runs" / f"dev-pipeline-{RUN}-2026-09-20"
        folder.mkdir(parents=True, exist_ok=True)
        event = {"event": "verification_receipt", "ts": "2026-09-25T12:00:00Z", "actor": "bbbb1111",
                 "actor_label_resolved": "bob", "step": "verify", "span_id": "span-receipt-0001",
                 "data": {"verifier_role_resolved": "verifier", "verdict": "pass",
                          "per_criterion": [{"criterion": "AC1", "verdict": "pass"}],
                          "verifier": "bob", "tested_commit_sha": "a" * 40, "tested_tree_state": "clean"}}
        (folder / "run.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")

    def manifest(self, plan_uid: str, members) -> tuple:
        from lib import fan_in
        rows = [fan_in.FanInRow(dev_spec_uid=uid, dev_spec_sha256="b" * 64, activation_uid=ACT,
                                pipeline_run_uid=RUN, tested_final_commit="c" * 40,
                                completion_receipt_sha256="d" * 64, acceptance_evidence_sha256="e" * 64)
                for uid in members]
        ref = f"vault/pipeline-runs/release-pipeline-{plan_uid}-2026-09-30/fan-in-manifest.json"
        path = self.root / ref
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(fan_in.render_manifest(rows, plan_uid), encoding="utf-8")
        return ref, fan_in.manifest_digest(rows)

    def event(self, about: str, time: str, kind: str = "tropo.task.closed", uid: str | None = None) -> None:
        """One event ABOUT a record (a legacy work key), planted on a writer stream."""
        streams = self.root / "vault" / "events" / "streams"
        streams.mkdir(parents=True, exist_ok=True)
        event = {"event_uid": uid or f"evt-{about}-{time}", "specversion": "1.0", "type": kind,
                 "source": "/agents/alice", "time": time, "data": {"task_uid": about}}
        with (streams / "fixture.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")

    def definition(self, uid: str = DEFINITION, audience=None, scope="team-reference", declare=True) -> None:
        fields = dict(type="board-definition", name="release-page", title="Release page", intent="custom",
                      scope="query", author="fixture", state="active", extraction_scope=scope,
                      modified="2026-09-01")
        lines = [f"uid: '{uid}'"] + [f"{k}: {_yaml_value(v)}" for k, v in fields.items()]
        if declare:
            lines.append(f"publication_audience: {json.dumps(audience)}")
        lines += ["sections:", "  - title: Planned work", "  - title: Frozen membership"]
        self.path(uid).write_text("---\n" + "\n".join(lines) + "\n---\n\nFixture definition.\n",
                                  encoding="utf-8")

    # -- index -----------------------------------------------------------------
    def build_index(self) -> None:
        templates = self.root / "vault" / "capsules" / "templates"
        templates.mkdir(parents=True, exist_ok=True)
        for name in ("task", "list"):
            shutil.copy2(TOOLS.parent / "capsules" / f"tropo-{name}.capsule.md", self.root / "vault" / "capsules")
            shutil.copy2(TOOLS.parent / "capsules" / "templates" / f"{name}.template.md", templates)
        done = subprocess.run([sys.executable, "-B", str(self.root / "vault" / "tools" / "tropo-rebuild-index.py"),
                               "--vault-path", str(self.root), "--apply", "--skip-rehydrate"],
                              cwd=self.root, capture_output=True, text=True, env=_clean_env(), timeout=300)
        _planted(done.returncode == 0, f"the fixture index did not build: {done.stdout[-800:]}{done.stderr[-800:]}")

    def freshen(self, uid: str) -> None:
        """A fixture step: refresh ONE index row with the real `--only`, and nothing else.

        `--only` is the adapter's call site A once the callers are wired (builder B), so the
        process-guard marker is set for this one call: the adapter refuses, and a fixture step
        can never refresh a page before the gesture under test (round 4; it made
        test_lost_visibility_withholds_the_old_page render current before its injected failure)."""
        done = subprocess.run([sys.executable, "-B", str(self.root / "vault" / "tools" / "tropo-rebuild-index.py"),
                               "--vault-path", str(self.root), "--only", uid],
                              cwd=self.root, capture_output=True, text=True,
                              env=_clean_env(**{adapter.ADAPTER_ENV: "test-fixture"}), timeout=300)
        _planted(done.returncode == 0, f"--only {uid} failed: {done.stdout[-400:]}{done.stderr[-400:]}")

    def indexed(self, uid: str) -> dict | None:
        import sqlite3
        with sqlite3.connect(self.root / "vault" / "00-index.sqlite") as connection:
            row = connection.execute("SELECT fm_json FROM entries WHERE uid=?", (uid,)).fetchone()
        return json.loads(row[0]) if row and row[0] else ({} if row else None)

    # -- pages -----------------------------------------------------------------
    def page(self, plan_uid: str) -> Path:
        return self.root / "boards" / "releases" / f"{plan_uid}.html"

    def sidecar(self, plan_uid: str) -> dict:
        path = self.root / "boards" / "releases" / f"{plan_uid}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    def text(self, plan_uid: str) -> str:
        path = self.page(plan_uid)
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def age(self, *plan_uids) -> dict:
        """Set each page's and sidecar's mtime to a fixed past time; return the ns stamps."""
        stamps = {}
        for uid in plan_uids:
            for path in (self.page(uid), self.page(uid).with_suffix(".json")):
                _planted(path.is_file(), f"no {path.name} to age")
                os.utime(path, ns=(1_700_000_000_000_000_000, 1_700_000_000_000_000_000))
                stamps[str(path)] = path.stat().st_mtime_ns
        return stamps

    def mtimes(self, stamps) -> dict:
        return {path: Path(path).stat().st_mtime_ns for path in stamps}


def _model(result, plan_uid) -> dict:
    outcome = result.plans.get(plan_uid)
    return (outcome.model or {}) if outcome is not None else {}


def _uids(entries) -> list:
    return [entry.get("uid") for entry in entries or [] if not entry.get("withheld")]


class _Raise:
    """A render_page stand-in that fails the way a broken renderer does."""

    def __init__(self):
        self.calls = 0

    def __call__(self, model):
        self.calls += 1
        raise RuntimeError("injected render failure")


# =========================================================================== #
# AC3: planned work and frozen membership are two populations; nothing is      #
# invented.                                                                    #
# =========================================================================== #
class PlannedFrozenAndEvidenceStayApart(unittest.TestCase):
    """One Studio, every plan refreshed once through the repair entry; read-only after."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac3-")).resolve()
        try:
            cls._build()
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def _build(cls):
        s = cls.studio = ReleaseStudio(cls._tmp)
        ref, digest = s.manifest(PLAN, [SPEC_DONE, SPEC_PASS, MISSING])
        s.write(PLAN, type="release-plan", title="The locked plan", status="locked", state="active",
                release_version="1.103.0", dev_spec_uids=[SPEC_DONE, SPEC_PASS, MISSING], refs=[CONTEXT],
                fan_in_manifest_ref=ref, fan_in_digest=digest, modified="2026-09-30")
        s.write(SPEC_DONE, type="dev-spec", title="Spec whose status says done", status="done",
                state="active", modified="2026-09-28")
        s.write(SPEC_PASS, type="dev-spec", title="Spec with a passing receipt", status="done",
                state="active", dev_spec_activation_uid=ACT, modified="2026-09-28")
        s.passing_receipt(SPEC_PASS)
        s.write(CONTEXT, type="task", title="Context only, never scope", status="active", state="active",
                modified="2026-09-28")
        s.write(PLACED, type="task", title="Placed on the version", status="active", state="active",
                owner="alice", modified="2026-09-28")
        s.write(SHARED, type="task", title="Placed on a shared version", status="active", state="active",
                modified="2026-09-28")
        s.write(ASK, type="task", title="Asked of the principal", status="new", state="active",
                requested_of=PRINCIPAL, refs=[PLACED], modified="2026-09-28")
        s.write(DECISION, type="decision", title="A decision the principal has not made", status="design",
                state="active", refs=[PLAN], modified="2026-09-28")
        s.write(PLAN_DRAFT, type="release-plan", title="A draft plan", status="design", state="active",
                release_version="1.105.0", dev_spec_uids=[SPEC_DONE], modified="2026-09-29")
        s.write(PLAN_EMPTY, type="release-plan", title="A locked plan with nothing", status="locked",
                state="active", release_version="1.106.0", dev_spec_uids=[], fan_in_digest="0" * 64,
                modified="2026-09-29")
        s.write(PLAN_A, type="release-plan", title="First of two on one version", status="design",
                state="active", release_version="1.104.0", dev_spec_uids=[], modified="2026-09-29")
        s.write(PLAN_B, type="release-plan", title="Second of two on one version", status="specify",
                state="active", release_version="v1.104", dev_spec_uids=[], modified="2026-09-29")
        s.roadmap(["1.103.0", "1.104.0", "1.105.0", "1.106.0"], [(PLACED, "1.103.0"), (SHARED, "1.104")])
        s.working_list([{"item_id": "r1", "item_rank": 1, "item_status": "open", "item_record": SPEC_DONE,
                         "item_text": "Close out the done spec", "item_why": "fixture"}])
        s.build_index()
        _planted(s.indexed(PLAN) is not None and s.indexed(LIST) is not None, "plan and list not indexed")
        cls.result = adapter.refresh_plans(s.root, gesture="fixture")
        _planted(not cls.result.refused and not cls.result.error,
                 f"the refresh did not run: {cls.result.refused or cls.result.error}")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def model(self, plan_uid):
        return _model(self.result, plan_uid)

    def test_planned_and_frozen_populations_are_apart(self):
        model = self.model(PLAN)
        planned = _uids((model.get("planned") or {}).get("items"))
        frozen = _uids((model.get("frozen") or {}).get("members"))
        self.assertEqual(planned, [PLACED], "planned work is the version's placements, in source order")
        self.assertEqual(frozen, [SPEC_DONE, SPEC_PASS, MISSING], "frozen membership is the plan's ordered list")
        self.assertEqual(((model.get("frozen") or {}).get("manifest") or {}).get("state"), "bound")

    def test_a_context_ref_never_becomes_scope(self):
        model = self.model(PLAN)
        frozen = _uids((model.get("frozen") or {}).get("members"))
        planned = _uids((model.get("planned") or {}).get("items"))
        self.assertTrue(frozen and planned, "no populations were rendered, so this test would be vacuous")
        self.assertNotIn(CONTEXT, frozen, "a refs entry entered the frozen membership")
        self.assertNotIn(CONTEXT, planned, "a refs entry entered the planned work")
        self.assertNotIn(CONTEXT, self.studio.text(PLAN), "a context-only record reached the page")

    def test_an_unresolved_member_stays_visible(self):
        members = (self.model(PLAN).get("frozen") or {}).get("members") or []
        missing = [m for m in members if m.get("uid") == MISSING]
        self.assertEqual([m.get("read") for m in missing], ["missing"])
        self.assertIn("record does not resolve", self.studio.text(PLAN))

    def test_a_source_status_is_never_acceptance(self):
        items = self.model(PLAN).get("items") or {}
        self.assertEqual((items.get(SPEC_PASS, {}).get("evidence") or {}).get("state"), "accepted",
                         "FIXTURE DID NOT PLANT: the passing receipt is not read as accepted")
        self.assertEqual((items.get(SPEC_DONE, {}).get("evidence") or {}).get("state"), "not-established",
                         "a status of done with no receipt was shown as accepted")
        self.assertIn(EVIDENCE_NOT_ESTABLISHED, self.studio.text(PLAN))

    def test_a_list_row_is_a_next_action_never_proof(self):
        item = (self.model(PLAN).get("items") or {}).get(SPEC_DONE) or {}
        rows = (item.get("next_actions") or {}).get("rows") or []
        self.assertEqual([(row["list"], row["item_id"]) for row in rows], [(LIST, "r1")])
        self.assertEqual((item.get("evidence") or {}).get("state"), "not-established")

    def test_an_empty_fan_in_reads_as_empty(self):
        model = self.model(PLAN_EMPTY)
        self.assertEqual((model.get("frozen") or {}).get("state"), "empty")
        self.assertEqual((model.get("planned") or {}).get("state"), "none")
        self.assertIn("fan-in is empty", self.studio.text(PLAN_EMPTY))
        self.assertIn(NO_WORK_PLACED, self.studio.text(PLAN_EMPTY))

    def test_an_unlocked_plan_has_no_frozen_membership(self):
        frozen = self.model(PLAN_DRAFT).get("frozen") or {}
        self.assertEqual(frozen.get("state"), "unlocked")
        self.assertEqual(_uids(frozen.get("members")), [])
        self.assertEqual(_uids(frozen.get("declared")), [SPEC_DONE])
        self.assertIn(PLAN_NOT_LOCKED, self.studio.text(PLAN_DRAFT))

    def test_a_shared_version_is_labelled_and_never_attributed(self):
        for plan_uid in (PLAN_A, PLAN_B):
            with self.subTest(plan=plan_uid):
                model = self.model(plan_uid)
                self.assertEqual(_uids((model.get("planned") or {}).get("items")), [],
                                 "a shared version's placement was attributed to one plan")
                self.assertEqual(_uids((model.get("shared") or {}).get("items")), [SHARED])
                self.assertIn("placed on version 1.104.0, declared by 2 plans; not attributed to any plan",
                              self.studio.text(plan_uid))

    def test_plan_selection_renders_one_and_clears_nothing_else(self):
        stamps = self.studio.age(PLAN_A, PLAN_B)
        before = self.studio.text(PLAN_B)
        result = adapter.refresh_plans(self.studio.root, [PLAN_A], gesture="repair")
        self.assertEqual(result.written, [PLAN_A])
        self.assertEqual(self.studio.text(PLAN_B), before)
        b_paths = {path: stamp for path, stamp in stamps.items() if PLAN_B in path}
        self.assertEqual(self.studio.mtimes(b_paths), b_paths, "selecting one plan touched another's page")

    def test_principal_decisions_are_requests_not_owners(self):
        decisions = self.model(PLAN).get("decisions") or []
        self.assertEqual(_uids(decisions), [ASK, DECISION])
        ask = next(d for d in decisions if d.get("uid") == ASK)
        self.assertEqual(ask.get("requested_of"), PRINCIPAL)
        self.assertIsNone(ask.get("owner"), "an owner was inferred from a request")

    def test_an_unknown_plan_uid_writes_nothing(self):
        """`--refresh-releases --plan <typo>`: no release plan and no page carry the uid."""
        unknown = "0fff0001"
        result = adapter.refresh_plans(self.studio.root, [unknown], gesture="repair")
        outcome = result.plans.get(unknown)
        self.assertEqual((outcome.state, outcome.wrote) if outcome else None, ("unknown", False))
        self.assertEqual(result.written, [])
        self.assertFalse(self.studio.page(unknown).exists(), "a page was written for a uid no plan carries")
        self.assertFalse(self.studio.page(unknown).with_suffix(".json").exists())


# =========================================================================== #
# AC4: a render is deterministic; an unchanged fingerprint writes nothing.     #
# =========================================================================== #
def _two_plan_studio(base: Path) -> ReleaseStudio:
    s = ReleaseStudio(base)
    s.write(PLAN, type="release-plan", title="Plan one", status="design", state="active",
            release_version="1.103.0", dev_spec_uids=[M1, M2], modified="2026-09-30")
    s.write(PLAN2, type="release-plan", title="Plan two", status="design", state="active",
            release_version="1.107.0", dev_spec_uids=[M3], modified="2026-09-30")
    for uid, title in ((M1, "Member one"), (M2, "Member two"), (M3, "Member three")):
        s.write(uid, type="task", title=title, status="active", state="active", modified="2026-10-01")
    s.write(UNRELATED, type="task", title="Unrelated work", status="active", state="active", modified="2026-09-01")
    s.roadmap(["1.103.0", "1.107.0"], [])
    s.event(M1, "2026-09-29T10:00:00Z")
    s.build_index()
    return s


class _FrozenClock:
    """Stand-in for work_view's `_dt` whose `datetime.now` is fixed."""

    def __init__(self, moment):
        class Frozen(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return moment if tz is None else moment.astimezone(tz)
        self.module = types.SimpleNamespace(datetime=Frozen, date=dt.date, timedelta=dt.timedelta,
                                            timezone=dt.timezone)


class UnchangedFingerprintWritesNothing(unittest.TestCase):
    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac4-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _two_plan_studio(self._tmp)
        first = adapter.refresh_plans(self.s.root, gesture="fixture")
        _planted(first.written == [PLAN, PLAN2], f"the first refresh wrote {first.written}")

    def test_an_unchanged_refresh_does_not_touch_the_page(self):
        stamps = self.s.age(PLAN)
        result = adapter.refresh_after_write(self.s.root, [M1], gesture="no-change")
        self.assertEqual(result.written, [], "an unchanged fingerprint rewrote the page")
        self.assertEqual(self.s.mtimes(stamps), stamps, "an unchanged fingerprint touched the page's file")

    def test_two_wall_clock_dates_give_identical_bytes(self):
        pages, prints = [], []
        for moment in (dt.datetime(2026, 10, 2, 9, 0, tzinfo=dt.timezone.utc),
                       dt.datetime(2026, 12, 25, 9, 0, tzinfo=dt.timezone.utc)):
            with mock.patch.object(work_view, "_dt", _FrozenClock(moment).module):
                result = adapter.refresh_plans(self.s.root, [PLAN], gesture="date")
            _planted(result.written == [PLAN], f"the dated refresh wrote {result.written}")
            pages.append(self.s.text(PLAN))
            prints.append(self.s.sidecar(PLAN).get("fingerprint"))
        _planted("evt-" + M1 in pages[0] or "tropo.task.closed" in pages[0],
                 "the history event is not on the page, so the window is not exercised")
        self.assertEqual(pages[0], pages[1], "the same sources gave different bytes on two dates")
        self.assertEqual(prints[0], prints[1], "the same sources gave different fingerprints on two dates")

    def test_an_unrelated_edit_rewrites_no_page(self):
        stamps = self.s.age(PLAN, PLAN2)
        self.s.edit(UNRELATED, "status", "review")
        result = adapter.refresh_after_write(self.s.root, [UNRELATED], gesture="unrelated")
        self.assertEqual(result.written, [])
        self.assertEqual(self.s.mtimes(stamps), stamps, "an unrelated edit touched a release page")

    def test_a_member_change_rewrites_only_its_pages(self):
        stamps = self.s.age(PLAN, PLAN2)
        self.s.edit(M1, "status", "review")
        result = adapter.refresh_after_write(self.s.root, [M1], gesture="member")
        self.assertEqual(result.written, [PLAN])
        two = {path: stamp for path, stamp in stamps.items() if PLAN2 in path}
        self.assertEqual(self.s.mtimes(two), two, "a member's change touched another plan's page")
        self.assertIn("<b>review</b>", self.s.text(PLAN))

    # -- which pages a change reaches (Talos T110 round 2 pins) ---------------------------------
    def test_a_touched_record_missing_from_the_index_is_freshened_before_the_render(self):
        """RA8: a record created after the index was built reads invisible until its row exists."""
        self.s.write(DECISION, type="decision", title="Decision made after the index", status="design",
                     state="active", refs=[PLAN], modified="2026-10-02")
        _planted(self.s.indexed(DECISION) is None, "the new decision is already indexed")
        result = adapter.refresh_after_write(self.s.root, [DECISION], gesture="decision")
        self.assertEqual(_uids(_model(result, PLAN).get("decisions")), [DECISION],
                         "the touched record was rendered from a stale index (withheld: unindexed)")
        self.assertIn("Decision made after the index", self.s.text(PLAN))

    def test_a_touched_list_reaches_the_records_its_rows_name(self):
        """RA7: a list uid is expanded to the records its rows name."""
        self.s.working_list([])
        self.s.freshen(LIST)
        _planted(LIST not in (self.s.sidecar(PLAN).get("contributors") or []), "the empty list is a contributor")
        data = self.s.root / "vault" / "lists" / f"{LIST}.jsonl"
        data.write_text(json.dumps({"item_id": "r1", "item_rank": 1, "item_status": "open", "item_record": M1,
                                    "item_text": "Pick up member one"}) + "\n", encoding="utf-8")
        result = adapter.refresh_after_write(self.s.root, [LIST], gesture="list-row")
        self.assertEqual(result.written, [PLAN], "a touched list did not reach the page of the record its row names")
        rows = ((_model(result, PLAN).get("items") or {}).get(M1, {}).get("next_actions") or {}).get("rows") or []
        self.assertEqual([(row["list"], row["item_id"]) for row in rows], [(LIST, "r1")])

    def _left_release(self, former: str) -> dict:
        """A placed record whose page later went unavailable (its sidecar then lists nobody),
        removed from the roadmap afterwards: the former release is its ONLY link to the page."""
        left = "7a5c0401"
        self.s.write(left, type="task", title="Placed, then removed", status="active", state="active",
                     modified="2026-10-01")
        self.s.roadmap(["1.103.0", "1.107.0"], [(left, "1.103.0")])
        self.s.freshen(left)
        self.s.freshen(ROADMAP)
        adapter.refresh_plans(self.s.root, [PLAN], gesture="placed")
        _planted(left in (self.s.sidecar(PLAN).get("contributors") or []), "the placed record is not on the page")
        self.s.page(PLAN).write_text(self.s.text(PLAN) + "<p>tampered</p>", encoding="utf-8")
        with mock.patch.object(work_view, "render_page", _Raise()):
            adapter.refresh_plans(self.s.root, [PLAN], gesture="withhold")
        _planted(self.s.sidecar(PLAN).get("state") == "unavailable", "the page was not made unavailable")
        _planted(self.s.sidecar(PLAN).get("contributors") == [], "the unavailable page still lists contributors")
        self.s.roadmap(["1.103.0", "1.107.0"], [])
        self.s.freshen(ROADMAP)                     # the roadmap's row is current: no doubt to fall back on
        result = adapter.refresh_after_write(self.s.root, [left], gesture="remove", former_releases=[former])
        return {"result": result, "left": left}

    def test_a_former_release_alone_reaches_the_page_the_record_left(self):
        """RA3: the quick skip must never rule out a call that carries a former release."""
        outcome = self._left_release("1.103.0")
        self.assertIn(PLAN, outcome["result"].plans, "the page the record left was not refreshed")
        self.assertEqual(self.s.sidecar(PLAN).get("state"), "current")
        self.assertNotIn("Placed, then removed", self.s.text(PLAN))

    def test_a_former_release_is_normalized_before_it_names_a_plan(self):
        """RA9: `v1.103` (a roadmap spelling) names the plan whose release_version is 1.103.0."""
        outcome = self._left_release("v1.103")
        self.assertIn(PLAN, outcome["result"].plans, "an unnormalized former release missed its plan")
        self.assertEqual(self.s.sidecar(PLAN).get("state"), "current")

    def test_a_placement_is_matched_by_its_normalized_release(self):
        """The placement side of RA9: a row spelled `v1.103` places work on the 1.103.0 plan."""
        newly = "7a5c0501"
        self.s.write(newly, type="task", title="Newly placed", status="active", state="active", modified="2026-10-01")
        self.s.roadmap(["1.103.0", "1.107.0"], [(newly, "v1.103")])
        result = adapter.refresh_after_write(self.s.root, [newly], gesture="place")
        self.assertIn(PLAN, result.written, "a placement spelled v1.103 did not reach the 1.103.0 plan")
        self.assertEqual(_uids((_model(result, PLAN).get("planned") or {}).get("items")), [newly])

    def test_an_unchanged_unconfigured_page_is_not_rewritten(self):
        """RA24: AC4 holds for the unconfigured state too."""
        a = _authority_studio(self._tmp / "authority")
        a.definition(declare=False)
        first = adapter.refresh_plans(a.root, [PLAN], gesture="fixture")
        _planted(first.plans[PLAN].state == "unconfigured", f"the page is {first.plans[PLAN].state}")
        stamps = a.age(PLAN)
        result = adapter.refresh_after_write(a.root, [M1], gesture="member")
        self.assertEqual((result.plans[PLAN].state, result.plans[PLAN].wrote), ("unconfigured", False),
                         "an unchanged unconfigured page was rewritten")
        self.assertEqual(a.mtimes(stamps), stamps, "an unchanged unconfigured page's files were touched")

    def test_a_stale_roadmap_row_does_not_hide_a_placement(self):
        """Round 3 pin (ii): the roadmap's SOURCE places the record, its index row is stale, and a
        different row's refresh has moved the index database's mtime. Only the placed record is
        touched. The page must still be refreshed: the pre-check reads placements from source."""
        placed = "7a5c0601"
        self.s.write(placed, type="task", title="Placed by a roadmap edit", status="active", state="active",
                     modified="2026-10-01")
        self.s.freshen(placed)
        self.s.roadmap(["1.103.0", "1.107.0"], [(placed, "1.103.0")])     # the source places it
        self.s.edit(UNRELATED, "status", "review")
        self.s.freshen(UNRELATED)                                          # another row moves the db mtime
        _planted(not (self.s.indexed(ROADMAP) or {}).get("rows"), "the roadmap's index row is not stale")
        _planted((self.s.root / "vault" / "00-index.sqlite").stat().st_mtime
                 > self.s.path(ROADMAP).stat().st_mtime, "the database is not newer than the roadmap edit")
        result = adapter.refresh_after_write(self.s.root, [placed], gesture="place")
        self.assertIn(PLAN, result.written, "a stale roadmap row hid a placement from the pre-check")
        self.assertEqual(_uids((_model(result, PLAN).get("planned") or {}).get("items")), [placed])

    def test_an_unchanged_touched_row_is_not_refreshed_again(self):
        """The per-row staleness test is exact: an unchanged record's row is not refreshed (a
        false 'stale' would cost every caller a refresh)."""
        with mock.patch.object(adapter, "_freshen", side_effect=AssertionError("an unchanged row was refreshed")):
            result = adapter.refresh_after_write(self.s.root, [M1, UNRELATED, PLAN], gesture="unchanged")
        self.assertIsNone(result.error, f"the adapter failed: {result.error}")
        self.assertEqual(result.written, [])


# =========================================================================== #
# AC5: a failure never undoes the source change and never leaves a false page. #
# =========================================================================== #
class FailureNeverUndoesTheWrite(unittest.TestCase):
    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac5-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _two_plan_studio(self._tmp)
        first = adapter.refresh_plans(self.s.root, gesture="fixture")
        _planted(first.written == [PLAN, PLAN2], f"the first refresh wrote {first.written}")
        _planted(self.s.sidecar(PLAN).get("state") == "current", "the first page is not current")

    def assertState(self, plan_uid, state):
        self.assertEqual(self.s.sidecar(plan_uid).get("state"), state)

    def test_a_render_failure_keeps_the_write_and_a_stale_page(self):
        before = self.s.text(PLAN)
        self.s.edit(M1, "status", "review")
        with mock.patch.object(work_view, "render_page", _Raise()):
            result = adapter.refresh_after_write(self.s.root, [M1], gesture="render-failure")
        self.assertIn("status: \"review\"", self.s.path(M1).read_text(encoding="utf-8"), "the write was undone")
        self.assertEqual(result.plans[PLAN].state, "stale")
        self.assertState(PLAN, "stale")
        page = self.s.text(PLAN)
        self.assertIn("Stale: the last refresh failed", page)
        self.assertEqual(page.replace(re.search(r"<p id='release-refresh-failure'.*?</p>", page).group(0), ""),
                         before, "the retained page is not the last verified page plus one banner")
        sidecar = self.s.sidecar(PLAN)
        self.assertTrue(sidecar.get("failure"))
        self.assertEqual(sidecar.get("repair"),
                         f"python3 vault/tools/tropo-render-roadmap.py --refresh-releases --plan {PLAN}")

    def _narrowing_studio(self) -> ReleaseStudio:
        """The installed-authority Studio (AC6's): narrowing a record's audience is a real
        source write there (dropping its crossing scope makes it `private`, signed to the
        inner group, narrower than the crew the pages are published for)."""
        a = _authority_studio(self._tmp / "authority")
        first = adapter.refresh_plans(a.root, gesture="fixture")
        _planted(first.written == [PLAN, PLAN2], f"the authority fixture wrote {first.written}")
        _planted(M1 in (a.sidecar(PLAN).get("contributors") or []), "the crew page does not list M1")
        return a

    def test_lost_visibility_withholds_the_old_page(self):
        a = self._narrowing_studio()
        a.edit(M1, "extraction_scope", None)               # narrowed: now the inner group's
        a.freshen(M1)
        _planted(not adapter.publication_audience(a.root, adapter.load_release_definition(a.root))
                 .visible([M1]), "the audience can still see the narrowed member")
        with mock.patch.object(work_view, "render_page", _Raise()):
            result = adapter.refresh_after_write(a.root, [M1], gesture="visibility-lost")
        self.assertEqual(result.plans[PLAN].state, "unavailable")
        self.assertEqual(a.sidecar(PLAN).get("state"), "unavailable")
        page = a.text(PLAN)
        self.assertNotIn("Crew-visible member", page, "content was retained after the audience lost sight of it")
        self.assertIn("Release page unavailable", page)

    def test_an_index_failure_withholds_the_page_that_lists_the_touched_uid(self):
        a = self._narrowing_studio()
        a.edit(M1, "extraction_scope", None)               # the write narrowed it; its refresh failed
        before_two = a.text(PLAN2)
        result = adapter.refresh_after_write(a.root, [M1], gesture="close", index_ok=False)
        self.assertEqual(result.plans.get(PLAN).state if PLAN in result.plans else None, "unavailable")
        self.assertEqual(a.sidecar(PLAN).get("state"), "unavailable")
        self.assertNotIn("Crew-visible member", a.text(PLAN), "unverified content was retained")
        self.assertNotIn(PLAN2, result.plans, "a page with no relation to the touched uid was selected")
        self.assertEqual(a.text(PLAN2), before_two)

    def test_a_newly_related_record_on_a_failed_index_leaves_no_current_page(self):
        self.s.write(DECISION, type="decision", title="New decision", status="design", state="active",
                     refs=[PLAN2], modified="2026-10-02")
        result = adapter.refresh_after_write(self.s.root, [DECISION], gesture="list", index_ok=False)
        self.assertIn(PLAN2, result.plans, "a page newly related to the touched record stayed current")
        self.assertState(PLAN2, "stale")
        self.assertIn("Stale: the last refresh failed", self.s.text(PLAN2))

    def test_a_changed_definition_on_a_failed_index_withholds_every_page(self):
        self.s.definition(uid=DEFINITION, declare=False, scope="private")
        result = adapter.refresh_after_write(self.s.root, [DEFINITION], gesture="raw-edit", index_ok=False)
        for plan_uid in (PLAN, PLAN2):
            with self.subTest(plan=plan_uid):
                self.assertIn(plan_uid, result.plans, "a changed definition left a page current")
                self.assertState(plan_uid, "unavailable")

    def test_a_tampered_page_is_withheld(self):
        self.s.page(PLAN).write_text(self.s.text(PLAN) + "<p>tampered</p>", encoding="utf-8")
        self.s.edit(M1, "status", "review")
        with mock.patch.object(work_view, "render_page", _Raise()):
            adapter.refresh_after_write(self.s.root, [M1], gesture="tamper")
        self.assertState(PLAN, "unavailable")
        self.assertNotIn("tampered", self.s.text(PLAN))

    def test_the_repair_command_regenerates_and_clears(self):
        self.s.edit(M1, "status", "review")
        with mock.patch.object(work_view, "render_page", _Raise()):
            adapter.refresh_after_write(self.s.root, [M1], gesture="render-failure")
        _planted(self.s.sidecar(PLAN).get("state") == "stale", "the failure did not mark the page stale")
        result = adapter.refresh_plans(self.s.root, [PLAN], gesture="repair")
        self.assertEqual(result.plans[PLAN].state, "current")
        sidecar = self.s.sidecar(PLAN)
        self.assertEqual((sidecar.get("state"), sidecar.get("failure"), sidecar.get("repair")),
                         ("current", None, None))
        self.assertNotIn("release-refresh-failure", self.s.text(PLAN))
        self.assertIn("<b>review</b>", self.s.text(PLAN))

    def test_probe_locks_are_takeable_inside_the_adapter(self):
        probes = {}
        real = work_view.render_page
        root = self.s.root

        def probing(model):
            import fcntl
            with lock_transaction.exclusive_workspace_lock(path=root / ".tropo-studio" / "probe-ignition.lock"):
                probes["workspace"] = True
            with index_surfaces.index_write_lock(root, timeout_seconds=2):
                probes["index"] = True
            lock = root / "boards" / "releases" / ".publish.lock"
            with open(lock, "a") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                probes["publication"] = True
                fcntl.flock(handle, fcntl.LOCK_UN)
            return real(model)

        self.s.edit(M1, "status", "review")
        with mock.patch.object(work_view, "render_page", probing):
            result = adapter.refresh_after_write(self.s.root, [M1], gesture="probe")
        self.assertEqual(result.plans[PLAN].state, "current")
        self.assertEqual(probes, {"workspace": True, "index": True, "publication": True})

    def test_a_call_inside_the_workspace_lock_is_refused(self):
        before = self.s.text(PLAN)
        self.s.edit(M1, "status", "review")
        with lock_transaction.exclusive_workspace_lock(path=self.s.root / ".tropo-studio" / "ignition-fixture.lock"):
            result = adapter.refresh_after_write(self.s.root, [M1], gesture="inside-lock")
        self.assertIn("workspace lock", str(result.refused), "the adapter ran inside the workspace lock")
        self.assertEqual(self.s.text(PLAN), before, "a page was written inside the workspace lock")

    def test_a_reentrant_call_and_a_child_loop_are_refused(self):
        inner, child = {}, {}
        real = work_view.render_page
        root = self.s.root

        def looping(model):
            # One shot: with the guard removed the nested call renders too, and must not recurse
            # (round 2, RA19: the unguarded loop aborted the interpreter instead of failing).
            if inner.get("entered"):
                return real(model)
            inner["entered"] = True                  # set BEFORE the nested call, which renders too
            inner["result"] = adapter.refresh_after_write(root, [M1], gesture="re-entrant")
            code = ("import sys; sys.path.insert(0, %r); from lib import release_board_refresh as a; "
                    "r = a.refresh_after_write(%r, [%r], gesture='child'); print(r.refused)") % (
                        str(TOOLS), str(root), M1)
            done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                                  env={**os.environ}, timeout=120)
            child["stdout"] = done.stdout
            return real(model)

        self.s.edit(M1, "status", "review")
        with mock.patch.object(work_view, "render_page", looping):
            outer = adapter.refresh_after_write(self.s.root, [M1], gesture="outer")
        self.assertEqual(outer.plans[PLAN].state, "current")
        self.assertIn("process guard", str(inner["result"].refused))
        self.assertIn("process guard", child.get("stdout", ""), "a child process started inside the call looped")

    def test_the_adapter_never_raises_into_its_caller(self):
        with mock.patch.object(adapter, "_Context", side_effect=RuntimeError("boom")):
            result = adapter.refresh_after_write(self.s.root, [M1], gesture="raise")
        self.assertEqual(result.error, "RuntimeError")

    # -- round 2 and 3 pins (Talos T110) --------------------------------------------------------
    def test_the_process_guard_refuses_an_inherited_marker(self):
        """RA19: a process that inherited the marker (a child the adapter started) is refused."""
        before = self.s.text(PLAN)
        self.s.edit(M1, "status", "review")
        with mock.patch.dict(os.environ, {adapter.ADAPTER_ENV: "4242"}):
            result = adapter.refresh_after_write(self.s.root, [M1], gesture="child")
        self.assertEqual(result.refused, "re-entrant call refused by the process guard",
                         "a call under an inherited marker was not refused by the process guard")
        self.assertEqual(self.s.text(PLAN), before)

    def test_a_stale_page_is_repaired_by_the_next_unchanged_call(self):
        """RA23, stale shape: the failure records the failing fingerprint; the next call must still render."""
        self.s.edit(M1, "status", "review")
        with mock.patch.object(work_view, "render_page", _Raise()):
            adapter.refresh_after_write(self.s.root, [M1], gesture="fail")
        _planted(self.s.sidecar(PLAN).get("state") == "stale", "the failure did not leave a stale page")
        adapter.refresh_after_write(self.s.root, [M1], gesture="again")
        sidecar = self.s.sidecar(PLAN)
        self.assertEqual((sidecar.get("state"), sidecar.get("failure")), ("current", None),
                         "a stale page with unchanged sources was never repaired")
        self.assertNotIn("release-refresh-failure", self.s.text(PLAN))
        self.assertIn("<b>review</b>", self.s.text(PLAN))

    def test_an_unavailable_page_is_repaired_by_the_next_unchanged_call(self):
        """RA23, unavailable shape."""
        self.s.page(PLAN).write_text(self.s.text(PLAN) + "<p>tampered</p>", encoding="utf-8")
        self.s.edit(M1, "status", "review")
        with mock.patch.object(work_view, "render_page", _Raise()):
            adapter.refresh_after_write(self.s.root, [M1], gesture="fail")
        _planted(self.s.sidecar(PLAN).get("state") == "unavailable", "the failure did not withhold the page")
        adapter.refresh_after_write(self.s.root, [M1], gesture="again")
        self.assertEqual(self.s.sidecar(PLAN).get("state"), "current",
                         "an unavailable page with unchanged sources was never repaired")
        self.assertNotIn("Release page unavailable", self.s.text(PLAN))

    def test_a_repeated_failure_leaves_exactly_one_banner(self):
        """RA22: AC5's 'one stale banner', across two consecutive failures."""
        for status in ("review", "blocked"):
            self.s.edit(M1, "status", status)
            with mock.patch.object(work_view, "render_page", _Raise()):
                adapter.refresh_after_write(self.s.root, [M1], gesture="fail")
        self.assertState(PLAN, "stale")
        self.assertEqual(self.s.text(PLAN).count("id='release-refresh-failure'"), 1,
                         "a repeated failure stacked stale banners")

    def test_publication_holds_its_lock_while_the_page_and_sidecar_are_replaced(self):
        """RA21: boards/releases/.publish.lock is held across both replacements."""
        import fcntl
        held = []
        real = work_view.atomic_text
        lock = self.s.root / "boards" / "releases" / ".publish.lock"

        def probing(path, text):
            if Path(path).parent.name == "releases":
                with open(lock, "a") as handle:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        held.append(Path(path).name)
                    else:
                        fcntl.flock(handle, fcntl.LOCK_UN)
            return real(path, text)

        self.s.edit(M1, "status", "review")
        with mock.patch.object(work_view, "atomic_text", probing):
            result = adapter.refresh_after_write(self.s.root, [M1], gesture="lock")
        _planted(result.written == [PLAN], f"the refresh wrote {result.written}")
        self.assertEqual(sorted(held), [f"{PLAN}.html", f"{PLAN}.json"],
                         "the page or sidecar was replaced without the publication lock held")

    def test_a_plan_with_no_page_on_a_failed_index_gets_an_unavailable_page(self):
        """A plan born while its caller's index refresh failed: never a current-looking page."""
        born = "9a0a0007"
        self.s.write(born, type="release-plan", title="Born while the index failed", status="design",
                     state="active", release_version="1.108.0", dev_spec_uids=[], modified="2026-10-02")
        result = adapter.refresh_after_write(self.s.root, [born], gesture="mint", index_ok=False)
        self.assertEqual(result.plans[born].state if born in result.plans else None, "unavailable",
                         "a plan with no page on a failed index got no page")
        page = self.s.text(born)
        self.assertIn("Release page unavailable", page)
        self.assertNotIn("Born while the index failed", page)
        self.assertEqual(self.s.sidecar(born).get("repair"),
                         f"python3 vault/tools/tropo-render-roadmap.py --refresh-releases --plan {born}")


# =========================================================================== #
# AC6: the publication audience is one declared, verified group.               #
# =========================================================================== #
SEED_HEX = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"   # AV1 TEST seed
AUTHORITY_UID, SIGNING_KEY_UID = "a1b2c3d4", "e5f6a7b8"
CREW, INNER, EXTRA, UNKNOWN, INACTIVE = "c4e00001", "c4e00002", "c4e00003", "0badbeef", "c4e00004"
ALICE, BOB = "aaaa1111", "bbbb1111"


def _install_authority(root: Path, *, extra_group: bool = False, inactive_group: bool = False) -> None:
    """The on-disk install layout `tropo-group-authority install` produces, signed with the TEST seed.

    crew = {principal, alice, bob} and includes inner = {principal, alice}; the legacy
    `private` alias resolves to inner, so a record with no crossing scope is NARROWER than crew.
    `inactive_group` adds a signed group whose status is not active (the B4a helper's shape:
    no semantic hash, no source file)."""
    import lib.audience_gate as gate
    import lib.group_authority as ga
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from lib.group_contract import semantic_hash
    seed = bytes.fromhex(SEED_HEX)
    public = ga.public_key_base64(Ed25519PrivateKey.from_private_bytes(seed).public_key())

    def group(uid, slug, members, includes=(), status="active"):
        g = {"uid": uid, "type": "group", "slug": slug, "title": slug.title(), "description": f"Purpose of {slug}.",
             "owner": PRINCIPAL, "members": list(members), "includes_groups": list(includes),
             "status": status, "version": 1}
        g["semantic_hash"] = semantic_hash(g) if status == "active" else None
        return g

    groups = [group(CREW, "crew", [PRINCIPAL, ALICE, BOB], [INNER]), group(INNER, "inner", [PRINCIPAL, ALICE])]
    if extra_group:
        groups.append(group(EXTRA, "extra", [PRINCIPAL]))
    if inactive_group:
        groups.append(group(INACTIVE, "draft-group", [PRINCIPAL], status="draft"))   # the only non-active status
    claims = [{"principal_uid": uid, "principal_class": cls, "status": "active",
               "source_authority_uid": AUTHORITY_UID, "source_revision": "1"}
              for uid, cls in ((PRINCIPAL, "human"), (ALICE, "agent-executive"), (BOB, "agent-executive"))]
    groups_bytes = ga.build_groups_jsonl(groups)
    principals = ga.build_principals_jsonl(claims)
    policy = ga.build_audience_policy(private_group_uid=INNER)
    manifest = ga.build_artifact_manifest({"groups.jsonl": groups_bytes, "principals.jsonl": principals,
                                           "audience-policy.json": policy})
    fields = ga.build_authority_tuple(authority_uid=AUTHORITY_UID, groups_jsonl=groups_bytes,
                                      principals_jsonl=principals, audience_policy_json=policy,
                                      artifact_manifest_json=manifest, authority_generation=1,
                                      signing_key_uid=SIGNING_KEY_UID, previous_envelope_sha256=None)
    envelope = ga.canonical_envelope_bytes(ga.build_signed_envelope(fields, ga.sign_authority_tuple(fields, seed)))
    trust = {"accepted_keys": [ga.accept_authority_key(
        authority_uid=AUTHORITY_UID, key_uid=SIGNING_KEY_UID, public_key_b64=public,
        expected_fingerprint=ga.fingerprint(public), accepted_by=PRINCIPAL,
        accepted_at="2026-07-18T00:00:00Z")], "high_water": {}}
    artifacts = {"groups.jsonl": groups_bytes, "principals.jsonl": principals, "audience-policy.json": policy,
                 "artifact-manifest.json": manifest}
    verified = ga.verify_authority(signed_envelope=envelope, artifacts=artifacts, trust_record=trust,
                                   expected_fingerprint=ga.fingerprint(public))
    source = root / gate.DEFAULT_SOURCE_DIR
    if source.is_dir():
        shutil.rmtree(source)
    source.mkdir(parents=True)
    for g in groups:
        if g["status"] == "active":
            (source / f"{g['uid']}.json").write_text(json.dumps(g), encoding="utf-8")
    generation = f"{gate.AUTHORITY_DIR}/generations/{verified.authority_uid}/{verified.corpus_revision[:12]}"
    folder = root / generation
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in artifacts.items():
        (folder / name).write_bytes(data)
    (folder / ga.SIGNED_ENVELOPE_ARTIFACT).write_bytes(envelope)
    pin = {"schema_id": "tropo.group-authority-install/v1", "authority_uid": verified.authority_uid,
           "authority_generation": verified.authority_generation, "corpus_revision": verified.corpus_revision,
           "corpus_sha256": verified.corpus_sha256,
           "principal_directory_revision": verified.principal_directory_revision,
           "audience_policy_sha256": verified.audience_policy_sha256, "generation_dir": generation}
    (root / gate.INSTALLED_RELATIVE).parent.mkdir(parents=True, exist_ok=True)
    (root / gate.INSTALLED_RELATIVE).write_text(json.dumps(pin), encoding="utf-8")
    (root / gate.TRUST_RELATIVE).parent.mkdir(parents=True, exist_ok=True)
    (root / gate.TRUST_RELATIVE).write_text(json.dumps(trust), encoding="utf-8")
    gate.project_studio_registry(root)


def _authority_studio(base: Path, audience=CREW) -> ReleaseStudio:
    s = ReleaseStudio(base)
    shared = dict(state="active", extraction_scope="team-reference", modified="2026-09-30")
    s.write(PLAN, type="release-plan", title="Plan for the crew", status="design", release_version="1.103.0",
            dev_spec_uids=[M1, NARROW, SHIPPED], **shared)
    s.write(PLAN2, type="release-plan", title="Second crew plan", status="design", release_version="1.107.0",
            dev_spec_uids=[M3], **shared)
    s.write(M1, type="task", title="Crew-visible member", status="active", **shared)
    s.write(M3, type="task", title="Second plan member", status="active", **shared)
    s.write(NARROW, type="task", title="Narrower than the crew", status="active", state="active",
            modified="2026-09-30")
    s.write(SHIPPED, type="dev-spec", title="Shipped with the os audience", status="design", state="active",
            extraction_scope="ship", modified="2026-09-30")
    s.roadmap(["1.103.0", "1.107.0"], [])
    s.edit(ROADMAP, "extraction_scope", "team-reference")
    s.definition(audience=audience)
    _install_authority(s.root)
    s.build_index()
    return s


class AudienceIsADeclaredVerifiedGroup(unittest.TestCase):
    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac6-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _authority_studio(self._tmp)
        audience = adapter.publication_audience(self.s.root, adapter.load_release_definition(self.s.root))
        _planted((audience.mode, audience.label) == ("group", CREW), f"audience is {audience.mode}/{audience.label}")

    def refresh(self, plans=(PLAN,)):
        return adapter.refresh_plans(self.s.root, list(plans), gesture="ac6")

    def test_two_acting_agents_give_identical_pages(self):
        pages = []
        for agent in ("alice", "bob"):
            with mock.patch.dict(os.environ, {"TROPO_AGENT": agent}):
                result = self.refresh()
            _planted(result.written == [PLAN], f"the refresh as {agent} wrote {result.written}")
            pages.append(self.s.text(PLAN))
        self.assertEqual(pages[0], pages[1], "the page depends on who triggered the refresh")

    def test_a_narrower_record_is_withheld_and_counted(self):
        model = _model(self.refresh(), PLAN)
        members = (model.get("frozen") or {}).get("declared") or []
        self.assertNotIn(NARROW, _uids(members), "a record narrower than the publication group was published")
        self.assertEqual(sum(1 for m in members if m.get("withheld")), 1)
        self.assertGreaterEqual((model.get("withheld") or {}).get("count", 0), 1)
        page = self.s.text(PLAN)
        self.assertNotIn("Narrower than the crew", page)
        self.assertNotIn(NARROW, page)
        self.assertIn(WITHHELD, page)

    def test_a_reserved_os_record_is_admitted(self):
        model = _model(self.refresh(), PLAN)
        self.assertIn(SHIPPED, _uids((model.get("frozen") or {}).get("declared")),
                      "a shipped record with the reserved os audience was withheld")
        self.assertIn("Shipped with the os audience", self.s.text(PLAN))

    def test_the_private_alias_follows_the_policy_and_a_new_declaration_refreshes_every_page(self):
        first = self.refresh(plans=(PLAN, PLAN2))
        _planted(first.written == [PLAN, PLAN2], "both pages were not written")
        self.assertNotIn(NARROW, _uids((_model(first, PLAN).get("frozen") or {}).get("declared")))
        self.s.definition(audience=INNER)
        result = adapter.refresh_after_write(self.s.root, [DEFINITION], gesture="declare")
        self.assertEqual(result.written, [PLAN, PLAN2], "a changed declaration did not refresh every page")
        self.assertIn(NARROW, _uids((_model(result, PLAN).get("frozen") or {}).get("declared")),
                      "the private alias did not resolve to its signed group")
        self.assertEqual(self.s.sidecar(PLAN).get("audience"), INNER)

    def test_the_shape_check_refuses_a_list_a_slug_and_an_alias(self):
        for declared in ([CREW], "crew", "private"):
            with self.subTest(declared=declared):
                self.s.definition(audience=declared)
                result = self.refresh()
                self.assertEqual(result.plans[PLAN].state, "unconfigured")
                self.assertIn("shape check", str(self.s.sidecar(PLAN).get("failure")))
                self.assertNotIn("Plan for the crew", self.s.text(PLAN))

    def test_an_undeclared_audience_is_unconfigured(self):
        self.s.definition(declare=False)
        result = self.refresh()
        self.assertEqual(result.plans[PLAN].state, "unconfigured")
        page = self.s.text(PLAN)
        self.assertIn(UNCONFIGURED, page)
        self.assertIn(PLAN, page)
        for title in ("Plan for the crew", "Crew-visible member", "Shipped with the os audience"):
            self.assertNotIn(title, page)
        self.assertEqual(self.s.sidecar(PLAN).get("state"), "unconfigured")

    def test_a_group_the_resolver_cannot_resolve_is_unavailable(self):
        _planted(not self.s.page(PLAN).exists(), "the plan already has a page")
        self.s.definition(audience=UNKNOWN)
        result = self.refresh()
        self.assertEqual(result.plans[PLAN].state, "unavailable")
        self.assertNotIn("Plan for the crew", self.s.text(PLAN))
        # A selected plan with no page gets an unavailable page, never nothing and never content.
        self.assertIn("Release page unavailable", self.s.text(PLAN), "a plan with no page got no page")
        self.assertEqual((self.s.sidecar(PLAN).get("state"), self.s.sidecar(PLAN).get("repair")),
                         ("unavailable", f"python3 vault/tools/tropo-render-roadmap.py --refresh-releases --plan {PLAN}"))

    def test_an_unavailable_audience_is_not_rewritten_on_every_call(self):
        self.s.definition(audience=UNKNOWN)
        first = self.refresh()
        _planted(first.plans[PLAN].state == "unavailable", f"the page is {first.plans[PLAN].state}")
        stamps = self.s.age(PLAN)
        result = adapter.refresh_after_write(self.s.root, [M1], gesture="member")
        self.assertEqual((result.plans[PLAN].state, result.plans[PLAN].wrote), ("unavailable", False),
                         "an unchanged unavailable page was rewritten")
        self.assertEqual(self.s.mtimes(stamps), stamps)

    def test_a_stale_touched_row_is_refreshed_even_after_another_row_moved_the_index(self):
        """Round 3 pin (i): staleness is decided per row. The touched record was widened in source,
        then a DIFFERENT row was refreshed (the index database's mtime moved past the edit)."""
        first = self.refresh()
        _planted(NARROW not in _uids((_model(first, PLAN).get("frozen") or {}).get("declared")),
                 "the narrower record is not withheld to begin with")
        self.s.edit(NARROW, "extraction_scope", "team-reference")          # widened in source
        self.s.edit(M3, "status", "review")
        self.s.freshen(M3)                                                  # a different row: the db moves
        _planted((self.s.indexed(NARROW) or {}).get("extraction_scope") != "team-reference",
                 "NARROW's row is not stale")                               # it holds the path backfill
        _planted((self.s.root / "vault" / "00-index.sqlite").stat().st_mtime
                 > self.s.path(NARROW).stat().st_mtime, "the database is not newer than the edit")
        result = adapter.refresh_after_write(self.s.root, [NARROW], gesture="widen")
        self.assertIn(NARROW, _uids((_model(result, PLAN).get("frozen") or {}).get("declared")),
                      "a stale touched row was trusted because another row moved the database's mtime")
        self.assertEqual((self.s.indexed(NARROW) or {}).get("extraction_scope"), "team-reference")

    def test_a_withheld_record_that_left_still_refreshes_the_page_that_counted_it(self):
        """RA5: no relationship finds a record that left; the sidecar's withheld hash does."""
        left = "3e3b0006"
        self.s.write(left, type="task", title="Placed and narrower", status="active", state="active",
                     modified="2026-09-30")
        self.s.roadmap(["1.103.0", "1.107.0"], [(left, "1.103.0")])
        self.s.edit(ROADMAP, "extraction_scope", "team-reference")
        self.s.freshen(left)
        self.s.freshen(ROADMAP)
        first = self.refresh()
        _planted((_model(first, PLAN).get("withheld") or {}).get("count") == 2, "two records are not withheld")
        self.s.roadmap(["1.103.0", "1.107.0"], [])
        self.s.edit(ROADMAP, "extraction_scope", "team-reference")
        result = adapter.refresh_after_write(self.s.root, [left], gesture="left")      # no former release
        self.assertIn(PLAN, result.written, "the page that counted a withheld record was not refreshed when it left")
        self.assertEqual((_model(result, PLAN).get("withheld") or {}).get("count"), 1)

    def test_two_studio_definitions_make_the_declaration_ambiguous(self):
        """RA18: two of the Studio's own release-page definitions: no single declaration."""
        self.s.definition(uid="def00002", audience=CREW)
        result = self.refresh()
        self.assertEqual(result.plans[PLAN].state, "unconfigured",
                         "two Studio release-page definitions were read as one declaration")
        self.assertIn("two or more", str(self.s.sidecar(PLAN).get("failure")))

    def test_a_non_active_group_never_reaches_the_active_guard(self):
        """RA16, shown equivalent. A non-active (draft) group cannot be signed into an authority
        corpus (the builder refuses GROUP_INACTIVE before any write), the registry projects only
        active groups, and a uid the resolver does not hold reads GROUP_NOT_FOUND. So the
        adapter's `status != "active"` guard is unreachable today; it stays as dead defence."""
        import lib.audience_gate as gate
        import lib.group_authority as ga
        pin_before = (self.s.root / gate.INSTALLED_RELATIVE).read_bytes()
        with self.assertRaises(ga.GroupAuthorityError) as refused:
            _install_authority(self.s.root, inactive_group=True)
        self.assertIn("GROUP_INACTIVE", str(refused.exception))
        self.assertEqual((self.s.root / gate.INSTALLED_RELATIVE).read_bytes(), pin_before,
                         "the refused install wrote a pin")
        lookup = gate.load_resolver(self.s.root).resolve_group(INACTIVE)
        self.assertFalse(lookup.ok, "the resolver holds a group the authority never signed as active")
        self.assertEqual(getattr(lookup.error.code, "value", lookup.error.code), "GROUP_NOT_FOUND")
        self.s.definition(audience=INACTIVE)
        result = self.refresh()
        self.assertEqual(result.plans[PLAN].state, "unavailable")
        self.assertIn("does not resolve (GROUP_NOT_FOUND)", str(self.s.sidecar(PLAN).get("failure")))

    def test_a_new_authority_revision_refreshes_every_page(self):
        first = self.refresh(plans=(PLAN, PLAN2))
        _planted(first.written == [PLAN, PLAN2], "both pages were not written")
        before = self.s.sidecar(PLAN).get("authority")
        _install_authority(self.s.root, extra_group=True)
        result = adapter.refresh_after_write(self.s.root, [], gesture="authority-install")
        self.assertNotEqual(self.s.sidecar(PLAN).get("authority"), before)
        self.assertEqual(result.written, [PLAN, PLAN2], "a new authority revision left a page unrefreshed")

    def test_a_changed_audience_withholds_on_failure(self):
        self.refresh()
        self.s.definition(audience=INNER)
        with mock.patch.object(work_view, "render_page", _Raise()):
            result = adapter.refresh_after_write(self.s.root, [DEFINITION], gesture="declare")
        self.assertEqual(result.plans[PLAN].state, "unavailable")
        self.assertNotIn("Plan for the crew", self.s.text(PLAN))

    def test_a_pinned_mount_is_admitted_by_its_pin_and_a_typed_failure_withholds(self):
        """The derivation itself, over an in-memory graph whose one node sits in a mounted
        vault (a manifest at its root): admitted when the vault's pin names an equal-or-wider
        group, withheld with the typed code when no pin exists (this Studio has no production
        source of mount bindings, so the adapter itself passes none)."""
        import lib.audience_context as ac
        import lib.audience_gate as gate
        import lib.viewer_projection as vp
        mount = self._tmp / "mounted-vault"
        (mount / ".tropo").mkdir(parents=True)
        manifest = b"---\nuid: 'f0f0f0f0'\nvault_uid: mnt01\naudience: c4e00001\n---\n"
        (mount / ".tropo" / "vault-manifest.md").write_bytes(manifest)
        graph = vp.InMemoryGraphSource([], {"f0f0f0f1": {"uid": "f0f0f0f1", "path": "vault/files/f0f0f0f1.md"}},
                                       {"f0f0f0f1": mount})
        binding = ac.MountAudienceBinding(vault_uid="mnt01", manifest_path="mounted-vault/.tropo/vault-manifest.md",
                                          manifest_sha256=hashlib.sha256(manifest).hexdigest(),
                                          resolved_audience_group_uid=CREW)
        for bindings, expected in (([binding], work_view.ADMITTED), ((), "withheld:SEGMENT_BINDING_MISSING")):
            with self.subTest(pinned=bool(bindings)):
                audience = adapter.Audience("group", CREW, "rev", None, self.s.root, _graph=graph,
                                            _policy=gate.load_policy(self.s.root, mount_bindings=bindings))
                self.assertEqual(audience.admit(["f0f0f0f1"]), {"f0f0f0f1": expected})


# --------------------------------------------------------------------------- #
# CONTROLS: each mutates the REAL file in place, proves its targets red BY      #
# ASSERTION with the named phrases, and restores the exact bytes (also on       #
# SIGTERM / SIGINT / SIGHUP), verified by sha256. Pattern: the CONTROLS table   #
# and driver of test_scalar_reader_decodes_escapes_f015e63ea47d.py.             #
#   python3 -B vault/tools/tests/test_release_board_refresh_f015075f4be2.py --control NAME
#   ... --controls (all)        ... --list-controls                               #
# Exit 1 = every control run CAUGHT; 0 = any MISSED or VOID.                    #
# Builder B owns two AC5 controls that mutate call sites (roadmap-render-gates- #
# release, generic-failure-silent); they are not here.                          #
# --------------------------------------------------------------------------- #

MODULE = "tests.test_release_board_refresh_f015075f4be2"
_AC3 = f"{MODULE}.PlannedFrozenAndEvidenceStayApart"
_AC4 = f"{MODULE}.UnchangedFingerprintWritesNothing"
_AC5 = f"{MODULE}.FailureNeverUndoesTheWrite"
_AC6 = f"{MODULE}.AudienceIsADeclaredVerifiedGroup"

CONTROLS = {
    # ---- AC3 ----
    "refs-become-scope": dict(
        file="lib/work_view.py",
        old="        members = fan_in_members(plan_front)\n",
        new="        members = fan_in_members(plan_front) + [str(r) for r in plan_front.get('refs') or []]\n",
        tests=[f"{_AC3}.test_a_context_ref_never_becomes_scope"],
        phrases=["a refs entry entered the frozen membership"]),
    "status-as-acceptance": dict(
        file="lib/work_view.py",
        old="    accepted = VR.is_pass(latest)\n",
        new="    accepted = VR.is_pass(latest) or str(front.get('status') or '').lower() == 'done'\n",
        tests=[f"{_AC3}.test_a_source_status_is_never_acceptance"],
        phrases=["a status of done with no receipt was shown as accepted"]),
    "assign-shared-placements": dict(
        file="lib/work_view.py",
        old="    ambiguous = len(declaring) > 1\n",
        new="    ambiguous = len(declaring) > 1 and declaring[0] != plan_uid\n",
        tests=[f"{_AC3}.test_a_shared_version_is_labelled_and_never_attributed"],
        phrases=["a shared version's placement was attributed to one plan"]),
    # ---- AC4 ----
    "always-rewrite": dict(
        file="lib/release_board_refresh.py",
        old='    if not force and saved.get("state") == "current" and saved.get("fingerprint") == fp:\n',
        new="    if False:\n",
        tests=[f"{_AC4}.test_an_unchanged_refresh_does_not_touch_the_page"],
        phrases=["an unchanged fingerprint rewrote the page"]),
    "history-uses-now": dict(
        file="lib/work_view.py",
        old="        facts = history_facts(root, [plan_uid] + item_uids, days, now=anchor, loaded=loaded)\n",
        new="        facts = history_facts(root, [plan_uid] + item_uids, days, now=None, loaded=loaded)\n",
        tests=[f"{_AC4}.test_two_wall_clock_dates_give_identical_bytes"],
        phrases=["the same sources gave different bytes on two dates"]),
    "clock-in-footer": dict(
        file="lib/work_view.py",
        old="              f\" · checkpoint {_v(model.get('checkpoint') or 'none')}</p>\"\n",
        new="              f\" · checkpoint {_v(model.get('checkpoint') or 'none')} · rendered \"\n"
            "              f\"{_dt.datetime.now(_dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%SZ')}</p>\"\n",
        tests=[f"{_AC4}.test_two_wall_clock_dates_give_identical_bytes"],
        phrases=["the same sources gave different bytes on two dates"]),
    # ---- AC5 ----
    "retain-after-visibility-lost": dict(
        file="lib/work_view.py",
        old="                verified = still_visible(list(contributors)) is True\n",
        new="                verified = True\n",
        tests=[f"{_AC5}.test_lost_visibility_withholds_the_old_page"],
        phrases=["'stale' != 'unavailable'"]),
    "render-inside-lock": dict(
        file="lib/release_board_refresh.py",
        old="    if lock_transaction is not None and lock_transaction._holding_workspace_lock():\n",
        new="    if False:\n",
        tests=[f"{_AC5}.test_a_call_inside_the_workspace_lock_is_refused"],
        phrases=["the adapter ran inside the workspace lock"]),
    "index-failure-marks-stale": dict(
        file="lib/release_board_refresh.py",
        old="        return _index_failure(_Context(root, spelled), touched, former_releases, touched)\n",
        new="        return _index_failure(_Context(root, spelled), touched, former_releases, ())\n",
        tests=[f"{_AC5}.test_an_index_failure_withholds_the_page_that_lists_the_touched_uid"],
        phrases=["'stale' != 'unavailable'"]),
    "failed-discovery-old-contributors-only": dict(
        file="lib/release_board_refresh.py",
        old="    selected = related | listed | (set(sidecars) if (uncertain or definition_touched) else set())\n",
        new="    selected = listed\n",
        tests=[f"{_AC5}.test_a_newly_related_record_on_a_failed_index_leaves_no_current_page",
               f"{_AC5}.test_a_changed_definition_on_a_failed_index_withholds_every_page"],
        phrases=["a page newly related to the touched record stayed current",
                 "a changed definition left a page current"]),
    # ---- AC6 ----
    "audience-is-the-actor": dict(
        file="lib/release_board_refresh.py",
        old="            return self._admit_by_policy(uids)\n",
        new=("            from lib import orient_boot_current as _obc, viewer_projection as _vp\n"
             "            _seen = _vp.ViewerProjection.from_repo_root(self.root).filter_visible_uids(\n"
             "                uids, _vp.Viewer(principal_uid=_obc.principal_for(self.root, os.environ['TROPO_AGENT'])))\n"
             "            return {u: ADMITTED if u in set(_seen.value or ()) else 'withheld:actor' for u in uids}\n"),
        tests=[f"{_AC6}.test_two_acting_agents_give_identical_pages"],
        phrases=["the page depends on who triggered the refresh"]),
    "reader-access-is-authority": dict(
        file="lib/release_board_refresh.py",
        old="            return self._admit_by_policy(uids)\n",
        new=("            from lib import viewer_projection as _vp\n"
             "            _first = sorted(self._policy.resolver.resolve_group(self.label).value['direct_member_uids'])[0]\n"
             "            _seen = _vp.ViewerProjection.from_repo_root(self.root).filter_visible_uids(\n"
             "                uids, _vp.Viewer(principal_uid=_first))\n"
             "            return {u: ADMITTED if u in set(_seen.value or ()) else 'withheld:reader' for u in uids}\n"),
        tests=[f"{_AC6}.test_a_narrower_record_is_withheld_and_counted"],
        phrases=["a record narrower than the publication group was published"]),
    "group-only-admission": dict(
        file="lib/release_board_refresh.py",
        old="                verdict = self._policy.can_reference(self.label, target)\n",
        new="                verdict = self._policy.resolver.is_equal_or_wider(segment, self.label)\n",
        tests=[f"{_AC6}.test_a_reserved_os_record_is_admitted"],
        phrases=["a shipped record with the reserved os audience was withheld"]),
    # ---- round 2 and 3 pins (Talos T110's mutants RA3..RA24, and the siblings) ----
    "unknown-plan-written": dict(
        file="lib/release_board_refresh.py",
        old="if uid in known else", new="if uid else",
        tests=[f"{_AC3}.test_an_unknown_plan_uid_writes_nothing"],
        phrases=["('current', True) != ('unknown', False)"]),
    "stale-row-never-freshened": dict(                                              # RA8
        file="lib/release_board_refresh.py",
        old="    failed = [uid for uid in _stale_rows(root, touched) if not _freshen(root, uid)]\n",
        new="    failed = []\n",
        tests=[f"{_AC4}.test_a_touched_record_missing_from_the_index_is_freshened_before_the_render"],
        phrases=["the touched record was rendered from a stale index"]),
    "row-staleness-by-database-mtime": dict(                                        # round 3 pin (i)
        file="lib/release_board_refresh.py",
        old="            if row is None or not _row_is_current(module, root, uid, path, row[0]):\n",
        new="            if row is None or path.stat().st_mtime > database.stat().st_mtime:\n",
        tests=[f"{_AC6}.test_a_stale_touched_row_is_refreshed_even_after_another_row_moved_the_index"],
        phrases=["a stale touched row was trusted because another row moved the database's mtime"]),
    "freshen-every-touched-row": dict(                                              # exactness (cost)
        file="lib/release_board_refresh.py",
        old="            if row is None or not _row_is_current(module, root, uid, path, row[0]):\n",
        new="            if True:\n",
        tests=[f"{_AC4}.test_an_unchanged_touched_row_is_not_refreshed_again"],
        phrases=["the adapter failed: AssertionError"]),
    "list-expands-to-nothing": dict(                                                # RA7
        file="lib/release_board_refresh.py",
        old="            rows = list_rows.read_rows(data)\n", new="            rows = []\n",
        tests=[f"{_AC4}.test_a_touched_list_reaches_the_records_its_rows_name"],
        phrases=["a touched list did not reach the page of the record its row names"]),
    "former-release-skipped-by-pre-check": dict(                                    # RA3
        # Round 9 re-anchored (Argus A212: the cheap path IS the relation rule). The former-release guard is
        # gone: the cheap path hands the former releases to the rule. The mutant drops them from that call.
        file="lib/release_board_refresh.py",
        old="    affected, uncertain = relation_rule(expanded, former_releases, plans, roadmap, records, sidecars)\n",
        new="    affected, uncertain = relation_rule(expanded, (), plans, roadmap, records, sidecars)\n",
        tests=[f"{_AC4}.test_a_former_release_alone_reaches_the_page_the_record_left",
               f"{MODULE}.NoPageAffectedIsDecidedOnSourceBytes.test_a_former_release_is_never_called_unaffected"],
        phrases=["a call carrying a former release was called unaffected"]),
    "former-release-not-normalized": dict(                                          # RA9
        file="lib/release_board_refresh.py",
        old="    releases = {R.normalize_release(value)[0] for value in former_releases}\n",
        new="    releases = {str(value) for value in former_releases}\n",
        tests=[f"{_AC4}.test_a_former_release_is_normalized_before_it_names_a_plan"],
        phrases=["an unnormalized former release missed its plan"]),
    "placement-release-not-normalized": dict(                                       # RA9, placement side
        file="lib/release_board_refresh.py",
        old="        releases |= {row.normalized_release for row in rows if row.record == uid}\n",
        new="        releases |= {row.release for row in rows if row.record == uid}\n",
        tests=[f"{_AC4}.test_a_placement_is_matched_by_its_normalized_release"],
        phrases=["a placement spelled v1.103 did not reach the 1.103.0 plan"]),
    "pre-check-ignores-placements": dict(                                           # round 3 pin (ii)
        # Round 5 rebuilt the pre-check on bytes: the roadmap's placements are the uid literals of
        # its front matter, so the mutant drops a roadmap's literals (same name, same target).
        # Round 9 re-anchored: the cheap path reads placements from the roadmap selection it asserts from
        # source; the mutant hands the rule no roadmap.
        file="lib/release_board_refresh.py",
        old="    return R.Selection(roadmap=parsed[0] if parsed else None, unreadable=unreadable)\n",
        new="    return R.Selection(roadmap=None, unreadable=unreadable)\n",
        tests=[f"{_AC4}.test_a_stale_roadmap_row_does_not_hide_a_placement"],
        phrases=["a stale roadmap row hid a placement from the pre-check"]),
    "unconfigured-rewritten": dict(                                                 # RA24
        file="lib/release_board_refresh.py",
        old='        if not force and saved.get("state") == "unconfigured" and saved.get("fingerprint") == fp:\n',
        new="        if False:\n",
        tests=[f"{_AC4}.test_an_unchanged_unconfigured_page_is_not_rewritten"],
        phrases=["an unchanged unconfigured page was rewritten"]),
    "guard-never-refuses": dict(                                                    # RA19
        file="lib/release_board_refresh.py",
        old='    if getattr(_GUARD, "depth", 0) or os.environ.get(ADAPTER_ENV):\n        yield False\n        return',
        new="    if False:\n        yield False\n        return",
        tests=[f"{_AC5}.test_the_process_guard_refuses_an_inherited_marker",
               f"{_AC5}.test_a_reentrant_call_and_a_child_loop_are_refused"],
        phrases=["a call under an inherited marker was not refused by the process guard",
                 "'process guard' not found in 'None'"]),
    "stale-counts-as-current": dict(                                                # RA23
        file="lib/release_board_refresh.py",
        old='    if not force and saved.get("state") == "current" and saved.get("fingerprint") == fp:\n',
        new='    if not force and saved.get("fingerprint") == fp:\n',
        tests=[f"{_AC5}.test_a_stale_page_is_repaired_by_the_next_unchanged_call",
               f"{_AC5}.test_an_unavailable_page_is_repaired_by_the_next_unchanged_call"],
        phrases=["a stale page with unchanged sources was never repaired",
                 "an unavailable page with unchanged sources was never repaired"]),
    "repeated-failure-stacks-banners": dict(                                        # RA22
        file="lib/work_view.py",
        old='            body = _STALE_BANNER.sub("", old)\n', new="            body = old\n",
        tests=[f"{_AC5}.test_a_repeated_failure_leaves_exactly_one_banner"],
        phrases=["a repeated failure stacked stale banners"]),
    "publication-takes-no-lock": dict(                                              # RA21
        file="lib/work_view.py",
        old="    with release_publication_lock(root):\n        atomic_text(page, document)\n        atomic_text(side, encoded)",
        new="    if True:\n        atomic_text(page, document)\n        atomic_text(side, encoded)",
        tests=[f"{_AC5}.test_publication_holds_its_lock_while_the_page_and_sidecar_are_replaced"],
        phrases=["the page or sidecar was replaced without the publication lock held"]),
    "no-page-plan-skipped-on-index-failure": dict(
        file="lib/release_board_refresh.py",
        old='        if plan_uid not in sidecars and plan_uid not in {plan["uid"] for plan in ctx.plans}:\n',
        new="        if plan_uid not in sidecars:\n",
        tests=[f"{_AC5}.test_a_plan_with_no_page_on_a_failed_index_gets_an_unavailable_page"],
        phrases=["a plan with no page on a failed index got no page"]),
    "withheld-hash-not-listed": dict(                                               # RA5
        file="lib/release_board_refresh.py",
        old="    return bool(contributors & set(touched) or withheld & {_hash_uid(plan_uid, uid) for uid in touched})\n",
        new="    return bool(contributors & set(touched))\n",
        tests=[f"{_AC6}.test_a_withheld_record_that_left_still_refreshes_the_page_that_counted_it"],
        phrases=["the page that counted a withheld record was not refreshed when it left"]),
    "two-definitions-not-ambiguous": dict(                                          # RA18
        file="lib/release_board_refresh.py",
        old='    if definition.get("ambiguous"):\n', new="    if False:\n",
        tests=[f"{_AC6}.test_two_studio_definitions_make_the_declaration_ambiguous"],
        phrases=["two Studio release-page definitions were read as one declaration"]),
    "unavailable-audience-rewritten": dict(
        file="lib/release_board_refresh.py",
        old='        if not force and saved.get("state") == "unavailable" and saved.get("failure") == failure \\\n',
        new='        if False and saved.get("state") == "unavailable" and saved.get("failure") == failure \\\n',
        tests=[f"{_AC6}.test_an_unavailable_audience_is_not_rewritten_on_every_call"],
        phrases=["an unchanged unavailable page was rewritten"]),
    "no-page-audience-unavailable-writes-nothing": dict(
        file="lib/release_board_refresh.py",
        old="        return _fail(ctx, plan_uid, failure)\n",
        new="        return PlanOutcome(plan_uid, 'unavailable', False, None, failure)\n",
        tests=[f"{_AC6}.test_a_group_the_resolver_cannot_resolve_is_unavailable"],
        phrases=["a plan with no page got no page"]),
}


def _run_tests(tests):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *tests],
                          cwd=str(TOOLS), capture_output=True, text=True, env=env, timeout=1800)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def run_control(name):
    import signal
    spec = CONTROLS[name]
    rc, out = _run_tests(spec["tests"])
    if rc != 0 or not re.search(r"^OK", out, re.MULTILINE):
        print(out[-3000:])
        print(f"CONTROL VOID {name}: the targets are not green unmutated (exit {rc})")
        return 0
    ran = re.search(r"^Ran (\d+) test", out, re.MULTILINE)
    print(f"baseline: green unmutated, ran {ran.group(1) if ran else '?'}")
    target = TOOLS / spec["file"]
    original = target.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    text = original.decode("utf-8")
    hits = text.count(spec["old"])
    if hits != 1:
        print(f"CONTROL VOID {name}: the anchor is found {hits} times in {spec['file']}, not once")
        return 0
    mutated = text.replace(spec["old"], spec["new"], 1)

    def restore():
        target.write_bytes(original)
        if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"RESTORE FAILED for {target}: bytes differ from the original")

    class _Interrupted(Exception):
        pass

    def on_signal(signum, _frame):
        raise _Interrupted(signum)

    previous = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        target.write_text(mutated, encoding="utf-8")
        if target.read_text(encoding="utf-8") != mutated:
            print(f"CONTROL VOID {name}: {spec['file']} does not hold the mutation")
            return 0
        print(f"CONTROL APPLIED {name}: {spec['file']}: {spec['old'].strip()!r} -> {spec['new'].strip()[:160]!r}")
        rc, out = _run_tests(spec["tests"])
    except _Interrupted as signum:
        print(f"CONTROL INTERRUPTED {name} by signal {signum}; restoring")
        return 0
    finally:
        restore()
        for s, handler in previous.items():
            signal.signal(s, handler)
        print(f"restored {spec['file']} byte-identical (sha256 {digest[:12]})")
    if rc == 0:
        print(f"MISSED {name}: the targets stayed green with the mechanism removed")
        return 0
    failures = re.findall(r"^FAIL: (\S+)", out, re.MULTILINE)
    errors = re.findall(r"^ERROR: (\S+)", out, re.MULTILINE)
    if errors or not failures:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red by error, not by assertion ({len(errors)} error(s))")
        return 0
    missing = [phrase for phrase in spec["phrases"] if phrase not in out]
    if missing:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red, but not for the intended reason; missing {missing}")
        return 0
    print(f"CAUGHT {name}: {len(failures)} assertion failure(s) in {sorted(set(failures))}")
    for phrase in spec["phrases"]:
        said = next(line for line in out.splitlines() if phrase in line)
        print(f"  asserted: {said.strip()[:240]}")
    for line in [line for line in out.splitlines() if line.startswith("AssertionError")][:4]:
        print(f"  {line.strip()[:240]}")
    return 1


# =========================================================================== #
# BUILDER B (Talos T110): the real callers, the renderer's release-page mode,  #
# the shipped definition and the status line: AC1, AC2, AC7, AC8, AC10.        #
#                                                                              #
# Every page in these classes comes from a REAL tool: each scratch Studio      #
# carries its own copy of every top-level tool and lib (so each tool's         #
# __file__-derived root is the scratch Studio, temp_studio.py's rule), and     #
# the tools run as subprocesses; the cockpit step runs the app's own route     #
# module. The AC2 walk never calls the renderer or the adapter.                #
#   PYTHONPATH=.:vault/tools python3 -B <this file> PlanBirthCreatesAnHonestPage -v
#   ... EveryNamedCallerRefreshesThePage / StatusShowsUntilRepaired /          #
#   PageIsPortable / ExistingBoardsAndCallersAreUnchanged                      #
# Builder B's controls join the CONTROLS table below (CONTROLS.update).        #
# =========================================================================== #
import contextlib as _b_contextlib  # noqa: E402
import importlib.util as _b_importlib_util  # noqa: E402
import io as _b_io  # noqa: E402
import time as _b_time  # noqa: E402

try:
    from .test_customer_event_bus import EVIDENCE_UIDS, LEGACY_REL, event_identity, legacy_line, write_evidence
    from .git_env import git_run, init_repo
except ImportError:
    from test_customer_event_bus import EVIDENCE_UIDS, LEGACY_REL, event_identity, legacy_line, write_evidence
    from git_env import git_run, init_repo

B_PRINCIPAL = "7b921d17"                              # the human principal, as in the cockpit's default identity
B_SEED_HEX = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"   # AV1 TEST seed
B_AUTHORITY, B_SIGNING_KEY = "a1b2c3d4", "e5f6a7b8"
B_ALICE, B_BOB = "aaaa1111", "bbbb1111"               # make_studio's alice and bob party uids
B_CREW, B_EXTRA = "c4e0b001", "c4e0b002"
B_DEFINITION = "def0b001"                             # the walk Studio's OWN release-page definition
B_PLAN_OTHER = "9a0b0002"                             # a second plan, on version 3.0.0
B_SPEC_V, B_ACT_V, B_RUN_V = "5bec0b01", "ac7a0b01", "f0a10b01"   # the spec tropo-verify verifies
B_SPEC_L = "5bec0b02"                                 # the spec tropo-lock-dev-spec locks (minted plan's version)
B_SPEC_L2 = "5bec0b03"                                # a second lock, on the other plan's version
B_LIST = "1157b001"                                   # alice's working list
B_PLAN_L = "b1a0b001"                                 # the plan tropo-lock-release-plan locks
B_VERIFY_STEP = "0b6b244c"
B_LOCK_MEMBERS = ("5ec0b001", "5ec0b002")
#: Not copied, as tests/temp_studio.py explains for PREFLIGHT_TOOL: with it present the
#: release lock evaluates lock-static preconditions this fixture plan was not built for.
B_EXCLUDED_TOOLS = ("tropo-release-preflight.py",)
B_REPAIR_ALL = "python3 vault/tools/tropo-render-roadmap.py --refresh-releases"
B_PARENT = "4d80abacc"                                # builder A's tip under builder B's changes (AC10's "before")
#: AC10's TARGET for the call added at a caller when no page is affected, as amended for v1.103 by
#: Mike's word (native ruling evt_18a966e2925916eb_00001621): 150 ms "measured on the real index" is
#: a REPORTED ENGINEERING TARGET, and exceeding it alone neither fails a test nor blocks the release.
#: A miss and an unmeasured caller are reported as what they are and never relabelled a performance
#: PASS; every correctness assertion stays. The test below measures a FIXTURE only; the real-corpus
#: figures are the builders' and the window's records, kept with their qualifications.
B_UNAFFECTED_TARGET_SECONDS = 0.150


def b_target_report(call_seconds, import_seconds, target_seconds) -> str:
    """The sentence the unaffected-call test prints: one figure against the reported target, labelled.
    The target is passed in (never a default), so a patched constant is read at the call, not at import."""
    figures = (call_seconds, import_seconds)
    if not all(isinstance(v, (int, float)) and v >= 0 for v in figures):   # NaN fails v >= 0 too
        return "UNMEASURED: no usable figure for the unaffected call; this is not a performance result"
    total = call_seconds + import_seconds
    side = "within" if total < target_seconds else "OVER"
    return (f"{side} the {target_seconds * 1000:.0f} ms engineering target: {total * 1000:.1f} ms "
            f"(call {call_seconds * 1000:.1f} ms + adapter import {import_seconds * 1000:.1f} ms); "
            f"a reported figure on a FIXTURE, not a performance verdict and not a gate")
B_TEST_REAL = ("import unittest\n\n\nclass Present(unittest.TestCase):\n"
               "    def test_ok(self):\n        self.assertTrue(True)\n\n\n"
               "if __name__ == '__main__':\n    unittest.main()\n")
B_RUN_PRESENT = "python3 -B vault/tools/tests/test_walk_receipt.py Present"
B_BREAKS = ("python3 -c \"import pathlib; p = pathlib.Path('vault/tools/tests/test_walk_receipt.py'); "
            "p.write_text(p.read_text().replace('assertTrue(True)', 'assertTrue(False)'))\" && " + B_RUN_PRESENT)
B_CLOCK = re.compile(r"\b\d{2}:\d{2}:\d{2}\b")
B_HOME = re.compile(r"(?<![\w.~-])(?:/(?:Users|home)/[^/\s<>'\"&;]+|[A-Za-z]:\\Users\\)")


def _b_record(uid: str, body: str = "Walk fixture record.\n", **fields) -> str:
    lines = [f"uid: '{uid}'"]
    for key, value in fields.items():
        if isinstance(value, list):
            lines.append(f"{key}: []" if not value else f"{key}:")
            lines += [f"  - {json.dumps(item) if isinstance(item, str) else item}" for item in value]
        else:
            lines.append(f"{key}: {json.dumps(value) if isinstance(value, str) else value}")
    return "---\n" + "\n".join(lines) + "\n---\n\n" + body


def _b_shipped_definition() -> Path | None:
    found = sorted((TOOLS.parent / "files").glob("release-page-the-shipped-definition-*.md"))
    return found[0] if found else None


def _b_section(page: str, title: str) -> str:
    """The text of one `<section><h2>title</h2>...</section>` of a page, or ''."""
    start = page.find(f"<h2>{title}</h2>")
    return page[start:page.find("</section>", start)] if start >= 0 else ""


def _b_app_node_modules():
    """(node_modules, where) for running the cockpit's route: this checkout's own, else the
    folder TROPO_APP_NODE_MODULES names, else the shared tree's (the repository's main
    worktree, through git's common dir, as tropo-verify --with-node-modules provisions a
    worktree). Only read; nothing is written there."""
    def usable(folder):
        return (folder / ".bin" / "tsx").is_file() and (folder / "next").is_dir()
    own = REPO / "tropo-app" / "node_modules"
    if usable(own):
        return own, "this checkout's tropo-app/node_modules"
    named = os.environ.get("TROPO_APP_NODE_MODULES")
    if named and usable(Path(named)):
        return Path(named), "TROPO_APP_NODE_MODULES"
    done = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=str(REPO),
                          capture_output=True, text=True, env=_clean_env())
    if done.returncode == 0 and done.stdout.strip():
        shared = Path(done.stdout.strip()).parent / "tropo-app" / "node_modules"
        if usable(shared):
            return shared, "the shared tree's tropo-app/node_modules (git common dir)"
    return None, "no tropo-app/node_modules with tsx and next here or in the shared tree"


def _b_tool_calls(folder: Path) -> list:
    """[{tool, at, shard, begin, end, exit}] for every wrapped tool call the tool log recorded
    under `folder` (lib/tool_log: one begin and one end line per call, appended in order to
    a shard; no argv is ever logged). `begin` and `end` are line positions in the shard."""
    calls = {}
    for shard in sorted(folder.rglob("*.jsonl")) if folder.is_dir() else []:
        for position, line in enumerate(shard.read_text(encoding="utf-8").splitlines()):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("k") == "begin":
                calls[row.get("i")] = {"tool": row.get("tool"), "at": row.get("at"), "shard": str(shard),
                                       "begin": position, "end": None, "exit": None}
            elif row.get("k") == "end" and row.get("i") in calls:
                calls[row["i"]].update(end=position, exit=row.get("exit"))
    return sorted(calls.values(), key=lambda call: (call["at"] or "", call["shard"], call["begin"]))


def _b_after(call: dict, earlier: dict) -> bool:
    """Did `call` begin after `earlier` ended? Line order within one shard; else the clock."""
    if call["shard"] == earlier["shard"]:
        return earlier["end"] is not None and call["begin"] > earlier["end"]
    return (call["at"] or "") >= (earlier["at"] or "")


_CALL_PROBE_ANCHOR = '    """Refresh every release page the gesture affected. Never raises (see the module doc)."""\n'
_CALL_PROBE = ('    _probe = os.environ.get("ADAPTER_CALL_LOG")\n'
               '    if _probe:\n'
               '        with open(_probe, "a") as _handle:\n'
               '            _handle.write(json.dumps({"pid": os.getpid(), "gesture": gesture, "touched": [str(u) for u in (touched or ())], '
               '"former": [str(r) for r in (former_releases or ())], "index_ok": bool(index_ok)}) + "\\n")\n')


class _CallerStudio:
    """A scratch Studio in which the REAL callers run (see the section note above): every
    top-level tool and lib but the release preflight, every capsule and template with its
    mint registry, the tool dispatcher, a studio identity, the three registered agents of
    test_customer_event_bus.make_studio, a human principal and a full index."""

    def __init__(self, base: Path, *, authority=False, declare=False, walk=False, shipped=True):
        base.mkdir(parents=True, exist_ok=True)
        self.base = base
        self.call_log = None          # set by count_adapter_calls()
        self.root = make_studio(base, "studio")
        self.telemetry = base / "telemetry"
        self.telemetry.mkdir(exist_ok=True)
        tools = self.root / "vault" / "tools"
        for tool in TOOLS.glob("*.py"):
            if tool.name not in B_EXCLUDED_TOOLS:
                shutil.copy2(tool, tools / tool.name)
        shutil.copytree(TOOLS / "lib", tools / "lib", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(TOOLS.parent / "capsules", self.root / "vault" / "capsules",
                        ignore=shutil.ignore_patterns("__pycache__"))
        scripts = self.root / ".tropo" / "scripts"
        scripts.mkdir(parents=True)
        shutil.copy2(REPO / ".tropo" / "scripts" / "tropo.py", scripts / "tropo.py")
        shutil.copytree(REPO / ".tropo" / "scripts" / "lib", scripts / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        (self.root / ".tropo" / "studio-identity.md").write_text(
            "---\nstudio_id: beef0000\nmint_prefix: beef\ncreated: '2026-07-26'\nminted_by: fixture\n"
            "hq_registered: false\nschema_version: 1\nentity_name: release-board-callers-studio\n---\n",
            encoding="utf-8")
        self.write(B_PRINCIPAL, type="principal", principal_class="human", title="The principal", name="founder",
                   status="active", state="active", modified="2026-09-01")
        shipped_record = _b_shipped_definition()
        if shipped and shipped_record is not None:
            shutil.copy2(shipped_record, self.root / "vault" / "files" / shipped_record.name)
        if walk:
            self._walk_records()
            self._lockable_plan()
        if authority:
            self.install_authority(1)
        if declare:
            (self.root / "vault" / "files" / f"{B_DEFINITION}.md").write_text(
                f"---\nuid: '{B_DEFINITION}'\ntype: board-definition\nname: release-page\ntitle: Release page\n"
                "intent: custom\nscope: query\nauthor: fixture\nstate: active\nmodified: '2026-09-01'\n"
                f"publication_audience: '{B_CREW}'\nsections:\n  - title: Planned work\n    query: the plan's placements\n"
                "    render: list\n---\n\nThe walk Studio's own release-page definition: it declares the crew.\n",
                encoding="utf-8")
        done = self.run("tropo-rebuild-index.py", "--vault-path", str(self.root), "--apply", "--skip-rehydrate")
        self.need(done, "the scratch Studio's full index build")

    # -- running ---------------------------------------------------------------
    def env(self, telemetry: Path | None = None, **extra) -> dict:
        if self.call_log is not None:
            extra.setdefault("ADAPTER_CALL_LOG", str(self.call_log))
        return _clean_env(TROPO_TELEMETRY_ROOT=str(telemetry or self.telemetry), TROPO_ORIGIN="test", **extra)

    # -- counting the adapter's calls (A213 2664: one call per gesture) ---------------
    def count_adapter_calls(self) -> None:
        """Put one line at the top of THIS scratch Studio's copy of `refresh_after_write` that appends {pid, gesture, touched, former, index_ok}
        to the file named by ADAPTER_CALL_LOG. Every tool and every child process the tools start inherits the variable, so a call made by a
        nested `rebuild-index --only` is counted with its own pid. The repository's adapter is not touched."""
        path = self.root / "vault" / "tools" / "lib" / "release_board_refresh.py"
        text = path.read_text(encoding="utf-8")
        _planted(text.count(_CALL_PROBE_ANCHOR) == 1, "the call-counting probe's anchor is not found exactly once in the adapter")
        path.write_text(text.replace(_CALL_PROBE_ANCHOR, _CALL_PROBE_ANCHOR + _CALL_PROBE, 1), encoding="utf-8")
        self.call_log = self.base / "adapter-calls.jsonl"

    def drain_calls(self) -> list:
        """The adapter calls logged since the last drain, in order; the log is emptied. [] when the Studio does not count."""
        if self.call_log is None or not self.call_log.exists():
            return []
        rows = [json.loads(line) for line in self.call_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.call_log.unlink()
        return rows

    def run(self, tool: str, *args: str, telemetry: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(self.root / "vault" / "tools" / tool), *args],
                              cwd=str(self.root), capture_output=True, text=True, env=self.env(telemetry),
                              timeout=600)

    @staticmethod
    def need(done, what: str) -> None:
        _planted(done.returncode == 0, f"{what} exited {done.returncode}:\n{done.stdout[-800:]}\n{done.stderr[-800:]}")

    # -- records ---------------------------------------------------------------
    def path(self, uid: str) -> Path:
        return self.root / "vault" / "files" / f"{uid}.md"

    def write(self, uid: str, body: str = "Walk fixture record.\n", **fields) -> Path:
        path = self.path(uid)
        path.write_text(_b_record(uid, body, **fields), encoding="utf-8")
        return path

    def append_front(self, uid: str, yaml_lines: str) -> None:
        """Append raw YAML (nested values) to one record's frontmatter."""
        path = self.path(uid)
        head, _sep, body = path.read_text(encoding="utf-8")[4:].partition("\n---\n")
        path.write_text("---\n" + head + "\n" + yaml_lines.rstrip("\n") + "\n---\n" + body, encoding="utf-8")

    def _walk_records(self) -> None:
        self.write(B_PLAN_OTHER, type="release-plan", title="The other release", status="design", state="active",
                   release_version="3.0.0", dev_spec_uids=[B_SPEC_V], modified="2026-09-02")
        self.write(B_SPEC_V, "Spec.\n", type="dev-spec", title="The verified spec", status="locked", state="active",
                   author="argus-a186", capsule_version="1.12", dev_spec_activation_uid=B_ACT_V,
                   modified="2026-09-02")
        self.append_front(B_SPEC_V, (
            "committed_substrate:\n  - target: x\n    change_class: NEW\n    description: d\n"
            "acceptance_criteria:\n  - id: AC1\n    behavior: the walk test passes\n    verify:\n"
            f"      method: automated\n      command: {json.dumps(B_RUN_PRESENT)}\n"
            f"      control: {json.dumps(B_BREAKS)}\n      evidence: the test passes\n"))
        # The receipt's run journal, linked both ways a reader looks for it: the activation
        # names its run (the page's reader), the run names its activation (tropo-close-dev's).
        self.write(B_ACT_V, type="activation", title="Activation of the verified spec", status="active",
                   state="active", dev_spec_uid=B_SPEC_V, pipeline_run_uid=B_RUN_V, modified="2026-09-02")
        self.write(B_RUN_V, type="pipeline-run", title="Run of the verified spec", status="active", state="active",
                   substrate_authored_by=B_ACT_V, modified="2026-09-02")
        folder = self.root / "vault" / "pipeline-runs" / f"dev-pipeline-{B_RUN_V}-2026-09-19"
        folder.mkdir(parents=True)
        rows = [{"event": "run_created", "ts": "2026-09-19T00:00:00Z", "span_id": "s0"},
                {"event": "step_declared", "ts": "2026-09-19T00:00:01Z", "step": B_VERIFY_STEP, "span_id": "s1",
                 "data": {"step_id": B_VERIFY_STEP, "verification_class": True}}]
        (folder / "run.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        tests = self.root / "vault" / "tools" / "tests"
        tests.mkdir(parents=True, exist_ok=True)
        (tests / "test_walk_receipt.py").write_text(B_TEST_REAL, encoding="utf-8")
        # tropo-lock-dev-spec's pipeline, the shape tests/temp_studio.py's lock tests plant.
        self.write("cd1fcd25", type="pipeline", title="dev-pipeline", status="active", version="2.0.0",
                   children=["0c6518ef", "fa3a49c8"])
        for uid, title in (("0c6518ef", "specify"), ("fa3a49c8", "build")):
            self.write(uid, type="pipeline", subtype="workflow-node", title=title, status="active")
        self.write(B_SPEC_L, type="dev-spec", title="The spec the walk locks", status="draft", state="active",
                   target_release="2.0.0", author="argus-a186", modified="2026-09-02")
        self.append_front(B_SPEC_L, ("acceptance_criteria:\n  - id: AC1\n    behavior: the lock appends its uid "
                                     "to the plan\n    verify:\n      method: automated\n      command: python3 -c pass\n"))
        self.write(B_SPEC_L2, type="dev-spec", title="The spec locked onto the other plan", status="draft",
                   state="active", target_release="3.0.0", author="argus-a186", modified="2026-09-02")
        self.append_front(B_SPEC_L2, ("acceptance_criteria:\n  - id: AC1\n    behavior: the lock appends its uid "
                                      "to the other plan\n    verify:\n      method: automated\n"
                                      "      command: python3 -c pass\n"))
        self.path(B_LIST).write_text(
            f"---\nuid: '{B_LIST}'\ntype: list\ntitle: alice working to-do\nowner: alice\nlist_kind: working\n"
            f"list_order: item_rank\ndata_path: vault/lists/{B_LIST}.jsonl\nstate: active\nmodified: '2026-09-01'\n"
            "---\n\n## Purpose\nAlice's working list.\n", encoding="utf-8")
        (self.root / "vault" / "lists").mkdir(parents=True, exist_ok=True)
        (self.root / "vault" / "lists" / f"{B_LIST}.jsonl").write_text("", encoding="utf-8")

    def _lockable_plan(self) -> None:
        """f1_s3_cases._lock_studio's shape: the substrate the REAL release lock fires over."""
        files = self.root / "vault" / "files"

        def entry(uid, **fields):
            lines = [f"{key}: {value}" for key, value in fields.items()]
            (files / f"{uid}.md").write_text("---\n" + f"uid: '{uid}'\n" + "\n".join(lines) + "\n---\n\n# " + uid
                                             + "\n", encoding="utf-8")
        for n, evidence in ((1, "e00b0001"), (2, "e00b0002")):
            entry(evidence, type="completion-report", title=f"'evidence {n}'", status="done")
        for root_uid, act in (("a00b0001", "ac70b001"), ("a00b0002", "ac70b002")):
            entry(root_uid, type="project", title="'activation root'", status="active", activation_uid=f"'{act}'")
        entry("0ef0b001", type="completion-report", title="'report one'")
        entry("0ef0b002", type="completion-report", title="'report two'")
        entry("b1ef0b01", type="design-brief", title="'lockable plan cycle brief'", status="locked")
        entry("634913c2", type="pipeline", title="release-pipeline", status="active", version="1.0.0",
              children="\n  - 57e90001")
        entry("57e90001", type="pipeline", subtype="workflow-node", title="assemble", status="active")
        for n, (spec, act, run, report, evidence, root_uid) in enumerate((
                ("5ec0b001", "ac70b001", "0bb0b001", "0ef0b001", "e00b0001", "a00b0001"),
                ("5ec0b002", "ac70b002", "0bb0b002", "0ef0b002", "e00b0002", "a00b0002")), start=1):
            (files / f"{spec}.md").write_text("---\n" + "\n".join([
                f"uid: '{spec}'", "type: dev-spec", f"title: 'Lockable member {n}'", "status: done",
                f"dev_spec_activation_uid: '{act}'", f"completion_report_uid: '{report}'",
                "references_cycle_brief: b1ef0b01", "implementation_brief_uids:", "  - b1ef0b01",
                "acceptance_evidence:", f"  - {evidence}"]) + "\n---\n\n# spec\n", encoding="utf-8")
            entry(act, type="activation", title=f"'act {n}'", status="done")
            (files / f"{run}.md").write_text("---\n" + "\n".join([
                f"uid: '{run}'", "type: pipeline-run", f"title: 'run {n}'", "status: done",
                f"activation: '{act}'", f"run_folder: 'vault/pipeline-runs/dev-run-{run}'"]) + "\n---\n\n# run\n",
                encoding="utf-8")
            folder = self.root / "vault" / "pipeline-runs" / f"dev-run-{run}"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "events.jsonl").write_text(json.dumps({
                "event": "dev_closed", "trace_id": act,
                "data": {"receipt_kind": "canonical-dev-close", "tested_sha": "a1b2c3d4" * 5,
                         "tested_commit_sha": "a1b2c3d4" * 5, "dev_spec_uid": spec, "activation_uid": act,
                         "pipeline_run_uid": run, "activation_root_uid": root_uid,
                         "journal": f".tropo-studio/pipeline-close/{act}.json", "verdict": "complete",
                         "closed": ["run", "activation", "root"]}}) + "\n", encoding="utf-8")
        lines = [f"uid: '{B_PLAN_L}'", "type: release-plan", "title: 'The lockable release'", "status: specify",
                 "state: active", "release_version: 9.9.9", "capsule_version: '1.10'",
                 "release_claims:", "  - patch", "capabilities_touched:", "  - cap00001",
                 "kernel_substrate_touched:", "  - vault/tools/tropo-publish-release.py",
                 "foundation:", "  - fnd00001", "ratchet_targets:", "  mike_gestures_max: 3",
                 "hub_summaries:", "  8dd772a0: test hub summary",
                 "dev_spec_uids:", *[f"  - {uid}" for uid in B_LOCK_MEMBERS]]
        (files / f"{B_PLAN_L}.md").write_text(
            "---\n" + "\n".join(lines) + "\n---\n\n# plan\n\n## Thesis\nOne claim-tiered release.\n\n"
            "## Ship Gates\n\nDefinition of Done: the declared checks pass.\n\n## Out of Scope\nNothing.\n",
            encoding="utf-8")

    # -- the authority, through the REAL tool -----------------------------------
    def install_authority(self, generation: int, *, extra: bool = False) -> list:
        """build, accept (generation 1) and install, each by tropo-group-authority.py; crew =
        {principal, alice, bob}, and the legacy `private` alias resolves to the crew."""
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        import lib.group_authority as ga
        from lib.group_contract import semantic_hash
        public = ga.public_key_base64(Ed25519PrivateKey.from_private_bytes(bytes.fromhex(B_SEED_HEX)).public_key())
        groups = self.root / "groups"
        groups.mkdir(exist_ok=True)
        for uid, slug, members in ((B_CREW, "crew", [B_PRINCIPAL, B_ALICE, B_BOB]),
                                   (B_EXTRA, "extra", [B_PRINCIPAL])):
            if uid == B_EXTRA and not extra:
                continue
            group = {"uid": uid, "type": "group", "slug": slug, "title": slug.title(),
                     "description": f"Purpose of {slug}.", "owner": B_PRINCIPAL, "members": members,
                     "includes_groups": [], "status": "active", "version": 1}
            group["semantic_hash"] = semantic_hash(group)
            (groups / f"{uid}.json").write_text(json.dumps(group), encoding="utf-8")
        claims = [{"principal_uid": uid, "principal_class": cls, "status": "active",
                   "source_authority_uid": B_AUTHORITY, "source_revision": "1"}
                  for uid, cls in ((B_PRINCIPAL, "human"), (B_ALICE, "agent-executive"), (B_BOB, "agent-executive"))]
        (self.base / "principals.json").write_text(json.dumps(claims), encoding="utf-8")
        (self.base / "seed.hex").write_text(B_SEED_HEX, encoding="utf-8")
        bundle = self.base / f"bundle-{generation}"
        args = ["build", "--corpus-root", str(self.root), "--authority-uid", B_AUTHORITY,
                "--signing-key-uid", B_SIGNING_KEY, "--authority-generation", str(generation),
                "--private-group-uid", B_CREW, "--signing-key-file", str(self.base / "seed.hex"),
                "--principals-file", str(self.base / "principals.json"), "--out-dir", str(bundle)]
        if generation > 1:
            args += ["--previous-envelope-file", str(self.base / f"bundle-{generation - 1}" / "signed-envelope.json")]
        runs = [self.run("tropo-group-authority.py", *args)]
        self.need(runs[-1], f"the authority build (generation {generation})")
        if generation == 1:
            runs.append(self.run("tropo-group-authority.py", "accept-fingerprint", "--corpus-root", str(self.root),
                                 "--authority-uid", B_AUTHORITY, "--key-uid", B_SIGNING_KEY, "--public-key", public,
                                 "--expected-fingerprint", ga.fingerprint(public), "--accepted-by", B_PRINCIPAL,
                                 "--accepted-at", "2026-07-18T00:00:00Z"))
            self.need(runs[-1], "the authority key acceptance")
        runs.append(self.run("tropo-group-authority.py", "install", "--corpus-root", str(self.root),
                             "--expected-fingerprint", ga.fingerprint(public), "--bundle-dir", str(bundle)))
        return runs

    def git_and_streams(self) -> None:
        """A git work tree (tropo-verify makes its worktrees from commits) in streams mode: the
        cutover marker minted over committed evidence, as test_v1102_slice_two_clones does
        (a planted all-zero baseline is refused inside a git work tree)."""
        (self.root / ".gitignore").write_text("vault/00-index*\nvault/00-archive-index*\nvault/00-project-tree*\n"
                                              "vault/events/00-events-index.sqlite*\n", encoding="utf-8")
        write_evidence(self.root)
        (self.root / LEGACY_REL).write_text(legacy_line("00000001", "legacy epoch") + "\n", encoding="utf-8")
        init_repo(self.root)
        git_run("add", "-A", cwd=self.root)
        git_run("commit", "-q", "-m", "walk studio", cwd=self.root)
        event_identity.mint_cutover_marker(self.root, evidence_uids=EVIDENCE_UIDS, enabled_by="fixture")
        (self.root / "vault" / "events" / "streams").mkdir(parents=True, exist_ok=True)
        (self.root / "vault" / "events" / "streams" / ".gitkeep").write_text("", encoding="utf-8")
        git_run("add", "-A", cwd=self.root)
        git_run("commit", "-q", "-m", "streams cutover", cwd=self.root)

    # -- pages -----------------------------------------------------------------
    def pages(self) -> dict:
        """{plan uid: (page text, sidecar bytes)} for every page under boards/releases."""
        folder = self.root / "boards" / "releases"
        out = {}
        for page in sorted(folder.glob("*.html")) if folder.is_dir() else []:
            side = page.with_suffix(".json")
            out[page.stem] = (page.read_text(encoding="utf-8"),
                              side.read_text(encoding="utf-8") if side.is_file() else "")
        return out


# =========================================================================== #
# AC1: creating a native release plan creates its page, honestly.             #
# =========================================================================== #
class PlanBirthCreatesAnHonestPage(unittest.TestCase):
    """The real `tropo-mint-id.py --type release-plan` in a fresh genesis-only Studio (no
    group authority: the audience is the Studio) and in one with an installed authority
    and no declared publication audience (the shipped definition declares none)."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac1-")).resolve()
        try:
            cls.alone = _CallerStudio(cls._tmp / "alone")
            cls.alone_birth = cls.alone.run("tropo-mint-id.py", "--type", "release-plan", "--author", "stranger",
                                            "--title", "A first release")
            cls.alone.need(cls.alone_birth, "the release-plan mint (standalone)")
            cls.alone_plan = cls.alone_birth.stdout.strip().splitlines()[-1]
            cls.held = _CallerStudio(cls._tmp / "held", authority=True)
            cls.held_birth = cls.held.run("tropo-mint-id.py", "--type", "release-plan", "--author", "stranger",
                                          "--title", "A held release")
            cls.held.need(cls.held_birth, "the release-plan mint (authority installed)")
            cls.held_plan = cls.held_birth.stdout.strip().splitlines()[-1]
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def page(self, studio, plan):
        return studio.pages().get(plan, ("", ""))

    def test_a_birth_creates_the_page_keyed_by_the_plan_uid(self):
        page, side = self.page(self.alone, self.alone_plan)
        self.assertTrue(page and side, "the release plan's birth created no page")
        self.assertEqual(sorted(self.alone.pages()), [self.alone_plan], "the birth wrote a page for another key")
        self.assertEqual(json.loads(side).get("plan_uid"), self.alone_plan)
        record = self.alone.path(self.alone_plan).read_text(encoding="utf-8")
        _planted("release_version: \"<!-- REQUIRED" in record,
                 "the minted plan's version is not the template placeholder, so 'keyed by uid' is not exercised")

    def test_a_standalone_page_names_its_empty_and_unlocked_states(self):
        page, side = self.page(self.alone, self.alone_plan)
        _planted(page, "no standalone page (test_a_birth_creates_the_page_keyed_by_the_plan_uid says why)")
        saved = json.loads(side)
        self.assertEqual((saved.get("audience"), saved.get("state")), ("studio", "current"))
        self.assertIn(NO_WORK_PLACED, page)
        self.assertIn(PLAN_NOT_LOCKED, page)
        order = [page.find(marker) for marker in ("class='checkpoint'", "<h2>Unfinished work</h2>",
                                                  "<h2>Planned work</h2>", "<h2>Frozen membership</h2>")]
        self.assertTrue(all(at >= 0 for at in order) and order == sorted(order),
                        f"the page does not open with one checkpoint line and the unfinished work: {order}")

    def test_an_undeclared_audience_gives_the_unconfigured_page(self):
        page, side = self.page(self.held, self.held_plan)
        self.assertTrue(page, "the release plan's birth created no page (authority installed)")
        saved = json.loads(side)
        self.assertEqual((saved.get("state"), saved.get("audience")), ("unconfigured", "unconfigured"))
        self.assertIn(UNCONFIGURED, page)
        self.assertIn(self.held_plan, page)
        self.assertIn("publication_audience", page, "the page does not name what declares the audience")
        self.assertNotIn("A held release", page, "the unconfigured page shows a fact about the plan's records")

    def test_neither_page_names_a_machine_path_a_clock_or_an_absolute_link(self):
        for studio, plan in ((self.alone, self.alone_plan), (self.held, self.held_plan)):
            page, side = self.page(studio, plan)
            _planted(page, f"no page for {plan}")
            for text in (page, side):
                with self.subTest(plan=plan, file="page" if text is page else "sidecar"):
                    self.assertNotIn(str(studio.root), text, "a page names its Studio's absolute root")
                    self.assertNotIn(str(studio.base), text)
                    self.assertIsNone(B_HOME.search(text), "a page names a home directory")
                    self.assertEqual([t for t in B_CLOCK.findall(text) if t != "00:00:00"], [],
                                     "a page carries a time of day: a wall-clock reading")
            links = re.findall(r"(?:href|src)='([^']*)'", page)
            self.assertIn("../_shared/board.css", links, "the stylesheet is not linked relatively")
            for link in links:
                self.assertFalse(link.startswith("/") or "://" in link or link.startswith("file:"),
                                 f"a link is not relative: {link}")

    def test_the_shipped_definition_declares_no_audience_and_names_nothing_of_one_studio(self):
        shipped = _b_shipped_definition()
        self.assertIsNotNone(shipped, "no shipped release-page definition record in vault/files")
        text = shipped.read_text(encoding="utf-8")
        from lib import roadmap as roadmap_lib
        front = roadmap_lib._split_frontmatter(text)
        self.assertEqual((front.get("type"), front.get("name"), front.get("extraction_scope")),
                         ("board-definition", "release-page", "ship"))
        self.assertNotIn("publication_audience", front, "the shipped definition declares an audience")
        # The board-definition capsule's own check-in checks 1-7 (check-one has no family for
        # this type and answers SKIP, so these are read here, not assumed).
        for key in ("type", "name", "intent", "scope", "sections", "author"):
            self.assertTrue(front.get(key), f"the capsule's required field {key} is missing")
        self.assertRegex(str(front["name"]), r"^[a-z][a-z0-9-]*$")
        self.assertIn(front["intent"], ("status", "grooming", "sprint", "portfolio", "custom"))
        self.assertIn(front["scope"], ("project", "owner", "team", "collection", "query"))
        for section in front["sections"]:
            self.assertTrue(section.get("title") and section.get("query") and section.get("render"), section)
            self.assertIn(section["render"], ("table", "list", "list-with-links", "tree"))
        self.assertEqual([s["title"] for s in front["sections"]],
                         [s["title"] for s in adapter.SHIPPED_DEFINITION["sections"]],
                         "the shipped record's sections are not the adapter's shipped default's")
        self.assertIsNone(re.search(r"argo", text, re.IGNORECASE), "the shipped definition names Argo")
        self.assertIsNone(re.search(r"\bv?\d+\.\d+\.\d+\b|\bv\d+\.\d+\b", text), "a release number")
        self.assertNotIn("streams", front, "a fixed stream count")
        self.assertIsNone(re.search(r"\b\d+\s+streams?\b", text), "a fixed stream count")
        self.assertIsNone(B_HOME.search(text), "a filesystem root")
        self.assertIsNone(re.search(r"\bgeneration\s+\d+|\b[A-Z][a-z]+ [A-Z]\d{1,3}\b", text), "an agent generation")
        loaded = adapter.load_release_definition(self.alone.root)
        self.assertEqual(loaded.get("uid"), str(front["uid"]), "the adapter does not load the shipped record")


# =========================================================================== #
# AC2: each named real caller refreshes every affected page, once its own      #
# final evidence is written. One scratch-Studio walk with the REAL tools.      #
# =========================================================================== #
class _Walk:
    """Runs the walk and keeps a snapshot of every page and sidecar after each step.

    `inject_failure` replaces the scratch Studio's adapter with a module that raises on
    import (AC10's injected failure): the gestures must keep their exit codes and stdout.
    A gesture that fails where it must succeed stops the walk with FIXTURE DID NOT PLANT in
    the normal walk; in the injected walk it is recorded, never raised."""

    def __init__(self, base: Path, *, inject_failure: bool = False, count_calls: bool = False):
        self.inject = inject_failure
        self.s = _CallerStudio(base, authority=True, declare=True, walk=True)
        if inject_failure:
            (self.s.root / "vault" / "tools" / "lib" / "release_board_refresh.py").write_text(
                "raise RuntimeError('injected adapter failure')\n", encoding="utf-8")
        if count_calls:
            self.s.count_adapter_calls()
        self.s.git_and_streams()
        self.snap, self.runs, self.facts, self.notes = {}, [], {}, {}
        self.calls = {}          # step -> the adapter calls that gesture made (count_calls only)

    def mark(self, step: str) -> None:
        self.snap[step] = self.s.pages()

    def gesture(self, step: str, tool: str, *args: str, expect: int = 0, telemetry: Path | None = None):
        self.s.drain_calls()                       # calls made by anything since the last gesture are not this gesture's
        done = self.s.run(tool, *args, telemetry=telemetry)
        self.calls[step] = self.s.drain_calls()
        self.runs.append({"step": step, "tool": tool, "exit": done.returncode, "expect": expect,
                          "stdout": done.stdout, "stderr": done.stderr})
        if not self.inject:
            _planted(done.returncode == expect, f"walk step {step}: {tool} exited {done.returncode}, "
                                                f"expected {expect}:\n{done.stdout[-800:]}\n{done.stderr[-800:]}")
        return done

    def found(self, step: str, pattern: str, text: str) -> str:
        match = re.search(pattern, text)
        _planted(match, f"walk step {step}: {pattern!r} not found in:\n{text[-800:]}")
        return match.group(1)

    def run(self) -> None:
        s, root = self.s, self.s.root
        self.mark("setup")
        done = self.gesture("mint", "tropo-mint-id.py", "--type", "release-plan", "--author", "stranger",
                            "--title", "The walk release")
        self.plan = done.stdout.strip().splitlines()[-1]
        self.mark("mint")
        # A raw hand edit, followed by the documented refresh (call site A).
        path = s.path(self.plan)
        path.write_text(re.sub(r"^release_version:.*$", 'release_version: "2.0.0"', path.read_text(encoding="utf-8"),
                               count=1, flags=re.M), encoding="utf-8")
        self.gesture("edit-version", "tropo-rebuild-index.py", "--only", self.plan)
        self.mark("edit-version")
        done = self.gesture("place", "tropo-roadmap.py", "add", "Walk task one", "--release", "2.0.0",
                            "--as", B_PRINCIPAL)
        self.task = self.found("place", r"Created (\S+) and placed", done.stdout)
        self.mark("place")
        done = self.gesture("place-second", "tropo-roadmap.py", "add", "Walk task two", "--release", "2.0.0",
                            "--as", B_PRINCIPAL)
        self.task2 = self.found("place-second", r"Created (\S+) and placed", done.stdout)
        self.mark("place-second")
        self.gesture("move-away", "tropo-roadmap.py", "move", self.task, "--to", "3.0.0", "--as", B_PRINCIPAL)
        self.mark("move-away")
        # The whole-roadmap render fails during this move: its output path is a directory.
        board = root / "boards" / "roadmap.html"
        if board.is_file():
            board.unlink()
        board.mkdir(parents=True)
        self.notes["board-blocked"] = board.is_dir()
        self.gesture("move-back-render-fails", "tropo-roadmap.py", "move", self.task, "--to", "2.0.0",
                     "--as", B_PRINCIPAL)
        board.rmdir()
        self.mark("move-back-render-fails")
        self.gesture("remove", "tropo-roadmap.py", "remove", self.task, "--as", B_PRINCIPAL)
        self.mark("remove")
        self.gesture("re-place", "tropo-roadmap.py", "add", self.task, "--release", "2.0.0", "--as", B_PRINCIPAL)
        self.mark("re-place")
        done = self.gesture("close", "tropo-close-task.py", self.task, "--resolution", "done", "--as", "alice")
        self.facts["close-event"] = self.found("close", r"event: (\S+)", done.stdout)
        self.mark("close")
        done = self.gesture("list-row", "tropo-list.py", "add", B_LIST, "--record", self.task2, "--text",
                            "Announce the walk task", "--as", "alice")
        self.facts["row-event"] = self.found("list-row", r" as (evt_\S+)", done.stdout)
        self.mark("list-row")
        done = self.gesture("list-repoint", "tropo-list.py", "set", B_LIST, "r1", "--field",
                            f"item_record={B_SPEC_V}", "--as", "alice")
        self.facts["repoint-event"] = self.found("list-repoint", r" as (evt_\S+)", done.stdout)
        self.mark("list-repoint")
        before_lock = s.path(B_SPEC_L).read_text(encoding="utf-8")
        done = self.gesture("lock-spec", "tropo-lock-dev-spec.py", "--dev-spec-uid", B_SPEC_L, "--locked-by", "alice")
        self.facts["lock-run"] = self.found("lock-spec", r"\brun=(\S+)", done.stdout)
        self.facts["lock-plan"] = self.found("lock-spec", r"\bplan=(\S+)", done.stdout)
        self.mark("lock-spec")
        # The other plan was written with a dev_spec_uids key; the minted one has none (see test_10).
        done = self.gesture("lock-spec-other", "tropo-lock-dev-spec.py", "--dev-spec-uid", B_SPEC_L2,
                            "--locked-by", "alice")
        self.facts["lock-other-plan"] = self.found("lock-spec-other", r"\bplan=(\S+)", done.stdout)
        self.mark("lock-spec-other")
        # A bounded amend of the locked spec: one criterion's words move under the guard.
        locked = s.path(B_SPEC_L).read_text(encoding="utf-8")
        _planted(locked != before_lock and "status: locked" in locked, "the spec lock did not flip the spec")
        amended = locked.replace("behavior: the lock appends its uid to the plan",
                                 "behavior: the lock appends its uid to its plan", 1)
        (s.base / "amend-before.md").write_text(locked, encoding="utf-8")
        (s.base / "amend-after.md").write_text(amended, encoding="utf-8")
        s.path(B_SPEC_L).write_text(amended, encoding="utf-8")
        done = self.gesture("bounded-amend", "tropo-bounded-amend.py", str(s.base / "amend-before.md"),
                            str(s.base / "amend-after.md"), str(s.path(self.facts["lock-run"])), "--allow", "AC1",
                            "--note", "Walk amendment: one word of AC1.")
        self.facts["amend-out"] = done.stdout
        self.mark("bounded-amend")
        scratch = s.base / "verify-scratch"
        scratch.mkdir()
        done = self.gesture("verify", "tropo-verify.py", B_SPEC_V, "--as", "bob", "--root", str(root),
                            "--scratch", str(scratch))
        self.facts["verify-out"] = done.stdout
        self.mark("verify")
        self.gesture("lock-plan", "tropo-lock-release-plan.py", "--release-plan-uid", B_PLAN_L, "--locked-by", "talos")
        self.mark("lock-plan")
        self.cockpit()
        self.mark("cockpit")
        # A raw edit that breaks the record, then the documented refresh, which fails.
        task2 = s.path(self.task2)
        intact = task2.read_bytes()
        head, _sep, body = intact.decode("utf-8")[4:].partition("\n---\n")
        task2.write_text("---\n" + head + "\n" + body, encoding="utf-8")          # the closing fence removed
        self.gesture("broken-edit", "tropo-rebuild-index.py", "--only", self.task2, expect=1)
        self.mark("broken-edit")
        task2.write_bytes(intact)
        self.gesture("repair-edit", "tropo-rebuild-index.py", "--only", self.task2)
        self.mark("repair-edit")
        for done in s.install_authority(2, extra=True):
            self.runs.append({"step": "authority", "tool": "tropo-group-authority.py", "exit": done.returncode,
                              "expect": 0, "stdout": done.stdout, "stderr": done.stderr})
        if not self.inject:
            s.need(done, "the changed authority's install")
        self.mark("authority")

    def cockpit(self) -> None:
        """accept on the second task through the cockpit's own route module, run under tsx
        with the app's installed packages (`server-only` is resolved to an empty module, as
        a Next server build resolves it); its own tool calls are logged to a fresh folder."""
        modules, where = _b_app_node_modules()
        self.notes["cockpit-node-modules"] = where
        if modules is None:
            self.notes["cockpit-skip"] = where
            return
        shim = self.s.base / "node-shim" / "server-only"
        shim.mkdir(parents=True)
        (shim / "package.json").write_text('{"name":"server-only","main":"index.js"}', encoding="utf-8")
        (shim / "index.js").write_text("", encoding="utf-8")
        route = REPO / "tropo-app" / "app" / "api" / "node" / "[uid]" / "transition" / "route.ts"
        driver = self.s.base / "cockpit-driver.ts"
        driver.write_text(
            f"const route = require({json.dumps(str(route))});\n(async () => {{\n"
            f"  const uid = {json.dumps(self.task2)};\n"
            "  const req = new Request(`http://localhost/api/node/${uid}/transition`, {method: 'POST',\n"
            "    headers: {'content-type': 'application/json'}, body: JSON.stringify({toStage: 'accepted'})});\n"
            "  const res = await route.POST(req, {params: Promise.resolve({uid})});\n"
            "  console.log('ROUTE ' + JSON.stringify({status: res.status, body: await res.json()}));\n"
            "})().catch((e) => { console.log('ROUTE-ERROR ' + String((e && e.stack) || e)); process.exit(2); });\n",
            encoding="utf-8")
        self.cockpit_log = self.s.base / "cockpit-telemetry"
        self.cockpit_log.mkdir()
        env = self.s.env(self.cockpit_log, TROPO_STUDIO_ROOT=str(self.s.root),
                         NODE_PATH=f"{self.s.base / 'node-shim'}{os.pathsep}{modules}",
                         PATH=f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}")
        done = subprocess.run([str(modules / ".bin" / "tsx"), str(driver)], cwd=str(REPO / "tropo-app"), env=env,
                              capture_output=True, text=True, timeout=600)
        self.runs.append({"step": "cockpit", "tool": "route.ts", "exit": done.returncode, "expect": 0,
                          "stdout": done.stdout, "stderr": done.stderr})
        line = next((ln for ln in done.stdout.splitlines() if ln.startswith("ROUTE ")), None)
        self.facts["route"] = json.loads(line[len("ROUTE "):]) if line else {"error": done.stdout[-800:] + done.stderr[-800:]}


class EveryNamedCallerRefreshesThePage(unittest.TestCase):
    """AC2: mint a plan, place a task, move it to another release and back, remove it,
    accept, start and close it through the real close tool, write and re-point a list row,
    lock a spec, bounded-amend it, write a real verification receipt, lock a plan, accept a
    task from the cockpit, fail and repair the documented refresh, install a changed
    authority. After each step the right pages change in the displayed fact and the others
    do not; the page a record LEFT is refreshed too."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac2-")).resolve()
        try:
            cls.walk = _Walk(cls._tmp / "walk")
            cls.walk.run()
        except BaseException:
            cls._cleanup()
            raise

    @classmethod
    def _cleanup(cls):
        root = cls._tmp / "walk" / "studio"
        if (root / ".git").exists():
            subprocess.run(["git", "-C", str(root), "worktree", "prune"], capture_output=True, env=_clean_env())
        shutil.rmtree(cls._tmp, ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        cls._cleanup()

    # -- reading the snapshots ---------------------------------------------------
    def page(self, step, plan):
        return self.walk.snap.get(step, {}).get(plan, ("", ""))[0]

    def sidecar(self, step, plan):
        side = self.walk.snap.get(step, {}).get(plan, ("", ""))[1]
        return json.loads(side) if side else {}

    def planned(self, step, plan):
        return _b_section(self.page(step, plan), "Planned work")

    def unchanged(self, before, after, plans, why):
        for plan in plans:
            self.assertEqual(self.walk.snap[after].get(plan), self.walk.snap[before].get(plan),
                             f"{why}: the page of {plan} changed")

    # -- the steps ---------------------------------------------------------------
    def test_01_a_plan_birth_creates_its_page(self):
        plan = self.walk.plan
        self.assertTrue(self.page("mint", plan), "the release plan's birth created no page")
        self.assertEqual(self.sidecar("mint", plan).get("state"), "current")
        self.assertIn(NO_WORK_PLACED, self.page("mint", plan))

    def test_02_a_raw_edit_and_the_documented_refresh_update_the_page(self):
        plan = self.walk.plan
        _planted("&lt;!-- REQUIRED" in self.page("mint", plan) or not self.page("mint", plan),
                 "the minted plan's page did not show the placeholder version")
        self.assertIn("version 2.0.0 ·", self.page("edit-version", plan),
                      "a raw edit followed by the documented --only refresh left the page stale")

    def test_03_a_placement_reaches_its_release_page(self):
        plan, task, task2 = self.walk.plan, self.walk.task, self.walk.task2
        self.assertIn(f"<code>{task}</code>", self.planned("place", plan), "a placement did not reach its release page")
        self.assertIn(f"<code>{task2}</code>", self.planned("place-second", plan),
                      "a placement did not reach its release page")

    def test_04_a_move_refreshes_the_page_it_left_and_the_page_it_reached(self):
        plan, task = self.walk.plan, self.walk.task
        self.assertNotIn(f"<code>{task}</code>", self.planned("move-away", plan),
                         "the page a record LEFT still shows it")
        self.assertIn(f"<code>{task}</code>", self.planned("move-away", B_PLAN_OTHER),
                      "the page a record reached does not show it")

    def test_05_a_failed_whole_roadmap_render_does_not_skip_the_release_pages(self):
        plan, task = self.walk.plan, self.walk.task
        _planted(self.walk.notes.get("board-blocked"), "the whole-roadmap board's path was not blocked")
        self.assertIn(f"<code>{task}</code>", self.planned("move-back-render-fails", plan),
                      "a failed whole-roadmap render skipped the release pages")
        self.assertNotIn(f"<code>{task}</code>", self.planned("move-back-render-fails", B_PLAN_OTHER),
                         "a failed whole-roadmap render skipped the release pages")

    def test_05b_the_whole_roadmap_render_did_fail_and_said_so(self):
        run = next(r for r in self.walk.runs if r["step"] == "move-back-render-fails")
        self.assertIn("board render failed", run["stdout"])

    def test_06_a_removal_refreshes_the_page_it_left(self):
        plan, task = self.walk.plan, self.walk.task
        _planted(f"<code>{task}</code>" in self.planned("move-back-render-fails", plan) or
                 not self.page("move-back-render-fails", plan), "the task was not on the plan before the removal")
        self.assertNotIn(f"<code>{task}</code>", self.planned("remove", plan), "the page a record LEFT still shows it")
        self.assertIn(f"<code>{task}</code>", self.planned("re-place", plan), "a placement did not reach its release page")

    def test_07_a_close_shows_with_its_event_and_its_implied_moves(self):
        plan, task, event = self.walk.plan, self.walk.task, self.walk.facts["close-event"]
        page = self.page("close", plan)
        self.assertIn(f"<code>{task}</code> · task · status <b>closed</b>", page, "the close is not on the page")
        history = _b_section(page, "History")
        self.assertIn(event, history, "the close's own event is not on the page")
        self.assertIn("(tropo.task.closed)", history, "the close's own event is not on the page")
        self.assertIn("&quot;implied_moves&quot;: [&quot;accept&quot;, &quot;start&quot;]", history,
                      "the implied accept and start are not named")
        self.unchanged("re-place", "close", [B_PLAN_OTHER, B_PLAN_L], "a close of a task on another plan")

    def test_08_a_list_row_shows_with_its_change_event(self):
        plan, event = self.walk.plan, self.walk.facts["row-event"]
        page = self.page("list-row", plan)
        self.assertIn(f"<code>{B_LIST}/r1</code>", page, "the working-list row is not a next action on the page")
        self.assertIn(event, _b_section(page, "History"), "the row's change event is not on the page")

    def test_09_a_repointed_row_leaves_the_old_records_page(self):
        plan, event = self.walk.plan, self.walk.facts["repoint-event"]
        self.assertNotIn(f"<code>{B_LIST}/r1</code>", self.page("list-repoint", plan),
                         "the page of the record the row LEFT still shows it")
        other = self.page("list-repoint", B_PLAN_OTHER)
        self.assertIn(f"<code>{B_LIST}/r1</code>", other, "the page of the record the row names does not show it")
        self.assertIn(event, _b_section(other, "History"), "the row's change event is not on the page")

    def test_10_a_spec_lock_reaches_its_plans_membership(self):
        """Real-mint/real-lock regression for f015b494be33: the mint supplies no
        dev_spec_uids key, so the lock must create it and refresh the membership page.
        B2's existing-key wiring is test_10b."""
        plan = self.walk.plan
        _planted(self.walk.facts["lock-plan"] == plan, f"the lock appended to {self.walk.facts['lock-plan']}, not {plan}")
        frozen = _b_section(self.page("lock-spec", plan), "Frozen membership")
        self.assertIn(f"<code>{B_SPEC_L}</code> · dev-spec · status <b>locked</b>", frozen,
                      "the spec lock did not reach the plan's page")

    def test_10b_a_spec_lock_reaches_the_membership_of_a_plan_that_lists_members(self):
        _planted(self.walk.facts["lock-other-plan"] == B_PLAN_OTHER,
                 f"the second lock appended to {self.walk.facts['lock-other-plan']}, not {B_PLAN_OTHER}")
        frozen = _b_section(self.page("lock-spec-other", B_PLAN_OTHER), "Frozen membership")
        _planted(f"<code>{B_SPEC_L2}</code>" not in _b_section(self.page("lock-spec", B_PLAN_OTHER),
                                                               "Frozen membership"),
                 "the other plan listed the spec before its lock")
        self.assertIn(f"<code>{B_SPEC_L2}</code> · dev-spec · status <b>locked</b>", frozen,
                      "the spec lock did not reach the plan's page")
        self.unchanged("lock-spec", "lock-spec-other", [B_PLAN_L], "a lock on another plan's version")

    def test_11_a_bounded_amend_is_a_non_trigger(self):
        _planted("re-anchored" in self.walk.facts.get("amend-out", ""), "the bounded amend did not re-anchor")
        _planted(self.walk.snap["lock-spec-other"], "no page existed before the bounded amend")
        self.assertEqual(self.walk.snap["bounded-amend"], self.walk.snap["lock-spec-other"],
                         "a bounded amend rewrote a release page")

    def test_12_a_verification_receipt_shows_as_evidence(self):
        _planted("receipt: written: verdict pass" in self.walk.facts.get("verify-out", ""),
                 "tropo-verify wrote no passing receipt")
        before = self.page("bounded-amend", B_PLAN_OTHER)
        _planted(EVIDENCE_NOT_ESTABLISHED in before, "the verified spec showed evidence before the receipt")
        self.assertIn("evidence: verification receipt passed", self.page("verify", B_PLAN_OTHER),
                      "the verification receipt did not reach the page")
        self.unchanged("bounded-amend", "verify", [self.walk.plan], "a receipt for a spec on another plan")

    def test_13_a_plan_lock_freezes_the_membership_on_its_page(self):
        run = next(r for r in self.walk.runs if r["step"] == "lock-plan")
        self.assertNotIn("holds the workspace lock", run["stderr"],
                         "the plan lock called the adapter inside its workspace lock")
        page = self.page("lock-plan", B_PLAN_L)
        self.assertTrue(page, "the plan lock did not reach the plan's page")
        frozen = _b_section(page, "Frozen membership")
        self.assertIn("Fan-in manifest:", frozen, "the plan lock did not reach the plan's page")
        for member in B_LOCK_MEMBERS:
            self.assertIn(f"<code>{member}</code>", frozen)
        self.assertNotIn(PLAN_NOT_LOCKED, page)

    def test_14_a_cockpit_transition_refreshes_after_its_audit_event(self):
        if self.walk.notes.get("cockpit-skip"):
            print(f"\nSKIP (not a pass): the cockpit route could not run: {self.walk.notes['cockpit-skip']}",
                  file=sys.stderr)
            self.skipTest(self.walk.notes["cockpit-skip"])
        route = self.walk.facts.get("route") or {}
        _planted(route.get("status") == 200 and (route.get("body") or {}).get("to") == "accepted",
                 f"the cockpit route did not accept the task: {route}")
        calls = _b_tool_calls(self.walk.cockpit_log)
        emits = [c for c in calls if c["tool"] == "tropo-emit-event.py"]
        _planted(emits and emits[-1]["end"] is not None, f"the route emitted no audit event: {calls}")
        after = [c for c in calls if c["tool"] == "tropo-render-roadmap.py" and _b_after(c, emits[-1])]
        self.assertTrue(after, "the cockpit did not refresh the release pages after its audit event")
        self.assertEqual(after[-1]["exit"], 0, "the cockpit's release-page refresh failed")
        self.assertIn(f"<code>{self.walk.task2}</code> · task · status <b>accepted</b>",
                      self.page("cockpit", self.walk.plan), "the cockpit's transition is not on the page")

    def test_15_a_failed_documented_refresh_leaves_no_current_page(self):
        run = next(r for r in self.walk.runs if r["step"] == "broken-edit")
        _planted("could not parse" in run["stdout"] + run["stderr"], "the broken edit did not fail the refresh")
        saved = self.sidecar("broken-edit", self.walk.plan)
        self.assertIn(saved.get("state"), ("stale", "unavailable"), "a failed --only refresh left a current-looking page")
        self.assertEqual(saved.get("repair"), work_view.release_repair(self.walk.plan))

    def test_16_the_documented_refresh_after_the_fix_restores_the_page(self):
        self.assertEqual(self.sidecar("repair-edit", self.walk.plan).get("state"), "current",
                         "the documented refresh after the fix did not restore the page")

    def test_17_a_changed_authority_refreshes_every_page(self):
        before, after = self.walk.snap["repair-edit"], self.walk.snap["authority"]
        _planted(len(before) >= 3, f"too few pages before the authority change: {sorted(before)}")
        for plan in before:
            with self.subTest(plan=plan):
                old = json.loads(before[plan][1]).get("authority")
                new = json.loads(after[plan][1]).get("authority")
                self.assertNotEqual(new, old, "an authority install left a page on the old revision")
                self.assertIn(f"{B_AUTHORITY}/2/", str(new), "an authority install left a page on the old revision")

    # -- across the walk ----------------------------------------------------------
    def test_no_gesture_prints_the_adapter_line_on_stdout(self):
        for run in self.walk.runs:
            with self.subTest(step=run["step"], tool=run["tool"]):
                self.assertNotIn("release pages:", run["stdout"])
                self.assertNotIn("release page:", run["stdout"])

    def test_the_walk_reached_the_renderer_only_through_the_cockpit(self):
        """The test never calls the renderer: the walk's own tool log names
        tropo-render-roadmap.py nowhere (the cockpit's calls are logged apart)."""
        self.assertEqual([c for c in _b_tool_calls(self.walk.s.telemetry) if c["tool"] == "tropo-render-roadmap.py"], [])

    def test_a_move_hands_the_adapter_the_release_it_left(self):
        """B1's capture, pinned directly: the old release travels with the new one. (The walk
        cannot see it alone: a page that listed the record is refreshed through its sidecar's
        contributors whatever the capture says.) Runs last in effect: it moves the task."""
        root, task = self.walk.s.root, self.walk.task
        saved_path = list(sys.path)
        try:
            spec = _b_importlib_util.spec_from_file_location("_b_roadmap_copy",
                                                             root / "vault" / "tools" / "tropo-roadmap.py")
            groomer = _b_importlib_util.module_from_spec(spec)
            spec.loader.exec_module(groomer)
            seen = []
            with mock.patch.object(adapter, "refresh_after_write", side_effect=lambda *a, **k: seen.append((a, k))):
                with _b_contextlib.redirect_stdout(_b_io.StringIO()):
                    groomer.main(["--studio-root", str(root), "move", task, "--to", "3.0.0", "--as", B_PRINCIPAL])
        finally:
            sys.path[:] = saved_path
        self.assertEqual(len(seen), 1, f"the move called the adapter {len(seen)} times")
        args, kwargs = seen[0]
        self.assertIn(task, args[1])
        self.assertIn("2.0.0", kwargs.get("former_releases") or [], "the move did not carry the release it left")


# =========================================================================== #
# AC7: the status path shows a stale, unavailable or unconfigured page until    #
# it is repaired.                                                               #
# =========================================================================== #
class StatusShowsUntilRepaired(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac7-")).resolve()
        try:
            cls.s = _CallerStudio(cls._tmp / "studio")
            birth = cls.s.run("tropo-mint-id.py", "--type", "release-plan", "--author", "stranger", "--title", "Status")
            cls.s.need(birth, "the release-plan mint")
            cls.plan = birth.stdout.strip().splitlines()[-1]
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def status_lines(self):
        done = self.s.run("tropo-studio-status.py", "--no-emit")
        self.assertEqual(done.returncode, 0, done.stdout[-600:] + done.stderr[-600:])
        return [line for line in done.stdout.splitlines() if "[release pages]" in line]

    def releases_status(self):
        done = self.s.run("tropo-render-roadmap.py", "--releases-status")
        self.assertEqual(done.returncode, 0, done.stdout[-600:] + done.stderr[-600:])
        return done.stdout

    def test_a_failure_shows_in_both_surfaces_until_the_repair_clears_them(self):
        _planted(self.s.pages().get(self.plan), "the mint created no page")
        self.assertEqual(self.status_lines(), [], "the Studio status spoke while every page was current")
        self.assertIn(f"{self.plan}  boards/releases/{self.plan}.html  current", self.releases_status())
        with mock.patch.object(work_view, "render_page", _Raise()):
            adapter.refresh_plans(self.s.root, [self.plan], gesture="ac7-injected-failure")
        side = json.loads(self.s.pages()[self.plan][1])
        _planted(side.get("state") == "stale", f"the injected failure left the page {side.get('state')}")
        repair = work_view.release_repair(self.plan)
        stamps = {p: p.stat().st_mtime_ns for p in (self.s.root / "boards" / "releases").glob(f"{self.plan}.*")}
        first, second = self.releases_status(), self.releases_status()
        self.assertEqual(first, second, "--releases-status is not deterministic")
        self.assertEqual({p: p.stat().st_mtime_ns for p in stamps}, stamps, "--releases-status wrote a page")
        self.assertIn(f"{self.plan}  boards/releases/{self.plan}.html  stale  failed fingerprint: "
                      f"{side['fingerprint']}  repair: {repair}", first)
        lines = self.status_lines()
        self.assertEqual(len(lines), 1, "the Studio status did not show the non-current page")
        self.assertIn("1 not current (1 stale)", lines[0], "the Studio status did not show the non-current page")
        self.assertIn(B_REPAIR_ALL, lines[0])
        done = subprocess.run(repair.split(), cwd=str(self.s.root), capture_output=True, text=True,
                              env=self.s.env(), timeout=600)
        self.assertEqual(done.returncode, 0, f"the repair command failed: {done.stdout}{done.stderr}")
        self.assertEqual(self.status_lines(), [], "the repair did not clear the Studio status")
        self.assertIn(f"{self.plan}  boards/releases/{self.plan}.html  current", self.releases_status(),
                      "the repair did not clear --releases-status")

    def test_an_unconfigured_page_is_counted(self):
        held = _CallerStudio(self._tmp / "held", authority=True)
        birth = held.run("tropo-mint-id.py", "--type", "release-plan", "--author", "stranger", "--title", "Held")
        held.need(birth, "the release-plan mint (authority installed)")
        done = held.run("tropo-studio-status.py", "--no-emit")
        lines = [line for line in done.stdout.splitlines() if "[release pages]" in line]
        self.assertEqual(len(lines), 1, "the Studio status did not show the non-current page")
        self.assertIn("1 not current (1 unconfigured)", lines[0])


# =========================================================================== #
# AC8: the committed page opens in a second clone with a different root.        #
# =========================================================================== #
B_PORTABLE_MEMBERS = 200
#: The stated ceiling: 16 KiB for the frame, plus 2 KiB for each member.
B_PAGE_CEILING = 16 * 1024 + 2 * 1024 * B_PORTABLE_MEMBERS


class PageIsPortable(unittest.TestCase):
    """A plan with 200 members, rendered by the repair command in two clones whose roots differ."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac8-")).resolve()
        try:
            cls.members = [f"3e3c{n:04x}" for n in range(B_PORTABLE_MEMBERS)]
            # The Studio is built (with its first index), the plan and its members added, the index rebuilt.
            s = _CallerStudio(cls._tmp / "one")
            s.write("9a0c0001", type="release-plan", title="The portable release", status="design", state="active",
                    release_version="4.0.0", dev_spec_uids=cls.members, modified="2026-09-30")
            for n, uid in enumerate(cls.members):
                s.write(uid, type="task", title=f"Portable member {n}", status="active", state="active",
                        modified="2026-09-30")
            shared = s.root / "boards" / "_shared"
            shared.mkdir(parents=True)
            shutil.copy2(REPO / "boards" / "_shared" / "board.css", shared / "board.css")
            s.need(s.run("tropo-rebuild-index.py", "--vault-path", str(s.root), "--apply", "--skip-rehydrate"),
                   "the index rebuild with the 200 members")
            cls.one = s
            moved = cls._tmp / "elsewhere" / "deeper"
            moved.mkdir(parents=True)
            shutil.copytree(s.root, moved / "studio", symlinks=True)
            cls.two_root = moved / "studio"
            cls.done = {}
            for name, root in (("one", s.root), ("two", cls.two_root)):
                cls.done[name] = subprocess.run(
                    [sys.executable, "-B", str(root / "vault" / "tools" / "tropo-render-roadmap.py"),
                     "--refresh-releases", "--plan", "9a0c0001"], cwd=str(root), capture_output=True, text=True,
                    env=s.env(), timeout=600)
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def read(self, root, suffix):
        path = root / "boards" / "releases" / f"9a0c0001{suffix}"
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def test_a_moved_clone_renders_byte_identical_pages(self):
        for name, done in self.done.items():
            self.assertEqual(done.returncode, 0, f"the repair command failed in clone {name}: {done.stdout}{done.stderr}")
        _planted(self.read(self.one.root, ".html"), "no page in the first clone")
        self.assertEqual(self.read(self.one.root, ".html"), self.read(self.two_root, ".html"),
                         "the page differs between two clones at different roots")
        self.assertEqual(self.read(self.one.root, ".json"), self.read(self.two_root, ".json"),
                         "the sidecar differs between two clones at different roots")

    def test_every_link_resolves_relative_to_the_page(self):
        page = self.read(self.two_root, ".html")
        _planted(page, "no page in the moved clone")
        links = re.findall(r"(?:href|src)='([^']*)'", page)
        _planted(len(links) > B_PORTABLE_MEMBERS, f"only {len(links)} links: the members are not linked")
        folder = self.two_root / "boards" / "releases"
        for link in links:
            with self.subTest(link=link):
                self.assertFalse(link.startswith("/") or "://" in link or link.startswith("file:"),
                                 f"a link is not relative: {link}")
                self.assertTrue((folder / link.split("#")[0]).exists(), f"a link does not resolve: {link}")

    def test_the_page_names_no_machine_path(self):
        for root in (self.one.root, self.two_root):
            for suffix in (".html", ".json"):
                text = self.read(root, suffix)
                _planted(text, f"no {suffix} in {root.name}")
                self.assertNotIn(str(self.one.root), text)
                self.assertNotIn(str(self.two_root), text)
                self.assertIsNone(B_HOME.search(text), "the page names a home directory")

    def test_the_page_size_is_bounded(self):
        size = len(self.read(self.one.root, ".html").encode("utf-8"))
        _planted(size, "no page")
        print(f"\n200-member page: {size} bytes; ceiling {B_PAGE_CEILING} bytes", file=sys.stderr)
        self.assertLessEqual(size, B_PAGE_CEILING, "the page outgrew its stated ceiling")

    def test_only_the_publication_lock_is_ignored(self):
        ignore = REPO / "boards" / "releases" / ".gitignore"
        self.assertTrue(ignore.is_file(), "boards/releases/.gitignore is not committed")
        rules = [line for line in ignore.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
        self.assertEqual(rules, [".publish.lock"])
        for path, ignored in (("boards/releases/9a0c0001.html", False), ("boards/releases/9a0c0001.json", False),
                              ("boards/releases/.publish.lock", True)):
            done = subprocess.run(["git", "check-ignore", "-q", path], cwd=str(REPO), env=_clean_env())
            self.assertEqual(done.returncode == 0, ignored, f"{path}: ignored is {done.returncode == 0}")


# =========================================================================== #
# AC10: nothing existing moves.                                                 #
# =========================================================================== #
class ExistingBoardsAndCallersAreUnchanged(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac10-")).resolve()

    @classmethod
    def tearDownClass(cls):
        root = cls._tmp / "injected" / "studio"
        if (root / ".git").exists():
            subprocess.run(["git", "-C", str(root), "worktree", "prune"], capture_output=True, env=_clean_env())
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def _bytes_fixture(self, base: Path) -> _CallerStudio:
        s = _CallerStudio(base)
        s.write("9a0d0001", type="release-plan", title="Bytes plan", status="design", state="active",
                release_version="5.0.0", dev_spec_uids=["3e3d0001"], modified="2026-09-30")
        s.write("3e3d0001", type="task", title="Bytes member", status="active", state="active", owner="alice",
                modified="2026-09-30")
        s.write("3e3d0002", type="task", title="Bytes placed", status="active", state="active", modified="2026-09-30")
        s.path("0ad0d001").write_text(
            "---\nuid: '0ad0d001'\ntype: roadmap\ntitle: Bytes roadmap\nstatus: active\nstate: active\n"
            "modified: '2026-09-01'\nreleases:\n  - version: '5.0.0'\n  - version: '6.0.0'\nrows:\n"
            "  - record: '3e3d0002'\n    release: '5.0.0'\n---\n\nRoadmap.\n", encoding="utf-8")
        s.path("1157d001").write_text(
            "---\nuid: '1157d001'\ntype: list\ntitle: alice working to-do\nowner: alice\nlist_kind: working\n"
            "list_order: item_rank\ndata_path: vault/lists/1157d001.jsonl\nstate: active\nmodified: '2026-09-01'\n"
            "---\n\n## Purpose\nList.\n", encoding="utf-8")
        (s.root / "vault" / "lists").mkdir(parents=True, exist_ok=True)
        (s.root / "vault" / "lists" / "1157d001.jsonl").write_text(json.dumps(
            {"item_id": "r1", "item_rank": 1, "item_status": "open", "item_record": "3e3d0001",
             "item_text": "Do the bytes", "item_why": "fixture"}) + "\n", encoding="utf-8")
        s.need(s.run("tropo-rebuild-index.py", "--vault-path", str(s.root), "--apply", "--skip-rehydrate"),
               "the bytes fixture's index")
        return s

    def test_the_whole_roadmap_and_the_work_view_render_byte_identical_to_the_parent(self):
        """The viewer, alice, is given a live generation here, in this test only (the shared fixture is not
        touched): since f015d76b76e2 (Argus A215's ruling 2) a resolved viewer's own working list joins the work
        view even when she is not an active agent, and the parent 4d80abacc predates that, so with nobody active
        the two pages differ by exactly her list. With alice active, both ends carry her list table and the
        criterion's byte-equality evidence holds as written. The case that moved is pinned in
        test_work_view_viewer_f015d76b76e2 (an inactive agent viewer sees her own list once)."""
        archive = subprocess.run(["git", "archive", "--format=tar", B_PARENT, "vault/tools"], cwd=str(REPO),
                                 capture_output=True, env=_clean_env())
        if archive.returncode != 0:
            print(f"\nSKIP (not a pass): the parent {B_PARENT} is not readable here: {archive.stderr[-200:]!r}",
                  file=sys.stderr)
            self.skipTest(f"parent {B_PARENT} unavailable")
        tip = self._bytes_fixture(self._tmp / "tip")
        # One `born` line in the product's lineage shape (agents/<slug>/lineage.jsonl, as agents/talos's own),
        # written after the fixture is built and before it is copied for the parent, so both ends see it.
        lineage = tip.root / "agents" / "alice" / "lineage.jsonl"
        lineage.parent.mkdir(parents=True, exist_ok=True)
        lineage.write_text(json.dumps({"at": "2026-10-10T00:00:00Z", "by": "fixture", "gen": "A1",
                                       "model": "fixture", "t": "born"}, sort_keys=True) + "\n", encoding="utf-8")
        parent_root = self._tmp / "parent" / "studio"
        shutil.copytree(tip.root, parent_root, symlinks=True)
        unpacked = self._tmp / "parent-tools"
        unpacked.mkdir()
        subprocess.run(["tar", "-x", "-C", str(unpacked), "--exclude", "vault/tools/tests"], input=archive.stdout,
                       check=True, capture_output=True)
        shutil.rmtree(parent_root / "vault" / "tools" / "lib")
        for tool in (unpacked / "vault" / "tools").glob("*.py"):
            shutil.copy2(tool, parent_root / "vault" / "tools" / tool.name)
        shutil.copytree(unpacked / "vault" / "tools" / "lib", parent_root / "vault" / "tools" / "lib")
        _planted("RELEASE_PAGE" not in (parent_root / "vault" / "tools" / "tropo-render-roadmap.py").read_text(),
                 "the parent's renderer already carries the release-page mode")
        strip = lambda text: "\n".join(line for line in text.splitlines() if "data-render-clock" not in line)
        rendered = {}
        for name, root in (("parent", parent_root), ("tip", tip.root)):
            for mode, args, out in (("roadmap", [], "boards/roadmap.html"),
                                    ("work-view", ["--definition", "work-view", "--as", "alice"],
                                     "boards/local/work.html")):
                done = subprocess.run([sys.executable, "-B", str(root / "vault" / "tools" / "tropo-render-roadmap.py"),
                                       "--studio-root", str(root), *args], cwd=str(root), capture_output=True,
                                      text=True, env=tip.env(), timeout=600)
                self.assertEqual(done.returncode, 0, f"{name} {mode}: {done.stdout}{done.stderr}")
                rendered[(name, mode)] = strip((root / out).read_text(encoding="utf-8"))
        for mode in ("roadmap", "work-view"):
            with self.subTest(mode=mode):
                _planted(rendered[("tip", mode)], f"the {mode} rendered nothing")
                self.assertEqual(rendered[("tip", mode)], rendered[("parent", mode)],
                                 f"the {mode} bytes moved from the parent")

    def test_every_caller_keeps_its_exit_code_and_stdout_when_the_adapter_fails(self):
        walk = _Walk(self._tmp / "injected", inject_failure=True)
        try:
            walk.run()
        except AssertionError as error:        # a step the injected failure broke stops the walk
            self.fail(f"a caller's exit code changed when the adapter failed: the walk stopped: {error}")
        _planted(walk.runs and walk.runs[-1]["step"] == "authority", "the injected walk did not finish")
        for run in walk.runs:
            with self.subTest(step=run["step"], tool=run["tool"]):
                self.assertEqual(run["exit"], run["expect"], "a caller's exit code changed when the adapter failed")
                self.assertNotIn("release pages", run["stdout"], "an adapter failure reached a caller's stdout")
        direct = {"mint", "edit-version", "place", "close", "list-row", "lock-spec", "verify", "lock-plan",
                  "repair-edit"}
        for run in walk.runs:
            if run["step"] in direct:
                with self.subTest(step=run["step"], probe="the injected failure reached this caller's guard"):
                    self.assertIn("not refreshed (RuntimeError)", run["stderr"])
        route = walk.facts.get("route")
        if route is not None:
            self.assertEqual(route.get("status"), 200, "the cockpit's response changed when the adapter failed")

    def test_the_unaffected_call_reports_its_cost_against_the_target(self):
        s = self._bytes_fixture(self._tmp / "cost")
        s.need(s.run("tropo-render-roadmap.py", "--refresh-releases"), "the first pages")
        _planted(s.pages(), "no page to leave unaffected")
        s.write("3e3d0009", type="task", title="Unrelated work", status="active", state="active", modified="2026-09-30")
        s.need(s.run("tropo-rebuild-index.py", "--only", "3e3d0009"), "the unrelated record's index row")
        imported = subprocess.run([sys.executable, "-B", "-c",
                                   "import sys, time; sys.path.insert(0, sys.argv[1]); t = time.perf_counter(); "
                                   "from lib import release_board_refresh; print(time.perf_counter() - t)",
                                   str(s.root / "vault" / "tools")], capture_output=True, text=True, env=s.env())
        import_seconds = float(imported.stdout.strip())
        timings = []
        for _ in range(5):
            started = _b_time.perf_counter()
            result = adapter.refresh_after_write(s.root, ["3e3d0009"], gesture="unaffected")
            timings.append(_b_time.perf_counter() - started)
            self.assertEqual(result.written, [], "an unaffected call wrote a page")
        _planted(len(timings) == 5 and all(t > 0 for t in timings), "the unaffected call was not timed five times")
        call = sorted(timings)[len(timings) // 2]
        line = b_target_report(call, import_seconds, B_UNAFFECTED_TARGET_SECONDS)
        # The assertion is about the line being complete (the measured figure, the target, which side of it
        # the figure fell on), never about the size of the number: "reported" must be something a test sees.
        self.assertRegex(line, rf"^(within|OVER) the {B_UNAFFECTED_TARGET_SECONDS * 1000:.0f} ms engineering target: "
                               r"\d+\.\d ms \(call \d+\.\d ms \+ adapter import \d+\.\d ms\)",
                         f"the report line is incomplete: {line!r}")
        print(f"\nunaffected call, median of 5 on this FIXTURE (the real-corpus figures are the builders' and the "
              f"window's records): {line}", file=sys.stderr)


    # The next four tests are AC10 as amended for v1.103: 150 ms is a reported engineering target. A miss
    # is reported as OVER and never fails the cost test; an unmeasured figure is named UNMEASURED; nothing
    # reads as a performance PASS. They live in THIS class on purpose: AC10's locked command runs only
    # `ExistingBoardsAndCallersAreUnchanged`, and a test outside that class is never collected by it.

    def test_a_miss_is_reported_as_over_and_is_never_called_a_pass(self):
        said = b_target_report(0.140, 0.030, 0.150)
        self.assertIn("OVER the 150 ms engineering target", said, "a figure over the target was not reported as over")
        self.assertIn("170.0 ms", said, "the actual figure was not kept in the report")
        self.assertNotIn("PASS", said, "a miss was relabelled a performance PASS")
        self.assertIn("not a gate", said, "the report did not say it is not a gate")

    def test_a_figure_under_the_target_is_a_reported_figure_and_not_a_verdict(self):
        said = b_target_report(0.060, 0.020, 0.150)
        self.assertIn("within the 150 ms engineering target", said, "a figure under the target was not reported as within")
        self.assertNotIn("PASS", said, "a fixture figure was relabelled a performance PASS")
        self.assertIn("not a performance verdict", said, "the report did not say it is not a performance verdict")

    def test_an_unusable_figure_is_named_unmeasured(self):
        for call, imported in ((None, 0.0), (float("nan"), 0.0), (-0.001, 0.0), (0.0, None), ("0.1", 0.0)):
            with self.subTest(call=call, imported=imported):
                said = b_target_report(call, imported, 0.150)
                self.assertTrue(said.startswith("UNMEASURED"), f"an unusable figure was not named unmeasured: {said!r}")
                self.assertNotIn("within", said, "an unmeasured call was reported as within the target")
                self.assertNotIn("PASS", said, "an unmeasured call was relabelled a performance PASS")

    def test_a_miss_alone_does_not_fail_the_cost_test(self):
        case = type(self)("test_the_unaffected_call_reports_its_cost_against_the_target")
        captured = _b_io.StringIO()
        with mock.patch.dict(globals(), {"B_UNAFFECTED_TARGET_SECONDS": 0.0}), _b_contextlib.redirect_stderr(captured):
            result = unittest.TextTestRunner(stream=_b_io.StringIO(), verbosity=0).run(unittest.TestSuite([case]))
        _planted(result.testsRun == 1, "the cost test did not run")
        self.assertTrue(result.wasSuccessful(), "a figure over the target failed the cost test: " + "; ".join(
            text for _case, text in result.failures + result.errors)[-800:])
        self.assertIn("OVER the 0 ms engineering target", captured.getvalue(), "the miss was not reported")


def _b_tool_header(name: str) -> dict:
    """A tool's own front matter (the docstring block), parsed."""
    import yaml
    text = (TOOLS / name).read_text(encoding="utf-8")
    match = re.search(r'"""\s*\n---\n(.*?)\n---', text, re.S)
    _planted(match, f"{name} carries no front matter")
    return yaml.safe_load(match.group(1)) or {}


class ToolHeadersDescribeTheCallers(unittest.TestCase):
    """A tool's front matter is what the catalog and the index say it does: the renderer's
    names its new flags and write target, and every tool that now writes release pages and
    declares a writes_scope declares boards/releases/ (round 2, at Talos's direction)."""

    def test_the_renderer_header_names_its_release_page_modes(self):
        header = _b_tool_header("tropo-render-roadmap.py")
        for flag in ("--refresh-releases", "--plan", "--touched", "--releases-status", "release-page"):
            self.assertIn(flag, header.get("cli_command", ""), "the renderer's cli_command does not name it")
        self.assertIn("boards/releases/", header.get("writes_scope") or [], "the renderer's writes_scope omits it")
        self.assertTrue({"refresh_releases", "plan", "touched", "releases_status"}
                        <= set(((header.get("input") or {}).get("properties") or {})),
                        "the renderer's input omits a release-page flag")

    def test_every_flag_the_renderer_header_names_is_one_it_takes(self):
        with tempfile.TemporaryDirectory(prefix="render-roadmap-help-") as telemetry:
            done = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-render-roadmap.py"), "--help"],
                                  capture_output=True, text=True, timeout=120,
                                  env=_clean_env(TROPO_TELEMETRY_ROOT=telemetry, TROPO_ORIGIN="test"))
        self.assertEqual(done.returncode, 0, done.stderr[-400:])
        named = set(re.findall(r"--[a-z][a-z-]+", _b_tool_header("tropo-render-roadmap.py")["cli_command"]))
        _planted(named, "the header names no flag")
        self.assertEqual(sorted(named - set(re.findall(r"--[a-z][a-z-]+", done.stdout))), [],
                         "the renderer's cli_command names a flag the tool does not take")

    def test_the_callers_that_declare_a_write_scope_declare_the_release_pages(self):
        for name in ("tropo-roadmap.py", "tropo-rebuild-index.py"):
            with self.subTest(tool=name):
                scope = _b_tool_header(name).get("writes_scope") or []
                self.assertTrue(any(str(entry).startswith("boards/releases/") for entry in scope),
                                f"{name}'s writes_scope omits the release pages it now writes")


_B_AC1 = f"{MODULE}.PlanBirthCreatesAnHonestPage"
_B_AC2 = f"{MODULE}.EveryNamedCallerRefreshesThePage"
_B_AC7 = f"{MODULE}.StatusShowsUntilRepaired"
_B_AC8 = f"{MODULE}.PageIsPortable"
_B_AC10 = f"{MODULE}.ExistingBoardsAndCallersAreUnchanged"
_B_ROUTE = "../../tropo-app/app/api/node/[uid]/transition/route.ts"

CONTROLS.update({
    # ---- AC1 / AC2: each call removed in turn (builder B) ----
    "remove-call-mint": dict(
        file="tropo-mint-id.py",
        old="            _create_release_page(root, uid)\n",
        new="            pass\n",
        tests=[f"{_B_AC1}.test_a_birth_creates_the_page_keyed_by_the_plan_uid",
               f"{_B_AC2}.test_01_a_plan_birth_creates_its_page"],
        phrases=["the release plan's birth created no page"]),
    "remove-call-index-only": dict(
        file="tropo-rebuild-index.py",
        old="        _refresh_release_pages(vault, args.only, index_ok=only_rc == 0)\n",
        new="        pass\n",
        tests=[f"{_B_AC2}.test_02_a_raw_edit_and_the_documented_refresh_update_the_page"],
        phrases=["a raw edit followed by the documented --only refresh left the page stale"]),
    "remove-call-roadmap": dict(
        file="tropo-roadmap.py",
        old="    release_pages_after(studio_root, touched=touched, former_releases=carried)\n",
        new="    pass\n",
        tests=[f"{_B_AC2}.test_03_a_placement_reaches_its_release_page"],
        phrases=["a placement did not reach its release page"]),
    "remove-call-lock-spec": dict(
        file="tropo-lock-dev-spec.py",
        old=("    _refresh_release_pages(files_dir.parent.parent, [dev_spec_uid, plan.notes.get(\"release_plan_appended\")],\n"
             "                           index_ok=projection_ok)\n"),
        new="",
        tests=[f"{_B_AC2}.test_10b_a_spec_lock_reaches_the_membership_of_a_plan_that_lists_members"],
        phrases=["the spec lock did not reach the plan's page"]),
    "remove-call-lock-plan": dict(
        file="tropo-lock-release-plan.py",
        old="    _refresh_release_page(release_plan_uid, files_dir)\n",
        new="",
        tests=[f"{_B_AC2}.test_13_a_plan_lock_freezes_the_membership_on_its_page"],
        phrases=["the plan lock did not reach the plan's page"]),
    "remove-call-verify": dict(
        file="tropo-verify.py",
        old="    _refresh_release_pages(studio, uid)\n",
        new="",
        tests=[f"{_B_AC2}.test_12_a_verification_receipt_shows_as_evidence"],
        phrases=["the verification receipt did not reach the page"]),
    "remove-call-close-task": dict(
        file="tropo-close-task.py",
        old="    refresh_release_pages(uid, index_ok=index_ok)\n",
        new="",
        tests=[f"{_B_AC2}.test_07_a_close_shows_with_its_event_and_its_implied_moves"],
        phrases=["the close's own event is not on the page"]),
    "close-task-before-emit": dict(          # the final-event-ordering control
        file="tropo-close-task.py",
        old=("    event_uid, error = emit_close(actor, event_data(uid, values))\n"
             "    refresh_release_pages(uid, index_ok=index_ok)\n"),
        new=("    refresh_release_pages(uid, index_ok=index_ok)\n"
             "    event_uid, error = emit_close(actor, event_data(uid, values))\n"),
        tests=[f"{_B_AC2}.test_07_a_close_shows_with_its_event_and_its_implied_moves"],
        phrases=["the close's own event is not on the page"]),
    "remove-call-list": dict(
        file="tropo-list.py",
        old="    _refresh_release_pages(before, row, index_ok=list_uid not in _ROWS_INDEX_FAILED, list_uid=list_uid if is_change else None)\n",
        new="",
        tests=[f"{_B_AC2}.test_08_a_list_row_shows_with_its_change_event"],
        # Since A213 2664 the --only child is silenced, so removing the gesture's one call removes ALL refresh: the first assertion fires, not the second.
        phrases=["the working-list row is not a next action on the page"]),
    "remove-call-authority": dict(
        file="tropo-group-authority.py",
        old="            _refresh_release_pages(root)\n",
        new="",
        tests=[f"{_B_AC2}.test_17_a_changed_authority_refreshes_every_page"],
        phrases=["an authority install left a page on the old revision"]),
    "remove-call-cockpit": dict(
        file=_B_ROUTE,
        old="  refreshReleasePages(uid);\n",
        new="",
        tests=[f"{_B_AC2}.test_14_a_cockpit_transition_refreshes_after_its_audit_event"],
        phrases=["the cockpit did not refresh the release pages after its audit event"]),
    "render-inside-lock-caller": dict(       # AC5's spec form: the plan lock's call moved inside its lock
        file="tropo-lock-release-plan.py",
        old=("            _emit_scope_locked(release_plan_uid, plan.notes, files_dir)\n"
             "    except (LockRefused, fan_in.FanInRefusal, ignition.IgnitionRefusal) as exc:\n"
             "        return 1, f\"REFUSED: {exc}\"\n"
             "    except lt.LockRefusal as exc:\n"
             "        return 1, f\"REFUSED: {exc}\"\n"
             "    except lt.LockApplyFailure as exc:\n"
             "        return 2, f\"PARTIAL: {exc}\"\n"
             "\n"
             "    _refresh_release_page(release_plan_uid, files_dir)\n"),
        new=("            _emit_scope_locked(release_plan_uid, plan.notes, files_dir)\n"
             "            _refresh_release_page(release_plan_uid, files_dir)\n"
             "    except (LockRefused, fan_in.FanInRefusal, ignition.IgnitionRefusal) as exc:\n"
             "        return 1, f\"REFUSED: {exc}\"\n"
             "    except lt.LockRefusal as exc:\n"
             "        return 1, f\"REFUSED: {exc}\"\n"
             "    except lt.LockApplyFailure as exc:\n"
             "        return 2, f\"PARTIAL: {exc}\"\n"
             "\n"),
        tests=[f"{_B_AC2}.test_13_a_plan_lock_freezes_the_membership_on_its_page"],
        phrases=["the plan lock called the adapter inside its workspace lock"]),
    # ---- AC5: the two controls builder A left for the call sites ----
    "roadmap-render-gates-release": dict(
        file="tropo-roadmap.py",
        old=("    render_board(studio_root, quiet=quiet)\n"
             "    if quiet:\n"
             "        return\n"
             "    release_pages_after("),
        new=("    if quiet:\n"
             "        return\n"
             "    try:\n"
             "        _load_tool(\"tropo-render-roadmap.py\", \"_roadmap_renderer\").render(studio_root)\n"
             "    except Exception:\n"
             "        return\n"
             "    release_pages_after("),
        tests=[f"{_B_AC2}.test_05_a_failed_whole_roadmap_render_does_not_skip_the_release_pages"],
        phrases=["a failed whole-roadmap render skipped the release pages"]),
    "generic-failure-silent": dict(
        file="tropo-rebuild-index.py",
        old="        _refresh_release_pages(vault, args.only, index_ok=only_rc == 0)\n",
        new=("        if only_rc == 0:\n"
             "            _refresh_release_pages(vault, args.only, index_ok=True)\n"),
        tests=[f"{_B_AC2}.test_15_a_failed_documented_refresh_leaves_no_current_page"],
        phrases=["a failed --only refresh left a current-looking page"]),
    # ---- AC7 ----
    "status-silent": dict(
        file="tropo-studio-status.py",
        old="    return ['  [release pages] %d not current (%s); see: python3 vault/tools/tropo-render-roadmap.py '\n",
        new=("    return []\n"
             "    return ['  [release pages] %d not current (%s); see: python3 vault/tools/tropo-render-roadmap.py '\n"),
        tests=[f"{_B_AC7}.test_a_failure_shows_in_both_surfaces_until_the_repair_clears_them"],
        phrases=["the Studio status did not show the non-current page"]),
    # ---- AC8 (mutates builder A's adapter in place; restored byte-identical) ----
    "absolute-links": dict(
        file="lib/release_board_refresh.py",
        old="    try:\n        document = work_view.portable_paths(work_view.render_page(model), ctx.root, ctx.spelled)\n",
        new=("    try:\n        document = work_view.render_page(model).replace(\"href='../_shared/board.css'\", "
             "\"href='\" + (ctx.root / 'boards' / '_shared' / 'board.css').as_uri() + \"'\")\n"),
        tests=[f"{_B_AC8}.test_a_moved_clone_renders_byte_identical_pages"],
        phrases=["the page differs between two clones at different roots"]),
    # ---- AC10 ----
    "adapter-raises-into-caller": dict(
        file="tropo-rebuild-index.py",
        old="    except Exception as exc:  # noqa: BLE001 - AC10: an adapter failure never reaches this tool's exit\n",
        new="    except ImportError as exc:  # mutant: the adapter's failure reaches the index tool\n",
        tests=[f"{_B_AC10}.test_every_caller_keeps_its_exit_code_and_stdout_when_the_adapter_fails"],
        phrases=["a caller's exit code changed when the adapter failed"]),
})


# =========================================================================== #
# ROUND 5 (builder A, Talos T110; Argus A211 ruling 1): "no page is affected"  #
# is decided on SOURCE BYTES before any parse. A plan names a record when the  #
# record's uid literal is in a plan's or the roadmap's front matter; a record   #
# names a plan when a plan uid (vault/files: any uid a plan or the roadmap     #
# names) is in the record's own bytes. A false positive costs the full         #
# computation; a false negative must be impossible. Plus R2-1 (a uid that      #
# lives outside vault/files) and Argus's ruling 4b (the unconfigured page's    #
# three exact steps).                                                          #
# =========================================================================== #
NEWM, PLACED_Y, DEP_X = "3e3b0011", "7a5c0701", "3e3b0012"
DEC_PLAN, DEC_MEMBER, ASK_P = "dec00011", "dec00012", "7a5c0801"
NOTE_MO, LINKER, SKILL, NOWHERE, BROKEN_PLAN = "a0e00001", "a0e00002", "ab5c0001", "0a1b2c3e", "9a0a0009"
TOOL_UID = "5b2e91c7"                                # vault/tools/tropo-lineage.py, a friendly-named tool
HEAVY_MODULES = ("lib.work_view", "lib.roadmap", "lib.list_rows")


def _byte_studio(base: Path) -> ReleaseStudio:
    """Every tie kind the census found, each on one record, in one standalone Studio."""
    s = ReleaseStudio(base)
    s.write(PLAN, type="release-plan", title="Plan one", status="design", state="active", release_version="1.103.0",
            dev_spec_uids=[M1, M2], modified="2026-09-30")
    s.write(PLAN2, type="release-plan", title="Plan two", status="design", state="active",
            release_version="1.107.0", dev_spec_uids=[M3], modified="2026-09-30")
    s.write(M1, type="task", title="Member one", status="active", state="active", modified="2026-10-01")
    s.write(M2, type="task", title="Member two", status="active", state="active", depends_on=[DEP_X],
            modified="2026-10-01")
    s.write(M3, type="task", title="Member three", status="active", state="active", modified="2026-10-01")
    s.write(DEP_X, type="task", title="A dependency of member two", status="active", state="active",
            modified="2026-10-01")
    s.write(PLACED_Y, type="task", title="Placed on the version", status="active", state="active",
            modified="2026-10-01")
    s.write(DEC_PLAN, type="decision", title="A decision naming the plan", status="design", state="active",
            refs=[PLAN], modified="2026-10-01")
    s.write(DEC_MEMBER, type="decision", title="A decision naming a member", status="design", state="active",
            refs=[M1], modified="2026-10-01")
    s.write(ASK_P, type="task", title="Asked of the principal about a placement", status="new", state="active",
            requested_of=PRINCIPAL, refs=[PLACED_Y], modified="2026-10-01")
    s.write(NOTE_MO, type="note", title="A note filed under the plan", state="active", member_of=[PLAN],
            modified="2026-10-01")
    s.path(LINKER).write_text(_front(LINKER, body=f"See [the plan](tropo-plan-one-{PLAN}.md).\n", type="note",
                                     title="Links the plan from its body", state="active", modified="2026-10-01"),
                              encoding="utf-8")
    s.write(UNRELATED, type="task", title="Unrelated work", status="active", state="active", modified="2026-09-01")
    s.roadmap(["1.103.0", "1.107.0"], [(PLACED_Y, "1.103.0")])
    s.working_list([{"item_id": "r1", "item_rank": 1, "item_status": "open", "item_record": M2,
                     "item_text": "Next step on member two"}])
    skills = s.root / "vault" / "skills"
    skills.mkdir(parents=True, exist_ok=True)
    (skills / "tropo-fixture-skill.md").write_text(
        f"---\nuid: '{SKILL}'\ntype: skill\nname: tropo-fixture-skill\ntitle: A fixture skill\nstate: active\n"
        "---\n\nA skill named by its slug, not its uid.\n", encoding="utf-8")
    s.event(M1, "2026-09-29T10:00:00Z")
    s.build_index()
    return s


class _FullPathSpy:
    """Counts constructions of the adapter's full computation (`_Context`); the cheap path makes none."""

    def __init__(self):
        self.calls = 0

    def patch(self):
        spy, real = self, adapter._Context

        class Spied(real):
            def __init__(inner, *args, **kwargs):
                spy.calls += 1
                super().__init__(*args, **kwargs)

        return mock.patch.object(adapter, "_Context", Spied)


class NoPageAffectedIsDecidedOnSourceBytes(unittest.TestCase):
    """Round 5 pins: each tie kind, each doubt, the index never read, the heavy modules never imported."""

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-r5-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _byte_studio(self._tmp)
        first = adapter.refresh_plans(self.s.root, gesture="fixture")
        _planted(first.written == [PLAN, PLAN2], f"the first refresh wrote {first.written}")

    def touch(self, uid, **kwargs):
        spy = _FullPathSpy()
        with spy.patch():
            result = adapter.refresh_after_write(self.s.root, [uid], gesture="r5", **kwargs)
        return result, spy.calls

    def assertCheap(self, uid, message):
        result, calls = self.touch(uid)
        self.assertIsNone(result.error, f"the adapter failed: {result.error}")
        self.assertEqual((calls, result.plans), (0, {}), message)

    def assertFull(self, uid, message):
        result, calls = self.touch(uid)
        self.assertIsNone(result.error, f"the adapter failed: {result.error}")
        self.assertGreater(calls, 0, message)
        return result

    # -- the plan names the record ----------------------------------------------------------
    def test_a_plan_naming_the_record_by_dev_spec_uids_is_seen_through_a_stale_plan_row(self):
        self.s.write(NEWM, type="task", title="Joined the plan", status="active", state="active",
                     modified="2026-10-02")
        self.s.freshen(NEWM)
        self.s.write(PLAN, type="release-plan", title="Plan one", status="design", state="active",
                     release_version="1.103.0", dev_spec_uids=[M1, M2, NEWM], modified="2026-10-02")
        self.s.edit(UNRELATED, "status", "review")
        self.s.freshen(UNRELATED)                 # the plan's row is stale; the database's mtime moved past it
        _planted(NEWM not in ((self.s.indexed(PLAN) or {}).get("dev_spec_uids") or []), "the plan row is current")
        result = self.assertFull(NEWM, "a plan naming the record by dev_spec_uids was not seen")
        self.assertIn(PLAN, result.written)
        self.assertIn("Joined the plan", self.s.text(PLAN))

    def test_a_roadmap_placement_naming_the_record_is_seen(self):
        placed = "7a5c0702"
        self.s.write(placed, type="task", title="Placed by the roadmap", status="active", state="active",
                     modified="2026-10-02")
        self.s.freshen(placed)
        self.s.roadmap(["1.103.0", "1.107.0"], [(PLACED_Y, "1.103.0"), (placed, "1.103.0")])
        result = self.assertFull(placed, "a roadmap placement naming the record was not seen")
        self.assertIn(PLAN, result.written)
        self.assertIn("Placed by the roadmap", self.s.text(PLAN))

    # -- the record names the plan ----------------------------------------------------------
    def test_a_record_naming_the_plan_by_refs_is_seen(self):
        decision = "dec00013"
        self.s.write(decision, type="decision", title="A new decision on the plan", status="design",
                     state="active", refs=[PLAN], modified="2026-10-02")
        result = self.assertFull(decision, "a record naming the plan by refs was not seen")
        self.assertIn(PLAN, result.written)
        self.assertIn("A new decision on the plan", self.s.text(PLAN))

    def test_a_record_naming_the_plan_only_by_member_of_takes_the_cheap_path(self):
        # Round 9 (Argus A212's AC10 ruling) INVERTED round 5's
        # `test_a_record_naming_the_plan_by_member_of_is_never_called_unaffected`. "No page is affected" now means
        # the relation rule selects no plan, and `member_of` is not one of the rule's ties (no page reads it): the
        # full computation selects nothing for this note, so the cheap path, which runs the same rule, may not
        # either. The relation it does carry, `refs`, keeps its pin above.
        self.assertCheap(NOTE_MO, "a record naming the plan only by member_of ran the full computation")

    # -- doubt, the index, the imports ------------------------------------------------------
    def test_an_unrelated_record_takes_the_cheap_path(self):
        self.assertCheap(UNRELATED, "an unrelated record did not take the cheap path")

    def test_the_cheap_path_opens_the_index_image_read_only_and_nothing_else(self):
        # Round 9: Argus A212's ruling makes the cheap path FIND plans in the index (derived reads find, source
        # asserts). A213 2774/2795 moves that read from the JSON-lines scan to the SQLite image's board columns: the
        # cheap path opens the image, READ-ONLY (a `mode=ro` URI), and no other database. That the index is never the
        # assertion is pinned by the stale-row tests.
        import sqlite3
        opened = []
        real = sqlite3.connect

        def watching(*args, **kwargs):
            opened.append(args[0] if args else kwargs.get("database"))
            return real(*args, **kwargs)

        with mock.patch.object(sqlite3, "connect", watching):
            self.assertCheap(UNRELATED, "an unrelated record did not take the cheap path")
        self.assertTrue(opened, "the cheap path did not read the SQLite image")
        self.assertEqual([], [path for path in opened if not (str(path).startswith("file:") and str(path).endswith("00-index.sqlite?mode=ro"))],
                         "the cheap path opened something other than the index image, read-only")

    def test_an_unterminated_plan_file_elsewhere_neither_reaches_nor_blocks_a_record(self):
        # Round 9 (Argus A212's AC10 ruling) INVERTED round 5's `test_a_plan_with_an_unreadable_body_is_doubt`.
        # A file whose front matter never closes is not a release plan to `work_view.release_plan_records` (its
        # `frontmatter_text` is None), so the full computation relates nothing to it; the cheap path finds plans
        # by the same per-file rule and agrees. The ruling keeps doubt only for what the cheap inputs cannot
        # settle; this is settled. (A plan whose YAML does not parse is a plan, `unreadable`: round 6's pins.)
        self.s.path(BROKEN_PLAN).write_text(
            f"---\nuid: '{BROKEN_PLAN}'\ntype: release-plan\ntitle: Cut off mid-write\nrelease_version: '1.109.0'\n"
            f"dev_spec_uids:\n  - '{UNRELATED}'\n", encoding="utf-8")       # no closing fence
        _planted(BROKEN_PLAN not in {p["uid"] for p in work_view.release_plan_records(self.s.root)},
                 "the full computation reads the unterminated file as a plan")
        self.assertCheap(UNRELATED, "an unterminated plan file elsewhere made an unrelated record run the full "
                                    "computation")

    def test_a_uid_found_nowhere_and_named_by_no_plan_takes_the_cheap_path(self):
        # Round 6 (Talos, on round 5's finding 3) INVERTED round 5's
        # `test_a_uid_found_nowhere_runs_the_full_computation`: a uid no file carries has no bytes that could
        # name a plan, so only a plan or the roadmap naming it can tie it to a page, and here none does. Its
        # other half, a uid found nowhere that a plan DOES name, is round 6's
        # `test_a_deleted_member_refreshes_only_the_plan_that_names_it`.
        self.assertCheap(NOWHERE, "a uid found nowhere and named by no plan ran the full computation")

    def test_a_plan_or_the_roadmap_itself_is_never_called_unaffected(self):
        for uid in (PLAN, ROADMAP):
            with self.subTest(uid=uid):
                self.assertFull(uid, "a touched plan or roadmap was called unaffected")

    def test_a_former_release_is_never_called_unaffected(self):
        result, calls = self.touch(UNRELATED, former_releases=["1.103.0"])
        self.assertGreater(calls, 0, "a call carrying a former release was called unaffected")

    def test_the_cheap_path_imports_no_page_module(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from lib import release_board_refresh as a; "
                "r = a.refresh_after_write(sys.argv[2], [sys.argv[3]], gesture='lazy'); "
                "print(r.plans, r.error, sorted(m for m in sys.modules if m in %r))" % (HEAVY_MODULES,))
        done = subprocess.run([sys.executable, "-B", "-c", code, str(TOOLS), str(self.s.root), UNRELATED],
                              capture_output=True, text=True, env=_clean_env(), timeout=120)
        # Round 9: the cheap path now asserts plans and the roadmap from source with the full computation's own
        # reader, `lib.roadmap` (one reader for both paths, Argus A212's ruling); the page modules it must still
        # never import are `lib.work_view` and `lib.list_rows` (a touched list imports the row reader on use).
        self.assertEqual(done.stdout.strip(), "{} None ['lib.roadmap']",
                         f"the cheap path imported a page module: {done.stdout.strip()} {done.stderr[-300:]}")

    def test_the_admitted_vocabulary_is_one_word(self):
        self.assertEqual(adapter.ADMITTED, work_view.ADMITTED)
        self.assertEqual(adapter._RELEASES, work_view.RELEASES_RELATIVE)

    # -- R2-1: a uid that lives outside vault/files -------------------------------------------
    def test_a_tool_uid_takes_the_cheap_path(self):
        _planted((self.s.root / "vault" / "tools" / "tropo-lineage.py").read_text().count(TOOL_UID),
                 "the fixture tool does not carry its uid")
        self.assertCheap(TOOL_UID, "a tool uid ran the full computation")

    def test_a_skill_uid_takes_the_cheap_path(self):
        self.assertCheap(SKILL, "a skill uid ran the full computation")

    def test_an_only_of_a_tool_uid_writes_no_page(self):
        stamps = self.s.age(PLAN, PLAN2)
        done = subprocess.run([sys.executable, "-B", str(self.s.root / "vault" / "tools" / "tropo-rebuild-index.py"),
                               "--vault-path", str(self.s.root), "--only", TOOL_UID],
                              cwd=self.s.root, capture_output=True, text=True, env=_clean_env(), timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])
        self.assertEqual(self.s.mtimes(stamps), stamps, "an --only of a tool uid touched a release page")


class TheByteDecisionAgreesWithTheFullComputation(unittest.TestCase):
    """The deterministic differential: for every record of the fixture corpus (every tie kind), change
    its bytes, ask the prefilter, then run the full computation as the oracle. A record the prefilter
    calls unaffected while the oracle writes a page is a false negative, and there must be none."""

    def test_no_record_is_called_unaffected_while_the_full_computation_writes_a_page(self):
        tmp = Path(tempfile.mkdtemp(prefix="release-board-r5-diff-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        s = _byte_studio(tmp)
        first = adapter.refresh_plans(s.root, gesture="fixture")
        _planted(first.written == [PLAN, PLAN2], f"the first refresh wrote {first.written}")
        pages = s.root / "boards" / "releases"
        sources = {uid: s.path(uid) for uid in (M1, M2, M3, DEP_X, PLACED_Y, DEC_PLAN, DEC_MEMBER, ASK_P,
                                                NOTE_MO, LINKER, UNRELATED, LIST, PLAN, PLAN2, ROADMAP)}
        sources[SKILL] = s.root / "vault" / "skills" / "tropo-fixture-skill.md"
        sources[TOOL_UID] = s.root / "vault" / "tools" / "tropo-lineage.py"
        outcomes, defects = {}, []
        for uid, path in sorted(sources.items()):
            original, saved = path.read_bytes(), tmp / "pages-saved"
            shutil.copytree(pages, saved, dirs_exist_ok=False)
            try:
                path.write_bytes(original + b"\n<!-- a byte change -->\n")
                spy = _FullPathSpy()
                with spy.patch():
                    adapter.refresh_after_write(s.root, [uid], gesture="probe")
                cheap = spy.calls == 0
                shutil.rmtree(pages)
                shutil.copytree(saved, pages)
                with mock.patch.object(adapter, "_quick_unaffected", return_value=False):
                    oracle = adapter.refresh_after_write(s.root, [uid], gesture="oracle")
                outcomes[uid] = ("cheap" if cheap else "full", tuple(oracle.written))
                if cheap and oracle.written:
                    defects.append((uid, oracle.written))
            finally:
                path.write_bytes(original)
                shutil.rmtree(pages)
                shutil.copytree(saved, pages)
                shutil.rmtree(saved)
        written = {uid for uid, (_way, wrote) in outcomes.items() if wrote}
        _planted({M1, M2, PLACED_Y, DEC_PLAN, DEC_MEMBER, ASK_P, DEP_X, LIST} <= written,
                 f"the oracle does not see every tie kind: {outcomes}")
        self.assertEqual(defects, [], f"false negatives (called unaffected, the full computation wrote): {outcomes}")
        self.assertEqual(outcomes[UNRELATED][0], "cheap", f"the unrelated record was not cheap: {outcomes}")


class TheUnconfiguredPageSaysExactlyWhatToRun(unittest.TestCase):
    """Argus A211 ruling 4b: the unconfigured page prints the exact file to edit, the exact line to add
    and the exact refresh command, and following them takes the page out of `unconfigured`."""

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-r5-declare-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _authority_studio(self._tmp)
        self.s.definition(declare=False)
        result = adapter.refresh_plans(self.s.root, [PLAN], gesture="fixture")
        _planted(result.plans[PLAN].state == "unconfigured", f"the page is {result.plans[PLAN].state}")
        self.declare = (result.plans[PLAN].model or {}).get("declare") or ""

    def test_the_page_names_the_file_the_line_and_the_command(self):
        for exact in (f"vault/files/{DEFINITION}.md", "publication_audience: <group uid>",
                      "python3 vault/tools/tropo-render-roadmap.py --refresh-releases"):
            with self.subTest(exact=exact):
                self.assertIn(exact, self.declare, "the unconfigured page does not print an exact step")
        page = self.s.text(PLAN)
        for exact in (f"vault/files/{DEFINITION}.md", "publication_audience: &lt;group uid&gt;",
                      "python3 vault/tools/tropo-render-roadmap.py --refresh-releases"):
            with self.subTest(page=exact):
                self.assertIn(exact, page)
        self.assertIn(f"vault/files/{DEFINITION}.md", str(self.s.sidecar(PLAN).get("failure")))

    def test_following_the_printed_steps_takes_the_page_out_of_unconfigured(self):
        shutil.copy2(TOOLS / "tropo-render-roadmap.py", self.s.root / "vault" / "tools" / "tropo-render-roadmap.py")
        edit = re.search(r"edit (\S+?):", self.declare)
        command = re.search(r"`(python3 [^`]+)`", self.declare)
        _planted(edit and command, f"the steps cannot be read from: {self.declare!r}")
        target = self.s.root / edit.group(1)
        text = target.read_text(encoding="utf-8")
        head, _sep, body = text[4:].partition("\n---\n")
        target.write_text(f"---\n{head}\npublication_audience: {CREW}\n---\n{body}", encoding="utf-8")
        argv = command.group(1).split()
        done = subprocess.run([sys.executable, "-B", *argv[1:]], cwd=self.s.root, capture_output=True, text=True,
                              env=_clean_env(), timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        sidecar = self.s.sidecar(PLAN)
        self.assertEqual((sidecar.get("state"), sidecar.get("audience")), ("current", CREW),
                         "following the printed steps did not take the page out of unconfigured")


_R5 = f"{MODULE}.NoPageAffectedIsDecidedOnSourceBytes"
_R5_DIFF = f"{MODULE}.TheByteDecisionAgreesWithTheFullComputation"
_R5_DECLARE = f"{MODULE}.TheUnconfiguredPageSaysExactlyWhatToRun"

CONTROLS.update({
    # ---- round 5: the byte prefilter (each direction, the roadmap, the index, doubt, the imports) ----
    # Round 9 (Argus A212's AC10 ruling) removed the byte prefilter these anchored on: each is re-anchored to
    # the mechanism that now carries the same claim, its name kept; the record lists every one that moved.
    "prefilter-searches-only-plan-files": dict(
        # Now: the cheap path FINDS the roadmap among the index rows (task f01565bfd042: the rows typed as the word and the
        # rows that mention it, which `_candidates` builds for both finders; the mutation removes both).
        file="lib/release_board_refresh.py",
        old=('    typed = set(index.by_type.get(word, ()))\n'
             '    candidates = [os.path.join(str(root), rel) for rel in index.by_type.get(word, ())]\n'
             '    candidates += [os.path.join(str(root), rel) for rel in index.mentioning.get(word, ())\n'
             '                   if rel not in typed and not index.settled(root, rel, word)]\n'),
        new="    candidates = []\n",
        tests=[f"{_R5}.test_a_roadmap_placement_naming_the_record_is_seen"],
        phrases=["a roadmap placement naming the record was not seen"]),
    "prefilter-searches-only-the-record": dict(
        # Now: the relation rule's member case (the plan names the record), shared by both paths.
        file="lib/release_board_refresh.py",
        old="            if uid in named:\n                affected.add(plan_uid)\n",
        new="            if False:\n                affected.add(plan_uid)\n",
        tests=[f"{_R5}.test_a_plan_naming_the_record_by_dev_spec_uids_is_seen_through_a_stale_plan_row"],
        phrases=["a plan naming the record by dev_spec_uids was not seen"]),
    "prefilter-ignores-refs": dict(
        # Now: the relation rule's refs case. Its second target, the member_of pin, was inverted by the
        # ruling (member_of is not a relation), so it is no longer a target.
        file="lib/release_board_refresh.py",
        old='        hits = set(fact["refs"]) if fact["refs"] is not None else set(fact["tokens"])\n',
        new='        hits = set() if fact["refs"] is not None else set(fact["tokens"])\n',
        tests=[f"{_R5}.test_a_record_naming_the_plan_by_refs_is_seen"],
        phrases=["a record naming the plan by refs was not seen"]),
    "prefilter-trusts-the-index-for-plan-uids": dict(
        # Now: the cheap path asserts each plan from SOURCE; the mutant asserts it from its index row.
        file="lib/release_board_refresh.py",
        old=('    try:\n        front = R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))\n'
             '    except (R.UnreadableRoadmap, OSError):\n        return {"uid": path.stem'),
        new=('    try:\n        front = next((json.loads(_line) for _name in _INDEX_FILES\n'
             '                      if os.path.isfile(os.path.join(str(path.parents[2]), _name))\n'
             '                      for _line in open(os.path.join(str(path.parents[2]), _name), "rb")\n'
             '                      if f\'"path":"vault/{path.parent.name}/{path.name}"\'.encode() in _line), None) \\\n'
             '            or R._split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))\n'
             '    except (R.UnreadableRoadmap, OSError):\n        return {"uid": path.stem'),
        tests=[f"{_R5}.test_a_plan_naming_the_record_by_dev_spec_uids_is_seen_through_a_stale_plan_row"],
        phrases=["a plan naming the record by dev_spec_uids was not seen"]),
    "a-doubt-returns-unaffected": dict(
        # Now: the cheap path's doubt (what its inputs cannot settle) answers "unaffected". Its two targets
        # were inverted by the ruling; the targets are the doubts that remain.
        file="lib/release_board_refresh.py",
        old="    if inputs is None:\n        return False\n",
        new="    if inputs is None:\n        return True\n",
        tests=[f"{MODULE}.OneRuleDecidesBothPaths.test_two_roadmaps_that_both_parse_are_doubt",
               f"{MODULE}.OneRuleDecidesBothPaths.test_a_touched_release_page_definition_is_doubt_that_reaches_every_page",
               f"{MODULE}.OneRuleDecidesBothPaths.test_no_index_file_means_the_full_computation_runs"],
        phrases=["two roadmaps that both parse were not doubt", "a touched release-page definition was not doubt",
                 "with no index file to find plans in, the cheap path still answered"]),
    "unterminated-plan-not-doubt": dict(
        # Now: a file whose front matter never closes is not a plan, by release_plan_records' own per-file rule,
        # which the cheap path applies word for word; the mutant reads it as a plan anyway.
        file="lib/release_board_refresh.py",
        old='    if head is None or "release-plan" not in head:\n        return None\n',
        new=('    if head is None:\n        head = path.read_text(encoding="utf-8", errors="replace")\n'
             '    if "release-plan" not in head:\n        return None\n'),
        tests=[f"{MODULE}.TheCheapFinderReadsWhatTheFullComputationReads"
               ".test_the_plans_found_are_the_plans_release_plan_records_reads"],
        phrases=["the cheap plan finder disagrees with release_plan_records"]),
    "page-modules-imported-eagerly": dict(
        file="lib/release_board_refresh.py",
        old='work_view = _Lazy("lib.work_view")\n',
        new="from lib import work_view  # noqa: E402\n",
        tests=[f"{_R5}.test_the_cheap_path_imports_no_page_module"],
        phrases=["the cheap path imported a page module"]),
    # ---- R2-1: a uid outside vault/files ----
    "resolver-ignores-the-other-homes": dict(
        # Round 9 re-anchored: the round-5/6 resolver is gone. A tool or a skill takes the cheap path because
        # the one record reader finds no relation in it (the governed resolver does not search vault/tools; a
        # slug-named skill has no plan-home carrier), never doubt. The mutant makes a uid with no plan-home
        # carrier doubt.
        file="lib/release_board_refresh.py",
        old="        carriers = _plan_home_carriers(root, uid)\n",
        new="        carriers = _plan_home_carriers(root, uid)\n        if not carriers:\n            return set(), True\n",
        tests=[f"{_R5}.test_a_tool_uid_takes_the_cheap_path", f"{_R5}.test_a_skill_uid_takes_the_cheap_path"],
        phrases=["a tool uid ran the full computation", "a skill uid ran the full computation"]),
    # ---- ruling 4b: the unconfigured page's three exact steps ----
    "declare-without-the-path": dict(
        file="lib/release_board_refresh.py",
        old='        where = f"edit {source}: add the line `{DECLARE_LINE}` to its front matter"\n',
        new='        where = f"edit the definition: add the line `{DECLARE_LINE}` to its front matter"\n',
        tests=[f"{_R5_DECLARE}.test_the_page_names_the_file_the_line_and_the_command",
               f"{_R5_DECLARE}.test_following_the_printed_steps_takes_the_page_out_of_unconfigured"],
        phrases=["the unconfigured page does not print an exact step"]),
})


# =========================================================================== #
# ROUND 6 (builder A, Talos T110, from round 5's findings 3, 4 and 5): what    #
# "doubt" costs. A uid no file carries is decided by the plans alone: a typo   #
# reaches no page, a deleted member reaches the plans that name it. A touched  #
# record whose relations cannot be read reaches the pages a plan or its own    #
# bytes tie it to, never every page. And the adapter's resolver is held to the #
# REAL `tropo-rebuild-index.py --only`, home by home.                          #
# =========================================================================== #
TYPO, TWIN, DEC_FRIENDLY, LIST2 = NOWHERE, "a0e00003", "dec00021", "11570002"
#: A plan `work_view.release_plan_records` reports as `unreadable`: its front matter closes (so the readers
#: find it and the byte prefilter reads its type) but does not parse as YAML.
UNPARSEABLE_PLAN = (f"---\nuid: '{BROKEN_PLAN}'\ntype: release-plan\ntitle: Broken YAML\nrelease_version: '1.109.0'\n"
                    f"dev_spec_uids: [unclosed\n---\n\nA plan nobody can read.\n")


def _release_files(root: Path) -> dict:
    """{name: (sha256, mtime_ns)} for every file under boards/releases."""
    folder = root / "boards" / "releases"
    if not folder.is_dir():
        return {}
    return {path.name: (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
            for path in sorted(folder.iterdir()) if path.is_file()}


def _only(root: Path, uid: str, *, adapter_on: bool = True) -> subprocess.CompletedProcess:
    """The fixture's real `tropo-rebuild-index.py --only <uid>`. With `adapter_on=False` the process-guard
    marker makes call site A refuse, so only the tool's own resolution and row refresh run."""
    env = _clean_env() if adapter_on else _clean_env(**{adapter.ADAPTER_ENV: "test-fixture"})
    return subprocess.run([sys.executable, "-B", str(root / "vault" / "tools" / "tropo-rebuild-index.py"),
                           "--vault-path", str(root), "--only", uid],
                          cwd=root, capture_output=True, text=True, env=env, timeout=300)


def _only_in_process(root: Path, uid: str) -> tuple:
    """The same real tool, run in THIS process, so the adapter's spies see the call its site A makes."""
    import contextlib
    import io
    import runpy
    tool = root / "vault" / "tools" / "tropo-rebuild-index.py"
    sink, code = io.StringIO(), 0
    with mock.patch.object(sys, "argv", [str(tool), "--vault-path", str(root), "--only", uid]), \
            contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        try:
            runpy.run_path(str(tool), run_name="__main__")
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 1)
    return code, sink.getvalue()


class _Watched:
    """The full-path spy (`_Context`) plus the list of every plan the full computation rendered."""

    def __init__(self):
        self.spy, self.rendered, self._patches = _FullPathSpy(), [], []

    @property
    def full(self) -> int:
        return self.spy.calls

    def __enter__(self):
        real, rendered = adapter._refresh_plan, self.rendered

        def recording(ctx, plan_uid, **kwargs):
            rendered.append(plan_uid)
            return real(ctx, plan_uid, **kwargs)

        self._patches = [self.spy.patch(), mock.patch.object(adapter, "_refresh_plan", recording)]
        for patch in self._patches:
            patch.__enter__()
        return self

    def __exit__(self, *exc):
        for patch in reversed(self._patches):
            patch.__exit__(*exc)
        return False


class DoubtReachesOnlyThePagesItCanAffect(unittest.TestCase):
    """Round 6 pins on the two-plan fixture. PLAN2's page and sidecar bytes are the witness that a call
    reached nothing it could not affect."""

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-r6-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _byte_studio(self._tmp)
        first = adapter.refresh_plans(self.s.root, gesture="fixture")
        _planted(first.written == [PLAN, PLAN2], f"the first refresh wrote {first.written}")

    def files_of(self, plan_uid) -> dict:
        return {name: value for name, value in _release_files(self.s.root).items()
                if name.startswith(f"{plan_uid}.")}

    def touch(self, uid, **kwargs):
        with _Watched() as watched:
            result = adapter.refresh_after_write(self.s.root, [uid], gesture="r6", **kwargs)
        self.assertIsNone(result.error, f"the adapter failed: {result.error}")
        return result, watched

    # -- finding 3 / ruling 1(a), 1(b): a uid no file carries ------------------------------------
    def test_a_typo_on_a_failed_index_marks_no_page(self):
        before = _release_files(self.s.root)
        result, _watched = self.touch(TYPO, index_ok=False)
        self.assertEqual(sorted(result.plans), [], "a typo on a failed index selected a page")
        self.assertEqual(_release_files(self.s.root), before, "a typo on a failed index changed a release file")

    def test_an_only_of_a_typo_exits_1_and_writes_nothing_under_boards_releases(self):
        before = _release_files(self.s.root)
        done = _only(self.s.root, TYPO)
        self.assertEqual(done.returncode, 1, f"--only of a typo did not fail: {done.stdout[-300:]}{done.stderr[-300:]}")
        self.assertIn("no governed file", done.stderr)
        self.assertEqual(_release_files(self.s.root), before, "an --only of a typo wrote under boards/releases")

    def test_a_deleted_member_refreshes_only_the_plan_that_names_it(self):
        self.s.path(M2).unlink()
        second = self.files_of(PLAN2)
        result, watched = self.touch(M2)
        self.assertGreater(watched.full, 0, "a deleted member a plan names took the cheap path")
        self.assertEqual(watched.rendered, [PLAN], "a deleted member did not reach exactly the plan that names it")
        self.assertIn(PLAN, result.written, "the plan naming a deleted member was not rewritten")
        self.assertEqual(self.files_of(PLAN2), second, "a deleted member touched the other plan's page")

    def test_an_only_of_a_deleted_member_marks_only_the_plan_that_names_it(self):
        self.s.path(M2).unlink()
        second = self.files_of(PLAN2)
        done = _only(self.s.root, M2)
        self.assertEqual(done.returncode, 1, f"--only of a deleted record did not fail: {done.stderr[-300:]}")
        self.assertNotEqual(self.s.sidecar(PLAN).get("state"), "current",
                            "the plan naming a deleted member still reads current over a failed index refresh")
        self.assertEqual(self.files_of(PLAN2), second, "an --only of a deleted member touched the other plan's page")

    def test_a_deleted_member_reaches_its_plan_even_when_no_page_lists_it(self):
        # Without a page, no sidecar lists the member, so only direction 1 on a uid no file carries reaches it.
        for path in (self.s.page(PLAN), self.s.page(PLAN).with_suffix(".json")):
            path.unlink()
        self.s.path(M2).unlink()
        result, watched = self.touch(M2)
        self.assertEqual(watched.rendered, [PLAN], "a deleted member no page lists did not reach the plan naming it")
        self.assertIn(PLAN, result.written)

    def test_a_uid_carried_by_two_files_reaches_what_either_file_names(self):
        # Round 9 (Argus A212's AC10 ruling) INVERTED round 6's `test_a_uid_carried_by_two_files_is_doubt`. The full
        # computation never made two carriers doubt: the governed resolver refuses the ambiguity, and the uid's
        # relations are then read from the bytes of EVERY plan-home file that carries it (`_unread_relations`). The
        # cheap path runs the same rule on the same reads: two carriers that name nothing select nothing, and a
        # second carrier whose bytes name the plan still reaches it (Talos's MA9: never the first file only).
        for name in (f"{TWIN}.md", f"a-twin-{TWIN}.md"):
            (self.s.root / "vault" / "files" / name).write_text(
                _front(TWIN, type="note", title="One of two files claiming a uid", state="active"), encoding="utf-8")
        result, watched = self.touch(TWIN)
        self.assertEqual((watched.full, result.plans), (0, {}),
                         "two files carrying a uid and naming nothing ran the full computation")
        (self.s.root / "vault" / "files" / f"a-twin-{TWIN}.md").write_text(
            _front(TWIN, type="note", title="The second carrier names the plan", state="active", refs=[PLAN]),
            encoding="utf-8")
        _result, watched = self.touch(TWIN)
        self.assertEqual(watched.rendered, [PLAN], "the second file carrying a uid was not read for its relations")

    # -- finding 4: relations that cannot be read reach what ties them, never every page ----------
    def test_an_only_of_a_tool_a_plan_names_renders_that_plan_only(self):
        self.s.write(PLAN, type="release-plan", title="Plan one", status="design", state="active",
                     release_version="1.103.0", dev_spec_uids=[M1, M2, TOOL_UID], modified="2026-10-02")
        self.s.freshen(PLAN)
        _planted(adapter.refresh_plans(self.s.root, [PLAN], gesture="fixture").plans[PLAN].state == "current",
                 "the plan naming the tool is not current")
        second = self.files_of(PLAN2)
        with _Watched() as watched:
            code, output = _only_in_process(self.s.root, TOOL_UID)
        self.assertEqual(code, 0, output[-400:])
        self.assertEqual(watched.full, 1, "an --only of a tool did not make exactly one full computation")
        self.assertEqual(watched.rendered, [PLAN], "an --only of a tool one plan names rendered other plans")
        self.assertEqual(self.files_of(PLAN2), second, "an --only of a tool touched the other plan's page")

    def test_a_decision_the_resolver_cannot_name_reaches_only_its_plan(self):
        (self.s.root / "vault" / "files" / "a-decision-named-by-its-slug-alone.md").write_text(
            _front(DEC_FRIENDLY, type="decision", title="A slug-named decision on the plan", status="design",
                   state="active", refs=[PLAN], modified="2026-10-02"), encoding="utf-8")
        second = self.files_of(PLAN2)
        result, watched = self.touch(DEC_FRIENDLY)
        self.assertIn(PLAN, result.written, "a decision the resolver cannot name did not reach its plan")
        sidecar = self.s.sidecar(PLAN)
        self.assertTrue(DEC_FRIENDLY in (sidecar.get("contributors") or [])
                        or adapter._hash_uid(PLAN, DEC_FRIENDLY) in (sidecar.get("withheld") or []),
                        f"the plan's page does not bind the decision: {sidecar}")
        self.assertEqual(watched.rendered, [PLAN], "a decision the resolver cannot name reached every page")
        self.assertEqual(self.files_of(PLAN2), second)

    def test_a_list_named_by_its_uid_without_a_uid_line_is_doubt_that_reaches_only_its_plan(self):
        (self.s.root / "vault" / "files" / f"{LIST2}.md").write_text(
            "---\ntype: list\ntitle: working list with no uid line\nowner: alice\nlist_kind: working\n"
            f"list_order: item_rank\ndata_path: vault/lists/{LIST2}.jsonl\nstate: active\nmodified: '2026-10-02'\n"
            "---\n\nA working list whose uid is its file name.\n", encoding="utf-8")
        (self.s.root / "vault" / "lists" / f"{LIST2}.jsonl").write_text(json.dumps(
            {"item_id": "r1", "item_rank": 1, "item_status": "open", "item_record": M1,
             "item_text": "Next step on member one"}) + "\n", encoding="utf-8")
        second = self.files_of(PLAN2)
        _result, watched = self.touch(LIST2)
        # A reader takes this list's uid from its file name (`list_rows._scan_working_wrappers`), so the
        # prefilter may not call it unaffected; the full computation reads its rows' bytes.
        self.assertGreater(watched.full, 0, "a file named by the uid that does not declare it was not doubt")
        self.assertEqual(watched.rendered, [PLAN], "a list named by its uid alone did not reach exactly its plan")
        self.assertEqual(self.files_of(PLAN2), second)

    def test_an_unreadable_plan_elsewhere_does_not_widen_an_index_failure(self):
        self.s.path(BROKEN_PLAN).write_text(UNPARSEABLE_PLAN, encoding="utf-8")
        _planted([p["read"] for p in work_view.release_plan_records(self.s.root) if p["uid"] == BROKEN_PLAN]
                 == ["unreadable"], "the broken plan is not reported unreadable")
        first = self.files_of(PLAN)
        result, _watched = self.touch(M3, index_ok=False)
        self.assertEqual(sorted(result.plans), [PLAN2], "an unreadable plan elsewhere widened an index failure")
        self.assertEqual(self.files_of(PLAN), first, "an unrelated page was marked")

    def test_an_unreadable_plan_elsewhere_does_not_widen_a_refresh(self):
        self.s.path(BROKEN_PLAN).write_text(UNPARSEABLE_PLAN, encoding="utf-8")
        _planted([p["read"] for p in work_view.release_plan_records(self.s.root) if p["uid"] == BROKEN_PLAN]
                 == ["unreadable"], "the broken plan is not reported unreadable")
        self.s.edit(M3, "status", "review")
        result, watched = self.touch(M3)
        self.assertEqual(watched.rendered, [PLAN2], "an unreadable plan elsewhere made a touch render every page")
        self.assertIn(PLAN2, result.written)

    # -- Talos's round-5 mutants MA9 and MA10 ------------------------------------------------------
    def test_no_index_database_means_the_full_computation_runs(self):
        (self.s.root / "vault" / "00-index.sqlite").unlink()
        _result, watched = self.touch(UNRELATED)
        self.assertGreater(watched.full, 0, "with no index database the cheap path still answered")


#: Where the drift test plants: every `lib/governed_path.GOVERNED_HOMES` home and every home the adapter's
#: resolver names (`_PLAN_HOMES`, `_OTHER_HOMES`, one agent's memory home).
DRIFT_AGENT_MEMORY = "agents/drift-agent/.tropo-capsule/memory/entries"
#: Round 9: the homes round 6's resolver also searched (its `_OTHER_HOMES`, gone with it). The drift test
#: keeps planting in them, so the table still shows what `--only` resolves there.
DRIFT_OTHER_HOMES = ("vault/agents", "vault/playbooks", "vault/skills", "vault/session-agents", "vault/tools",
                     "vault/actions", "vault/capsules", ".tropo-studio/memory/entries")


def _drift_cases() -> list:
    from lib.governed_path import GOVERNED_HOMES
    homes = list(dict.fromkeys([*GOVERNED_HOMES, *adapter._PLAN_HOMES, *DRIFT_OTHER_HOMES, DRIFT_AGENT_MEMORY]))
    cases = []
    for home in homes:
        variants = ["bare.md", "anchored.md", "friendly.md"]
        variants += {"vault/tools": ["bare.py", "friendly.py", "bare.json"], "vault/actions": ["bare.json"]}.get(home, [])
        for variant in variants:
            cases.append((home, variant, f"d71f{len(cases) + 1:04x}"))
    return cases


def _plant_drift(root: Path, home: str, variant: str, uid: str) -> Path:
    kind, ext = variant.split(".")
    tag = re.sub(r"[^a-z0-9]+", "-", home.lower()).strip("-")
    name = {"bare": f"{uid}.{ext}", "anchored": f"drift-{tag}-{uid}.{ext}",
            "friendly": f"tropo-drift-{tag}-{kind}.{ext}"}[kind]
    path = root / home / name
    path.parent.mkdir(parents=True, exist_ok=True)
    title = f"Drift fixture {home} {variant}"
    if ext == "md":
        text = (f"---\nuid: '{uid}'\ntype: note\ntitle: {title}\nstate: active\nmodified: '2026-10-07'\n"
                "---\n\nA drift fixture.\n")
    elif ext == "py":
        text = (f'#!/usr/bin/env python3\n"""\n---\nuid: {uid}\nname: tropo-drift-{tag}\ntype: tool\n'
                f'title: "{title}"\nstatus: active\n---\n"""\n')
    else:
        text = json.dumps({"uid": uid, "type": "action", "title": title}) + "\n"
    path.write_text(text, encoding="utf-8")
    return path


class TheAdapterResolverFindsWhatOnlyFinds(unittest.TestCase):
    """Round 6 (finding 5): the adapter's resolver against its oracle, the REAL `tropo-rebuild-index.py --only`,
    for a record in every home under every naming: first as a NEW record (no index row yet), then after a full
    rebuild (where `--only` also finds a file through its index row). The full table is printed to stderr so
    the homes only one side knows are on the record.

    Round 9 (Argus A212's AC10 ruling) RETARGETED it. The byte prefilter's own resolver (`_touched_source`) is
    gone: both paths now read a touched record through ONE reader, `_record_facts` (the governed resolver,
    then the plan-home files that carry the uid). The claim kept is the one a page depends on: wherever
    `--only` resolves a uid in a home whose records a page can read relations from (the governed homes by
    the uid's own name, and every naming in the plan homes), the adapter reads that file. Elsewhere (tools,
    actions, capsules, memory, and a slug-only name outside the plan homes, which only the index can resolve)
    no page reader follows the record by its file: only a plan naming it can tie it to a page, which needs
    no file. Those rows are printed, never asserted."""

    def test_wherever_only_resolves_a_uid_the_adapter_finds_the_same_file(self):
        from lib.governed_path import GOVERNED_HOMES
        tmp = Path(tempfile.mkdtemp(prefix="release-board-r6-drift-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        s = ReleaseStudio(tmp)
        s.build_index()
        cases = _drift_cases()
        planted = {uid: _plant_drift(s.root, home, variant, uid) for home, variant, uid in cases}
        table, drift = [], []
        for phase in ("new", "indexed"):
            if phase == "indexed":
                s.build_index()
            for home, variant, uid in cases:
                done = _only(s.root, uid, adapter_on=False)
                said = done.stdout + done.stderr
                resolved = done.returncode == 0 or not ("no governed file" in said or "multiple friendly-path" in said)
                reader = getattr(adapter, "_record_facts", None)
                self.assertTrue(callable(reader), "the adapter has no single record reader (_record_facts)")
                fact = reader(s.root, [uid])[uid]
                read = {Path(p).resolve() for p in ([fact["path"]] if fact["path"] else [])}
                read |= {Path(p).resolve() for p in (adapter._plan_home_carriers(s.root, uid) if not fact["path"] else [])}
                found = planted[uid].resolve() in read
                followed = home in adapter._PLAN_HOMES or (home in GOVERNED_HOMES and variant.split(".")[0] != "friendly")
                line = (f"{phase:8s} {home:46s} {variant:12s} --only exit {done.returncode} "
                        f"{'resolves' if resolved else 'does not resolve'}; the adapter "
                        f"{'reads it' if found else 'does NOT read it'}"
                        f"{'' if followed else ' (no page reads relations from this file: not asserted)'}")
                table.append(line)
                if resolved and followed and not found:
                    drift.append(line)
        print("\nDRIFT TABLE\n" + "\n".join(table), file=sys.stderr)
        self.assertEqual(drift, [], "--only resolves a uid the adapter's resolver does not find:\n" + "\n".join(drift))


_R6 = f"{MODULE}.DoubtReachesOnlyThePagesItCanAffect"
_R6_DRIFT = f"{MODULE}.TheAdapterResolverFindsWhatOnlyFinds"

CONTROLS.update({
    # ---- round 6, 1(a): a uid no file carries is decided by the plans alone ----
    # Round 9 (Argus A212's AC10 ruling) removed the byte prefilter the next two anchored on; each is
    # re-anchored to the one record reader and the relation rule that now carry the same claim.
    "missing-uid-is-doubt": dict(
        # Now: a uid no file carries has no plan-home carrier and no tokens; the mutant makes that doubt.
        file="lib/release_board_refresh.py",
        old="            tokens, every = _unread_relations(root, uid, path)\n",
        new=("            tokens, every = _unread_relations(root, uid, path)\n"
             "            every = every or (path is None and not tokens)\n"),
        tests=[f"{_R5}.test_a_uid_found_nowhere_and_named_by_no_plan_takes_the_cheap_path"],
        phrases=["a uid found nowhere and named by no plan ran the full computation"]),
    "missing-uid-ignores-the-plans": dict(
        # Now: the rule's member case holds for a uid no file carries; the mutant skips it for such a uid.
        file="lib/release_board_refresh.py",
        old="        for plan_uid, named in members.items():\n",
        new="        for plan_uid, named in (members.items() if (records.get(uid) or {}).get(\"path\") else ()):\n",
        tests=[f"{_R6}.test_a_deleted_member_reaches_its_plan_even_when_no_page_lists_it"],
        phrases=["a deleted member no page lists did not reach the plan naming it"]),
    # ---- round 6, 1(b) and finding 4: relations that cannot be read are not every page ----
    "unread-relations-reach-every-page": dict(
        file="lib/release_board_refresh.py",
        old="            tokens, every = _unread_relations(root, uid, path)\n",
        new="            tokens, every = set(), True\n",
        tests=[f"{_R6}.test_a_typo_on_a_failed_index_marks_no_page",
               f"{_R6}.test_an_only_of_a_typo_exits_1_and_writes_nothing_under_boards_releases",
               f"{_R6}.test_a_deleted_member_refreshes_only_the_plan_that_names_it",
               f"{_R6}.test_an_only_of_a_tool_a_plan_names_renders_that_plan_only"],
        phrases=["a typo on a failed index selected a page", "an --only of a typo wrote under boards/releases",
                 "a deleted member did not reach exactly the plan that names it",
                 "an --only of a tool one plan names rendered other plans"]),
    "unread-relations-ignore-their-own-bytes": dict(
        file="lib/release_board_refresh.py",
        old="        tokens |= {token.decode() for token in _UID_TOKEN.findall(data)}\n",
        new="        pass\n",
        tests=[f"{_R6}.test_a_decision_the_resolver_cannot_name_reaches_only_its_plan",
               f"{_R6}.test_a_list_named_by_its_uid_without_a_uid_line_is_doubt_that_reaches_only_its_plan"],
        phrases=["a decision the resolver cannot name did not reach its plan",
                 "a list named by its uid alone did not reach exactly its plan"]),
    "unreadable-plan-reaches-every-page": dict(
        file="lib/release_board_refresh.py",
        old="            continue                    # its page shows no member; a touch of the plan itself is matched below\n",
        new="            uncertain = True\n            continue\n",
        tests=[f"{_R6}.test_an_unreadable_plan_elsewhere_does_not_widen_an_index_failure",
               f"{_R6}.test_an_unreadable_plan_elsewhere_does_not_widen_a_refresh"],
        phrases=["an unreadable plan elsewhere widened an index failure",
                 "an unreadable plan elsewhere made a touch render every page"]),
    # ---- round 6, finding 5: the resolver against the real --only ----
    "resolver-skips-slug-named-plan-home-files": dict(
        # Round 9 re-anchored: a plan-home file that declares the uid under another name is now FOUND through
        # the index rows that carry the uid and among the files the index does not know; the mutant finds none.
        file="lib/release_board_refresh.py",
        old=('    candidates = [os.path.join(str(root), rel) for rel in index.uid_paths.get(uid, ())\n'
             '                  if "/".join(rel.split("/")[:2]) in _PLAN_HOMES]\n'
             '    candidates += index.unknown(root)\n'),
        new="    candidates = []\n",
        tests=[f"{_R6_DRIFT}.test_wherever_only_resolves_a_uid_the_adapter_finds_the_same_file",
               f"{_R6}.test_a_decision_the_resolver_cannot_name_reaches_only_its_plan"],
        phrases=["--only resolves a uid the adapter's resolver does not find",
                 "a decision the resolver cannot name did not reach its plan"]),
    "file-named-by-the-uid-is-not-doubt": dict(
        # Round 9 re-anchored: a plan-home file NAMED by the uid is its carrier whether or not it declares it
        # (a reader takes a list's uid from its name); the mutant drops such a file.
        file="lib/release_board_refresh.py",
        old="                out.append(os.path.join(folder, name))\n",
        new="                pass\n",
        tests=[f"{_R6}.test_a_list_named_by_its_uid_without_a_uid_line_is_doubt_that_reaches_only_its_plan"],
        phrases=["a file named by the uid that does not declare it was not doubt"]),
    # ---- Talos's round-5 mutants that survived, as he wrote them ----
    "MA9-two-plan-home-files-resolve-to-the-first": dict(
        # Round 9 re-anchored: two carriers are no longer doubt (the ruling); every carrier's bytes are read.
        # The mutant, as MA9's, takes the first only. Its target is the inverted pin's second half.
        file="lib/release_board_refresh.py",
        old="    for carrier in carriers:\n",
        new="    for carrier in carriers[:1]:\n",
        tests=[f"{_R6}.test_a_uid_carried_by_two_files_reaches_what_either_file_names"],
        phrases=["the second file carrying a uid was not read for its relations"]),
    "MA10-no-index-is-not-doubt": dict(
        file="lib/release_board_refresh.py",
        # Round 9 re-anchored: the guard is kept word for word; only the line after it changed.
        old="    if not database.is_file():\n        return False\n    inputs = _cheap_inputs(root, touched)",
        new="    inputs = _cheap_inputs(root, touched)",
        tests=[f"{_R6}.test_no_index_database_means_the_full_computation_runs"],
        phrases=["with no index database the cheap path still answered"]),
})


# =========================================================================== #
# ROUND 7 (builder A, Talos T110): Talos's three surviving round-6 mutants     #
# (MR2, MR3, MR5) pinned, and the two pages the full computation itself did    #
# not reach (task f0154fd941e2): a plan sharing its version with a new plan,   #
# and every versioned page when the first roadmap is born.                     #
# =========================================================================== #
TOOL_X, SKILL_X, ROADMAP_BROKEN = "7001a001", "5c1a0001", "0ad00002"
P7_ONE, P7_OTHER, P7_NONE, P7_ROADMAP = "9a0c0001", "9a0c0003", "9a0c0004", "0ad0c001"


class TheNarrowingsHold(unittest.TestCase):
    """Round 7 pins on the two-plan fixture: what round 6 narrowed stays narrow."""

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-r7-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _byte_studio(self._tmp)
        first = adapter.refresh_plans(self.s.root, gesture="fixture")
        _planted(first.written == [PLAN, PLAN2], f"the first refresh wrote {first.written}")

    def files_of(self, plan_uid) -> dict:
        return {name: value for name, value in _release_files(self.s.root).items()
                if name.startswith(f"{plan_uid}.")}

    def name_from_plan_two(self, uid) -> None:
        self.s.write(PLAN2, type="release-plan", title="Plan two", status="design", state="active",
                     release_version="1.107.0", dev_spec_uids=[M3, uid], modified="2026-10-03")
        result = adapter.refresh_plans(self.s.root, [PLAN2], gesture="fixture")
        _planted(result.plans[PLAN2].state == "current", f"plan two is {result.plans[PLAN2].state}")

    # -- MR2 and MR5: a record outside the plan folders is never read for relations ------------
    def test_a_tool_whose_own_bytes_name_a_plan_reaches_only_the_plans_naming_it(self):
        (self.s.root / "vault" / "tools" / "tropo-r7-fixture-tool.py").write_text(
            f'#!/usr/bin/env python3\n"""\n---\nuid: {TOOL_X}\nname: tropo-r7-fixture-tool\ntype: tool\n'
            f'title: "A tool whose own bytes name a plan and a member"\nstatus: active\n---\n'
            f'Reads {PLAN} and its member {M1}.\n"""\n', encoding="utf-8")
        self.name_from_plan_two(TOOL_X)
        first = self.files_of(PLAN)
        with _Watched() as watched:
            result = adapter.refresh_after_write(self.s.root, [TOOL_X], gesture="r7")
        self.assertIsNone(result.error)
        self.assertEqual(watched.full, 1, "a touched tool a plan names made no single full computation")
        self.assertEqual(watched.rendered, [PLAN2], "a tool reached a plan through its own bytes")
        self.assertEqual(self.files_of(PLAN), first)

    def test_a_skill_whose_relations_cannot_be_read_reaches_only_the_plans_naming_it(self):
        # The governed resolver finds a skill (vault/skills is a governed home) and its front matter does not
        # parse, so this is the record that reaches `_unread_relations` with a path outside the plan homes.
        # A tool never does: the governed resolver does not search vault/tools.
        (self.s.root / "vault" / "skills" / f"tropo-r7-skill-{SKILL_X}.md").write_text(
            f"---\nuid: '{SKILL_X}'\ntype: skill\nname: tropo-r7-skill\ntitle: A skill whose YAML does not parse\n"
            f"member_of: [unclosed\n---\n\nMentions {PLAN} and its member {M1} in its own bytes.\n",
            encoding="utf-8")
        _planted(adapter.R.resolve_record(SKILL_X, self.s.root) is not None, "the governed resolver misses the skill")
        self.name_from_plan_two(SKILL_X)
        first = self.files_of(PLAN)
        with _Watched() as watched:
            result = adapter.refresh_after_write(self.s.root, [SKILL_X], gesture="r7")
        self.assertIsNone(result.error)
        self.assertEqual(watched.full, 1, "a touched skill a plan names made no single full computation")
        self.assertEqual(watched.rendered, [PLAN2],
                         "a record outside the plan folders reached a plan through its own bytes")
        self.assertEqual(self.files_of(PLAN), first)

    # -- MR3: an unreadable roadmap elsewhere places nothing on any page -----------------------
    def plant_unreadable_roadmap(self) -> None:
        self.s.path(ROADMAP_BROKEN).write_text(
            f"---\nuid: '{ROADMAP_BROKEN}'\ntype: roadmap\ntitle: A second roadmap nobody can read\nstate: active\n"
            "rows: [unclosed\n---\n\nBroken.\n", encoding="utf-8")
        selection = adapter.R.select_active_roadmap(self.s.root)
        _planted(selection.unreadable and selection.roadmap is not None and selection.roadmap.uid == ROADMAP,
                 "the fixture has no unreadable roadmap beside its readable one")

    def test_an_unreadable_roadmap_elsewhere_widens_nothing(self):
        self.plant_unreadable_roadmap()
        before = _release_files(self.s.root)
        done = _only(self.s.root, TYPO)
        self.assertEqual(done.returncode, 1, done.stderr[-300:])
        self.assertEqual(_release_files(self.s.root), before,
                         "with an unreadable roadmap elsewhere, an --only of a typo changed a page")
        with _Watched() as watched:
            code, output = _only_in_process(self.s.root, TOOL_UID)
        self.assertEqual(code, 0, output[-400:])
        self.assertEqual((watched.full, watched.rendered), (0, []),
                         "with an unreadable roadmap elsewhere, an unaffected tool left the cheap path")
        self.assertEqual(_release_files(self.s.root), before,
                         "with an unreadable roadmap elsewhere, an unaffected tool changed a page")

    def test_a_touch_of_the_unreadable_roadmap_itself_reaches_every_page(self):
        self.plant_unreadable_roadmap()
        with _Watched() as watched:
            result = adapter.refresh_after_write(self.s.root, [ROADMAP_BROKEN], gesture="r7")
        self.assertIsNone(result.error)
        self.assertEqual(watched.rendered, [PLAN, PLAN2], "a touch of an unreadable roadmap did not reach every page")


class ThePagesAPlanOrTheRoadmapChangesAreReached(unittest.TestCase):
    """Round 7 (task f0154fd941e2), through the REAL callers in a scratch Studio: a second plan on a version
    turns the first plan's page `shared` (the mint, then the documented refresh of the version it is put on);
    the first roadmap's birth (`tropo-roadmap.py add`, rendering) reaches every page whose plan has a version.
    A plan on another version (a) and a plan with no version (b) are the witnesses."""

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-r7-callers-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _CallerStudio(self._tmp / "callers")
        for uid, title, version in ((P7_ONE, "The first plan on 1.200.0", "1.200.0"),
                                    (P7_OTHER, "A plan on another version", "1.300.0"),
                                    (P7_NONE, "A plan with no version", None)):
            fields = dict(type="release-plan", title=title, status="design", state="active", dev_spec_uids=[],
                          modified="2026-10-03")
            if version:
                fields["release_version"] = version
            self.s.write(uid, **fields)

    def render(self, *, roadmap: bool) -> None:
        if roadmap:     # a version is `shared` only on a roadmap (`planned_population` stops at "no roadmap")
            self.s.path(P7_ROADMAP).write_text(
                f"---\nuid: '{P7_ROADMAP}'\ntype: roadmap\ntitle: The callers' roadmap\nstatus: active\nstate: active\n"
                "modified: '2026-10-03'\nreleases:\n  - version: '1.200.0'\n  - version: '1.300.0'\nrows: []\n---\n\n"
                "The callers' roadmap.\n", encoding="utf-8")
        done = self.s.run("tropo-rebuild-index.py", "--vault-path", str(self.s.root), "--apply", "--skip-rehydrate")
        self.s.need(done, "the index build over the plans")             # an unindexed plan is withheld
        done = self.s.run("tropo-render-roadmap.py", "--refresh-releases")
        self.s.need(done, "the first render of every release page")

    def page(self, plan_uid) -> str:
        return self.s.pages().get(plan_uid, ("", ""))[0]

    def test_a_second_plan_on_a_version_turns_the_first_plans_page_shared(self):
        self.render(roadmap=True)
        _planted(NO_WORK_PLACED in self.page(P7_ONE) and "declared by" not in self.page(P7_ONE),
                 "the first plan's page is not a plain page on a roadmap")
        other = self.s.pages().get(P7_OTHER)
        done = self.s.run("tropo-mint-id.py", "--type", "release-plan", "--author", "stranger",
                          "--title", "A second plan on 1.200.0")
        self.s.need(done, "the mint of the second plan")
        second = done.stdout.strip().splitlines()[-1]
        path = self.s.path(second)
        path.write_text(re.sub(r"^release_version:.*$", 'release_version: "1.200.0"',
                               path.read_text(encoding="utf-8"), count=1, flags=re.M), encoding="utf-8")
        done = self.s.run("tropo-rebuild-index.py", "--only", second)
        self.s.need(done, "the documented refresh of the second plan")
        self.assertIn("declared by 2 plans", self.page(P7_ONE),
                      "a second plan on its version left the first plan's page unshared")
        self.assertIn("declared by 2 plans", self.page(second))
        self.assertEqual(self.s.pages().get(P7_OTHER), other, "a plan on another version changed")

    def test_the_first_roadmap_reaches_every_page_whose_plan_has_a_version(self):
        self.render(roadmap=False)
        for uid in (P7_ONE, P7_OTHER):
            _planted("no roadmap: " + NO_WORK_PLACED in self.page(uid), f"{uid}'s page does not say there is no roadmap")
        _planted("declares no release_version" in self.page(P7_NONE), "the versionless plan's page is not planted")
        versionless = self.s.pages().get(P7_NONE)
        done = self.s.run("tropo-roadmap.py", "add", "The first placed task", "--release", "1.200.0",
                          "--as", B_PRINCIPAL)
        self.s.need(done, "the first roadmap's birth (tropo-roadmap.py add, rendering)")
        _planted("Created" in done.stdout, f"the add created no task:\n{done.stdout[-400:]}")
        self.assertNotIn("no roadmap:", self.page(P7_ONE))
        self.assertNotIn("no roadmap:", self.page(P7_OTHER),
                         "the first roadmap's birth left a versioned page saying there is no roadmap")
        self.assertIn(NO_WORK_PLACED, _b_section(self.page(P7_OTHER), "Planned work"))
        self.assertEqual(self.s.pages().get(P7_NONE), versionless, "a plan with no version changed")


_R7 = f"{MODULE}.TheNarrowingsHold"
_R7_CALLERS = f"{MODULE}.ThePagesAPlanOrTheRoadmapChangesAreReached"

CONTROLS.update({
    # ---- Talos's round-6 mutants that survived, as he wrote them ----
    "MR2-a-skill-is-read-for-relations-like-a-plan-home-record": dict(
        file="lib/release_board_refresh.py",
        old="carriers = [str(path)] if _in_plan_home(root, path) else []",
        new="carriers = [str(path)]",
        tests=[f"{_R7}.test_a_skill_whose_relations_cannot_be_read_reaches_only_the_plans_naming_it"],
        phrases=["a record outside the plan folders reached a plan through its own bytes"]),
    "MR5-every-record-counts-as-in-a-plan-home": dict(
        file="lib/release_board_refresh.py",
        old='    return "/".join(relative[:2]) in _PLAN_HOMES',
        new="    return True",
        tests=[f"{_R7}.test_a_skill_whose_relations_cannot_be_read_reaches_only_the_plans_naming_it"],
        phrases=["a record outside the plan folders reached a plan through its own bytes"]),
    "MR3-an-unreadable-roadmap-reaches-every-page-again": dict(
        file="lib/release_board_refresh.py",
        old="    if roadmap is None:\n",
        new="    if roadmap is None or roadmap.unreadable:\n",
        tests=[f"{_R7}.test_an_unreadable_roadmap_elsewhere_widens_nothing"],
        phrases=["with an unreadable roadmap elsewhere, an --only of a typo changed a page"]),
    # ---- round 7, task f0154fd941e2: each omission restored ----
    "a-plan-reaches-only-itself": dict(
        file="lib/release_board_refresh.py",
        old='            releases.add(version_of.get(uid, ""))          # round 7 (a): every plan declaring its version\n',
        new="            pass\n",
        tests=[f"{_R7_CALLERS}.test_a_second_plan_on_a_version_turns_the_first_plans_page_shared"],
        phrases=["a second plan on its version left the first plan's page unshared"]),
    "the-roadmap-reaches-only-the-pages-that-list-it": dict(
        file="lib/release_board_refresh.py",
        old="        if active_roadmap is not None and uid == active_roadmap:\n",
        new="        if False:\n",
        tests=[f"{_R7_CALLERS}.test_the_first_roadmap_reaches_every_page_whose_plan_has_a_version"],
        phrases=["the first roadmap's birth left a versioned page saying there is no roadmap"]),
})


# =========================================================================== #
# BUILDER B, ROUND 3 (Talos T110): pins for the call-site mutants that        #
# survived the walk. The walk's pages all list the roadmap (a contributor of  #
# every page whose plan has a version), so a roadmap gesture recomputed every  #
# page whatever the caller carried. These fixtures make ONE mechanism the only #
# path to the page that must change, keep a second plan whose bytes must not  #
# change, and inject REAL index-refresh failures. Every test goes through the  #
# callers and reads pages, sidecars, exit codes and output; none calls the     #
# adapter's functions.                                                         #
# =========================================================================== #
B3_P, B3_P2, B3_P1, B3_Q, B3_M = "9a0e0001", "9a0e0002", "9a0e0003", "9a0e0004", "3e3e0001"
B3_D = "3e3e0002"                                     # M depends on D: shown on P1, never protected
B3_PX, B3_PC, B3_PL, B3_QF = "9a0f0001", "9a0f0002", "9a0f0003", "9a0f0004"
B3_TOOL_UID = "f015c2b90e47"                          # tropo-render-roadmap.py's own uid (a tool record)


def _b3_state(snap, step, plan):
    side = snap.get(step, {}).get(plan, ("", ""))[1]
    return (json.loads(side) if side else {}).get("state")


def _b3_planned(snap, step, plan):
    return _b_section(snap.get(step, {}).get(plan, ("", ""))[0], "Planned work")


def _b3_created(done, step):
    match = re.search(r"Created (\S+) and placed", done.stdout)
    _planted(match, f"{step}: no record was created:\n{done.stdout[-600:]}\n{done.stderr[-600:]}")
    return match.group(1)


class RoadmapGesturesReachPagesThatDoNotListTheRoadmap(unittest.TestCase):
    """Talos's SB2, SB4, SB5, SB6 and the SB3 double. P (2.0.0) and P2 (5.0.0) were rendered
    BEFORE the roadmap existed and their placements were made under --no-render, so their
    pages list neither the roadmap nor the placed records: only the release a gesture
    carries can reach them. P1 has no version (it never lists the roadmap) and declares the
    record M as a member; M depends on D, so P1 shows D. D is cited by no plan, so a placement
    labels it and a removal clears the label (M itself is protected: a plan cites it, and the
    roadmap never touches its bytes). Only D in `touched` reaches P1. Q (8.0.0) lists the
    roadmap and its bytes never change."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-r3-roadmap-")).resolve()
        try:
            cls._walk()
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def _walk(cls):
        s = cls.s = _CallerStudio(cls._tmp / "studio")
        snap, runs = cls.snap, cls.runs = {}, {}

        def gesture(step, tool, *args):
            done = s.run(tool, *args)
            runs[step] = done
            s.need(done, f"round-3 roadmap step {step}")
            return done

        s.write(B3_D, type="task", title="A dependency placed elsewhere", status="active", state="active",
                modified="2026-09-02")
        gesture("index-dependency", "tropo-rebuild-index.py", "--only", B3_D)
        s.write(B3_M, type="task", title="A member with a dependency", status="active", state="active",
                depends_on=[B3_D], modified="2026-09-02")
        gesture("index-member", "tropo-rebuild-index.py", "--only", B3_M)
        for uid, version, title in ((B3_P, "2.0.0", "The moved-from release"), (B3_P2, "5.0.0", "The removed-from release")):
            s.write(uid, type="release-plan", title=title, status="design", state="active", release_version=version,
                    dev_spec_uids=[], modified="2026-09-02")
        s.write(B3_P1, type="release-plan", title="A plan with no version", status="design", state="active",
                dev_spec_uids=[B3_M], modified="2026-09-02")
        for uid in (B3_P, B3_P2, B3_P1):
            gesture(f"page-{uid}", "tropo-rebuild-index.py", "--only", uid)
        snap["pre"] = s.pages()
        cls.r = _b3_created(gesture("add-r", "tropo-roadmap.py", "add", "Task R", "--release", "2.0.0",
                                    "--as", B_PRINCIPAL, "--no-render"), "add-r")
        snap["no-render-1"] = s.pages()
        cls.board_after_no_render = (s.root / "boards" / "roadmap.html").exists()
        s.write(B3_Q, type="release-plan", title="The second plan", status="design", state="active",
                release_version="8.0.0", dev_spec_uids=[], modified="2026-09-02")
        gesture("page-q", "tropo-rebuild-index.py", "--only", B3_Q)
        snap["q"] = s.pages()
        cls.s_task = _b3_created(gesture("add-s", "tropo-roadmap.py", "add", "Task S", "--release", "2.0.0",
                                         "--as", B_PRINCIPAL, "--no-render"), "add-s")
        cls.t = _b3_created(gesture("add-t", "tropo-roadmap.py", "add", "Task T", "--release", "5.0.0",
                                    "--as", B_PRINCIPAL, "--no-render"), "add-t")
        cls.u = _b3_created(gesture("add-u", "tropo-roadmap.py", "add", "Task U", "--release", "5.0.0",
                                    "--as", B_PRINCIPAL, "--no-render"), "add-u")
        snap["no-render-2"] = s.pages()
        gesture("move", "tropo-roadmap.py", "move", cls.r, "--to", "4.0.0", "--as", B_PRINCIPAL)
        snap["move"] = s.pages()
        gesture("remove", "tropo-roadmap.py", "remove", cls.t, "--as", B_PRINCIPAL)
        snap["remove"] = s.pages()
        gesture("place-member", "tropo-roadmap.py", "add", B3_D, "--release", "6.0.0", "--as", B_PRINCIPAL)
        snap["place-member"] = s.pages()
        cls.dependency_placed = s.path(B3_D).read_text(encoding="utf-8")
        gesture("remove-member", "tropo-roadmap.py", "remove", B3_D, "--as", B_PRINCIPAL)
        snap["remove-member"] = s.pages()
        cls.member_source = s.path(B3_D).read_text(encoding="utf-8")
        gesture("horizon-add", "tropo-roadmap.py", "horizon", "--add", "7.0.0", "--as", B_PRINCIPAL)
        snap["horizon-add"] = s.pages()
        roadmap = next((p for p in (s.root / "vault" / "files").glob("*.md")
                        if "type: roadmap" in p.read_text(encoding="utf-8")[:600]), None)
        cls.roadmap_text_after_add = roadmap.read_text(encoding="utf-8") if roadmap else ""
        gesture("horizon-drop", "tropo-roadmap.py", "horizon", "--drop", "7.0.0", "--as", B_PRINCIPAL)
        snap["horizon-drop"] = s.pages()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def roadmap_uid(self):
        found = [p for p in (self.s.root / "vault" / "files").glob("*.md")
                 if "type: roadmap" in p.read_text(encoding="utf-8")[:600]]
        _planted(len(found) == 1, f"{len(found)} roadmap records")
        return re.search(r"^uid: '?([0-9a-f]+)'?", found[0].read_text(encoding="utf-8"), re.M).group(1)

    def lists(self, step, plan, uid):
        side = self.snap[step].get(plan, ("", ""))[1]
        return uid in ((json.loads(side) if side else {}).get("contributors") or [])

    def test_a_no_render_gesture_writes_no_release_page(self):
        """SB4: --no-render skips the release pages as it skips the whole-roadmap board."""
        _planted(self.snap["pre"].get(B3_P), "no page for P before the roadmap")
        self.assertEqual(self.snap["no-render-1"], self.snap["pre"],
                         "a --no-render gesture refreshed a release page")
        self.assertEqual(self.snap["no-render-2"], self.snap["q"],
                         "a --no-render gesture refreshed a release page")
        self.assertFalse(self.board_after_no_render, "a --no-render gesture rendered the whole-roadmap board")

    def test_a_move_reaches_the_page_it_left_through_the_carried_release(self):
        """SB1, and the SB3 double: P lists neither the roadmap nor R, so only the release R
        left, carried from before the commit, can reach P; P must then show S."""
        roadmap = self.roadmap_uid()
        _planted(not self.lists("no-render-2", B3_P, roadmap) and not self.lists("no-render-2", B3_P, self.r),
                 "P lists the roadmap or R before the move: the fixture does not isolate the carried release")
        _planted("no roadmap" in self.snap["no-render-2"][B3_P][0], "P's page predates the roadmap")
        planned = _b3_planned(self.snap, "move", B3_P)
        self.assertIn(f"<code>{self.s_task}</code>", planned, "the page a record LEFT was not refreshed")
        self.assertNotIn(f"<code>{self.r}</code>", planned, "the page a record LEFT still shows it")

    def test_a_removal_reaches_the_page_it_left_through_the_carried_release(self):
        """SB2: P2 lists neither the roadmap nor T; only T's former release reaches P2."""
        roadmap = self.roadmap_uid()
        _planted(not self.lists("move", B3_P2, roadmap) and not self.lists("move", B3_P2, self.t),
                 "P2 lists the roadmap or T before the removal: the fixture does not isolate the carried release")
        self.assertEqual(self.snap["move"].get(B3_P2), self.snap["q"].get(B3_P2),
                         "a gesture on another release refreshed P2")
        planned = _b3_planned(self.snap, "remove", B3_P2)
        self.assertIn(f"<code>{self.u}</code>", planned, "the page a removal LEFT was not refreshed")
        self.assertNotIn(f"<code>{self.t}</code>", planned, "the page a removal LEFT still shows the record")

    def test_a_removal_reaches_a_member_page_through_the_record(self):
        """SB6: P1 has no version, so it never lists the roadmap and no carried release names
        it; it lists D (its member's dependency), whose label the removal clears. Only D in
        `touched` reaches P1."""
        roadmap = self.roadmap_uid()
        _planted(not self.lists("place-member", B3_P1, roadmap), "P1 lists the roadmap")
        _planted(self.lists("place-member", B3_P1, B3_D), "P1 does not list its member's dependency D")
        _planted("target_release" in self.dependency_placed, "the placement did not label D")
        _planted("target_release" not in self.member_source, "the removal did not clear D's label")
        before = json.loads(self.snap["place-member"][B3_P1][1])
        after = json.loads(self.snap["remove-member"][B3_P1][1])
        self.assertNotEqual(after.get("fingerprint"), before.get("fingerprint"),
                            "a removal left a member's page on the record's old source")

    def test_a_horizon_change_moves_no_page(self):
        """SB5: no page reads the horizon (a page binds the roadmap by its own version's rows),
        so an added and a dropped release change no page."""
        _planted("7.0.0" in self.roadmap_text_after_add, "the horizon add did not reach the roadmap")
        self.assertEqual(self.snap["horizon-add"], self.snap["remove-member"], "a horizon change moved a page")
        self.assertEqual(self.snap["horizon-drop"], self.snap["remove-member"], "a horizon change moved a page")

    def test_the_second_plan_never_changes(self):
        _planted(self.snap["q"].get(B3_Q), "no page for Q")
        for step in ("no-render-2", "move", "remove", "place-member", "remove-member", "horizon-add", "horizon-drop"):
            with self.subTest(step=step):
                self.assertEqual(self.snap[step].get(B3_Q), self.snap["q"][B3_Q], "a gesture changed Q's page")


class AFailedIndexRefreshLeavesNoCurrentPage(unittest.TestCase):
    """Talos's SB9, SB13 and the SB7, SB11, SB14 doubles. Each caller's own index refresh is
    made to fail for real: the Studio's `vault/` folder is read-only for the gesture, so the
    index image cannot be replaced (`--only` and the projection refresh refuse), while
    records, rows, events, runs and pages (all in sub-folders or outside `vault/`) are still
    written. Each target page is current before its gesture and must not read current after
    it. QF lists the roadmap and its bytes never change."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-r3-failure-")).resolve()
        try:
            cls._walk()
        except BaseException:
            cls._cleanup()
            raise

    @classmethod
    def _cleanup(cls):
        vault = cls._tmp / "studio" / "vault"
        if vault.is_dir():
            os.chmod(vault, 0o755)
        root = cls._tmp / "studio"
        if (root / ".git").exists():
            subprocess.run(["git", "-C", str(root), "worktree", "prune"], capture_output=True, env=_clean_env())
        shutil.rmtree(cls._tmp, ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        cls._cleanup()

    @classmethod
    def _walk(cls):
        s = cls.s = _CallerStudio(cls._tmp / "studio", walk=True)
        snap, runs = cls.snap, cls.runs = {}, {}

        def gesture(step, tool, *args, check=True):
            done = s.run(tool, *args)
            runs[step] = done
            if check:
                s.need(done, f"round-3 failure step {step}")
            return done

        for uid, version, title in ((B3_PX, "4.0.0", "The release a list row leaves"),
                                    (B3_PC, "4.5.0", "The release a close changes"),
                                    (B3_PL, "2.0.0", "The release a spec lock appends to")):
            s.write(uid, type="release-plan", title=title, status="design", state="active", release_version=version,
                    dev_spec_uids=[], modified="2026-09-02")
        s.git_and_streams()
        for uid in (B3_PX, B3_PC, B3_PL, B_PLAN_OTHER, B_PLAN_L):
            gesture(f"page-{uid}", "tropo-rebuild-index.py", "--only", uid)
        cls.x = _b3_created(gesture("add-x", "tropo-roadmap.py", "add", "Task X", "--release", "4.0.0",
                                    "--as", B_PRINCIPAL), "add-x")
        cls.y = _b3_created(gesture("add-y", "tropo-roadmap.py", "add", "Task Y", "--release", "4.5.0",
                                    "--as", B_PRINCIPAL), "add-y")
        s.write(B3_QF, type="release-plan", title="The second plan", status="design", state="active",
                release_version="8.0.0", dev_spec_uids=[], modified="2026-09-02")
        gesture("page-qf", "tropo-rebuild-index.py", "--only", B3_QF)
        gesture("row", "tropo-list.py", "add", B_LIST, "--record", cls.x, "--text", "Next on X", "--as", "alice")
        snap["ready"] = s.pages()
        vault = s.root / "vault"
        os.chmod(vault, 0o555)
        try:
            gesture("list", "tropo-list.py", "set", B_LIST, "r1", "--field", f"item_record={B_SPEC_V}",
                    "--as", "alice", check=False)
            snap["list"] = s.pages()
            gesture("close", "tropo-close-task.py", cls.y, "--resolution", "done", "--as", "alice", check=False)
            snap["close"] = s.pages()
            gesture("lock-spec", "tropo-lock-dev-spec.py", "--dev-spec-uid", B_SPEC_L, "--locked-by", "alice",
                    check=False)
            snap["lock-spec"] = s.pages()
            gesture("lock-plan", "tropo-lock-release-plan.py", "--release-plan-uid", B_PLAN_L, "--locked-by",
                    "talos", check=False)
            snap["lock-plan"] = s.pages()
        finally:
            os.chmod(vault, 0o755)

    def ready(self, *plans):
        for plan in plans:
            _planted(_b3_state(self.snap, "ready", plan) == "current", f"{plan} was not current before its gesture")

    def not_current(self, step, plan, why):
        self.assertIn(_b3_state(self.snap, step, plan), ("stale", "unavailable"), why)
        side = json.loads(self.snap[step][plan][1])
        self.assertEqual(side.get("repair"), work_view.release_repair(plan))

    def test_a_list_row_whose_rows_index_failed_leaves_no_current_page(self):
        """SB9: the row's records' own index rows are fine, so only the caller's word
        (index_ok=False) keeps the adapter from rendering a current page."""
        self.ready(B3_PX, B_PLAN_OTHER)
        done = self.runs["list"]
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        self.assertIn("rows index not refreshed", done.stderr)
        for plan in (B3_PX, B_PLAN_OTHER):
            with self.subTest(plan=plan):
                self.not_current("list", plan, "a page reads current over a rows index the list could not refresh")

    def test_a_close_whose_index_refresh_failed_leaves_no_current_page(self):
        """SB7 (its double): the close stands, its event is recorded, the page is not current."""
        self.ready(B3_PC)
        done = self.runs["close"]
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        self.assertIn("event: ", done.stdout)
        self.assertIn("index not refreshed", done.stderr)
        self.not_current("close", B3_PC, "a page reads current over an index the close could not refresh")

    def test_a_spec_lock_whose_projection_failed_leaves_no_current_page(self):
        """SB11 (its double): the lock stands and says the index is stale; the page is not current."""
        self.ready(B3_PL)
        done = self.runs["lock-spec"]
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        _planted(f"plan={B3_PL}" in done.stdout, f"the lock did not append to {B3_PL}: {done.stdout[-400:]}")
        self.assertIn("index-stale", done.stdout)
        self.not_current("lock-spec", B3_PL, "a page reads current over a projection the lock could not refresh")

    def test_a_plan_lock_whose_row_refresh_failed_says_so(self):
        """SB13: the plan lock names the failed row refresh and its re-run on stderr."""
        done = self.runs["lock-plan"]
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        self.assertIn(f"{B_PLAN_L} LOCKED", done.stdout)
        self.assertIn("the release plan's index row was not refreshed", done.stderr,
                      "the plan lock hid its failed index-row refresh")
        self.assertIn(f"python3 vault/tools/tropo-rebuild-index.py --only {B_PLAN_L}", done.stderr)

    def test_a_plan_lock_whose_row_refresh_failed_leaves_no_current_page(self):
        """SB14 (its double)."""
        self.ready(B_PLAN_L)
        self.not_current("lock-plan", B_PLAN_L, "a page reads current over a plan row the lock could not refresh")

    def test_the_second_plan_never_changes(self):
        _planted(self.snap["ready"].get(B3_QF), "no page for QF")
        for step in ("list", "close", "lock-spec", "lock-plan"):
            with self.subTest(step=step):
                self.assertEqual(self.snap[step].get(B3_QF), self.snap["ready"][B3_QF],
                                 "a gesture changed the second plan's page")


B3_SPY = '''"""Test fixture: a spy in place of the release-page adapter. It records each call in the
Studio's adapter-calls.jsonl, then hands it to the real adapter (renamed beside it)."""
import importlib.util
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location("lib._release_board_refresh_real", _HERE / "_release_board_refresh_real.py")
_REAL = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _REAL
_SPEC.loader.exec_module(_REAL)
_LOG = _HERE.parents[2] / "adapter-calls.jsonl"


def refresh_after_write(studio_root, touched, *, gesture, former_releases=(), index_ok=True):
    with _LOG.open("a", encoding="utf-8") as log:
        log.write(json.dumps({"gesture": gesture, "touched": [str(uid) for uid in touched or ()]}) + "\\n")
    return _REAL.refresh_after_write(studio_root, touched, gesture=gesture, former_releases=former_releases,
                                     index_ok=index_ok)


def __getattr__(name):
    return getattr(_REAL, name)
'''


class ABirthOtherThanAReleasePlanCallsNoRefresh(unittest.TestCase):
    """Talos's SB10. A birth of another type cannot change a page's bytes (no plan names a
    record that did not exist), so the guard is about cost (AC10): the call is made for a
    release plan only. Read through a spy that the scratch Studio's adapter is replaced by."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-r3-spy-")).resolve()
        try:
            s = cls.s = _CallerStudio(cls._tmp / "studio")
            lib = s.root / "vault" / "tools" / "lib"
            (lib / "release_board_refresh.py").rename(lib / "_release_board_refresh_real.py")
            (lib / "release_board_refresh.py").write_text(B3_SPY, encoding="utf-8")
            cls.log = s.root / "adapter-calls.jsonl"
            cls.task = s.run("tropo-mint-id.py", "--type", "task", "--author", "stranger", "--title", "Plain task")
            s.need(cls.task, "the task mint")
            cls.after_task = cls.calls()
            cls.plan = s.run("tropo-mint-id.py", "--type", "release-plan", "--author", "stranger", "--title", "Plan")
            s.need(cls.plan, "the release-plan mint")
            cls.after_plan = cls.calls()
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def calls(cls):
        return [json.loads(line) for line in cls.log.read_text(encoding="utf-8").splitlines()] \
            if cls.log.is_file() else []

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def test_a_release_plan_birth_calls_the_adapter_once(self):
        uid = self.plan.stdout.strip().splitlines()[-1]
        self.assertEqual(self.after_plan[len(self.after_task):], [{"gesture": "mint release-plan", "touched": [uid]}],
                         "the release plan's birth did not call the adapter exactly once")

    def test_a_task_birth_calls_no_release_page_refresh(self):
        _planted(self.after_plan, "the spy recorded nothing at all: it is not in the call path")
        self.assertEqual(self.after_task, [], "a birth of another type called the release-page adapter")


class ARefreshOfAToolWritesNoReleasePage(unittest.TestCase):
    """R2-1 (builder A's, cured in its round 5): `tropo-rebuild-index.py --only <a tool's uid>`
    in a Studio with a release plan and no page must write no release page. EXPECTED RED until
    builder A's round 5 is merged (an unresolvable touched uid selects every plan today)."""

    def test_a_tool_refresh_writes_no_release_page(self):
        tmp = Path(tempfile.mkdtemp(prefix="release-board-r3-tool-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        s = _CallerStudio(tmp)
        s.write("9a0d0f01", type="release-plan", title="A plan", status="design", state="active",
                release_version="1.0.0", dev_spec_uids=[], modified="2026-09-02")
        s.need(s.run("tropo-rebuild-index.py", "--vault-path", str(s.root), "--apply", "--skip-rehydrate"),
               "the index with the plan")
        _planted(not s.pages(), "a page existed before the tool refresh")
        done = s.run("tropo-rebuild-index.py", "--only", B3_TOOL_UID)
        self.assertEqual(done.returncode, 0, done.stderr[-600:])
        self.assertEqual(sorted(s.pages()), [], "a refresh of a tool's index row wrote release pages")


_B3_ROAD = f"{MODULE}.RoadmapGesturesReachPagesThatDoNotListTheRoadmap"
_B3_FAIL = f"{MODULE}.AFailedIndexRefreshLeavesNoCurrentPage"
_B3_SPY = f"{MODULE}.ABirthOtherThanAReleasePlanCallsNoRefresh"
#: Run inside a mutated caller: the adapter's own re-refresh of a stale touched row reports
#: success without refreshing. With the caller's index_ok forced True, this removes BOTH
#: mechanisms that keep a page off "current" over an index the caller could not refresh.
_B3_OWN_REFRESH_OFF = "_freshen = lambda root, uid: True"

CONTROLS.update({
    # ---- round 3: Talos's SB mutants, the same mutation, each with the pin that catches it ----
    "sb2-removal-carries-no-release": dict(
        file="tropo-roadmap.py",
        old="    removed_from = [old_row.release] if old_row is not None else []\n",
        new="    removed_from = []\n",
        tests=[f"{_B3_ROAD}.test_a_removal_reaches_the_page_it_left_through_the_carried_release"],
        phrases=["the page a removal LEFT was not refreshed"]),
    "sb3-sb1-double-placement-carries-neither-old-release-nor-roadmap": dict(
        file="tropo-roadmap.py",
        old=("    placed_before = [r.release for r in roadmap.rows if r.record == record] + [release_raw]\n"
             "    commit_gesture(studio_root, uids=uids, source_replacements=staged,\n"
             "                   require_absent=require_absent, verify_sources=verify_sources)\n"
             "\n"
             "    if context_requested:\n"
             "        print(\"Explicit work context applied (home/dependencies); lifecycle unchanged.\")\n"
             "    normalized, _ = R.normalize_release(release_raw)\n"
             "    if created is not None:\n"
             "        print(f\"Created {created.uid} and placed it on {normalized}.\")\n"
             "        print(f\"  {created.path}\")\n"
             "    elif is_new:\n"
             "        print(f\"Placed {record} on {normalized}.\")\n"
             "    else:\n"
             "        print(f\"Updated {record} in place on {normalized}.\")\n"
             "    after_commit(studio_root, quiet=args.no_render, touched=[record, roadmap.uid], carried=placed_before)\n"),
        new=("    placed_before = [release_raw]\n"
             "    commit_gesture(studio_root, uids=uids, source_replacements=staged,\n"
             "                   require_absent=require_absent, verify_sources=verify_sources)\n"
             "\n"
             "    if context_requested:\n"
             "        print(\"Explicit work context applied (home/dependencies); lifecycle unchanged.\")\n"
             "    normalized, _ = R.normalize_release(release_raw)\n"
             "    if created is not None:\n"
             "        print(f\"Created {created.uid} and placed it on {normalized}.\")\n"
             "        print(f\"  {created.path}\")\n"
             "    elif is_new:\n"
             "        print(f\"Placed {record} on {normalized}.\")\n"
             "    else:\n"
             "        print(f\"Updated {record} in place on {normalized}.\")\n"
             "    after_commit(studio_root, quiet=args.no_render, touched=[record], carried=placed_before)\n"),
        tests=[f"{_B3_ROAD}.test_a_move_reaches_the_page_it_left_through_the_carried_release"],
        phrases=["the page a record LEFT was not refreshed"]),
    "sb4-no-render-refreshes-release-pages": dict(
        file="tropo-roadmap.py",
        old="    if quiet:\n        return\n    release_pages_after(",
        new="    release_pages_after(",
        tests=[f"{_B3_ROAD}.test_a_no_render_gesture_writes_no_release_page"],
        phrases=["a --no-render gesture refreshed a release page"]),
    "sb6-removal-names-only-the-roadmap": dict(
        file="tropo-roadmap.py",
        old="touched=[record, roadmap.uid], carried=removed_from)",
        new="touched=[roadmap.uid], carried=removed_from)",
        tests=[f"{_B3_ROAD}.test_a_removal_reaches_a_member_page_through_the_record"],
        phrases=["a removal left a member's page on the record's old source"]),
    "sb7-double-close-index-fine-and-no-own-refresh": dict(
        file="tropo-close-task.py",
        old="    refresh_release_pages(uid, index_ok=index_ok)\n",
        new=("    import lib.release_board_refresh as _b3\n"
             f"    _b3.{_B3_OWN_REFRESH_OFF}\n"
             "    refresh_release_pages(uid, index_ok=True)\n"),
        tests=[f"{_B3_FAIL}.test_a_close_whose_index_refresh_failed_leaves_no_current_page"],
        phrases=["a page reads current over an index the close could not refresh"]),
    # A DOUBLE mutant since 54f3d5273 (T113): the list uid and the old record now both name the page a re-pointed row left, so dropping the old record
    # alone leaves test_09 green (MISSED, measured); the exact-union test pins that term by call contents. Dropping both is what this control proves.
    "sb8-double-list-old-record-dropped-and-no-rows-refresh": dict(
        file="tropo-list.py",
        old=("def _refresh_release_pages(before: dict, row: dict, *, index_ok: bool, list_uid: str | None = None) -> None:\n"
             "    \"\"\"The release pages after a row's change event (dev-spec f015075f4be2, B7).\n"
             "\n"
             "    Touched is the record the row names, OLD and NEW (a row re-pointed away from a record\n"
             "    must still refresh the page that showed it), and, when the gesture changed the row\n"
             "    (`list_uid` given), the list itself: the call the `--only` child made for the list's\n"
             "    own index row before A213 2664 made this the gesture's one call. A row naming no record\n"
             "    and no list calls nothing.\n"
             "    Advisory: it never raises into the gesture and prints nothing on stdout.\"\"\"\n"
             "    touched = [uid for uid in dict.fromkeys([str(list_uid or \"\").strip()]\n"
             "                                            + [str(r.get(\"item_record\") or \"\").strip() for r in (before, row)]) if uid]\n"),
        new=("def _refresh_rows_index(list_uid: str) -> None:\n"
             "    return None          # double: no rows-index refresh, so call site A never runs for the list\n"
             "\n"
             "\n"
             "def _refresh_release_pages(before: dict, row: dict, *, index_ok: bool, list_uid: str | None = None) -> None:\n"
             "    touched = [uid for uid in dict.fromkeys(str(r.get(\"item_record\") or \"\").strip()\n"
             "                                            for r in (row,)) if uid]\n"),
        tests=[f"{_B_AC2}.test_09_a_repointed_row_leaves_the_old_records_page"],
        phrases=["the page of the record the row LEFT still shows it"]),
    "sb9-list-ignores-rows-index-failure": dict(
        file="tropo-list.py",
        old="_refresh_release_pages(before, row, index_ok=list_uid not in _ROWS_INDEX_FAILED, list_uid=list_uid if is_change else None)",
        new="_refresh_release_pages(before, row, index_ok=True, list_uid=list_uid if is_change else None)",
        tests=[f"{_B3_FAIL}.test_a_list_row_whose_rows_index_failed_leaves_no_current_page"],
        phrases=["a page reads current over a rows index the list could not refresh"]),
    "sb10-mint-calls-for-every-type": dict(
        file="tropo-mint-id.py",
        old="        if type_name == \"release-plan\":\n            _create_release_page(root, uid)\n",
        new="        if True:\n            _create_release_page(root, uid)\n",
        tests=[f"{_B3_SPY}.test_a_task_birth_calls_no_release_page_refresh"],
        phrases=["a birth of another type called the release-page adapter"]),
    "sb11-double-lock-spec-index-fine-and-no-own-refresh": dict(
        file="tropo-lock-dev-spec.py",
        old=("    _refresh_release_pages(files_dir.parent.parent, [dev_spec_uid, plan.notes.get(\"release_plan_appended\")],\n"
             "                           index_ok=projection_ok)\n"),
        new=("    import lib.release_board_refresh as _b3\n"
             f"    _b3.{_B3_OWN_REFRESH_OFF}\n"
             "    _refresh_release_pages(files_dir.parent.parent, [dev_spec_uid, plan.notes.get(\"release_plan_appended\")],\n"
             "                           index_ok=True)\n"),
        tests=[f"{_B3_FAIL}.test_a_spec_lock_whose_projection_failed_leaves_no_current_page"],
        phrases=["a page reads current over a projection the lock could not refresh"]),
    "sb12-double-lock-spec-names-only-the-spec-and-membership-unseen": dict(
        file="tropo-lock-dev-spec.py",
        old=("    _refresh_release_pages(files_dir.parent.parent, [dev_spec_uid, plan.notes.get(\"release_plan_appended\")],\n"
             "                           index_ok=projection_ok)\n"),
        new=("    import lib.release_board_refresh as _b3\n"
             "    _b3_rel = _b3._relationships\n"
             "    _b3._relationships = lambda root, touched, former, plans, roadmap: _b3_rel(root, touched, former, [\n"
             "        dict(p, front={k: v for k, v in (p.get('front') or {}).items() if k != 'dev_spec_uids'})\n"
             "        for p in plans], roadmap)\n"
             "    _refresh_release_pages(files_dir.parent.parent, [dev_spec_uid],\n"
             "                           index_ok=projection_ok)\n"),
        tests=[f"{_B_AC2}.test_10b_a_spec_lock_reaches_the_membership_of_a_plan_that_lists_members"],
        phrases=["the spec lock did not reach the plan's page"]),
    "sb13-lock-plan-ignores-row-refresh-failure": dict(
        file="tropo-lock-release-plan.py",
        old="index_ok = module.freshen_one(release_plan_uid, studio_root) == 0",
        new="module.freshen_one(release_plan_uid, studio_root); index_ok = True",
        tests=[f"{_B3_FAIL}.test_a_plan_lock_whose_row_refresh_failed_says_so"],
        phrases=["the plan lock hid its failed index-row refresh"]),
    "sb14-double-lock-plan-index-fine-and-no-own-refresh": dict(
        file="tropo-lock-release-plan.py",
        old=("        from lib import release_board_refresh\n"
             "        release_board_refresh.refresh_after_write(studio_root, [release_plan_uid],\n"
             "                                                   gesture=\"lock-release-plan\", index_ok=index_ok)\n"),
        new=("        from lib import release_board_refresh\n"
             f"        release_board_refresh.{_B3_OWN_REFRESH_OFF}\n"
             "        release_board_refresh.refresh_after_write(studio_root, [release_plan_uid],\n"
             "                                                   gesture=\"lock-release-plan\", index_ok=True)\n"),
        tests=[f"{_B3_FAIL}.test_a_plan_lock_whose_row_refresh_failed_leaves_no_current_page"],
        phrases=["a page reads current over a plan row the lock could not refresh"]),
})


# =========================================================================== #
# BUILDER B, ROUND 4 (Talos T110): after builder A's round 7 (b), a touch of   #
# the active roadmap reaches EVERY plan with a version (`_relationships`), so  #
# no versioned page can still miss the roadmap once any roadmap gesture ran.   #
# The carried release (B1) is then covered for every versioned page: SB2 and   #
# SB1 are equivalent. Their pins are DOUBLES, each mutating my caller's line   #
# AND A's rule-(b) line together, in a fixture where nothing but those two     #
# can reach the page: pages rendered with no roadmap present, then the roadmap #
# and its tasks written raw and indexed by a full rebuild (no adapter call),   #
# then the real `remove` and `move`.                                           #
# =========================================================================== #
B4_P, B4_P2, B4_Q, B4_ROADMAP = "9a0e4001", "9a0e4002", "9a0e4003", "0ad0e401"
B4_R, B4_S, B4_T, B4_U = "7a5e4001", "7a5e4002", "7a5e4003", "7a5e4004"


class RoadmapGesturesOnARoadmapNoPageHasSeen(unittest.TestCase):
    """P (2.0.0) and P2 (5.0.0) are rendered while no roadmap exists. The roadmap (R, S on
    2.0.0; T, U on 5.0.0) and its tasks are then written raw and indexed by a full rebuild,
    which calls no adapter, so neither page lists the roadmap or a placed task. Q (8.0.0) is
    rendered after the roadmap and its bytes never change. Then the real `remove T`, then the
    real `move R --to 4.0.0`. Only the release the gesture carries (B1) and the roadmap-touch
    rule (A's round 7 (b)) can reach P2 on the removal and P on the move."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-r4-raw-roadmap-")).resolve()
        try:
            cls._walk()
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def _walk(cls):
        s = cls.s = _CallerStudio(cls._tmp / "studio")
        snap, runs = cls.snap, cls.runs = {}, {}

        def gesture(step, tool, *args):
            done = s.run(tool, *args)
            runs[step] = done
            s.need(done, f"round-4 step {step}")
            return done

        for uid, version, title in ((B4_P, "2.0.0", "The moved-from release"),
                                    (B4_P2, "5.0.0", "The removed-from release")):
            s.write(uid, type="release-plan", title=title, status="design", state="active", release_version=version,
                    dev_spec_uids=[], modified="2026-09-02")
            gesture(f"page-{uid}", "tropo-rebuild-index.py", "--only", uid)
        for uid, version, title in ((B4_R, "2.0.0", "Task R"), (B4_S, "2.0.0", "Task S"),
                                    (B4_T, "5.0.0", "Task T"), (B4_U, "5.0.0", "Task U")):
            s.write(uid, type="task", title=title, status="new", state="active", target_release=version,
                    modified="2026-09-02")
        # The roadmap template's own key order (vault/capsules/templates/roadmap.template.md), its
        # placeholders filled: written raw, by no tool.
        lines = [f"uid: '{B4_ROADMAP}'", "type: roadmap", 'title: "Raw roadmap"', f"owner: '{B_PRINCIPAL}'",
                 f"author: '{B_PRINCIPAL}'", "status: active", "state: active", "releases:"]
        lines += [f'  - version: "{version}"' for version in ("2.0.0", "4.0.0", "5.0.0", "8.0.0")]
        lines.append("rows:")
        for record, release in ((B4_R, "2.0.0"), (B4_S, "2.0.0"), (B4_T, "5.0.0"), (B4_U, "5.0.0")):
            lines += [f"  - record: '{record}'", f'    release: "{release}"', "    tier: core"]
        lines += ["created: '2026-09-02'", f"created_by: '{B_PRINCIPAL}'", "modified: '2026-09-02'",
                  f"modified_by: '{B_PRINCIPAL}'", "schema_version: 2", "capsule_version: '1.0'",
                  "governed_by: 8dd772a0"]
        s.path(B4_ROADMAP).write_text("---\n" + "\n".join(lines) + "\n---\n\n# Raw roadmap\n\n## The road\n\n"
                                      "Written raw for the round-4 fixture.\n", encoding="utf-8")
        s.write(B4_Q, type="release-plan", title="The second plan", status="design", state="active",
                release_version="8.0.0", dev_spec_uids=[], modified="2026-09-02")
        gesture("raw-index", "tropo-rebuild-index.py", "--vault-path", str(s.root), "--apply", "--skip-rehydrate")
        gesture("page-q", "tropo-rebuild-index.py", "--only", B4_Q)
        snap["pre"] = s.pages()
        gesture("remove", "tropo-roadmap.py", "remove", B4_T, "--as", B_PRINCIPAL)
        snap["remove"] = s.pages()
        gesture("move", "tropo-roadmap.py", "move", B4_R, "--to", "4.0.0", "--as", B_PRINCIPAL)
        snap["move"] = s.pages()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def isolated(self, plan, *records):
        page, side = self.snap["pre"].get(plan, ("", ""))
        listed = set((json.loads(side) if side else {}).get("contributors") or [])
        _planted(page and "no roadmap" in page, f"{plan}'s page was not rendered before the roadmap")
        _planted(not listed & {B4_ROADMAP, *records},
                 f"{plan} lists the roadmap or a placed task before the gesture: the fixture does not isolate it")

    def test_a_removal_reaches_a_page_rendered_before_the_roadmap(self):
        """SB2's double: removing T must refresh P2; only T's carried release and the roadmap
        touch can reach it."""
        self.isolated(B4_P2, B4_T, B4_U)
        planned = _b3_planned(self.snap, "remove", B4_P2)
        self.assertIn(f"<code>{B4_U}</code>", planned, "the page a removal LEFT was not refreshed")
        self.assertNotIn(f"<code>{B4_T}</code>", planned, "the page a removal LEFT still shows the record")

    def test_a_move_reaches_a_page_rendered_before_the_roadmap(self):
        """SB1's double: moving R away must refresh P; only R's carried old release and the
        roadmap touch can reach it (under the double the removal before it does not)."""
        self.isolated(B4_P, B4_R, B4_S)
        planned = _b3_planned(self.snap, "move", B4_P)
        self.assertIn(f"<code>{B4_S}</code>", planned, "the page a record LEFT was not refreshed")
        self.assertNotIn(f"<code>{B4_R}</code>", planned, "the page a record LEFT still shows it")

    def test_the_second_plan_never_changes(self):
        page, side = self.snap["pre"].get(B4_Q, ("", ""))
        _planted(B4_ROADMAP in ((json.loads(side) if side else {}).get("contributors") or []),
                 "Q does not list the roadmap")
        for step in ("remove", "move"):
            with self.subTest(step=step):
                self.assertEqual(self.snap[step].get(B4_Q), self.snap["pre"][B4_Q], "a gesture changed Q's page")


# The round-3 SB2 pin is RETIRED here, by name, at Talos's round-4 direction ("replace the pin
# with the DOUBLE"): its premise (P2 still unbound to the roadmap after the move) ended with A's
# round 7 (b), and its planting guard now fails, correctly. Its text is unchanged above; its
# single control is withdrawn, because a single mutation of an equivalent mechanism cannot be
# CAUGHT. The replacement is RoadmapGesturesOnARoadmapNoPageHasSeen and the doubles below.
def _b4_retired_sb2_pin(self):
    """SB2 (round 3), RETIRED in round 4: superseded by
    RoadmapGesturesOnARoadmapNoPageHasSeen.test_a_removal_reaches_a_page_rendered_before_the_roadmap."""
    print("\nSKIP (not a pass): the round-3 SB2 pin is retired (A's round 7 (b) reaches every versioned "
          "page); its double is RoadmapGesturesOnARoadmapNoPageHasSeen", file=sys.stderr)
    self.skipTest("retired in round 4; see RoadmapGesturesOnARoadmapNoPageHasSeen")


RoadmapGesturesReachPagesThatDoNotListTheRoadmap.test_a_removal_reaches_the_page_it_left_through_the_carried_release = \
    _b4_retired_sb2_pin
CONTROLS.pop("sb2-removal-carries-no-release")

_B4_RAW = f"{MODULE}.RoadmapGesturesOnARoadmapNoPageHasSeen"
_B4_REMOVED_FROM = ("tropo-roadmap.py", "    removed_from = [old_row.release] if old_row is not None else []\n",
                    "    removed_from = []\n")
_B4_PLACED_BEFORE = ("tropo-roadmap.py",
                     "    placed_before = [r.release for r in roadmap.rows if r.record == record] + [release_raw]\n",
                     "    placed_before = [release_raw]\n")
_B4_RULE_B = ("lib/release_board_refresh.py",
              "            affected |= {plan_uid for plan_uid, version in version_of.items() if version}   # round 7 (b)\n",
              "            pass   # mutant: the roadmap touch reaches no plan (round 7 (b) removed)\n")

#: Two-file doubles, run alone with `--b-double NAME` (builder A's driver mutates one file).
#: Exit 1 = CAUGHT (red by assertion, with the phrase); 0 = MISSED or VOID. The `-single-`
#: entries are the equivalence evidence: each removes ONE of the two mechanisms and is
#: EXPECTED to be MISSED.
B4_DOUBLES = {
    "sb2-double-no-carried-release-and-no-roadmap-reach": dict(
        mutations=[_B4_REMOVED_FROM, _B4_RULE_B],
        tests=[f"{_B4_RAW}.test_a_removal_reaches_a_page_rendered_before_the_roadmap"],
        phrases=["the page a removal LEFT was not refreshed"]),
    "sb1-double-only-the-new-release-and-no-roadmap-reach": dict(
        mutations=[_B4_PLACED_BEFORE, _B4_RULE_B],
        tests=[f"{_B4_RAW}.test_a_move_reaches_a_page_rendered_before_the_roadmap"],
        phrases=["the page a record LEFT was not refreshed"]),
    "sb2-single-no-carried-release": dict(
        mutations=[_B4_REMOVED_FROM],
        tests=[f"{_B4_RAW}.test_a_removal_reaches_a_page_rendered_before_the_roadmap"],
        phrases=["the page a removal LEFT was not refreshed"]),
    "sb1-single-only-the-new-release": dict(
        mutations=[_B4_PLACED_BEFORE],
        tests=[f"{_B4_RAW}.test_a_move_reaches_a_page_rendered_before_the_roadmap"],
        phrases=["the page a record LEFT was not refreshed"]),
    "rule-b-single-no-roadmap-reach": dict(
        mutations=[_B4_RULE_B],
        tests=[f"{_B4_RAW}.test_a_removal_reaches_a_page_rendered_before_the_roadmap",
               f"{_B4_RAW}.test_a_move_reaches_a_page_rendered_before_the_roadmap"],
        phrases=["the page a removal LEFT was not refreshed"]),
}


def _b4_run_double(name):
    """Builder A's `run_control`, for several files at once: the targets green unmutated (a skip
    is not green), every anchor found once, all mutations applied, the targets red by assertion
    with the named phrases, every file restored byte for byte (also on SIGTERM/SIGINT/SIGHUP)."""
    import signal
    spec = B4_DOUBLES[name]
    rc, out = _run_tests(spec["tests"])
    if rc != 0 or not re.search(r"^OK$", out, re.MULTILINE):
        print(out[-3000:])
        print(f"CONTROL VOID {name}: the targets are not green unmutated (exit {rc}; a skip is not green)")
        return 0
    ran = re.search(r"^Ran (\d+) test", out, re.MULTILINE)
    print(f"baseline: green unmutated, ran {ran.group(1) if ran else '?'}")
    originals, texts = {}, {}
    for rel, old, new in spec["mutations"]:
        target = TOOLS / rel
        originals.setdefault(target, target.read_bytes())
        text = texts.get(target, originals[target].decode("utf-8"))
        hits = text.count(old)
        if hits != 1:
            print(f"CONTROL VOID {name}: the anchor is found {hits} times in {rel}, not once")
            return 0
        texts[target] = text.replace(old, new, 1)
    digests = {target: hashlib.sha256(raw).hexdigest() for target, raw in originals.items()}

    def restore():
        for target, raw in originals.items():
            target.write_bytes(raw)
        bad = [str(t) for t, d in digests.items() if hashlib.sha256(t.read_bytes()).hexdigest() != d]
        if bad:
            raise SystemExit(f"RESTORE FAILED for {bad}: bytes differ from the originals")

    class _Interrupted(Exception):
        pass

    def on_signal(signum, _frame):
        raise _Interrupted(signum)

    previous = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        for target, text in texts.items():
            target.write_text(text, encoding="utf-8")
            if target.read_text(encoding="utf-8") != text:
                print(f"CONTROL VOID {name}: {target.name} does not hold the mutation")
                return 0
        print(f"CONTROL APPLIED {name}: " + "; ".join(f"{rel}: {old.strip()[:70]!r} -> {new.strip()[:70]!r}"
                                                      for rel, old, new in spec["mutations"]))
        rc, out = _run_tests(spec["tests"])
    except _Interrupted as signum:
        print(f"CONTROL INTERRUPTED {name} by signal {signum}; restoring")
        return 0
    finally:
        restore()
        for s, handler in previous.items():
            signal.signal(s, handler)
        print("restored " + ", ".join(f"{t.name} (sha256 {d[:12]})" for t, d in digests.items()) + " byte-identical")
    if rc == 0:
        print(f"MISSED {name}: the targets stayed green with the mechanism(s) removed")
        return 0
    failures = re.findall(r"^FAIL: (\S+)", out, re.MULTILINE)
    errors = re.findall(r"^ERROR: (\S+)", out, re.MULTILINE)
    if errors or not failures:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red by error, not by assertion ({len(errors)} error(s))")
        return 0
    missing = [phrase for phrase in spec["phrases"] if phrase not in out]
    if missing:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red, but not for the intended reason; missing {missing}")
        return 0
    print(f"CAUGHT {name}: {len(failures)} assertion failure(s) in {sorted(set(failures))}")
    for line in [line for line in out.splitlines() if line.startswith("AssertionError")][:4]:
        print(f"  {line.strip()[:240]}")
    return 1


if __name__ == "__main__" and "--b-double" in sys.argv:
    _b4_at = sys.argv.index("--b-double")
    _b4_name = sys.argv[_b4_at + 1] if len(sys.argv) > _b4_at + 1 else ""
    if _b4_name not in B4_DOUBLES:
        print(f"unknown double {_b4_name!r}; known: {', '.join(B4_DOUBLES)}")
        sys.exit(2)
    sys.exit(_b4_run_double(_b4_name))


# =========================================================================== #
# BUILDER C (Talos T110): the human surface, AC9: the page's view.             #
#                                                                              #
# `work_view.render_page(model)` drawn for the benchmark (the v1.101 priorities #
# board): cards, filters by state and accountable party, expandable evidence   #
# whose links open the real artifacts, a dated checkpoint, the unfinished work #
# first, print and narrow layouts. AC9's own verify is peer review (the look   #
# and the fresh-reader check are NOT these tests'); these tests pin what a     #
# machine can: the structure, the contract, every honest state, the size.      #
#   PYTHONPATH=.:vault/tools python3 -B <this file> ReleasePageMeetsTheBenchmark -v
#   PYTHONPATH=.:vault/tools python3 -B <this file> ReleasePageOnARealPlan -v  #
# Builder C's controls join the CONTROLS table below (CONTROLS.update).        #
#                                                                              #
# THE MARKUP THE TESTS READ: `<body class='rb'>`; one `<p class='checkpoint'>` #
# holding a `<time>`; the `<h2>` titles of the shipped definition; every item   #
# element carries `data-rb-item data-uid data-state data-party`; a card is      #
# `<article class='rb-card'>`, a population or decision line `<li class='rb-row'>`;
# evidence is `<details class='rb-evidence'>`; the filters are the element with #
# `data-rb-filters` and `<button data-rb-filter=state|party data-value=...>`.  #
# =========================================================================== #
import copy as _c_copy  # noqa: E402,F401
import html as _c_html  # noqa: E402
from html.parser import HTMLParser as _C_HTMLParser  # noqa: E402

C_PLAN, C_PRINCIPAL = "c9a00001", "c9f00001"
C_OPEN, C_REVIEW, C_DONE, C_NOOWN = "c9b00001", "c9b00002", "c9b00003", "c9b00004"
C_GONE, C_BROKEN = "c9b00005", "c9b00006"
C_PLACED_OPEN, C_PLACED_CLOSED, C_SHARED = "c9b00007", "c9b00008", "c9b00009"
C_DEP_OPEN, C_DEP_GONE = "c9c00001", "c9c00002"
C_DEC, C_ASK, C_LIST = "c9d00001", "c9d00002", "c9e00001"
C_JOURNAL = "vault/pipeline-runs/dev-pipeline-f0a10001-2026-09-20"
C_MANIFEST = "vault/pipeline-runs/release-pipeline-c9a00001-2026-09-30/fan-in-manifest.json"
C_POISON = ("5ec0de01", "SECRET TITLE of a withheld record", "secret-status", "mallory")
# Absolute machine paths, built at RUN TIME from parts with a neutral account name (A213 2690). The release build's
# build-no-absolute-paths gate reads this file's SOURCE and refuses a literal one, which would also ship a real account's name;
# every rejection assertion below still meets a real absolute path when it runs.
_USER_ROOT = "/".join(["", "Users", "someone"])
C_ABSOLUTE = (_USER_ROOT + "/evil.md", "file://" + _USER_ROOT + "/evil.md", "https://example.org/evil", "C:\\Users\\someone\\evil",
              "~" + "/evil.md")
C_SECTIONS = ["Checkpoint and unfinished work", "Planned work", "Frozen membership",
              "Next actions and dependencies", "Decisions awaiting the principal", "Evidence and its limits",
              "History", "Sources and freshness"]
#: The stated ceiling for a plan of 200 members: a fixed frame (style, script, hero, footer) of 24 KiB
#: plus 1.75 KiB for each member (one card, one population line and one evidence line each).
C_MEMBERS = 200
C_CEILING = 24 * 1024 + 1792 * C_MEMBERS
C_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _c_ev(state="not-established", status="active", limits=("no native receipt is recognized for a task",),
          receipts=(), journal=None) -> dict:
    return {"state": state, "status": status, "receipts": [dict(r) for r in receipts], "limits": list(limits),
            "unreadable_lines": 0, "journal": journal}


def _c_receipt(verdict="pass", at="run.jsonl:1", time="2026-09-25T12:00:00Z") -> dict:
    return {"id": f"span-{at}", "verdict": verdict, "criteria": [{"criterion": "AC1", "verdict": verdict}],
            "verifier": "bob", "author": "alice", "verifier_is_author": False, "tested_commit": "a" * 40,
            "tree_state": "clean", "time": time, "at": at}


def _c_plain(uid, title, *, type_="task", status="active", opened=True, terminal=None, owner=None,
             assigned_to=None, requested_of=None, depends_on=()) -> dict:
    """The facts `work_view._item` gives any visible record."""
    return {"uid": uid, "read": "ok", "title": title, "type": type_, "status": status, "state": "active",
            "open": opened, "terminal": terminal, "owner": owner, "assigned_to": assigned_to,
            "requested_of": requested_of, "depends_on": list(depends_on), "href": f"../../vault/files/{uid}.md"}


def _c_item(uid, title, *, evidence=None, rows=(), deps=(), hidden_rows=0, unreadable_lists=0, **fields) -> dict:
    item = _c_plain(uid, title, **fields)
    item["evidence"] = evidence or _c_ev(status=item["status"])
    item["next_actions"] = {"outcome": "rows" if rows else "none", "rows": [dict(r) for r in rows],
                            "withheld": hidden_rows, "unreadable": unreadable_lists}
    item["dependencies"] = [dict(d) for d in deps]
    return item


def _c_skeleton(plan_state=None, withheld=0) -> dict:
    model = {"schema": 1, "kind": "release", "audience": "studio",
             "repair": f"python3 vault/tools/tropo-render-roadmap.py --refresh-releases --plan {C_PLAN}",
             "definition": {"title": "Release page", "sections": list(C_SECTIONS),
                            "source": "shipped:release-page@0123456789abcdef"}}
    if plan_state:
        model["plan"] = {"uid": C_PLAN, "state": plan_state}
        if plan_state == "unavailable":
            model["plan"]["reason"] = "no readable release plan carries this uid"
        model["withheld"] = {"count": withheld}
    return model


def _c_model(*, planned="placed", frozen="frozen", manifest="bound", history="ok",
             checkpoint="2026-09-30T09:00:00Z", decisions=True, shared=False, withheld=True) -> dict:
    """A model with every shape the real one has, built the way `release_page_model` builds it."""
    dep_open = {"uid": C_DEP_OPEN, "read": "ok", "title": "A dependency still open", "status": "active",
                "open": True, "terminal": None, "href": f"../../vault/files/{C_DEP_OPEN}.md"}
    dep_gone = {"uid": C_DEP_GONE, "read": "missing", "title": None, "status": None, "open": None,
                "terminal": None, "href": None}
    row = {"list": C_LIST, "owner": "alice", "item_id": "r1", "text": "Close out the open member",
           "status": "open", "depends_on": [C_DEP_OPEN], "basis": ""}
    known = {}

    def put(item):
        known[item["uid"]] = item
        return item
    m_open = put(_c_item(C_OPEN, "Open member with an owner", owner="alice", depends_on=[C_DEP_OPEN, C_DEP_GONE],
                         rows=[row],
                         deps=[dep_open, {"withheld": True}, dep_gone] if withheld else [dep_open, dep_gone]))
    m_review = put(_c_item(C_REVIEW, "Spec whose latest receipt did not pass", type_="dev-spec", status="review",
                           evidence=_c_ev("receipt-not-pass", "review",
                                          ["the latest receipt's verdict is fail, not pass"],
                                          [_c_receipt("fail", "run.jsonl:2")], C_JOURNAL)))
    m_done = put(_c_item(C_DONE, "Spec accepted by a passing receipt", type_="dev-spec", status="done", opened=False,
                         terminal="done", owner="bob", assigned_to="carol",
                         evidence=_c_ev("accepted", "done", [], [_c_receipt()], C_JOURNAL)))
    m_noown = put(_c_item(C_NOOWN, "Member no record gives an owner", status="new"))
    gone, broken = put({"uid": C_GONE, "read": "missing"}), put({"uid": C_BROKEN, "read": "unreadable"})
    p_open = put(_c_item(C_PLACED_OPEN, "Placed and accepted but still open", status="accepted", owner="alice"))
    p_closed = put(_c_item(C_PLACED_CLOSED, "Placed and closed", status="closed", opened=False, terminal="closed",
                           owner="dave"))
    s_item = put(_c_item(C_SHARED, "A shared placement", status="active"))
    entries = [m_open, m_review, m_done, m_noown, gone, broken]
    members, declared = [], []
    if frozen == "frozen":
        members = [{"position": i, **e} for i, e in enumerate(entries, 1)]
        if withheld:
            members.append({"position": len(entries) + 1, "withheld": True})
    elif frozen == "unlocked":
        declared = [{"position": 1, **m_open}, {"position": 2, **m_noown}]
    placed = [{"uid": C_PLACED_OPEN, "tier": "core", "size": "M", "builder": "talos", **p_open},
              {"uid": C_PLACED_CLOSED, "tier": "extended", "size": None, "builder": None, **p_closed}]
    placed_rows = placed if planned == "placed" else []
    shared_block = ({"version": "1.104.0", "declared_by": 2,
                     "items": [{"uid": C_SHARED, "tier": "core", "size": None, "builder": None, **s_item}]}
                    if shared else None)
    uids = [e["uid"] for e in members + declared if e.get("uid")] + [e["uid"] for e in placed_rows] \
        + ([C_SHARED] if shared else [])
    uids = list(dict.fromkeys(uids))
    dec = _c_plain(C_DEC, "A decision nobody has made", type_="decision", status="design")
    ask = _c_plain(C_ASK, "Asked of the principal", status="new", requested_of=C_PRINCIPAL)
    decided = ([{**dec, "names": [C_PLAN], "requested_of": None},
                {**ask, "names": [C_OPEN], "requested_of": C_PRINCIPAL}]
               + ([{"withheld": True}] if withheld else [])) if decisions else []
    events = [{"event": "evt-close", "time": "2026-09-29T10:00:00Z", "type": "tropo.task.closed",
               "author": "/agents/alice", "judgment": False, "refs": [C_OPEN],
               "meaning": 'Task close recorded: {"implied_moves": ["accept", "start"]}'},
              {"event": "evt-call", "time": "2026-09-30T08:30:00Z", "type": "tropo.decision.made",
               "author": "/agents/bob", "judgment": True, "refs": [C_DONE, C_LIST], "meaning": "go — the reason"}]
    hist = {"status": "ok", "days": 7, "entries": events, "withheld": 1 if withheld else 0,
            "coverage_from": "2026-09-01", "cutoff_before_coverage": False}
    if history == "recording-unavailable":
        hist.update(status="recording-unavailable", entries=[], withheld=0, coverage_from=None)
    elif history == "empty":
        hist.update(entries=[], withheld=0)
    elif history == "coverage":
        hist.update(coverage_from="2026-09-25", cutoff_before_coverage=True)
    if checkpoint is None:
        hist.update(status="no-checkpoint", entries=[], withheld=0, coverage_from=None)
    bound = frozen == "frozen" and manifest != "none"
    ref = ("../../elsewhere/fan-in-manifest.json" if manifest == "outside-studio" else C_MANIFEST)
    model = _c_skeleton()
    model.update({
        "plan": {**_c_plain(C_PLAN, "The plan under test", type_="release-plan", status="locked", owner="argus-a209"),
                 "state": "shown", "description": "What this release is for, in the plan's own words.",
                 "release_version": "1.103.0", "version": "1.103.0", "live": True},
        "checkpoint": checkpoint,
        "planned": {"state": planned, "version": None if planned == "no-version" else "1.103.0",
                    "items": placed_rows},
        "shared": shared_block,
        "frozen": {"state": frozen,
                   "reason": "the fan-in manifest could not be read" if frozen == "unreadable" else None,
                   "members": members, "declared": declared,
                   "manifest": {"state": manifest if frozen == "frozen" else "none",
                                "ref": ref if bound else None, "rows": 7 if bound else None}},
        "decisions": decided, "history": hist,
        "withheld": {"count": 3 if withheld else 0, "items": 1 if withheld else 0,
                     "decisions": 1 if withheld and decisions else 0, "events": hist["withheld"]},
        "items": {uid: known[uid] for uid in uids},
        "unfinished": [uid for uid in uids if known[uid].get("read") == "ok" and known[uid].get("open")]})
    return model


def _c_unconfigured() -> dict:
    model = _c_skeleton()
    model.update({"kind": "unconfigured", "plan": {"uid": C_PLAN},
                  "sentence": "publication audience not declared; nothing about this plan's records is shown here",
                  "declare": "set `publication_audience: <group uid>` on the Studio's release-page board definition",
                  "audience": "unconfigured", "definition": {"title": "Release page", "source": "shipped default"}})
    return model


def _c_matrix() -> dict:
    out = {"full": _c_model(), "shared": _c_model(planned="shared", shared=True),
           "midnight": _c_model(checkpoint="2026-09-30T00:00:00Z"),
           "no-withheld": _c_model(withheld=False), "no-decisions": _c_model(decisions=False)}
    for state in ("none", "no-version", "no-roadmap", "roadmap-unreadable", "withheld"):
        out[f"planned-{state}"] = _c_model(planned=state)
    for state in ("unlocked", "empty", "unreadable"):
        out[f"frozen-{state}"] = _c_model(frozen=state)
    for state in ("missing", "digest-mismatch", "member-mismatch", "unreadable", "outside-studio", "none"):
        out[f"manifest-{state}"] = _c_model(manifest=state)
    for state in ("recording-unavailable", "empty", "coverage"):
        out[f"history-{state}"] = _c_model(history=state)
    out["no-checkpoint"] = _c_model(checkpoint=None)
    out["empty-plan"] = _c_model(planned="none", frozen="unlocked", decisions=False, withheld=False, history="empty")
    out["empty-plan"]["frozen"]["declared"] = []
    out["empty-plan"]["items"], out["empty-plan"]["unfinished"] = {}, []
    out["unconfigured"] = _c_unconfigured()
    out["plan-withheld"] = _c_skeleton("withheld", withheld=1)
    out["plan-unavailable"] = _c_skeleton("unavailable")
    return out


def _c_big_model(count=C_MEMBERS) -> dict:
    """B's 200-member plan: an unlocked plan listing `count` plain tasks, the shape PageIsPortable renders."""
    model = _c_model(frozen="unlocked", planned="none", decisions=False, withheld=False, history="empty")
    members = [_c_item(f"3e3c{n:04x}", f"Portable member {n}") for n in range(count)]
    model["frozen"]["declared"] = [{"position": i, **m} for i, m in enumerate(members, 1)]
    model["items"] = {m["uid"]: m for m in members}
    model["unfinished"] = [m["uid"] for m in members]
    return model


class _C_Dom(_C_HTMLParser):
    """The page as a list of nodes (tag, attributes, ancestors) and its visible text."""
    VOID = {"meta", "link", "br", "hr", "img", "input", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.nodes, self.chunks, self.skip = [], [], [], 0

    def handle_starttag(self, tag, attrs):
        self.nodes.append({"tag": tag, "attrs": dict(attrs), "anc": tuple(self.stack), "n": len(self.nodes)})
        if tag in ("style", "script"):
            self.skip += 1
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if tag in ("style", "script") and self.skip:
            self.skip -= 1
        while self.stack:
            if self.stack.pop() == tag:
                break

    def handle_data(self, data):
        if not self.skip:
            self.chunks.append(data)

    def text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self.chunks))

    def find(self, tag=None, token=None, has=(), **attrs):
        """Nodes of a tag, with a class token, carrying the attributes `has`, with attribute values `attrs`."""
        found = []
        for node in self.nodes:
            if tag and node["tag"] != tag:
                continue
            if token and token not in (node["attrs"].get("class") or "").split():
                continue
            if any(name not in node["attrs"] for name in has):
                continue
            if any(node["attrs"].get(key) != value for key, value in attrs.items()):
                continue
            found.append(node)
        return found


def _c_dom(page: str) -> _C_Dom:
    dom = _C_Dom()
    dom.feed(page)
    dom.close()
    return dom


def _c_section(page: str, title: str) -> str:
    """From `<h2>title</h2>` to the end of its `<section>` (or the page footer)."""
    start = page.find(f"<h2>{title}</h2>")
    if start < 0:
        return ""
    ends = [at for at in (page.find("</section>", start), page.find("</footer>", start)) if at >= 0]
    return page[start:min(ends)] if ends else page[start:]


def _c_card(page: str, uid: str) -> str:
    start = page.find(f"id='i-{uid}'")
    return page[start:page.find("</article>", start)] if start >= 0 else ""


def _c_uids(fragment: str, kind: str) -> list:
    return re.findall(rf"<{kind} class='rb-[a-z]+(?: [^']*)?' (?:id='[^']*' )?data-rb-item data-uid='([^']*)'",
                      fragment)


def _c_h2(page: str) -> list:
    return [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<h2>(.*?)</h2>", page)]


def _c_slug(value) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")


def _c_expected_filters(model) -> tuple:
    """(state slugs, party slugs) an independent reading of the model says the filters must offer."""
    items = model.get("items") or {}
    entries = [items.get(e["uid"], e) if e.get("uid") else e for e in
               model["frozen"]["members"] + model["frozen"]["declared"] + model["planned"]["items"]]
    entries += model.get("decisions") or []
    states, parties = set(), set()
    for entry in entries:
        if entry.get("withheld"):
            states.add("withheld")
        elif entry.get("read") == "missing":
            states.add("unresolved")
        elif entry.get("read") == "unreadable":
            states.add("unreadable")
        else:
            states.add(_c_slug(entry.get("terminal") or entry.get("status")))
            named = {_c_slug(entry[k]) for k in ("owner", "assigned_to", "requested_of") if entry.get(k)}
            parties |= named or {"none-declared"}
    return states, parties


class _C_NoClock:
    """Stand-in for work_view's `_dt` that fails the moment the view reads the clock."""

    def __getattr__(self, name):
        raise AssertionError(f"the view read the wall clock (_dt.{name})")


def _c_css_selectors(css: str) -> list:
    """Every selector of every rule at any @media depth (commas inside parentheses stay together)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    selectors, stack, buf = [], [], ""
    for char in css:
        if char == "{":
            head = buf.strip()
            buf = ""
            if head.startswith("@"):
                stack.append("at")
                continue
            stack.append("rule")
            depth, piece = 0, ""
            for c in head:
                depth += (c == "(") - (c == ")")
                if c == "," and not depth:
                    selectors.append(piece.strip())
                    piece = ""
                else:
                    piece += c
            selectors.append(piece.strip())
        elif char == "}":
            buf = ""
            if stack:
                stack.pop()
        else:
            buf += char
    return selectors


def _c_dates(model) -> set:
    return set(re.findall(r"\d{4}-\d{2}-\d{2}", json.dumps(model)))


def _c_page_dates(page: str) -> set:
    """Every date the page shows: machine values, written-out dates and ISO dates in its text."""
    dom = _c_dom(page)
    found = set()
    for node in dom.nodes:
        if node["tag"] == "time":
            found |= set(re.findall(r"\d{4}-\d{2}-\d{2}", node["attrs"].get("datetime") or ""))
    text = dom.text()
    found |= set(re.findall(r"\d{4}-\d{2}-\d{2}", text))
    for day, month, year in re.findall(r"\b(\d{1,2}) (%s) (\d{4})\b" % "|".join(C_MONTHS), text):
        found.add(f"{year}-{C_MONTHS.index(month) + 1:02d}-{int(day):02d}")
    return found


# =========================================================================== #
# AC9: the human surface meets Mike's benchmark (structure and contract).       #
# =========================================================================== #
class ReleasePageMeetsTheBenchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.models = _c_matrix()
        cls.pages = {name: work_view.render_page(model) for name, model in cls.models.items()}
        cls.model, cls.full = cls.models["full"], cls.pages["full"]
        cls.shown = {name: page for name, page in cls.pages.items()
                     if cls.models[name].get("kind") == "release" and cls.models[name]["plan"].get("state") == "shown"}

    # -- the contract (A's and B's tests assert it; none is weakened) ---------------------------
    def test_one_body_tag_a_root_class_and_the_relative_stylesheet(self):
        for name, page in self.pages.items():
            with self.subTest(state=name):
                self.assertEqual(len(re.findall(r"<body[\s>]", page)), 1, "the publisher's banner needs one body tag")
                self.assertIn("<body class='rb'>", page, "the root class is not on the body, so the stale banner "
                                                         "would land outside the scoped style")
                self.assertTrue(page.startswith("<!doctype html>"))
                self.assertIn("<link rel='stylesheet' href='../_shared/board.css'>", page)
        self.assertEqual(work_view.RELEASE_STYLESHEET_HREF, "../_shared/board.css")

    def test_every_link_is_relative_and_no_machine_path_appears(self):
        for name, page in self.pages.items():
            with self.subTest(state=name):
                for link in re.findall(r"(?:href|src)='([^']*)'", page):
                    self.assertTrue(link.startswith("#") or link.startswith("../"), f"not a relative link: {link}")
                    self.assertNotRegex(link, r"^[A-Za-z][A-Za-z0-9+.-]*:", f"a scheme in a link: {link}")
                self.assertIsNone(B_HOME.search(page), "the page names a home directory")
                for needle in ("/Users/", "/home/", "file:", "://"):
                    self.assertNotIn(needle, page)

    def test_a_target_the_model_gives_absolute_is_never_linked_or_printed(self):
        model = _c_model()
        for n, bad in enumerate(C_ABSOLUTE):
            uid = f"c9bad{n:03d}"
            model["items"][uid] = {**_c_item(uid, f"Absolute {n}"), "href": bad}
            model["frozen"]["members"].append({"position": 20 + n, **model["items"][uid]})
            model["unfinished"].append(uid)
        model["items"][C_DONE]["evidence"]["journal"] = _USER_ROOT + "/run"
        model["frozen"]["manifest"]["ref"] = _USER_ROOT + "/manifest.json"
        model["plan"]["href"] = "file://" + _USER_ROOT + "/plan.md"
        page = work_view.render_page(model)
        for bad in C_ABSOLUTE + (_USER_ROOT,):
            self.assertNotIn(bad, page, f"an absolute target reached the page: {bad}")
        for link in re.findall(r"(?:href|src)='([^']*)'", page):
            self.assertTrue(link.startswith("#") or link.startswith("../"), f"not a relative link: {link}")

    def test_the_bytes_are_a_function_of_the_model(self):
        self.assertEqual(work_view.render_page(self.model), self.full, "two renders of one model differ")
        pages = []
        for moment in (dt.datetime(2026, 10, 2, 9, tzinfo=dt.timezone.utc),
                       dt.datetime(2026, 12, 25, 9, tzinfo=dt.timezone.utc)):
            with mock.patch.object(work_view, "_dt", _FrozenClock(moment).module):
                pages.append(work_view.render_page(self.model))
        self.assertEqual(pages[0], pages[1], "the same model gave different bytes on two dates")
        with mock.patch.object(work_view, "_dt", _C_NoClock()):
            self.assertEqual(work_view.render_page(self.model), self.full)

    def test_no_completion_percentage_no_ship_date_and_no_date_the_model_does_not_carry(self):
        banned = (r"\bpercent", r"\bship(?:s|ped|ping)?\s+(?:date|on|by)\b", r"\btarget(?:ed)?\s+(?:date|ship)",
                  r"\bETA\b", r"\bdue\b", r"\bdeadline\b", r"\bwill ship\b", r"\bexpected (?:on|by)\b",
                  r"\brelease date\b", r"\b\d+\s+of\s+\d+\b")
        for name, page in self.pages.items():
            with self.subTest(state=name):
                self.assertNotIn("%", page, "a percent sign: a completion percentage, or a style or script "
                                            "that makes one")
                text = _c_dom(page).text()
                for pattern in banned:
                    self.assertIsNone(re.search(pattern, text, re.IGNORECASE), f"{pattern!r} in the visible text")
                self.assertLessEqual(_c_page_dates(page), _c_dates(self.models[name]),
                                     "the page shows a date its model does not carry")

    # -- the benchmark's structure -----------------------------------------------------------------
    def test_one_dated_checkpoint_comes_before_the_unfinished_work(self):
        for name, page in self.shown.items():
            with self.subTest(state=name):
                dom = _c_dom(page)
                lines = dom.find(token="checkpoint")
                self.assertEqual(len(lines), 1, "the page needs exactly one checkpoint line")
                checkpoint = self.models[name]["checkpoint"]
                if checkpoint:
                    inside = [n for n in dom.nodes if n["tag"] == "time" and n["n"] > lines[0]["n"]][:1]
                    self.assertEqual([n["attrs"].get("datetime") for n in inside], [checkpoint],
                                     "the checkpoint line carries no machine-readable time")
                else:
                    self.assertIn("no dated source", dom.text())
                self.assertLess(page.find("class='checkpoint'"), page.find("<h2>Unfinished work</h2>"))
        self.assertIn("30 Sep 2026, 09:00 UTC", _c_dom(self.full).text())
        self.assertIn("30 Sep 2026", _c_dom(self.pages["midnight"]).text())
        self.assertNotIn("00:00 UTC", _c_dom(self.pages["midnight"]).text(), "a date was shown with a made-up time")

    def test_the_sections_come_in_the_shipped_definitions_order(self):
        titles = [s["title"] for s in adapter.SHIPPED_DEFINITION["sections"]]
        self.assertEqual(titles, C_SECTIONS, "the shipped definition's sections changed: re-read AC9")
        expected = ["Unfinished work"] + titles[1:]
        for name, page in self.shown.items():
            with self.subTest(state=name):
                core = [h for h in _c_h2(page) if not h.startswith("Placed on version ")]
                self.assertEqual(core, expected, "the sections are not the definition's, in its order")
        shared = _c_h2(self.pages["shared"])
        self.assertEqual(shared.index("Placed on version 1.104.0"), shared.index("Planned work") + 1)

    def test_the_unfinished_work_is_cards_for_the_open_members_then_the_placements_in_plan_order(self):
        dom = _c_dom(self.full)
        cards = [n["attrs"]["data-uid"] for n in dom.find("article", token="rb-card")]
        self.assertEqual(cards, [C_OPEN, C_REVIEW, C_NOOWN, C_PLACED_OPEN],
                         "the cards are not the open members then the placements in plan order")
        self.assertLess(self.full.find("class='rb-card'"), self.full.find("<h2>Planned work</h2>"),
                        "the cards do not come first")
        shared = _c_dom(self.pages["shared"])
        self.assertIn(C_SHARED, self.models["shared"]["unfinished"], "FIXTURE: the model does not list the shared item")
        self.assertNotIn(C_SHARED, [n["attrs"]["data-uid"] for n in shared.find("article", token="rb-card")],
                         "a placement no plan owns became this plan's unfinished work")

    def test_planned_and_frozen_membership_are_two_apart_populations(self):
        planned = _c_uids(_c_section(self.full, "Planned work"), "li")
        frozen = _c_uids(_c_section(self.full, "Frozen membership"), "li")
        self.assertEqual(planned, [C_PLACED_OPEN, C_PLACED_CLOSED])
        self.assertEqual(frozen, [C_OPEN, C_REVIEW, C_DONE, C_NOOWN, C_GONE, C_BROKEN])
        self.assertEqual(set(planned) & set(frozen), set())
        shared = self.pages["shared"]
        self.assertEqual(_c_uids(_c_section(shared, "Placed on version 1.104.0"), "li"), [C_SHARED])
        self.assertIn("placed on version 1.104.0, declared by 2 plans; not attributed to any plan",
                      _c_section(shared, "Placed on version 1.104.0"))
        self.assertNotIn(C_SHARED, _c_uids(_c_section(shared, "Planned work"), "li"))
        self.assertNotIn(C_SHARED, _c_uids(_c_section(shared, "Frozen membership"), "li"))

    def test_the_lines_other_tests_read_are_kept_verbatim(self):
        frozen, planned = _c_section(self.full, "Frozen membership"), _c_section(self.full, "Planned work")
        self.assertIn(f"<code>{C_DONE}</code> · dev-spec · status <b>done</b>", frozen)
        self.assertIn(f"<code>{C_PLACED_CLOSED}</code> · task · status <b>closed</b>", planned)
        self.assertIn(f"<code>{C_PLACED_OPEN}</code>", planned)
        self.assertIn("Fan-in manifest:", frozen)
        self.assertIn("<b>review</b>", self.full)
        self.assertIn(f"<code>{C_LIST}/r1</code>", self.full)
        self.assertIn("version 1.103.0 ·", self.full)
        history = _c_section(self.full, "History")
        self.assertIn("evt-close", history)
        self.assertIn("(tropo.task.closed)", history)
        self.assertIn("&quot;implied_moves&quot;: [&quot;accept&quot;, &quot;start&quot;]", history)
        self.assertIn("evidence: verification receipt passed", self.full)
        self.assertIn("evidence: verification receipt did not pass", self.full)

    def test_next_actions_and_dependencies_are_a_section_of_their_own(self):
        section = _c_section(self.full, "Next actions and dependencies")
        self.assertIn(f"<code>{C_LIST}/r1</code> (alice, open): Close out the open member", section)
        self.assertIn(f"depends on <code>{C_DEP_OPEN}</code>", section)
        self.assertIn("A dependency still open</a> (active)", section)
        self.assertIn(WITHHELD, section)
        self.assertIn(f"<code>{C_DEP_GONE}</code>: record does not resolve", section)
        self.assertIn("A row is a next action, never proof that the work is done.", section)
        bare = _c_section(self.pages["empty-plan"], "Next actions and dependencies")
        self.assertIn("No unfinished working-list row points here.", bare)

    def test_decisions_are_requests_never_owners(self):
        section = _c_section(self.full, "Decisions awaiting the principal")
        self.assertEqual(_c_uids(section, "li"), [C_DEC, C_ASK])
        ask = section[section.find(f"data-uid='{C_ASK}'"):]
        self.assertIn(f"asked of <code>{C_PRINCIPAL}</code>", ask)
        self.assertNotIn(f"owner <code>{C_PRINCIPAL}</code>", section)
        self.assertIn(WITHHELD, section)
        self.assertIn("No unresolved principal decision names this plan or an item.",
                      _c_section(self.pages["no-decisions"], "Decisions awaiting the principal"))

    # -- every honest state is a state --------------------------------------------------------------
    def test_every_honest_state_is_shown_as_a_state_never_an_empty_success(self):
        cases = (
            ("planned-none", "Planned work", [NO_WORK_PLACED]),
            ("planned-no-version", "Planned work", ["the plan declares no release_version"]),
            ("planned-no-roadmap", "Planned work", ["no roadmap: no work placed"]),
            ("planned-roadmap-unreadable", "Planned work", ["the roadmap could not be read: placements unknown"]),
            ("planned-withheld", "Planned work", ["placements withheld: not visible to this audience"]),
            ("frozen-unlocked", "Frozen membership", [PLAN_NOT_LOCKED, "Listed in the plan, not frozen until the lock",
                                                      f"<code>{C_OPEN}</code>"]),
            ("frozen-empty", "Frozen membership", ["fan-in is empty: the locked plan names no member"]),
            ("frozen-unreadable", "Frozen membership", ["membership unreadable: the fan-in manifest could not be read"]),
            ("history-recording-unavailable", "History",
             ["Event recording could not be read; this is not the same as no activity."]),
            ("no-checkpoint", "History", ["No dated source: no window to show."]),
            ("history-empty", "History", ["No work-linked activity in the window."]),
            ("history-coverage", "History", ["activity before that date was not recorded"]),
            ("full", "Frozen membership", ["record does not resolve", "record unreadable", WITHHELD]),
            ("full", "Evidence and its limits", [EVIDENCE_NOT_ESTABLISHED, "evidence: verification receipt passed",
                                                 "evidence: verification receipt did not pass"]),
        )
        for name, title, needles in cases:
            for needle in needles:
                with self.subTest(state=name, section=title, needle=needle):
                    self.assertIn(needle, _c_section(self.pages[name], title))
        self.assertNotIn(PLAN_NOT_LOCKED, self.full, "an unlocked sentence on a locked plan")
        self.assertNotIn(NO_WORK_PLACED, self.full, "a no-work sentence on a plan with placements")

    def test_each_fan_in_manifest_state_is_named_and_only_a_bound_one_reads_as_verified(self):
        for state in ("bound", "missing", "digest-mismatch", "member-mismatch", "unreadable", "outside-studio", "none"):
            with self.subTest(manifest=state):
                section = _c_section(self.pages["full" if state == "bound" else f"manifest-{state}"],
                                     "Frozen membership")
                self.assertIn(f"Fan-in manifest: <b>{state}</b>", section)
                (self.assertNotIn if state == "bound" else self.assertIn)("not verified", section)
        self.assertIn(f"<a href='../../{C_MANIFEST}'>", _c_section(self.full, "Frozen membership"))
        outside = _c_section(self.pages["manifest-outside-studio"], "Frozen membership")
        self.assertNotIn("elsewhere", outside, "a manifest path that leaves the Studio was linked or printed")
        self.assertIn("path not shown", outside)

    def test_the_unconfigured_the_withheld_and_the_unavailable_plan_each_say_so(self):
        page = self.pages["unconfigured"]
        self.assertIn(UNCONFIGURED, page)
        self.assertIn(C_PLAN, page)
        self.assertIn("publication_audience", page)
        self.assertNotIn("The plan under test", page)
        self.assertIn(f"The plan: {WITHHELD}.", self.pages["plan-withheld"])
        self.assertIn("The plan: no readable release plan carries this uid.", self.pages["plan-unavailable"])
        for name in ("unconfigured", "plan-withheld", "plan-unavailable"):
            with self.subTest(state=name):
                self.assertNotIn("<h2>Unfinished work</h2>", self.pages[name], "an empty board drawn for a plan "
                                                                               "the page may not describe")
                self.assertIn("<h2>Sources and freshness</h2>", self.pages[name])

    def test_an_empty_plan_is_never_drawn_as_a_finished_one(self):
        text = _c_dom(self.pages["empty-plan"]).text()
        for needle in ("No visible unfinished item", NO_WORK_PLACED, PLAN_NOT_LOCKED,
                       "No work is recorded against this plan in what this page can read."):
            self.assertIn(needle, text)

    def test_what_the_page_does_not_know_is_listed_up_front(self):
        self.assertEqual(len(_c_dom(self.full).find(token="rb-gaps")), 1,
                         "no panel names what this page does not know")
        at = self.full.find("class='rb-gaps'")
        self.assertTrue(0 < at < self.full.find("<h2>Unfinished work</h2>"))
        text = re.sub(r"<[^>]+>", " ", self.full[at:self.full.find("</aside>")])
        for needle in ("3 record(s) withheld: not visible to this audience", "1 record(s) do not resolve",
                       "1 record(s) unreadable", "item(s) with evidence not established",
                       "item(s) whose latest receipt did not pass"):
            self.assertIn(needle, text)
        quiet = _c_model(planned="none", withheld=False, decisions=False)
        done = quiet["items"][C_DONE]
        quiet["frozen"]["members"] = [{"position": 1, **done}]
        quiet["items"], quiet["unfinished"] = {C_DONE: done}, []
        self.assertEqual(_c_dom(work_view.render_page(quiet)).find(token="rb-gaps"), [],
                         "a plan with nothing unknown claims a gap, or says nothing at all about a gap's absence")

    # -- nothing is invented, nothing leaks ----------------------------------------------------------
    def test_a_withheld_record_leaks_nothing_even_when_its_entry_holds_more(self):
        model = _c_model(planned="shared", shared=True)
        poison = {"withheld": True, "uid": C_POISON[0], "title": C_POISON[1], "status": C_POISON[2],
                  "owner": C_POISON[3], "read": "ok", "type": "task", "href": f"../../vault/files/{C_POISON[0]}.md",
                  "open": True, "evidence": _c_ev(), "next_actions": {"rows": [], "withheld": 0, "unreadable": 0}}
        model["frozen"]["members"] = [{**poison, "position": 20}] + model["frozen"]["members"]
        model["planned"]["items"] = [dict(poison)] + model["planned"]["items"]
        model["shared"]["items"].append(dict(poison))
        model["decisions"].append(dict(poison))
        model["items"][C_OPEN]["dependencies"].append(dict(poison))
        page = work_view.render_page(model)
        for secret in C_POISON:
            self.assertNotIn(secret, page, f"a withheld record's {secret!r} reached the page")
        self.assertIn(WITHHELD, page)

    def test_no_party_is_invented_and_none_is_declared_as_such(self):
        dom = _c_dom(self.full)
        cards = {n["attrs"]["data-uid"]: n for n in dom.find("article", token="rb-card")}
        self.assertIn(C_NOOWN, cards, "no card for a record that declares no owner")
        self.assertIn(C_OPEN, cards, "no card for a record that declares an owner")
        self.assertEqual(cards[C_NOOWN]["attrs"]["data-party"], "none-declared")
        self.assertEqual(cards[C_OPEN]["attrs"]["data-party"], "alice")
        article = _c_card(self.full, C_NOOWN)
        self.assertIn("<b>Owner</b> not declared", article)
        for stranger in ("argus-a209", "alice", "bob", "carol", C_PRINCIPAL):
            self.assertNotIn(stranger, article, f"{stranger} was attached to a record that declares no owner")
        self.assertEqual(self.full.count("argus-a209"), 1, "the plan's owner appears only on its own checkpoint line")

    # -- the filters ----------------------------------------------------------------------------------
    def test_filters_by_state_and_by_accountable_party_offer_exactly_what_the_records_declare(self):
        for name in ("full", "shared", "frozen-unlocked", "no-withheld", "planned-none"):
            with self.subTest(state=name):
                model, dom = self.models[name], _c_dom(self.pages[name])
                bar = dom.find(has=("data-rb-filters",))
                self.assertEqual(len(bar), 1, "no filter controls")
                self.assertIn("hidden", bar[0]["attrs"], "the filters show without JavaScript, where they cannot work")
                offered = {}
                for button in dom.find("button", has=("data-rb-filter",)):
                    offered.setdefault(button["attrs"]["data-rb-filter"], set()).add(button["attrs"]["data-value"])
                states, parties = _c_expected_filters(model)
                self.assertEqual(offered.get("state"), {"all"} | states)
                self.assertEqual(offered.get("party"), {"all"} | parties)
                pressed = [b["attrs"]["data-value"] for b in dom.find("button", has=("data-rb-filter",))
                           if b["attrs"].get("aria-pressed") == "true"]
                self.assertEqual(sorted(pressed), ["all", "all"])
                groups = [n["attrs"].get("aria-label") for n in dom.find("div", role="group")]
                self.assertIn("Filter by state", groups)
                self.assertIn("Filter by accountable party", groups)

    def test_every_item_carries_what_the_filters_read(self):
        items = _c_dom(self.full).find(has=("data-rb-item",))
        self.assertTrue(items, "no element carries data-rb-item")
        states, parties = _c_expected_filters(self.model)
        for node in items:
            attrs = node["attrs"]
            self.assertIn(attrs.get("data-state"), states, f"a state no filter offers: {attrs}")
            for token in (attrs.get("data-party") or "").split():
                self.assertIn(token, parties)
            if attrs.get("data-state") == "withheld":
                self.assertNotIn("data-uid", attrs, "a withheld row names a record")
                self.assertEqual(attrs.get("data-party"), "")

    # -- expandable evidence whose links open the real artifacts ---------------------------------------
    def test_each_evidence_block_is_inside_a_details_and_its_links_open_the_artifacts(self):
        section = _c_section(self.full, "Evidence and its limits")
        self.assertTrue(section, "no evidence section")
        dom = _c_dom(section)
        blocks = dom.find(token="rb-evbody")
        self.assertTrue(blocks, "no evidence block")
        for block in blocks:
            self.assertIn("details", block["anc"], "an evidence block is outside a <details>")
        for node in dom.find(token="rb-evidence"):
            self.assertEqual(node["tag"], "details", "an evidence block is not a <details>")
            following = dom.nodes[node["n"] + 1]
            self.assertEqual((following["tag"], following["anc"][-1] if following["anc"] else None),
                             ("summary", "details"), "a <details> without its <summary> first")
        for item in dom.find("li", has=("data-rb-item",)):
            self.assertIn("details", item["anc"], "an evidence line is outside a <details>")
        done = section[section.find(f"id='e-{C_DONE}'"):]
        done = done[:done.find("</details>")]
        self.assertIn(f"href='../../{C_JOURNAL}/run.jsonl'", done, "the receipt does not link its journal line")
        self.assertIn(f"href='../../{C_JOURNAL}'", done, "the run journal is not linked")
        self.assertIn(f"href='../../vault/files/{C_DONE}.md'", done, "the record is not linked")
        self.assertIn("run.jsonl line 1", done)
        review = section[section.find(f"id='e-{C_REVIEW}'"):]
        self.assertIn("the latest receipt&#x27;s verdict is fail, not pass", review[:review.find("</details>")])
        self.assertIn("<span>4 items</span>", section[section.find("data-rb-group"):],
                      "unestablished items are not grouped by what they lack")

    def test_a_card_opens_onto_its_sources(self):
        card = _c_card(self.full, C_PLACED_OPEN)
        self.assertIn("<details class='rb-detail'><summary>Sources</summary>", card)
        self.assertIn(f"href='../../vault/files/{C_PLACED_OPEN}.md'", card)
        self.assertIn("Roadmap row: tier core · size M · builder talos", card)
        self.assertIn(f"href='#e-{C_PLACED_OPEN}'", card, "the card does not point at its evidence")

    def test_every_in_page_anchor_has_a_target(self):
        for name, page in self.shown.items():
            with self.subTest(state=name):
                ids = set(re.findall(r"\bid='([^']*)'", page))
                for anchor in re.findall(r"href='#([^']*)'", page):
                    self.assertIn(anchor, ids, f"a link to #{anchor} has no target")

    # -- progressive enhancement, print and narrow screens, offline ---------------------------------------
    def test_every_section_and_detail_reads_without_javascript(self):
        for name, page in self.shown.items():
            with self.subTest(state=name):
                dom = _c_dom(page)
                for node in [n for n in dom.nodes if "hidden" in n["attrs"]]:
                    attrs = node["attrs"]
                    self.assertTrue("data-rb-filters" in attrs or "data-rb-js" in attrs
                                    or attrs.get("id") == "rb-nomatch",
                                    f"content hidden without JavaScript: {node['tag']} {attrs}")
                for node in dom.find("details"):
                    self.assertNotIn("hidden", node["attrs"])
                    self.assertNotIn("style", node["attrs"])
                text = dom.text()
                for title in C_SECTIONS[1:]:
                    self.assertIn(title, text)
        self.assertIn("Every section and every detail on this page reads without it.", _c_dom(self.full).text())

    def test_the_style_is_inline_scoped_under_one_root_class_and_offline(self):
        for name, page in self.shown.items():
            with self.subTest(state=name):
                styles = re.findall(r"<style>(.*?)</style>", page, re.S)
                self.assertEqual(len(styles), 1, "the page needs one inline style")
                selectors = _c_css_selectors(styles[0])
                self.assertGreater(len(selectors), 40)
                for selector in selectors:
                    self.assertRegex(selector, r"^\.rb(?![\w-])", f"a rule not scoped under .rb: {selector}")
                for forbidden in ("@import", "@font-face", "url(", "http", "//"):
                    self.assertNotIn(forbidden, styles[0])
                self.assertIn("@media print", styles[0], "no print layout")
                self.assertIn("@media(max-width:760px)", styles[0], "no narrow-screen layout")
                self.assertIn("<meta name='viewport' content='width=device-width, initial-scale=1'>", page)

    def test_the_script_is_inline_progressive_and_reaches_no_network(self):
        for name, page in self.shown.items():
            with self.subTest(state=name):
                scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
                self.assertEqual(len(scripts), 1)
                self.assertNotIn("<script src", page)
                for forbidden in ("fetch(", "XMLHttpRequest", "http", "import(", "document.write", "eval(", "%",
                                  "href='", "src='"):
                    self.assertNotIn(forbidden, scripts[0], f"{forbidden!r} in the script")
                for needed in ("data-rb-filter", "beforeprint", "data-rb-act"):
                    self.assertIn(needed, scripts[0])
        for name in ("unconfigured", "plan-withheld", "plan-unavailable"):
            self.assertNotIn("<script", self.pages[name], "a script on a page with nothing to filter")

    def test_the_size_of_a_plan_of_200_members_is_bounded(self):
        page = work_view.render_page(_c_big_model())
        size = len(page.encode("utf-8"))
        print(f"\n{C_MEMBERS}-member page from a model: {size} bytes; ceiling {C_CEILING} bytes; "
              f"builder B's ceiling {B_PAGE_CEILING} bytes", file=sys.stderr)
        self.assertEqual(len(_c_dom(page).find("article", token="rb-card")), C_MEMBERS)
        self.assertLessEqual(size, C_CEILING, "the page outgrew its stated ceiling")
        self.assertLessEqual(size, B_PAGE_CEILING, "the page outgrew builder B's ceiling for the same plan")

    def test_the_stale_banner_the_publisher_inserts_lands_inside_the_root_class(self):
        banner = ("<p id='release-refresh-failure' class='warn' role='alert'>Stale: the last refresh failed "
                  "(x). This is the last verified page. Repair: <code>r</code></p>")
        stale = re.sub(r"(<body[^>]*>)", lambda match: match.group(1) + banner, self.full, count=1)
        self.assertIn("<body class='rb'><p id='release-refresh-failure'", stale)
        self.assertEqual(len(re.findall(r"<body[\s>]", stale)), 1)
        self.assertEqual(stale.count("release-refresh-failure"), 1)
        style = re.findall(r"<style>(.*?)</style>", self.full, re.S)[0]
        self.assertIn(".rb>.warn[role='alert']", style, "the banner is not styled")
        self.assertNotIn("release-refresh-failure", self.full, "the page names the banner's id: a repaired page "
                                                               "would still read as stale to a grep")

    def test_a_source_status_is_never_shown_as_acceptance(self):
        """C_PLACED_OPEN says `accepted`; no receipt exists, so the page says the evidence is not established."""
        card = _c_card(self.full, C_PLACED_OPEN)
        self.assertIn("<b>accepted</b>", card, "FIXTURE: the item's own status is not shown")
        self.assertIn(EVIDENCE_NOT_ESTABLISHED, card)
        self.assertNotIn("receipt passed", card, "a status was shown as a passing receipt")
        row = self.full[self.full.find(f"data-uid='{C_PLACED_CLOSED}'"):]
        self.assertIn(EVIDENCE_NOT_ESTABLISHED, row[:row.find("</li>")])
        self.assertNotIn("receipt passed", row[:row.find("</li>")], "a closed status was shown as a passing receipt")
        passed = _c_section(self.full, "Evidence and its limits")
        passed = passed[passed.find(f"id='e-{C_DONE}'"):]
        self.assertIn("evidence: verification receipt passed", passed[:passed.find("</details>")])

    # -- Round 2 (Talos's survivors MC3, MC4, MC7, MC8): the headline numbers and words are pinned -------
    def test_the_unfinished_count_is_the_cards_shown_not_the_members(self):
        """N members, k unfinished: the hero and the fact say k, whatever N is."""
        for name in ("full", "planned-none", "no-withheld"):
            with self.subTest(state=name):
                page, model = self.pages[name], self.models[name]
                cards = len(_c_dom(page).find("article", token="rb-card"))
                members = len(model["frozen"]["members"])
                self.assertNotEqual(cards, members, "FIXTURE: members and cards coincide, so a count of the wrong "
                                                    "thing would pass")
                self.assertEqual(_c_facts(page)["Unfinished"][0], str(cards),
                                 "the Unfinished fact is not the number of unfinished cards")
                self.assertIn(f"{cards} unfinished item{'s' if cards != 1 else ''}", _c_dom(page).text())
        big = _c_big_model(5)
        for uid in list(big["items"])[:2]:                     # two of the five are done
            for entry in [big["items"][uid]] + [e for e in big["frozen"]["declared"] if e["uid"] == uid]:
                entry.update(status="done", open=False, terminal="done")
        big["unfinished"] = [uid for uid in big["items"] if big["items"][uid]["open"]]
        page = work_view.render_page(big)
        self.assertEqual((_c_facts(page)["Unfinished"][0], len(_c_dom(page).find("article", token="rb-card"))), ("3", 3))
        self.assertIn("3 unfinished items", _c_dom(page).text())

    def test_the_decisions_count_is_the_decisions_the_page_shows_never_the_hidden_ones(self):
        """Ruled here: a headline count must equal the rows a reader can open. A decision the audience
        may not see is already a withheld row in its section and a line in the 'does not know' panel;
        counting it in the headline would tell the audience that a hidden decision exists, in a number
        nothing on the page can be checked against."""
        model, page = self.models["full"], self.full
        shown = [d for d in model["decisions"] if not d.get("withheld")]
        self.assertEqual(len(model["decisions"]) - len(shown), 1, "FIXTURE: no decision is withheld")
        section = _c_section(page, "Decisions awaiting the principal")
        self.assertEqual(len(_c_uids(section, "li")), len(shown))
        self.assertEqual(_c_facts(page)["Decisions awaiting"][0], str(len(shown)),
                         "the Decisions fact counts decisions the page does not show")
        self.assertIn(f"{len(shown)} decisions awaiting the principal", _c_dom(page).text())
        self.assertIn(WITHHELD, section, "the hidden decision is not said in its own section")
        self.assertEqual(_c_facts(self.pages["no-withheld"])["Decisions awaiting"][0], str(len(shown)))
        self.assertEqual(_c_facts(self.pages["no-decisions"])["Decisions awaiting"][0], "0")

    def test_a_roadmap_builder_is_a_builder_never_an_owner_or_an_accountable_party(self):
        page = self.full
        planned = _c_section(page, "Planned work")
        row = planned[planned.find(f"data-uid='{C_PLACED_OPEN}'"):]
        row = row[:row.find("</li>")]
        self.assertIn("builder (roadmap row) talos", row, "the builder is not shown under its own label")
        self.assertIn("owner <code>alice</code>", row, "FIXTURE: the placed record's own owner is not shown")
        card = _c_card(page, C_PLACED_OPEN)
        self.assertIn("<b>Builder (roadmap row)</b> talos", card)
        self.assertIn("builder (roadmap row) talos", card)
        self.assertIn("<b>Owner</b> <code>alice</code>", card)
        self.assertIn("Roadmap row: tier core · size M · builder talos", card)
        for text in (row, card):
            self.assertNotRegex(text, r"(?i)(?:owner|assigned to|asked of)\W*(?:<code>)?talos",
                                "a roadmap builder was shown as an owner or a party")
        tokens = {t for node in _c_dom(page).find(has=("data-rb-item",))
                  for t in (node["attrs"].get("data-party") or "").split()}
        self.assertNotIn("talos", tokens, "a roadmap builder is a filter party")
        self.assertNotIn("talos", {n["attrs"].get("data-value") for n in _c_dom(page).find("button")})

    def test_the_frozen_membership_fact_says_its_own_words_for_each_frozen_state(self):
        expected = {
            "full": ("7 members", "the plan's ordered list, bound to its fan-in"),
            "no-withheld": ("6 members", "the plan's ordered list, bound to its fan-in"),
            "frozen-unlocked": ("not locked", PLAN_NOT_LOCKED),
            "frozen-empty": ("empty", "fan-in is empty: the locked plan names no member"),
            "frozen-unreadable": ("unreadable", "membership unreadable: the fan-in manifest could not be read"),
        }
        for name, fact in expected.items():
            with self.subTest(state=name):
                self.assertEqual(_c_facts(self.pages[name])["Frozen membership"], fact)
        self.assertEqual(len({expected[n] for n in ("full", "frozen-unlocked", "frozen-empty", "frozen-unreadable")}), 4)

    def test_the_planned_work_fact_says_its_own_words_for_each_planned_state(self):
        expected = {
            "full": ("2 placed", "roadmap placements on the plan's version"),
            "planned-none": ("none", NO_WORK_PLACED),
            "shared": ("shared", "no work placed for this plan alone (see the shared block)"),
            "planned-no-version": ("unknown", "the plan declares no release_version"),
            "planned-no-roadmap": ("unknown", "no roadmap: no work placed"),
            "planned-roadmap-unreadable": ("unknown", "the roadmap could not be read: placements unknown"),
            "planned-withheld": ("unknown", "placements withheld: not visible to this audience"),
        }
        for name, fact in expected.items():
            with self.subTest(state=name):
                self.assertEqual(_c_facts(self.pages[name])["Planned work"], fact)


def _c_facts(page: str) -> dict:
    """The hero's four facts as {label: (headline, note)}, unescaped."""
    return {_c_html.unescape(label): (_c_html.unescape(strong), _c_html.unescape(small)) for strong, label, small in
            re.findall(r"<div class='rb-fact'><strong>(.*?)</strong><span>(.*?)</span><small>(.*?)</small></div>", page)}


# =========================================================================== #
# AC9 on real data: the page the adapter really writes for a real plan.        #
# =========================================================================== #
def _c_real_studio(base: Path) -> ReleaseStudio:
    """A Studio with every population AC9 names, indexed; the pages are written by the adapter."""
    s = ReleaseStudio(base)
    members = [SPEC_PASS, SPEC_DONE, M1, MISSING]
    ref, digest = s.manifest(PLAN, members)
    s.write(PLAN, type="release-plan", title="The locked plan", status="locked", state="active",
            release_version="1.103.0", dev_spec_uids=members, refs=[CONTEXT], fan_in_manifest_ref=ref,
            fan_in_digest=digest, owner="argus-a209", description="What the release is for, in the plan's words.",
            modified="2026-09-30")
    s.write(SPEC_PASS, type="dev-spec", title="Spec with a passing receipt", status="done", state="active",
            dev_spec_activation_uid=ACT, owner="bob", modified="2026-09-28")
    s.passing_receipt(SPEC_PASS)
    s.write(SPEC_DONE, type="dev-spec", title="Spec still in review", status="review", state="active",
            modified="2026-09-28")
    s.write(M1, type="task", title="Member with an owner", status="active", state="active", owner="alice",
            modified="2026-09-29")
    s.write(CONTEXT, type="task", title="Context only, never scope", status="active", state="active",
            modified="2026-09-28")
    s.write(PLACED, type="task", title="Placed on the version", status="active", state="active", owner="alice",
            modified="2026-09-28")
    s.write(SHARED, type="task", title="Placed on a shared version", status="active", state="active",
            modified="2026-09-28")
    s.write(ASK, type="task", title="Asked of the principal", status="new", state="active", requested_of=PRINCIPAL,
            refs=[PLACED], modified="2026-09-28")
    s.write(DECISION, type="decision", title="A decision the principal has not made", status="design",
            state="active", refs=[PLAN], modified="2026-09-28")
    s.write(PLAN_DRAFT, type="release-plan", title="A draft plan", status="design", state="active",
            release_version="1.105.0", dev_spec_uids=[SPEC_DONE], modified="2026-09-29")
    s.write(PLAN_EMPTY, type="release-plan", title="A locked plan with nothing", status="locked", state="active",
            release_version="1.106.0", dev_spec_uids=[], fan_in_digest="0" * 64, modified="2026-09-29")
    s.write(PLAN_A, type="release-plan", title="First of two on one version", status="design", state="active",
            release_version="1.104.0", dev_spec_uids=[], modified="2026-09-29")
    s.write(PLAN_B, type="release-plan", title="Second of two on one version", status="specify", state="active",
            release_version="v1.104", dev_spec_uids=[], modified="2026-09-29")
    s.roadmap(["1.103.0", "1.104.0", "1.105.0", "1.106.0"], [(PLACED, "1.103.0"), (SHARED, "1.104")])
    s.working_list([{"item_id": "r1", "item_rank": 1, "item_status": "open", "item_record": SPEC_DONE,
                     "item_text": "Close out the spec in review", "item_why": "fixture"}])
    s.event(M1, "2026-09-29T10:00:00Z")
    shared = s.root / "boards" / "_shared"
    shared.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "boards" / "_shared" / "board.css", shared / "board.css")
    s.build_index()
    _planted(s.indexed(PLAN) is not None and s.indexed(LIST) is not None, "plan and list not indexed")
    return s


class ReleasePageOnARealPlan(unittest.TestCase):
    """One real Studio, every plan written once by the repair entry; read-only after."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-ac9-")).resolve()
        try:
            cls.s = _c_real_studio(cls._tmp / "main")
            cls.result = adapter.refresh_plans(cls.s.root, gesture="fixture")
            _planted(not cls.result.refused and not cls.result.error,
                     f"the refresh did not run: {cls.result.refused or cls.result.error}")
            _planted(cls.s.text(PLAN) and cls.s.text(PLAN_DRAFT), "the adapter wrote no page")
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def test_every_link_resolves_to_a_real_file_and_every_anchor_to_an_id(self):
        folder = self.s.root / "boards" / "releases"
        for uid in (PLAN, PLAN_DRAFT, PLAN_EMPTY, PLAN_A):
            with self.subTest(plan=uid):
                page = self.s.text(uid)
                links = re.findall(r"(?:href|src)='([^']*)'", page)
                self.assertGreater(len(links), 5, "the page links almost nothing: its sources are not linked")
                ids = set(re.findall(r"\bid='([^']*)'", page))
                for link in links:
                    path, _, fragment = link.partition("#")
                    if path:
                        self.assertTrue((folder / path).exists(), f"a link does not resolve: {link}")
                    else:
                        self.assertIn(fragment, ids, f"an anchor has no target: {link}")
        page = self.s.text(PLAN)
        journal = f"vault/pipeline-runs/dev-pipeline-{RUN}-2026-09-20"
        manifest = f"vault/pipeline-runs/release-pipeline-{PLAN}-2026-09-30/fan-in-manifest.json"
        for target in (f"../../vault/files/{SPEC_PASS}.md", f"../../{journal}", f"../../{journal}/run.jsonl",
                       f"../../{manifest}", f"../../vault/files/{PLAN}.md", "../_shared/board.css"):
            self.assertIn(f"href='{target}'", page, f"the page does not link {target}")

    def test_the_real_page_shows_what_the_records_say_and_nothing_else(self):
        page = self.s.text(PLAN)
        titles = [s["title"] for s in adapter.SHIPPED_DEFINITION["sections"]]
        self.assertEqual(_c_h2(page), ["Unfinished work"] + titles[1:])
        dom = _c_dom(page)
        self.assertEqual([n["attrs"]["data-uid"] for n in dom.find("article", token="rb-card")],
                         [SPEC_DONE, M1, PLACED], "the unfinished work is not the open members then the placements")
        self.assertEqual(_c_uids(_c_section(page, "Frozen membership"), "li"), [SPEC_PASS, SPEC_DONE, M1, MISSING])
        self.assertEqual(_c_uids(_c_section(page, "Planned work"), "li"), [PLACED])
        evidence = _c_section(page, "Evidence and its limits")
        passed = evidence[evidence.find(f"id='e-{SPEC_PASS}'"):]
        self.assertIn("evidence: verification receipt passed", passed[:passed.find("</details>")])
        self.assertIn("run.jsonl line 1", passed[:passed.find("</details>")])
        self.assertIn(EVIDENCE_NOT_ESTABLISHED, evidence)
        self.assertIn("no activation is recorded on the spec", evidence)
        self.assertIn("record does not resolve", _c_section(page, "Frozen membership"))
        self.assertIn("Fan-in manifest: <b>bound</b>", _c_section(page, "Frozen membership"))
        decisions = _c_section(page, "Decisions awaiting the principal")
        self.assertEqual(_c_uids(decisions, "li"), [ASK, DECISION])
        self.assertIn(f"asked of <code>{PRINCIPAL}</code>", decisions)
        self.assertIn(f"<code>{LIST}/r1</code>", _c_section(page, "Next actions and dependencies"))
        self.assertIn("(tropo.task.closed)", _c_section(page, "History"))
        self.assertNotIn(CONTEXT, page, "a refs entry reached the page")
        self.assertTrue(dom.find("time"), "the page carries no machine-readable time")
        self.assertEqual(dom.find("time")[0]["attrs"]["datetime"], "2026-09-30T00:00:00Z")
        self.assertIn("30 Sep 2026", dom.text())
        self.assertEqual(self.s.sidecar(PLAN).get("state"), "current")

    def test_a_card_declares_an_owner_only_when_a_record_does(self):
        page = self.s.text(PLAN)
        self.assertIn("<b>Owner</b> <code>alice</code>", _c_card(page, M1))
        self.assertIn("<b>Owner</b> not declared", _c_card(page, SPEC_DONE))
        self.assertIn("data-party='none-declared'", _c_card(page, SPEC_DONE))
        # The working-list row that names this spec declares its own owner (alice); that is the row's
        # fact, shown as the row's, and it does not make her this record's owner.
        self.assertNotIn("<b>Owner</b> <code>alice</code>", _c_card(page, SPEC_DONE))
        self.assertNotIn("argus-a209", _c_card(page, SPEC_DONE))

    def test_the_unlocked_the_empty_and_the_shared_plans_say_so(self):
        draft = _c_section(self.s.text(PLAN_DRAFT), "Frozen membership")
        self.assertIn(PLAN_NOT_LOCKED, draft)
        self.assertIn(f"<code>{SPEC_DONE}</code>", draft)
        self.assertIn("fan-in is empty", _c_section(self.s.text(PLAN_EMPTY), "Frozen membership"))
        self.assertIn(NO_WORK_PLACED, _c_section(self.s.text(PLAN_EMPTY), "Planned work"))
        for uid in (PLAN_A, PLAN_B):
            with self.subTest(plan=uid):
                shared = _c_section(self.s.text(uid), "Placed on version 1.104.0")
                self.assertIn("placed on version 1.104.0, declared by 2 plans; not attributed to any plan", shared)
                self.assertIn(f"<code>{SHARED}</code>", shared)
                self.assertEqual(_c_dom(self.s.text(uid)).find("article", token="rb-card"), [],
                                 "a shared placement became one plan's unfinished work")

    def test_a_failed_refresh_keeps_the_view_and_puts_one_banner_inside_the_root_class(self):
        with tempfile.TemporaryDirectory(prefix="release-board-ac9-stale-") as tmp:
            a = _two_plan_studio(Path(tmp).resolve())
            adapter.refresh_plans(a.root, gesture="fixture")
            before = a.text(PLAN)
            a.edit(M1, "status", "review")
            with mock.patch.object(work_view, "render_page", _Raise()):
                adapter.refresh_after_write(a.root, [M1], gesture="render-failure")
            page = a.text(PLAN)
            self.assertEqual(a.sidecar(PLAN).get("state"), "stale")
            self.assertIn("<body class='rb'><p id='release-refresh-failure'", page)
            self.assertEqual(len(re.findall(r"<body[\s>]", page)), 1)
            self.assertEqual(page.count("release-refresh-failure"), 1)
            self.assertEqual(_c_h2(page), _c_h2(before), "the retained page lost a section")
            self.assertIn(".rb>.warn[role='alert']", page)

    def test_an_installed_authority_with_no_declared_audience_gets_the_unconfigured_page(self):
        with tempfile.TemporaryDirectory(prefix="release-board-ac9-unconfigured-") as tmp:
            a = _authority_studio(Path(tmp).resolve())
            a.definition(declare=False)
            result = adapter.refresh_plans(a.root, [PLAN], gesture="fixture")
            self.assertEqual(result.plans[PLAN].state, "unconfigured")
            page = a.text(PLAN)
            self.assertIn(UNCONFIGURED, page)
            self.assertIn(PLAN, page)
            self.assertNotIn("Plan for the crew", page)
            self.assertNotIn("<h2>Unfinished work</h2>", page)
            self.assertEqual(len(re.findall(r"<body[\s>]", page)), 1)
            self.assertIn("<body class='rb'>", page)


class UnavailablePageWearsTheSameFrame(unittest.TestCase):
    """The withheld page (`work_view.unavailable_page`, written by the retention rule when a refresh
    fails and the old content cannot be verified) is the one page a reader can reach with no content:
    it carries the same scoped frame as the full page and every sentence it carried before."""

    def setUp(self):
        self.failure = "the render failed (RuntimeError)"
        self.page = work_view.unavailable_page(C_PLAN, self.failure, work_view.release_repair(C_PLAN))

    def test_it_keeps_every_sentence_and_names_the_failure_and_the_repair(self):
        text = _c_dom(self.page).text()
        self.assertIn("Release page unavailable", text)
        self.assertIn("The last refresh failed and the previous content is withheld", text)
        self.assertIn(f"Failure: {self.failure}", text)
        self.assertIn(f"Repair: python3 vault/tools/tropo-render-roadmap.py --refresh-releases --plan {C_PLAN}", text)
        self.assertIn(C_PLAN, text)
        self.assertEqual(len(_c_dom(self.page).find(role="alert")), 1, "the warning is not an alert")

    def test_it_wears_the_one_scoped_frame_and_is_a_function_of_its_arguments(self):
        self.assertEqual(len(re.findall(r"<body[\s>]", self.page)), 1)
        self.assertIn("<body class='rb'>", self.page, "the withheld page is outside the scoped frame")
        self.assertIn("<link rel='stylesheet' href='../_shared/board.css'>", self.page)
        styles = re.findall(r"<style>(.*?)</style>", self.page, re.S)
        self.assertEqual(len(styles), 1, "the withheld page has no style of its own")
        for selector in _c_css_selectors(styles[0]):
            self.assertRegex(selector, r"^\.rb(?![\w-])", f"a rule not scoped under .rb: {selector}")
        for forbidden in ("%", "<script", "http", "://", "/Users/", "/home/"):
            self.assertNotIn(forbidden, self.page)
        for link in re.findall(r"(?:href|src)='([^']*)'", self.page):
            self.assertTrue(link.startswith("#") or link.startswith("../"), f"not a relative link: {link}")
        self.assertEqual(self.page, work_view.unavailable_page(C_PLAN, self.failure, work_view.release_repair(C_PLAN)))

    def test_it_names_nothing_of_a_withheld_record(self):
        page = work_view.unavailable_page(C_PLAN, "the declared group does not resolve (GROUP_NOT_FOUND)",
                                          work_view.release_repair(C_PLAN))
        self.assertNotIn("<h2>Unfinished work</h2>", page)
        self.assertNotIn("data-rb-item", page)
        self.assertEqual(_c_dom(page).find("li"), [], "a list on a page that holds no content")


# --------------------------------------------------------------------------- #
# The committed samples: `python3 -B <this file> --write-view-samples DIR`.      #
# Each sample is a real page the adapter wrote, in a tree where its relative     #
# links resolve: boards/releases/<plan>.html beside boards/_shared/board.css and #
# a stand-in for every record it links (no front matter: a sample is not a       #
# governed record). `every-state` is drawn from the hand-built model.            #
# --------------------------------------------------------------------------- #
def _c_export(page: str, source: Path | None, dest: Path, uid: str) -> None:
    folder = dest / "boards" / "releases"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{uid}.html").write_text(page, encoding="utf-8")
    shared = dest / "boards" / "_shared"
    shared.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "boards" / "_shared" / "board.css", shared / "board.css")
    # Longest first: a folder link (a run journal) is made by its file's link, never over it.
    for link in sorted(set(re.findall(r"(?:href|src)='([^']*)'", page)), key=lambda text: (-len(text), text)):
        path = link.partition("#")[0]
        if not path or path.endswith("board.css") or (dest / os.path.normpath(
                os.path.join("boards/releases", path))).exists():
            continue
        relative = Path(os.path.normpath(os.path.join("boards/releases", path)))
        if relative.is_absolute() or relative.parts[0] == "..":
            raise AssertionError(f"a sample links outside its tree: {link}")
        target = dest / relative
        original = (source / relative) if source is not None else None
        if original is not None and original.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            for child in sorted(original.iterdir()):
                if child.is_file():
                    shutil.copy2(child, target / child.name)
        elif original is not None and original.is_file() and original.suffix != ".md":
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f"Sample stand-in. In the Studio this link opens {relative.as_posix()}.\n",
                              encoding="utf-8")


def _c_write_samples(out) -> list:
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    notes = []
    with tempfile.TemporaryDirectory(prefix="release-board-samples-") as tmp:
        tmp = Path(tmp).resolve()
        main = _c_real_studio(tmp / "main")
        adapter.refresh_plans(main.root, gesture="samples")
        two = _two_plan_studio(tmp / "two")
        adapter.refresh_plans(two.root, gesture="samples")
        two.edit(M1, "status", "review")
        with mock.patch.object(work_view, "render_page", _Raise()):
            adapter.refresh_after_write(two.root, [M1], gesture="samples-stale")
        held = _authority_studio(tmp / "held")
        adapter.refresh_plans(held.root, gesture="samples")
        held.edit(M1, "extraction_scope", None)       # narrowed below the publication group
        held.freshen(M1)                              # the documented refresh: the page is redrawn, M1 withheld
        lost = _authority_studio(tmp / "lost")
        adapter.refresh_plans(lost.root, gesture="samples")
        lost.edit(M1, "extraction_scope", None)
        adapter.refresh_after_write(lost.root, [M1], gesture="samples-unavailable", index_ok=False)
        _planted(lost.sidecar(PLAN).get("state") == "unavailable", "the sample page did not become unavailable")
        open_ = _authority_studio(tmp / "open")
        open_.definition(declare=False)
        adapter.refresh_plans(open_.root, [PLAN], gesture="samples")
        samples = (
            ("current", main, PLAN, "current: a locked plan with members, placements, a passing receipt, "
                                    "a decision and a history"),
            ("unlocked", main, PLAN_DRAFT, "current: a plan that is not locked, so no frozen membership"),
            ("empty", main, PLAN_EMPTY, "current: a locked plan whose fan-in is empty and nothing is placed"),
            ("shared", main, PLAN_A, "current: two plans declare one version, so its placements belong to neither"),
            ("stale", two, PLAN, "stale: the last render failed; the last verified page, one banner, the repair "
                                 "command"),
            ("withheld-records", held, PLAN, "current: the audience cannot see two of the plan's records; each is a "
                                             "counted placeholder, never named"),
            ("unavailable", lost, PLAN, "unavailable: the index failed after a write narrowed a record; the old "
                                        "content is withheld"),
            ("unconfigured", open_, PLAN, "unconfigured: an installed authority and no declared publication "
                                          "audience"),
        )
        for name, studio, uid, note in samples:
            _c_export(studio.text(uid), studio.root, out / name, uid)
            notes.append((name, uid, note))
        _c_export(work_view.render_page(_c_model(shared=True)), None, out / "every-state", C_PLAN)
        notes.append(("every-state", C_PLAN, "drawn from a hand-built model that carries every state at once "
                                             "(its record links open stand-ins)"))
    rows = "".join(f"<li><a href='{name}/boards/releases/{uid}.html'>{name}</a>: {_c_html.escape(note)}</li>"
                   for name, uid, note in notes)
    (out / "index.html").write_text(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Release page samples</title></head><body>"
        "<h1>Release page samples (f015075f4be2, builder C)</h1><p>Each sample opens by relative link. The pages "
        "are real adapter output for a fixture Studio; the look and the comparison with the v1.101 board are "
        "for Metis and Mike.</p><ul>" + rows + "</ul></body></html>\n", encoding="utf-8")
    return notes


# --------------------------------------------------------------------------- #
# BUILDER C's controls: each mutates the view (lib/work_view.py), never a test.  #
# Run each alone: python3 -B <this file> --control <name>  (exit 1 = CAUGHT).    #
# --------------------------------------------------------------------------- #
_C_AC9 = f"{MODULE}.ReleasePageMeetsTheBenchmark"
_C_REAL = f"{MODULE}.ReleasePageOnARealPlan"

CONTROLS.update({
    # ---- the filters, the states, the evidence ----
    "view-no-filters": dict(
        file="lib/work_view.py",
        old="        body = (_rb_filters(scan) + \"<div class='rb-cards'>\" + \"\".join(",
        new="        body = (\"\" + \"<div class='rb-cards'>\" + \"\".join(",
        tests=[f"{_C_AC9}.test_filters_by_state_and_by_accountable_party_offer_exactly_what_the_records_declare"],
        phrases=["no filter controls"]),
    "view-leaks-a-withheld-title": dict(
        file="lib/work_view.py",
        old=("    if entry.get(\"withheld\"):\n"
             "        pos = f\"<span class='rb-pos'>{_v(entry['position'])}</span>\" if entry.get(\"position\") else \"\"\n"
             "        return _rb_withheld_row(pos)\n"
             "    if entry.get(\"read\") != \"ok\":\n"),
        new="    if entry.get(\"read\") != \"ok\" and not entry.get(\"withheld\"):\n",
        tests=[f"{_C_AC9}.test_a_withheld_record_leaks_nothing_even_when_its_entry_holds_more"],
        phrases=["a withheld record's"]),
    "view-prints-an-absolute-link": dict(
        file="lib/work_view.py",
        old="        return None\n    return text\n\n\ndef _rb_root_href(path):",
        new="        return None\n    return \"" + _USER_ROOT + "/studio/\" + text.replace(\"../\", \"\")\n\n\ndef _rb_root_href(path):",
        tests=[f"{_C_AC9}.test_every_link_is_relative_and_no_machine_path_appears"],
        phrases=["not a relative link"]),
    "view-prints-a-percentage": dict(
        file="lib/work_view.py",
        old="            + fact(len(scan[\"cards\"]), \"Unfinished\", \"Open members and placements, shown first\")",
        new="            + fact(len(scan[\"cards\"]), \"Unfinished\", \"Open members and placements, 40% complete\")",
        tests=[f"{_C_AC9}.test_no_completion_percentage_no_ship_date_and_no_date_the_model_does_not_carry"],
        phrases=["a percent sign"]),
    "view-invents-a-ship-date": dict(
        file="lib/work_view.py",
        old="            \"<p>The checkpoint is the latest dated source this page reads. It is not a forecast.</p>\"",
        new=("            \"<p>The checkpoint is the latest dated source this page reads. It is not a forecast. \"\n"
             "            \"Ships on 2026-12-25.</p>\""),
        tests=[f"{_C_AC9}.test_no_completion_percentage_no_ship_date_and_no_date_the_model_does_not_carry"],
        phrases=["in the visible text"]),
    "view-month-off-by-one": dict(
        file="lib/work_view.py",
        old="_RB_MONTHS[int(month) - 1]", new="_RB_MONTHS[int(month) - 2]",
        tests=[f"{_C_AC9}.test_no_completion_percentage_no_ship_date_and_no_date_the_model_does_not_carry"],
        phrases=["the page shows a date its model does not carry"]),
    "view-second-body-tag": dict(
        file="lib/work_view.py",
        old="              + \"<p class='rb-closing'>TROPO / RELEASE PAGE</p></footer>\")",
        new="              + \"<p class='rb-closing'>TROPO / RELEASE PAGE</p></footer><body>\")",
        tests=[f"{_C_AC9}.test_one_body_tag_a_root_class_and_the_relative_stylesheet"],
        phrases=["the publisher's banner needs one body tag"]),
    "view-drops-the-next-actions-section": dict(
        file="lib/work_view.py",
        old="            + _rb_next(model, scan) + _rb_decisions(model, scan) + _rb_evidence(model, scan)",
        new="            + _rb_decisions(model, scan) + _rb_evidence(model, scan)",
        tests=[f"{_C_AC9}.test_the_sections_come_in_the_shipped_definitions_order"],
        phrases=["the sections are not the definition's, in its order"]),
    "view-reads-the-clock": dict(
        file="lib/work_view.py",
        old="def _rb_time(raw) -> str:\n    text = str(raw or \"\").strip()\n",
        new="def _rb_time(raw) -> str:\n    _dt.datetime.now(_dt.timezone.utc)\n    text = str(raw or \"\").strip()\n",
        tests=[f"{_C_AC9}.test_the_bytes_are_a_function_of_the_model"],
        phrases=["the view read the wall clock"]),
    "view-infers-an-owner": dict(
        file="lib/work_view.py",
        old=" or \"<span><b>Owner</b> not declared</span>\"",
        new=(" or \"<span><b>Owner</b> not declared</span>"
             "<span><b>Plan owner</b> <code>argus-a209</code></span>\""),
        tests=[f"{_C_AC9}.test_no_party_is_invented_and_none_is_declared_as_such"],
        phrases=["was attached to a record that declares no owner"]),
    "view-source-status-reads-as-acceptance": dict(
        file="lib/work_view.py",
        old="    return _RB_EVIDENCE_WORDS.get((evidence or {}).get(\"state\"), (EVIDENCE_NOT_ESTABLISHED, \"rb-warn\"))",
        new=("    return _RB_EVIDENCE_WORDS.get((evidence or {}).get(\"state\"),\n"
             "                                  (\"evidence: verification receipt passed\", \"\"))"),
        tests=[f"{_C_AC9}.test_a_source_status_is_never_shown_as_acceptance"],
        phrases=["'evidence not established' not found in"]),
    "view-evidence-outside-details": dict(
        file="lib/work_view.py",
        old="            f\"<details class='rb-evidence' data-rb-group><summary><span>{len(members)} item\"",
        new="            f\"<div class='rb-evidence' data-rb-group><summary><span>{len(members)} item\"",
        tests=[f"{_C_AC9}.test_each_evidence_block_is_inside_a_details_and_its_links_open_the_artifacts"],
        phrases=["an evidence block is outside a <details>"]),
    "view-hides-content-without-javascript": dict(
        file="lib/work_view.py",
        old="            f\"<details class='rb-evidence' data-rb-group><summary><span>{len(members)} item\"",
        new="            f\"<details class='rb-evidence' data-rb-group hidden><summary><span>{len(members)} item\"",
        tests=[f"{_C_AC9}.test_every_section_and_detail_reads_without_javascript"],
        phrases=["content hidden without JavaScript"]),
    "view-unresolved-member-dropped": dict(
        file="lib/work_view.py",
        old="    if entry.get(\"read\") != \"ok\":\n        return _rb_unresolved_row(entry)\n    uid = entry.get(\"uid\")",
        new="    if entry.get(\"read\") != \"ok\":\n        return \"\"\n    uid = entry.get(\"uid\")",
        tests=[f"{_C_AC9}.test_every_honest_state_is_shown_as_a_state_never_an_empty_success"],
        phrases=["'record does not resolve' not found in"]),
    "view-gaps-silent": dict(
        file="lib/work_view.py",
        old="+ \"</ul></div>\") if gaps else \"\"",
        new="+ \"</ul></div>\") if False else \"\"",
        tests=[f"{_C_AC9}.test_what_the_page_does_not_know_is_listed_up_front"],
        phrases=["no panel names what this page does not know"]),
    # ---- the order, the populations, the checkpoint ----
    "view-cards-in-reverse": dict(
        file="lib/work_view.py",
        old="\"\".join(_rb_card(uid, scan) for uid in scan[\"cards\"])",
        new="\"\".join(_rb_card(uid, scan) for uid in reversed(scan[\"cards\"]))",
        tests=[f"{_C_AC9}.test_the_unfinished_work_is_cards_for_the_open_members_then_the_placements_in_plan_order"],
        phrases=["the cards are not the open members then the placements in plan order"]),
    "view-shared-placements-become-cards": dict(
        file="lib/work_view.py",
        old="    cards = [uid for uid in (model.get(\"unfinished\") or []) if uid in own_ok]",
        new="    cards = [uid for uid in (model.get(\"unfinished\") or [])]",
        tests=[f"{_C_AC9}.test_the_unfinished_work_is_cards_for_the_open_members_then_the_placements_in_plan_order"],
        phrases=["a placement no plan owns became this plan's unfinished work"]),
    "view-checkpoint-without-a-time-element": dict(
        file="lib/work_view.py",
        old="    stamp = _rb_time(checkpoint) if checkpoint else \"none: no dated source\"",
        new="    stamp = _rb_when(checkpoint) if checkpoint else \"none: no dated source\"",
        tests=[f"{_C_AC9}.test_one_dated_checkpoint_comes_before_the_unfinished_work"],
        phrases=["the checkpoint line carries no machine-readable time"]),
    # ---- links and anchors ----
    "view-root-prefix-dropped": dict(
        file="lib/work_view.py",
        old="    return RELEASE_ROOT_PREFIX + text", new="    return text",
        tests=[f"{_C_AC9}.test_every_link_is_relative_and_no_machine_path_appears"],
        phrases=["not a relative link"]),
    "view-root-prefix-dropped-real": dict(
        file="lib/work_view.py",
        old="    return RELEASE_ROOT_PREFIX + text", new="    return text",
        tests=[f"{_C_REAL}.test_every_link_resolves_to_a_real_file_and_every_anchor_to_an_id"],
        phrases=["a link does not resolve"]),
    "view-anchor-without-target": dict(
        file="lib/work_view.py",
        old="    parts = [f\"<article class='rb-card' id='i-{_v(uid)}' {_rb_attrs(item)}>\",",
        new="    parts = [f\"<article class='rb-card' id='card-{_v(uid)}' {_rb_attrs(item)}>\",",
        tests=[f"{_C_AC9}.test_every_in_page_anchor_has_a_target"],
        phrases=["has no target"]),
    # ---- styling without moving other boards, offline, progressive ----
    "view-unscoped-rule": dict(
        file="lib/work_view.py",
        old=".rb .rb-skip:focus{top:10px}", new=".rb-skip:focus{top:10px}",
        tests=[f"{_C_AC9}.test_the_style_is_inline_scoped_under_one_root_class_and_offline"],
        phrases=["a rule not scoped under .rb"]),
    "view-no-print-layout": dict(
        file="lib/work_view.py",
        old="@media print{.rb{background:#fff;", new="@media screen{.rb{background:#fff;",
        tests=[f"{_C_AC9}.test_the_style_is_inline_scoped_under_one_root_class_and_offline"],
        phrases=["no print layout"]),
    "view-no-narrow-layout": dict(
        file="lib/work_view.py",
        old="@media(max-width:760px){.rb .rb-barin{", new="@media(min-width:9999px){.rb .rb-barin{",
        tests=[f"{_C_AC9}.test_the_style_is_inline_scoped_under_one_root_class_and_offline"],
        phrases=["no narrow-screen layout"]),
    "view-script-fetches": dict(
        file="lib/work_view.py",
        old="(()=>{\nconst $=(s,r)=>Array.from(",
        new="(()=>{\nfetch('https://example.org/x');\nconst $=(s,r)=>Array.from(",
        tests=[f"{_C_AC9}.test_the_script_is_inline_progressive_and_reaches_no_network"],
        phrases=["in the script"]),
    "view-unavailable-page-unframed": dict(
        file="lib/work_view.py",
        old=("                     \"<footer class='rb-foot'><p class='rb-closing'>TROPO / RELEASE PAGE</p></footer>\",\n"
             "                     script=False)"),
        new=("                     \"<footer class='rb-foot'><p class='rb-closing'>TROPO / RELEASE PAGE</p></footer>\",\n"
             "                     script=False).replace(\"<body class='rb'>\", \"<body>\")"),
        tests=[f"{MODULE}.UnavailablePageWearsTheSameFrame.test_it_wears_the_one_scoped_frame_and_is_a_function_of_its_arguments"],
        phrases=["the withheld page is outside the scoped frame"]),
})


# --------------------------------------------------------------------------- #
# Round 2: the controls for Talos's four surviving mutants (MC3, MC4, MC7, MC8)  #
# and the planned-work fact beside them. Each is the same mutation as his.       #
# --------------------------------------------------------------------------- #
CONTROLS.update({
    "view-unfinished-count-counts-members": dict(                                   # MC3
        file="lib/work_view.py",
        old="fact(len(scan[\"cards\"]), \"Unfinished\"",
        new="fact(len(scan[\"members\"]), \"Unfinished\"",
        tests=[f"{_C_AC9}.test_the_unfinished_count_is_the_cards_shown_not_the_members"],
        phrases=["the Unfinished fact is not the number of unfinished cards"]),
    "view-decisions-count-includes-withheld": dict(                                 # MC4
        file="lib/work_view.py",
        old=("    decisions = [d for d in scan[\"decisions\"] if not d.get(\"withheld\")]\n"
             "    state = frozen.get(\"state\")"),
        new="    decisions = list(scan[\"decisions\"])\n    state = frozen.get(\"state\")",
        tests=[f"{_C_AC9}.test_the_decisions_count_is_the_decisions_the_page_shows_never_the_hidden_ones"],
        phrases=["the Decisions fact counts decisions the page does not show"]),
    "view-builder-reads-as-owner": dict(                                            # MC7
        file="lib/work_view.py",
        old="parts.append(f\" · builder (roadmap row) {_v(item['builder'])}\")",
        new="parts.append(f\" · owner {_v(item['builder'])}\")",
        tests=[f"{_C_AC9}.test_a_roadmap_builder_is_a_builder_never_an_owner_or_an_accountable_party"],
        phrases=["the builder is not shown under its own label"]),
    "view-unlocked-fact-reads-empty": dict(                                         # MC8
        file="lib/work_view.py",
        old="big, note = \"not locked\", PLAN_NOT_LOCKED",
        new="big, note = \"empty\", EMPTY_FAN_IN",
        tests=[f"{_C_AC9}.test_the_frozen_membership_fact_says_its_own_words_for_each_frozen_state"],
        phrases=["('empty', 'fan-in is empty: the locked plan names no member') != ('not locked'"]),
    "view-unknown-placements-read-none": dict(
        file="lib/work_view.py",
        old="(\"shared\" if pstate == \"shared\" else \"none\" if pstate == \"none\" else \"unknown\")",
        new="(\"shared\" if pstate == \"shared\" else \"none\")",
        tests=[f"{_C_AC9}.test_the_planned_work_fact_says_its_own_words_for_each_planned_state"],
        phrases=["('none', 'the plan declares no release_version') != ('unknown'"]),
})


# =========================================================================== #
# ROUND 9 (builder A, Talos T110; Argus A212's AC10 ruling, as amended): ONE   #
# relation rule, `relation_rule`, decides which plans a written record reaches #
# for BOTH paths. The cheap path evaluates it on cheap inputs: plans and the   #
# roadmap FOUND from the index files (a byte filter) and from the plan-home    #
# listing compared with them, and ASSERTED from source with the full           #
# computation's own reader; a touched record is always read from source.       #
# =========================================================================== #
from lib import roadmap as _r9_rm  # noqa: E402

R9_P1, R9_P2, R9_P3, R9_RM = "9a0f0001", "9a0f0002", "9a0f0003", "0ad0f001"
R9_X, R9_Y, R9_Z, R9_HUB, R9_GOV = "3e3f0001", "3e3f0002", "3e3f0003", "8d0f0001", "a0e0f001"
R9_NEWPLAN, R9_NEWM, R9_RETYPED, R9_RETYPED2 = "9a0f0004", "3e3f0004", "a0e0f002", "a0e0f004"
R9_ROGUE, R9_ROGUE_M, R9_RM2 = "a0e0f003", "3e3f0005", "0ad0f002"


def _r9_plan(uid, version=None, members=None, read="ok", **extra) -> dict:
    """A plan record as `work_view.release_plan_records` returns one."""
    front = {"uid": uid, "type": "release-plan", **extra}
    if version is not None:
        front["release_version"] = version
    if members is not None:
        front["dev_spec_uids"] = list(members)
    return {"uid": uid, "path": None, "front": front if read == "ok" else {}, "read": read}


def _r9_selection(uid, rows) -> types.SimpleNamespace:
    """A roadmap selection as `lib/roadmap.select_active_roadmap` returns one (only what the rule reads)."""
    rows = [types.SimpleNamespace(record=record, normalized_release=_r9_rm.normalize_release(release)[0])
            for record, release in rows]
    roadmap = types.SimpleNamespace(uid=uid, rows=rows) if uid else None
    return types.SimpleNamespace(roadmap=roadmap, unreadable=[], others=[], warnings=[])


def _r9_fact(refs=(), tokens=(), every=False, unreadable=False) -> dict:
    """A touched record as the one record reader reports it: its refs, or (front matter that cannot be read)
    the uid tokens of the plan-home files that carry it, and whether it may reach every page."""
    return {"path": None, "type": "", "refs": None if unreadable else set(refs), "tokens": set(tokens),
            "every": every}


class TheRelationRuleIsOneFunction(unittest.TestCase):
    """Round 9: `relation_rule` alone decides which plans a written record reaches, as a pure function of plain
    data: the plan records, the roadmap selection, the touched records' facts, the former releases and the
    pages' sidecars. One test per case it carries, so a control that removes the case turns its test red."""

    def rule(self, touched, plans, *, roadmap=None, records=None, former=(), sidecars=None):
        fn = getattr(adapter, "relation_rule", None)
        self.assertTrue(callable(fn), "the adapter has no shared relation rule (relation_rule)")
        records = records if records is not None else {uid: _r9_fact() for uid in touched}
        roadmap = roadmap if roadmap is not None else _r9_selection(None, [])
        return fn(list(touched), list(former), plans, roadmap, records, sidecars or {})

    def test_the_record_is_the_plan(self):
        plans = [_r9_plan(R9_P1, "1.1.0"), _r9_plan(R9_P2, "2.0.0")]
        self.assertEqual(self.rule([R9_P1], plans), ({R9_P1}, False), "a touched plan did not reach its own page")

    def test_a_touched_plan_with_no_version_and_no_sidecar_reaches_its_own_page(self):
        # The case test_the_record_is_the_plan cannot see: a plan with a version also reaches itself through the version
        # loop (round 7 (a)), and a plan whose page already lists it reaches itself through its sidecar. A newly born
        # plan with NO version and no sidecar has neither, so only the rule's own "a touched plan is affected" line
        # selects it. T111, Metis decision 1 of board-verification-decisions-1438 (the control was MISSED at 85c9f51c4).
        plans = [_r9_plan(R9_P1), _r9_plan(R9_P2, "2.0.0")]
        self.assertEqual(self.rule([R9_P1], plans), ({R9_P1}, False),
                         "a touched plan with no version and no sidecar did not reach its own page")

    def test_a_touched_plan_reaches_every_plan_declaring_its_version(self):              # round 7 (a)
        plans = [_r9_plan(R9_P1, "1.1.0"), _r9_plan(R9_P2, "v1.1"), _r9_plan(R9_P3, "2.0.0")]
        self.assertEqual(self.rule([R9_P1], plans)[0], {R9_P1, R9_P2},
                         "a touched plan did not reach the plans that declare its version")

    def test_the_active_roadmap_reaches_every_plan_with_a_version(self):                 # round 7 (b)
        plans = [_r9_plan(R9_P1, "1.1.0"), _r9_plan(R9_P2, "2.0.0"), _r9_plan(R9_P3)]
        self.assertEqual(self.rule([R9_RM], plans, roadmap=_r9_selection(R9_RM, []))[0], {R9_P1, R9_P2},
                         "a touch of the active roadmap did not reach every plan with a version")

    def test_a_declared_or_frozen_member(self):
        plans = [_r9_plan(R9_P1, "1.1.0", [R9_X]), _r9_plan(R9_P2, "2.0.0", [f"'{R9_X}'"], status="locked"),
                 _r9_plan(R9_P3, "3.0.0", [R9_Y])]
        self.assertEqual(self.rule([R9_X], plans)[0], {R9_P1, R9_P2},
                         "a declared or frozen member did not reach its plan")

    def test_a_roadmap_row_places_it_on_a_plans_version(self):
        plans = [_r9_plan(R9_P1, "1.1.0"), _r9_plan(R9_P2, "2.0.0")]
        self.assertEqual(self.rule([R9_X], plans, roadmap=_r9_selection(R9_RM, [(R9_X, "v1.1")]))[0], {R9_P1},
                         "a roadmap row did not place the record on its plan's version")

    def test_a_former_release_reaches_every_plan_of_that_version(self):
        plans = [_r9_plan(R9_P1, "1.1.0"), _r9_plan(R9_P2, "1.1.0"), _r9_plan(R9_P3, "2.0.0")]
        self.assertEqual(self.rule([R9_Y], plans, former=["v1.1"])[0], {R9_P1, R9_P2},
                         "a former release did not reach the plans of that version")

    def test_refs_hit_a_plan_a_member_or_a_placed_row(self):
        plans = [_r9_plan(R9_P1, "1.1.0"), _r9_plan(R9_P2, "2.0.0", [R9_X]), _r9_plan(R9_P3, "3.0.0")]
        roadmap = _r9_selection(R9_RM, [(R9_Z, "3.0.0")])
        for refs, expected in (([R9_P1], {R9_P1}), ([R9_X], {R9_P2}), ([R9_Z], {R9_P3})):
            with self.subTest(refs=refs):
                self.assertEqual(self.rule([R9_Y], plans, roadmap=roadmap, records={R9_Y: _r9_fact(refs=refs)})[0],
                                 expected, "a record's refs did not reach the plan they name")

    def test_a_page_that_lists_the_record(self):
        plans = [_r9_plan(R9_P1, "1.1.0"), _r9_plan(R9_P2, "2.0.0"), _r9_plan(R9_P3, "3.0.0")]
        sidecars = {R9_P1: {"contributors": [R9_Y]}, R9_P2: {"withheld": [adapter._hash_uid(R9_P2, R9_Y)]},
                    R9_P3: {"contributors": [R9_X]}}
        self.assertEqual(self.rule([R9_Y], plans, sidecars=sidecars)[0], {R9_P1, R9_P2},
                         "a page that lists the record was not reached")

    def test_front_matter_that_cannot_be_read_is_bounded_by_its_uid_tokens(self):
        plans = [_r9_plan(R9_P1, "1.1.0"), _r9_plan(R9_P2, "2.0.0", [R9_X])]
        self.assertEqual(self.rule([R9_Y], plans, records={R9_Y: _r9_fact(tokens=[R9_X, R9_HUB], unreadable=True)}),
                         ({R9_P2}, False), "an unreadable record's own uid tokens did not bound what it reaches")
        self.assertTrue(self.rule([R9_Y], plans, records={R9_Y: _r9_fact(unreadable=True, every=True)})[1],
                        "a record that may reach every page was not uncertain")

    def test_nothing_else_relates(self):
        """The fields no page reads relate nothing: the round-8 partition's selected-empty class."""
        plans = [_r9_plan(R9_P1, "1.1.0", [R9_X], capabilities_touched=[R9_HUB], governed_by=R9_HUB, refs=[R9_HUB])]
        self.assertEqual(self.rule([R9_GOV], plans, records={R9_GOV: _r9_fact(refs=[])}), (set(), False),
                         "the rule related a record through a field no page reads")
        self.assertEqual(self.rule([R9_HUB], plans), (set(), False),
                         "the rule related a uid a plan names only outside its members")

    def test_an_unreadable_plan_is_reached_only_by_a_touch_of_itself(self):
        plans = [_r9_plan(R9_P1, read="unreadable"), _r9_plan(R9_P2, "2.0.0")]
        self.assertEqual(self.rule([R9_X], plans), (set(), False))
        self.assertEqual(self.rule([R9_P1], plans)[0], {R9_P1}, "a touch of an unreadable plan did not reach its page")

    def test_no_roadmap_selection_is_uncertain(self):
        fn = getattr(adapter, "relation_rule", None)
        self.assertTrue(callable(fn), "the adapter has no shared relation rule (relation_rule)")
        self.assertTrue(fn([R9_X], [], [_r9_plan(R9_P1, "1.1.0")], None, {R9_X: _r9_fact()}, {})[1],
                        "a call with no roadmap selection was not uncertain")

    def test_the_rule_reads_nothing(self):
        """A pure function: no file is opened, listed or stat'ed while it decides."""
        plans = [_r9_plan(R9_P1, "1.1.0", [R9_X]), _r9_plan(R9_P2, "2.0.0")]
        expected = self.rule([R9_X, R9_Y], plans, roadmap=_r9_selection(R9_RM, [(R9_Y, "2.0.0")]))
        with mock.patch("builtins.open", side_effect=AssertionError("the rule opened a file")), \
                mock.patch.object(os, "listdir", side_effect=AssertionError("the rule listed a folder")), \
                mock.patch.object(os, "stat", side_effect=AssertionError("the rule stat'ed a file")):
            again = self.rule([R9_X, R9_Y], plans, roadmap=_r9_selection(R9_RM, [(R9_Y, "2.0.0")]))
        self.assertEqual(again, expected)
        self.assertEqual(expected, ({R9_P1, R9_P2}, False))


class OneRuleDecidesBothPaths(unittest.TestCase):
    """Round 9 on the two-plan fixture: the cheap path and the full computation decide by the same function, so
    a record the rule relates to nothing never pays for the full computation, and a record it relates to
    always does."""

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-r9-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _byte_studio(self._tmp)
        first = adapter.refresh_plans(self.s.root, gesture="fixture")
        _planted(first.written == [PLAN, PLAN2], f"the first refresh wrote {first.written}")

    def cheap(self, uid, former=()):
        """The cheap path's answer, asked as `_run` asks it."""
        return adapter._quick_unaffected(self.s.root, [uid], list(former), adapter._sidecars(self.s.root))

    def touch(self, uid, **kwargs):
        with _Watched() as watched:
            result = adapter.refresh_after_write(self.s.root, [uid], gesture="r9", **kwargs)
        self.assertIsNone(result.error, f"the adapter failed: {result.error}")
        return result, watched

    def test_one_change_to_the_shared_rule_changes_both_paths(self):
        rule = getattr(adapter, "relation_rule", None)
        self.assertTrue(callable(rule), "the adapter has no shared relation rule (relation_rule)")
        _planted(self.cheap(UNRELATED), "the unrelated record does not take the cheap path to begin with")

        def widened(touched, former, plans, roadmap, records, sidecars):
            affected, uncertain = rule(touched, former, plans, roadmap, records, sidecars)
            return (affected | {PLAN} if UNRELATED in touched else affected), uncertain

        with mock.patch.object(adapter, "relation_rule", widened):
            cheap = self.cheap(UNRELATED)
            _result, watched = self.touch(UNRELATED)
        self.assertFalse(cheap, "the cheap path did not decide by the shared relation rule (single source)")
        self.assertEqual(watched.rendered, [PLAN], "the full computation did not decide by the shared relation rule")

    def test_records_the_rule_relates_to_nothing_take_the_cheap_path(self):
        """The 150 ms population (Argus A212): the rule selects no plan. In small, the round-8 partition's
        selected-empty class: a uid a plan names in a field no page reads (here `capabilities_touched`, carried
        by the record as `governed_by`), `member_of`, and a body link to the plan. Each made the old wide
        prefilter call the record named and pay the full computation."""
        self.s.write(PLAN, type="release-plan", title="Plan one", status="design", state="active",
                     release_version="1.103.0", dev_spec_uids=[M1, M2], capabilities_touched=[R9_HUB],
                     modified="2026-10-03")
        self.s.write(R9_GOV, type="note", title="Governed by the hub", state="active", governed_by=R9_HUB,
                     modified="2026-10-03")
        for uid in (PLAN, R9_GOV):
            self.s.freshen(uid)
        _planted(adapter.refresh_plans(self.s.root, [PLAN], gesture="fixture").plans[PLAN].state == "current",
                 "plan one is not current")
        for uid in (R9_GOV, NOTE_MO, LINKER):
            with self.subTest(uid=uid):
                result, watched = self.touch(uid)
                self.assertEqual((watched.full, result.plans), (0, {}),
                                 "a record the relation rule relates to nothing ran the full computation")

    def test_a_record_a_page_lists_runs_the_full_computation(self):
        _planted(DEP_X in (self.s.sidecar(PLAN).get("contributors") or []), "the page does not list the dependency")
        _result, watched = self.touch(DEP_X)
        self.assertIn(PLAN, watched.rendered, "a record a page lists did not reach that page")

    def test_two_roadmaps_that_both_parse_are_doubt(self):
        self.s.path(R9_RM2).write_text(
            f"---\nuid: '{R9_RM2}'\ntype: roadmap\ntitle: A second active roadmap\nstatus: active\nstate: active\n"
            "modified: '2026-10-03'\nreleases:\n  - version: '1.103.0'\nrows: []\n---\n\nA second roadmap.\n",
            encoding="utf-8")
        self.s.freshen(R9_RM2)
        _planted(len(_r9_rm.find_roadmap_sources(self.s.root)) == 2, "the fixture has not two active roadmaps")
        _result, watched = self.touch(UNRELATED)
        self.assertGreater(watched.full, 0, "two roadmaps that both parse were not doubt")

    def test_a_touched_release_page_definition_is_doubt_that_reaches_every_page(self):
        self.s.definition()
        self.s.freshen(DEFINITION)
        _result, watched = self.touch(DEFINITION)
        self.assertGreater(watched.full, 0, "a touched release-page definition was not doubt")
        self.assertEqual(sorted(watched.rendered), [PLAN, PLAN2], "a touched definition did not reach every page")

    def test_no_index_file_means_the_full_computation_runs(self):
        (self.s.root / "vault" / "00-index.jsonl").unlink()
        _result, watched = self.touch(UNRELATED)
        self.assertGreater(watched.full, 0, "with no index file to find plans in, the cheap path still answered")


class PlansAreFoundInTheIndexAndAssertedFromSource(unittest.TestCase):
    """Round 9 (Argus A212, as amended): the index FINDS plans (a byte filter over its JSON-lines files), the
    plan-home listing compared with the index finds what it does not know, and every plan, the roadmap and
    the touched record are ASSERTED from source. The residual is disclosed: an UNTOUCHED record raw-edited
    into a plan with no index refresh is not found until a refresh; it fails toward a missing or stale page,
    never a wrong write, and the repair recovers it."""

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-r9-index-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _byte_studio(self._tmp)
        first = adapter.refresh_plans(self.s.root, gesture="fixture")
        _planted(first.written == [PLAN, PLAN2], f"the first refresh wrote {first.written}")

    def test_the_index_byte_filter_reads_what_a_json_parse_reads(self):
        view = getattr(adapter, "_IndexView", None)
        self.assertTrue(callable(view), "the adapter has no index byte filter (_IndexView)")
        with mock.patch.object(adapter, "_sqlite_unusable", lambda root: "the byte filter is under test"):      # the SCAN, whatever the image holds
            found = view(self.s.root)
        lines = [line for name in adapter._INDEX_FILES if (self.s.root / name).is_file()
                 for line in (self.s.root / name).read_text(encoding="utf-8").splitlines() if line.strip()]
        rows = [json.loads(line) for line in lines]
        _planted(any(row.get("type") == "release-plan" for row in rows), "the fixture index has no plan row")
        self.assertEqual(found.paths, {row["path"] for row in rows if row.get("path")},
                         "the byte filter's paths differ from the index rows' paths")
        for kind in ("release-plan", "roadmap"):
            with self.subTest(kind=kind):
                self.assertEqual(sorted(found.by_type.get(kind, [])),
                                 sorted(row["path"] for row in rows if row.get("type") == kind),
                                 "the byte filter's rows of a type differ from the index rows of that type")
                self.assertEqual(sorted(found.mentioning.get(kind, [])),
                                 sorted(row["path"] for row, line in zip(rows, lines) if kind in line),
                                 "the byte filter's rows that mention a word differ from the index rows that do")

    def test_an_unindexed_plan_is_found_through_the_listing(self):
        self.s.write(R9_NEWM, type="task", title="A member of a plan the index does not know", status="active",
                     state="active", modified="2026-10-03")
        self.s.write(R9_NEWPLAN, type="release-plan", title="A plan written after the index", status="design",
                     state="active", release_version="1.200.0", dev_spec_uids=[R9_NEWM], modified="2026-10-03")
        _planted(self.s.indexed(R9_NEWPLAN) is None, "the new plan is indexed")
        with _Watched() as watched:
            adapter.refresh_after_write(self.s.root, [R9_NEWM], gesture="r9")
        self.assertIn(R9_NEWPLAN, watched.rendered, "a plan the index does not know was not found through the listing")

    def test_a_touched_record_retyped_into_a_plan_is_found_under_a_stale_index(self):
        self.s.write(R9_RETYPED, type="note", title="A note about to become a plan", state="active",
                     modified="2026-10-03")
        self.s.freshen(R9_RETYPED)
        self.s.write(R9_RETYPED, type="release-plan", title="A note retyped into a plan", status="design",
                     state="active", release_version="1.300.0", dev_spec_uids=[], modified="2026-10-04")
        _planted((self.s.indexed(R9_RETYPED) or {}).get("type") == "note", "the index row was refreshed")
        result = adapter.refresh_after_write(self.s.root, [R9_RETYPED], gesture="raw-edit")
        self.assertIn(R9_RETYPED, result.written, "a touched record retyped into a plan got no page")

    def test_the_repair_finds_a_plan_retyped_under_a_stale_index(self):
        self.s.write(R9_RETYPED2, type="note", title="Another note about to become a plan", state="active",
                     modified="2026-10-03")
        self.s.freshen(R9_RETYPED2)
        self.s.write(R9_RETYPED2, type="release-plan", title="Retyped, then repaired", status="design",
                     state="active", release_version="1.301.0", dev_spec_uids=[], modified="2026-10-04")
        _planted((self.s.indexed(R9_RETYPED2) or {}).get("type") == "note", "the index row was refreshed")
        repair = adapter.refresh_plans(self.s.root, gesture="repair")
        self.assertIn(R9_RETYPED2, repair.written, "the repair did not find a plan retyped under a stale index")

    def test_the_residual_fails_toward_a_missing_page_and_the_repair_recovers_it(self):
        """The disclosed residual: an UNTOUCHED record already indexed as another type and raw-edited into a
        release plan. A call that touches only its member may not find it until the index is refreshed; what
        it writes is never a wrong page, and the repair finds the plan."""
        self.s.write(R9_ROGUE_M, type="task", title="Named only by a plan the index has not seen", status="active",
                     state="active", modified="2026-10-03")
        self.s.write(R9_ROGUE, type="note", title="A note about to become a plan", state="active",
                     modified="2026-10-03")
        for uid in (R9_ROGUE_M, R9_ROGUE):
            self.s.freshen(uid)
        self.s.write(R9_ROGUE, type="release-plan", title="Retyped, never touched", status="design", state="active",
                     release_version="1.400.0", dev_spec_uids=[R9_ROGUE_M], modified="2026-10-04")
        result = adapter.refresh_after_write(self.s.root, [R9_ROGUE_M], gesture="r9")
        self.assertLessEqual(set(result.written), {R9_ROGUE}, "the residual wrote a page that is not the plan's own")
        repair = adapter.refresh_plans(self.s.root, gesture="repair")
        self.assertTrue(self.s.page(R9_ROGUE).is_file() and R9_ROGUE in repair.plans,
                        "the repair did not recover the residual's page")


class TheCheapFinderReadsWhatTheFullComputationReads(unittest.TestCase):
    """Round 9, the brief's watched risk. The cheap path finds plans and the roadmap by other means (the index
    and the listing) but asserts them with the full computation's own per-file rule and parser, and derives
    each plan's version and members exactly as `work_view` does. Pinned here on every plan shape the fixture
    can write, found through the index and through the listing alone."""

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-r9-readers-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        s = self.s = ReleaseStudio(self._tmp)
        files, archive = s.root / "vault" / "files", s.root / "vault" / "archive"
        archive.mkdir(parents=True, exist_ok=True)
        raw = {
            "9a0f1001.md": "---\nuid: '9a0f1001'\ntype: 'release-plan'\ntitle: \"Quoted values\"\nrelease_version: \"1.10.0\"\n"
                           "dev_spec_uids:\n  # the first member\n  - '3e3f1001'\n  - \"3e3f1002\"  # the second\n  - 3e3f1003\n---\n\nBody.\n",
            "9a0f1002.md": "---\nuid: 9a0f1002\ntype: release-plan\ntitle: Flow list\nrelease_version: v1.11\n"
                           "dev_spec_uids: [3e3f1004, '3e3f1005']\n---\n\nBody.\n",
            "9a0f1003.md": "---\nuid: 9a0f1003\ntype: release-plan\ntitle: No version\ndev_spec_uids:\n  - 3e3f1006\n---\n\n",
            "9a0f1004.md": "---\nuid: 9a0f1004\ntype: release-plan\ntitle: Unquoted float version\nrelease_version: 1.10\n"
                           "dev_spec_uids: []\n---\n\n",
            "9a0f1005.md": "---\nuid: 9a0f1005\ntype: release-plan\ntitle: Broken YAML\nrelease_version: '1.12.0'\n"
                           "dev_spec_uids: [unclosed\n---\n\n",
            "9a0f1007.md": "---\nuid: 9a0f1007\ntype: release-plan\ntitle: Locked, manifest missing\nstatus: locked\n"
                           "release_version: '1.14.0'\nfan_in_digest: 'abc'\nfan_in_manifest_ref: vault/pipeline-runs/none/fan-in.json\n"
                           "dev_spec_uids:\n  - 3e3f1007\n---\n\n",
            "9a0f1008.md": "---\nuid: 9a0f1008\ntype: release-plan\ntitle: Locked, empty fan-in\nstatus: locked\n"
                           "release_version: '1.15.0'\ndev_spec_uids: []\n---\n\n",
            "a-friendly-named-plan.md": "---\nuid: 9a0f1009\ntype: release-plan\ntitle: Named by its slug\n"
                                        "release_version: '1.16.0'\ndev_spec_uids: [3e3f1008]\n---\n\n",
            "a0e0f101.md": "---\nuid: a0e0f101\ntype: note\ntitle: Mentions release-plan and type: roadmap\n---\n\n"
                           "type: release-plan\n",
            "9a0f100a.md": "---\nuid: 9a0f100a\ntype: release-plan\ntitle: Members as a scalar\nrelease_version: '1.17.0'\n"
                           "dev_spec_uids: 3e3f1009\n---\n\n",
            "0ad0f101.md": "---\nuid: 0ad0f101\ntype: roadmap\ntitle: The active roadmap\nstate: active\n"
                           "releases:\n  - version: '1.10.0'\nrows:\n  - record: '3e3f100a'\n    release: '1.10.0'\n---\n\n",
            "0ad0f102.md": "---\nuid: 0ad0f102\ntype: roadmap\ntitle: An archived roadmap\nstate: archived\nrows: []\n---\n\n",
            "0ad0f103.md": "---\nuid: 0ad0f103\ntype: roadmap\ntitle: A roadmap whose YAML is broken\nrows: [unclosed\n---\n\n",
            "0ad0f104.md": "---\nuid: 0ad0f104\ntype: \"roadmap\"\ntitle: A quoted type\nstate: active\nrows: []\n---\n\n",
        }
        for name, text in raw.items():
            (files / name).write_text(text, encoding="utf-8")
        (archive / "9a0f100b.md").write_text(
            "---\nuid: 9a0f100b\ntype: release-plan\ntitle: Archived plan\nstate: archived\nrelease_version: '1.18.0'\n"
            "dev_spec_uids: [3e3f100b]\n---\n\n", encoding="utf-8")
        s.build_index()
        # Written after the index: a full rebuild refuses a file whose front matter never closes, so the index
        # cannot know it; the listing finds it, and the per-file rule must agree it is not a plan.
        (files / "9a0f1006.md").write_text(
            "---\nuid: 9a0f1006\ntype: release-plan\ntitle: Never closes\nrelease_version: '1.13.0'\n", encoding="utf-8")

    def found(self, *, listing_only=False):
        finder, view = getattr(adapter, "_found_plans", None), getattr(adapter, "_IndexView", None)
        self.assertTrue(callable(finder) and callable(view), "the adapter has no index-and-listing plan finder")
        index = view(self.s.root)
        if listing_only:                    # as if the index knew nothing: every plan-home file is read
            index.paths, index.by_type, index.mentioning = set(), {}, {}
        return finder(self.s.root, index, [])

    @staticmethod
    def shape(records):
        return sorted((r["uid"], str(r["path"]), r["read"], json.dumps(r["front"], sort_keys=True, default=str))
                      for r in records)

    def test_the_plans_found_are_the_plans_release_plan_records_reads(self):
        truth = self.shape(work_view.release_plan_records(self.s.root))
        _planted(len(truth) >= 10, f"the fixture has too few plans: {truth}")
        for listing_only in (False, True):
            with self.subTest(listing_only=listing_only):
                self.assertEqual(self.shape(self.found(listing_only=listing_only)), truth,
                                 "the cheap plan finder disagrees with release_plan_records")

    def test_each_plans_version_and_members_are_work_views(self):
        members_of, version_of = getattr(adapter, "_plan_members", None), getattr(adapter, "_plan_version", None)
        self.assertTrue(callable(members_of) and callable(version_of), "the adapter has no shared plan-fact readers")
        for plan in work_view.release_plan_records(self.s.root):
            if plan["read"] != "ok":
                continue
            with self.subTest(plan=plan["uid"]):
                frozen = work_view.frozen_population(self.s.root, plan["front"])
                self.assertEqual(set(members_of(plan["front"])), set(frozen["members"]) | set(frozen["declared"]),
                                 "the rule reads a plan's members differently from work_view")
                self.assertEqual(version_of(plan["front"]), work_view.plan_version(plan["front"]),
                                 "the rule reads a plan's version differently from work_view")

    def test_the_roadmap_sources_found_are_find_roadmap_sources(self):
        finder, view = getattr(adapter, "_roadmap_sources", None), getattr(adapter, "_IndexView", None)
        self.assertTrue(callable(finder) and callable(view), "the adapter has no index-and-listing roadmap finder")
        truth = sorted(str(p) for p in _r9_rm.find_roadmap_sources(self.s.root))
        _planted(len(truth) >= 2, f"the fixture has too few roadmap sources: {truth}")
        for listing_only in (False, True):
            with self.subTest(listing_only=listing_only):
                index = view(self.s.root)
                if listing_only:            # as if the index knew nothing: every plan-home file is read
                    index.paths, index.by_type, index.mentioning = set(), {}, {}
                self.assertEqual(sorted(str(p) for p in finder(self.s.root, index, [])), truth,
                                 "the cheap roadmap finder disagrees with find_roadmap_sources")


class TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects(unittest.TestCase):
    """Task f01565bfd042 (Argus 2584, 2588, evt 139; Metis 635, 641): the cold added cost of the call was the 277 plan-mentioning
    front matters the finders parsed. The index now records, on the rows that mention a trigger word, the strict parser's own
    verdict (`_fm_parse`), the hash of the front matter it parsed (`_fm_sha256`) and the type it read (`_fm_type`). A finder leaves
    a mentioning row out of its candidates ONLY when that row SETTLES the question: ok, the hash is the current file's, and the
    type is not the word. Everything else is read from source as before. These tests hold the candidates to that, and the finders
    to `release_plan_records` / `find_roadmap_sources` on every shape that separates the two readers of a front matter."""

    #: name -> text. The shapes: strict plans the row's own type hides (a tag, an anchor, a folded scalar, a repeated key), a plan
    #: whose YAML does not parse (a0e0f101's shape), notes that mention a word and settle, and roadmaps.
    FILES = {
        "9a1d1001": "---\nuid: 9a1d1001\ntype: release-plan\ntitle: A plain plan\nrelease_version: '2.1.0'\ndev_spec_uids: []\n---\n\n",
        "9a1d1002": "---\nuid: 9a1d1002\ntype: !!str release-plan\ntitle: Tagged type\nrelease_version: '2.2.0'\ndev_spec_uids: []\n---\n\n",
        "9a1d1003": "---\nuid: 9a1d1003\ntype: &t release-plan\ntitle: Anchored type\nrelease_version: '2.3.0'\ndev_spec_uids: []\n---\n\n",
        "9a1d1004": "---\nuid: 9a1d1004\ntype: >-\n  release-plan\ntitle: Folded release-plan type\nrelease_version: '2.4.0'\ndev_spec_uids: []\n---\n\n",
        "9a1d1005": "---\nuid: 9a1d1005\ntype: note\ntype: release-plan\ntitle: Repeated release-plan type\nrelease_version: '2.5.0'\n"
                    "dev_spec_uids: []\n---\n\n",
        "5e7a1001": "---\nuid: 5e7a1001\ntype: note\ntitle: A note about the release-plan\n---\n\nBody.\n",
        "5e7a1002": "---\nuid: 5e7a1002\ntype: note\ntitle: Notes on the roadmap\n---\n\nBody.\n",
        "5e7a1003": "---\nuid: 5e7a1003\ntype: release-plan-review\ntitle: A review of plans\n---\n\nBody.\n",
        "5e7a1004": "---\nuid: 5e7a1004\ntype: note\ntitle: A plain note\n---\n\nBody.\n",
        "a0e1f101": "---\nuid: a0e1f101\ntype: note\ntitle: Mentions release-plan and type: roadmap\n---\n\ntype: release-plan\n",
        "a0e1f102": "---\nuid: a0e1f102\ntype: roadmap\ntitle: A roadmap: whose YAML is broken\nstate: active\nrows: []\n---\n\n",
        "0ad1f101": "---\nuid: 0ad1f101\ntype: roadmap\ntitle: The active roadmap\nstate: active\nreleases: []\nrows: []\n---\n\n",
        "0ad1f102": "---\nuid: 0ad1f102\ntype: &r roadmap\ntitle: An anchored roadmap type\nstate: active\nrows: []\n---\n\n",
        "0ad1f103": "---\nuid: 0ad1f103\ntype: roadmap\ntitle: An archived roadmap\nstate: archived\nrows: []\n---\n\n",
    }
    #: Notes written as BYTES, where decoding differs: carriage returns inside the front matter and in the body, and invalid UTF-8 in
    #: the body. The indexer hashes the text `Path.read_text(encoding="utf-8", errors="replace")` gives; `settled` must hash the same.
    RAW_FILES = {
        "5e7a1011": b"---\nuid: 5e7a1011\r\ntype: note\r\ntitle: A CRLF note about the release-plan\r\n---\n\nBody\n",
        "5e7a1012": b"---\nuid: 5e7a1012\ntype: note\ntitle: A note about the release-plan\n---\n\nBody \xff\xfe bytes\n",
        "5e7a1013": b"---\nuid: 5e7a1013\ntype: note\ntitle: A note about the release-plan\n---\n\nBody\rwith a lone CR\n",
    }
    #: What each finder must read from source on this fixture (the settled rows are 5e7a1001, 5e7a1002, 5e7a1003).
    PLAN_CANDIDATES = {"9a1d1001", "9a1d1002", "9a1d1003", "9a1d1004", "9a1d1005", "a0e1f101"}
    ROADMAP_CANDIDATES = {"0ad1f101", "0ad1f102", "0ad1f103", "a0e1f101", "a0e1f102"}

    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="release-board-index-verdict-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = ReleaseStudio(self._tmp)
        self.files = self.s.root / "vault" / "files"
        for uid, text in self.FILES.items():
            (self.files / f"{uid}.md").write_text(text, encoding="utf-8")
        for uid, raw in self.RAW_FILES.items():
            (self.files / f"{uid}.md").write_bytes(raw)
        self.s.build_index()

    # -- helpers ---------------------------------------------------------------
    def view(self):
        # The pins of this class are about the byte filter, the JSON-lines SCAN (the view an image the board cannot trust falls back to): they run it whatever the
        # SQLite image holds. That the image's view equals the scan is `TheBoardReadsTheSqliteImage`'s.
        with mock.patch.object(adapter, "_sqlite_unusable", lambda root: "the byte filter is under test"):
            return adapter._IndexView(self.s.root)

    def candidates(self, word, index=None):
        found = adapter._candidates(self.s.root, index or self.view(), [], word)
        return {Path(path).stem for path in found} & set(self.FILES)

    def index_rows(self, name="vault/00-index.jsonl"):
        path = self.s.root / name
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def rewrite_index(self, change, name="vault/00-index.jsonl"):
        """Apply `change(row)` to every row of an index file, as compact JSON lines (the index writer's encoding)."""
        path = self.s.root / name
        rows = self.index_rows(name)
        for row in rows:
            change(row)
        path.write_text("".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows), encoding="utf-8")

    def full(self):
        """The full computation's answers: plan records, and the roadmap sources, read from source."""
        plans = TheCheapFinderReadsWhatTheFullComputationReads.shape(work_view.release_plan_records(self.s.root))
        roadmaps = sorted(str(p) for p in _r9_rm.find_roadmap_sources(self.s.root))
        return plans, roadmaps

    def cheap(self):
        index = self.view()
        plans = TheCheapFinderReadsWhatTheFullComputationReads.shape(adapter._found_plans(self.s.root, index, []))
        roadmaps = sorted(str(p) for p in adapter._roadmap_sources(self.s.root, index, []))
        return plans, roadmaps

    # -- the premise: the index under test records the verdicts -----------------
    def test_the_fixture_index_carries_the_verdicts_the_indexer_records(self):
        both = self.index_rows() + self.index_rows("vault/00-archive-index.jsonl")      # an archived roadmap is in the archive index
        rows = {row["uid"]: row for row in both if row.get("uid") in self.FILES}
        _planted(len(rows) == len(self.FILES), f"the fixture index has {len(rows)} of {len(self.FILES)} rows")
        _planted(rows["5e7a1001"].get("_fm_parse") == "ok", "the fixture index carries no verdicts (is lib/frontmatter_verdict here?)")
        self.assertEqual(rows["5e7a1001"].get("_fm_type"), "note")
        self.assertEqual(rows["9a1d1002"].get("_fm_type"), "release-plan", "the strict type of a tagged plan is not recorded")
        self.assertNotEqual(rows["9a1d1002"].get("type"), "release-plan", "premise: the row's own type hides the tagged plan")
        self.assertEqual(rows["a0e1f101"].get("_fm_parse"), "unreadable")
        self.assertNotIn("_fm_parse", rows["5e7a1004"], "a row that mentions neither word carries a verdict")

    # -- what is read from source -------------------------------------------------
    def test_the_plan_candidates_leave_out_the_settled_rows_and_nothing_else(self):
        self.assertEqual(self.candidates("release-plan"), self.PLAN_CANDIDATES,
                         "the files the plan finder reads from source are not the typed, unsettled and unreadable ones")

    def test_the_roadmap_candidates_leave_out_the_settled_rows_and_nothing_else(self):
        self.assertEqual(self.candidates("roadmap"), self.ROADMAP_CANDIDATES,
                         "the files the roadmap finder reads from source are not the typed, unsettled and unreadable ones")

    # -- and the answers do not change ---------------------------------------------
    def test_the_finders_equal_the_full_computation_on_every_shape(self):
        plans, roadmaps = self.full()
        _planted(len(plans) == 6 and len(roadmaps) == 3, f"the fixture's truth is {len(plans)} plans and {len(roadmaps)} roadmaps")
        cheap_plans, cheap_roadmaps = self.cheap()
        self.assertEqual(cheap_plans, plans, "the cheap plan finder disagrees with release_plan_records once rows are settled")
        self.assertEqual(cheap_roadmaps, roadmaps, "the cheap roadmap finder disagrees with find_roadmap_sources once rows are settled")

    def test_a_settled_note_edited_into_a_broken_plan_without_a_reindex_is_still_found_as_unreadable(self):
        """The staleness control: the row says ok and note, the file now says release-plan with YAML that does not parse."""
        (self.files / "5e7a1001.md").write_text("---\nuid: 5e7a1001\ntype: release-plan\ntitle: Now a plan: broken\n---\n\n",
                                                encoding="utf-8")
        self.assertIn("5e7a1001", self.candidates("release-plan"), "an edited file stayed settled on its old hash")
        plans, roadmaps = self.full()
        _planted(any(plan[0] == "5e7a1001" and plan[2] == "unreadable" for plan in plans), "the edit is not an unreadable plan")
        self.assertEqual(self.cheap(), (plans, roadmaps), "an edited, stale-indexed file is not found as the full computation finds it")

    def test_a_settled_note_edited_into_a_clean_plan_without_a_reindex_is_still_found(self):
        (self.files / "5e7a1003.md").write_text(
            "---\nuid: 5e7a1003\ntype: release-plan\ntitle: Now a plan\nrelease_version: '2.6.0'\ndev_spec_uids: []\n---\n\n",
            encoding="utf-8")
        self.assertIn("5e7a1003", self.candidates("release-plan"))
        self.assertEqual(self.cheap(), self.full())

    # -- a row without a verdict is read from source, row by row ---------------------
    def test_rows_without_a_verdict_are_read_from_source_each_on_its_own(self):
        def strip(row):
            if row.get("uid") in ("5e7a1001", "5e7a1003"):
                for key in ("_fm_parse", "_fm_sha256", "_fm_type"):
                    row.pop(key, None)
        self.rewrite_index(strip)
        self.assertEqual(self.candidates("release-plan"), self.PLAN_CANDIDATES | {"5e7a1001", "5e7a1003"},
                         "a mentioning row with no verdict (an old or mixed index) was left out of the candidates")
        self.assertEqual(self.candidates("roadmap"), self.ROADMAP_CANDIDATES,
                         "stripping two rows that do not mention the word changed the roadmap candidates")
        self.assertEqual(self.cheap(), self.full(), "the finders disagree with the full computation on a mixed index")

    def test_an_index_with_no_verdicts_at_all_reads_every_mentioning_row_from_source(self):
        def strip(row):
            for key in ("_fm_parse", "_fm_sha256", "_fm_type"):
                row.pop(key, None)
        self.rewrite_index(strip)
        self.assertEqual(self.candidates("release-plan"), self.PLAN_CANDIDATES | {"5e7a1001", "5e7a1003"})
        self.assertEqual(self.candidates("roadmap"), self.ROADMAP_CANDIDATES | {"5e7a1002"})
        self.assertEqual(self.cheap(), self.full())

    def test_two_rows_for_one_path_that_disagree_never_settle_it(self):
        """The current index holds a stale twin (a wrong hash) and the archive holds the right row; the archive is read
        LAST, so a reader that lets the last row win would settle the path on the right row."""
        rows = [row for row in self.index_rows() if row.get("uid") == "5e7a1001"]
        _planted(len(rows) == 1 and rows[0].get("_fm_parse") == "ok", "the fixture has not one ok row for 5e7a1001")
        right = dict(rows[0])
        self.rewrite_index(lambda row: row.update(_fm_sha256="0" * 64) if row.get("uid") == "5e7a1001" else None)
        archive = self.s.root / "vault" / "00-archive-index.jsonl"
        archive.write_text(archive.read_text(encoding="utf-8") + json.dumps(right, separators=(",", ":")) + "\n", encoding="utf-8")
        self.assertIn("5e7a1001", self.candidates("release-plan"), "two disagreeing rows for a path left it settled")

    # -- settled, one row at a time --------------------------------------------------
    def test_settled_is_true_only_for_an_ok_row_with_a_current_hash_and_a_type_that_is_not_the_word(self):
        index = self.view()
        note, plan, broken = "vault/files/5e7a1001.md", "vault/files/9a1d1002.md", "vault/files/a0e1f101.md"
        self.assertTrue(index.settled(self.s.root, note, "release-plan"), "an ok, current note row does not settle")
        self.assertTrue(index.settled(self.s.root, note, "roadmap"))
        self.assertFalse(index.settled(self.s.root, plan, "release-plan"), "a row whose strict type IS the word settled")
        self.assertTrue(index.settled(self.s.root, plan, "roadmap"), "a plan's row does not settle the roadmap question")
        self.assertFalse(index.settled(self.s.root, broken, "release-plan"), "an unreadable row settled")
        self.assertFalse(index.settled(self.s.root, "vault/files/5e7a1004.md", "release-plan"), "a row with no verdict settled")
        self.assertFalse(index.settled(self.s.root, "vault/files/nowhere.md", "release-plan"), "a path with no row settled")
        (self.files / "5e7a1001.md").write_text(self.FILES["5e7a1001"].replace("A note", "An edited note"), encoding="utf-8")
        self.assertFalse(index.settled(self.s.root, note, "release-plan"), "an edited file stayed settled")
        (self.files / "5e7a1001.md").unlink()
        self.assertFalse(index.settled(self.s.root, note, "release-plan"), "a file that cannot be read stayed settled")

    def test_settled_hashes_the_text_the_indexer_hashed_whatever_bytes_the_file_has(self):
        """A carriage return in the front matter, a lone one in the body, invalid UTF-8 in the body: the indexer stamped each ok and
        hashed the text read with universal newlines and replacement; the board must settle each on that same text."""
        rows = {row["uid"]: row for row in self.index_rows() if row.get("uid") in self.RAW_FILES}
        _planted(len(rows) == len(self.RAW_FILES) and all(r.get("_fm_parse") == "ok" for r in rows.values()),
                 f"the byte-shape notes are not all stamped ok: {sorted(rows)}")
        index = self.view()
        for uid in self.RAW_FILES:
            with self.subTest(uid=uid):
                self.assertTrue(index.settled(self.s.root, f"vault/files/{uid}.md", "release-plan"),
                                f"{uid}: a stamped, unedited file with these bytes does not settle (the board hashed other text)")
        self.assertFalse(set(self.RAW_FILES) & self.candidates("release-plan"), "a settled byte-shape note was read from source")

    def test_the_finders_ask_for_the_indexers_two_words(self):
        from lib import frontmatter_verdict
        self.assertEqual(tuple(frontmatter_verdict.TRIGGER_WORDS), ("release-plan", "roadmap"))
        self.assertEqual(sorted(self.view().mentioning), ["release-plan", "roadmap"])

    def test_the_byte_filter_calls_the_indexers_one_mention_predicate_and_follows_its_list(self):
        """A213 2603: ONE mention predicate for the indexer that stamps and the board that finds. Patch the indexer's predicate, and
        its word list, and the board's view follows both at once; a private word test in the board would not."""
        from lib import frontmatter_verdict
        with mock.patch.object(frontmatter_verdict, "mentions", lambda line: ()):
            self.assertEqual(self.view().mentioning, {}, "the board's byte filter does not call frontmatter_verdict.mentions")
        with mock.patch.object(frontmatter_verdict, "TRIGGER_WORDS", ("zz-one", "zz-two")):
            self.assertEqual(self.view().mentioning, {}, "the board's byte filter keeps its own copy of the trigger words")

    def test_the_verdict_keys_are_read_under_the_indexers_constants(self):
        from lib import frontmatter_verdict
        self.assertEqual((frontmatter_verdict.KEY_PARSE, frontmatter_verdict.KEY_SHA256, frontmatter_verdict.KEY_TYPE),
                         ("_fm_parse", "_fm_sha256", "_fm_type"))
        self.assertEqual(adapter._VERDICT_KEY, b'"_fm_parse":')
        with mock.patch.object(frontmatter_verdict, "KEY_TYPE", "_fm_other"):
            self.assertEqual(self.view().verdicts.get("vault/files/5e7a1001.md"), None,
                             "the board reads the strict type under a name of its own, not the indexer's constant")


CONTROLS.update({
    # ---- task f01565bfd042: the index's strict-parse verdict settles a mentioning row (each mechanism, each direction) ----
    "r10-settled-ignores-the-hash": dict(
        file="lib/release_board_refresh.py",
        old="        return frontmatter_verdict.front_sha256(text) == stamp[0]\n",
        new="        return True\n",
        tests=[f"{MODULE}.TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects"
               ".test_a_settled_note_edited_into_a_broken_plan_without_a_reindex_is_still_found_as_unreadable"],
        phrases=["an edited file stayed settled on its old hash"]),
    "r10-settled-ignores-the-strict-type": dict(
        file="lib/release_board_refresh.py",
        old="        if not stamp or stamp[1] == word:\n",
        new="        if not stamp:\n",
        tests=[f"{MODULE}.TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects"
               ".test_the_plan_candidates_leave_out_the_settled_rows_and_nothing_else"],
        phrases=["the files the plan finder reads from source are not the typed, unsettled and unreadable ones"]),
    "r10-nothing-settles": dict(
        file="lib/release_board_refresh.py",
        old="        stamp = self.verdicts.get(rel)\n",
        new="        stamp = None\n",
        tests=[f"{MODULE}.TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects"
               ".test_the_plan_candidates_leave_out_the_settled_rows_and_nothing_else"],
        phrases=["the files the plan finder reads from source are not the typed, unsettled and unreadable ones"]),
    "r10-an-unreadable-row-settles": dict(
        file="lib/release_board_refresh.py",
        old=('        stamp = (digest, kind) if row.get(frontmatter_verdict.KEY_PARSE) == frontmatter_verdict.OK and isinstance(digest, str) \\\n'
             '            and isinstance(kind, str) else None\n'),
        new='        stamp = (digest, kind or "") if isinstance(digest, str) else None\n',
        tests=[f"{MODULE}.TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects"
               ".test_the_finders_equal_the_full_computation_on_every_shape"],
        phrases=["the cheap plan finder disagrees with release_plan_records once rows are settled"]),
    "r10-the-last-of-two-disagreeing-rows-wins": dict(
        file="lib/release_board_refresh.py",
        old="        if path in self.verdicts and self.verdicts[path] != stamp:\n            stamp = None\n",
        new="",
        tests=[f"{MODULE}.TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects"
               ".test_two_rows_for_one_path_that_disagree_never_settle_it"],
        phrases=["two disagreeing rows for a path left it settled"]),
    "r10-the-board-has-its-own-mention-test": dict(
        file="lib/release_board_refresh.py",
        old="                found = frontmatter_verdict.mentions(line)\n",
        new='                found = tuple(w for w in ("release-plan", "roadmap") if w.encode() in line)\n',
        tests=[f"{MODULE}.TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects"
               ".test_the_byte_filter_calls_the_indexers_one_mention_predicate_and_follows_its_list"],
        phrases=["the board's byte filter does not call frontmatter_verdict.mentions"]),
    "r10-settle-skips-the-newline-translation": dict(
        file="lib/release_board_refresh.py",
        old='            text = (Path(str(root), rel).read_text(encoding="utf-8", errors="replace") if b"\\r" in data\n',
        new='            text = (Path(str(root), rel).read_text(encoding="utf-8", errors="replace") if False\n',
        tests=[f"{MODULE}.TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects"
               ".test_settled_hashes_the_text_the_indexer_hashed_whatever_bytes_the_file_has"],
        phrases=["a stamped, unedited file with these bytes does not settle (the board hashed other text)"]),
    "r10-the-board-reads-a-key-name-of-its-own": dict(
        file="lib/release_board_refresh.py",
        old="        digest, kind = row.get(frontmatter_verdict.KEY_SHA256), row.get(frontmatter_verdict.KEY_TYPE)\n",
        new='        digest, kind = row.get(frontmatter_verdict.KEY_SHA256), row.get("_fm_type")\n',
        tests=[f"{MODULE}.TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects"
               ".test_the_verdict_keys_are_read_under_the_indexers_constants"],
        phrases=["the board reads the strict type under a name of its own"]),
})


_R9_RULE = f"{MODULE}.TheRelationRuleIsOneFunction"
_R9_BOTH = f"{MODULE}.OneRuleDecidesBothPaths"
_R9_INDEX = f"{MODULE}.PlansAreFoundInTheIndexAndAssertedFromSource"
_R9_READERS = f"{MODULE}.TheCheapFinderReadsWhatTheFullComputationReads"

CONTROLS.update({
    # ---- Argus A212's three named controls ----
    "r9-decision-widened-to-uid-anywhere": dict(
        # The population: the cheap decision widened back to the uid-anywhere rule (any uid in the record's
        # bytes that a plan's or the roadmap's front matter carries). The pin is the full-computation spy on
        # the round-8 selected-empty shapes: the timing proxy, deterministic where a fixture timing is not.
        file="lib/release_board_refresh.py",
        old="    return not affected and not uncertain\n",
        new=("    _named = set()\n"
             "    for _plan in plans:\n"
             "        _named |= set(re.findall(r\"[0-9a-f]{8}(?:[0-9a-f]{4})?\", json.dumps(_plan[\"front\"], default=str)))\n"
             "    if roadmap.roadmap is not None:\n"
             "        _named |= {_row.record for _row in roadmap.roadmap.rows}\n"
             "    _mine = set()\n"
             "    for _uid in expanded:\n"
             "        _path = records[_uid][\"path\"]\n"
             "        _mine |= set(re.findall(r\"[0-9a-f]{8}(?:[0-9a-f]{4})?\", Path(_path).read_text(errors=\"replace\"))) if _path else set()\n"
             "    return not affected and not uncertain and not (_mine & _named)\n"),
        tests=[f"{_R9_BOTH}.test_records_the_rule_relates_to_nothing_take_the_cheap_path"],
        phrases=["a record the relation rule relates to nothing ran the full computation"]),
    "r9-cheap-path-has-its-own-copy-of-the-rule": dict(
        # Single source: the cheap path calls its OWN COPY of the rule, defined from this file's source apart from
        # the shared function, so a change to the shared function no longer reaches it (behaviour, not a grep: the
        # pin changes the shared function and watches both paths). The copy is read from the source, not from the
        # live function, because the pin's change is itself a function.
        file="lib/release_board_refresh.py",
        old="    affected, uncertain = relation_rule(expanded, former_releases, plans, roadmap, records, sidecars)\n",
        new=("    affected, uncertain = __import__(\"runpy\").run_path(__file__)[\"relation_rule\"](\n"
             "        expanded, former_releases, plans, roadmap, records, sidecars)\n"),
        tests=[f"{_R9_BOTH}.test_one_change_to_the_shared_rule_changes_both_paths"],
        phrases=["the cheap path did not decide by the shared relation rule (single source)"]),
    "r9-listing-comparison-dropped": dict(
        file="lib/release_board_refresh.py",
        # Re-anchored for task f01565bfd042: the one candidate builder (`_candidates`) holds the listing comparison for both finders.
        old=('    candidates += index.unknown(root)\n'
             '    candidates += [str(path) for path in touched_paths if _in_plan_home(root, path)]   # the touched, from source\n'),
        new='    candidates += [str(path) for path in touched_paths if _in_plan_home(root, path)]   # the touched, from source\n',
        tests=[f"{_R9_INDEX}.test_an_unindexed_plan_is_found_through_the_listing",
               f"{_R9_READERS}.test_the_plans_found_are_the_plans_release_plan_records_reads"],
        phrases=["a plan the index does not know was not found through the listing",
                 "the cheap plan finder disagrees with release_plan_records"]),
    # ---- the amendment: a touched record is always read from source ----
    "r9-touched-record-not-read-from-source": dict(
        file="lib/release_board_refresh.py",
        old="    candidates += [str(path) for path in touched_paths if _in_plan_home(root, path)]   # the touched, from source\n",
        new="    candidates += []\n",
        tests=[f"{_R9_INDEX}.test_a_touched_record_retyped_into_a_plan_is_found_under_a_stale_index"],
        phrases=["a touched record retyped into a plan got no page"]),
    # ---- the index finds ----
    "r9-byte-filter-misses-plan-rows": dict(
        file="lib/release_board_refresh.py",
        old='                found = frontmatter_verdict.mentions(line)\n',
        new='                found = tuple(w for w in frontmatter_verdict.mentions(line) if w == "roadmap")\n',
        # Re-aimed for task f01565bfd042. The second oracle was a plan found through a stale row: typed plan rows are now found
        # by their type, whatever the word filter does, so that test no longer depends on this mechanism (it stays in the suite,
        # green). What the word filter still carries is every NON-typed plan the full computation reads (a tagged or folded
        # type, a front matter that does not parse): the candidates test holds those.
        tests=[f"{_R9_INDEX}.test_the_index_byte_filter_reads_what_a_json_parse_reads",
               f"{MODULE}.TheIndexVerdictLeavesOutOnlyWhatTheAssertionRejects"
               ".test_the_plan_candidates_leave_out_the_settled_rows_and_nothing_else"],
        phrases=["the byte filter's rows that mention a word differ from the index rows that do",
                 "the files the plan finder reads from source are not the typed, unsettled and unreadable ones"]),
    # ---- the cheap readers read what work_view reads (the brief's watched risk) ----
    "r9-members-read-differently": dict(
        file="lib/release_board_refresh.py",
        old="        return frozenset(fan_in_members(front))\n",
        new="        return frozenset(str(uid) for uid in front.get(\"dev_spec_uids\") or [])\n",
        tests=[f"{_R9_READERS}.test_each_plans_version_and_members_are_work_views"],
        phrases=["the rule reads a plan's members differently from work_view"]),
    "r9-version-read-differently": dict(
        file="lib/release_board_refresh.py",
        old='    return R.normalize_release(front.get("release_version"))[0]\n',
        new='    return str(front.get("release_version") or "")\n',
        tests=[f"{_R9_READERS}.test_each_plans_version_and_members_are_work_views"],
        phrases=["the rule reads a plan's version differently from work_view"]),
    "r9-roadmap-rule-skips-the-state": dict(
        file="lib/release_board_refresh.py",
        old=('        if str(fm.get("state", "active")).strip() != "active":\n            continue\n'
             '        found.append(path)\n    return sorted(found)\n'),
        new="        found.append(path)\n    return sorted(found)\n",
        tests=[f"{_R9_READERS}.test_the_roadmap_sources_found_are_find_roadmap_sources"],
        phrases=["the cheap roadmap finder disagrees with find_roadmap_sources"]),
    # ---- one control per case of the shared rule (each turns its function-level test red) ----
    "r9-rule-drops-the-plan-itself": dict(
        file="lib/release_board_refresh.py",
        old="        if uid in plan_uids:\n            affected.add(uid)\n",
        new="        if uid in plan_uids:\n            pass\n",
        # Aimed at the versionless, sidecar-less case (T111, Metis decision 1 of board-verification-decisions-1438): the
        # earlier oracle, test_the_record_is_the_plan, uses a versioned plan, which the version loop also reaches, so
        # this control was MISSED at 85c9f51c4. That test stays in the suite, green.
        tests=[f"{_R9_RULE}.test_a_touched_plan_with_no_version_and_no_sidecar_reaches_its_own_page"],
        phrases=["a touched plan with no version and no sidecar did not reach its own page"]),
    "r9-rule-drops-the-shared-version": dict(                                      # round 7 (a)
        file="lib/release_board_refresh.py",
        old='            releases.add(version_of.get(uid, ""))          # round 7 (a): every plan declaring its version\n',
        new="            pass\n",
        tests=[f"{_R9_RULE}.test_a_touched_plan_reaches_every_plan_declaring_its_version"],
        phrases=["a touched plan did not reach the plans that declare its version"]),
    "r9-rule-drops-the-active-roadmap": dict(                                      # round 7 (b)
        file="lib/release_board_refresh.py",
        old="        if active_roadmap is not None and uid == active_roadmap:\n",
        new="        if False:\n",
        tests=[f"{_R9_RULE}.test_the_active_roadmap_reaches_every_plan_with_a_version"],
        phrases=["a touch of the active roadmap did not reach every plan with a version"]),
    "r9-rule-drops-members": dict(
        file="lib/release_board_refresh.py",
        old="            if uid in named:\n                affected.add(plan_uid)\n",
        new="            if False:\n                affected.add(plan_uid)\n",
        tests=[f"{_R9_RULE}.test_a_declared_or_frozen_member"],
        phrases=["a declared or frozen member did not reach its plan"]),
    "r9-rule-drops-placements": dict(
        file="lib/release_board_refresh.py",
        old="        releases |= {row.normalized_release for row in rows if row.record == uid}\n",
        new="        releases |= set()\n",
        tests=[f"{_R9_RULE}.test_a_roadmap_row_places_it_on_a_plans_version",
               f"{_R5}.test_a_roadmap_placement_naming_the_record_is_seen"],
        phrases=["a roadmap row did not place the record on its plan's version",
                 "a roadmap placement naming the record was not seen"]),
    "r9-rule-drops-former-releases": dict(
        file="lib/release_board_refresh.py",
        old="    releases = {R.normalize_release(value)[0] for value in former_releases}\n",
        new="    releases = set()\n",
        tests=[f"{_R9_RULE}.test_a_former_release_reaches_every_plan_of_that_version",
               f"{_R5}.test_a_former_release_is_never_called_unaffected"],
        phrases=["a former release did not reach the plans of that version",
                 "a call carrying a former release was called unaffected"]),
    "r9-rule-drops-refs": dict(
        file="lib/release_board_refresh.py",
        old='        hits = set(fact["refs"]) if fact["refs"] is not None else set(fact["tokens"])\n',
        new='        hits = set() if fact["refs"] is not None else set(fact["tokens"])\n',
        tests=[f"{_R9_RULE}.test_refs_hit_a_plan_a_member_or_a_placed_row"],
        phrases=["a record's refs did not reach the plan they name"]),
    "r9-rule-drops-the-pages-that-list-it": dict(
        file="lib/release_board_refresh.py",
        old=("    affected |= {plan_uid for plan_uid, saved in (sidecars or {}).items() "
             "if _lists(plan_uid, saved, touched)}\n"),
        new="    affected |= set()\n",
        tests=[f"{_R9_RULE}.test_a_page_that_lists_the_record",
               f"{_R9_BOTH}.test_a_record_a_page_lists_runs_the_full_computation"],
        phrases=["a page that lists the record was not reached", "a record a page lists did not reach that page"]),
    "r9-rule-drops-unreadable-tokens": dict(
        file="lib/release_board_refresh.py",
        old='        hits = set(fact["refs"]) if fact["refs"] is not None else set(fact["tokens"])\n',
        new='        hits = set(fact["refs"]) if fact["refs"] is not None else set()\n',
        tests=[f"{_R9_RULE}.test_front_matter_that_cannot_be_read_is_bounded_by_its_uid_tokens",
               f"{_R6}.test_a_decision_the_resolver_cannot_name_reaches_only_its_plan"],
        phrases=["an unreadable record's own uid tokens did not bound what it reaches",
                 "a decision the resolver cannot name did not reach its plan"]),
})


# =========================================================================== #
# Round 9, Argus evt 2481 / 2484 (builder A's finding 2): the roadmap caller.   #
# Every roadmap WRITE touches the active roadmap, which rule 7b relates to every #
# plan with a version; so (3) a read-only gesture must never call the adapter,  #
# and (4) on a Studio with NO versioned plan a roadmap write selects no page and #
# AC10 applies to that caller (the timing set measures it there, vs 150 ms).    #
# =========================================================================== #
R9B_NONE = "9a0f2001"          # the one release plan of the no-versioned-plan Studio: it declares no version
R9B_VERSIONED = "9a0f2002"     # the read-only Studio's plan: it has a version, so any roadmap write reaches it


def _no_version_studio(base: Path) -> "_CallerStudio":
    """Condition (4)'s fixture: a Studio with NO versioned plan (a fresh Studio's shape), with the real tools.
    One release plan that declares no `release_version`, indexed and with its page; a roadmap born by the real
    `tropo-roadmap.py add` (rendering). Here a roadmap write selects no page: rule 7b reaches only plans with
    a version, and a placement reaches only plans declaring its release. The round-9 timing set (builder A's
    `noversion9.py`) measures the roadmap caller here against AC10's 150 ms, and states this condition."""
    s = _CallerStudio(base)
    s.write(R9B_NONE, type="release-plan", title="A plan with no version", status="design", state="active",
            dev_spec_uids=[], modified="2026-10-07")
    s.need(s.run("tropo-rebuild-index.py", "--vault-path", str(s.root), "--apply", "--skip-rehydrate"),
           "the index with the versionless plan")
    s.need(s.run("tropo-render-roadmap.py", "--refresh-releases"), "the versionless plan's first page")
    born = s.run("tropo-roadmap.py", "add", "The first placed task", "--release", "0.1.0", "--as", B_PRINCIPAL)
    s.need(born, "the roadmap's birth (tropo-roadmap.py add, rendering)")
    plans = work_view.release_plan_records(s.root)
    _planted([(p["uid"], p["read"]) for p in plans] == [(R9B_NONE, "ok")], f"the Studio's plans are {plans}")
    _planted(not work_view.plan_version(plans[0]["front"]), "the Studio's one plan declares a version")
    _planted(R9B_NONE in s.pages(), "the versionless plan has no page")
    _planted(_r9_rm.select_active_roadmap(s.root).roadmap is not None, "the add bore no roadmap")
    return s


class ReadOnlyRoadmapGesturesNeverCallTheAdapter(unittest.TestCase):
    """Argus evt 2481 / 2484, condition (3): `show`, `board` (it only renders the whole-roadmap board) and a
    read of the horizon (`horizon` with no edit) never call the release-page adapter. Read through B's spy
    (SB10's), which the scratch Studio's adapter is replaced by; a roadmap WRITE is the witness that the spy
    is in the call path."""

    def test_show_board_and_a_horizon_read_never_call_the_adapter(self):
        tmp = Path(tempfile.mkdtemp(prefix="release-board-r9-readonly-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        s = _CallerStudio(tmp / "studio")
        lib = s.root / "vault" / "tools" / "lib"
        (lib / "release_board_refresh.py").rename(lib / "_release_board_refresh_real.py")
        (lib / "release_board_refresh.py").write_text(B3_SPY, encoding="utf-8")
        log = s.root / "adapter-calls.jsonl"

        def calls():
            return log.read_text(encoding="utf-8").splitlines() if log.is_file() else []

        s.write(R9B_VERSIONED, type="release-plan", title="A plan with a version", status="design",
                state="active", release_version="1.0.0", dev_spec_uids=[], modified="2026-10-07")
        s.need(s.run("tropo-rebuild-index.py", "--only", R9B_VERSIONED), "the plan's index row")
        written = s.run("tropo-roadmap.py", "add", "A placed task", "--release", "1.0.0", "--as", B_PRINCIPAL)
        s.need(written, "the witness write (tropo-roadmap.py add, rendering)")
        _planted([json.loads(line)["gesture"] for line in calls()][-1:] == ["roadmap"],
                 f"the witness write did not reach the spy: {calls()}")
        for argv in (("show",), ("board",), ("horizon",)):
            with self.subTest(gesture=" ".join(argv)):
                before = calls()
                done = s.run("tropo-roadmap.py", *argv)
                self.assertEqual(done.returncode, 0, done.stderr[-400:])
                self.assertEqual(calls()[len(before):], [],
                                 f"a read-only roadmap gesture called the release-page adapter ({' '.join(argv)})")


class ARoadmapWriteWithNoVersionedPlanSelectsNoPage(unittest.TestCase):
    """Argus evt 2481 / 2484, condition (4): on a Studio with no versioned plan, a real roadmap write changes
    no page and, asked as the tool asks it, takes the cheap path (no full computation). This pins the
    condition the timing set measures the roadmap caller under."""

    def test_a_roadmap_write_selects_no_page_on_a_studio_with_no_versioned_plan(self):
        tmp = Path(tempfile.mkdtemp(prefix="release-board-r9-noversion-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        s = _no_version_studio(tmp / "studio")
        roadmap = _r9_rm.select_active_roadmap(s.root).roadmap.uid
        before = s.pages()
        done = s.run("tropo-roadmap.py", "add", "A second placed task", "--release", "0.2.0", "--as", B_PRINCIPAL)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])
        task = _b3_created(done, "the second placement")
        self.assertEqual(s.pages(), before, "a roadmap write on a Studio with no versioned plan changed a page")
        spy = _FullPathSpy()
        with spy.patch():
            result = adapter.refresh_after_write(s.root, [task, roadmap], gesture="roadmap", former_releases=[])
        self.assertIsNone(result.error, f"the adapter failed: {result.error}")
        self.assertEqual((spy.calls, result.written), (0, []),
                         "a roadmap write on a Studio with no versioned plan ran the full computation")


_R9_ROADMAP = f"{MODULE}.ReadOnlyRoadmapGesturesNeverCallTheAdapter"
_R9_NOVERSION = f"{MODULE}.ARoadmapWriteWithNoVersionedPlanSelectsNoPage"

CONTROLS.update({
    # ---- Argus evt 2481 / 2484: the roadmap caller ----
    "r9-roadmap-board-calls-the-adapter": dict(
        # Condition (3): `board` calls the release-page adapter after its render, as a write does.
        file="tropo-roadmap.py",
        old="def cmd_board(studio_root: Path, args) -> int:\n    render_board(studio_root, quiet=False)\n    return 0\n",
        new=("def cmd_board(studio_root: Path, args) -> int:\n    render_board(studio_root, quiet=False)\n"
             "    release_pages_after(studio_root, touched=[], former_releases=[])\n    return 0\n"),
        tests=[f"{_R9_ROADMAP}.test_show_board_and_a_horizon_read_never_call_the_adapter"],
        phrases=["a read-only roadmap gesture called the release-page adapter (board)"]),
    "r9-rule-7b-reaches-versionless-plans": dict(
        # Condition (4): the active roadmap reaches every readable plan, with a version or not.
        file="lib/release_board_refresh.py",
        old="            affected |= {plan_uid for plan_uid, version in version_of.items() if version}   # round 7 (b)\n",
        new="            affected |= set(version_of)   # round 7 (b)\n",
        tests=[f"{_R9_NOVERSION}.test_a_roadmap_write_selects_no_page_on_a_studio_with_no_versioned_plan"],
        phrases=["a roadmap write on a Studio with no versioned plan ran the full computation"]),
})


class OneReleasePageCallPerGesture(unittest.TestCase):
    """A213 2664 with Metis G152's 1458: a gesture's added cost is everything the gesture adds, each piece once. `tropo-list.py` and
    `tropo-close-task.py` refresh their index row by running `tropo-rebuild-index.py --only` as a CHILD process, and that child made call
    site A's adapter call; the gestures then made their own, after the row's change event. Two calls per gesture (close-task twice on the same
    uid). The caller now tells its child (lib/release_pages_signal) and makes the ONE call, which covers the union. A bare `--only`, the
    hand-edit route, still makes its call. The walk runs the REAL tools in a scratch Studio whose adapter logs every call with the pid of
    the process that made it, so a call made by a nested child is counted."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-one-call-")).resolve()
        try:
            cls.walk = _Walk(cls._tmp / "walk", count_calls=True)
            cls.walk.run()
        except BaseException:
            cls._cleanup()
            raise

    @classmethod
    def _cleanup(cls):
        root = cls._tmp / "walk" / "studio"
        if (root / ".git").exists():
            subprocess.run(["git", "-C", str(root), "worktree", "prune"], capture_output=True, env=_clean_env())
        shutil.rmtree(cls._tmp, ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        cls._cleanup()

    def calls(self, step):
        return self.walk.calls[step]

    def test_a_bare_rebuild_index_only_still_makes_call_site_a_once(self):
        calls = self.calls("edit-version")
        self.assertEqual([(c["gesture"], c["touched"]) for c in calls], [("rebuild-index --only", [self.walk.plan])],
                         f"a bare `rebuild-index --only` (the hand-edit route) did not make exactly the one release-page call of call site A: {calls}")

    def test_close_task_makes_one_call_on_its_uid(self):
        calls = self.calls("close")
        self.assertEqual([(c["gesture"], c["touched"]) for c in calls], [("close-task", [self.walk.task])],
                         f"close-task did not make exactly one release-page call on its uid (the nested --only child made a second): {calls}")

    def test_list_add_makes_one_call_covering_the_list_and_the_record(self):
        calls = self.calls("list-row")
        self.assertEqual(len(calls), 1, f"list add made {len(calls)} release-page calls, not one: {calls}")
        self.assertEqual((calls[0]["gesture"], calls[0]["touched"]), ("list", [B_LIST, self.walk.task2]),
                         f"list add's one call does not cover the list and the record: {calls}")

    def test_a_repointed_row_makes_one_call_covering_the_list_the_old_record_and_the_new(self):
        calls = self.calls("list-repoint")
        self.assertEqual(len(calls), 1, f"a re-pointed row made {len(calls)} release-page calls, not one: {calls}")
        self.assertEqual((calls[0]["gesture"], calls[0]["touched"]), ("list", [B_LIST, self.walk.task2, B_SPEC_V]),
                         f"the re-pointed row's one call does not cover the list, the record it left and the one it names: {calls}")

    def test_the_gestures_that_were_already_single_still_make_one_call(self):
        for step in ("mint", "place", "place-second", "move-away", "remove", "re-place"):
            with self.subTest(step=step):
                self.assertEqual(len(self.calls(step)), 1, f"{step} made {len(self.calls(step))} release-page calls, not one: {self.calls(step)}")

    def test_the_pages_the_single_calls_left_are_what_a_forced_refresh_writes(self):
        """Page bytes must not depend on which call rendered them: after the whole walk, the documented repair that re-renders every page
        from scratch changes none."""
        before = self.walk.s.pages()
        done = self.walk.s.run("tropo-render-roadmap.py", "--refresh-releases")
        self.assertEqual(done.returncode, 0, f"the forced refresh failed: {done.stderr[-300:]}")
        self.assertEqual(self.walk.s.pages(), before, "a forced refresh changed a page the single calls had left: the page depends on which call rendered it")


B_PLAIN_LIST = "1157b002"                                # a plain list: no list_kind, so no change event is ever sent
B_NOACTOR_LIST = "1157b003"                              # a working list with no owner: with no --as and no TROPO_AGENT it has no actor


class OneReleasePageCallOnEveryListPath(unittest.TestCase):
    """A213 2674. `tropo-list.py` tells its `--only` child to stay silent whenever it refreshes the rows index, and makes its own call only after
    the row's change event. Two paths never reach that event: a PLAIN list (it sends none) and a WORKING list with no actor (the row is written,
    the event is not). At 54f3d5273 both made ZERO release-page calls where 9a0190574 made one, the child's, on the list uid. The walk's only
    list is a working list with an actor, so no walk test saw it. The rule: every path that silences the child makes the gesture's one call,
    covering exactly what 9a0190574's calls covered and no more: on these two paths the list uid alone, never the record the row names. A gesture
    that changes nothing starts no child and makes no call."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-list-paths-")).resolve()
        try:
            s = cls.s = _CallerStudio(cls._tmp / "walk")
            (s.root / "vault" / "lists").mkdir(parents=True, exist_ok=True)
            for uid, title, kind in ((B_PLAIN_LIST, "plain list", ""),
                                     (B_NOACTOR_LIST, "working list with no owner", "list_kind: working\n")):
                s.path(uid).write_text(
                    f"---\nuid: '{uid}'\ntype: list\ntitle: {title}\n{kind}list_order: item_rank\n"
                    f"data_path: vault/lists/{uid}.jsonl\nstate: active\nmodified: '2026-09-01'\n---\n\n## Purpose\n{title}.\n",
                    encoding="utf-8")
                (s.root / "vault" / "lists" / f"{uid}.jsonl").write_text("", encoding="utf-8")
            s.need(s.run("tropo-rebuild-index.py", "--vault-path", str(s.root), "--apply", "--skip-rehydrate"),
                   "the index build over the two planted lists")
            s.count_adapter_calls()
            s.git_and_streams()
            cls.runs, cls.change_ids = {}, {}

            def go(step, *args):
                s.drain_calls()                    # nothing before this gesture is this gesture's
                done = s.run("tropo-list.py", *args)
                cls.runs[step] = (done, s.drain_calls())
                rows = (s.root / "vault" / "lists" / f"{args[1]}.jsonl").read_text(encoding="utf-8").splitlines()
                cls.change_ids[step] = [json.loads(line).get("item_change_id") for line in rows if line.strip()]
            go("plain-add", "add", B_PLAIN_LIST, "--record", B_PRINCIPAL, "--text", "A row on a plain list")
            go("plain-same", "set", B_PLAIN_LIST, "r1", "--field", "item_text=A row on a plain list")
            go("noactor-add", "add", B_NOACTOR_LIST, "--record", B_PRINCIPAL, "--text", "A row with no actor")
            go("noactor-same", "set", B_NOACTOR_LIST, "r1", "--field", "item_text=A row with no actor")
        except BaseException:
            cls._cleanup()
            raise

    @classmethod
    def _cleanup(cls):
        root = cls._tmp / "walk" / "studio"
        if (root / ".git").exists():
            subprocess.run(["git", "-C", str(root), "worktree", "prune"], capture_output=True, env=_clean_env())
        shutil.rmtree(cls._tmp, ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        cls._cleanup()

    def touched(self, step):
        return [call["touched"] for call in self.runs[step][1]]

    def test_a_plain_list_row_change_makes_one_call_on_the_list_alone(self):
        done, calls = self.runs["plain-add"]
        _planted(done.returncode == 0, f"list add on the plain list exited {done.returncode}: {done.stderr[-300:]}")
        self.assertEqual(self.touched("plain-add"), [[B_PLAIN_LIST]],
                         f"a row change on a plain list did not make exactly one release-page call on the list uid alone (the record the row names "
                         f"is not part of what 9a0190574 touched on this path): {calls}")

    def test_a_working_list_row_change_with_no_actor_makes_one_call_on_the_list_alone(self):
        done, calls = self.runs["noactor-add"]
        _planted(done.returncode == 3 and "no actor" in done.stderr,
                 f"the row was meant to be written with the event NOT recorded for want of an actor (exit 3); got exit {done.returncode}: {done.stderr[-300:]}")
        self.assertEqual(self.touched("noactor-add"), [[B_NOACTOR_LIST]],
                         f"a row change on a working list with no actor did not make exactly one release-page call on the list uid alone: {calls}")

    def test_a_set_that_changes_nothing_makes_no_call_on_either_path(self):
        for step, earlier in (("plain-same", "plain-add"), ("noactor-same", "noactor-add")):
            with self.subTest(step=step):
                done, calls = self.runs[step]
                # The premise, read from the row the tool wrote: a gesture that changed nothing leaves the row's change id as it was.
                _planted(self.change_ids[earlier] and all(self.change_ids[earlier]) and self.change_ids[step] == self.change_ids[earlier],
                         f"{step}: the set was meant to change nothing, but the row's change id moved: {self.change_ids[earlier]} -> {self.change_ids[step]}")
                self.assertEqual(calls, [], f"{step}: a set that changed nothing made release-page calls: {calls}")


class OneReleasePageCallPerFreshen(unittest.TestCase):
    """A213 2689. `lib/projection_refresh.freshen(uids)` is the one place every caller of it goes through (`tropo-close-dev.py`
    freshens its spec and its report, `9e7003b1.py` freshens a run). It starts one `rebuild-index --only` child per uid, and each
    child made call site A's adapter call: close-dev's one gesture made TWO, about 2 x 135 ms. The same rule as 2664: a gesture's
    added cost is its whole added work, each piece once. So freshen starts every child with the silencing signal
    (lib/release_pages_signal) and makes ONE advisory call after the loop, covering exactly the uids the children would have
    touched, with index_ok true only if every child succeeded. It never raises. One uid stays one call."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = Path(tempfile.mkdtemp(prefix="release-board-freshen-")).resolve()
        try:
            cls.walk = _Walk(cls._tmp / "walk", count_calls=True)
            cls.walk.run()
        except BaseException:
            cls._cleanup()
            raise

    @classmethod
    def _cleanup(cls):
        root = cls._tmp / "walk" / "studio"
        if (root / ".git").exists():
            subprocess.run(["git", "-C", str(root), "worktree", "prune"], capture_output=True, env=_clean_env())
        shutil.rmtree(cls._tmp, ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        cls._cleanup()

    def freshen(self, uids):
        """(process, warns, the adapter calls it made) for projection_refresh.freshen(uids) run for real in the walk's Studio."""
        s = self.walk.s
        code = ("import json, sys; sys.path.insert(0, 'vault/tools'); from lib import projection_refresh as p; "
                f"print(json.dumps(p.freshen({list(uids)!r}, studio_root='.')))")
        s.drain_calls()
        done = subprocess.run([sys.executable, "-B", "-c", code], cwd=str(s.root), capture_output=True, text=True, env=s.env(), timeout=300)
        _planted(done.returncode == 0, f"freshen exited {done.returncode}: {done.stderr[-400:]}")
        return json.loads(done.stdout.strip().splitlines()[-1]), s.drain_calls()

    def test_freshen_of_two_uids_makes_one_call_covering_both(self):
        a, b = self.walk.plan, self.walk.task2
        warns, calls = self.freshen([a, b])
        self.assertEqual(warns, [], f"FIXTURE DID NOT PLANT: freshen warned: {warns}")
        self.assertEqual(len(calls), 1, f"freshen([a, b]) made {len(calls)} release-page calls, not one: {calls}")
        self.assertEqual((calls[0]["touched"], calls[0]["index_ok"]), ([a, b], True),
                         f"freshen([a, b])'s one call does not cover exactly the two uids with the index fresh: {calls}")

    def test_freshen_of_one_uid_makes_one_call(self):
        a = self.walk.plan
        _warns, calls = self.freshen([a])
        self.assertEqual([(c["touched"], c["index_ok"]) for c in calls], [([a], True)],
                         f"freshen([a]) did not make exactly one release-page call on a: {calls}")

    def test_a_failed_child_makes_the_one_call_with_index_ok_false(self):
        a, b = self.walk.plan, self.walk.task2
        tool = self.walk.s.root / "vault" / "tools" / "tropo-rebuild-index.py"
        original = tool.read_bytes()
        tool.write_text("import sys\nsys.exit(7)\n", encoding="utf-8")        # every child fails, as a broken indexer would
        try:
            warns, calls = self.freshen([a, b])
        finally:
            tool.write_bytes(original)
        self.assertEqual(len(warns), 2, f"FIXTURE DID NOT PLANT: two failing children should warn twice: {warns}")
        self.assertEqual([(c["touched"], c["index_ok"]) for c in calls], [([a, b], False)],
                         f"a failed child did not give ONE call with index_ok false: {calls}")

    def test_nothing_to_freshen_makes_no_call(self):
        warns, calls = self.freshen([])
        self.assertEqual((warns, calls), ([], []), f"freshen([]) warned or called the adapter: {warns} {calls}")

    def test_the_pages_after_freshen_are_what_a_forced_refresh_writes(self):
        """Page bytes must not depend on which call rendered them (A213 2664, 2689)."""
        self.freshen([self.walk.plan, self.walk.task2])
        before = self.walk.s.pages()
        done = self.walk.s.run("tropo-render-roadmap.py", "--refresh-releases")
        self.assertEqual(done.returncode, 0, f"the forced refresh failed: {done.stderr[-300:]}")
        self.assertEqual(self.walk.s.pages(), before, "a forced refresh changed a page freshen's one call had left")


_ONE_CALL = f"{MODULE}.OneReleasePageCallPerGesture"
_LIST_TEST = f"{_ONE_CALL}.test_list_add_makes_one_call_covering_the_list_and_the_record"
_CHILD_ENV = "env=release_pages_signal.child_env())\n"

CONTROLS.update({
    # ---- Argus 2664 / Metis 1458: one adapter call per gesture; each part of the cure, removed alone ----
    "one-call-list-child-not-told": dict(
        file="tropo-list.py",
        old=f", cwd=STUDIO,\n                              {_CHILD_ENV}",
        new=", cwd=STUDIO)\n",
        tests=[_LIST_TEST],
        phrases=["list add made 2 release-page calls, not one"]),
    "one-call-close-child-not-told": dict(
        file="tropo-close-task.py",
        old=f", cwd=STUDIO,\n                              {_CHILD_ENV}",
        new=", cwd=STUDIO)\n",
        tests=[f"{_ONE_CALL}.test_close_task_makes_one_call_on_its_uid"],
        phrases=["close-task did not make exactly one release-page call on its uid"]),
    "one-call-the-indexer-ignores-the-signal": dict(
        file="tropo-rebuild-index.py",
        old="        if not release_pages_signal.by_caller():\n",
        new="        if True:\n",
        tests=[_LIST_TEST],
        phrases=["list add made 2 release-page calls, not one"]),
    "one-call-a-bare-only-is-silenced": dict(
        file="tropo-rebuild-index.py",
        old="        if not release_pages_signal.by_caller():\n",
        new="        if False:\n",
        tests=[f"{_ONE_CALL}.test_a_bare_rebuild_index_only_still_makes_call_site_a_once"],
        phrases=["a bare `rebuild-index --only` (the hand-edit route) did not make exactly the one release-page call"]),
    "one-call-the-list-is-forgotten": dict(
        file="tropo-list.py",
        old="dict.fromkeys([str(list_uid or \"\").strip()]\n",
        new="dict.fromkeys([\"\"]\n",
        tests=[_LIST_TEST],
        phrases=["list add's one call does not cover the list and the record"]),
    "one-call-the-signal-is-never-set": dict(
        file="lib/release_pages_signal.py",
        old="    child[BY_CALLER_ENV] = \"1\"\n",
        new="    pass\n",
        tests=[_LIST_TEST],
        phrases=["list add made 2 release-page calls, not one"]),
})

_LIST_PATHS = f"{MODULE}.OneReleasePageCallOnEveryListPath"
_PLAIN_TEST = f"{_LIST_PATHS}.test_a_plain_list_row_change_makes_one_call_on_the_list_alone"
_NOACTOR_TEST = f"{_LIST_PATHS}.test_a_working_list_row_change_with_no_actor_makes_one_call_on_the_list_alone"
_NOCHANGE_TEST = f"{_LIST_PATHS}.test_a_set_that_changes_nothing_makes_no_call_on_either_path"
_PLAIN_CALL = ("        if is_change:\n"
               "            _refresh_release_pages_for_list(list_uid)   # a plain list sends no event: this is the gesture's one call\n"
               "        return 0\n")
_NOACTOR_CALL = ("        if is_change:\n"
                 "            _refresh_release_pages_for_list(list_uid)   # no event without an actor: this is the gesture's one call\n"
                 "        return EVENT_NOT_RECORDED_EXIT\n")

CONTROLS.update({
    # ---- Argus 2674: every path that silences the child makes the gesture's one call, on the list uid alone ----
    "list-paths-plain-list-call-removed": dict(              # the early return restored ahead of the call
        file="tropo-list.py", old=_PLAIN_CALL, new="        return 0\n",
        tests=[_PLAIN_TEST],
        phrases=["a row change on a plain list did not make exactly one release-page call on the list uid alone"]),
    "list-paths-no-actor-call-removed": dict(                # the early return restored ahead of the call
        file="tropo-list.py", old=_NOACTOR_CALL, new="        return EVENT_NOT_RECORDED_EXIT\n",
        tests=[_NOACTOR_TEST],
        phrases=["a row change on a working list with no actor did not make exactly one release-page call on the list uid alone"]),
    "list-paths-plain-list-calls-on-no-change": dict(        # the is_change guard dropped: a set that changed nothing started no child
        file="tropo-list.py", old=_PLAIN_CALL, new="        _refresh_release_pages_for_list(list_uid)\n        return 0\n",
        tests=[_NOCHANGE_TEST],
        phrases=["a set that changed nothing made release-page calls"]),
    "list-paths-no-actor-calls-on-no-change": dict(          # the same guard, on the other path
        file="tropo-list.py", old=_NOACTOR_CALL,
        new="        _refresh_release_pages_for_list(list_uid)\n        return EVENT_NOT_RECORDED_EXIT\n",
        tests=[_NOCHANGE_TEST],
        phrases=["a set that changed nothing made release-page calls"]),
    "list-paths-plain-list-union-carries-the-record": dict(  # AC10, nothing existing moves: 9a0190574 touched the list uid alone on this path
        file="tropo-list.py", old=_PLAIN_CALL,
        new="        if is_change:\n            _refresh_release_pages(before, row, index_ok=True, list_uid=list_uid)\n        return 0\n",
        tests=[_PLAIN_TEST],
        phrases=["a row change on a plain list did not make exactly one release-page call on the list uid alone"]),
})


_FRESHEN = f"{MODULE}.OneReleasePageCallPerFreshen"
_FRESHEN_TWO = f"{_FRESHEN}.test_freshen_of_two_uids_makes_one_call_covering_both"
_FRESHEN_ONE = f"{_FRESHEN}.test_freshen_of_one_uid_makes_one_call"
_FRESHEN_FAILED = f"{_FRESHEN}.test_a_failed_child_makes_the_one_call_with_index_ok_false"

CONTROLS.update({
    # ---- Argus 2689: freshen makes ONE call; each part of the cure, removed alone ----
    # Argus's control, measured: drop child_env in the lib and [a, b] reads 3, not 2 (the two children's calls PLUS the lib's own).
    "freshen-children-not-told": dict(
        file="lib/projection_refresh.py", old="                env=child_env,\n", new="",
        tests=[_FRESHEN_TWO],
        phrases=["freshen([a, b]) made 3 release-page calls, not one"]),
    "freshen-makes-no-call-of-its-own": dict(
        file="lib/projection_refresh.py", old="    if refresh_pages is not None:\n", new="    if False:\n",
        tests=[_FRESHEN_ONE],
        phrases=["freshen([a]) did not make exactly one release-page call on a"]),
    "freshen-index-ok-always-true": dict(
        file="lib/projection_refresh.py", old="                          index_ok=every_child_succeeded)\n",
        new="                          index_ok=True)\n",
        tests=[_FRESHEN_FAILED],
        phrases=["a failed child did not give ONE call with index_ok false"]),
    "freshen-covers-only-the-first-uid": dict(
        file="lib/projection_refresh.py",
        old="list(dict.fromkeys(targets)), gesture=\"projection-refresh\",", new="targets[:1], gesture=\"projection-refresh\",",
        tests=[_FRESHEN_TWO],
        phrases=["does not cover exactly the two uids"]),
})


# --------------------------------------------------------------------------- #
# The cheap path's index view from the SQLite image (A213 2774, 2795): the board #
# columns in `entries`, written by every writer from the one row builder, read   #
# by `_IndexView` when the image can be trusted, and the JSON-lines scan (the    #
# old view) when it cannot, with a status line that says so.                     #
# --------------------------------------------------------------------------- #

import contextlib  # noqa: E402
import importlib.util  # noqa: E402
import io  # noqa: E402
import sqlite3  # noqa: E402

from lib import index_board_columns, orient_context  # noqa: E402

_BV_IDENTITY = ("---\nstudio_id: beef0001\nmint_prefix: beef\ncreated: '2026-07-26'\nminted_by: fixture\nhq_registered: false\n"
                "schema_version: 1\nentity_name: board-view-studio\n---\n")
#: uid -> (front matter, body). Plans, an archived plan, a roadmap, notes that mention a trigger word in their title, a plain note, and a plan whose front matter
#: does not parse: every shape the view's fields are made of.
_BV_RECORDS = {
    "b0000001": ({"type": "release-plan", "title": "Release one", "status": "draft", "state": "active"}, "A plan.\n"),
    "b0000002": ({"type": "release-plan", "title": "Release zero", "status": "shipped", "state": "archived"}, "An archived plan.\n"),
    "b0000003": ({"type": "roadmap", "title": "The roadmap", "status": "active", "state": "active"}, "A roadmap.\n"),
    "b0000004": ({"type": "note", "title": "A note about the roadmap", "status": "active", "state": "active"}, "Note.\n"),
    "b0000005": ({"type": "note", "title": "release-plan notes and roadmap notes", "status": "active", "state": "active"}, "Note.\n"),
    "b0000006": ({"type": "note", "title": "A plain note", "status": "active", "state": "active"}, "Plain.\n"),
    "b0000007": ("type: release-plan\ntitle: [unclosed\nstate: active", "A plan whose YAML does not parse.\n"),
}


class _BoardViewStudio:
    """A small Studio whose index the REAL indexer builds (JSON lines, archive and SQLite image together)."""

    def __init__(self, case: unittest.TestCase) -> None:
        tmp = tempfile.mkdtemp(prefix="board-view-")
        case.addCleanup(shutil.rmtree, tmp, True)
        self.case = case
        self.root = Path(tmp).resolve() / "studio"
        (self.root / ".tropo").mkdir(parents=True)
        (self.root / ".tropo" / "studio-identity.md").write_text(_BV_IDENTITY, encoding="utf-8")
        (self.root / "vault" / "files").mkdir(parents=True)
        (self.root / "vault" / "capsules").mkdir()
        for uid, (front, body) in _BV_RECORDS.items():
            self.write(uid, front, body)
        done = self.indexer("--apply", "--skip-rehydrate")
        case.assertEqual(done.returncode, 0, "the fixture's index build failed:\n" + done.stdout[-1500:] + done.stderr[-1500:])
        self.sqlite_path = self.root / "vault" / "00-index.sqlite"
        case.assertTrue(self.archive_rows(), "the fixture has no archived row, so it does not cover the archive index")

    def write(self, uid: str, front, body: str = "Body.\n") -> None:
        text = front if isinstance(front, str) else "\n".join(f"{key}: {json.dumps(value)}" for key, value in front.items())
        (self.root / "vault" / "files" / f"{uid}.md").write_text(f"---\nuid: {json.dumps(uid)}\n{text}\n---\n\n{body}", encoding="utf-8")

    def indexer(self, *args) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory(prefix="board-view-telemetry-") as telemetry:
            env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith(("GIT_", "TROPO_"))}
            env.update({"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"})
            return subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-rebuild-index.py"), *args, "--vault-path", str(self.root)],
                                  capture_output=True, text=True, env=env, timeout=300)

    def jsonl_rows(self) -> list:
        """(the line's bytes, the row) of the current index and then the archive's."""
        found = []
        for name in ("vault/00-index.jsonl", "vault/00-archive-index.jsonl"):
            path = self.root / name
            if path.exists():
                found += [(line, json.loads(line)) for line in path.read_bytes().split(b"\n") if line.strip()]
        return found

    def archive_rows(self) -> list:
        path = self.root / "vault" / "00-archive-index.jsonl"
        return [line for line in path.read_bytes().split(b"\n") if line.strip()] if path.exists() else []

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(f"file:{self.sqlite_path}?mode=ro", uri=True)

    def make_old_image(self) -> None:
        """The image as an older indexer wrote it: the twelve original columns, no board columns."""
        legacy = ("uid", "type", "title", "status", "state", "created", "modified", "author", "extraction_scope", "member_of_primary", "acceptance_criteria", "fm_json")
        con = sqlite3.connect(self.sqlite_path)
        try:
            con.execute("CREATE TABLE entries_legacy (uid TEXT PRIMARY KEY, type TEXT, title TEXT, status TEXT, state TEXT, created TEXT, modified TEXT, "
                        "author TEXT, extraction_scope TEXT, member_of_primary TEXT, acceptance_criteria TEXT, fm_json TEXT)")
            con.execute(f"INSERT INTO entries_legacy SELECT {', '.join(legacy)} FROM entries")
            con.execute("DROP TABLE entries")
            con.execute("ALTER TABLE entries_legacy RENAME TO entries")
            con.commit()
        finally:
            con.close()

    def scan_view(self):
        view = adapter._IndexView.__new__(adapter._IndexView)
        view.ok, view.paths, view.uid_paths, view.by_type, view.mentioning, view.verdicts = True, set(), {}, {}, {}, {}
        view.source, view.fallback = "jsonl", None
        view._scan(self.root)
        return view


class _BoardScanView(adapter._IndexView):
    """The old view, whatever the image says: the JSON-lines scan only."""

    def __init__(self, root):
        self.ok, self.paths, self.uid_paths, self.by_type, self.mentioning, self.verdicts = True, set(), {}, {}, {}, {}
        self.source, self.fallback = "jsonl", None
        self._scan(root)


def _board_view_differences(view, scan) -> list:
    """The fields in which the SQLite view differs from the JSON-lines scan (the plan homes' paths only: that is all the SQLite view holds of `paths`)."""
    homes = tuple(home + "/" for home in adapter._PLAN_HOMES)
    sorted_lists = lambda mapping: {key: sorted(value) for key, value in mapping.items()}   # noqa: E731
    differences = []
    if view.paths != {path for path in scan.paths if path.startswith(homes)}:
        differences.append("paths")
    if sorted_lists(view.by_type) != sorted_lists(scan.by_type):
        differences.append("by_type")
    if sorted_lists(view.mentioning) != sorted_lists(scan.mentioning):
        differences.append("mentioning")
    if view.verdicts != scan.verdicts:
        differences.append("verdicts")
    if any(sorted(view.uid_paths.get(uid, ())) != sorted(paths) for uid, paths in scan.uid_paths.items()):
        differences.append("uid_paths")
    if view.uid_paths.get("ffffffff", ()) != ():
        differences.append("uid_paths of an unknown uid")
    return differences


class TheBoardColumnsAreWrittenByEveryWriter(unittest.TestCase):
    """Every writer of an `entries` row fills the board columns from the one row builder, so each row's columns are what `index_board_columns.values` makes of the
    JSON-lines row the same transaction wrote."""

    def setUp(self) -> None:
        self.studio = _BoardViewStudio(self)

    def assert_every_row_filled(self, when: str) -> None:
        with contextlib.closing(self.studio.connect()) as con:
            columns = {row[0]: row[1:] for row in con.execute(
                "SELECT uid, " + ", ".join(index_board_columns.NAMES) + " FROM entries")}
        rows = self.studio.jsonl_rows()
        self.assertEqual({row["uid"] for _line, row in rows}, set(columns), f"{when}: the image and the JSON lines hold different rows")
        for line, row in rows:
            with self.subTest(when=when, uid=row["uid"]):
                self.assertEqual(index_board_columns.values(row, line), columns[row["uid"]],
                                 f"{when}: the board columns of {row['uid']} are not what its JSON-lines row makes of them")

    def test_the_full_build_fills_every_row(self) -> None:
        self.assert_every_row_filled("after the full build")
        with contextlib.closing(self.studio.connect()) as con:
            mention = dict(con.execute("SELECT uid, board_mentions FROM entries WHERE uid IN ('b0000004', 'b0000005', 'b0000006')"))
            typed = dict(con.execute("SELECT uid, board_type FROM entries WHERE board_type IS NOT NULL"))
        self.assertEqual({"b0000004": 2, "b0000005": 3, "b0000006": 0}, mention, "the mention bits are not release-plan=1, roadmap=2")
        self.assertEqual({"b0000001": "release-plan", "b0000002": "release-plan", "b0000003": "roadmap", "b0000007": "release-plan"}, typed)

    def test_freshen_one_fills_the_row_it_writes(self) -> None:
        self.studio.write("b0000006", {"type": "note", "title": "A plain note, now about the roadmap", "status": "active", "state": "active"})
        done = self.studio.indexer("--only", "b0000006")
        self.assertEqual(done.returncode, 0, done.stdout[-800:] + done.stderr[-800:])
        self.assert_every_row_filled("after --only")
        with contextlib.closing(self.studio.connect()) as con:
            self.assertEqual(2, con.execute("SELECT board_mentions FROM entries WHERE uid = 'b0000006'").fetchone()[0], "--only did not refresh the mention bits")

    def test_freshen_many_fills_the_rows_it_writes(self) -> None:
        self.studio.write("b0000004", {"type": "note", "title": "A note about nothing", "status": "active", "state": "active"})
        self.studio.write("b0000006", {"type": "release-plan", "title": "A plain note, retyped", "status": "draft", "state": "active"})
        spec = importlib.util.spec_from_file_location("rebuild_index_board_view", str(TOOLS / "tropo-rebuild-index.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules["rebuild_index_board_view"] = module
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            spec.loader.exec_module(module)
            with tempfile.TemporaryDirectory(prefix="board-view-telemetry-") as telemetry, mock.patch.dict(
                    os.environ, {"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"}):
                code = module.freshen_many(["b0000004", "b0000006"], self.studio.root)
        self.assertEqual(0, code)
        self.assert_every_row_filled("after freshen_many")
        with contextlib.closing(self.studio.connect()) as con:
            mention = con.execute("SELECT board_mentions FROM entries WHERE uid = 'b0000004'").fetchone()[0]
            kind = con.execute("SELECT board_type FROM entries WHERE uid = 'b0000006'").fetchone()[0]
        self.assertEqual((0, "release-plan"), (mention, kind), "freshen_many did not refresh both rows")

    def test_a_removal_leaves_every_other_row_filled(self) -> None:
        (self.studio.root / "vault" / "files" / "b0000005.md").unlink()
        done = self.studio.indexer("--remove", "b0000005")
        self.assertEqual(done.returncode, 0, done.stdout[-800:] + done.stderr[-800:])
        self.assert_every_row_filled("after --remove")

    def test_there_is_one_insert_and_one_mapping(self) -> None:
        """No writer carries its own copy: the single INSERT into `entries` is `_entry_insert`'s, and the mapping is `index_board_columns.values`, called once."""
        source = (TOOLS / "tropo-rebuild-index.py").read_text(encoding="utf-8")
        self.assertEqual(1, len(re.findall(r"INSERT OR REPLACE INTO entries\b", source)), "an INSERT into entries other than _entry_insert's exists")
        # The ONE mapping is `index_board_columns.values`; the indexer calls it from the row builder and, since A213 2814 (R6), from the dependent update. The calls stay
        # in those two functions: a writer that maps the record itself, or a third call, fails here.
        self.assertEqual(2, source.count("index_board_columns.values("), "the board columns are mapped from the record in more than the two sanctioned places")
        for function in ("def _record_to_index_rows", "def _entry_fm_update"):
            start = source.index(function)
            stop = source.index("\ndef ", start + 1)
            self.assertIn("index_board_columns.values(", source[start:stop], f"{function} no longer maps the record through the one mapping")
        self.assertEqual([], [n for n, line in enumerate(source.splitlines(), 1) if "board_path" in line or "board_mentions" in line],
                         "the indexer names a board column itself; the set is defined once in lib/index_board_columns")


class TheBoardReadsTheSqliteImage(unittest.TestCase):
    def setUp(self) -> None:
        self.studio = _BoardViewStudio(self)

    def test_a_current_image_is_read_by_sqlite_and_says_nothing(self) -> None:
        del adapter._NOTES[:]
        view = adapter._IndexView(self.studio.root)
        self.assertEqual(("sqlite", None), (view.source, view.fallback), "a current image was not read by the SQLite view")
        self.assertEqual([], adapter._NOTES, "a current image left a note")

    def test_the_sqlite_view_equals_the_scan_field_for_field(self) -> None:
        self.assertEqual([], _board_view_differences(adapter._IndexView(self.studio.root), self.studio.scan_view()),
                         "the SQLite view differs from the JSON-lines scan")

    def test_the_cheap_path_answers_the_same_from_either_view(self) -> None:
        sidecars = adapter._sidecars(self.studio.root)
        for touched in (["b0000006"], ["b0000004"], ["b0000001"], ["b0000003"], ["b0000006", "b0000005"], ["b0000007"]):
            with self.subTest(touched=touched):
                from_sqlite = adapter._quick_unaffected(self.studio.root, touched, [], sidecars)
                with mock.patch.object(adapter, "_IndexView", _BoardScanView):
                    from_scan = adapter._quick_unaffected(self.studio.root, touched, [], sidecars)
                self.assertEqual(from_scan, from_sqlite, "the cheap path answers differently from the SQLite view")


class AnImageTheBoardCannotTrustIsReadByTheScan(unittest.TestCase):
    """Correctness first (A213 2795 (3)): an absent, older or incompatible image is not read; the JSON lines are, the answer is the same, and the call says so."""

    def setUp(self) -> None:
        self.studio = _BoardViewStudio(self)
        self.sidecars = adapter._sidecars(self.studio.root)

    def view_and_note(self):
        del adapter._NOTES[:]
        view = adapter._IndexView(self.studio.root)
        return view, list(adapter._NOTES)

    def assert_read_by_the_scan(self, why: str) -> None:
        view, notes = self.view_and_note()
        self.assertEqual("jsonl", view.source, f"the view still read the SQLite image ({why})")
        self.assertIn(why, view.fallback or "", f"the fallback does not say why: {view.fallback!r}")
        self.assertTrue(notes and "JSON lines" in notes[0] and why in notes[0], f"no note says so: {notes}")
        self.assertEqual([], _board_view_differences_scan_only(view, self.studio.scan_view()), "the fallback view differs from the scan")
        self.assertTrue(adapter._quick_unaffected(self.studio.root, ["b0000006"], [], self.sidecars), "the cheap path no longer answers on the fallback view")

    def test_an_image_without_the_board_columns(self) -> None:
        self.studio.make_old_image()
        self.assert_read_by_the_scan("predates the board columns")

    def test_an_image_older_than_the_json_lines(self) -> None:
        newer = os.stat(self.studio.sqlite_path).st_mtime_ns + 5_000_000_000
        os.utime(self.studio.root / "vault" / "00-index.jsonl", ns=(newer, newer))
        self.assert_read_by_the_scan("older than vault/00-index.jsonl")

    def test_an_image_with_a_row_written_without_the_columns(self) -> None:
        con = sqlite3.connect(self.studio.sqlite_path)
        try:
            con.execute("UPDATE entries SET board_mentions = NULL WHERE uid = 'b0000005'")
            con.commit()
        finally:
            con.close()
        self.assert_read_by_the_scan("lack the board columns")

    def test_no_current_json_lines_file_is_doubt_whatever_the_image_holds(self) -> None:
        """A Studio whose current JSON-lines index is gone has no index to find plans in: the view is not ok (the full computation runs), as it always was."""
        (self.studio.root / "vault" / "00-index.jsonl").unlink()
        view, notes = self.view_and_note()
        self.assertEqual("jsonl", view.source, "the SQLite image answered for an index whose current JSON-lines file is gone")
        self.assertFalse(view.ok, "a missing current JSON-lines index was not doubt")
        self.assertIn("there is no vault/00-index.jsonl", view.fallback or "")
        self.assertFalse(adapter._quick_unaffected(self.studio.root, ["b0000006"], [], self.sidecars), "the cheap path answered with no current index file")

    def test_an_image_that_cannot_be_read(self) -> None:
        self.studio.sqlite_path.write_bytes(b"this is not a database" * 100)
        self.assert_read_by_the_scan("could not be read")

    def test_the_status_line_a_gesture_prints(self) -> None:
        """`_call` prints the note on stderr, the one line a caller sees, when the call read the JSON lines."""
        self.studio.make_old_image()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = adapter._call(self.studio.root, "test", lambda root, spelled: (adapter._quick_unaffected(root, ["b0000006"], [], {}), {})[1])
        self.assertIn("index read from the JSON lines", result.line or "", "the call's line does not say the JSON lines were read")
        self.assertIn("index read from the JSON lines", err.getvalue(), "the status line was not printed")

    def test_a_freshen_on_an_old_image_still_works_and_leaves_it_old(self) -> None:
        self.studio.make_old_image()
        self.studio.write("b0000006", {"type": "note", "title": "A plain note, edited", "status": "active", "state": "active"})
        done = self.studio.indexer("--only", "b0000006")
        self.assertEqual(done.returncode, 0, done.stdout[-800:] + done.stderr[-800:])
        with contextlib.closing(self.studio.connect()) as con:
            names = {row[1] for row in con.execute("PRAGMA table_info(entries)")}
            title = con.execute("SELECT title FROM entries WHERE uid = 'b0000006'").fetchone()[0]
        self.assertEqual("A plain note, edited", title, "the freshen did not write the row")
        self.assertFalse(set(index_board_columns.NAMES) & names, "a freshen added the board columns to an old image")


def _board_view_differences_scan_only(view, scan) -> list:
    """A fallback view IS the scan: every field, including all paths."""
    return [name for name in ("ok", "paths", "by_type", "mentioning", "verdicts") if getattr(view, name) != getattr(scan, name)]


class OrientRecordsDoNotChange(unittest.TestCase):
    """`lib/orient_context._records` merges every non-null column of a row into the record it returns: the board's columns are the board's, so the record
    of a uid is the same before and after they exist (A213 2795 (1))."""

    def test_the_records_are_identical_with_and_without_the_board_columns(self) -> None:
        studio = _BoardViewStudio(self)
        visible = {row["uid"] for _line, row in studio.jsonl_rows()}
        with contextlib.closing(studio.connect()) as con:
            with_columns = orient_context._records(con, visible)
        studio.make_old_image()
        with contextlib.closing(studio.connect()) as con:
            without_columns = orient_context._records(con, visible)
        self.assertEqual(set(visible), set(with_columns))
        self.assertEqual(without_columns, with_columns, "orient's records changed when the board columns were added")
        for uid, record in with_columns.items():
            self.assertEqual([], [key for key in record if index_board_columns.is_board_column(key)], f"{uid}'s record carries a board column")


def _load_indexer():
    spec = importlib.util.spec_from_file_location("rebuild_index_board_cert", str(TOOLS / "tropo-rebuild-index.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules["rebuild_index_board_cert"] = module
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        spec.loader.exec_module(module)
    return module


class TheBoardColumnsAreTrustedOnlyWhileTheyAreCertified(unittest.TestCase):
    """A213 2814 (Path A, Metis 1586): the cheap path trusts the board columns only when the image says they were kept coherent with the SEALED generation the
    index is at. R1 the image records `certified_generation`; R2 the cheap path reads the columns only when it equals the sealed generation (the one in the image's
    embedded ratchet evidence), else it scans; R3 a full rebuild certifies; R4 an incremental writer advances the certification only from a certified state; R5 a
    writer that does not keep the columns (`route_record`) never certifies, so the generation moves past it by construction; R6 the `fm_json`-only update keeps
    the row's columns through the one mapping."""

    def setUp(self) -> None:
        self.studio = _BoardViewStudio(self)
        self.sidecars = adapter._sidecars(self.studio.root)

    # -- what the image says -------------------------------------------------------------------- #

    def generations(self) -> tuple:
        """(the certified generation, the sealed generation) of the image, each None when the image does not say."""
        with contextlib.closing(self.studio.connect()) as con:
            return index_board_columns.certified_generation(con), index_board_columns.sealed_generation(con)

    def ratchet_file_generation(self) -> int:
        return json.loads((self.studio.root / index_surfaces.INDEX_RATCHET_RELATIVE_PATH).read_text(encoding="utf-8"))["generation"]

    def view(self):
        del adapter._NOTES[:]
        return adapter._IndexView(self.studio.root)

    def assert_trusted_and_equal(self, when: str) -> None:
        view = self.view()
        self.assertEqual(("sqlite", None), (view.source, view.fallback), f"{when}: the cheap path did not trust a coherent image ({view.fallback})")
        self.assertEqual([], _board_view_differences(view, self.studio.scan_view()), f"{when}: the SQLite view differs from the JSON-lines scan")
        certified, sealed = self.generations()
        self.assertEqual(certified, sealed, f"{when}: a trusted image is certified for a generation other than the sealed one")

    def assert_untrusted_and_equal(self, when: str) -> None:
        view = self.view()
        self.assertEqual("jsonl", view.source, f"{when}: the cheap path still read the SQLite image's board columns")
        self.assertIn("certified", view.fallback or "", f"{when}: the fallback does not say the columns are not certified: {view.fallback!r}")
        self.assertTrue(adapter._NOTES and "JSON lines" in adapter._NOTES[0], f"{when}: no note says the JSON lines were read")
        self.assertEqual([], _board_view_differences_scan_only(view, self.studio.scan_view()), f"{when}: the fallback view differs from the scan")

    def sealed_retype(self, uid: str, new_type: str) -> None:
        """Metis's probe (1586): retype one row through the sealed writer, as a tool does that writes the JSON lines and knows nothing of the board's columns. The
        JSON lines now hold the new type; the SQLite image's `entries` row does not, and its file is newer than the JSON lines."""
        row = next(dict(row) for _line, row in self.studio.jsonl_rows() if row["uid"] == uid)
        row["type"] = new_type
        index_surfaces.route_record(self.studio.root, row)

    def freshen_one(self, uid: str) -> None:
        done = self.studio.indexer("--only", uid)
        self.assertEqual(done.returncode, 0, done.stdout[-800:] + done.stderr[-800:])

    # -- the tests ------------------------------------------------------------------------------ #

    def test_a_full_build_certifies_the_generation_it_is_sealed_at(self) -> None:
        certified, sealed = self.generations()
        self.assertIsNotNone(certified, "the full build left no certification")
        self.assertEqual((certified, sealed), (self.ratchet_file_generation(),) * 2,
                         "the certification, the image's embedded generation and the ratchet file's generation are not one number")
        self.assert_trusted_and_equal("after the full build")

    def test_route_record_leaves_the_image_untrusted_and_the_cheap_path_still_equals_the_scan(self) -> None:
        self.sealed_retype("b0000006", "release-plan")
        certified, sealed = self.generations()
        self.assertEqual(sealed, certified + 1, f"the sealed writer did not move the generation past the certification ({certified}, {sealed})")
        self.assertTrue(any(row["type"] == "release-plan" for _l, row in self.studio.jsonl_rows() if row["uid"] == "b0000006"),
                        "FIXTURE DID NOT PLANT: the JSON lines do not hold the retyped row")
        newest = max(os.stat(self.studio.root / name).st_mtime_ns for name in ("vault/00-index.jsonl", "vault/00-archive-index.jsonl"))
        self.assertGreaterEqual(os.stat(self.studio.sqlite_path).st_mtime_ns, newest,
                                "FIXTURE DID NOT PLANT: the image is older than the JSON lines, so the mtime check alone would catch it")
        self.assert_untrusted_and_equal("after a sealed route_record")
        for touched in (["b0000006"], ["b0000001"], ["b0000003"]):
            with self.subTest(touched=touched):
                from_view = adapter._quick_unaffected(self.studio.root, touched, [], self.sidecars)
                with mock.patch.object(adapter, "_IndexView", _BoardScanView):
                    from_scan = adapter._quick_unaffected(self.studio.root, touched, [], self.sidecars)
                self.assertEqual(from_scan, from_view, "the cheap path answers differently from the scan after a sealed route_record")

    def test_a_freshen_after_route_record_does_not_re_certify_a_stale_image(self) -> None:
        self.sealed_retype("b0000006", "release-plan")
        self.freshen_one("b0000004")
        certified, sealed = self.generations()
        self.assertNotEqual(certified, sealed, "an unrelated freshen certified an image a sealed route_record had left stale")
        self.assert_untrusted_and_equal("after route_record then an unrelated --only")

    def test_a_full_rebuild_re_certifies(self) -> None:
        self.sealed_retype("b0000006", "release-plan")
        self.assert_untrusted_and_equal("after a sealed route_record")
        done = self.studio.indexer("--apply", "--skip-rehydrate")
        self.assertEqual(done.returncode, 0, done.stdout[-800:] + done.stderr[-800:])
        self.assert_trusted_and_equal("after a full rebuild")

    def test_a_freshen_from_a_certified_state_stays_trusted(self) -> None:
        self.studio.write("b0000006", {"type": "note", "title": "A plain note, now about the roadmap", "status": "active", "state": "active"})
        self.freshen_one("b0000006")
        self.assert_trusted_and_equal("after --only")
        indexer = _load_indexer()
        self.studio.write("b0000004", {"type": "note", "title": "A note about nothing", "status": "active", "state": "active"})
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with tempfile.TemporaryDirectory(prefix="board-cert-telemetry-") as telemetry, mock.patch.dict(
                    os.environ, {"TROPO_TELEMETRY_ROOT": telemetry, "TROPO_ORIGIN": "test"}):
                code = indexer.freshen_many(["b0000004", "b0000006"], self.studio.root)
        self.assertEqual(0, code)
        self.assert_trusted_and_equal("after freshen_many")
        (self.studio.root / "vault" / "files" / "b0000005.md").unlink()
        done = self.studio.indexer("--remove", "b0000005")
        self.assertEqual(done.returncode, 0, done.stdout[-800:] + done.stderr[-800:])
        self.assert_trusted_and_equal("after --remove")

    def test_an_image_with_the_columns_but_no_certification_is_read_by_the_scan(self) -> None:
        """An image the previous build wrote (columns, no certification) is not trusted until its next full rebuild."""
        con = sqlite3.connect(self.studio.sqlite_path)
        try:
            con.execute(f"DROP TABLE {index_board_columns.CERT_TABLE}")
            con.commit()
        finally:
            con.close()
        self.assert_untrusted_and_equal("with no certification")

    def test_an_image_that_does_not_say_its_sealed_generation_is_read_by_the_scan(self) -> None:
        con = sqlite3.connect(self.studio.sqlite_path)
        try:
            con.execute("DROP TABLE index_ratchet_metadata")
            con.commit()
        finally:
            con.close()
        self.assert_untrusted_and_equal("with no sealed generation")

    def test_the_dependent_update_keeps_its_row_coherent(self) -> None:
        """R6. A record the gardener changed that the batch did not request is rewritten in `fm_json` ALONE in the old code; now through `_entry_fm_update`, which
        sets its board columns from the one mapping in the same statement. Here: the row of a plain note is rewritten as a record that mentions the roadmap."""
        indexer = _load_indexer()
        record = next(dict(row) for _line, row in self.studio.jsonl_rows() if row["uid"] == "b0000006")
        record["title"] = "A plain note, changed by the gardener to mention the roadmap"
        con = sqlite3.connect(self.studio.sqlite_path)
        try:
            self.assertEqual(0, con.execute("SELECT board_mentions FROM entries WHERE uid = 'b0000006'").fetchone()[0], "FIXTURE DID NOT PLANT")
            indexer._entry_fm_update(con)(record)
            row = con.execute("SELECT fm_json, " + ", ".join(index_board_columns.NAMES) + " FROM entries WHERE uid = 'b0000006'").fetchone()
        finally:
            con.close()
        self.assertEqual(record["title"], json.loads(row[0])["title"], "the update did not write fm_json")
        self.assertEqual(index_board_columns.values(record, row[0]), tuple(row[1:]),
                         "the dependent update left the row's board columns as they were")
        self.assertEqual(2, row[1 + index_board_columns.NAMES.index("board_mentions")], "the roadmap bit is not set")

    def test_the_dependent_update_on_an_old_image_writes_fm_json_alone(self) -> None:
        self.studio.make_old_image()
        indexer = _load_indexer()
        record = next(dict(row) for _line, row in self.studio.jsonl_rows() if row["uid"] == "b0000006")
        record["title"] = "Changed"
        con = sqlite3.connect(self.studio.sqlite_path)
        try:
            indexer._entry_fm_update(con)(record)
            self.assertEqual("Changed", json.loads(con.execute("SELECT fm_json FROM entries WHERE uid = 'b0000006'").fetchone()[0])["title"])
        finally:
            con.close()

    def test_the_only_sql_that_writes_an_entries_row_is_the_registered_helpers(self) -> None:
        """The structural guard behind R6: every statement that inserts or updates `entries` is `_entry_insert`'s or `_entry_fm_update`'s; the call sites use them
        (a future writer that adds its own UPDATE fails here, and so cannot move a row past its columns)."""
        source = (TOOLS / "tropo-rebuild-index.py").read_text(encoding="utf-8")
        self.assertEqual(1, len(re.findall(r"INSERT OR REPLACE INTO entries\b", source)), "an INSERT into entries other than _entry_insert's exists")
        self.assertEqual(1, len(re.findall(r"UPDATE entries\b", source)), "an UPDATE of entries other than _entry_fm_update's exists")
        update_at = source.index("UPDATE entries")
        helper_at = source.index("def _entry_fm_update")
        self.assertTrue(helper_at < update_at < helper_at + 1500, "the single UPDATE of entries is not inside _entry_fm_update")
        self.assertIn("_entry_fm_update(conn)", source[source.index("def freshen_many"):], "freshen_many does not use _entry_fm_update")

    def test_the_certification_is_advanced_in_one_place(self) -> None:
        """R4 holds for every incremental writer because they all go through `_prepare_sqlite_image`: there is exactly one `advance` call, in it."""
        source = (TOOLS / "tropo-rebuild-index.py").read_text(encoding="utf-8")
        self.assertEqual(1, source.count("index_board_columns.advance("), "the certification is advanced in more or fewer places than one")
        start = source.index("def _prepare_sqlite_image")
        self.assertTrue(start < source.index("index_board_columns.advance(") < source.index("def _projection_record_from_bytes"),
                        "the one advance is not inside _prepare_sqlite_image")
        self.assertEqual(1, source.count("index_board_columns.certify("), "a full build certifies in more or fewer places than one")


_BV = MODULE
_BV_CERT = f"{_BV}.TheBoardColumnsAreTrustedOnlyWhileTheyAreCertified"
_BV_COLUMNS = f"{_BV}.TheBoardColumnsAreWrittenByEveryWriter"
_BV_READS = f"{_BV}.TheBoardReadsTheSqliteImage"
_BV_FALLBACK = f"{_BV}.AnImageTheBoardCannotTrustIsReadByTheScan"
_BV_ORIENT = f"{_BV}.OrientRecordsDoNotChange"
CONTROLS.update({
    # the stale-image check: without it an image older than the JSON lines is read as if current
    "board-view-staleness-check-removed": dict(
        file="lib/release_board_refresh.py",
        old=("            if os.stat(os.path.join(str(root), name)).st_mtime_ns > image_time:\n"
             "                return f\"the SQLite image is older than {name}\"\n"),
        new="            if False:\n                return f\"the SQLite image is older than {name}\"\n",
        tests=[f"{_BV_FALLBACK}.test_an_image_older_than_the_json_lines"],
        phrases=["the view still read the SQLite image (older than vault/00-index.jsonl)"]),
    "board-view-column-check-removed": dict(
        file="lib/release_board_refresh.py",
        old="            if not set(index_board_columns.NAMES) <= have:\n                return \"the SQLite image predates the board columns\"\n",
        new="",
        tests=[f"{_BV_FALLBACK}.test_an_image_without_the_board_columns"],
        phrases=["the fallback does not say why"]),
    "board-view-null-rows-ignored": dict(
        file="lib/release_board_refresh.py",
        old="            if connection.execute(\"SELECT 1 FROM entries WHERE board_mentions IS NULL LIMIT 1\").fetchone() is not None:\n"
            "                return \"some rows of the SQLite image lack the board columns\"\n",
        new="",
        tests=[f"{_BV_FALLBACK}.test_an_image_with_a_row_written_without_the_columns"],
        phrases=["the view still read the SQLite image (lack the board columns)"]),
    # a missing current JSON-lines index must still be doubt: the image alone does not answer for it
    "board-view-missing-current-file-ignored": dict(
        file="lib/release_board_refresh.py",
        old="            if number == 0:\n                return f\"there is no {name}\"\n            continue",
        new="            continue",
        tests=[f"{_BV_FALLBACK}.test_no_current_json_lines_file_is_doubt_whatever_the_image_holds"],
        phrases=["the SQLite image answered for an index whose current JSON-lines file is gone"]),
    # the reader never takes the SQLite image
    "board-view-always-scans": dict(
        file="lib/release_board_refresh.py",
        old="    database = os.path.join(str(root), _SQLITE_IMAGE)\n    try:\n        image_time",
        new="    return \"there is no SQLite image\"\n    database = os.path.join(str(root), _SQLITE_IMAGE)\n    try:\n        image_time",
        tests=[f"{_BV_READS}.test_a_current_image_is_read_by_sqlite_and_says_nothing"],
        phrases=["a current image was not read by the SQLite view"]),
    # a mention bit dropped in the shared mapping: the writers and the scan then disagree, and only the independent scan sees it
    "board-values-roadmap-bit-dropped": dict(
        file="lib/index_board_columns.py",
        old="        bits |= WORD_BIT[word]\n",
        new="        bits |= WORD_BIT[word] if word != \"roadmap\" else 0\n",
        tests=[f"{_BV_READS}.test_the_sqlite_view_equals_the_scan_field_for_field"],
        phrases=["the SQLite view differs from the JSON-lines scan"]),
    # a writer that stays on the twelve original columns
    "board-writers-stay-on-the-legacy-columns": dict(
        file="tropo-rebuild-index.py",
        old="    columns = _ENTRY_COLUMNS if set(index_board_columns.NAMES) <= have else _ENTRY_LEGACY_COLUMNS\n",
        new="    columns = _ENTRY_LEGACY_COLUMNS\n",
        tests=[f"{_BV_COLUMNS}.test_the_full_build_fills_every_row", f"{_BV_COLUMNS}.test_freshen_one_fills_the_row_it_writes"],
        phrases=["are not what its JSON-lines row makes of them"]),
    # orient's merge without the exclusion
    "orient-merges-the-board-columns": dict(
        file="lib/orient_context.py",
        old=" and not index_board_columns.is_board_column(key)})\n",
        new="})\n",
        tests=[f"{_BV_ORIENT}.test_the_records_are_identical_with_and_without_the_board_columns"],
        phrases=["orient's records changed when the board columns were added"]),
    # ---- A213 2814 (Path A): the board columns are trusted only while certified for the sealed generation; each rule, removed alone ----
    # R2: the reader ignores the certification, so a sealed route_record's stale columns are read behind the fresh mtime (Metis's probe)
    "board-view-certification-ignored": dict(
        file="lib/release_board_refresh.py",
        old="            if certified is None or sealed is None or certified != sealed:\n",
        new="            if False:\n",
        tests=[f"{_BV_CERT}.test_route_record_leaves_the_image_untrusted_and_the_cheap_path_still_equals_the_scan"],
        phrases=["after a sealed route_record: the cheap path still read the SQLite image's board columns"]),
    # R4: an incremental writer certifies an image that was not certified for the generation it was at
    "board-advance-certifies-a-stale-image": dict(
        file="lib/index_board_columns.py",
        old="    if sealed is None or certified != sealed:\n        return False\n",
        new="    if sealed is None:\n        return False\n",
        tests=[f"{_BV_CERT}.test_a_freshen_after_route_record_does_not_re_certify_a_stale_image"],
        phrases=["an unrelated freshen certified an image a sealed route_record had left stale"]),
    # R4: the incremental writers never advance, so the first freshen leaves a certified image untrusted
    "board-freshen-never-advances": dict(
        file="tropo-rebuild-index.py",
        old="        index_board_columns.advance(conn)\n        conn.commit()\n",
        new="        conn.commit()\n",
        tests=[f"{_BV_CERT}.test_a_freshen_from_a_certified_state_stays_trusted"],
        phrases=["after --only: the cheap path did not trust a coherent image"]),
    # R3: a full build does not certify
    "board-full-build-does-not-certify": dict(
        file="tropo-rebuild-index.py",
        old="        index_board_columns.certify(conn, index_surfaces.next_sealed_generation(vault_root))\n",
        new="",
        tests=[f"{_BV_CERT}.test_a_full_build_certifies_the_generation_it_is_sealed_at",
               f"{_BV_CERT}.test_a_full_rebuild_re_certifies"],
        phrases=["the full build left no certification", "after a full rebuild: the cheap path did not trust a coherent image"]),
    # R3: the full build certifies the wrong number, so the image is never trusted (or, were it off the other way, a later generation would be)
    "board-next-generation-off-by-one": dict(
        file="lib/index_surfaces.py",
        old="    return max((evidence.get(\"generation\", 0) for evidence in priors), default=0) + 1\n",
        new="    return max((evidence.get(\"generation\", 0) for evidence in priors), default=0) + 2\n",
        tests=[f"{_BV_CERT}.test_a_full_build_certifies_the_generation_it_is_sealed_at"],
        phrases=["the certification, the image's embedded generation and the ratchet file's generation are not one number"]),
    # R6: the dependent update writes fm_json alone, the way it did before
    "board-dependent-update-skips-the-board-columns": dict(
        file="tropo-rebuild-index.py",
        old="    with_board = set(index_board_columns.NAMES) <= have\n    columns = ('fm_json',)",
        new="    with_board = False\n    columns = ('fm_json',)",
        tests=[f"{_BV_CERT}.test_the_dependent_update_keeps_its_row_coherent"],
        phrases=["the dependent update left the row's board columns as they were"]),
    # R6: freshen_many goes back to its own raw UPDATE
    "board-dependent-update-bypasses-the-helper": dict(
        file="tropo-rebuild-index.py",
        old="                update_entry(record)\n",
        new="                conn.execute('UPDATE entries SET fm_json = ? WHERE uid = ?', (json.dumps(record, separators=(',', ':')), uid))\n",
        tests=[f"{_BV_CERT}.test_the_only_sql_that_writes_an_entries_row_is_the_registered_helpers"],
        phrases=["an UPDATE of entries other than _entry_fm_update's exists"]),
})


# ---- AC10, amended for v1.103: the 150 ms figure is reported, never a gate (talos-t114) ----
_UC = f"{MODULE}.ExistingBoardsAndCallersAreUnchanged"   # AC10's locked class: its command collects only this
CONTROLS.update({
    # the strict assertion comes back: a figure over the target fails the cost test again
    "ac10-target-miss-fails-the-cost-test": dict(
        file="tests/test_release_board_refresh_f015075f4be2.py",
        old="window's records): {line}\", file=sys.stderr)\n",
        new="window's records): {line}\", file=sys.stderr)\n"
            "        self.assertLess(call + import_seconds, B_UNAFFECTED_TARGET_SECONDS, 'gated')\n",
        tests=[f"{_UC}.test_a_miss_alone_does_not_fail_the_cost_test"],
        phrases=["a figure over the target failed the cost test"]),
    # the report line loses the target it is measured against: the cost test's completeness check goes red
    "ac10-report-line-drops-the-target": dict(
        file="tests/test_release_board_refresh_f015075f4be2.py",
        old='    return (f"{side} the {target_seconds * 1000:.0f} ms engineering target: {total * 1000:.1f} ms "\n',
        new='    return (f"{side}: {total * 1000:.1f} ms "\n',
        tests=[f"{MODULE}.ExistingBoardsAndCallersAreUnchanged.test_the_unaffected_call_reports_its_cost_against_the_target"],
        phrases=["the report line is incomplete"]),
    # the report is never printed: the miss is no longer visible where the test runs
    "ac10-report-line-is-not-printed": dict(
        file="tests/test_release_board_refresh_f015075f4be2.py",
        old="window's records): {line}\", file=sys.stderr)\n",
        new="window's records): \", file=sys.stderr)\n",
        tests=[f"{_UC}.test_a_miss_alone_does_not_fail_the_cost_test"],
        phrases=["the miss was not reported"]),
    # a miss is relabelled: it no longer reads as OVER
    "ac10-miss-relabelled-within": dict(
        file="tests/test_release_board_refresh_f015075f4be2.py",
        old='    side = "within" if total < target_seconds else "OVER"\n',
        new='    side = "within"\n',
        tests=[f"{_UC}.test_a_miss_is_reported_as_over_and_is_never_called_a_pass"],
        phrases=["a figure over the target was not reported as over"]),
    # an unusable figure (negative, NaN) is reported as a figure
    "ac10-unusable-figure-reads-as-measured": dict(
        file="tests/test_release_board_refresh_f015075f4be2.py",
        old="    if not all(isinstance(v, (int, float)) and v >= 0 for v in figures):   # NaN fails v >= 0 too\n",
        new="    if not all(isinstance(v, (int, float)) for v in figures):\n",
        tests=[f"{_UC}.test_an_unusable_figure_is_named_unmeasured"],
        phrases=["an unusable figure was not named unmeasured"]),
})


if __name__ == "__main__":
    if "--write-view-samples" in sys.argv:
        at = sys.argv.index("--write-view-samples")
        for sample in _c_write_samples(sys.argv[at + 1]):
            print("sample", *sample)
        sys.exit(0)
    if "--list-controls" in sys.argv:
        for key, spec in CONTROLS.items():
            print(f"{key}: {spec['file']} -> {', '.join(t.rsplit('.', 1)[-1] for t in spec['tests'])}")
        sys.exit(0)
    if "--controls" in sys.argv:
        results = {name: run_control(name) for name in CONTROLS}
        print("SUMMARY " + ", ".join(f"{n}={'CAUGHT' if r else 'NOT CAUGHT'}" for n, r in results.items()))
        sys.exit(1 if all(results.values()) else 0)
    if "--control" in sys.argv:
        at = sys.argv.index("--control")
        name = sys.argv[at + 1] if len(sys.argv) > at + 1 else ""
        if name not in CONTROLS:
            print(f"unknown control {name!r}; known: {', '.join(CONTROLS)}")
            sys.exit(2)
        sys.exit(run_control(name))
    unittest.main()
