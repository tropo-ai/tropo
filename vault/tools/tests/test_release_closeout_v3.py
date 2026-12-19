#!/usr/bin/env python3
"""Automatic release closeout, v3 (dev-spec f015a38bde4e): the acceptance suite.

One class per criterion, named as the criteria's verify commands and the controls in
agents/argus/.tropo-capsule/workspace/a194/acceptance-control.py name them, so the
locked record is executable.

The engine classes (C1, C1b, C2, C3, C5) drive the REAL action_close_release against
the sandbox Studio the AC7 runtime proof already uses, with a v3 receipt written
through the real receipt store and its tropo.release.published event put on the
fixture's BUS ONLY, by the real emitter with the publisher's own source labels, as
the v3 publisher does (its run-journal mirror is a stub). Nothing here publishes.

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_release_closeout_v3.py -v
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent

_spec = importlib.util.spec_from_file_location(
    "sandbox_ref_closeout_v3", TESTS / "sandbox_release_v1_reference_run.py")
sandbox = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sandbox)

VERSION = "1.2.3"
COMMIT = "a" * 40
ZIP = "5" * 64
CONTENT = "c" * 64
ACT, RUN, PLAN, ROOT, ENTRY = "acc00003", "b0000003", "c0000003", "d0000003", "e0000003"
OTHER_ENTRY, OTHER_ACT = "e0000004", "acc00004"
FIVE = (PLAN, ENTRY, ROOT, RUN, ACT)
#: The release owner: the seed's authorized_by, and the party AC8's close runs as.
OWNER, OWNER_PARTY = "fixture-owner", "0a0b0c0d"


class _V3Studio(unittest.TestCase):
    """A release run whose v3 receipt closes it: the five records, the run folder with
    its run_created naming the entry, the entry carrying the identities v3 moved onto
    it, and a v3 receipt in the store."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        # /var is a symlink to /private/var on macOS; the receipt store refuses aliases.
        self.root = (Path(self._tmp.name) / "studio").resolve()
        self.root.mkdir()
        sandbox.build_studio(self.root)
        # The bus reader the close uses (f015a38bde4e) is not in build_studio's list.
        (self.root / "vault" / "tools" / "tropo-query-events.py").write_bytes(
            (TOOLS / "tropo-query-events.py").read_bytes())
        self._saved_path = list(sys.path)
        self.rp = sandbox.load(self.root, "v3_rp", "vault/tools/lib/release_package.py")
        self.rr = sandbox.load(self.root, "v3_rr", "vault/tools/lib/release_receipt.py")
        self.engine = sandbox.load(self.root, "v3_engine", "vault/tools/9e7003b1.py")
        self.engine.VAULT_ROOT = self.root
        self.files = self.root / "vault" / "files"
        run_folder = "release-pipeline-v3"
        self.run_dir = self.root / "vault" / "pipeline-runs" / run_folder
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "declaration-snapshot.json").write_text('{"digest":"h"}')
        pipeline = self.rp.RELEASE_PIPELINE_UID
        w = sandbox.write_entry
        w(self.files, ACT, [
            "type: activation", "status: active", f"pipeline: {pipeline}",
            f"release_plan_uid: '{PLAN}'", f"pipeline_run_uid: '{RUN}'",
            f"activation_root_uid: '{ROOT}'", f"release_entry_uid: '{ENTRY}'"])
        w(self.files, RUN, [
            "type: pipeline-run", "status: active", f"pipeline: {pipeline}",
            f"activation: '{ACT}'", f"substrate_authored_by: '{ACT}'",
            f"release_plan_uid: '{PLAN}'", f"run_folder: 'vault/pipeline-runs/{run_folder}'"])
        w(self.files, PLAN, [
            "type: release-plan", "status: locked", f"release_activation_uid: '{ACT}'",
            "fan_in_digest: '" + "d" * 64 + "'", "dev_spec_uids:", "  - bbbbbbbb"])
        w(self.files, "bbbbbbbb", ["type: dev-spec", "status: done"])
        w(self.files, ROOT, [
            "type: project", "status: active", "state: active",
            f"activated_by_pipeline: {pipeline}", f"activation_uid: '{ACT}'",
            f"release_plan_uid: '{PLAN}'"])
        self.write_release_entry(ENTRY)
        self.run_created(ENTRY)
        self._sha = None

    @property
    def sha(self) -> str:
        """The matching v3 receipt, stored on first use: the store holds ONE receipt per
        version, so a test that stores a variant must not also have stored this one."""
        if self._sha is None:
            self._sha = self.store(self.v3_receipt())
        return self._sha

    @property
    def tx(self) -> str:
        return f"close-release-{RUN}-{self.sha[:12]}"

    def tearDown(self):
        sys.path[:] = self._saved_path
        self._tmp.cleanup()

    # ---- the world ---------------------------------------------------------------

    def write_release_entry(self, uid, *, activation=ACT, run=RUN, proof=None, confirmation=None):
        proof = dict({"version": VERSION, "release_commit": COMMIT, "zip_sha256": ZIP,
                      "content_sha256": CONTENT}, **(proof or {}))
        confirmation = dict({"version": VERSION, "zip_sha256": ZIP}, **(confirmation or {}))
        sandbox.write_entry(self.files, uid, [
            "type: release", "status: active", f"release_version: '{VERSION}'",
            f"shipped_release_plan: '{PLAN}'", f"release_activation_uid: '{activation}'",
            f"release_pipeline_run_uid: '{run}'", f"activation_root_uid: '{ROOT}'",
            "release_proof:", *[f"  {k}: '{v}'" for k, v in proof.items()],
            "release_confirmation:", *[f"  {k}: '{v}'" for k, v in confirmation.items()]])

    def run_created(self, entry_uid):
        """run.jsonl holding only run_created, as v1.100.1's run does, in its seed's real
        shape: the pipeline, the plan as subject, and authorized_by, the principal who
        opened the run, whose unified entry names its party (f015bdbc89e3)."""
        (self.run_dir / "run.jsonl").unlink(missing_ok=True)
        agents = self.root / "vault" / "agents"
        agents.mkdir(parents=True, exist_ok=True)
        (agents / "owner-fixture.md").write_text(
            f"---\nuid: owner-fixture\ntype: agent\nagent: {OWNER}\n"
            f"party_uid: {OWNER_PARTY}\n---\n", encoding="utf-8")
        self.engine.append_event(self.run_dir, self.engine.make_event(
            "run_created", "metis", trace_id=ACT, data={
                "pipeline_uid": self.engine.RELEASE_PIPELINE_ROOT_UID,
                "pipeline_run_uid": RUN, "activation_uid": ACT, "subject_uid": PLAN,
                "activation_root_uid": ROOT, "release_entry_uid": entry_uid,
                "authorized_by": OWNER, "bootstrap_pending": True}))

    def v3_receipt(self, version=VERSION, **over):
        rr = self.rr
        url = f"https://github.com/{rr.REPOSITORY}/releases/tag/v{version}"
        receipt = {
            "schema_version": rr.SCHEMA_VERSION_V3, "receipt_kind": rr.RECEIPT_KIND,
            "version": version, "tag": f"v{version}", "repository": rr.REPOSITORY,
            "publisher_tool_source": rr.PUBLISHER_TOOL_SOURCE,
            "publisher_tool_uid": rr.PUBLISHER_TOOL_UID,
            "published_at": "2026-09-26T01:00:00Z", "public_url": url,
            "verify_live_at": "2026-09-26T01:05:00Z",
            "remote_main_sha": "a" * 40, "remote_tag_sha": "a" * 40,
            "release_object_tag": f"v{version}", "release_object_url": url,
            "release_object_is_draft": False,
            "release_object_published_at": "2026-09-26T01:00:00Z",
            "release_entry_uid": ENTRY, "release_commit": COMMIT,
            "zip_sha256": ZIP, "content_sha256": CONTENT,
            "public_asset_observations": [{
                "url": f"https://github.com/{rr.REPOSITORY}/releases/download/"
                       f"v{version}/tropo-os-v{version}.zip",
                "observed_sha256": ZIP}],
            "transaction_id": "tx-v3",
        }
        receipt.update(over)
        if "zip_sha256" in over:
            receipt["public_asset_observations"][0]["observed_sha256"] = over["zip_sha256"]
        return receipt

    def store(self, receipt) -> str:
        return self.rr.write_release_receipt(self.root, receipt)

    def publish_on_bus(self, sha=None):
        """The v3 publisher's own bus write: the real emitter, the publisher's labels."""
        emitter = sandbox.load(self.root, f"v3_emitter_{id(self)}", "vault/tools/tropo-emit-event.py")
        return emitter.emit("tropo.release.published", self.rr.PUBLISHER_TOOL_SOURCE,
                            self.rr.PUBLISHER_TOOL_UID, lifecycle="evergreen",
                            data={"receipt_sha256": sha or self.sha, "version": VERSION},
                            strict=True)

    def bus_published(self, sha=None):
        sha = sha or self.sha
        out = []
        for path in sorted((self.root / "vault" / "events").rglob("*.jsonl")):
            if "receipts" in path.parts:
                continue
            for line in path.read_text(errors="replace").splitlines():
                if line.strip():
                    ev = json.loads(line)
                    if (ev.get("type") == "tropo.release.published"
                            and (ev.get("data") or {}).get("receipt_sha256") == sha):
                        out.append(ev)
        return out

    def run_published(self):
        return [e for e in self.engine.read_events(self.run_dir)
                if str(e.get("event") or e.get("type") or "") == "tropo.release.published"]

    # ---- the act and the evidence ------------------------------------------------

    def close(self, sha=None, tx=None, actor="sandbox"):
        return self.engine.action_close_release(ACT, actor, receipt_sha256=sha or self.sha,
                                                transaction_id=tx or self.tx)

    def status(self, uid):
        entry = self.engine.read_vault_entry(uid) or {}
        return str((entry.get("frontmatter") or {}).get("status") or "").lower()

    def closure_events(self, sha=None):
        """Closure events in the run, for `sha`, or for any receipt when None."""
        return [e for e in self.engine.read_events(self.run_dir)
                if str(e.get("event") or e.get("type") or "") == "tropo.release.closed"
                and (sha is None or (e.get("data") or {}).get("receipt_sha256") == sha)]

    def assert_nothing_closed(self):
        self.assertEqual([self.status(u) for u in FIVE],
                         ["locked", "active", "active", "active", "active"])
        self.assertEqual(self.closure_events(), [])


