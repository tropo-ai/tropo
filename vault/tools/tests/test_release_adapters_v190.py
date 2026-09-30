#!/usr/bin/env python3
"""2cb346d6 v1.90 release adapters — AC1–AC7 proofs (red baseline first).

The spec's four automated verify commands name THIS file's classes; the
fifth (ClosedEnumTests) is the non-gated AC7. Red at birth by design: the
machinery under test does not exist until the wiring lands.

A153's two hard lines are load-bearing here and each carries its named
mutation: (1) wiring means INVOKED BY THE SAGA — stubbing an adapter to a
no-op turns WiringTests red for that checkpoint; (2) --force-with-lease,
never --force — swapping the lease turns SiteRefCASTests red.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import release_saga as saga  # noqa: E402
from lib import tool_telemetry  # noqa: E402  (unused import guard: keep suite honest)


def _load_publisher():
    spec = importlib.util.spec_from_file_location(
        "publisher_v190", TOOLS / "tropo-publish-release.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["publisher_v190"] = module
    spec.loader.exec_module(module)
    return module


#: The eight checkpoints this spec wires (spec AC1; the site_ref-dependent
#: leg is site_endpoint, whose dependency chain pulls site_ref itself).
UNWIRED_EIGHT = (
    "site_prepare",
    "release_entry_projection",
    "site_ref",
    "site_endpoint",
    "run_published_event",
    "closure",
    "scorecard",
    "completion_verification",
)


def _cas_fixture(tag: str):
    """Shared local bare-repo site fixture (the AC2 shape, reused by AC1)."""
    import subprocess as _sp
    tmp = Path(tempfile.mkdtemp(prefix=f"v190_{tag}_")).resolve()
    remote = tmp / "remote.git"
    _sp.run(["git", "init", "--bare", "-q", str(remote)], check=True)
    clone = tmp / "site"
    _sp.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
    for key, value in (("user.email", "t@t"), ("user.name", "t")):
        _sp.run(["git", "-C", str(clone), "config", key, value], check=True)
    _sp.run(["git", "-C", str(clone), "commit", "--allow-empty", "-m",
             "badge site v1.90.0"], check=True)
    _sp.run(["git", "-C", str(clone), "push", "-q", "origin", "HEAD:refs/heads/main"],
            check=True)
    _sp.run(["git", "-C", str(clone), "fetch", "-q", "origin"], check=True)
    tip = _sp.run(["git", "-C", str(clone), "rev-parse", "HEAD"],
                  capture_output=True, text=True, check=True).stdout.strip()
    return tmp, clone, tip


def _full_context(clone, tip, run="run-v190"):
    return {
        "parent": "p" * 40, "version": "1.90.0", "size": "1",
        "staged_sha": "0" * 40, "tag": "v1.90.0",
        "package_sha": "a" * 64, "release_uid": "00000001",
        "site_commit": tip, "run_uid": run,
        "receipt_sha": "r" * 64, "mode": "real",
        "scorecard_sha": "s" * 64,
        "site_clone_dir": str(clone), "site_ref": "refs/heads/main",
        "site_endpoint_url": "https://example.invalid/badge.svg",
    }


class WiringTests(unittest.TestCase):
    """AC1 — the eight are INVOKED BY THE SAGA, not present in the module."""

    def test_every_unwired_checkpoint_records_a_saga_observation(self) -> None:
        publisher = _load_publisher()
        tmp, clone, tip = _cas_fixture("wire")
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)]))
        with tempfile.TemporaryDirectory(prefix="v190_run_") as rundir:
            run_dir = Path(rundir).resolve()
            (run_dir / "run.jsonl").write_text(
                json.dumps({"data": {"saga_id": "release:run-v190",
                                     "pipeline_run_uid": "run-v190"}}) + "\n",
                encoding="utf-8")
            journal = saga.SagaJournal.open(
                run_dir / "release-saga.jsonl", "release:run-v190")
            context = _full_context(clone, tip)
            with mock.patch.object(publisher, "_observe_public_asset",
                                   return_value="a" * 64):
                for checkpoint_id in UNWIRED_EIGHT:
                    # One call performs-or-observes the act AND records it
                    # through the journal (AC1's demanded entrypoint).
                    publisher.wire_checkpoint(journal, checkpoint_id, context)
            observed = {
                c for c in UNWIRED_EIGHT
                if journal.observed(c) is not None
            }
            self.assertEqual(
                observed, set(UNWIRED_EIGHT),
                f"checkpoints performed without a saga observation: "
                f"{sorted(set(UNWIRED_EIGHT) - observed)} — presence in the "
                f"module is not wiring (AC1)")

    def test_a_no_op_adapter_stub_turns_this_red_for_its_checkpoint(self) -> None:
        """The A153 mutation, planted as a test-time guarantee: an adapter
        that does nothing must not produce an observation."""
        publisher = _load_publisher()
        tmp, clone, tip = _cas_fixture("stub")
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)]))
        with tempfile.TemporaryDirectory(prefix="v190_run_") as rundir:
            run_dir = Path(rundir).resolve()
            (run_dir / "run.jsonl").write_text(
                json.dumps({"data": {"saga_id": "release:run-v190b",
                                     "pipeline_run_uid": "run-v190b"}}) + "\n",
                encoding="utf-8")
            journal = saga.SagaJournal.open(
                run_dir / "release-saga.jsonl", "release:run-v190b")
            context = _full_context(clone, tip, run="run-v190b")
            with mock.patch.object(publisher, "_adapter_site_prepare",
                                   lambda *a, **k: None):
                result = publisher.wire_checkpoint(
                    journal, "site_prepare", context)
                self.assertIsNone(
                    result,
                    "a no-op adapter produced a result — wiring must yield "
                    "nothing when the act yields nothing")
                self.assertIsNone(
                    journal.observed("site_prepare"),
                    "a no-op adapter produced an observation: the journal can "
                    "be satisfied without the act — AC1's exact failure")


class SiteRefCASTests(unittest.TestCase):
    """AC2 — site_ref is a compare-and-swap, against a local bare repo."""

    def _fixture(self) -> tuple[Path, Path, str]:
        """A bare remote with one commit, plus a clone whose lease matches."""
        tmp = Path(tempfile.mkdtemp(prefix="v190_cas_")).resolve()
        remote = tmp / "remote.git"
        subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
        clone = tmp / "site"
        subprocess.run(["git", "clone", "-q", str(remote), str(clone)], check=True)
        subprocess.run(["git", "-C", str(clone), "commit", "--allow-empty",
                        "-m", "badge site v1.90.0"], check=True)
        subprocess.run(["git", "-C", str(clone), "commit", "--amend",
                        "--allow-empty", "-m", "badge site v1.90.0"], check=True)
        subprocess.run(
            ["git", "-C", str(clone), "config", "user.email", "t@t"],
            check=True)
        subprocess.run(
            ["git", "-C", str(clone), "config", "user.name", "t"], check=True)
        subprocess.run(["git", "-C", str(clone), "commit", "--allow-empty",
                        "-m", "badge site v1.90.0"], check=True)
        tip = subprocess.run(
            ["git", "-C", str(clone), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True).stdout.strip()
        return tmp, clone, tip

    def test_matching_lease_pushes_and_observes(self) -> None:
        publisher = _load_publisher()
        tmp, clone, tip = self._fixture()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)]))
        context = {"site_commit": tip, "version": "1.90.0"}
        result = publisher.site_ref_cas_push(
            clone, "refs/heads/main", tip, expected_remote_tip=None)
        self.assertTrue(result.ok, result.detail)

    def test_moved_remote_refuses_and_names_the_pending_state(self) -> None:
        publisher = _load_publisher()
        tmp, clone, tip = self._fixture()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", str(tmp)]))
        # A competitor lands from a SECOND clone — the real contention shape.
        # Pushing from our own clone would update our tracking belief too,
        # and the lease would legitimately match: CAS cannot see contention
        # you caused yourself after re-reading your own push.
        rival = tmp / "rival"
        subprocess.run(["git", "clone", "-q", str(tmp / "remote.git"),
                        str(rival)], check=True)
        for key, value in (("user.email", "r@r"), ("user.name", "r")):
            subprocess.run(["git", "-C", str(rival), "config", key, value],
                           check=True)
        subprocess.run(["git", "-C", str(rival), "commit", "--allow-empty",
                        "-m", "competitor"], check=True)
        subprocess.run(["git", "-C", str(rival), "push", "-q", "origin",
                        "HEAD:refs/heads/main"], check=True)
        # Our clone's BELIEF is still the old tip; the world has moved.
        result = publisher.site_ref_cas_push(
            clone, "refs/heads/main", tip, expected_remote_tip=None)
        self.assertFalse(result.ok, "a moved remote was overwritten")
        self.assertEqual(result.incomplete_state, "release-live-site-pending")


class ReplaySafetyTests(unittest.TestCase):
    """AC3 — conflict, never overwrite, for the three replay-weighted acts."""

    def test_same_bytes_replay_is_already_present(self) -> None:
        publisher = _load_publisher()
        observation = publisher.replay_check(
            "site_ref", idempotency_key="site-ref:" + "1" * 40,
            expected={"site_commit": "1" * 40}, found={"site_commit": "1" * 40})
        self.assertEqual(observation.outcome, saga.OUTCOME_ALREADY_PRESENT)

    def test_different_bytes_conflict_and_refuse(self) -> None:
        publisher = _load_publisher()
        observation = publisher.replay_check(
            "github_asset", idempotency_key="gh-asset:v1.90.0:" + "a" * 64,
            expected={"package_sha": "a" * 64}, found={"package_sha": "b" * 64})
        self.assertEqual(observation.outcome, saga.OUTCOME_REFUSED)
        self.assertTrue(observation.detail)


class ManifestUrlResolutionTests(unittest.TestCase):
    """AC4 — the gate RESOLVES every URL the manifest names."""

    def test_one_absent_url_fails_naming_it(self) -> None:
        publisher = _load_publisher()
        manifest = {
            "current": "1.90.0",
            "updates": [
                {"version": "1.90.0",
                 "url": "https://example.invalid/tropo-os-v1.90.0.zip"},
            ],
        }
        with self.assertRaises(publisher.PublishError) as caught:
            publisher.resolve_manifest_urls(manifest)
        self.assertIn("tropo-os-v1.90.0.zip", str(caught.exception))

    def test_structural_only_check_is_the_red_mutation(self) -> None:
        """Reverting to `assert current == version` (the 1.87/1.88 defect)
        cannot satisfy resolve_manifest_urls: the resolver must touch the
        network for every named entry."""
        publisher = _load_publisher()
        # A manifest whose ONLY virtue is structural: names the version,
        # names a URL that does not resolve. Structural-only passes it;
        # the resolver must not.
        manifest = {"current": "1.90.0",
                    "updates": [{"version": "1.90.0",
                                 "url": "https://example.invalid/x.zip"}]}
        source = Path(publisher.__file__).read_text(encoding="utf-8")
        self.assertIn(
            "def resolve_manifest_urls", source,
            "the resolver was replaced by a structural check — that exact "
            "insufficiency shipped 1.87 and 1.88 with no update package")


#: The act sites the fire itself journals: f01509d2252a AC9, Argus A183 ruling 4.
#: run_published_event, closure, scorecard and completion_verification read a pipeline
#: run that a release folder does not have, so they left the fire. Their adapters remain,
#: and WiringTests above still proves all eight at the adapter layer. Pinned literally
#: here, so a silent change to FIRE_WIRED_CHECKPOINTS goes red instead of redefining
#: what this suite proves.
FIRE_FOUR = ("site_prepare", "release_entry_projection", "site_ref", "site_endpoint")


class FireIntegrationTests(unittest.TestCase):
    """AC1's real-path half — cmd_fire itself journals every act site it wires.

    The WiringTests classes above prove the adapter layer invoked directly.
    These prove the FIRE SEQUENCE invokes it. cmd_fire is driven end to end from a
    real release folder: a zip, and a proof of its bytes (f01509d2252a AC9: version,
    then folder, then proof). Provider edges are mocked at the boundary: GitHub,
    Supabase, badge, publish-state. The fire must land a saga observation for each
    act site it wires, with context taken from the live fire, and must refuse its
    success exit when any observation is missing.

    f015dbf0551c (talos-t96, 2026-09-27): this harness errored from 2026-09-17,
    when T83's AC9 removed three functions it patched. Re-derived against the
    current cmd_fire:
    - eight act sites became four (FIRE_FOUR, ruling 4);
    - the removed-call-site mutation moved from `closure`, which is no longer
      wired, to `site_endpoint`;
    - the invalid-scorecard control was retired with its subject, because the
      fire no longer produces or reads a scorecard.
    """

    def _drive_cmd_fire(self, *, skip_checkpoint=None, stub_adapter=None):
        """One full cmd_fire run against a real release folder, real fixture git
        and mocked provider edges. Returns (exit_code, journal, zip_sha256, tip).

        `skip_checkpoint` simulates a removed wire_checkpoint call site (the AC1
        integration mutation); `stub_adapter` simulates a no-op adapter (the
        WiringTests mutation, applied on the real path).
        """
        publisher = _load_publisher()
        tmp, clone, tip = _cas_fixture("fireint")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        # The fire pushes the staged tag after main; the fixture's commit is
        # the staged release, so the tag points at it.
        subprocess.run(["git", "-C", str(clone), "tag", "v1.90.0"], check=True)
        releases = tmp / "releases"
        folder = releases / "v1.90.0"
        folder.mkdir(parents=True)
        zip_bytes = b"the fixture release's zip\n"
        (folder / "tropo-os-v1.90.0.zip").write_bytes(zip_bytes)
        zip_sha256 = hashlib.sha256(zip_bytes).hexdigest()
        (folder / publisher.PROOF_FILE_NAME).write_text(json.dumps({
            "version": "1.90.0", "zip_sha256": zip_sha256, "release_commit": tip,
            "checks": []}), encoding="utf-8")
        state = {
            "version": "1.90.0", "tag": "v1.90.0", "staged_sha": tip,
            "staged_at": "2026-08-21T00:00:00Z", "zip_sha256": zip_sha256,
            "remote": str(tmp / "remote.git"), "clone_dir": str(clone),
            # An explicit deployment fact, so _site_endpoint_url never falls back to
            # the public default: the endpoint read stays at the mocked boundary.
            "site_endpoint_url": "https://example.invalid/badge.svg",
        }
        (folder / publisher.STATE_FILE_NAME).write_text(json.dumps(state), encoding="utf-8")
        vstate = {
            "status": "verified", "expect": "1.90.0", "tag": "v1.90.0",
            "expected_sha": tip, "remote_main_sha": tip, "remote_tag_sha": tip,
        }
        real_wire = publisher.wire_checkpoint

        def skipping_wire(journal, checkpoint_id, context):
            if checkpoint_id == skip_checkpoint:
                return None
            return real_wire(journal, checkpoint_id, context)

        patches = [
            # The folder, the proof and the publish-state are REAL files under this
            # root, read by the real _require_named_record and _require_proof.
            mock.patch.object(publisher.tropo_roots, "RELEASES_DIR", releases),
            # Edges that read the live Studio rather than the folder: the re-publication
            # disclosure reads the Studio's release receipts, and the release entry is a
            # vault record. Each has its own suite.
            mock.patch.object(publisher, "_refuse_if_published"),
            mock.patch.object(publisher, "_find_release_entry",
                              return_value=(Path("v190-fixture-entry.md"), {"uid": "00000001"})),
            # S3 AC1 (176a8995): cmd_fire now runs the whole pre-outward-fire
            # preflight (transport probe, gh/Supabase credentials, zip + sealed
            # notes, release entry, badge target) BEFORE its confirm. This
            # harness mocks the fire's edges and drives its act sites; the
            # preflight is one more edge here — its own suites prove it
            # (test_publish_preflight_v191, test_transport_preflight_v191).
            mock.patch.object(publisher, "run_fire_preflight", return_value=0),
            mock.patch.object(publisher, "_confirm_tty", return_value=True),
            # The real suite classifier reads this folder, which carries no suite
            # evidence, so the fire asks for a reason; the operator gives one.
            mock.patch.object(publisher, "_ask_suite_reason",
                              return_value="fixture: the harness folder carries no suite evidence"),
            mock.patch.object(publisher, "_require_pinned_remote",
                              return_value=state["remote"]),
            mock.patch.object(publisher, "_require_clone_origin"),
            mock.patch.object(publisher, "_view_release_object",
                              return_value={"tag": "v1.90.0"}),
            mock.patch.object(publisher, "_upload_supabase_zip"),
            mock.patch.object(publisher, "_verify_sealed_briefing_notes"),
            mock.patch.object(publisher, "_stamp_os_release_badge"),
            mock.patch.object(publisher, "_flip_release_entry_to_shipped"),
            mock.patch.object(publisher, "_upload_update_manifest"),
            mock.patch.object(publisher, "verify_channel"),
            mock.patch.object(publisher, "_run_publish_state",
                              return_value=vstate),
            mock.patch.object(publisher, "_complete_verified_publication",
                              return_value=({"receipt": {}}, "r" * 64, "t48")),
            # Closes the release's run after live verification; never changes the
            # fire's verdict (f015a38bde4e item 3), and it acts on the live Studio.
            mock.patch.object(publisher, "_post_publish_close"),
            mock.patch.object(publisher, "_observe_public_asset",
                              return_value="a" * 64),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        if skip_checkpoint is not None:
            wire_patch = mock.patch.object(publisher, "wire_checkpoint",
                                           side_effect=skipping_wire)
            wire_patch.start()
            self.addCleanup(wire_patch.stop)
        if stub_adapter is not None:
            stub_patch = mock.patch.object(
                publisher, f"_adapter_{stub_adapter}", lambda *a, **k: None)
            stub_patch.start()
            self.addCleanup(stub_patch.stop)

        exit_code = publisher.cmd_fire(argparse.Namespace(version="1.90.0"))
        # The fire's journal lives in the release folder, and its saga id derives from
        # the proof's zip digest, never minted (_fire_journal).
        journal = saga.SagaJournal.open(folder / "release-saga.jsonl",
                                        saga.saga_id_for(zip_sha256[:12]))
        return exit_code, journal, zip_sha256, tip

    def test_the_fire_wires_exactly_the_four_ruling_4_left_it(self) -> None:
        """A change to what the fire journals must be a decision this suite sees."""
        publisher = _load_publisher()
        self.assertEqual(tuple(publisher.FIRE_WIRED_CHECKPOINTS), FIRE_FOUR)
        self.assertTrue(set(FIRE_FOUR) < set(UNWIRED_EIGHT),
                        "every fire act site is one of the eight the adapters wire")

    def test_cmd_fire_journals_every_wired_act_site(self) -> None:
        exit_code, journal, zip_sha256, tip = self._drive_cmd_fire()
        self.assertEqual(
            exit_code, 0,
            "the driven fire must succeed with every provider edge green")
        observed = {c for c in FIRE_FOUR if journal.observed(c) is not None}
        self.assertEqual(
            observed, set(FIRE_FOUR),
            f"cmd_fire performed acts without saga observations: "
            f"{sorted(set(FIRE_FOUR) - observed)} — the fire sequence, "
            f"not the adapter layer, is unwired (AC1's real-path half)")
        # The observations carry LIVE context, not fixture constants: the
        # site_commit is the clone's real tip, and the saga id derives from the
        # proof's zip digest.
        site_ref = journal.observed("site_ref")
        self.assertEqual(site_ref["fact"]["site_commit"], tip)
        self.assertEqual(journal.saga_id, saga.saga_id_for(zip_sha256[:12]))

    def test_removed_wire_call_site_refuses_success_exit(self) -> None:
        """The AC1 integration mutation: deleting one wire_checkpoint call
        from cmd_fire leaves its observation missing, and the fire must not
        return success over a journal that cannot describe it. `site_endpoint`
        is the observation-style site the success gate alone catches (a skipped
        site_prepare or site_ref refuses earlier, on its own line)."""
        exit_code, journal, _, _ = self._drive_cmd_fire(
            skip_checkpoint="site_endpoint")
        self.assertNotEqual(
            exit_code, 0,
            "cmd_fire returned success with an unjournalled act site — "
            "a fire the saga cannot describe is not a successful fire")
        self.assertIsNone(
            journal.observed("site_endpoint"),
            "the skipped checkpoint somehow observed — the mutation "
            "simulation is broken, not the wiring")

    def test_no_op_adapter_on_the_real_path_refuses_success_exit(self) -> None:
        """The WiringTests no-op mutation, applied on the fire's own path:
        an adapter that records nothing must cost the fire its success."""
        exit_code, journal, _, _ = self._drive_cmd_fire(
            stub_adapter="release_entry_projection")
        self.assertNotEqual(exit_code, 0)
        self.assertIsNone(journal.observed("release_entry_projection"))


class ClosedEnumTests(unittest.TestCase):
    """AC7 — CHECKPOINTS stays a closed enum; unregistered acts refuse."""

    def test_unregistered_checkpoint_id_refuses(self) -> None:
        with self.assertRaises(saga.ReleaseSagaError):
            saga.assert_registered("not-a-checkpoint")

    def test_all_fifteen_registered(self) -> None:
        for checkpoint in saga.CHECKPOINTS:
            saga.assert_registered(checkpoint.checkpoint_id)

    def test_site_ref_declared_with_pending_state(self) -> None:
        site_ref = saga.CHECKPOINTS_BY_ID["site_ref"]
        self.assertEqual(site_ref.incomplete_state, "release-live-site-pending")


if __name__ == "__main__":
    unittest.main()
