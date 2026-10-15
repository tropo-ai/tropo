#!/usr/bin/env python3
"""mutate_publish_gate_page_scans_f0154be3ef86.py — controls for the publish gate's page scans (task
f0154be3ef86): each removes the mechanism a test names and shows the test goes red BY ASSERTION.

A control stages the COMMITTED tip in a throwaway detached worktree (git worktree add --detach), applies
ONE anchor-exact mutation to tropo-publish-scope-gate.py there (an anchor that does not match exactly
once is an error: a mutation that did not take proves nothing), runs one named test with python3 -B -m
unittest inside that root's vault/tools, and restores the file with git before the next control.
Uncommitted edits are not tested; commit first.

  exit 0  MISSED  the test passed with its mechanism removed
  exit 1  CAUGHT  the test failed by assertion (failures, no errors)
  exit 2  ERROR   usage, an anchor that did not match once, a baseline that is not green, or an
                  error in the test run (a test that dies by exception has not judged anything)

--all runs every control, each test green unmutated first, and exits 0 only when every one is caught.

Method and pair. Every control that removes a refusal has a sibling that must stay true: privacy is
skipped (caught by the refusal test) while voice is promoted to a refusal (caught by the test that
demands the exit stay clean), so a gate that "fixes" one by breaking the other is seen. The exemption
list has two controls spelled differently on purpose: a literal retyped in the gate (caught by the text
test that reads the scan's own file) and the same list spelled so the text cannot see it (caught by the
behavioural test that hands the gate a different list).

Usage (from vault/tools):
  python3 -B tests/mutate_publish_gate_page_scans_f0154be3ef86.py --mutation <name> --test <dotted test id>
  python3 -B tests/mutate_publish_gate_page_scans_f0154be3ef86.py --all
  python3 -B tests/mutate_publish_gate_page_scans_f0154be3ef86.py --list
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE = "vault/tools/tropo-publish-scope-gate.py"
T = "tests.test_publish_gate_page_scans_f0154be3ef86"

PASSING_PRIVACY = '{"scan": "privacy", "cases": [{"id": "x", "passed": True}]}'

#: (name, test id, why, edits). An edit is (Studio-relative file, anchor, replacement).
MUTATIONS = [
    ("privacy-scan-skipped", f"{T}.PrivacyFailsClosed.test_a_planted_private_reference_refuses_and_names_the_page",
     "the gate no longer turns the privacy scan's findings into refusals",
     [(GATE, "    violations.extend(privacy_violations(payloads.privacy, payloads.privacy_problem))",
       "    violations.extend([])")]),
    ("scanner-never-called", f"{T}.PrivacyFailsClosed.test_a_planted_private_reference_refuses_and_names_the_page",
     "the gate never calls the scanner: the scans have no caller at publish (the defect this task cures)",
     [(GATE, "        payloads = scanner(root, resolved, manifest.prefix)",
       f"        payloads = SitePayloads(privacy={PASSING_PRIVACY}, voice=None)")]),
    ("unrun-privacy-scan-passes", f"{T}.PrivacyFailsClosed.test_a_scan_that_did_not_run_refuses",
     "a privacy scan that could not run (build, server or output failed) no longer refuses",
     [(GATE, "        return [f\"PRIVACY SCAN DID NOT RUN: {problem or 'no result'}. A publish with no privacy scan is refused.\"]",
       "        return []")]),
    ("no-cases-passes", f"{T}.PrivacyFailsClosed.test_a_scan_that_ran_no_cases_refuses",
     "a privacy scan that ran zero cases reads as a pass",
     [(GATE, "    if \"error\" in payload or not isinstance(cases, list) or not cases:\n        return [f\"PRIVACY SCAN DID NOT RUN: {payload.get('error') or 'it reported no cases'}. \"",
       "    if False:\n        return [f\"PRIVACY SCAN DID NOT RUN: {payload.get('error') or 'it reported no cases'}. \"")]),
    ("missing-passed-key-passes", f"{T}.PrivacyFailsClosed.test_a_case_with_no_passed_key_is_not_a_pass",
     "a case with no passed key counts as passed",
     [(GATE, "        if case.get(\"passed\") is True:", "        if case.get(\"passed\") is not False:")]),
    ("leak-line-drops-the-match", f"{T}.PrivacyFailsClosed.test_a_planted_private_reference_refuses_and_names_the_page",
     "the refusal names the page but not the match",
     [(GATE, "                out.append(f\"PRIVATE CONTENT ON PUBLIC PAGE {route} [{f.get('variant', '?')}]: {rule} …{snip}…\")",
       "                out.append(f\"PRIVATE CONTENT ON PUBLIC PAGE {route} [{f.get('variant', '?')}]: {rule}\")")]),
    ("dedupe-hides-a-second-page", f"{T}.PrivacyFailsClosed.test_every_leak_is_named_once_per_page_variant_and_rule",
     "the same rule on a second page is folded into the first: one page named, the other hidden",
     [(GATE, "            key = (f.get(\"route\"), f.get(\"variant\"), f.get(\"rule\"))", "            key = (f.get(\"rule\"),)")]),
    ("scanner-that-raises-passes", f"{T}.PrivacyFailsClosed.test_a_scanner_that_raises_is_a_scan_that_did_not_run",
     "a scanner that dies reads as a clean scan",
     [(GATE, "        payloads = SitePayloads(privacy_problem=f\"the page scanner failed: {exc}\",\n                                voice_problem=f\"the page scanner failed: {exc}\")",
       f"        payloads = SitePayloads(privacy={PASSING_PRIVACY}, voice=None)")]),
    ("voice-promoted-to-refusal", f"{T}.VoiceWarns.test_a_banned_word_on_a_page_warns_and_the_gate_stays_clean",
     "the voice warnings become refusals (the pair of the privacy controls)",
     [(GATE, "    result.warnings = warnings", "    result.warnings = warnings\n    violations = violations + warnings")]),
    ("voice-warning-dropped", f"{T}.VoiceWarns.test_a_banned_word_on_a_page_warns_and_the_gate_stays_clean",
     "the voice warnings are computed and never reach the result",
     [(GATE, "    result.warnings = warnings", "    result.warnings = []")]),
    ("voice-not-run-refuses", f"{T}.VoiceWarns.test_a_voice_scan_that_did_not_run_warns_and_does_not_refuse",
     "a voice scan that did not run refuses the publish, where no disclosure follows from an unchecked word",
     [(GATE, "    checked = payloads.checked or \"page scans: did not run\"",
       "    violations.extend(w for w in warnings if \"DID NOT RUN\" in w)\n    checked = payloads.checked or \"page scans: did not run\"")]),
    ("voice-line-per-match", f"{T}.VoiceWarns.test_one_line_per_page_carries_every_match_on_it",
     "one line per match, not one per failing page",
     [(GATE, "        warnings.append(f\"VOICE WARNING {route}: \" + \"; \".join(matches))",
       "        warnings.extend(f\"VOICE WARNING {route}: {m}\" for m in matches)")]),
    ("missing-exemption-list-silent", f"{T}.VoiceWarns.test_a_voice_result_without_its_exemption_list_warns_and_exempts_nothing",
     "a voice result with no exemption list is accepted without a word",
     [(GATE, "        warnings.append(\"VOICE SCAN RESULT LACKS ITS EXEMPTION LIST: no route is treated as exempt in this report\")",
       "        pass")]),
    # ---- every public route, not a sample (the publish-boundary owner's ruling on f0154be3ef86) ----
    ("routes-file-not-passed", f"{T}.ProductionOrchestration.test_a_planted_private_reference_on_a_page_outside_the_fixed_list_is_refused_naming_it",
     "the gate discovers the routes but does not hand the scans the file: they fall back to their fixed list",
     [(GATE, "        scan_env = {**env, \"BASE_URL\": base, \"PORT\": str(port), ROUTES_FILE_ENV: str(routes_file)}",
       "        scan_env = {**env, \"BASE_URL\": base, \"PORT\": str(port)}")]),
    ("coverage-check-dropped", f"{T}.ProductionOrchestration.test_a_scan_that_falls_back_to_its_fixed_list_is_refused_by_name",
     "a privacy scan that fell back to its fixed list is no longer refused for the routes it skipped",
     [(GATE, "    violations.extend(privacy_coverage(payloads.privacy, payloads.routes))", "    violations.extend([])")]),
    ("each-case-not-checked", f"{T}.CoverageIsEveryRoute.test_every_case_is_checked_not_only_the_first",
     "only the first privacy case's coverage is checked",
     [(GATE, "    for case in payload.get(\"cases\") or []:", "    for case in (payload.get(\"cases\") or [])[:1]:")]),
    ("missing-routes-key-covers-all", f"{T}.CoverageIsEveryRoute.test_a_case_that_reports_no_routes_covered_none",
     "a case that reports no routes is read as having covered every one",
     [(GATE, "        have = set(reported) if isinstance(reported, list) else set()",
       "        have = set(reported) if isinstance(reported, list) else set(routes)")]),
    ("no-routes-passes-coverage", f"{T}.CoverageIsEveryRoute.test_no_routes_discovered_refuses",
     "a payload with no discovered routes passes coverage because there is nothing to compare",
     [(GATE, "    if not routes:\n        return [\"NO PUBLIC ROUTES WERE DISCOVERED", "    if False:\n        return [\"NO PUBLIC ROUTES WERE DISCOVERED")]),
    ("zero-routes-not-refused", f"{T}.ProductionOrchestration.test_discovery_that_finds_nothing_refuses",
     "discovery that finds nothing no longer blocks the scans (asserted by cause, so the coverage check behind it cannot hide it)",
     [(GATE, "        if route_problem or not routes:", "        if route_problem:")]),
    ("root-not-a-page-passes", f"{T}.ProductionOrchestration.test_a_site_whose_root_is_not_a_page_discovers_nothing_and_refuses",
     "a site whose root does not answer with a page is crawled anyway",
     [(GATE, "    if status != 200 or \"text/html\" not in ctype:\n        return [], f\"the site's root did not answer",
       "    if False:\n        return [], f\"the site's root did not answer")]),
    ("discovery-skips-tree", f"{T}.ProductionOrchestration.test_discovery_reads_the_tree_and_the_crawl",
     "the knowledge-base manifest and files are no longer a source of routes",
     [(GATE, "    routes, problem = routes_from_tree(app)", "    routes, problem = set(), None")]),
    ("discovery-skips-crawl", f"{T}.ProductionOrchestration.test_discovery_reads_the_tree_and_the_crawl",
     "the served site's links are no longer followed",
     [(GATE, "            if found and found not in routes:", "            if False:")]),
    ("kb-manifest-unreadable-passes", f"{T}.ProductionOrchestration.test_an_unreadable_knowledge_base_manifest_refuses",
     "a knowledge-base manifest that cannot be read is skipped instead of refused",
     [(GATE, "            return set(), f\"the knowledge-base manifest {KB_MANIFEST_REL} could not be read ({exc})\"",
       "            return routes, None")]),
    ("crawl-cap-not-enforced", f"{T}.ProductionOrchestration.test_a_crawl_that_hits_its_cap_refuses",
     "a crawl that hit its cap carries on with the routes it had",
     [(GATE, "        if len(routes) > CRAWL_CAP:", "        if False:")]),
    ("routes-env-name-drift", f"{T}.CoverageIsEveryRoute.test_the_scans_read_the_file_the_gate_names",
     "the gate names the routes file in a variable the scans do not read",
     [(GATE, "ROUTES_FILE_ENV = \"PUBLISH_ROUTES_FILE\"", "ROUTES_FILE_ENV = \"PUBLISH_ROUTE_LIST\"")]),
    ("voice-coverage-refuses", f"{T}.CoverageIsEveryRoute.test_a_voice_gap_warns_and_does_not_refuse",
     "a voice scan that skipped routes refuses the publish (the pair of the privacy coverage controls)",
     [(GATE, "    warnings.extend(voice_coverage(payloads.voice, payloads.routes))",
       "    violations.extend(voice_coverage(payloads.voice, payloads.routes))")]),
    ("voice-coverage-dropped", f"{T}.CoverageIsEveryRoute.test_a_voice_gap_warns_and_does_not_refuse",
     "a voice scan that skipped routes says nothing",
     [(GATE, "    warnings.extend(voice_coverage(payloads.voice, payloads.routes))", "    warnings.extend([])")]),
    ("exempt-not-honoured", f"{T}.ExemptionsHaveOneHome.test_a_finding_on_the_declared_exempt_route_prints_nothing",
     "a finding on the scan's declared exempt route is reported",
     [(GATE, "            if route in exempt:\n                continue", "            if False:\n                continue")]),
    ("exemption-retyped-literal", f"{T}.ExemptionsHaveOneHome.test_the_gate_never_retypes_the_scans_lists",
     "the gate holds its own copy of the exempt route, spelled out",
     [(GATE, "    exempt = payload.get(\"exempt_routes\")", "    exempt = [\"/docs/releases/changelog\"]")]),
    ("exemption-retyped-behaviourally", f"{T}.ExemptionsHaveOneHome.test_the_gate_honours_whatever_list_the_scan_exports",
     "the gate holds its own copy of the exempt route, spelled so a text search cannot find it",
     [(GATE, "    exempt = payload.get(\"exempt_routes\")", "    exempt = [\"/docs/\" + \"releases/changelog\"]")]),
    ("scan-on-head", f"{T}.ReachedByDefault.test_the_scan_runs_on_the_pinned_commit_not_head",
     "the scanner is handed a floating HEAD, not the pinned commit",
     [(GATE, "        payloads = scanner(root, resolved, manifest.prefix)", "        payloads = scanner(root, \"HEAD\", manifest.prefix)")]),
    ("scan-runs-on-refused-split", f"{T}.ReachedByDefault.test_the_scan_is_not_run_on_a_split_that_is_already_refused",
     "a split that is already refused still gets a production build",
     [(GATE, "    if result.exit_code != EXIT_CLEAN:", "    if False:")]),
    ("default-scanner-skipped", f"{T}.ReachedByDefault.test_with_no_scanner_passed_the_gate_calls_the_real_one",
     "with no scanner passed, the gate uses a stub that reports clean instead of the production build",
     [(GATE, "    scanner = site_scan or scan_production_site",
       f"    scanner = site_scan or (lambda root, commit, prefix: SitePayloads(privacy={PASSING_PRIVACY}, voice=None))")]),
    ("build-from-head", f"{T}.ProductionOrchestration.test_a_planted_private_reference_in_the_pinned_build_refuses_and_removing_it_passes",
     "the build is of HEAD, not of the pinned commit",
     [(GATE, "[\"git\", \"archive\", \"--format=tar\", \"-o\", str(tar), f\"{commit}:{prefix}\"]",
       "[\"git\", \"archive\", \"--format=tar\", \"-o\", str(tar), f\"HEAD:{prefix}\"]")]),
    ("build-from-working-tree", f"{T}.ProductionOrchestration.test_the_build_is_of_the_commit_not_of_a_dirty_working_tree",
     "the build copies the working tree, uncommitted edits and all",
     [(GATE, "[\"tar\", \"-xf\", str(tar), \"-C\", str(app)]", "[\"cp\", \"-R\", str(root / prefix) + \"/.\", str(app)]")]),
    ("build-failure-ignored", f"{T}.ProductionOrchestration.test_a_failed_production_build_refuses",
     "a production build that exits non-zero no longer stops the run",
     [(GATE, "            if step.returncode != 0:", "            if False:")]),
    ("export-tree-check-dropped", f"{T}.ProductionOrchestration.test_an_export_that_is_not_the_pins_tree_refuses_by_that_cause",
     "the exported tree is no longer compared file for file with the pin",
     [(GATE, "        if have != want:", "        if False:")]),
    ("browser-download-not-skipped", f"{T}.ProductionOrchestration.test_the_install_is_told_not_to_download_a_browser",
     "the install is no longer told to skip puppeteer's browser download, which a half-downloaded cache made fail",
     [(GATE, "        env = {**os.environ, \"NEXT_TELEMETRY_DISABLED\": \"1\", **cmds.env}",
       "        env = {**os.environ, \"NEXT_TELEMETRY_DISABLED\": \"1\"}")]),
    ("scratch-left-behind", f"{T}.ProductionOrchestration.test_the_server_is_stopped_and_the_scratch_folder_removed",
     "the scratch folder is not removed after the run",
     [(GATE, "        shutil.rmtree(scratch, ignore_errors=True)", "        pass")]),
    ("scan-name-unchecked", f"{T}.ParseScanOutput.test_a_result_for_the_other_scan_is_refused",
     "a result printed for the other scan is accepted",
     [(GATE, "        if payload.get(\"scan\") != scan:", "        if False:")]),
]


def git(args, cwd) -> str:
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


class Stage:
    def __init__(self):
        self.top = Path(git(["rev-parse", "--show-toplevel"], HERE))
        self.commit = git(["rev-parse", "HEAD"], self.top)
        self.base = Path(tempfile.mkdtemp(prefix="mutate-page-scans-"))
        self.wt = self.base / "wt"
        self.started = time.time()
        git(["worktree", "add", "--detach", str(self.wt), self.commit], self.top)

    def apply(self, name, edits):
        for rel, anchor, replacement in edits:
            path = self.wt / rel
            text = path.read_text(encoding="utf-8")
            n = text.count(anchor)
            if n != 1:
                raise RuntimeError(f"{name}: the anchor matched {n} times in {rel}, not once; the mutation did not take")
            path.write_text(text.replace(anchor, replacement, 1), encoding="utf-8")
        changed = sorted(filter(None, git(["diff", "--name-only"], self.wt).splitlines()))
        want = sorted({rel for rel, _a, _r in edits})
        if changed != want:
            raise RuntimeError(f"{name}: the worktree changed {changed or 'nothing'}, want {want}")

    def restore(self):
        git(["checkout", "--", "."], self.wt)
        dirty = git(["status", "--porcelain", "--untracked-files=no"], self.wt)
        if dirty:
            raise RuntimeError(f"the worktree did not restore cleanly:\n{dirty}")

    def run(self, test_id):
        r = subprocess.run([sys.executable, "-B", "-m", "unittest", test_id], cwd=str(self.wt / "vault" / "tools"),
                           capture_output=True, text=True, timeout=900)
        out = r.stdout + r.stderr
        ran = re.search(r"^Ran (\d+) tests?", out, re.M)
        if not ran or int(ran.group(1)) == 0:
            return "ERROR", f"no test ran for {test_id}: {out.strip()[-400:]}"
        if re.search(r"^OK\b", out, re.M):
            return "PASS", f"{ran.group(1)} test(s) OK"
        summary = re.search(r"^FAILED \(([^)]*)\)", out, re.M)
        if summary and "errors=" not in summary.group(1):
            first = re.search(r"^(?:AssertionError|FAIL): .*$", out, re.M)
            return "CAUGHT", f"{summary.group(1)}; {first.group(0)[:200] if first else ''}"
        return "ERROR", f"{summary.group(1) if summary else 'no summary'}: {out.strip()[-400:]}"

    def cleanup(self):
        try:
            git(["worktree", "remove", "--force", str(self.wt)], self.top)
        finally:
            shutil.rmtree(self.base, ignore_errors=True)
            # A control that removes the scratch cleanup leaves scratch folders this run's gate made.
            for stray in Path(tempfile.gettempdir()).glob("publish-site-*"):
                try:
                    if stray.stat().st_mtime >= self.started:
                        shutil.rmtree(stray, ignore_errors=True)
                except OSError:
                    pass


def control(stage, mutation, baseline):
    name, test_id, _why, edits = mutation
    if baseline:
        verdict, detail = stage.run(test_id)
        if verdict != "PASS":
            return "ERROR", f"baseline not green ({verdict}): {detail}"
    try:
        stage.apply(name, edits)
        verdict, detail = stage.run(test_id)
        return ("MISSED" if verdict == "PASS" else verdict), detail
    finally:
        stage.restore()


CODE = {"MISSED": 0, "CAUGHT": 1, "ERROR": 2}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mutation")
    ap.add_argument("--test")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if args.list:
        for name, test_id, why, _e in MUTATIONS:
            print(f"{name}  ({test_id})  {why}")
        return 0
    if not args.all and not (args.mutation and args.test):
        print("usage: --mutation <name> --test <id> | --all | --list", file=sys.stderr)
        return 2
    chosen = MUTATIONS if args.all else [m for m in MUTATIONS if m[0] == args.mutation]
    if not args.all and (len(chosen) != 1 or chosen[0][1] != args.test):
        print(f"unknown mutation {args.mutation} for {args.test}; --list shows the pairs", file=sys.stderr)
        return 2
    stage = Stage()
    print(f"[mutate-page-scans] commit {stage.commit[:12]} staged at {stage.wt}")
    try:
        verdicts = []
        for mutation in chosen:
            try:
                verdict, detail = control(stage, mutation, args.all)
            except Exception as exc:  # an anchor that did not take, a restore that failed
                verdict, detail = "ERROR", str(exc)
            print(f"[mutate-page-scans] {verdict:<6} {mutation[0]} -> {mutation[1].rsplit('.', 1)[-1]}: "
                  f"{detail.splitlines()[0][:200] if detail else ''}")
            if not args.all:
                return CODE[verdict]
            verdicts.append(verdict)
        if "ERROR" in verdicts:
            print(f"[mutate-page-scans] {len(verdicts)} controls: a control errored")
            return 2
        if "MISSED" in verdicts:
            print(f"[mutate-page-scans] {len(verdicts)} controls: a control was MISSED")
            return 1
        print(f"[mutate-page-scans] {len(verdicts)} controls: every control caught")
        return 0
    finally:
        stage.cleanup()


if __name__ == "__main__":
    sys.exit(main())