# ---------------------------------------------------------------------------------
class C1V3Closes(_V3Studio):
    """AC1: a v3 receipt whose named entry matches the closure closes the run and the
    activation with exactly one closure event; its published event is on the bus only."""

    def test_a_matching_v3_receipt_closes_with_one_closure_event(self):
        self.publish_on_bus()
        self.assertEqual(self.run_published(), [], "the v3 fixture must keep the run folder clean")
        self.assertEqual(len(self.bus_published()), 1)
        result = self.close(actor=OWNER_PARTY)   # the release owner's close, as AC8 runs it
        self.assertEqual(result["journal_state"], "complete", result)
        self.assertEqual([self.status(u) for u in FIVE],
                         ["done", "done", "archived", "complete", "retired"])
        self.assertEqual(len(self.closure_events()), 1)
        self.assertEqual(self.closure_events()[0]["data"]["release_entry_uid"], ENTRY)
        # The replay agrees with the record (f015bdbc89e3; Metis's AC8 hold, evt 722):
        # C1 asserted the status field and never the replay, which read active.
        state = self.engine.derive_state(self.engine.read_events(self.run_dir))
        self.assertEqual(state["run_status"], "complete", state.get("release_close_diagnostic"))


class C1bBusPublishedEvent(_V3Studio):
    """AC9: the published event is read from the run folder UNION the bus, one copy per
    event id; two distinct published events for one receipt are still refused."""

    def test_a_bus_only_published_event_passes(self):
        self.publish_on_bus()
        self.assertEqual(self.run_published(), [])
        self.assertEqual(self.close()["journal_state"], "complete")

    def test_the_same_event_in_both_places_counts_once(self):
        self.publish_on_bus()
        [event] = self.bus_published()
        self.engine.append_event(self.run_dir, dict(event))   # the same event id, mirrored
        self.assertEqual(len(self.run_published()), 1)
        self.assertEqual(self.close()["journal_state"], "complete")
        self.assertEqual(len(self.closure_events()), 1)

    def test_two_distinct_published_events_for_one_receipt_are_refused(self):
        self.publish_on_bus()
        self.publish_on_bus()
        self.assertEqual(len({e["id"] for e in self.bus_published()}), 2)
        with self.assertRaises(Exception) as raised:
            self.close()
        self.assertIn("2 tropo.release.published events", str(raised.exception))
        self.assertEqual(self.closure_events(), [])


