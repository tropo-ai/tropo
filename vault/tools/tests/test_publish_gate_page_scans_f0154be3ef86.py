#!/usr/bin/env python3
"""test_publish_gate_page_scans_f0154be3ef86.py — the publish gate runs the privacy and voice-quality
page scans itself: privacy fails closed, voice warns loudly (task f0154be3ef86).

Three layers, all light (no Node, no network, no build of the real site):

  * The judging of the scans' JSON results, through the real gate (run_gate, main) on a throwaway git
    repo, with a stub in place of the production build. Privacy: every leak refuses and names the page
    and the match; a scan that did not run, reported no cases or did not pass by name refuses too.
    Voice: one line per failing page, the verdict unchanged, the exempt routes read from the scan's own
    output and never typed in the gate.
  * The orchestration, through the real gate on a throwaway repo whose tropo-app/ is a tiny fixture
    app: the pinned commit's tree is exported, built, served, scanned and stopped; the scans see the
    pin, not a dirty working tree and not a later HEAD; a failed build or server refuses.
  * What no layer may skip: the scan has a caller by default, the command line cannot switch it off,
    and it is not run on a split that is already refused.

The commit-pinned production run of the real Next.js site (planted private reference, planted banned
word, the exempt changelog route) needs a build and is run by hand after the release capture window;
its receipts are with the task.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
GATE_PATH = ROOT / "vault" / "tools" / "tropo-publish-scope-gate.py"
REAL_MANIFEST = ROOT / ".tropo" / "app-ship.manifest.md"
VOICE_CASES_TS = ROOT / "tropo-app" / "tests" / "cases" / "PR2-voice-quality.ts"

_spec = importlib.util.spec_from_file_location("publish_gate_page_scans_under_test", str(GATE_PATH))
gate = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = gate
_spec.loader.exec_module(gate)

#: The exempt route the voice scan declares today, used only as a value in these fixtures. The gate must
#: not hold it: test_the_gate_never_retypes_the_scans_lists reads the scan's own file and checks.
EXEMPT = "/docs/releases/changelog"


def _git(*args, cwd):
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    assert r.returncode == 0, f"git {args} failed: {r.stderr}"
    return r.stdout.strip()


# ---- payload builders: the shape check-privacy.ts / check-voice-quality.ts print with --json ----------

#: A stand-in for the public routes the gate discovers and feeds the scans; every payload below reports it
#: as fetched, the way the real scans do (a case that reports fewer is refused: CoverageIsEveryRoute).
ROUTES = ["/", "/about", "/kb/a1b2c3d4"]


def privacy_ok(routes=None):
    return {"scan": "privacy", "base_url": "x", "cases": [
        {"id": "PR1-a", "name": "n", "passed": True, "detail": "ok", "findings": [],
         "routes": ROUTES if routes is None else routes}]}


def privacy_leak(route="/how-tropo-works", rule="macOS user path", snippet="…/Users/maz/git/…", variant="html"):  # portability:exempt — fixture: the deliberate leak sample this test feeds the privacy scan
    finding = {"route": route, "variant": variant, "rule": rule, "snippet": snippet}
    return {"scan": "privacy", "base_url": "x", "cases": [
        {"id": "PR1-a", "name": "n", "passed": False, "detail": "x", "findings": [finding], "routes": ROUTES}]}


def voice_ok(exempt=(EXEMPT,), routes=None):
    return {"scan": "voice", "base_url": "x", "exempt_routes": list(exempt),
            "cases": [{"id": "PR2-a", "name": "n", "passed": True, "detail": "ok", "findings": [],
                       "routes": ROUTES if routes is None else routes}]}


def voice_hits(*hits, exempt=(EXEMPT,)):
    findings = [{"route": r, "rule": term, "snippet": snip} for r, term, snip in hits]
    return {"scan": "voice", "base_url": "x", "exempt_routes": list(exempt),
            "cases": [{"id": "PR2-a", "name": "n", "passed": False, "detail": "x", "findings": findings,
                       "routes": ROUTES}]}


def stub(privacy=None, voice=None, privacy_problem=None, voice_problem=None, routes=None):
    """A scanner that returns the given results and records how it was called."""
    calls = []

    def scan(root, commit, prefix):
        calls.append((Path(root), commit, prefix))
        return gate.SitePayloads(privacy=privacy, voice=voice, privacy_problem=privacy_problem,
                                 voice_problem=voice_problem, checked="page scans: stub",
                                 routes=ROUTES if routes is None else routes)
    scan.calls = calls
    return scan


class Repo:
    """A throwaway repo with the real app-ship declaration and a tiny tropo-app/."""

    def __init__(self, files=None):
        self.dir = Path(tempfile.mkdtemp(prefix="page-scan-gate-"))
        _git("init", cwd=self.dir)
        _git("config", "user.email", "talos@argo.test", cwd=self.dir)
        _git("config", "user.name", "Talos T102", cwd=self.dir)
        _git("config", "commit.gpgsign", "false", cwd=self.dir)
        (self.dir / ".tropo").mkdir()
        shutil.copyfile(REAL_MANIFEST, self.dir / ".tropo" / "app-ship.manifest.md")
        self.write("tropo-app/app/page.tsx", "export default function P(){return null}\n")
        for rel, text in (files or {}).items():
            self.write(rel, text)
        self.first = self.commit("first")

    def write(self, rel, text):
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, msg):
        _git("add", "-A", cwd=self.dir)
        _git("commit", "-m", msg, "--allow-empty", cwd=self.dir)
        return _git("rev-parse", "HEAD", cwd=self.dir)

    def run(self, commit, scanner):
        return gate.run_gate(self.dir, commit, scanner)

    def cli(self, commit, scanner):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = gate.main(["--root", str(self.dir), "--source-commit", commit], scanner)
        return code, buf.getvalue()

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Base(unittest.TestCase):
    def repo(self, files=None):
        r = Repo(files)
        self.addCleanup(r.cleanup)
        return r


class PrivacyFailsClosed(Base):
    def test_a_planted_private_reference_refuses_and_names_the_page(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_leak("/how-tropo-works", "macOS user path", "…/Users/maz/git/…"),  # portability:exempt — fixture: a planted leak sample
                                  voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertFalse(res.banner)
        line = next((v for v in res.violations if "PRIVATE CONTENT ON PUBLIC PAGE" in v), "")
        self.assertIn("/how-tropo-works", line, res.violations)
        self.assertIn("macOS user path", line)
        self.assertIn("/Users/maz/git/", line)  # portability:exempt — fixture: asserts the planted sample is named in the refusal

    def test_removing_the_plant_passes(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=voice_ok()))
        self.assertEqual(res.violations, [])
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN)
        self.assertTrue(res.banner)

    def test_the_command_line_refuses_and_prints_the_page_and_the_match(self):
        r = self.repo()
        code, out = r.cli(r.first, stub(privacy=privacy_leak("/kb/012ca1fe", "source commit sha", "…aaaaaaaa…"),
                                        voice=voice_ok()))
        self.assertEqual(code, gate.EXIT_VIOLATION)
        self.assertIn("DO NOT PUBLISH", out)
        self.assertIn("/kb/012ca1fe", out)
        self.assertIn("…aaaaaaaa…", out)
        self.assertNotIn("no violation found", out)

    def test_every_leak_is_named_once_per_page_variant_and_rule(self):
        leak = privacy_leak("/a", "home dir path", "s1")
        again = privacy_leak("/a", "home dir path", "s1")["cases"][0]
        other = privacy_leak("/b", "home dir path", "s2", variant="rsc")["cases"][0]
        leak["cases"].extend([again, other])
        r = self.repo()
        res = r.run(r.first, stub(privacy=leak, voice=voice_ok()))
        named = [v for v in res.violations if "PRIVATE CONTENT" in v]
        self.assertEqual(len(named), 2, named)

    def test_a_scan_that_did_not_run_refuses(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=None, privacy_problem="the production build failed (exit 1): boom",
                                  voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "boom" in v for v in res.violations), res.violations)

    def test_a_preflight_error_from_the_scan_refuses(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy={"scan": "privacy", "error": "pre-flight failed — no server"}, voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "no server" in v for v in res.violations), res.violations)

    def test_a_scan_that_ran_no_cases_refuses(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy={"scan": "privacy", "cases": []}, voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v for v in res.violations), res.violations)

    def test_a_case_that_failed_without_naming_a_page_refuses_by_case(self):
        r = self.repo()
        payload = privacy_ok()
        payload["cases"][0].update(passed=False, detail="something odd", findings=[])
        res = r.run(r.first, stub(privacy=payload, voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY CASE PR1-a FAILED without naming a page" in v for v in res.violations), res.violations)

    def test_a_case_with_no_passed_key_is_not_a_pass(self):
        r = self.repo()
        payload = privacy_ok()
        del payload["cases"][0]["passed"]
        res = r.run(r.first, stub(privacy=payload, voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)

    def test_a_page_the_scan_could_not_read_refuses(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_leak("/market-map", "unreachable", "fetch failed: refused"),
                                  voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PAGE NOT SCANNED FOR PRIVACY /market-map" in v for v in res.violations), res.violations)

    def test_a_scanner_that_raises_is_a_scan_that_did_not_run(self):
        def boom(root, commit, prefix):
            raise RuntimeError("disk full")
        r = self.repo()
        res = r.run(r.first, boom)
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "disk full" in v for v in res.violations), res.violations)


class VoiceWarns(Base):
    def test_a_banned_word_on_a_page_warns_and_the_gate_stays_clean(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(),
                                  voice=voice_hits(("/market-map", "substrate", "…where your substrate lives…"))))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN)
        self.assertEqual(res.violations, [])
        self.assertTrue(res.banner)
        self.assertEqual(len(res.warnings), 1, res.warnings)
        self.assertIn("/market-map", res.warnings[0])
        self.assertIn('"substrate"', res.warnings[0])
        self.assertIn("where your substrate lives", res.warnings[0])

    def test_one_line_per_page_carries_every_match_on_it(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=voice_hits(
            ("/a", "substrate", "s1"), ("/a", "second-term", "s2"), ("/b", "substrate", "s3"))))
        self.assertEqual(len(res.warnings), 2, res.warnings)
        self.assertIn('"substrate"', res.warnings[0])
        self.assertIn('"second-term"', res.warnings[0])
        self.assertIn("/b", res.warnings[1])

    def test_many_pages_never_refuse(self):
        r = self.repo()
        hits = [(f"/page-{i}", "substrate", "s") for i in range(20)]
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=voice_hits(*hits)))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN)
        self.assertEqual(len(res.warnings), 20)

    def test_the_command_line_prints_the_warning_before_the_verdict_and_exits_clean(self):
        r = self.repo()
        code, out = r.cli(r.first, stub(privacy=privacy_ok(),
                                        voice=voice_hits(("/how-tropo-works", "substrate", "…the substrate…"))))
        self.assertEqual(code, gate.EXIT_CLEAN)
        self.assertIn("WARNING", out)
        self.assertIn("/how-tropo-works", out)
        self.assertIn("did not block this result", out)
        self.assertLess(out.index("WARNING"), out.index("no violation found"))
        self.assertIn("RATIFIED", out)

    def test_a_voice_scan_that_did_not_run_warns_and_does_not_refuse(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=None, voice_problem="the voice scan printed no JSON result"))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN)
        self.assertTrue(any("VOICE SCAN DID NOT RUN" in w for w in res.warnings), res.warnings)

    def test_a_voice_result_without_its_exemption_list_warns_and_exempts_nothing(self):
        r = self.repo()
        payload = voice_hits((EXEMPT, "substrate", "s"))
        del payload["exempt_routes"]
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=payload))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN)
        self.assertTrue(any("LACKS ITS EXEMPTION LIST" in w for w in res.warnings), res.warnings)
        self.assertTrue(any(EXEMPT in w and "VOICE WARNING" in w for w in res.warnings), res.warnings)

    def test_a_refusal_still_shows_the_voice_warning(self):
        r = self.repo()
        code, out = r.cli(r.first, stub(privacy=privacy_leak("/x", "home dir path", "s"),
                                        voice=voice_hits(("/y", "substrate", "s"))))
        self.assertEqual(code, gate.EXIT_VIOLATION)
        self.assertIn("VOICE WARNING /y", out)
        self.assertIn("PRIVATE CONTENT ON PUBLIC PAGE /x", out)


class ExemptionsHaveOneHome(Base):
    def test_a_finding_on_the_declared_exempt_route_prints_nothing(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=voice_hits((EXEMPT, "substrate", "s"))))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN)
        self.assertEqual(res.warnings, [])

    def test_the_report_names_the_exemption_it_read_from_the_scan(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=voice_ok(exempt=[EXEMPT])))
        self.assertIn(f"banned-term check skipped on {EXEMPT}", res.site_checked)

    def test_the_gate_honours_whatever_list_the_scan_exports(self):
        # A different exported list changes what is exempt: the gate holds no list of its own.
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=voice_hits(
            ("/only-exempt-today-in-this-fixture", "substrate", "s"), (EXEMPT, "substrate", "s"),
            exempt=["/only-exempt-today-in-this-fixture"])))
        self.assertEqual(len(res.warnings), 1, res.warnings)
        self.assertIn(EXEMPT, res.warnings[0])

    def test_the_gate_never_retypes_the_scans_lists(self):
        text = VOICE_CASES_TS.read_text(encoding="utf-8")
        exempt_block = text.split("BANNED_TERM_EXEMPT_ROUTES", 1)[1].split("];", 1)[0]
        terms_block = text.split("const BANNED_TERMS", 1)[1].split("];", 1)[0]
        routes = re.findall(r'route:\s*"([^"]+)"', exempt_block)
        terms = re.findall(r'term:\s*"([^"]+)"', terms_block)
        self.assertTrue(routes and terms, "the scan's own lists were not found: this check would prove nothing")
        source = GATE_PATH.read_text(encoding="utf-8")
        for value in routes + terms:
            self.assertNotIn(value, source, f"the gate retypes {value!r}, which the scan owns")


class ReachedByDefault(Base):
    def test_the_scan_runs_on_the_pinned_commit_not_head(self):
        r = self.repo()
        pinned = r.first
        r.write("tropo-app/app/later.tsx", "export const later = 1\n")
        head = r.commit("later")
        self.assertNotEqual(pinned, head)
        scanner = stub(privacy=privacy_ok(), voice=voice_ok())
        r.run(pinned, scanner)
        self.assertEqual(len(scanner.calls), 1)
        _, commit, prefix = scanner.calls[0]
        self.assertEqual(commit, pinned)
        self.assertEqual(prefix, "tropo-app")

    def test_the_scan_is_not_run_on_a_split_that_is_already_refused(self):
        r = self.repo({"tropo-app/playbook-runs/x.md": "a deny-hole\n"})
        scanner = stub(privacy=privacy_leak(), voice=voice_ok())
        res = r.run(r.first, scanner)
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertEqual(scanner.calls, [])
        self.assertFalse(any("PRIVATE CONTENT" in v for v in res.violations))
        self.assertIn("not run", res.site_checked)

    def test_with_no_scanner_passed_the_gate_calls_the_real_one(self):
        r = self.repo()
        seen = []
        real = gate.scan_production_site

        def recording(root, commit, prefix):
            seen.append(commit)
            return gate.SitePayloads(privacy=privacy_ok(), voice=voice_ok(), checked="page scans: recorded",
                                     routes=ROUTES)
        gate.scan_production_site = recording
        self.addCleanup(setattr, gate, "scan_production_site", real)
        res = gate.run_gate(r.dir, r.first)
        self.assertEqual(seen, [r.first])
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN)

    def test_the_command_line_has_no_way_to_skip_or_swap_the_scans(self):
        args = gate.parse_args(["--source-commit", "abc", "--root", "/x"])
        self.assertEqual(set(vars(args)), {"source_commit", "root"})


class CoverageIsEveryRoute(Base):
    """The privacy scan covers every public route or the publish is refused (ruled by the publish-boundary
    owner: it once covered a hand-listed sample, and a leak on an unlisted page would have passed)."""

    def test_a_report_that_covers_every_discovered_route_passes(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=voice_ok()))
        self.assertEqual(res.violations, [])
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN)

    def test_routes_beyond_the_discovered_list_are_fine(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(routes=ROUTES + ["/llms.txt"]), voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN, res.violations)

    def test_a_case_missing_a_discovered_route_refuses_naming_it(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(routes=["/"]), voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        line = next((v for v in res.violations if "PRIVACY SCAN SKIPPED" in v), "")
        self.assertIn("2 OF 3", line, res.violations)
        self.assertIn("/about", line)
        self.assertIn("/kb/a1b2c3d4", line)

    def test_every_case_is_checked_not_only_the_first(self):
        payload = privacy_ok()
        payload["cases"].append(dict(payload["cases"][0], id="PR1-b", routes=["/"]))
        r = self.repo()
        res = r.run(r.first, stub(privacy=payload, voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("case PR1-b" in v and "SKIPPED" in v for v in res.violations), res.violations)
        self.assertFalse(any("case PR1-a" in v for v in res.violations), res.violations)

    def test_a_case_that_reports_no_routes_covered_none(self):
        payload = privacy_ok()
        del payload["cases"][0]["routes"]
        r = self.repo()
        res = r.run(r.first, stub(privacy=payload, voice=voice_ok()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("SKIPPED 3 OF 3" in v for v in res.violations), res.violations)

    def test_no_routes_discovered_refuses(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=voice_ok(), routes=[]))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("NO PUBLIC ROUTES WERE DISCOVERED" in v for v in res.violations), res.violations)

    def test_the_command_line_names_the_skipped_route(self):
        r = self.repo()
        code, out = r.cli(r.first, stub(privacy=privacy_ok(routes=["/"]), voice=voice_ok()))
        self.assertEqual(code, gate.EXIT_VIOLATION)
        self.assertIn("PRIVACY SCAN SKIPPED", out)
        self.assertIn("/about", out)

    def test_a_voice_gap_warns_and_does_not_refuse(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=privacy_ok(), voice=voice_ok(routes=["/"])))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN, res.violations)
        self.assertTrue(any("VOICE SCAN DID NOT COVER 2 OF 3" in w for w in res.warnings), res.warnings)

    def test_a_scan_that_did_not_run_is_refused_once_not_twice(self):
        r = self.repo()
        res = r.run(r.first, stub(privacy=None, privacy_problem="the build failed", voice=voice_ok()))
        self.assertEqual(len(res.violations), 1, res.violations)
        self.assertIn("PRIVACY SCAN DID NOT RUN", res.violations[0])

    def test_the_scans_read_the_file_the_gate_names(self):
        # One name, two readers: the gate writes the routes file and names it in this variable; the scans read it.
        lib = (ROOT / "tropo-app" / "tests" / "lib" / "publish-routes.ts").read_text(encoding="utf-8")
        self.assertIn(f"process.env.{gate.ROUTES_FILE_ENV}", lib)
        for case in ("PR1-privacy.ts", "PR2-voice-quality.ts"):
            text = (ROOT / "tropo-app" / "tests" / "cases" / case).read_text(encoding="utf-8")
            self.assertIn("fedRoutes()", text, f"{case} does not read the routes the gate feeds it")


# ---- the orchestration, against a tiny fixture app --------------------------------------------------

SERVE_PY = '''
import http.server, pathlib, sys
PORT = int(sys.argv[1])
PAGES = {"/": "page.html", "/deep": "deep.html"}
class H(http.server.BaseHTTPRequestHandler):
    def reply(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/health":
            return self.reply(200, "application/json", b'{"ok": true}')
        name = PAGES.get(path) or ("kb.html" if path.startswith(("/kb/", "/agentic-builders/")) else None)
        if name and pathlib.Path(name).exists():
            return self.reply(200, "text/html; charset=utf-8", pathlib.Path(name).read_bytes())
        self.reply(404, "text/html; charset=utf-8", b"<p>not found</p>")
    def log_message(self, *a):
        pass
http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
'''

PRIVACY_PY = '''
import json, os, pathlib, urllib.error, urllib.request
base = os.environ["BASE_URL"]
if not pathlib.Path("built.txt").exists():
    print(json.dumps({"scan": "privacy", "base_url": base, "error": "pre-flight failed: the build did not run"}))
    raise SystemExit(1)
# The scan's own fixed list, plus whatever the gate feeds it: the shape of PR1-privacy.ts.
fed_file = os.environ.get("PUBLISH_ROUTES_FILE")
routes = sorted({"/"} | set(json.load(open(fed_file)) if fed_file else []))
def body(route):
    try:
        return urllib.request.urlopen(base + route).read().decode()
    except urllib.error.HTTPError as exc:
        return exc.read().decode()
findings = [{"route": r, "variant": "html", "rule": "macOS user path", "snippet": "…PRIVATE-MARK…"}
            for r in routes if "PRIVATE-MARK" in body(r)]
print(json.dumps({"scan": "privacy", "base_url": base, "cases": [
    {"id": "PR1-a", "name": "fixture", "passed": not findings, "detail": "", "findings": findings, "routes": routes}]}))
raise SystemExit(1 if findings else 0)
'''

#: The same scan when it ignores what the gate feeds it: it falls back to its fixed list.
PRIVACY_FIXED_PY = PRIVACY_PY.replace('os.environ.get("PUBLISH_ROUTES_FILE")', "None")

VOICE_PY = '''
import json, os, urllib.error, urllib.request
base = os.environ["BASE_URL"]
fed_file = os.environ.get("PUBLISH_ROUTES_FILE")
routes = sorted({"/"} | set(json.load(open(fed_file)) if fed_file else []))
def body(route):
    try:
        return urllib.request.urlopen(base + route).read().decode()
    except urllib.error.HTTPError as exc:
        return exc.read().decode()
findings = [{"route": r, "rule": "banned", "snippet": "…BANNED-WORD…"} for r in routes if "BANNED-WORD" in body(r)]
print(json.dumps({"scan": "voice", "base_url": base, "exempt_routes": ["/exempt"], "cases": [
    {"id": "PR2-a", "name": "fixture", "passed": not findings, "detail": "", "findings": findings, "routes": routes}]}))
raise SystemExit(1 if findings else 0)
'''

#: The knowledge-base manifest the fixture app renders /kb/<uid> and /agentic-builders/<slug> from: two pages
#: no page links to, so only the tree can name them.
KB_MANIFEST = json.dumps([{"uid": "aaaa1111", "subtype": "article", "slug": "a-kb-article"},
                          {"uid": "bbbb2222", "subtype": "document"}])
KB_MANIFEST_PATH = "tropo-app/app/(web)/kb-content/manifest.json"
KB_ROUTES = ["/kb/aaaa1111", "/kb/bbbb2222", "/agentic-builders/a-kb-article"]

APP = {
    "tropo-app/serve.py": SERVE_PY,
    "tropo-app/scan_privacy.py": PRIVACY_PY,
    "tropo-app/scan_privacy_fixed.py": PRIVACY_FIXED_PY,
    "tropo-app/scan_voice.py": VOICE_PY,
    "tropo-app/page.html": '<p>a clean page</p><a href="/deep">deeper</a>\n',
    "tropo-app/deep.html": "<p>a deep page</p>\n",
    "tropo-app/kb.html": "<p>a knowledge-base page</p>\n",
    KB_MANIFEST_PATH: KB_MANIFEST,
}
PY = sys.executable


def fixture_commands(**over):
    cmds = gate.SiteCommands(
        prepare=[("install", (PY, "-c", "pass")),
                 ("build", (PY, "-c", "open('built.txt', 'w').write('built')"))],
        serve=(PY, "serve.py", "{port}"),
        privacy=(PY, "scan_privacy.py"),
        voice=(PY, "scan_voice.py"),
        prepare_timeout=60, scan_timeout=60, health_timeout=15,
    )
    for k, v in over.items():
        setattr(cmds, k, v)
    return cmds


def production(cmds):
    return lambda root, commit, prefix: gate.scan_production_site(root, commit, prefix, cmds)


class ProductionOrchestration(Base):
    def test_a_planted_private_reference_in_the_pinned_build_refuses_and_removing_it_passes(self):
        r = self.repo(APP)
        clean = r.first
        r.write("tropo-app/page.html", "<p>PRIVATE-MARK</p>\n")
        planted = r.commit("plant")
        res = r.run(planted, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION, res.violations)
        self.assertTrue(any("PRIVATE CONTENT ON PUBLIC PAGE /" in v and "PRIVATE-MARK" in v for v in res.violations),
                        res.violations)
        r.write("tropo-app/page.html", "<p>a clean page</p>\n")
        removed = r.commit("remove the plant")
        res = r.run(removed, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN, res.violations)
        self.assertIn("production build of tropo-app/", res.site_checked)
        self.assertIn(removed[:12], res.site_checked)
        # And the pin, not HEAD: pinning the clean commit after the plant still passes.
        r.write("tropo-app/page.html", "<p>PRIVATE-MARK</p>\n")
        r.commit("plant again")
        self.assertEqual(r.run(removed, production(fixture_commands())).exit_code, gate.EXIT_CLEAN)

    def test_the_build_is_of_the_commit_not_of_a_dirty_working_tree(self):
        r = self.repo(APP)
        r.write("tropo-app/page.html", "<p>PRIVATE-MARK, uncommitted</p>\n")
        res = r.run(r.first, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN, res.violations)

    def test_a_planted_banned_word_warns_and_the_gate_exits_clean(self):
        r = self.repo(APP)
        r.write("tropo-app/page.html", "<p>BANNED-WORD</p>\n")
        planted = r.commit("plant a word")
        res = r.run(planted, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN, res.violations)
        self.assertEqual(len(res.warnings), 1, res.warnings)
        self.assertIn("VOICE WARNING /", res.warnings[0])
        self.assertIn("BANNED-WORD", res.warnings[0])
        self.assertIn("banned-term check skipped on /exempt", res.site_checked)

    def test_a_planted_private_reference_on_a_page_outside_the_fixed_list_is_refused_naming_it(self):
        r = self.repo(APP)
        r.write("tropo-app/deep.html", "<p>PRIVATE-MARK</p>\n")
        planted = r.commit("plant on a page the scan's own list does not name")
        res = r.run(planted, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION, res.violations)
        self.assertTrue(any("PRIVATE CONTENT ON PUBLIC PAGE /deep [html]" in v for v in res.violations), res.violations)
        self.assertFalse(any("PUBLIC PAGE / [" in v for v in res.violations), "the clean root must not be named")

    def test_a_planted_private_reference_on_a_kb_page_and_an_article_is_refused_naming_them(self):
        r = self.repo(APP)
        r.write("tropo-app/kb.html", "<p>PRIVATE-MARK</p>\n")
        planted = r.commit("plant on the knowledge-base pages")
        res = r.run(planted, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION, res.violations)
        for route in KB_ROUTES:
            self.assertTrue(any(f"PRIVATE CONTENT ON PUBLIC PAGE {route} [html]" in v for v in res.violations),
                            (route, res.violations))

    def test_a_scan_that_falls_back_to_its_fixed_list_is_refused_by_name(self):
        r = self.repo(APP)
        r.write("tropo-app/deep.html", "<p>PRIVATE-MARK</p>\n")
        planted = r.commit("plant on a deep page")
        res = r.run(planted, production(fixture_commands(privacy=(PY, "scan_privacy_fixed.py"))))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION, res.violations)
        self.assertTrue(any("PRIVACY SCAN SKIPPED" in v and "/deep" in v for v in res.violations), res.violations)
        self.assertFalse(any("PRIVATE CONTENT" in v for v in res.violations), "the fixed-list scan never saw the plant")

    def test_discovery_reads_the_tree_and_the_crawl(self):
        seen = []

        def recording(base, app):
            routes, problem = gate.discover_public_routes(base, app)
            seen.extend(routes)
            return routes, problem
        r = self.repo(APP)
        res = r.run(r.first, production(fixture_commands(discover=recording)))
        # "/deep" is only linked from "/" (the crawl); the three kb routes are linked from nowhere (the tree).
        self.assertEqual(sorted(seen), sorted(["/", "/deep"] + KB_ROUTES))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN, res.violations)
        self.assertIn("5 public routes discovered and fed to both scans", res.site_checked)

    def test_a_site_whose_root_is_not_a_page_discovers_nothing_and_refuses(self):
        r = self.repo({k: v for k, v in APP.items() if k != "tropo-app/page.html"})
        res = r.run(r.first, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "root did not answer with a page" in v
                            for v in res.violations), res.violations)

    def test_discovery_that_finds_nothing_refuses(self):
        r = self.repo(APP)
        res = r.run(r.first, production(fixture_commands(discover=lambda base, app: ([], None))))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "route discovery found no public route" in v
                            for v in res.violations), res.violations)

    def test_a_crawl_that_hits_its_cap_refuses(self):
        # A discovery that stopped at a cap cannot say it saw every route; better refused than sampled.
        r = self.repo(APP)
        with mock.patch.object(gate, "CRAWL_CAP", 3):
            res = r.run(r.first, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "more than 3 routes" in v for v in res.violations),
                        res.violations)

    def test_an_unreadable_knowledge_base_manifest_refuses(self):
        r = self.repo({**APP, KB_MANIFEST_PATH: "{not json"})
        res = r.run(r.first, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "knowledge-base manifest" in v and "could not be read" in v
                            for v in res.violations), res.violations)

    def test_a_failed_production_build_refuses(self):
        r = self.repo(APP)
        cmds = fixture_commands(prepare=[("build", (PY, "-c", "import sys; print('compile error'); sys.exit(3)"))])
        res = r.run(r.first, production(cmds))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "build failed (exit 3)" in v and "compile error" in v
                            for v in res.violations), res.violations)

    def test_a_server_that_never_comes_up_refuses(self):
        r = self.repo(APP)
        cmds = fixture_commands(serve=(PY, "-c", "import sys; sys.exit(1)"), health_timeout=10)
        res = r.run(r.first, production(cmds))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "server exited" in v for v in res.violations), res.violations)

    def test_scan_output_that_is_not_json_refuses(self):
        r = self.repo(APP)
        cmds = fixture_commands(privacy=(PY, "-c", "print('Segmentation fault')"))
        res = r.run(r.first, production(cmds))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "printed no JSON" in v for v in res.violations), res.violations)

    def test_the_install_is_told_not_to_download_a_browser(self):
        # The app depends on puppeteer, whose install downloads a Chrome that neither scan needs; a
        # half-downloaded cache once failed the whole install. The build step records what it saw and a
        # scan reports it as a finding, so the refusal line carries the value.
        r = self.repo(APP)
        record = "import os; open('built.txt', 'w').write(os.environ.get('PUPPETEER_SKIP_DOWNLOAD', 'unset'))"
        report = ("import json; print(json.dumps({'scan': 'privacy', 'cases': [{'id': 'x', 'passed': False, "
                  "'findings': [{'route': '/', 'variant': 'html', 'rule': 'env', 'snippet': open('built.txt').read()}]}]}))")
        cmds = fixture_commands(prepare=[("build", (PY, "-c", record))], privacy=(PY, "-c", report))
        with mock.patch.dict(os.environ):
            os.environ.pop("PUPPETEER_SKIP_DOWNLOAD", None)  # a caller that already set it must not hide a dropped default
            res = r.run(r.first, production(cmds))
        self.assertTrue(any("env …1…" in v for v in res.violations), res.violations)

    def test_an_export_that_is_not_the_pins_tree_refuses_by_that_cause(self):
        # export-ignore makes `git archive` leave a tracked file out: the site built would not be the pin's.
        r = self.repo({**APP, "tropo-app/.gitattributes": "page.html export-ignore\n"})
        res = r.run(r.first, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_VIOLATION)
        self.assertTrue(any("PRIVACY SCAN DID NOT RUN" in v and "is not tropo-app/ at pinned commit" in v
                            and "1 file(s) missing" in v for v in res.violations), res.violations)

    def test_the_server_is_stopped_and_the_scratch_folder_removed(self):
        r = self.repo(APP)
        made = []
        real = tempfile.mkdtemp

        def recording(*a, **kw):
            path = real(*a, **kw)
            made.append(Path(path))
            return path
        gate.tempfile.mkdtemp = recording
        self.addCleanup(setattr, gate.tempfile, "mkdtemp", real)
        res = r.run(r.first, production(fixture_commands()))
        self.assertEqual(res.exit_code, gate.EXIT_CLEAN, res.violations)
        self.assertEqual(len(made), 1)
        self.assertFalse(made[0].exists(), "the scratch folder was left behind")
        port = int(re.search(r"127\.0\.0\.1:(\d+)", res.site_checked).group(1))
        with socket.socket() as s:
            s.settimeout(2)
            self.assertNotEqual(s.connect_ex(("127.0.0.1", port)), 0, "the server is still listening")


class ParseScanOutput(unittest.TestCase):
    def test_the_json_object_after_noise_is_read(self):
        payload, why = gate.parse_scan_output('warming up\n{"scan": "privacy", "cases": []}\n', "privacy")
        self.assertIsNone(why)
        self.assertEqual(payload["scan"], "privacy")

    def test_a_result_for_the_other_scan_is_refused(self):
        payload, why = gate.parse_scan_output('{"scan": "voice", "cases": []}', "privacy")
        self.assertIsNone(payload)
        self.assertIn("voice", why)

    def test_text_that_is_not_json_is_refused(self):
        payload, why = gate.parse_scan_output("Error: server not healthy", "privacy")
        self.assertIsNone(payload)
        self.assertIn("no JSON result", why)


if __name__ == "__main__":
    unittest.main()
