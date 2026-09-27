#!/usr/bin/env python3
"""f01509d2252a AC9: the publisher's input contract is version, then folder, then proof.

Every test runs a real command head against a scratch release folder. Outward commands
and the network are stubbed to fail loudly, so a test that reaches one by accident
turns red instead of publishing.
"""
from __future__ import annotations

import contextlib
import getpass
import hashlib
import importlib.util
import inspect
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
_spec = importlib.util.spec_from_file_location("_publish_reads_folder", TOOLS / "tropo-publish-release.py")
pub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pub)
receipts = pub.release_receipt
# _saga() and _suite_capture() resolve their libs through tropo_roots.VAULT_DIR, which
# the tests patch to a scratch root; load them once against the real tree first.
pub._saga()
pub._suite_capture()

VERSION = "9.9.1"
WORLD_GATES = {"fire-staged-state", "fire-remote-identity", "fire-transport", "fire-package-asset",
               "fire-release-entry", "fire-gh-auth", "fire-supabase-credentials", "fire-badge-target"}


class ReleaseFolder(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        for key, value in (("RELEASES_DIR", self.root / "releases"), ("STUDIO_ROOT", self.root),
                           ("VAULT_DIR", self.root / "vault")):
            self.stack.enter_context(patch.object(pub.tropo_roots, key, value))
        self.stack.enter_context(patch.object(pub, "_run", side_effect=AssertionError("outward command")))
        self.stack.enter_context(patch.object(pub.urllib.request, "urlopen", side_effect=AssertionError("network")))
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        self.stack.enter_context(contextlib.redirect_stdout(self.stdout))
        self.stack.enter_context(contextlib.redirect_stderr(self.stderr))
        self.folder = self.root / "releases" / f"v{VERSION}"
        self.folder.mkdir(parents=True)
        self.zip = self.folder / f"tropo-os-v{VERSION}.zip"
        with zipfile.ZipFile(self.zip, "w") as box:
            for name, mode in (("bin/tool.sh", 0o100755), ("README.md", 0o100644)):
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.external_attr = mode << 16
                box.writestr(info, f"{name}\n")
        self.zip_sha = hashlib.sha256(self.zip.read_bytes()).hexdigest()
        self.proof = {"version": VERSION, "release_commit": "a" * 40, "zip_sha256": self.zip_sha,
                      "content_sha256": "c" * 64, "packing_list_sha256": "d" * 64,
                      "checks": [{"id": "packing-list-matches", "verdict": "pass", "detail": ""}],
                      "built_at": "2026-09-17T00:00:00+00:00", "built_by": "builder", "tool_version": {}}
        (self.folder / "release-proof.json").write_text(json.dumps(self.proof))

    def args(self, **extra):
        return SimpleNamespace(**{"version": VERSION, "activation_uid": None, "remote": None,
                                  "clone": None, "clone_dir": None, "allow_delete": False, **extra})

    def staged(self):
        clone = self.root / "clone"
        (clone / ".git").mkdir(parents=True)
        state = {"version": VERSION, "tag": f"v{VERSION}", "staged_sha": "e" * 40,
                 "zip_sha256": self.zip_sha, "release_commit": "a" * 40,
                 "remote": pub.DEFAULT_REMOTE, "clone_dir": str(clone)}
        pub._write_state(VERSION, state)
        entry = self.root / "vault" / "files" / "e0000000000a.md"
        entry.parent.mkdir(parents=True)
        entry.write_text(f"---\nuid: e0000000000a\ntype: release\nrelease_version: {VERSION}\n---\n")
        return state

    def journal_rows(self):
        path = self.folder / "release-saga.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []

    # ── refusals name the proof ────────────────────────────────────────────────

    def assert_every_head_refuses(self, needle):
        for head in (pub.cmd_promote, pub.cmd_fire):
            with self.subTest(head=head.__name__), self.assertRaises(pub.PublishError) as caught:
                head(self.args())
            self.assertIn(needle, str(caught.exception))
        self.assertEqual(pub.cmd_stage(self.args()), 3)
        self.assertIn(needle, self.stderr.getvalue())

    def test_promote_stage_and_fire_refuse_a_folder_without_its_proof(self):
        (self.folder / "release-proof.json").unlink()
        self.assert_every_head_refuses("release-proof.json")

    def test_a_zip_that_differs_from_its_proof_is_refused(self):
        with self.zip.open("ab") as handle:
            handle.write(b"x")
        self.assert_every_head_refuses("release-proof.json records")

    def test_a_proof_carrying_a_could_not_run_check_is_not_shippable(self):
        """Amendment row 19 clause 3, WIRED — the clause that was nearly left as prose.

        Row 19 clause 1 lets a check that cannot run for a fact about the MACHINE record
        its verdict without stopping the build: pytest absent is not the box's fault. The
        strictness moved to clause 3 instead — such a proof is not shippable. The
        director's view was that clause 3 needed no gate, because RELEASING.md states it
        and the release owner reads the proof before promote. Metis G136, as non-author,
        answered that this tool then had no reader of `could-not-run` at all, so a proof
        carrying one would publish.

        A rule whose only reader is a human remembering to look is the first face of the
        declared-but-not-wired family, and "does any check say could-not-run" is
        mechanically decidable — a shape question, which is exactly what a deterministic
        gate may assert. So it is asserted here, and the doc line is written too.
        """
        self.proof["checks"].append(
            {"id": "shipped-tests-collect", "verdict": "could-not-run",
             "detail": "pytest is not importable on this machine, so the shipped modules "
                       "were NOT probed"})
        (self.folder / "release-proof.json").write_text(json.dumps(self.proof))
        # Named, not merely counted: an operator must know WHICH check did not run.
        self.assert_every_head_refuses("shipped-tests-collect")
        with self.assertRaises(pub.PublishError) as caught:
            pub._require_proof(VERSION)
        message = str(caught.exception)
        self.assertIn("not\nshippable".replace("\n", " "), message)
        self.assertIn("amendment row 19", message)
        self.assertIn("Rebuild the folder on a machine that can run every check", message)

    def test_a_blind_verdict_is_not_a_could_not_run_and_still_ships(self):
        """The distinction the rule turns on, asserted so it cannot erode.

        `blind` means the check RAN and honestly reported that it cannot discriminate in
        this situation — the build-day check on a build made on the commit's own date is
        the case it exists for. `could-not-run` means it never executed. One word apart in
        a proof and opposite in meaning: conflating them would make every blind build
        unshippable, which is not what row 19 says and would block a legitimate release.
        """
        self.proof["checks"].append(
            {"id": "generated-carries-no-build-date", "verdict": "blind",
             "detail": "the build day is the commit day 2026-09-18"})
        (self.folder / "release-proof.json").write_text(json.dumps(self.proof))
        proof = pub._require_proof(VERSION)
        self.assertEqual(proof["version"], VERSION)
        self.assertEqual(pub._unrunnable_checks(proof), [])

    def test_verify_only_is_the_one_path_exempt_from_the_shippability_rule(self):
        """verify-only records remote proof for a release that is ALREADY public.

        Refusing there would not prevent a publication; it would prevent us recording one
        that already happened, which leaves the studio less honest rather than more. Every
        path that leads TO public — stage, fire, receive — takes the default and refuses,
        which the test above proves. This one proves the exemption is real and reached.
        """
        self.proof["checks"].append(
            {"id": "shipped-tests-collect", "verdict": "could-not-run", "detail": "no pytest"})
        (self.folder / "release-proof.json").write_text(json.dumps(self.proof))
        # The proof reader itself, at the setting verify-only passes.
        proof = pub._require_proof(VERSION, for_publication=False)
        self.assertEqual(proof["version"], VERSION)
        # And through the command: it may fail later for want of a remote or a network,
        # but it must not fail on shippability.
        try:
            pub.cmd_verify_only(self.args())
        except pub.PublishError as exc:  # pragma: no cover - depends on local git config
            self.assertNotIn("not shippable", str(exc))
        self.assertNotIn("not shippable", self.stderr.getvalue())

    def test_an_old_signature_call_names_the_replacement(self):
        with self.assertRaises(pub.PublishError) as caught:
            pub.cmd_fire(self.args(activation_uid="abcd12345678"))
        self.assertIn("promote --version", str(caught.exception))
        with patch.object(sys, "argv", ["tropo-publish-release.py", "promote", "--version", VERSION,
                                        "--activation-uid", "abcd12345678"]):
            self.assertEqual(pub.main(), 2)
        self.assertIn("tropo-release-folder.py --plan", self.stderr.getvalue())

    # ── stage ──────────────────────────────────────────────────────────────────

    def test_stage_resets_to_the_remote_and_rechecks_the_proof_just_before_unpacking(self):
        clone = self.root / "clone"
        clone.mkdir()
        calls, real_proof, real_unpack = [], pub._require_proof, pub._unpack_proven_zip
        modes = {}

        def unpack(zip_path, target):
            calls.append("unpack")
            box = real_unpack(zip_path, target)
            modes.update({p.name: p.stat().st_mode & 0o777 for p in box.rglob("*") if p.is_file()})
            return box

        def git(argv, cwd, check=True, timeout=120, env=None):
            calls.append(" ".join(argv[:2]))
            return SimpleNamespace(stdout="f" * 40, returncode=0)

        with patch.object(pub, "_require_proof", side_effect=lambda v: calls.append("proof") or real_proof(v)), \
             patch.object(pub, "_unpack_proven_zip", side_effect=unpack), \
             patch.object(pub, "_ensure_staged_clone", return_value=clone), patch.object(pub, "_git", side_effect=git), \
             patch.object(pub, "_rsync_preview_and_apply", return_value=[]), \
             patch.object(pub, "_changelog_equality_assert"):
            self.assertEqual(pub.cmd_stage(self.args()), 0)
        self.assertLess(calls.index("fetch origin"), calls.index("reset --hard"))
        self.assertLess(calls.index("reset --hard"), calls.index("unpack"))
        self.assertEqual(calls[calls.index("unpack") - 1], "proof")
        self.assertEqual(modes, {"tool.sh": 0o755, "README.md": 0o644})
        state = pub._read_state(VERSION)
        self.assertEqual((state["zip_sha256"], "activation_uid" in state), (self.zip_sha, False))
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()),
                         ["publish-state.json", "release-proof.json", f"tropo-os-v{VERSION}.zip"])

    def test_the_entrys_copy_of_the_proof_carries_no_os_username(self):
        """Mike-ruled 2026-09-17: a release entry ships, and built_by is the builder's
        OS username. The folder's proof keeps it; the entry's copy does not."""
        state = self.staged()
        stamped = {}
        with patch.object(pub, "_stamp_release_entry", side_effect=lambda v, **f: stamped.update(f) or True), \
             patch.object(pub, "_finalize_verified_publication_locked",
                          return_value=({"published_at": "t", "tag": f"v{VERSION}", "public_url": "u",
                                         "verify_live_at": "t"}, "d" * 64, "fixture")), \
             patch.object(pub, "_validated_receipt_observation", return_value={}), \
             patch.object(pub.tropo_roots, "STUDIO_ROOT", self.root):
            (self.root / ".tropo").mkdir(exist_ok=True)
            pub._complete_verified_publication(VERSION, state, {}, release_observation={},
                                               ac7_context={"proof": self.proof,
                                                            "confirmation": {"tty": True}})
        self.assertIn("built_by", self.proof)
        self.assertNotIn("built_by", stamped["release_proof"])
        self.assertEqual(stamped["release_proof"]["zip_sha256"], self.zip_sha)
        self.assertEqual(stamped["release_confirmation"], {"tty": True})

    def test_an_unpack_that_would_leave_the_scratch_refuses(self):
        evil = self.root / "evil.zip"
        with zipfile.ZipFile(evil, "w") as box:
            box.writestr("../escape.txt", "x")
        with self.assertRaises(pub.PublishError):
            pub._unpack_proven_zip(evil, self.root / "scratch")
        self.assertFalse((self.root / "escape.txt").exists())

    # ── fire records the terminal yes ──────────────────────────────────────────

    #: This folder has no suite evidence, so it reads MISSING and the fire asks for a
    #: reason (f015188cef9c); the tests of the yes answer it.
    SUITE_REASON = "fixture: this folder carries no suite evidence"

    def fire(self, answer, suite_reason=SUITE_REASON):
        state = self.staged()
        with patch.object(pub, "_confirm_tty", return_value=answer), \
             patch.object(pub, "_ask_suite_reason", return_value=suite_reason), \
             patch.object(pub, "_require_clone_origin", side_effect=pub.PublishError("stop after the yes")):
            return pub.cmd_fire(self.args(), preflight_rc=0, prepared_state=state)

    #: The saga entry's closed key set. The suite keys are journaled with the yes
    #: (f015188cef9c); the entry copied onto the release carries only suite_state.
    CONFIRMED_KEYS = {"event", "saga_id", "checkpoint", "timestamp", "version", "zip_sha256",
                      "confirmed_at", "tty", "suite_state", "suite_counts", "suite_reason"}

    def test_a_no_at_the_terminal_records_nothing_and_publishes_nothing(self):
        self.assertEqual(self.fire(False), 6)
        self.assertEqual([r for r in self.journal_rows() if r["event"] == "operator_confirmed"], [])

    def test_a_yes_records_exactly_one_confirmation_in_the_one_saga_journal(self):
        self.assertEqual(self.fire(True), 7)
        confirmed = [r for r in self.journal_rows() if r["event"] == "operator_confirmed"]
        self.assertEqual(len(confirmed), 1)
        self.assertEqual((confirmed[0]["version"], confirmed[0]["zip_sha256"], confirmed[0]["tty"]),
                         (VERSION, self.zip_sha, True))
        # Metis G136's catch on the first AC9 pass: asserting the fields are RIGHT left a
        # username added to the entry green. The key set is closed — the entry is copied
        # onto a release entry that ships, so a new key is a leak until someone rules on it.
        self.assertEqual(set(confirmed[0]), self.CONFIRMED_KEYS)
        self.assertEqual((confirmed[0]["suite_state"], confirmed[0]["suite_reason"]),
                         ("MISSING", self.SUITE_REASON))
        for value in confirmed[0].values():
            self.assertNotIn(getpass.getuser(), str(value))

    # Negative cases for the f015188cef9c reconciliation: each edit above must still let
    # a real regression through to red.

    def test_the_preload_is_what_resolves_the_lib_and_a_missing_one_fails_loudly(self):
        """Edit 1. Without the preload, the patched VAULT_DIR holds no lib: the load
        raises, and a failed load leaves nothing half-built cached for the next call."""
        cached = sys.modules.pop("suite_capture_f015188cef9c")
        try:
            with self.assertRaises(FileNotFoundError):
                pub._suite_capture()
            self.assertNotIn("suite_capture_f015188cef9c", sys.modules)
        finally:
            sys.modules["suite_capture_f015188cef9c"] = cached

    def test_a_yes_without_a_suite_reason_records_nothing(self):
        """Edit 2. The patched reason does not mask the path: with no reason, the yes is
        a NO and no confirmation is written."""
        self.assertEqual(self.fire(True, suite_reason=None), 6)
        self.assertEqual([r for r in self.journal_rows() if r["event"] == "operator_confirmed"], [])

    def test_the_widened_key_set_still_refuses_an_unruled_key(self):
        """Edit 3. The closed set gained exactly the three suite keys; a recorder adding
        anything else still turns the yes test red."""
        real = pub._record_operator_confirmed

        def leaky(journal, version, zip_sha256, **suite):
            journal.append("operator_confirmed", "operator_confirmation", version=version,
                           zip_sha256=zip_sha256, confirmed_at="t", tty=True, host="leak", **suite)
            return {}
        with patch.object(pub, "_record_operator_confirmed", side_effect=leaky):
            self.assertEqual(self.fire(True), 7)
        confirmed = [r for r in self.journal_rows() if r["event"] == "operator_confirmed"]
        self.assertNotEqual(set(confirmed[0]), self.CONFIRMED_KEYS)
        self.assertIn("host", set(confirmed[0]) - self.CONFIRMED_KEYS)
        self.assertIs(pub._record_operator_confirmed, real)

    def test_the_confirmation_copied_onto_the_entry_carries_only_the_four_fields(self):
        """The negative Metis named: a recorder that adds anything must turn this red."""
        journal = pub._fire_journal(VERSION, self.zip_sha)
        self.assertEqual(set(pub._record_operator_confirmed(journal, VERSION, self.zip_sha)),
                         {"version", "zip_sha256", "confirmed_at", "tty"})
        self.assertEqual([p.relative_to(self.root).as_posix() for p in self.root.rglob("release-saga.jsonl")],
                         [f"releases/v{VERSION}/release-saga.jsonl"])

    # ── the published-release guard (relocated from test_promote_is_one_gesture, whose
    #    fixture resolved an activation; the mechanism is unchanged) ─────────────

    def complete_saga(self):
        journal = pub._fire_journal(VERSION, self.zip_sha)
        for checkpoint in pub.FIRE_WIRED_CHECKPOINTS:
            journal.append(pub._saga().OBSERVED_EVENT, checkpoint)

    def test_republishing_asks_first_and_each_evidence_arm_is_needed(self):
        state = self.staged()
        self.complete_saga()
        source = inspect.getsource(pub._refuse_if_published)
        arms = {"state": (dict(state, published_at="t"), {}, 'state.get("published_at")'),
                "receipt": (state, {"d" * 64: {"version": VERSION, "published_at": "t"}},
                            'receipt.get("version") == version')}
        for arm, (arm_state, found, mutation) in arms.items():
            with self.subTest(arm=arm), patch.object(receipts, "load_release_receipts", return_value=found), \
                 patch.object(pub, "_confirm_tty", return_value=False) as confirm:
                with self.assertRaises(pub.PublishError):
                    pub._refuse_if_published(VERSION, arm_state)
                confirm.assert_called_once()
                namespace = dict(pub.__dict__)
                exec(compile(source.replace(mutation, "False", 1), "<removed-arm>", "exec"), namespace)
                confirm.reset_mock()
                namespace["_refuse_if_published"](VERSION, arm_state)
                confirm.assert_not_called()
        self.assertIn("force-pushed", self.stderr.getvalue())

    def test_an_incomplete_saga_resumes_without_a_second_confirm(self):
        state = dict(self.staged(), published_at="t")
        with patch.object(pub, "_confirm_tty") as confirm:
            pub._refuse_if_published(VERSION, state)
        confirm.assert_not_called()
        self.assertIn(f"SAGA INCOMPLETE", self.stderr.getvalue())
        self.assertIn(f"fire --version {VERSION};", self.stderr.getvalue())

    def test_absent_and_unreadable_receipts_warn(self):
        state = self.staged()
        for effect in (None, receipts.ReleaseReceiptError("bad.json unreadable")):
            with patch.object(receipts, "load_release_receipts", return_value={}, side_effect=effect):
                pub._refuse_if_published(VERSION, state)
        for text in ("no readable receipts", "bad.json", "carries the decision"):
            self.assertIn(text, self.stderr.getvalue())

    def test_the_published_guard_runs_before_preflight_for_fire_and_promote(self):
        pub._write_state(VERSION, dict(self.staged(), published_at="t"))
        self.complete_saga()
        for command in (pub.cmd_fire, pub.cmd_promote):
            with self.subTest(command=command.__name__), patch.object(sys.stdin, "isatty", return_value=False), \
                 patch.object(pub, "run_fire_preflight") as preflight, self.assertRaises(pub.PublishError):
                command(self.args())
            preflight.assert_not_called()
        self.assertIn("not a TTY", self.stderr.getvalue())

    # ── preflight: the eight world gates plus fire-proof, all evaluated ────────

    def preflight(self, verify_rc):
        state = self.staged()

        def run(cmd, **kwargs):
            if "--verify" in cmd:
                return SimpleNamespace(returncode=verify_rc, stdout="verified: ok\nstops: 0\n",
                                       stderr="check: verify-checks-match-proof\n")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch.object(pub.subprocess, "run", side_effect=run), \
             patch.object(pub, "_git", return_value=SimpleNamespace(stdout=state["staged_sha"], returncode=0)), \
             patch.object(pub, "_require_clone_origin"), \
             patch.object(pub, "probe_git_transport", return_value="transport ok"), \
             patch.object(pub, "probe_badge_target", return_value="badge ok"), \
             patch.object(pub, "_load_supabase_credentials", return_value=("https://x.supabase.co", "k")), \
             patch.object(pub, "_verify_sealed_briefing_notes"):
            rc = pub.run_fire_preflight(VERSION, state)
        rows = [json.loads(line) for line in (self.folder / "preflight.jsonl").read_text().splitlines()]
        return rc, {r["gate_id"]: r["verdict"] for r in rows}

    def test_the_roster_is_the_eight_world_gates_plus_fire_proof(self):
        preflight = pub._load_release_preflight()
        self.assertEqual({row[0] for row in preflight.PRE_OUTWARD_FIRE_ROSTER}, WORLD_GATES | {"fire-proof"})
        rc, verdicts = self.preflight(verify_rc=0)
        self.assertEqual((rc, set(verdicts)), (0, WORLD_GATES | {"fire-proof"}))
        self.assertEqual(set(verdicts.values()), {preflight.VERDICT_PASS})

    def test_fire_proof_refuses_when_verify_refuses(self):
        rc, verdicts = self.preflight(verify_rc=1)
        self.assertEqual((rc, verdicts["fire-proof"]), (2, pub._load_release_preflight().VERDICT_REFUSED))