class C2WrongRelease(_V3Studio):
    """AC2: every binding mismatch refuses naming its field, and nothing closes."""

    def refused(self, receipt, field):
        sha = self.store(receipt) if receipt is not None else self.sha
        self.publish_on_bus(sha)
        with self.assertRaises(self.engine.ContractError) as raised:
            self.close(sha=sha, tx=f"close-release-{RUN}-{sha[:12]}")
        self.assertIn(field, str(raised.exception))
        self.assert_nothing_closed()

    def test_a_receipt_naming_another_entry(self):
        self.write_release_entry(OTHER_ENTRY, activation=OTHER_ACT)
        self.refused(self.v3_receipt(release_entry_uid=OTHER_ENTRY), "release_activation_uid")

    def test_a_different_version(self):
        self.refused(self.v3_receipt(version="1.2.4"), "version")

    def test_a_different_release_commit(self):
        self.refused(self.v3_receipt(release_commit="b" * 40), "release_commit")

    def test_a_different_zip_sha256(self):
        self.refused(self.v3_receipt(zip_sha256="6" * 64), "zip_sha256")

    def test_a_different_content_sha256(self):
        self.refused(self.v3_receipt(content_sha256="7" * 64), "content_sha256")

    def test_a_release_confirmation_for_other_bytes(self):
        self.write_release_entry(ENTRY, confirmation={"zip_sha256": "8" * 64})
        self.refused(None, "release_confirmation.zip_sha256")

    def test_an_entry_naming_another_run(self):
        self.write_release_entry(ENTRY, run="b0000099")
        self.refused(None, "release_pipeline_run_uid")

    def test_a_run_created_naming_another_entry(self):
        self.run_created(OTHER_ENTRY)
        self.refused(None, "run_created.release_entry_uid")


class C3Idempotent(_V3Studio):
    """AC3: a second close with the same transaction id is a no-op success, and exactly
    one closure event exists."""

    def test_a_second_close_with_the_same_transaction_id_is_a_no_op(self):
        self.publish_on_bus()
        first = self.close()
        second = self.close()
        self.assertEqual((first["journal_state"], second["journal_state"]), ("complete", "complete"))
        self.assertEqual(second["closed"], [], "the retry closed something again")
        self.assertEqual(len(self.closure_events()), 1)


