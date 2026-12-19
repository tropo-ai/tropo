#!/usr/bin/env python3
"""v1.91 S3 AC1 + AC5 (176a8995) — the preflight subcommand exists; site_endpoint.

AC1's verify command is `python3 vault/tools/tropo-publish-release.py preflight
--version <v>`. The subcommand exists; this file pins that it does, that it takes
--version, and that its refusals are preflight refusals (a named reason, a nonzero
exit, no argparse error, no prompt). (It was written red, when `preflight` was an
"invalid choice"; that is long since cured.) The per-precondition behaviour
(transport, badge target, marker, entry uid) lives in the sibling *_v191.py suites.

The tool is run as a COPY inside a Studio-shaped temp tree (temp_studio.py):
tropo-publish-release.py resolves its roots from its own location, so running
the real file would read the operator's real releases root and could let a
refusal recorder write into the real studio.

AC5 is network-bound (tropo-ai.com) and is documented as a skip with reason —
see SiteEndpointAC5.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import temp_studio  # noqa: E402

TOOL = "tropo-publish-release.py"


def _run(studio: temp_studio.TempStudio, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(studio.tools / TOOL), *args],
        cwd=str(studio.root), capture_output=True, text=True, timeout=120,
        stdin=subprocess.DEVNULL)


class PreflightSubcommandTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="s3-preflight-cli-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.studio = temp_studio.TempStudio(tmp / "studios" / "argo-os").build()
        shutil.copy2(temp_studio.REAL_TOOLS / TOOL, self.studio.tools / TOOL)

    def test_preflight_help_exits_zero(self) -> None:
        proc = _run(self.studio, "preflight", "--help")
        self.assertEqual(
            proc.returncode, 0,
            "publish-release has no preflight subcommand (S3 AC1: `preflight "
            f"--version <v>` must exist and run BEFORE the TTY confirm):\n"
            f"{(proc.stdout + proc.stderr).strip()[-400:]}")
        self.assertIn("--version", proc.stdout,
                      "preflight must take --version, the identity AC1's command passes")

    def test_preflight_on_a_version_with_no_proof_is_a_preflight_refusal(self) -> None:
        """A missing precondition is a precondition like any other: the preflight names
        it and exits nonzero — it is not an argparse error, and it asks nothing
        (stdin is /dev/null).

        What it names moved with the publisher's input contract (AC9, version -> release folder -> proof): the first
        thing a version needs is its proof, so a version with no folder is refused for having no release-proof.json,
        that nothing proves what the folder's zip holds so it is not publishable, and how to build it. The test pins
        that the refusal names the missing proof and says what to do next, which is what a person needs from it
        (T132, f01521c101a4). The refusal for a version that HAS its proof but was never staged is the next test."""
        proc = _run(self.studio, "preflight", "--version", "9.9.9")
        out = proc.stdout + proc.stderr
        self.assertNotEqual(proc.returncode, 0, "a version with no proof preflighted green")
        self.assertNotIn("invalid choice", out,
                         f"`preflight` is not a subcommand yet:\n{out.strip()[-300:]}")
        self.assertRegex(out, r"(?i)no release-proof\.json|not publishable",
                         f"refusal does not name the missing proof:\n{out.strip()[-300:]}")
        self.assertRegex(out, r"(?i)\bbuild it\b",
                         f"refusal does not say what to do next:\n{out.strip()[-300:]}")
        self.assertNotIn("[y/N]", out, "preflight prompted a human")

    def test_preflight_on_a_version_with_its_proof_but_never_staged_says_to_stage_it(self) -> None:
        """The plain 'not staged' refusal (T133 reader, F2): this version HAS a proof, but nothing was staged from it, so
        the next step is `stage`, not rebuilding. The first refusal names the release folder; the proof and zip are put
        there, and the same command is run again."""
        first = _run(self.studio, "preflight", "--version", "9.9.8")
        found = re.search(r"no release-proof\.json in (\S+?):", first.stdout + first.stderr)
        self.assertIsNotNone(found, f"the refusal no longer names the release folder:\n{(first.stdout + first.stderr)[-300:]}")
        folder = Path(found.group(1))
        folder.mkdir(parents=True)
        zip_path = folder / "tropo-os-v9.9.8.zip"
        with zipfile.ZipFile(zip_path, "w") as box:
            box.writestr("README.md", "a box\n")
        proof = {"version": "9.9.8", "zip_sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
                 "checks": [{"id": "packing-list-matches", "verdict": "pass", "detail": ""}]}
        (folder / "release-proof.json").write_text(json.dumps(proof))
        proc = _run(self.studio, "preflight", "--version", "9.9.8")
        out = proc.stdout + proc.stderr
        self.assertNotEqual(proc.returncode, 0, "a version that was never staged preflighted green")
        self.assertNotIn("no release-proof.json", out, "the proof is there and was not read")
        self.assertRegex(out, r"(?i)no publish-state", f"refusal does not say nothing was staged:\n{out.strip()[-300:]}")
        self.assertRegex(out, r"(?i)stage --version 9\.9\.8", f"refusal does not say what to do next:\n{out.strip()[-300:]}")
        self.assertNotIn("[y/N]", out, "preflight prompted a human")


class SiteEndpointAC5(unittest.TestCase):
    @unittest.skip(
        "S3 AC5 needs the world: tropo-verify-release-live.py must OBSERVE "
        "site_endpoint — download and hash the public badge asset — or the "
        "observation must be retired out loud. As of 14 December 2026 (T133, "
        "read again): tropo-verify-release-live.py does observe and hash the site "
        "endpoint (observe_site_endpoint, --require-site-endpoint); "
        "https://tropo-ai.com/api/os-release answers 200 and "
        "/os-release.json still 404s; and lib/release_completion.py "
        "REQUIRED_FACTS still binds publication_receipt, bus_published_event, "
        "run_published_event, closed_records, scorecard and nothing about the "
        "site. What is left for the spec's owner: the endpoint is shipped, so verify by "
        "hand once, python3 vault/tools/tropo-verify-release-live.py "
        "--release-plan-uid <uid> --require-site-endpoint must report a SEEN "
        "site_endpoint fact with its sha256, and either bind that fact in "
        "REQUIRED_FACTS or record the retirement in the spec. No offline "
        "fixture can stand in for a public URL.")
    def test_site_endpoint_is_observed_or_retired(self) -> None:
        raise AssertionError("unreachable — skipped with reason above")


if __name__ == "__main__":
    unittest.main()