class ReceiptV3(unittest.TestCase):
    def receipt(self, observed):
        url = f"https://github.com/tropo-ai/tropo/releases/tag/v{VERSION}"
        core = receipts.make_release_receipt(
            version=VERSION, tag=f"v{VERSION}", public_url=url, remote_main_sha="b" * 40,
            remote_tag_sha="b" * 40, release_object_tag=f"v{VERSION}", release_object_url=url,
            release_object_published_at="2026-09-17T00:00:00Z", release_object_is_draft=False,
            published_at="2026-09-17T00:00:00Z", verify_live_at="2026-09-17T00:01:00Z")
        core.update({"schema_version": receipts.SCHEMA_VERSION_V3, "release_entry_uid": "e0000000000a",
                     "release_commit": "a" * 40, "zip_sha256": "1" * 64, "content_sha256": "2" * 64,
                     "transaction_id": f"fire-{VERSION}-111111111111",
                     "public_asset_observations": [{"url": "https://x.supabase.co/v.zip",
                                                    "observed_sha256": observed}]})
        return core

    def test_a_v3_receipt_reads_back_through_the_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipts.write_release_receipt(Path(tmp).resolve(), self.receipt("1" * 64))
            loaded = receipts.load_release_receipts(Path(tmp).resolve())
        self.assertEqual([r["schema_version"] for r in loaded.values()], [receipts.SCHEMA_VERSION_V3])

    def test_a_served_sha_that_differs_from_the_proof_is_refused(self):
        receipts.validate_any_release_receipt(self.receipt("1" * 64))
        with self.assertRaisesRegex(receipts.ReleaseReceiptError, "hashed to 999999999999"):
            receipts.validate_any_release_receipt(self.receipt("9" * 64))


if __name__ == "__main__":
    unittest.main()