class C5Regression(_V3Studio):
    """AC7: v1 stays history, never closure authority; v2 closure is unchanged."""

    def test_the_closure_reader_takes_v2_and_v3_and_refuses_v1_and_unknown(self):
        rr = self.rr
        self.assertEqual(rr.assert_closure_authority(self.v3_receipt(), purpose="release closure")
                         ["schema_version"], rr.SCHEMA_VERSION_V3)
        v1 = {k: v for k, v in self.v3_receipt().items() if k in rr.RECEIPT_FIELDS}
        v1["schema_version"] = rr.SCHEMA_VERSION_V1
        with self.assertRaises(rr.ReleaseReceiptError) as raised:
            rr.assert_closure_authority(v1, purpose="release closure")
        self.assertIn("v1 receipt", str(raised.exception))
        with self.assertRaises(rr.ReleaseReceiptError) as raised:
            rr.assert_closure_authority(dict(v1, schema_version="9.9.9"), purpose="release closure")
        self.assertIn("'9.9.9'", str(raised.exception))

    def _v2_receipt_with_its_published_event(self) -> str:
        """A stored v2 receipt, with its published event in the run journal, where v2 keeps it."""
        rr = self.rr
        v2 = {k: v for k, v in self.v3_receipt().items() if k in rr.RECEIPT_FIELDS}
        v2.update({"schema_version": rr.SCHEMA_VERSION_V2, "package_sha256": ZIP,
                   "fan_in_digest": "d" * 64, "release_plan_uid": PLAN,
                   "release_entry_uid": ENTRY, "release_activation_uid": ACT,
                   "release_pipeline_run_uid": RUN, "activation_root_uid": ROOT,
                   "public_asset_observations": [{
                       "url": f"https://github.com/{rr.REPOSITORY}/releases/download/"
                              f"v{VERSION}/tropo-os-v{VERSION}.zip",
                       "observed_sha256": ZIP}],
                   "transaction_id": "tx-v2"})
        sha = self.store(v2)
        self.engine.append_event(self.run_dir, self.engine.make_event(
            "tropo.release.published", "tropo-publish-release.py",
            data={"receipt_sha256": sha}, trace_id=RUN))
        return sha

    def test_a_v2_receipt_still_closes_through_its_own_five_identities(self):
        sha = self._v2_receipt_with_its_published_event()
        result = self.close(sha=sha, tx=f"close-release-{RUN}-{sha[:12]}")
        self.assertEqual(result["journal_state"], "complete", result)
        self.assertEqual(len(self.closure_events(sha)), 1)

    def test_a_v2_close_needs_no_bus_reader(self):
        """Argus A195 evt 1455. test_ac7_closer_companions_runtime_cb194126's fixture Studio
        carries the engine but no tropo-query-events.py, and closes a v2 receipt. A v2 close
        reads its run folder exactly as before v3, so a missing bus reader is nothing to it;
        only a v3 close reads the bus, and refuses when it cannot.

        MUTATION NOTE: applying the bus union to every receipt refuses this close:
        'the event bus could not be read ... FileNotFoundError ... tropo-query-events.py'."""
        reader = self.root / "vault" / "tools" / "tropo-query-events.py"
        reader.unlink()
        self.assertFalse(reader.exists(), "the fixture must lack the bus reader")
        sha = self._v2_receipt_with_its_published_event()
        result = self.close(sha=sha, tx=f"close-release-{RUN}-{sha[:12]}")
        self.assertEqual(result["journal_state"], "complete", result)
        self.assertEqual(len(self.closure_events(sha)), 1)


# ---------------------------------------------------------------------------------
# The publisher: the real fire path on a fake publication boundary, into the real engine
# ---------------------------------------------------------------------------------

class _Killed(BaseException):
    """A worker killed at a kill point. A BaseException, so no production handler (every
    one of which catches Exception or narrower) can mistake the kill for a failure."""


class _Boundary:
    """The fake publication boundary: EVERY outward act (git push, GitHub release,
    Supabase upload, site deploy) is recorded on one counter, and every confirm prompt
    is counted. It lives here; production code gains nothing for it (each act is a
    module-level function, patched)."""

    def __init__(self):
        self.acts = []
        self.confirms = []
        self.answer = True

    def outward(self, act):
        self.acts.append(act)

    def confirm(self, prompt):
        self.confirms.append(prompt)
        return self.answer

    def suite_reason(self):
        """The reason prompt suite evidence (f015188cef9c) added to fire. This sandbox
        captures no suite evidence, so its line reads MISSING and fire asks; answered as
        an operator would, and counted with the confirms so a recovery that asks either
        one is caught."""
        self.confirms.append("Reason to publish with this suite state:")
        return "closeout sandbox: no suite evidence captured" if self.answer else None


