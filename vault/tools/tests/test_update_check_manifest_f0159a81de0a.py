#!/usr/bin/env python3
"""The daily update check reaches the manifest the build publishes — task f0159a81de0a.

WHAT WAS WRONG, measured on 2026-10-08. `tropo-boot-run.py update-check` asked for
`<package base>/manifest.json`. The build publishes `releases/updates-manifest.json`, a level
up and under another name. The server answered HTTP 400 with `NoSuchKey`, the tool called that
"offline or unreachable", and `tropo-studio-status.py` kept reporting the loop fresh. Past the
address there were two more faults the same silence hid: it read `latest`/`version`, keys no
producer writes (the manifest carries `current`), and it compared versions as STRINGS, so
`1.99.0 > 1.102.0`.

Every earlier update-check test passed `--offline`, so the fetch path had never run under a
test: that is how all three lived. These tests fetch, from a local server that answers the way
the real one does, and each is written to turn red when the mechanism it names is removed
(`mutate_update_check.py` removes each one in turn).

The suite drives the CLI as a subprocess on a throwaway Studio, as the agent does.
TROPO_BOOT_RUN_TOOL=<path> points it at a mutated copy.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
TOOL = Path(os.environ.get("TROPO_BOOT_RUN_TOOL") or TOOLS / "tropo-boot-run.py")
GENERATOR = TOOLS / "tropo-generate-update-manifest.py"
BUILDER = TOOLS / "tropo-build-release.py"
UPDATE_LINE_TEXT = "Studio update available"
# What the real server answers for an address that holds no object (measured with curl, 2026-10-08).
NO_SUCH_KEY = (b'{"statusCode":"404","error":"not_found","message":"Object not found","code":"NoSuchKey"}')
# Only a string: nothing here touches the network at this address.
REAL_PROJECT = "https://hnghnxyevylqjhtrbtvw.supabase.co"
AGENT = "fixture-agent"


def _load(path: Path, name: str, env: dict | None = None):
    saved = {k: os.environ.get(k) for k in (env or {})}
    os.environ.update(env or {})
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except SystemExit:
            pass
        return module
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(handler):  # noqa: N805
                self.seen.append(handler.path)
                if handler.path.split("?")[0] == self.serve_path:
                    body, code = json.dumps(self.manifest).encode(), 200
                else:
                    body, code = NO_SUCH_KEY, 400          # the real server's answer for a missing object
                handler.send_response(code)
                handler.send_header("Content-Type", "application/json")
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                handler.wfile.write(body)

            def log_message(handler, *args):  # noqa: N805
                pass

        super().__init__(("127.0.0.1", 0), Handler)
        self.seen: list[str] = []
        self.serve_path = "/nothing"
        self.manifest: dict = {}

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"


class UpdateCheckFetches(unittest.TestCase):
    """A throwaway Studio and a local server that answers the way the real one does."""

    LOCAL = "v1.99.0"

    @classmethod
    def setUpClass(cls) -> None:
        previous = os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
        os.environ["NEXT_PUBLIC_SUPABASE_URL"] = REAL_PROJECT      # held across the call: the resolver reads it then
        try:
            build = _load(BUILDER, "_bld_for_update_check_test")
            cls.build_url = build._resolve_update_manifest_url()
        finally:
            if previous is None:
                os.environ.pop("NEXT_PUBLIC_SUPABASE_URL", None)
            else:
                os.environ["NEXT_PUBLIC_SUPABASE_URL"] = previous
        assert cls.build_url, "the release build resolved no manifest address; this suite cannot say what is published"
        cls.build_path = urlparse(cls.build_url).path

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="update-check-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "studio"
        for sub in ("vault/tools", "vault/updates/pending", "vault/files", "vault/studio-ops/logs",
                    ".tropo/flags", "playbook-runs"):
            (self.root / sub).mkdir(parents=True)
        shutil.copy2(TOOL, self.root / "vault" / "tools" / "tropo-boot-run.py")
        shutil.copy2(GENERATOR, self.root / "vault" / "tools" / GENERATOR.name)
        shutil.copytree(TOOLS / "lib", self.root / "vault" / "tools" / "lib", dirs_exist_ok=True)
        (self.root / ".tropo" / "version.md").write_text(self.LOCAL + "\n", encoding="utf-8")
        self.server = _Server()
        self.server.serve_path = self.build_path
        self.server.manifest = {"current": "1.100.0", "minimum_supported": "1.2.0", "updates": []}
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self._stop)

    def _stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def point_update_source_at(self, url: str) -> None:
        (self.root / ".tropo" / "update-source.json").write_text(
            json.dumps({"schema_id": "tropo.update-source/v1", "manifest_url": url}), encoding="utf-8")

    def point_at_the_server(self) -> None:
        self.point_update_source_at(self.server.base + self.build_path)

    def check(self, env_extra: dict | None = None, studio: Path | None = None) -> subprocess.CompletedProcess:
        env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")}
        env.update(env_extra or {})
        root = studio or self.root
        return subprocess.run(
            [sys.executable, "-E", "-B", str(root / "vault" / "tools" / "tropo-boot-run.py"),
             "--studio", str(root), "update-check", "--as", AGENT],
            cwd=root, capture_output=True, text=True, env=env, timeout=120)

    def ops_rows(self) -> list[dict]:
        rows = []
        for path in (self.root / "vault" / "studio-ops" / "logs").glob("*.jsonl"):
            rows += [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return rows

    # -- the address ---------------------------------------------------------------------------

    def test_1_a_shipped_studio_asks_the_address_the_build_wrote_for_it_and_hears_of_a_release(self) -> None:
        self.point_at_the_server()
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual([p.split("?")[0] for p in self.server.seen], [self.build_path],
                         "exactly one request, to the path the build publishes")
        self.assertIn("published 1.100.0", proc.stdout)
        self.assertEqual(proc.stdout.count(UPDATE_LINE_TEXT), 1, proc.stdout)
        self.assertNotIn("[WARN]", proc.stdout)

    def test_2_a_source_studio_derives_the_address_from_its_publish_environment(self) -> None:
        proc = self.check({"NEXT_PUBLIC_SUPABASE_URL": self.server.base})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual([p.split("?")[0] for p in self.server.seen], [self.build_path], proc.stdout)
        self.assertIn(UPDATE_LINE_TEXT, proc.stdout)

    def test_3_the_derived_address_is_the_address_the_build_publishes(self) -> None:
        """Two readers of one fact: the boot tool's derivation and the release build's, same input."""
        mine = _load(self.root / "vault" / "tools" / "tropo-boot-run.py", "_boot_run_copy")
        previous = os.environ.get("NEXT_PUBLIC_SUPABASE_URL")
        os.environ["NEXT_PUBLIC_SUPABASE_URL"] = REAL_PROJECT
        try:
            resolver = getattr(mine, "manifest_address", None)
            self.assertIsNotNone(resolver, "the tool has no manifest_address: the address is not a function of anything")
            url, why = resolver(self.root)
        finally:
            if previous is None:
                os.environ.pop("NEXT_PUBLIC_SUPABASE_URL", None)
            else:
                os.environ["NEXT_PUBLIC_SUPABASE_URL"] = previous
        self.assertEqual(url, self.build_url, why)
        # The third reader of the same fact: the publisher, whose `verify-channel` is what studio-status's
        # "live channel: ok" runs. The address must END in the path the publisher uploads to.
        sys.path.insert(0, str(TOOLS))
        try:
            publisher = _load(TOOLS / "tropo-publish-release.py", "_pub_for_update_check_test")
        finally:
            sys.path.remove(str(TOOLS))
        self.assertTrue(url.endswith("/" + publisher.MANIFEST_PUBLIC_PATH),
                        f"{url} does not end in the publisher's {publisher.MANIFEST_PUBLIC_PATH}")

    def test_4_no_address_at_all_is_a_configuration_gap_and_is_not_called_offline(self) -> None:
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("[WARN] no update address", proc.stdout)
        self.assertNotIn("offline or unreachable", proc.stdout)
        self.assertEqual(self.server.seen, [])

    # -- what a failure is --------------------------------------------------------------------

    def test_5_an_http_answer_is_reported_as_an_answer_and_not_as_offline(self) -> None:
        self.server.serve_path = "/somewhere/else"                 # the address now holds no object
        self.point_at_the_server()
        proc = self.check()
        self.assertEqual(proc.returncode, 0, "a boot is never failed over this")
        self.assertIn("answered HTTP 400", proc.stdout)
        self.assertIn("NoSuchKey", proc.stdout)
        self.assertNotIn("offline or unreachable", proc.stdout)
        rows = [r for r in self.ops_rows() if r.get("runner") == "update-discovery"]
        self.assertEqual(len(rows), 1)
        self.assertIn("manifest not read", rows[0]["result"], "the ops row must say the check was blind")
        self.assertEqual(rows[0]["event"], "run_complete", "the freshness contract is unchanged")

    def test_6_a_transport_failure_is_still_a_quiet_skip(self) -> None:
        self.point_update_source_at("http://127.0.0.1:9/storage/v1/object/public/releases/updates-manifest.json")
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("offline or unreachable", proc.stdout)
        self.assertNotIn("[WARN]", proc.stdout)
        # f015b3629eed: still quiet (no warning, exit 0, nothing for the startup signal), but it no longer claims "no update
        # pending" about a manifest it never read. This line used to pin the old sentence.
        self.assertIn("nothing for the startup signal", proc.stdout)
        self.assertNotIn("no studio update pending", proc.stdout)

    def test_16_a_check_that_read_no_manifest_says_so_and_does_not_say_nothing_is_pending(self) -> None:
        """f015b3629eed, V88's measurement: with no update address the check printed "no studio update pending" while its own ops
        row said "manifest not read". "Zero pending after a read" and "nothing was read" are two facts."""
        proc = self.check()                                                # no address: nothing can be read
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        last = [line for line in proc.stdout.splitlines() if line.strip()][-1]
        self.assertIn("update status unknown", last)
        self.assertIn("no manifest was read", last)
        self.assertIn("nothing for the startup signal", last, "the startup signal still has nothing to say")
        self.assertNotIn("no studio update pending", proc.stdout)
        # the other half: after a real read of an empty channel the plain sentence is still printed, and the two differ
        self.server.manifest = {"current": "1.99.0", "updates": []}
        self.point_at_the_server()
        for flag in (self.root / ".tropo" / "flags").glob("update-check-*.flag"):     # a new first-of-day: the tool's date is UTC
            flag.unlink()
        read = self.check()
        read_last = [line for line in read.stdout.splitlines() if line.strip()][-1]
        self.assertIn("no studio update pending", read_last)
        self.assertNotEqual(last, read_last)

    def test_17_a_failed_read_that_falls_back_to_an_earlier_days_cache_says_so(self) -> None:
        """The manifest on hand was written on an earlier day; today's read failed. The check must not report that old answer as
        today's, and the ops row must say the check was blind today."""
        cache = self.root / ".tropo" / "cache" / "update-manifest.json"
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"current": "1.99.0", "updates": []}), encoding="utf-8")
        self.point_update_source_at("http://127.0.0.1:9/storage/v1/object/public/releases/updates-manifest.json")
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        last = [line for line in proc.stdout.splitlines() if line.strip()][-1]
        self.assertIn("today's read failed", last)
        self.assertIn("earlier manifest", last)
        rows = [r for r in self.ops_rows() if r.get("runner") == "update-discovery"]
        self.assertEqual(len(rows), 1)
        self.assertIn("manifest not read", rows[0]["result"], "the ops row said nothing when today's read failed and a cache stood in")

    def test_7_a_body_that_is_not_json_is_named(self) -> None:
        self.server.manifest = None                                # served as the JSON text `null`
        self.point_at_the_server()
        proc = self.check()
        self.assertEqual(proc.returncode, 0)
        self.assertIn("[WARN] the manifest at", proc.stdout)
        self.assertNotIn(UPDATE_LINE_TEXT, proc.stdout)

    # -- the keys and the comparison ---------------------------------------------------------

    def test_8_a_manifest_with_only_the_keys_nobody_writes_is_not_a_valid_one(self) -> None:
        self.server.manifest = {"latest": "9.9.9", "version": "9.9.9", "updates": []}
        self.point_at_the_server()
        proc = self.check()
        self.assertEqual(proc.returncode, 0)
        self.assertIn("carries no 'current' version", proc.stdout)
        self.assertNotIn(UPDATE_LINE_TEXT, proc.stdout, "the old keys must not pass for the real one")

    def test_9_a_manifest_naming_no_release_yet_says_so(self) -> None:
        self.server.manifest = {"current": None, "minimum_supported": None, "updates": []}
        self.point_at_the_server()
        proc = self.check()
        self.assertIn("names no published release yet", proc.stdout)
        self.assertNotIn(UPDATE_LINE_TEXT, proc.stdout)

    def test_10_the_same_version_offers_nothing(self) -> None:
        self.server.manifest = {"current": "1.99.0", "updates": []}
        self.point_at_the_server()
        proc = self.check()
        self.assertIn("no studio update pending", proc.stdout)
        # after a REAL read, exactly the plain sentence (not the earlier-cache one, which contains the same words), and a row that
        # does not call the read blind: a mutant that never counted today's read as a read passed the substring above
        last = [line for line in proc.stdout.splitlines() if line.strip()][-1]
        self.assertEqual("no studio update pending — nothing for the startup signal", last)
        rows = [r for r in self.ops_rows() if r.get("runner") == "update-discovery"]
        self.assertEqual(1, len(rows))
        self.assertNotIn("manifest not read", rows[0]["result"], "a check that read the manifest called itself blind")

    def test_11_a_studio_ahead_of_the_channel_is_not_told_an_update_is_waiting(self) -> None:
        """As strings, '1.99.0' > '1.102.0'. The Studio is on 1.102.0 and the channel on 1.99.0."""
        (self.root / ".tropo" / "version.md").write_text("v1.102.0\n", encoding="utf-8")
        self.server.manifest = {"current": "1.99.0", "updates": []}
        self.point_at_the_server()
        proc = self.check()
        self.assertNotIn(UPDATE_LINE_TEXT, proc.stdout, proc.stdout)
        self.assertIn("ahead of the channel", proc.stdout)

    def test_12_a_newer_release_is_offered_even_when_string_order_says_otherwise(self) -> None:
        """The other direction: '1.102.0' < '1.99.0' as strings, but 1.102.0 is the newer."""
        (self.root / ".tropo" / "version.md").write_text("v1.99.0\n", encoding="utf-8")
        self.server.manifest = {"current": "1.102.0", "updates": []}
        self.point_at_the_server()
        proc = self.check()
        self.assertEqual(proc.stdout.count(UPDATE_LINE_TEXT), 1, proc.stdout)

    def test_13_a_local_version_that_does_not_parse_makes_no_claim(self) -> None:
        (self.root / ".tropo" / "version.md").write_text("---\n", encoding="utf-8")
        self.server.manifest = {"current": "1.100.0", "updates": []}
        self.point_at_the_server()
        proc = self.check()
        self.assertNotIn(UPDATE_LINE_TEXT, proc.stdout)
        self.assertIn("does not parse", proc.stdout)

    def test_14_the_version_reader_agrees_with_the_shared_parser(self) -> None:
        mine = _load(self.root / "vault" / "tools" / "tropo-boot-run.py", "_boot_run_copy2")
        sys.path.insert(0, str(TOOLS))
        try:
            from lib import release_capsule_contract as shared
        finally:
            sys.path.remove(str(TOOLS))
        reader = getattr(mine, "version_tuple", None)
        self.assertIsNotNone(reader, "the tool has no version_tuple: versions are not compared as numbers")
        for text in ("1.102.0", "v1.102.0", " 1.99.0 ", "1.0", "2", "1.2.3.4", "v0.0.1"):
            self.assertEqual(reader(text), shared.parse_version(text), text)
        for text in ("", None, "---", "latest", "1.x.0", "v", "1..2"):
            self.assertIsNone(reader(text), repr(text))

    # -- the cache ------------------------------------------------------------------------------

    def test_15_a_later_agent_today_reads_the_cache_the_first_agent_wrote(self) -> None:
        self.point_at_the_server()
        first = self.check()
        self.assertEqual(self.server.seen.__len__(), 1, first.stdout)
        cache = self.root / ".tropo" / "cache" / "update-manifest.json"
        self.assertTrue(cache.is_file(), "the first agent of the day must leave the cache the later agents read")
        second = self.check()
        self.assertEqual(len(self.server.seen), 1, "the second agent today must not fetch again")
        self.assertIn("already checked today", second.stdout)
        self.assertIn("published 1.100.0", second.stdout, "the later agent reads the version from the cache")
        self.assertEqual(second.stdout.count(UPDATE_LINE_TEXT), 1)


if __name__ == "__main__":
    unittest.main()