class _PublisherStudio(_V3Studio):
    """A staged v1.2.3 release the real cmd_fire can publish into the fake boundary."""

    def setUp(self):
        import hashlib
        import os
        import socket
        import subprocess
        from unittest import mock
        super().setUp()
        # A pre-fire entry: release_proof and release_confirmation are the fire's to stamp.
        sandbox.write_entry(self.files, ENTRY, [
            "type: release", "status: active", f"release_version: '{VERSION}'",
            f"shipped_release_plan: '{PLAN}'", f"release_activation_uid: '{ACT}'",
            f"release_pipeline_run_uid: '{RUN}'", f"activation_root_uid: '{ROOT}'"])
        # The dev home decides RELEASES_DIR at import; never the shared temp directory.
        self.dev = self.root.parent / "devhome"
        env = mock.patch.dict(os.environ, {"TROPO_DEV_HOME": str(self.dev)})
        env.start()
        self.addCleanup(env.stop)
        self.pub = sandbox.load(self.root, f"v3_pub_{id(self)}", "vault/tools/tropo-publish-release.py")
        self.assertEqual(Path(self.pub.tropo_roots.STUDIO_ROOT).resolve(), self.root)
        self.assertEqual(Path(self.pub.tropo_roots.RELEASES_DIR).resolve(), (self.dev / "tropo-releases").resolve())
        # The release folder: a zip, and the proof of exactly those bytes.
        folder = self.pub._release_folder(VERSION)
        folder.mkdir(parents=True)
        zip_path = self.pub._folder_zip(VERSION)
        zip_path.write_bytes(b"PK fixture zip for the closeout suite\n")
        self.zip = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        (folder / "packing-list.jsonl").write_text("")
        (folder / "release-proof.json").write_text(json.dumps({
            "version": VERSION, "release_commit": COMMIT, "zip_sha256": self.zip,
            "content_sha256": CONTENT, "packing_list_sha256": "0" * 64, "checks": [],
            "built_at": "2026-09-26T00:00:00+00:00", "built_by": "fixture",
            "tool_version": {"fixture": True}}))
        # The staged site clone: a real local repository; only its push is faked.
        self.clone = self.root.parent / "staged-clone"
        run = lambda *a: subprocess.run(["git", "-C", str(self.clone), *a], env=sandbox_git_env(),
                                        check=True, capture_output=True, text=True).stdout.strip()
        self.clone.mkdir()
        run("init", "-q")
        (self.clone / "README.md").write_text("staged\n")
        run("add", "README.md")
        run("-c", "user.name=f", "-c", "user.email=f@invalid", "commit", "-q", "-m", "stage")
        self.staged = run("rev-parse", "HEAD")
        self.pub._write_state(VERSION, {
            "version": VERSION, "tag": f"v{VERSION}", "staged_sha": self.staged,
            "staged_at": "2026-09-26T00:10:00Z", "zip_sha256": self.zip,
            "release_commit": COMMIT, "remote": "fake-remote", "clone_dir": str(self.clone)})
        self.boundary = _Boundary()
        self.install_boundary()

        def refuse(sock, address, *a, **k):
            raise OSError(f"the closeout suite attempted a live connection to {address}")
        tripwire = mock.patch.object(socket.socket, "connect", refuse)
        tripwire.start()
        self.addCleanup(tripwire.stop)

    def install_boundary(self):
        import subprocess
        import types
        from unittest import mock
        pub, b = self.pub, self.boundary
        from datetime import datetime, timedelta, timezone
        real_git = pub._git
        saga = pub._saga()
        released = []
        # A real release's order: run_created, then the publication, then the fire's
        # verify-live (the receipt refuses verify_live_at before published_at). A fixed
        # past time made lock_to_live_seconds negative and still "passed" (talos-t92).
        stamp = lambda minutes: (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        rows = [json.loads(l) for l in (self.run_dir / "run.jsonl").read_text().splitlines() if l.strip()]
        rows[0]["ts"] = stamp(10)
        (self.run_dir / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.published_at = stamp(5)

        def git(args, *a, **k):
            if args and args[0] == "push":
                b.outward("git push")
                return subprocess.CompletedProcess(args, 0, "", "")
            if args[:2] == ["remote", "set-url"]:
                return subprocess.CompletedProcess(args, 0, "", "")
            return real_git(args, *a, **k)

        def wire(journal, name, context):
            if name == "site_ref":
                b.outward("git push")     # the site's compare-and-swap push
            journal.append(saga.OBSERVED_EVENT, name, ok=True, detail="fake boundary")
            return types.SimpleNamespace(ok=True, detail="fake boundary")

        def view(tag, clone_dir, allow_missing=False):
            if allow_missing and not released:
                return None
            return {"release_object_tag": tag,
                    "release_object_url": f"https://github.com/{self.rr.REPOSITORY}/releases/tag/{tag}",
                    "release_object_is_draft": False,
                    "release_object_published_at": self.published_at}

        def create(tag, zip_file, version, clone_dir):
            b.outward("github release")
            released.append(tag)
            return subprocess.CompletedProcess([], 0, "", "")

        fakes = {
            "_git": git, "wire_checkpoint": wire, "_view_release_object": view,
            "_create_release_object": create,
            "_upload_supabase_zip": lambda *a, **k: b.outward("supabase upload"),
            "_upload_update_manifest": lambda *a, **k: b.outward("supabase upload"),
            "_stamp_os_release_badge": lambda *a, **k: b.outward("site deploy"),
            "_verify_sealed_briefing_notes": lambda *a, **k: None,
            "verify_channel": lambda *a, **k: None,
            "_run_publish_state": lambda *a, **k: {
                "status": "verified", "expect": VERSION, "tag": f"v{VERSION}",
                "expected_sha": self.staged, "remote_main_sha": self.staged,
                "remote_tag_sha": self.staged},
            "observe_published_assets": lambda version, zip_sha256: [{
                "url": f"https://github.com/{self.rr.REPOSITORY}/releases/download/"
                       f"v{version}/tropo-os-v{version}.zip",
                "observed_sha256": zip_sha256}],
            "_require_pinned_remote": lambda remote: "fake-remote",
            "_require_clone_origin": lambda *a, **k: None,
            "_confirm_tty": b.confirm,
            "_ask_suite_reason": b.suite_reason,
        }
        for name, fake in fakes.items():
            patch = mock.patch.object(pub, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def args(self):
        import types
        return types.SimpleNamespace(version=VERSION, activation_uid=None)

    def fire(self):
        """The real cmd_fire past its preflight (promote's own seam), into the boundary."""
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.pub.cmd_fire(self.args(), preflight_rc=0)
        return rc, out.getvalue(), err.getvalue()

    def promote(self):
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.pub.cmd_promote(self.args())
        return rc, out.getvalue(), err.getvalue()

    def entry(self):
        return (self.engine.read_vault_entry(ENTRY) or {}).get("frontmatter") or {}

    def published_receipt(self):
        receipts = self.rr.load_release_receipts(self.root)
        [(sha, _receipt)] = [(s, r) for s, r in receipts.items() if r.get("version") == VERSION]
        return sha

    def saga_entries(self):
        path = self.pub._release_folder(VERSION) / "release-saga.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def sandbox_git_env():
    import os
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


class C6CloseFailureIsNonFatal(_PublisherStudio):
    """AC5: when the post-publish close raises, the publish verdict stays green and the
    exact recovery command is printed and journaled."""

    def test_a_close_that_raises_leaves_the_fire_green_and_journals_the_recovery(self):
        import types
        from unittest import mock

        def boom(*a, **k):
            raise RuntimeError("the close exploded")
        with mock.patch.object(self.pub, "_engine_module",
                               lambda: types.SimpleNamespace(action_close_release=boom)):
            rc, out, err = self.fire()
        recovery = f"python3 vault/tools/tropo-publish-release.py promote --version {VERSION}"
        self.assertEqual(rc, 0, err[-2000:])
        self.assertIn("LIVE", out)
        self.assertIn(recovery, err)
        journaled = [e for e in self.saga_entries() if e.get("event") == "release_close_failed"]
        self.assertEqual([e.get("recovery_command") for e in journaled], [recovery])
        self.assertIn("the close exploded", journaled[0]["error"])
        self.assertTrue(self.boundary.acts, "the fixture's fire never reached the boundary")


class C7DerivedMetrics(_PublisherStudio):
    """AC6: after close the entry carries lock_to_live_seconds and terminal_confirmations
    with provenance; a missing input reads unknown naming its source."""

    def test_the_fire_closes_and_derives_both_metrics_with_provenance(self):
        rc, out, err = self.fire()
        self.assertEqual(rc, 0, err[-2000:])
        fm = self.entry()
        created = [e for e in self.engine.read_events(self.run_dir)
                   if str(e.get("event") or "") == "run_created"][0]["ts"]
        expected = int((self.pub._parse_utc(self.published_at)
                        - self.pub._parse_utc(created)).total_seconds())
        self.assertGreater(expected, 0, "the fixture published before its run existed")
        self.assertEqual(fm.get("lock_to_live_seconds"), expected)
        self.assertEqual(fm.get("terminal_confirmations"), 1)
        provenance = fm.get("release_metrics_provenance") or {}
        self.assertIn(f"run_created of release run {RUN}", provenance.get("lock_to_live_seconds", ""))
        self.assertIn("operator_confirmed", provenance.get("terminal_confirmations", ""))
        self.assertNotIn(str(self.root), json.dumps(provenance), "provenance leaks a path")

    def test_a_missing_input_reads_unknown_naming_it(self):
        rc, _out, err = self.fire()
        self.assertEqual(rc, 0, err[-2000:])
        sha = self.published_receipt()
        (self.pub._release_folder(VERSION) / "release-saga.jsonl").rename(
            self.pub._release_folder(VERSION) / "release-saga.moved")
        self.run_created(ENTRY)                      # rewritten below without its ts
        rows = [json.loads(l) for l in (self.run_dir / "run.jsonl").read_text().splitlines() if l.strip()]
        rows[0]["ts"] = ""
        (self.run_dir / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        fields = self.pub._derive_release_metrics(VERSION, sha)
        self.assertEqual((fields["lock_to_live_seconds"], fields["terminal_confirmations"]),
                         ("unknown", "unknown"))
        provenance = self.entry().get("release_metrics_provenance") or {}
        self.assertIn(f"missing: run_created of release run {RUN}", provenance["lock_to_live_seconds"])
        self.assertIn("missing: release-saga.jsonl", provenance["terminal_confirmations"])


class C4InterruptedClose(_PublisherStudio):
    """AC4: a worker killed at K1 (after the receipt write), K2 (after the entry stamp)
    or K3 (before close); promote then finishes the private writes, closes from the SAME
    receipt with the SAME transaction id, says nothing was published and exits 0, with
    ZERO further outward acts and no confirm prompt."""

    def killed_at(self, point, *, legacy=False):
        """Fire, killed at `point`. The confirmation the fire ships is kept as
        self.fired_confirmation; `legacy` journals the yes without any suite keys, as every
        yes before suite evidence (f015188cef9c) was journaled."""
        from unittest import mock
        pub = self.pub
        real_confirm = pub._record_operator_confirmed

        def confirm(journal, version, zip_sha256, **suite):
            self.fired_confirmation = real_confirm(journal, version, zip_sha256, **({} if legacy else suite))
            return self.fired_confirmation
        confirming = mock.patch.object(pub, "_record_operator_confirmed", confirm)
        if point == "K1":
            real = pub.release_receipt.write_release_receipt

            def after_receipt(*a, **k):
                real(*a, **k)
                raise _Killed(point)
            patch = mock.patch.object(pub.release_receipt, "write_release_receipt", after_receipt)
        elif point == "K2":
            real = pub._stamp_release_entry

            def after_stamp(version, **fields):
                done = real(version, **fields)
                if "release_proof" in fields:
                    raise _Killed(point)
                return done
            patch = mock.patch.object(pub, "_stamp_release_entry", after_stamp)
        else:
            def before_close(*a, **k):
                raise _Killed(point)
            patch = mock.patch.object(pub, "_post_publish_close", before_close)
        with patch, confirming, self.assertRaises(_Killed):
            self.fire()

    def recovers(self, point, *, legacy=False):
        """MUTATION NOTES (Argus A195 evt 1456, from Metis G146 evt 719): give
        _recorded_confirmation back its own four-key list and K1/K2 recover a
        confirmation without the suite_state the fire shipped; make _shipped_confirmation
        copy suite_reason and the never-ships check goes red."""
        self.killed_at(point, legacy=legacy)
        sha = self.published_receipt()
        self.assertEqual(self.closure_events(), [], f"{point}: the kill came after a close")
        acts, confirms = list(self.boundary.acts), list(self.boundary.confirms)
        self.boundary.answer = False           # any confirm now would be a republication
        rc, out, err = self.promote()
        self.assertEqual(rc, 0, f"{point}: {err[-2000:]}")
        self.assertIn("Nothing was published", out)
        self.assertEqual(self.boundary.acts, acts, f"{point}: promote made an outward act")
        self.assertEqual(self.boundary.confirms, confirms, f"{point}: promote asked to confirm")
        [closed] = self.closure_events()
        self.assertEqual(closed["data"]["receipt_sha256"], sha, "closed from another receipt")
        self.assertEqual(closed["data"]["transaction_id"], f"close-release-{RUN}-{sha[:12]}")
        fm = self.entry()
        self.assertEqual(fm.get("release_receipt_sha256"), sha)
        self.assertEqual((fm.get("release_proof") or {}).get("zip_sha256"), self.zip)
        self.assertEqual(len(self.bus_published(sha)), 1, "the published event is not exactly one")
        # The shipped confirmation after recovery is the one the fire shipped before the
        # kill: one projection, whichever writer ran last; free text never ships.
        shipped = fm.get("release_confirmation") or {}
        self.assertEqual(shipped, self.fired_confirmation,
                         f"{point}: recovery re-stamped a different release_confirmation")
        self.assertEqual("suite_state" in shipped, not legacy, f"{point}: {shipped}")
        self.assertFalse({"suite_counts", "suite_reason"} & set(shipped), f"{point}: free text shipped")

    def test_k1_killed_right_after_the_receipt_write(self):
        self.recovers("K1")

    def test_k2_killed_right_after_the_entry_stamp(self):
        self.recovers("K2")

    def test_k3_killed_before_the_close(self):
        self.recovers("K3")

    def test_a_legacy_yes_without_suite_state_recovers_without_the_key(self):
        """A yes journaled before suite evidence carries no suite_state; recovering from it
        yields a confirmation without the key, which is unchanged behaviour."""
        self.recovers("K1", legacy=True)
        self.assertEqual(set(self.entry().get("release_confirmation") or {}),
                         {"version", "zip_sha256", "confirmed_at", "tty"})


class ReplayReadsAClosedV3Release(_V3Studio):
    """f015bdbc89e3 (Metis G146's AC8 hold, evt 722): a closed v3 release replays as
    complete from committed evidence alone, on any clone, and its pipeline-run record
    reads the capsule's `complete` with completed_at taken from the closure event.

    v1.100.1 closed once and still replayed active, and the recognizer failed three
    ways in a row: it trusted only a publisher actor, it read the publication from the
    run folder only (a v3 publication is on the bus), and it required a publish step a
    v3 run never declares. The owner close here is AC8's own shape: the seed's
    authorized_by is the party that closes.

    MUTATION NOTES, each changing a verdict below:
    - Drop `by_authorizer` from closed_evidence: the owner close replays active.
    - Pass no bus_events: every v3 close replays active.
    - Require a declared step again: "no unique declared publish binding".
    - Skip _reconcile_run_completion: the record carries no completed_at, and the
      legacy `done` record is never reconciled."""

    def journal(self):
        return self.root / ".tropo-studio" / "pipeline-close" / f"release-{RUN}.json"

    def replay(self):
        return self.engine.derive_state(self.engine.read_events(self.run_dir))

    def test_the_owner_close_replays_complete_with_no_local_journal(self):
        self.publish_on_bus()
        self.close(actor=OWNER_PARTY)
        # A fresh clone or another machine: the closure journal is gitignored, local.
        self.assertTrue(self.journal().exists(), "the close writes its local journal")
        self.journal().unlink()
        state = self.replay()
        self.assertEqual(state["run_status"], "complete", state.get("release_close_diagnostic"))
        self.assertEqual(state["release_close"]["event"]["data"]["transaction_id"], self.tx)
        self.assertIsNone(state["release_close"]["step"], "a seed-only run has no step")
        self.assertEqual(state["step_status"], {}, "no fictional step is projected")
        before = sorted(p.name for p in self.run_dir.iterdir())
        result = self.engine.recognize_release_close(self.run_dir)
        self.assertTrue(result["recognized"], result)
        self.assertFalse(result["changed"])
        self.assertEqual(sorted(p.name for p in self.run_dir.iterdir()), before,
                         "recognition authors no state file for a never-bootstrapped run")

    def test_a_replay_whose_run_record_disagrees_is_not_recognised(self):
        """Seed agreement (Argus A228, f015b65d77e8): a run with no state file is recognised only while its record
        agrees with the publisher closure, the same check the persisted path makes."""
        self.publish_on_bus()
        self.close(actor=OWNER_PARTY)
        self.journal().unlink()
        record = self.files / f"{RUN}.md"
        text = record.read_text(encoding="utf-8")
        self.assertEqual(text.count("status: complete"), 1, "the fixture's run record moved")
        record.write_text(text.replace("status: complete", "status: active"), encoding="utf-8")
        result = self.engine.recognize_release_close(self.run_dir)
        self.assertFalse(result["recognized"], result)
        self.assertIn("does not agree with publisher closure", result["diagnostic"])

    def test_the_publisher_close_replays_complete(self):
        self.publish_on_bus()
        self.close(actor="tropo-publish-release.py")
        self.assertEqual(self.replay()["run_status"], "complete")

    def test_the_run_record_is_complete_at_the_closure_events_time(self):
        self.publish_on_bus()
        result = self.close(actor=OWNER_PARTY)
        [closure] = self.closure_events()
        fm = self.engine.read_vault_entry(RUN)["frontmatter"]
        self.assertEqual(fm["status"], "complete")
        self.assertEqual(str(fm["completed_at"]), closure["ts"])
        self.assertTrue(result["run_completion"]["reconciled"], result["run_completion"])

    def test_a_legacy_done_record_reconciles_on_the_idempotent_rerun(self):
        """A release closed before this fix reads `done`, no completed_at. Re-running
        the same close (same receipt, same transaction) writes no new run event and
        moves the record to complete at the closure event's time."""
        self.publish_on_bus()
        self.close(actor=OWNER_PARTY)
        record = self.files / f"{RUN}.md"
        text = record.read_text(encoding="utf-8")
        legacy = "\n".join(line for line in text.splitlines()
                           if not line.startswith("completed_at:")).replace(
            "status: complete", "status: done", 1) + "\n"
        record.write_text(legacy, encoding="utf-8")
        self.assertEqual(self.status(RUN), "done")
        journal_bytes = (self.run_dir / "run.jsonl").read_bytes()
        self.close(actor=OWNER_PARTY)
        self.assertEqual((self.run_dir / "run.jsonl").read_bytes(), journal_bytes,
                         "the re-run writes no run event")
        self.assertEqual(len(self.closure_events()), 1)
        fm = self.engine.read_vault_entry(RUN)["frontmatter"]
        self.assertEqual((fm["status"], str(fm["completed_at"])),
                         ("complete", self.closure_events()[0]["ts"]))

    def test_a_party_that_did_not_open_the_run_is_an_author_assertion(self):
        other = self.root / "vault" / "agents" / "other-fixture.md"
        other.write_text("---\nuid: other-fixture\ntype: agent\nagent: someone-else\n"
                         "party_uid: 0e0e0e0e\n---\n", encoding="utf-8")
        self.publish_on_bus()
        self.close(actor="0e0e0e0e")
        state = self.replay()
        self.assertEqual(state["run_status"], "active")
        self.assertEqual(state["release_close_diagnostic"],
                         "closure is an author assertion, not publisher evidence")

    # ---- Metis G146's refusals (evt 724): each must leave the replay active --------

    def receipt_file(self):
        [path] = [p for p in self.root.rglob(f"{self.sha}.json") if "receipt" in str(p)]
        return path

    def assert_refused(self, fragment):
        state = self.replay()
        self.assertEqual(state["run_status"], "active", state.get("release_close"))
        self.assertIn(fragment, state.get("release_close_diagnostic") or "")

    def test_an_unknown_authorizer_cannot_close(self):
        (self.root / "vault" / "agents" / "owner-fixture.md").unlink()
        self.publish_on_bus()
        self.close(actor=OWNER_PARTY)
        self.assert_refused("author assertion")

    def test_an_ambiguous_authorizer_cannot_close(self):
        (self.root / "vault" / "agents" / "owner-twin.md").write_text(
            f"---\nuid: owner-twin\ntype: agent\nagent: {OWNER}\nparty_uid: 0f0f0f0f\n---\n",
            encoding="utf-8")
        self.publish_on_bus()
        self.close(actor=OWNER_PARTY)
        self.assert_refused("author assertion")

    def test_a_tampered_receipt_refuses(self):
        self.publish_on_bus()
        self.close(actor=OWNER_PARTY)
        path = self.receipt_file()
        path.write_text(path.read_text(encoding="utf-8").replace(
            "2026-09-26T01:05:00Z", "2026-09-26T01:06:00Z"), encoding="utf-8")
        self.assert_refused("receipt filename hash does not match exact bytes")

    def test_a_missing_receipt_refuses(self):
        self.publish_on_bus()
        self.close(actor=OWNER_PARTY)
        self.receipt_file().unlink()
        self.assert_refused("is not in the receipt store")

    def publisher_close_mirrored(self):
        """Metis G146's shape (evt 727): a publisher close whose authentic publication is
        on the bus AND mirrored in the run folder, so the legacy run-folder path sees it."""
        self.publish_on_bus()
        [event] = self.bus_published()
        self.engine.append_event(self.run_dir, dict(event))
        self.close(actor="tropo-publish-release.py")
        self.assertEqual(self.replay()["run_status"], "complete", "the positive, receipt intact")

    def test_a_publisher_close_with_its_receipt_missing_refuses(self):
        self.publisher_close_mirrored()
        self.receipt_file().unlink()
        self.assert_refused("closure has no unique declared publish binding")
        self.assert_refused("is not in the receipt store")

    def test_a_publisher_close_with_its_receipt_tampered_refuses(self):
        self.publisher_close_mirrored()
        path = self.receipt_file()
        path.write_text(path.read_text(encoding="utf-8").replace(
            "2026-09-26T01:05:00Z", "2026-09-26T01:06:00Z"), encoding="utf-8")
        self.assert_refused("closure has no unique declared publish binding")
        self.assert_refused("receipt filename hash does not match exact bytes")

    def test_a_closure_transaction_for_another_run_refuses(self):
        self.publish_on_bus()
        self.engine.append_event(self.run_dir, self.engine.make_event(
            "tropo.release.closed", OWNER_PARTY, trace_id=RUN, data={
                "receipt_sha256": self.sha, "transaction_id": f"close-release-b9999999-{self.sha[:12]}",
                "release_pipeline_run_uid": RUN, "release_plan_uid": PLAN,
                "release_entry_uid": ENTRY, "activation_root_uid": ROOT,
                "release_activation_uid": ACT}))
        self.assert_refused("closure transaction does not bind this run and receipt")

    def test_a_duplicate_close_refuses(self):
        self.publish_on_bus()
        self.close(actor=OWNER_PARTY)
        [closure] = self.closure_events()
        self.engine.append_event(self.run_dir, self.engine.make_event(
            "tropo.release.closed", OWNER_PARTY, trace_id=RUN, data=dict(closure["data"])))
        self.assert_refused("ambiguous release closure events")

    def test_an_owner_closure_with_no_publication_is_refused(self):
        """No bus publication for the receipt: the owner's word alone closes nothing."""
        self.engine.append_event(self.run_dir, self.engine.make_event(
            "tropo.release.closed", OWNER_PARTY, trace_id=RUN, data={
                "receipt_sha256": self.sha, "transaction_id": self.tx,
                "release_pipeline_run_uid": RUN, "release_plan_uid": PLAN,
                "release_entry_uid": ENTRY, "activation_root_uid": ROOT,
                "release_activation_uid": ACT}))
        state = self.replay()
        self.assertEqual(state["run_status"], "active")
        self.assertEqual(state["release_close_diagnostic"],
                         "closure has no unique preceding publication for its receipt")


if __name__ == "__main__":
    unittest.main()
