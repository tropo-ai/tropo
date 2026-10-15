#!/usr/bin/env python3
"""Suite evidence in the release folder — acceptance suite for locked dev-spec f015188cef9c.

One class per criterion (S1..S10) under the names the criteria's verify commands give,
plus ObserverControls: Metis G146's tiny-fixture control set for the observer this
spec promotes, kept as the lib's own tests so the promoted code stays proven.

Nothing here runs the real suite population. Fixtures are tiny suites, throwaway
folders and throwaway clones with GIT_* scrubbed and cwd pinned.

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_suite_evidence_folder.py -v
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
STUDIO = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import accepted_failures as af  # noqa: E402
from lib import suite_capture as sc  # noqa: E402

RUNNER = TOOLS / "tropo-run-suites.py"

#: What the module found in the environment, put back after it (f0153feaae2c).
_INHERITED_MARKER: list = []


def setUpModule():
    """f0153feaae2c: a release capture runs every suite with its own
    TROPO_SUITE_CAPTURE_ACTIVE set. Inherited here, it made every in-process capture()
    write SKIPPED instead of measuring its subject: 15 identities red in the v1.101
    final capture. The production guard is right; this suite never meant to inherit it.
    S9's recursion proof needs no inherited marker either: its outer capture sets its
    own, and the test asserts the nested build saw exactly that id."""
    _INHERITED_MARKER.append(os.environ.pop(sc.NESTED_ENV, None))


def tearDownModule():
    inherited = _INHERITED_MARKER.pop() if _INHERITED_MARKER else None
    if inherited is not None:
        os.environ[sc.NESTED_ENV] = inherited


class _Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="t-suite-evidence-")
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)


# ---------------------------------------------------------------------------
# The observer's own controls (Metis G146, suite-capture/controls.py)
# ---------------------------------------------------------------------------

#: Six measured or attempted fixture files, plus one environmental skip and one slow
#: defer, named so the runner's own ENVIRONMENTAL_SKIPS and SLOW_SUITES catch them.
OBSERVER_FIXTURES = {
    "test_multi_unittest.py": '''import unittest
print("UNITTEST_STDOUT_SENTINEL", flush=True)
class Broken(unittest.TestCase):
    def test_failure_alpha(self): self.fail("ALPHA_FULL_DETAIL")
    def test_failure_beta(self): self.fail("BETA_FULL_DETAIL")
if __name__ == "__main__": unittest.main(verbosity=2)
''',
    "test_multi_pytest.py": '''def test_pytest_alpha():
    assert False, "PYTEST_ALPHA_FULL_DETAIL"
def test_pytest_beta():
    assert False, "PYTEST_BETA_FULL_DETAIL"
''',
    "test_pass.py": '''import unittest
class Passing(unittest.TestCase):
    def test_pass(self): self.assertEqual(2 + 2, 4)
if __name__ == "__main__": unittest.main(verbosity=2)
''',
    "test_empty.py": '# intentionally no tests\n',
    "test_timeout.py": '''import sys, time
print("SCRIPT_TIMEOUT_STDOUT", flush=True)
print("SCRIPT_TIMEOUT_STDERR", file=sys.stderr, flush=True)
time.sleep(30)
''',
    "test_pytest_timeout.py": '''def test_wait():
    import os, time
    os.write(1, b"PYTEST_TIMEOUT_PARTIAL\\n")
    time.sleep(30)
''',
    "test_authority_chain.py": 'raise AssertionError("environmental skip was not honored")\n',
    "test_release_folder.py": 'raise AssertionError("slow defer was not honored")\n',
}


def write_fixtures(folder: Path, fixtures: dict) -> Path:
    folder.mkdir(parents=True)
    for name, body in fixtures.items():
        (folder / name).write_text(body, encoding="utf-8")
    # Disabling pytest's own output capture exposes partial timeout text to the runner.
    (folder / "pytest.ini").write_text("[pytest]\naddopts = -s\n", encoding="utf-8")
    return folder


class ObserverControls(_Tmp):
    """The promoted observer changes nothing the runner decides, retains every attempt,
    and its archive check refuses every kind of damage."""

    OPTIONS = ["--timeout", "2", "--json"]

    #: The runner's own ENVIRONMENTAL_SKIPS has been empty since dev-spec f0153453e447 (its one entry ran
    #: green), so the fixture set plants the entry its skip accounting needs on the runner instance each
    #: of its two runs loads. The mechanism under test is the runner's, not any real entry.
    ENV_SKIP = {"test_authority_chain.py": "fixture: a suite that cannot pass on an ordinary machine"}

    @classmethod
    def plant_skip(cls, runner, observer=None):
        runner.ENVIRONMENTAL_SKIPS = dict(cls.ENV_SKIP)

    @classmethod
    def setUpClass(cls):
        cls._shared = tempfile.TemporaryDirectory(prefix="t-observer-")
        # Resolved, as Metis's controls resolve their output: the observer resolves
        # tests_dir, and /var vs /private/var would otherwise differ in every detail line.
        base = Path(cls._shared.name).resolve()
        cls.fixtures = write_fixtures(base / "fixtures", OBSERVER_FIXTURES)
        runner = sc.load_runner(RUNNER)
        runner.TESTS_DIR = cls.fixtures
        cls.plant_skip(runner)
        stdout, stderr = io.StringIO(), io.StringIO()
        saved = sys.argv
        try:
            sys.argv = [str(RUNNER), *cls.OPTIONS]
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                cls.baseline_code = runner.main()
        finally:
            sys.argv = saved
        cls.baseline = json.loads(stdout.getvalue())
        cls.observed_dir = base / "observed"
        cls.observed = sc.observe_runner(RUNNER, cls.observed_dir, cls.OPTIONS, cls.fixtures, cls.plant_skip)

    @classmethod
    def tearDownClass(cls):
        cls._shared.cleanup()

    @staticmethod
    def _stable(result):
        result = json.loads(json.dumps(result))
        for row in result["results"]:
            row.pop("seconds")
        return result

    def _text(self, suite, kind, channel):
        row = next(r for r in self.observed["attempts"] if r["suite"] == suite and r["kind"] == kind)
        return (self.observed_dir / row[channel]).read_text()

    def test_observed_runner_output_equals_the_uninstrumented_runner(self):
        actual = json.loads((self.observed_dir / "runner-stdout.txt").read_text())
        self.assertEqual(self._stable(actual), self._stable(self.baseline))
        self.assertEqual(self.observed["runner_exit_code"], self.baseline_code)
        self.assertEqual((actual["skipped"], actual["deferred"]), (1, 1))

    def test_every_normal_attempt_verifies(self):
        self.assertTrue(self.observed["capture_complete"])
        self.assertEqual(sc.verify_archive(self.observed_dir), [])
        for name, entry in self.observed["files"].items():
            data = (self.observed_dir / name).read_bytes()
            self.assertEqual((len(data), sc.digest(data)), (entry["bytes"], entry["sha256"]), name)

    def test_multi_failure_and_partial_timeout_text_is_retained(self):
        unit = self._text("test_multi_unittest.py", "script", "stderr")
        for label in ("FAIL: test_failure_alpha", "FAIL: test_failure_beta",
                      "ALPHA_FULL_DETAIL", "BETA_FULL_DETAIL"):
            self.assertIn(label, unit)
        pytest_out = self._text("test_multi_pytest.py", "pytest", "stdout")
        for label in ("test_pytest_alpha", "test_pytest_beta",
                      "PYTEST_ALPHA_FULL_DETAIL", "PYTEST_BETA_FULL_DETAIL"):
            self.assertIn(label, pytest_out)
        self.assertIn("SCRIPT_TIMEOUT_STDOUT", self._text("test_timeout.py", "script", "stdout"))
        self.assertIn("SCRIPT_TIMEOUT_STDERR", self._text("test_timeout.py", "script", "stderr"))
        self.assertIn("PYTEST_TIMEOUT_PARTIAL", self._text("test_pytest_timeout.py", "pytest", "stdout"))

    def test_deleted_tampered_and_empty_archives_are_refused(self):
        good = self.tmp / "good"
        manifest = sc.observe_runner(RUNNER, good, ["--filter", "test_pass", "--json"], self.fixtures)
        self.assertTrue(manifest["capture_complete"])
        self.assertEqual(sc.verify_archive(good), [])
        required = manifest["attempts"][0]["stderr"]
        for mode in ("deleted", "tampered"):
            with self.subTest(mode=mode):
                target = self.tmp / mode
                shutil.copytree(good, target)
                path = target / required
                if mode == "deleted":
                    path.unlink()
                else:
                    path.write_text("tampered evidence\n")
                self.assertTrue(sc.verify_archive(target))
        (self.tmp / "empty-archive").mkdir()
        self.assertTrue(sc.verify_archive(self.tmp / "empty-archive"))

    def test_an_archive_write_failure_is_incomplete_while_the_runner_still_says_green(self):
        def break_archive(runner, observer):
            (observer.folder / "attempts").write_text("blocks capture directory creation\n")
        failed = sc.observe_runner(RUNNER, self.tmp / "capture-failed",
                                   ["--filter", "test_pass", "--json"], self.fixtures, break_archive)
        self.assertFalse(failed["capture_complete"])
        self.assertTrue(failed["errors"])
        self.assertEqual(failed["runner_exit_code"], 0)
        results = json.loads((self.tmp / "capture-failed" / "results.json").read_text())
        self.assertEqual(results[0]["status"], "green")
        self.assertTrue(sc.verify_archive(self.tmp / "capture-failed"))

    def test_undecodable_output_stays_the_runner_error_and_the_archive_is_incomplete(self):
        errors = self.tmp / "error-fixtures"
        errors.mkdir()
        path = errors / "test_output_error.py"
        path.write_text('import os\nos.write(1, b"\\xff")\n')
        original = sc.load_runner(RUNNER).run_one(path, 2)
        broken = sc.observe_runner(RUNNER, self.tmp / "output-error", self.OPTIONS, errors)
        observed = json.loads((self.tmp / "output-error" / "results.json").read_text())[0]
        original.pop("seconds")
        observed.pop("seconds")
        self.assertEqual(original, observed)
        self.assertEqual(observed["status"], "ERROR")
        self.assertFalse(broken["capture_complete"])
        self.assertTrue(sc.verify_archive(self.tmp / "output-error"))


# ---------------------------------------------------------------------------
# Hand-made evidence: observed archives in the observer's exact format, written into a
# folder through the REAL writer, so every fixture exercises the production path
# ---------------------------------------------------------------------------

PROOF = {"release_commit": "c" * 40, "content_sha256": "d" * 64}


def make_observed(folder: Path, suites: dict, *, runner_extra=None) -> Path:
    """`suites`: name -> {"status", "tests", "detail", "attempts": [(kind, rc, stdout, stderr)]}.
    Writes results.json, runner-stdout.txt, attempt files and a manifest verify_archive
    accepts."""
    folder.mkdir(parents=True)
    files, attempts, rows = {}, [], []

    def save(name, text):
        data = text.encode("utf-8")
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        files[name] = {"sha256": sc.digest(data), "bytes": len(data)}
        return name

    for suite, spec in suites.items():
        rows.append({"suite": suite, "status": spec["status"], "tests": spec.get("tests", 0),
                     "seconds": 0.1, "detail": spec.get("detail", "")})
        for kind, rc, out, err in spec.get("attempts") or [("script", 0 if spec["status"] == "green" else 1, "", "")]:
            row = {"suite": suite, "kind": kind, "command": ["python3", suite], "timeout": 60,
                   "returncode": rc, "id": len(attempts) + 1}
            row["stdout"] = save(f"attempts/{row['id']:05d}-stdout.txt", out)
            row["stderr"] = save(f"attempts/{row['id']:05d}-stderr.txt", err)
            attempts.append(row)
    runner_out = {"results": rows, "environmental_skips": [], "deferred_suites": []}
    runner_out.update(runner_extra or {})
    save("runner-source.py", "# runner\n")
    save("capture-source.py", "# observer\n")
    save("runner-stdout.txt", json.dumps(runner_out))
    save("runner-stderr.txt", "")
    save("results.json", json.dumps(rows, indent=2) + "\n")
    manifest = {"schema": 1, "source_commit": PROOF["release_commit"], "runner_path": "r",
                "runner_sha256": files["runner-source.py"]["sha256"], "command": [],
                "tests_dir_override": None, "runner_exit_code": 0,
                "capture_complete": bool(rows and attempts), "limitation": "",
                "attempts": attempts, "errors": [], "files": files}
    data = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    (folder / "manifest.json").write_bytes(data)
    (folder / "manifest.sha256").write_text(sc.digest(data) + "\n")
    return folder


def good_run(expected, **overrides) -> dict:
    run = {"runner_sha256": "e" * 64, "root_source": "fixture", "execution_root": "/tmp/x",
           "shallow": False, "head_before": "h", "head_after": "h", "tree_before": "t",
           "tree_after": "t", "index_hashes_before": {"i": "1"}, "index_hashes_after": {"i": "1"},
           "probes": {"socket": {"ok": True}, "pid1": {"ok": True}, "ssh_agent": {"ok": True}},
           "writes": {"generated": [], "unknown": []}, "timeout": 600,
           "population": {"expected": sorted(expected)}}
    run.update(overrides)
    return run


def unittest_fail(*labels, footer="FAILED (failures={n})") -> str:
    body = "".join(f"======\nFAIL: {label}\n------\nAssertionError: boom\n\n" for label in labels)
    return body + footer.format(n=len(labels)) + "\n"


class _Evidence(_Tmp):
    def folder(self, suites, *, baseline=None, listed=None, run=None, runner_extra=None, name="folder"):
        """`listed`: an accepted-failures list, archived with the evidence as the capture archives it
        (a document, or raw bytes for one that is not readable). `baseline`: a raw record passed
        through untouched, which is how a fixture plants a LEGACY release baseline record."""
        observed = make_observed(self.tmp / f"{name}-observed", suites, runner_extra=runner_extra)
        folder = self.tmp / name
        data = af.dumps(listed) if isinstance(listed, dict) else listed
        sc.write_evidence(folder, PROOF, observed, run or good_run(suites), baseline, accepted_list=data)
        return folder

    @staticmethod
    def listing(*keys, kind="stale-test", subcase=None) -> dict:
        """A valid accepted-failures list naming `keys` (method-level unless `subcase`)."""
        entries = [{"suite": k.split("::", 1)[0], "key": k, "subcase": subcase, "kind": kind,
                    "reason": f"why {k} is red", "owner": "talos", "task": "f015aaaaaaaa",
                    "since": "2026-10-01", "by": "talos-t102"} for k in keys]
        doc = af.empty_list()
        doc["entries"] = entries
        doc["ceiling"] = {"total": len(entries), "undispositioned": 0}
        return doc

    def baseline(self, suites, name="baseline.json", **info) -> dict:
        path = self.tmp / name
        path.write_text(json.dumps({"release_commit": "b" * 40, "suites": suites}), encoding="utf-8")
        record = {"release": "1.100.1", "source": str(path), "sha256": sc.digest(path.read_bytes()),
                  "release_commit": "b" * 40, "state": "COMPLETE", "bootstrap": False,
                  "integrity_valid": None}
        record.update(info)
        return record

    def classify(self, folder):
        return sc.classify(folder, PROOF)


GREEN = {"status": "green", "tests": 3}

#: One suite that ran 3 tests and skipped 2, printed at unittest's verbosity 2, which is
#: where a skip reason appears (Argus A195 evt 1437).
SKIPS_TWO = {"status": "green", "tests": 3, "attempts": [("script", 0, "", (
    "test_a (__main__.K.test_a) ... skipped 'the tree is dirty'\n"
    "test_b (__main__.K.test_b) ... skipped 'no signing key'\n"
    "test_c (__main__.K.test_c) ... ok\n\n"
    "----------------------------------------------------------------------\n"
    "Ran 3 tests in 0.001s\n\nOK (skipped=2)\n"))]}


class S1OneClassifier(_Evidence):
    """AC1 — one classifier, one renderer; every fixture reads the state its evidence
    supports, and a clean capture reads COMPLETE."""

    def test_the_eight_non_clean_fixtures_and_the_clean_one(self):
        for label, (folder, expected) in self._fixtures().items():
            with self.subTest(fixture=label):
                result = self.classify(folder)
                self.assertEqual(result.state, expected, sc.render_line(result))
                self.assertTrue(sc.render_line(result).startswith(f"suites: {expected}"))

    def _fixtures(self) -> dict:
        """label -> (folder, the state its evidence supports)."""
        cases = {}
        cases["no summary"] = (self.tmp / "empty-folder", sc.MISSING)
        (self.tmp / "empty-folder").mkdir()

        skipped = self.tmp / "skipped"
        skipped.mkdir()
        sc.write_marker(skipped, PROOF, state=sc.SKIPPED, reason="intermediate rebuild")
        cases["skipped"] = (skipped, sc.SKIPPED)

        stale = self.folder({"test_a.py": GREEN}, name="stale")
        summary = json.loads((stale / sc.SUMMARY_NAME).read_text())
        summary["release_commit"] = "f" * 40
        (stale / sc.SUMMARY_NAME).write_text(json.dumps(summary))
        cases["stale commit"] = (stale, sc.STALE)

        stale_content = self.folder({"test_a.py": GREEN}, name="stale-content")
        summary = json.loads((stale_content / sc.SUMMARY_NAME).read_text())
        summary["content_sha256"] = "0" * 64
        (stale_content / sc.SUMMARY_NAME).write_text(json.dumps(summary))
        cases["stale content"] = (stale_content, sc.STALE)

        edited = self.folder({"test_a.py": GREEN}, name="byte-edited")
        tar = edited / sc.ARCHIVE_NAME
        data = bytearray(tar.read_bytes())
        data[600] = (data[600] + 1) % 256
        tar.write_bytes(bytes(data))
        cases["archive byte edited"] = (edited, sc.TAMPERED)

        red = {"status": "RED", "tests": 2,
               "attempts": [("script", 1, "", unittest_fail("test_x (__main__.K)", "test_y (__main__.K)"))]}
        json_edit = self.folder({"test_a.py": red}, name="json-edited")
        summary = json.loads((json_edit / sc.SUMMARY_NAME).read_text())
        summary["suites"]["test_a.py"]["identities"].pop()
        (json_edit / sc.SUMMARY_NAME).write_text(json.dumps(summary))
        cases["json identity deleted"] = (json_edit, sc.TAMPERED)

        # Each suite's native counts are compared exactly (Argus A195 evt 1444, Metis G146
        # evt 714). MUTATION NOTE: 996c07109's _json_matches_archive compared none of the
        # five, so every edited summary below read COMPLETE; SKIPS_TWO is 3 reported,
        # 2 skipped, 1 executed, 0 failed, 0 errors, and each edit touches that one field.
        for field, value in (("reported", 4), ("skipped", 0), ("executed", 3), ("failed", 1), ("errors", 1)):
            edited = self.folder({"test_s.py": SKIPS_TWO}, name=f"json-{field}-edited")
            summary = json.loads((edited / sc.SUMMARY_NAME).read_text())
            summary["suites"]["test_s.py"][field] = value
            (edited / sc.SUMMARY_NAME).write_text(json.dumps(summary))
            cases[f"json {field} edited"] = (edited, sc.TAMPERED)
        # None ("no summary was printed") and 0 are different answers, both ways; and a
        # JSON false is not 0.
        none_to_zero = self.folder({"test_a.py": GREEN}, name="json-none-to-zero")
        summary = json.loads((none_to_zero / sc.SUMMARY_NAME).read_text())
        self.assertIsNone(summary["suites"]["test_a.py"]["reported"], "the fixture must start at None")
        summary["suites"]["test_a.py"]["reported"] = 0
        (none_to_zero / sc.SUMMARY_NAME).write_text(json.dumps(summary))
        cases["json reported None to 0"] = (none_to_zero, sc.TAMPERED)
        # A deleted field is not a None one: .get() would read both as None.
        deleted = self.folder({"test_a.py": GREEN}, name="json-reported-deleted")
        summary = json.loads((deleted / sc.SUMMARY_NAME).read_text())
        del summary["suites"]["test_a.py"]["reported"]
        (deleted / sc.SUMMARY_NAME).write_text(json.dumps(summary))
        cases["json reported deleted"] = (deleted, sc.TAMPERED)
        # A suite entry that is not a mapping reads TAMPERED; it must not crash the classifier.
        mangled = self.folder({"test_a.py": GREEN}, name="json-suite-not-a-mapping")
        summary = json.loads((mangled / sc.SUMMARY_NAME).read_text())
        summary["suites"]["test_a.py"] = "green"
        (mangled / sc.SUMMARY_NAME).write_text(json.dumps(summary))
        cases["json suite entry not a mapping"] = (mangled, sc.TAMPERED)
        for field, value, label in (("errors", None, "0 to None"), ("failed", False, "0 to false")):
            edited = self.folder({"test_s.py": SKIPS_TWO}, name=f"json-{field}-{value}")
            summary = json.loads((edited / sc.SUMMARY_NAME).read_text())
            summary["suites"]["test_s.py"][field] = value
            (edited / sc.SUMMARY_NAME).write_text(json.dumps(summary))
            cases[f"json {field} {label}"] = (edited, sc.TAMPERED)

        failed = self.tmp / "failed"
        failed.mkdir()
        sc.write_marker(failed, PROOF, state=sc.INCOMPLETE, reason="clone failed: network")
        cases["complete false"] = (failed, sc.INCOMPLETE)

        cases["empty capture"] = (self.folder({"test_a.py": {"status": "EMPTY", "tests": 0}},
                                              name="empty-capture"), sc.INCOMPLETE)
        cases["all skips"] = (self.folder({}, run=good_run([]), name="all-skips",
                                          runner_extra={"environmental_skips": [{"suite": "test_z.py"}]}),
                              sc.INCOMPLETE)

        lacking = self.folder({"test_a.py": GREEN}, run=good_run(["test_a.py", "test_b.py"]), name="lacking")
        summary = json.loads((lacking / sc.SUMMARY_NAME).read_text())
        summary.update({"complete": True, "reasons": []})
        (lacking / sc.SUMMARY_NAME).write_text(json.dumps(summary))
        cases["claims complete, lacks a suite"] = (lacking, sc.INCOMPLETE)

        skip_edit = self.folder({"test_s.py": SKIPS_TWO}, name="skip-listing-edited")
        summary = json.loads((skip_edit / sc.SUMMARY_NAME).read_text())
        summary["skips"] = []
        (skip_edit / sc.SUMMARY_NAME).write_text(json.dumps(summary))
        cases["json skip listing deleted"] = (skip_edit, sc.TAMPERED)

        cases["clean"] = (self.folder({"test_a.py": GREEN}, name="clean"), sc.COMPLETE)
        # A skip is shown on the line, never a state of its own: this is still COMPLETE.
        cases["clean, one suite skipped two tests"] = (
            self.folder({"test_a.py": GREEN, "test_s.py": SKIPS_TWO}, name="clean-skips"), sc.COMPLETE)
        return cases

    def test_verify_and_the_publisher_print_the_identical_line_for_every_fixture(self):
        """Both real readers, stubbing only their byte gates and staging: tropo-release-
        folder.py's verify() and the publisher's cmd_fire print path. verify()'s exit code
        is the byte proof's, so it is the same for every fixture."""
        rf = load_release_folder()
        exits = set()
        for label, (folder, expected) in self._fixtures().items():
            with self.subTest(fixture=label):
                proof = release_files(folder)
                verify_line, code = verify_line_of(rf, folder)
                exits.add(code)
                publisher_line = fire_line_of(folder, proof)
                self.assertTrue(verify_line.startswith(f"suites: {expected}"), verify_line)
                self.assertEqual(publisher_line, verify_line)
        self.assertEqual(exits, {0}, "the suites line changed verify()'s exit code")

    def test_the_edited_json_reads_tampered_because_the_archive_is_re_derived(self):
        red = {"status": "RED", "tests": 2,
               "attempts": [("script", 1, "", unittest_fail("test_x (__main__.K)", "test_y (__main__.K)"))]}
        folder = self.folder({"test_a.py": red}, name="rederive")
        self.assertEqual(self.classify(folder).state, sc.COMPLETE)
        summary = json.loads((folder / sc.SUMMARY_NAME).read_text())
        summary["suites"]["test_a.py"]["identities"].pop()
        (folder / sc.SUMMARY_NAME).write_text(json.dumps(summary))
        result = self.classify(folder)
        self.assertEqual(result.state, sc.TAMPERED, sc.render_line(result))
        self.assertIn("disagrees with the archive", result.detail)

    def test_the_clean_line_names_its_list_and_counts(self):
        listing = self.listing()
        folder = self.folder({"test_a.py": GREEN, "test_b.py": {"status": "EMPTY", "tests": 0}}, listed=listing)
        line = sc.render_line(self.classify(folder))
        sha12 = af.sha12(af.dumps(listing))
        self.assertTrue(line.startswith(
            f"suites: COMPLETE vs accepted-failures {sha12} (0 entries, 0 undispositioned) — "
            "2 files, 1 green, 0 red "), line)
        self.assertIn("(0 accepted, 0 new, 1 unknown), 0 cleared, 1 empty, 0 timeout, 0 skipped; "
                      "probes ok; writes: 0 generated", line)

    def test_a_suite_that_skips_two_tests_prints_the_skip_clause_identically_on_both_readers(self):
        """Argus A195 evt 1437: a skip must not read as clean. Both real readers print
        the skip clause, identically; with no skips they both print `0 skipped`."""
        rf = load_release_folder()
        for suites, clause in (({"test_a.py": GREEN, "test_s.py": SKIPS_TWO}, "2 skipped in 1 suite"),
                               ({"test_a.py": GREEN}, "0 skipped")):
            with self.subTest(clause=clause):
                folder = self.folder(suites, name=clause.replace(" ", "-"))
                proof = release_files(folder)
                verify_line, _ = verify_line_of(rf, folder)
                self.assertIn(f", 0 timeout, {clause}; probes ok", verify_line)
                self.assertEqual(fire_line_of(folder, proof), verify_line)

    def test_the_summary_lists_each_suite_with_skips_and_its_first_reason(self):
        """The first reason as printed, in either runner's form; a suite at unittest's
        default verbosity prints none, so none is recorded, and its count still is."""
        pytest_rs = {"status": "green", "tests": 2, "attempts": [("script", 0, (
            "SKIPPED [1] test_p.py:9: needs a configured signing key\n"
            "1 passed, 1 skipped in 0.02s\n"), "")]}
        quiet = {"status": "green", "tests": 2, "attempts": [("script", 0, "", (
            "s.\n------\nRan 2 tests in 0.000s\n\nOK (skipped=1)\n"))]}
        folder = self.folder({"test_a.py": GREEN, "test_s.py": SKIPS_TWO, "test_p.py": pytest_rs,
                              "test_q.py": quiet})
        summary = json.loads((folder / sc.SUMMARY_NAME).read_text())
        self.assertEqual(summary["skips"], [
            {"suite": "test_p.py", "skipped": 1, "first_reason": "test_p.py:9: needs a configured signing key"},
            {"suite": "test_q.py", "skipped": 1, "first_reason": None},
            {"suite": "test_s.py", "skipped": 2, "first_reason": "'the tree is dirty'"}])
        result = self.classify(folder)
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        self.assertIn(", 4 skipped in 3 suites;", sc.render_line(result))

    def test_no_pin_prints_baseline_not_pinned_and_every_red_is_unknown(self):
        red = {"status": "RED", "tests": 1, "attempts": [("script", 1, "", unittest_fail("test_x (__main__.K)"))]}
        result = self.classify(self.folder({"test_a.py": red}))
        self.assertIn("baseline: not pinned", sc.render_line(result))
        self.assertEqual(result.classes["unknown"], ["test_a.py::K.test_x"])
        self.assertTrue(result.needs_reason)

    def test_a_legacy_release_baseline_record_reads_every_red_unknown_and_says_so(self):
        """A folder captured before f0153453e447 holds a prior-release baseline record with no `kind`.
        It keeps verifying, but it is described and never used: every red reads unknown."""
        red = {"status": "RED", "tests": 1, "attempts": [("script", 1, "", unittest_fail("test_x (__main__.K)"))]}
        legacy = self.baseline({"test_a.py": {"status": "RED", "tests": 1, "identities": [
            {"key": "test_a.py::K.test_x", "subcase": None}]}})
        result = self.classify(self.folder({"test_a.py": red}, baseline=legacy))
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        self.assertEqual(result.classes["unknown"], ["test_a.py::K.test_x"])
        self.assertEqual(result.classes["accepted"] + result.classes["new"], [])
        self.assertIn("vs legacy release baseline v1.100.1", sc.render_line(result))
        self.assertTrue(result.needs_reason)

    def test_an_unreadable_or_invalid_archived_list_reads_every_red_unknown_with_the_problem(self):
        red = {"status": "RED", "tests": 1, "attempts": [("script", 1, "", unittest_fail("test_x (__main__.K)"))]}
        broken = self.listing("test_a.py::K.test_x")
        broken["ceiling"]["total"] = 7        # a hand-raised ceiling
        for label, listed, needle in (("hand-edited", broken, "ceiling.total is 7 but the list has 1 entries"),
                                      ("unreadable", b"{not json", "not readable JSON")):
            with self.subTest(list=label):
                result = self.classify(self.folder({"test_a.py": red}, listed=listed, name=f"list-{label}"))
                self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
                self.assertEqual(result.classes["unknown"], ["test_a.py::K.test_x"])
                self.assertEqual(result.classes["accepted"] + result.classes["new"], [])
                self.assertIn(needle, result.baseline["problem"])
                self.assertIn("list problem: ", sc.render_line(result))


class S2FailureIdentity(_Evidence):
    """AC2 — every failure identity, one normalized method-level form."""

    def test_both_unittest_forms_a_subtest_and_a_pytest_nodeid_normalize(self):
        cases = [
            ({"framework": "unittest", "raw_label": "test_x (mod.Class)"}, ("s.py::Class.test_x", None)),
            ({"framework": "unittest", "raw_label": "test_x (mod.Class.test_x)"}, ("s.py::Class.test_x", None)),
            ({"framework": "unittest", "raw_label": "test_x (__main__.Class) (case='a', n=2)"},
             ("s.py::Class.test_x", "(case='a', n=2)")),
            ({"framework": "pytest", "raw_label": "vault/tools/tests/s.py::Class::test_x[p-1]"},
             ("s.py::Class.test_x", "p-1")),
            ({"framework": "pytest", "raw_label": "/abs/clone/vault/tools/tests/s.py::test_fn[q]"},
             ("s.py::test_fn", "q")),
        ]
        for label, expected in cases:
            with self.subTest(label=label["raw_label"]):
                self.assertEqual(sc.normalize(label, "s.py"), expected)

    def test_three_failing_methods_at_verbosity_1_all_yield(self):
        fixtures = write_fixtures(self.tmp / "fx", {"test_three.py": '''import unittest
class K(unittest.TestCase):
    def test_a(self): self.fail("A")
    def test_b(self): self.fail("B")
    def test_c(self): self.fail("C")
    def test_ok(self): pass
if __name__ == "__main__": unittest.main(verbosity=1)
'''})
        observed = self.tmp / "observed"
        sc.observe_runner(RUNNER, observed, ["--json"], fixtures)
        derived = sc.derive(observed)
        keys = [i["key"] for i in derived["suites"]["test_three.py"]["identities"]]
        self.assertEqual(keys, ["test_three.py::K.test_a", "test_three.py::K.test_b", "test_three.py::K.test_c"])
        self.assertEqual(derived["suites"]["test_three.py"]["failed"], 3)

    def _red(self, *labels):
        return {"status": "RED", "tests": 4, "attempts": [("script", 1, "", unittest_fail(*labels))]}

    def test_a_list_naming_one_makes_it_accepted_and_the_others_new(self):
        result = self.classify(self.folder(
            {"test_a.py": self._red("test_a (__main__.K)", "test_b (__main__.K)", "test_c (__main__.K)")},
            listed=self.listing("test_a.py::K.test_a")))
        self.assertEqual(result.classes["accepted"], ["test_a.py::K.test_a"])
        self.assertEqual(result.classes["new"], ["test_a.py::K.test_b", "test_a.py::K.test_c"])
        self.assertEqual(result.classes["unknown"], [])

    def test_subcases_a_null_entry_accepts_them_all_and_a_subcase_entry_only_its_own(self):
        listing = self.listing("test_a.py::K.test_q")                      # method-level: every subcase
        listing["entries"] += self.listing("test_a.py::K.test_p", subcase="(n=1)")["entries"]   # one subcase only
        listing["ceiling"]["total"] = 2
        result = self.classify(self.folder({"test_a.py": self._red(
            "test_p (__main__.K) (n=1)", "test_p (__main__.K) (n=2)", "test_q (__main__.K) (n=9)")},
            listed=listing))
        self.assertEqual(result.classes["accepted"], ["test_a.py::K.test_p (n=1)", "test_a.py::K.test_q (n=9)"])
        self.assertEqual(result.classes["new"], ["test_a.py::K.test_p (n=2)"])
        self.assertEqual(result.classes["unknown"], [])


#: Metis G146's preserved AC10 rehearsal archive (b13a46a82). The real outputs Argus
#: A195 evt 1440 names are read from it, pinned by sha256, never retyped.
REHEARSAL = STUDIO / "boards/metis/v1101/suite-rehearsal-evidence-0aa49825.tar.gz"
REHEARSAL_SHA256 = "1be6b93587c6540f9c94046f741b6d8c03b8baedbfa5361eaba7aa0b5aaf472d"
LIBRARIAN_STDERR = ("observed/attempts/00191-stderr.txt",
                    "0f3d8b69248a04dfa3e21f35e28bf254e638b38a08f601106cd9c93efa4dd3d6")
D5_STDERR = ("observed/attempts/00099-stderr.txt",
             "19af24eb08b3d5e03d39b4d1b6ea853f8b9fe9afa104319bf150dc1a7b5f6608")
SPLIT_STDERR = ("observed/attempts/00418-stderr.txt",
                "28375efc099688dbd3a5acf318a1d0715ce19a9fa5873d3bf308dc4c975f9af9")


def rehearsal_output(member: str, sha256: str) -> str:
    """One real attempt output from the preserved archive, checked against its pin."""
    import gzip
    import tarfile
    raw = REHEARSAL.read_bytes()
    assert sc.digest(raw) == REHEARSAL_SHA256, "the preserved rehearsal archive changed"
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw))) as tar:
        data = tar.extractfile(member).read()
    assert sc.digest(data) == sha256, f"{member} is not the pinned real output"
    return data.decode("utf-8")


class S3NothingFallsThrough(_Evidence):
    """AC3 — no red falls through: synthetic identities, and new or unknown both ask."""

    def test_the_real_librarian_output_reads_three_failed_not_forty_eight_skipped(self):
        """Metis G146 evt 711. The librarian suite's real stderr (AC10 attempt 00191, 1.7 MB)
        ends `Ran 11 tests in 13.200s` / `FAILED (failures=3)`; its line 7 is one assertion
        message quoting an old task title that contains "2 passed" and "48 skipped".

        MUTATION NOTE: 23365c0d0's `_counts` scanned every line for pytest words and let a
        match override the unittest summary: this suite read 0 failed / 48 skipped and was
        listed as skipping 48. Counts anchored to the native final summary: 3 and 0."""
        text = rehearsal_output(*LIBRARIAN_STDERR)
        red = {"status": "RED", "tests": 11, "attempts": [("script", 1, "", text)]}
        folder = self.folder({"test_librarian_l1_d317f532.py": red}, name="librarian")
        summary = json.loads((folder / sc.SUMMARY_NAME).read_text())
        entry = summary["suites"]["test_librarian_l1_d317f532.py"]
        self.assertEqual((entry["failed"], entry["skipped"]), (3, 0))
        self.assertEqual(summary["skips"], [])
        self.assertEqual((entry["reported"], entry["executed"], entry["errors"]), (11, 11, 0))

    def test_the_real_d5_output_all_skipped_reads_empty_with_the_reason(self):
        """Metis G146 evt 711. test_d5_server_side_proof.py really printed `Ran 6 tests` /
        `OK (skipped=6)` (AC10 attempt 00099), and the runner called it green.

        MUTATION NOTE: 23365c0d0 kept the runner's green, so this single-suite capture read
        COMPLETE with no reason. Reported 6, executed 0 now reads EMPTY with one synthetic
        identity, and INCOMPLETE naming 'all 6 skipped' (Argus A195 evt 1440, ruling c)."""
        text = rehearsal_output(*D5_STDERR)
        d5 = {"status": "green", "tests": 6, "attempts": [("script", 0, "", text)]}
        result = self.classify(self.folder({"test_d5_server_side_proof.py": d5}, name="d5"))
        self.assertEqual(result.state, sc.INCOMPLETE, sc.render_line(result))
        self.assertIn("test_d5_server_side_proof.py: all 6 skipped", result.reasons)
        self.assertEqual((result.counts["green"], result.counts["empty"]), (0, 1))
        self.assertEqual(result.classes["unknown"], ["test_d5_server_side_proof.py::EMPTY"])

    def test_the_last_native_summary_is_the_suites_own(self):
        """test_two_pipeline_split_0a0a6777.py's real stderr (AC10 attempt 00418) prints a
        nested run first, `Ran 42 tests` / `FAILED (errors=1)`, then its own `Ran 40 tests`
        / `FAILED (failures=1, skipped=1)`. The runner's first-match count says 42, and is
        kept as its own record; the suite's numbers come from its own, last, summary.

        MUTATION NOTE: reading the FIRST `Ran` line gives 42 reported, 0 failed, 1 error
        and no skip, and drops the suite from the skip listing."""
        text = rehearsal_output(*SPLIT_STDERR)
        red = {"status": "RED", "tests": 42, "attempts": [("script", 1, "", text)]}
        folder = self.folder({"test_two_pipeline_split_0a0a6777.py": red}, name="nested")
        summary = json.loads((folder / sc.SUMMARY_NAME).read_text())
        entry = summary["suites"]["test_two_pipeline_split_0a0a6777.py"]
        self.assertEqual({k: entry[k] for k in ("reported", "skipped", "executed", "failed", "errors")},
                         {"reported": 40, "skipped": 1, "executed": 39, "failed": 1, "errors": 0})
        self.assertEqual(entry["tests"], 42)
        self.assertEqual([s["suite"] for s in summary["skips"]], ["test_two_pipeline_split_0a0a6777.py"])

    def test_quiet_pytest_counts_come_from_its_final_line_only(self):
        """The runner's pytest retry runs `-q`, whose summary is one bare final line. Here a
        warnings section above it quotes a message carrying pytest words.

        MUTATION NOTE: 23365c0d0's word scan took the quoted '48 skipped, 2 passed' line and
        never read the real final line, which has no failed or skipped word: 0 failed,
        48 skipped, listed. Anchored to the final line: 3 reported, 3 executed, none skipped."""
        out = ("...\n"
               "=============================== warnings summary ===============================\n"
               "test_q.py::test_legacy\n"
               "  /x/test_q.py:9: UserWarning: legacy parser saw '48 skipped, 2 passed'\n"
               "    warnings.warn(msg)\n\n"
               "-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html\n"
               "3 passed, 1 warning in 0.12s\n")
        quiet = {"status": "green", "tests": 3, "attempts": [("script", 0, "", ""), ("pytest", 0, out, "")]}
        folder = self.folder({"test_q.py": quiet}, name="quiet-pytest")
        summary = json.loads((folder / sc.SUMMARY_NAME).read_text())
        entry = summary["suites"]["test_q.py"]
        self.assertEqual((entry["failed"], entry["skipped"]), (0, 0))
        self.assertEqual(summary["skips"], [])
        self.assertEqual((entry["reported"], entry["executed"]), (3, 3))
        self.assertEqual(self.classify(folder).state, sc.COMPLETE)
        # The other terminal forms pytest prints: fenced, a long run's clock, nothing ran;
        # and a nested run's summary quoted above the real one, where the LAST line wins.
        for line, want in (("==== 1 failed, 2 passed, 1 skipped in 0.30s ====", (4, 1, 3, 1, 0)),
                           ("2 passed, 1 error in 61.23s (0:01:01)", (3, 0, 3, 0, 1)),
                           ("no tests ran in 0.01s", (0, 0, 0, 0, 0)),
                           ("==== 1 passed in 0.01s ====\nE  nested\n2 failed, 3 passed in 1.00s", (5, 0, 5, 2, 0))):
            with self.subTest(line=line):
                got = sc.native_counts("collected\n" + line + "\n", "pytest")
                self.assertEqual(tuple(got[k] for k in ("reported", "skipped", "executed", "failed", "errors")),
                                 want)
        # A crashed script printed no summary: a pytest-shaped phrase inside a line of its
        # output is not one, so there are no counts rather than scraped ones.
        crash = "Traceback (most recent call last):\nAssertionError: saw '48 skipped, 2 passed in 0.50s' here\n"
        self.assertIsNone(sc.native_counts(crash, "script"))

    def test_a_non_green_suite_with_no_parsed_identity_gets_exactly_one_synthetic(self):
        suites = {"test_imp.py": {"status": "RED", "tests": 0, "detail": "ImportError: no module",
                                  "attempts": [("script", 1, "", "Traceback...\nImportError: no module\n")]},
                  "test_slow.py": {"status": "TIMEOUT", "tests": 0},
                  "test_err.py": {"status": "ERROR", "tests": 0},
                  "test_ok.py": GREEN}
        derived = sc.derive(make_observed(self.tmp / "obs", suites))
        for suite, status in (("test_imp.py", "RED"), ("test_slow.py", "TIMEOUT"), ("test_err.py", "ERROR")):
            with self.subTest(suite=suite):
                self.assertEqual([i["key"] for i in derived["suites"][suite]["identities"]],
                                 [f"{suite}::{status}"])

    def test_green_to_import_error_is_new_and_asks(self):
        result = self.classify(self.folder(
            {"test_imp.py": {"status": "RED", "tests": 0,
                             "attempts": [("script", 1, "", "ImportError: gone\n")]},
             "test_ok.py": GREEN}, listed=self.listing()))
        self.assertEqual(result.state, sc.COMPLETE)
        self.assertEqual(result.classes["new"], ["test_imp.py::RED"])
        self.assertTrue(result.needs_reason)

    def test_a_suite_now_empty_or_unmeasured_is_never_accepted_reads_unknown_and_asks(self):
        """An EMPTY or UNMEASURED suite's synthetic identity is never an entry, so no list can accept
        it: it reads unknown (the list cannot judge it), the state is INCOMPLETE, and a reason is asked."""
        listing = self.listing()
        result = self.classify(self.folder(
            {"test_e.py": {"status": "EMPTY", "tests": 0}, "test_u.py": {"status": "UNMEASURED", "tests": 0},
             "test_ok.py": GREEN}, listed=listing))
        self.assertEqual(result.classes["unknown"], ["test_e.py::EMPTY", "test_u.py::UNMEASURED"])
        self.assertEqual(result.classes["accepted"] + result.classes["new"], [])
        self.assertTrue(result.needs_reason)

    def test_a_red_under_no_usable_list_is_unknown_and_asks(self):
        """No record at all, a legacy release record, an invalid list, an unreadable one: the list
        cannot judge, so nothing reads accepted or new, and the publisher asks."""
        suites = {name: {"status": "RED", "tests": 1,
                         "attempts": [("script", 1, "", unittest_fail("test_x (__main__.K)"))]}
                  for name in ("test_a.py", "test_b.py")}
        invalid = self.listing("test_a.py::K.test_x")
        invalid["ceiling"]["undispositioned"] = 4
        for label, kw in (("no record", {}), ("legacy record", {"baseline": self.baseline({})}),
                          ("invalid list", {"listed": invalid}), ("unreadable list", {"listed": b"[["})):
            with self.subTest(baseline=label):
                result = self.classify(self.folder(suites, name=f"unusable-{label.replace(' ', '-')}", **kw))
                self.assertEqual(sorted(result.classes["unknown"]), ["test_a.py::K.test_x", "test_b.py::K.test_x"])
                self.assertEqual(result.classes["new"] + result.classes["accepted"], [])
                self.assertTrue(result.needs_reason)


# ---------------------------------------------------------------------------
# Fixture roots: a throwaway git repository holding the REAL runner, a stub index
# preparer and tiny suites; the capture runs against it through the root= seam
# ---------------------------------------------------------------------------

STUB_INDEX = '''import json, os, sys
from pathlib import Path
Path("vault/00-index.jsonl").write_text("{}\\n")
record = os.environ.get("FIXTURE_INDEX_RECORD")
if record:
    Path(record).write_text(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(),
        "env_keys": sorted(k for k in os.environ if k == "PYTHONPATH" or k.startswith(("GIT_", "PYTEST_"))),
        "telemetry_root": os.environ.get("TROPO_TELEMETRY_ROOT"), "origin": os.environ.get("TROPO_ORIGIN")}))
print("stub index prepared")
'''

GITIGNORE = "vault/00-*\n.tropo-studio/\n__pycache__/\n.pytest_cache/\nignored-dir/\n"


def git_env() -> dict:
    import os
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def make_root(base: Path, tests: dict, extra: dict = None) -> Path:
    import subprocess
    root = base / "root"
    (root / "vault" / "tools" / "tests").mkdir(parents=True)
    shutil.copy2(RUNNER, root / "vault" / "tools" / "tropo-run-suites.py")
    (root / "vault" / "tools" / "tropo-rebuild-index.py").write_text(STUB_INDEX)
    (root / ".gitignore").write_text(GITIGNORE)
    for name, body in tests.items():
        (root / "vault" / "tools" / "tests" / name).write_text(body)
    for rel, body in (extra or {}).items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], env=git_env(), check=True,
                                    capture_output=True)
    run("init", "-q")
    run("add", "-A")
    run("-c", "user.name=fixture", "-c", "user.email=f@invalid", "commit", "-q", "-m", "fixture")
    return root


def head_of(root: Path) -> str:
    import subprocess
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], env=git_env(),
                          capture_output=True, text=True, check=True).stdout.strip()


PASSING = '''import unittest
class P(unittest.TestCase):
    def test_ok(self): self.assertTrue(True)
if __name__ == "__main__": unittest.main()
'''


def writing_suite(body: str) -> str:
    return f'''import unittest
from pathlib import Path
class W(unittest.TestCase):
    def test_write(self):
{body}
if __name__ == "__main__": unittest.main()
'''


PROBES_OK = {n: {"ok": True, "detail": "fixture"} for n in ("socket", "pid1", "ssh_agent")}


class _Capture(_Tmp):
    def capture(self, root, probes=None, folder=None, **kw):
        """One capture through the root= seam. Probes are pinned (passing unless a test
        says otherwise), so no fixture's state depends on this host's ssh-agent."""
        from unittest import mock
        folder = folder or self.tmp / "folder"
        folder.mkdir(exist_ok=True)
        proof = {"release_commit": head_of(root), "content_sha256": "d" * 64}
        with mock.patch.object(sc, "run_probes", return_value=probes or PROBES_OK):
            summary = sc.capture(folder, proof, root=root, timeout=60, **kw)
        return summary, sc.classify(folder, proof)


class S4WritesDuringRun(_Capture):
    """AC4 — writes during the run, ignored paths included, split and never cleaned."""

    def test_a_generated_write_stays_complete_and_is_recorded(self):
        """Including the index lock and the per-clone writer identity, which AC10's real
        run (talos-t92, 2026-09-26) found as unknown writes (Argus A195 ruling 1436), and a
        tool-call log shard, the other Rule-16 path (f015a5837208).

        MUTATION NOTE: drop the tool-log path from lib/tool_log.py OBSERVATIONAL_PATHS and
        the shard reads unknown, so this capture reads INCOMPLETE."""
        root = make_root(self.tmp, {"test_ok.py": PASSING, "test_w.py": writing_suite(
            '        Path(".tropo-studio/cache").mkdir(parents=True, exist_ok=True)\n'
            '        Path(".tropo-studio/cache/render.json").write_text("x")\n'
            '        Path(".tropo-studio/locks").mkdir(parents=True, exist_ok=True)\n'
            '        Path(".tropo-studio/locks/index-write.lock").write_text("")\n'
            '        Path(".tropo-studio/event-writer-instance.json").write_text("{}")\n'
            '        Path(".tropo-studio/tool-log/abc123").mkdir(parents=True, exist_ok=True)\n'
            '        Path(".tropo-studio/tool-log/abc123/unbound-2026-09.jsonl").write_text("{}")')})
        summary, result = self.capture(root)
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        self.assertEqual(sorted(result.writes["generated"]),
                         [".tropo-studio/cache/render.json",
                          ".tropo-studio/event-writer-instance.json",
                          ".tropo-studio/locks/index-write.lock",
                          ".tropo-studio/tool-log/abc123/unbound-2026-09.jsonl"])
        self.assertIn("writes: 4 generated", sc.render_line(result))

    def test_rule16_paths_have_one_home_that_both_lists_read(self):
        """Argus A195 evt 1450 ruling 1: Rule 16's two paths are declared once, in
        lib/tool_log.py, from the writer's own constants; tests/git_env.py and
        GENERATED_PATHS read that one tuple, and neither retypes it."""
        from lib import clone_instance, tool_log
        import git_env
        self.assertEqual(tool_log.OBSERVATIONAL_PATHS,
                         (tool_log.LOG_REL.as_posix() + "/", clone_instance.WRITER_INSTANCE_REL.as_posix()))
        self.assertIs(git_env.OBSERVATIONAL_PATHS, tool_log.OBSERVATIONAL_PATHS)
        derived = tuple(p + "**" if p.endswith("/") else p for p in tool_log.OBSERVATIONAL_PATHS)
        self.assertEqual(sc.GENERATED_PATHS[-len(derived):], derived)
        self.assertEqual([p for p in sc.GENERATED_PATHS if p.startswith((".tropo-studio/tool-log",
                                                                          ".tropo-studio/event-writer"))],
                         list(derived), "a Rule-16 path retyped elsewhere in GENERATED_PATHS")

    def test_each_unknown_write_is_incomplete_naming_its_path_and_nothing_is_cleaned(self):
        cases = {
            "tracked test input": ("vault/tools/tests/data.txt",
                                   '        Path("vault/tools/tests/data.txt").write_text("changed")'),
            "new conftest": ("conftest.py", '        Path("conftest.py").write_text("# planted")'),
            "ignored non-generated": ("ignored-dir/new.txt",
                                      '        Path("ignored-dir").mkdir(exist_ok=True)\n'
                                      '        Path("ignored-dir/new.txt").write_text("x")'),
        }
        for label, (path, body) in cases.items():
            with self.subTest(write=label):
                base = self.tmp / label.replace(" ", "-")
                base.mkdir()
                root = make_root(base, {"test_ok.py": PASSING, "test_w.py": writing_suite(body)},
                                 extra={"vault/tools/tests/data.txt": "original"})
                summary, result = self.capture(root, folder=base / "folder")
                self.assertEqual(result.state, sc.INCOMPLETE, sc.render_line(result))
                self.assertIn(path, result.writes["unknown"])
                self.assertIn(path, " ".join(result.reasons))
                self.assertTrue((root / path).exists(), "the capture cleaned a write away")

    def test_a_changed_index_hash_is_incomplete(self):
        root = make_root(self.tmp, {"test_ok.py": PASSING, "test_w.py": writing_suite(
            '        Path("vault/00-index.jsonl").write_text("changed")')})
        summary, result = self.capture(root)
        self.assertEqual(result.state, sc.INCOMPLETE, sc.render_line(result))
        self.assertIn("index hash changed during the run", result.reasons)


class _S5PreparedRootCases:
    """AC5 — a prepared, full-history root; a shallow one is refused as INCOMPLETE.
    Mixed into S5PreparedRoot below, beside the history cases, so AC5's one locked
    command runs both."""

    def test_a_shallow_root_is_incomplete_naming_it(self):
        import subprocess
        full = make_root(self.tmp, {"test_ok.py": PASSING})
        shallow = self.tmp / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{full}", str(shallow)],
                       env=git_env(), check=True, capture_output=True)
        summary, result = self.capture(shallow)
        self.assertEqual(result.state, sc.INCOMPLETE, sc.render_line(result))
        self.assertIn("shallow", " ".join(result.reasons))
        self.assertIn(str(shallow), " ".join(result.reasons))

    def test_a_full_root_runs_the_index_preparation_scrubbed_and_records_hashes(self):
        import os
        from unittest import mock
        root = make_root(self.tmp, {"test_ok.py": PASSING})
        record = self.tmp / "index-record.json"
        # A hostile inheritance: a telemetry root INSIDE the tree and an interactive origin.
        with mock.patch.dict(os.environ, {"FIXTURE_INDEX_RECORD": str(record),
                                          "PYTHONPATH": "/nowhere", "PYTEST_ADDOPTS": "-x",
                                          "GIT_DIR": "/nowhere",
                                          "TROPO_TELEMETRY_ROOT": str(root / ".tropo-studio"),
                                          "TROPO_ORIGIN": "interactive"}):
            summary, result = self.capture(root)
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        prep = summary["run"]["index_preparation"]
        self.assertEqual(prep["command"], ["python3", "vault/tools/tropo-rebuild-index.py",
                                           "--apply", "--no-genesis", "--skip-rehydrate"])
        self.assertEqual(prep["returncode"], 0)
        self.assertIn("stub index prepared", prep["stdout"])
        seen = json.loads(record.read_text())
        self.assertEqual(seen["argv"], ["--apply", "--no-genesis", "--skip-rehydrate"])
        self.assertEqual(Path(seen["cwd"]).resolve(), root.resolve())
        self.assertEqual(seen["env_keys"], [], "the index preparation saw an unscrubbed environment")
        # Argus A195 evt 1450 ruling 3: an instrument must not write into what it measures.
        # MUTATION NOTE: back on the plain scrub, the preparation inherits the in-tree root.
        self.assertEqual(seen["origin"], "test")
        self.assertTrue(seen["telemetry_root"], "the index preparation ran with no telemetry root")
        telemetry = Path(seen["telemetry_root"]).resolve()
        self.assertNotEqual(telemetry, root.resolve())
        self.assertNotIn(root.resolve(), telemetry.parents,
                         "the index preparation's tool calls would log into the measured tree")
        self.assertIn("vault/00-index.jsonl", summary["run"]["index_hashes_before"])
        self.assertEqual(summary["run"]["index_hashes_before"], summary["run"]["index_hashes_after"])


NESTED_BARE_SUITE = '''import os, subprocess, tempfile, unittest
class N(unittest.TestCase):
    """test_release_folder's shape: a bare --shared clone of the checkout, then a commit
    that lives only on a side branch upstream."""
    def test_side_commit_reaches_a_nested_bare_clone(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        with tempfile.TemporaryDirectory() as t:
            subprocess.run(["git", "clone", "-q", "--bare", "--shared", ".", t + "/b.git"],
                           check=True, env=env, capture_output=True)
            for sha in os.environ["FIXTURE_SIDE_SHAS"].split(","):
                got = subprocess.run(["git", "--git-dir", t + "/b.git", "cat-file", "-t", sha],
                                     capture_output=True, text=True, env=env)
                self.assertEqual(got.stdout.strip(), "commit", sha + " " + got.stderr)
if __name__ == "__main__": unittest.main()
'''


class S5PreparedRoot(_S5PreparedRootCases, _Capture):
    """AC5, plus Argus A195 ruling 1406 — the root carries the upstream's branches, for the
    bare --shared --repo shape test_release_folder builds (ff7267cd lives only on side
    branches), and records where its history came from."""

    def _upstream_and_repo(self, *, with_origin=True):
        import subprocess
        upstream = make_root(self.tmp, {"test_ok.py": PASSING, "test_nested.py": NESTED_BARE_SUITE})
        git = lambda *a: subprocess.run(["git", "-C", str(upstream), *a], env=git_env(), check=True,
                                        capture_output=True, text=True).stdout.strip()
        main = git("rev-parse", "HEAD")
        branch = git("rev-parse", "--abbrev-ref", "HEAD")
        git("checkout", "-q", "-b", "side")
        (upstream / "side.txt").write_text("only on a side branch")
        git("add", "side.txt")
        git("-c", "user.name=f", "-c", "user.email=f@invalid", "commit", "-q", "-m", "side")
        side = git("rev-parse", "HEAD")
        # And one commit reachable ONLY through a tag, as the pinned fixture commits now
        # are on origin (fixture/v198-rebuild-ff7267cd and two more; Argus A195 evt 1408).
        git("checkout", "-q", "-b", "tagonly")
        (upstream / "tagged.txt").write_text("only under a tag")
        git("add", "tagged.txt")
        git("-c", "user.name=f", "-c", "user.email=f@invalid", "commit", "-q", "-m", "tagged")
        tagged = git("rev-parse", "HEAD")
        git("tag", "fixture/tag-only", tagged)
        git("checkout", "-q", branch)
        git("branch", "-q", "-D", "tagonly")
        side = f"{side},{tagged}"
        run = lambda *a: subprocess.run(list(a), env=git_env(), check=True, capture_output=True)
        # The side commit must be PHYSICALLY absent from --repo, as ff7267cd is from any
        # clone that never fetched side branches. A --shared clone of the upstream would
        # see every upstream object through alternates, and no control could go red. So:
        # an object-copying single-branch clone first, then the bare --shared --repo of
        # it (the shape test_release_folder builds), with origin pointed upstream.
        holder = self.tmp / "holder"
        run("git", "clone", "-q", "--no-local", "--single-branch", "--branch", branch,
            str(upstream), str(holder))
        repo = self.tmp / "repo.git"
        run("git", "clone", "-q", "--bare", "--shared", str(holder), str(repo))
        if with_origin:
            run("git", "--git-dir", str(repo), "remote", "set-url", "origin", str(upstream))
        else:
            run("git", "--git-dir", str(repo), "remote", "remove", "origin")
        for sha in side.split(","):
            absent = subprocess.run(["git", "--git-dir", str(repo), "cat-file", "-t", sha],
                                    env=git_env(), capture_output=True, text=True)
            self.assertNotEqual(absent.stdout.strip(), "commit", f"the fixture's --repo already holds {sha}")
        return upstream, repo, main, side

    def _capture_repo(self, repo, main, side, folder_name="folder"):
        import os
        from unittest import mock
        folder = self.tmp / folder_name
        folder.mkdir()
        proof = {"release_commit": main, "content_sha256": "d" * 64}
        with mock.patch.object(sc, "run_probes", return_value=PROBES_OK), \
                mock.patch.dict(os.environ, {"FIXTURE_SIDE_SHAS": side}):
            summary = sc.capture(folder, proof, repo=repo, timeout=60)
        return summary, sc.classify(folder, proof)

    def test_the_side_branch_commit_reaches_a_suites_own_bare_clone(self):
        upstream, repo, main, side = self._upstream_and_repo()
        summary, result = self._capture_repo(repo, main, side)
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        self.assertEqual(summary["run"]["history_source"], str(upstream))
        self.assertEqual(result.classes["unknown"] + result.classes["new"], [])

    def test_THE_CONTROL_without_the_fetch_the_same_suite_is_red(self):
        """The colliding state: the fetch removed, the side commit is absent from the root
        and the suite that needs it goes red. If this stays green, something other than
        the fetch is supplying the commit and the test above proves less than it says."""
        from unittest import mock
        upstream, repo, main, side = self._upstream_and_repo()
        with mock.patch.object(sc, "_fetch_history", return_value={"source": "fetch removed"}):
            summary, result = self._capture_repo(repo, main, side)
        self.assertEqual(result.classes["new"], ["test_nested.py::N.test_side_commit_reaches_a_nested_bare_clone"])

    def test_no_origin_records_local_only_and_proceeds(self):
        upstream, repo, main, side = self._upstream_and_repo(with_origin=False)
        summary, result = self._capture_repo(repo, main, side)
        self.assertEqual(summary["run"]["history_source"], "local-only")
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        self.assertEqual(result.classes["new"], ["test_nested.py::N.test_side_commit_reaches_a_nested_bare_clone"])

    def test_a_linked_worktrees_gitfile_captures_as_its_clone_does(self):
        """AC10's first real run (talos-t92, 2026-09-26): the build passes --repo as
        <studio>/.git, which in a linked worktree is a FILE ('gitdir: ...'), and the
        capture used it as a working directory, so a capture from any worktree read
        INCOMPLETE with NotADirectoryError. A worktree's gitfile must capture exactly as
        its clone's git directory does, side-branch history included."""
        import subprocess
        upstream, repo, main, side = self._upstream_and_repo()
        run = lambda *a: subprocess.run(list(a), env=git_env(), check=True, capture_output=True)
        clone = self.tmp / "clone"
        run("git", "clone", "-q", str(repo), str(clone))
        run("git", "-C", str(clone), "remote", "set-url", "origin", str(upstream))
        worktree = self.tmp / "worktree"
        run("git", "-C", str(clone), "worktree", "add", "-q", "--detach", str(worktree), main)
        gitfile = worktree / ".git"
        self.assertTrue(gitfile.is_file(), "the fixture's worktree .git must be a gitfile")
        summary, result = self._capture_repo(gitfile, main, side)
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        self.assertEqual(summary["run"]["history_source"], str(upstream))
        self.assertEqual(result.classes["unknown"] + result.classes["new"], [])


class S6ProbesRecorded(_Capture):
    """AC6 — probes recorded; a failed one is INCOMPLETE and erases no failure."""

    RED_SUITE = '''import unittest
class R(unittest.TestCase):
    def test_bad(self): self.fail("x")
if __name__ == "__main__": unittest.main()
'''

    def test_the_real_probes_record_three_results(self):
        probes = sc.run_probes()
        self.assertEqual(sorted(probes), ["pid1", "socket", "ssh_agent"])
        for name, probe in probes.items():
            self.assertIsInstance(probe["ok"], bool, name)
            self.assertTrue(probe["detail"], name)

    def test_a_failed_probe_is_incomplete_naming_it_and_every_identity_keeps_its_class(self):
        root = make_root(self.tmp, {"test_ok.py": PASSING, "test_red.py": self.RED_SUITE})
        failed = {"socket": {"ok": True, "detail": "x"}, "pid1": {"ok": False, "detail": "ESRCH"},
                  "ssh_agent": {"ok": True, "detail": "x"}}
        summary, result = self.capture(root, probes=failed)
        self.assertEqual(result.state, sc.INCOMPLETE, sc.render_line(result))
        self.assertEqual(result.failed_probes, ["pid1"])
        self.assertIn("probes failed: pid1", sc.render_line(result))
        self.assertEqual(result.classes["new"], ["test_red.py::R.test_bad"])   # the fixture root carries no list

    def test_passing_probes_leave_the_same_run_complete(self):
        root = make_root(self.tmp, {"test_ok.py": PASSING})
        summary, result = self.capture(root)
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        self.assertIn("probes ok", sc.render_line(result))


class S12TheListIsArchived(_Capture):
    """AC7 (dev-spec f0153453e447) — the capture copies the accepted-failures list from the release
    commit's tree into its archive, records where it came from, and classifies against that copy
    and nothing else."""

    RED_SUITE = S6ProbesRecorded.RED_SUITE
    KEY = "test_red.py::R.test_bad"

    def _root(self, *keys):
        extra = {af.LIST_REL: af.dumps(_Evidence.listing(*keys)).decode()} if keys else None
        return make_root(self.tmp, {"test_red.py": self.RED_SUITE, "test_ok.py": PASSING}, extra=extra)

    def _archived(self, folder):
        import tarfile
        with tarfile.open(folder / sc.ARCHIVE_NAME) as tar:
            return tar.extractfile(sc.ARCHIVED_LIST).read()

    def _edit_member(self, folder, name, data):
        """Replace one archive member and bring the summary's archive hash along, so the edit is caught
        by the per-member hashes and not by the whole-archive byte check that comes first."""
        import tarfile
        tar_path, out = folder / sc.ARCHIVE_NAME, folder / "edited.tar"
        with tarfile.open(tar_path) as src, tarfile.open(out, "w") as dst:
            for member in src.getmembers():
                content = src.extractfile(member).read() if member.isfile() else None
                if member.name == name:
                    member.size, content = len(data), data
                dst.addfile(member, io.BytesIO(content) if content is not None else None)
        out.replace(tar_path)
        summary = json.loads((folder / sc.SUMMARY_NAME).read_text())
        summary["archive_sha256"] = sc.digest(tar_path.read_bytes())
        (folder / sc.SUMMARY_NAME).write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")

    def test_the_release_commits_list_is_archived_and_its_record_names_where_it_came_from(self):
        root = self._root(self.KEY)
        listed = (root / af.LIST_REL).read_bytes()
        summary, result = self.capture(root)
        self.assertEqual(summary["baseline"], {"kind": af.RECORD_KIND, "path": af.LIST_REL,
                                               "sha256": sc.digest(listed), "commit": head_of(root)})
        self.assertEqual(self._archived(self.tmp / "folder"), listed)
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        self.assertEqual((result.classes["accepted"], result.classes["new"]), ([self.KEY], []))
        line = sc.render_line(result)
        self.assertIn(f"vs accepted-failures {sc.digest(listed)[:12]} (1 entries, 0 undispositioned)", line)
        self.assertIn("(1 accepted, 0 new, 0 unknown), 0 cleared", line)

    def test_a_list_changed_after_the_capture_leaves_the_folders_verdict_unchanged(self):
        root = self._root(self.KEY)
        summary, first = self.capture(root)
        # Pin the first answer as the RIGHT one before comparing anything with it: two identically wrong
        # answers (both TAMPERED, say) would compare equal and pass. The control af-read-working-tree
        # found exactly that hole in the first version of this test.
        self.assertEqual((first.state, first.classes["accepted"], first.classes["new"]), (sc.COMPLETE, [self.KEY], []))
        (root / af.LIST_REL).write_text(af.dumps(_Evidence.listing()).decode())   # main moves on: no entries
        again = sc.classify(self.tmp / "folder", {"release_commit": head_of(root), "content_sha256": "d" * 64})
        self.assertEqual((again.classes, sc.render_line(again)), (first.classes, sc.render_line(first)))
        (root / af.LIST_REL).unlink()                                               # and then the file is gone
        gone = sc.classify(self.tmp / "folder", {"release_commit": head_of(root), "content_sha256": "d" * 64})
        self.assertEqual(gone.classes, first.classes)

    def test_an_edit_to_the_archived_copy_reads_tampered_through_the_member_hashes(self):
        root = self._root(self.KEY)
        summary, result = self.capture(root)
        folder = self.tmp / "folder"
        proof = {"release_commit": head_of(root), "content_sha256": "d" * 64}
        self.assertEqual(sc.classify(folder, proof).state, sc.COMPLETE)
        self._edit_member(folder, sc.ARCHIVED_LIST, af.dumps(_Evidence.listing()))   # the red is no longer listed
        edited = sc.classify(folder, proof)
        self.assertEqual(edited.state, sc.TAMPERED, sc.render_line(edited))
        self.assertIn(f"archive member edited: {sc.ARCHIVED_LIST}", edited.detail)

    def test_an_absent_list_is_archived_as_the_empty_form_and_every_red_is_new(self):
        root = self._root()                       # no list in the release commit's tree
        summary, result = self.capture(root)
        empty = af.dumps(af.empty_list())
        self.assertEqual(self._archived(self.tmp / "folder"), empty)
        self.assertEqual(summary["baseline"]["sha256"], sc.digest(empty))
        self.assertEqual((result.classes["accepted"], result.classes["new"]), ([], [self.KEY]))
        self.assertIn("(0 entries, 0 undispositioned)", sc.render_line(result))

    def test_a_list_read_before_the_run_cannot_be_rewritten_by_a_suite(self):
        """The list is read from the clone BEFORE the observed run: a suite that rewrites it changes
        nothing the capture judges against."""
        rewriter = ('import unittest\nfrom pathlib import Path\n'
                    'class W(unittest.TestCase):\n'
                    f'    def test_w(self): Path({af.LIST_REL!r}).write_text("{{}}")\n'
                    'if __name__ == "__main__": unittest.main()\n')
        root = make_root(self.tmp, {"test_red.py": self.RED_SUITE, "test_w.py": rewriter},
                         extra={af.LIST_REL: af.dumps(_Evidence.listing(self.KEY)).decode()})
        listed = (root / af.LIST_REL).read_bytes()
        summary, result = self.capture(root)
        self.assertEqual(summary["baseline"]["sha256"], sc.digest(listed))
        self.assertEqual(result.classes["accepted"], [self.KEY])


# ---------------------------------------------------------------------------
# The release folder's own main(argv), with the build stubbed and the capture replaced
# in-process (never an env var or a flag)
# ---------------------------------------------------------------------------

def load_release_folder():
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"_rf_suite_{id(object())}",
                                                  TOOLS / "tropo-release-folder.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@contextlib.contextmanager
def stubbed_build(rf, work: Path, *, commit="c" * 40, version="1.2.3"):
    """The build's assembly, zip and checks replaced by tiny fakes, so main() runs its
    real control flow (folder ownership, proof, evidence) in well under a second."""
    import zipfile
    from unittest import mock

    def assemble(repo, commit_, work_, box_name="box"):
        box = Path(work_) / box_name
        box.mkdir(parents=True, exist_ok=True)
        (box / "a.txt").write_text("a")
        return {"box": box, "export": Path(work_) / "export", "rows": [], "ledger": {},
                "blobs": {}, "commit_date": "2026-09-25", "governed_uids": set()}

    def write_zip(box, rows, zip_path, modes):
        with zipfile.ZipFile(zip_path, "w") as z:
            z.writestr("a.txt", "a")
        import hashlib
        return hashlib.sha256(Path(zip_path).read_bytes()).hexdigest()

    plan = {"path": "plan.md", "release_version": version, "release_commit": commit}
    with mock.patch.multiple(
            rf, resolve_plan=mock.Mock(return_value=plan), assemble=assemble,
            check_version_is_stamped=mock.Mock(),
            packing_list_from_box=mock.Mock(return_value=[{"to": "a.txt"}]),
            digest_rows=mock.Mock(return_value="d" * 64), write_zip=write_zip,
            blob_modes=mock.Mock(return_value={}),
            run_checks=mock.Mock(return_value=[{"id": "stub", "verdict": "pass"}]),
            tool_version=mock.Mock(return_value={})):
        yield


class _Folder(_Tmp):
    def setUp(self):
        super().setUp()
        self.rf = load_release_folder()
        self.releases = self.tmp / "releases"
        self.releases.mkdir()
        self.calls = []

    def main(self, *argv, capture=None):
        from unittest import mock

        def recorder(folder, proof, **kw):
            self.calls.append({"folder": Path(folder), "proof": dict(proof), "kwargs": kw,
                               "proof_on_disk": (Path(folder) / "release-proof.json").is_file()})
            if capture:
                return capture(folder, proof, **kw)
            return None
        with stubbed_build(self.rf, self.tmp), \
                mock.patch.object(self.rf.suite_capture, "capture", recorder):
            return self.rf.main(["--releases", str(self.releases), "--repo", str(self.tmp), *argv])

    @property
    def folder(self):
        return self.releases / "v1.2.3"

    def summary(self):
        return json.loads((self.folder / sc.SUMMARY_NAME).read_text())


class S7FolderAndCaller(_Folder):
    """AC7 — folder ownership, the default caller, and a capture that fails."""

    def test_plan_writes_the_proof_and_then_calls_the_capture_with_no_extra_flag(self):
        self.assertEqual(self.main("--plan", "f0150000plan"), 0)
        self.assertEqual(len(self.calls), 1, "the default build did not call the capture exactly once")
        call = self.calls[0]
        self.assertTrue(call["proof_on_disk"], "the capture ran before the proof was written")
        self.assertEqual(call["folder"].resolve(), self.folder.resolve())
        self.assertEqual(call["proof"]["release_commit"], "c" * 40)
        self.assertNotIn("baseline", call["kwargs"], "the capture takes no baseline: it archives the list itself")

    def test_no_suite_evidence_with_a_reason_writes_skipped_and_captures_nothing(self):
        self.assertEqual(self.main("--plan", "p", "--no-suite-evidence", "--reason", "intermediate"), 0)
        self.assertEqual(self.calls, [])
        self.assertEqual((self.summary()["state"], self.summary()["reason"]), (sc.SKIPPED, "intermediate"))
        self.assertEqual(sc.classify(self.folder, json.loads(
            (self.folder / "release-proof.json").read_text())).state, sc.SKIPPED)

    def test_no_suite_evidence_without_a_reason_is_a_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                self.main("--plan", "p", "--no-suite-evidence")
        self.assertEqual(raised.exception.code, 2)
        self.assertFalse(self.folder.exists(), "a usage error must stop before any work")

    def test_a_capture_that_raises_leaves_the_proof_the_exit_and_a_complete_false_summary(self):
        def boom(folder, proof, **kw):
            raise RuntimeError("clone exploded")
        self.assertEqual(self.main("--plan", "p", capture=boom), 0, "the capture changed the build's exit")
        self.assertTrue((self.folder / "release-proof.json").is_file(), "the proof was lost")
        summary = self.summary()
        self.assertIs(summary["complete"], False)
        self.assertIn("clone exploded", summary["reasons"][0])
        proof = json.loads((self.folder / "release-proof.json").read_text())
        self.assertEqual(sc.classify(self.folder, proof).state, sc.INCOMPLETE)

    def test_suite_evidence_re_captures_into_an_existing_folder(self):
        self.main("--plan", "p", "--no-suite-evidence", "--reason", "first pass")
        self.calls.clear()
        self.assertEqual(self.main("--suite-evidence", str(self.folder)), 0)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["folder"].resolve(), self.folder.resolve())

    def test_rebuilding_a_folder_that_holds_both_evidence_files_succeeds_and_leaves_neither(self):
        self.main("--plan", "p", "--no-suite-evidence", "--reason", "first")
        (self.folder / sc.ARCHIVE_NAME).write_bytes(b"old archive")
        self.assertTrue((self.folder / sc.SUMMARY_NAME).is_file())
        self.assertEqual(self.main("--plan", "p"), 0)   # the capture is replaced: writes nothing
        self.assertFalse((self.folder / sc.SUMMARY_NAME).exists())
        self.assertFalse((self.folder / sc.ARCHIVE_NAME).exists())

    def test_a_capture_handed_a_git_worktrees_gitfile_as_repo_completes(self):
        """AC10's first real run (talos-t92, 2026-09-26), from a detached worktree as Argus
        ruled: the build hands the capture --repo as <studio>/.git, which in a linked
        worktree is a FILE ('gitdir: ...'). The capture used it as a working directory, so
        every capture from a worktree read INCOMPLETE (capture failed: NotADirectoryError).

        MUTATION NOTE: delete the `repo = _repo_dir(repo)` line in suite_capture.capture()
        and this test goes red with that NotADirectoryError on the fixture's own gitfile."""
        import subprocess
        from unittest import mock
        root = make_root(self.tmp, {"test_ok.py": PASSING})
        commit = head_of(root)
        worktree = self.tmp / "worktree"
        subprocess.run(["git", "-C", str(root), "worktree", "add", "-q", "--detach", str(worktree), commit],
                       env=git_env(), check=True, capture_output=True)
        gitfile = worktree / ".git"
        self.assertTrue(gitfile.is_file(), "the fixture's worktree .git must be a gitfile")
        folder = self.tmp / "worktree-folder"
        folder.mkdir()
        proof = {"release_commit": commit, "content_sha256": "d" * 64}
        with mock.patch.object(sc, "run_probes", return_value=PROBES_OK):
            sc.capture(folder, proof, repo=gitfile, timeout=60)
        result = sc.classify(folder, proof)
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))


# ---------------------------------------------------------------------------
# The two real readers of a folder's evidence, byte gates and staging stubbed
# ---------------------------------------------------------------------------

VERSION = "1.2.3"


def release_files(folder: Path) -> dict:
    """The zip, packing list and proof a release folder holds, bound to PROOF."""
    import hashlib
    import zipfile
    folder.mkdir(parents=True, exist_ok=True)
    zip_path = folder / f"tropo-os-v{VERSION}.zip"
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("a.txt", "a")
    packing = folder / "packing-list.jsonl"
    packing.write_text('{"to": "a.txt"}\n')
    proof = dict(PROOF, version=VERSION,
                 zip_sha256=hashlib.sha256(zip_path.read_bytes()).hexdigest(),
                 packing_list_sha256=hashlib.sha256(packing.read_bytes()).hexdigest(),
                 checks=[{"id": "stub", "verdict": "pass", "detail": ""}])
    (folder / "release-proof.json").write_text(json.dumps(proof))
    return proof


def verify_line_of(rf, folder: Path) -> tuple:
    """(first printed line, exit code) of tropo-release-folder.py's verify()."""
    from unittest import mock

    class Source:
        def __init__(self, *a, **k):
            self.export = folder

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def governed_uids(self):
            return set()

    out = io.StringIO()
    with mock.patch.object(rf, "_load", return_value=SimpleNamespace(CommitRowSource=Source)), \
            mock.patch.object(rf, "git", return_value="2026-09-25T00:00:00+00:00"), \
            mock.patch.object(rf, "run_checks", return_value=[{"id": "stub", "verdict": "pass"}]), \
            contextlib.redirect_stdout(out):
        code = rf.verify(folder, "repo")
    return out.getvalue().splitlines()[0], code


_PUBLISHER = {}


def load_publisher():
    """The publisher, loaded once; its saga and suite-capture libs preloaded from the
    real tree, as test_publish_reads_folder does, before any test patches a root."""
    if "pub" not in _PUBLISHER:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_suite_evidence_publisher",
                                                      TOOLS / "tropo-publish-release.py")
        pub = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pub)
        pub._saga()
        pub._suite_capture()
        _PUBLISHER["pub"] = pub
    return _PUBLISHER["pub"]


class _StopAfterPrint(Exception):
    pass


def fire_line_of(folder: Path, proof: dict) -> str:
    """The suites line cmd_fire prints under `N checks proven`, stopping before anything
    is asked."""
    from unittest import mock
    pub = load_publisher()
    out = io.StringIO()
    with mock.patch.object(pub, "_require_proof", return_value=proof), \
            mock.patch.object(pub, "_find_release_entry", return_value=(Path("e.md"), {"uid": "e"})), \
            mock.patch.object(pub, "_require_pinned_remote", return_value="remote"), \
            mock.patch.object(pub, "_release_folder", return_value=folder), \
            mock.patch.object(pub, "_fire_journal", side_effect=_StopAfterPrint), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            pub.cmd_fire(SimpleNamespace(version=VERSION, activation_uid=None), preflight_rc=0,
                         prepared_state={"remote": "remote"})
        except _StopAfterPrint:
            pass
    lines = [line.strip()[2:] for line in out.getvalue().splitlines()
             if line.strip().startswith("· suites:")]
    return lines[0] if lines else "(cmd_fire printed no suites line)"


class S8ReasonNotRefusal(_Evidence):
    """AC8 — a reason, not a refusal, collected before the one journal write."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        self.pub = load_publisher()
        self.releases = self.tmp / "releases"
        patcher = mock.patch.object(self.pub.tropo_roots, "RELEASES_DIR", self.releases)
        patcher.start()
        self.addCleanup(patcher.stop)

    def release(self, suites, baseline=None, listed=None):
        folder = self.releases / f"v{VERSION}"
        observed = make_observed(self.tmp / f"obs-{len(list(self.tmp.glob('obs-*')))}", suites)
        data = af.dumps(listed) if isinstance(listed, dict) else listed
        sc.write_evidence(folder, PROOF, observed, good_run(suites), baseline, accepted_list=data)
        return folder, release_files(folder)

    def fire(self, answers, *, tty=True):
        """cmd_fire answering yes to the fire question, then `answers` to anything else;
        stops right after the confirmation is recorded (or refused)."""
        from unittest import mock
        folder = self.releases / f"v{VERSION}"
        proof = json.loads((folder / "release-proof.json").read_text())
        recorded = []
        real = self.pub._record_operator_confirmed

        def record(*a, **k):
            recorded.append(real(*a, **k))
            return recorded[-1]
        stdin = SimpleNamespace(isatty=lambda: tty)
        with mock.patch.object(self.pub, "_require_proof", return_value=proof), \
                mock.patch.object(self.pub, "_find_release_entry", return_value=(Path("e.md"), {"uid": "e"})), \
                mock.patch.object(self.pub, "_require_pinned_remote", return_value="remote"), \
                mock.patch.object(self.pub, "_confirm_tty", return_value=True), \
                mock.patch.object(self.pub, "_record_operator_confirmed", side_effect=record), \
                mock.patch.object(self.pub, "_require_clone_origin",
                                  side_effect=self.pub.PublishError("stop after the yes")), \
                mock.patch.object(self.pub.sys, "stdin", stdin), \
                mock.patch("builtins.input", side_effect=answers) as asked, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = self.pub.cmd_fire(SimpleNamespace(version=VERSION, activation_uid=None),
                                     preflight_rc=0, prepared_state={"remote": "remote", "clone_dir": "c"})
        return code, recorded, asked

    def journal(self):
        path = self.releases / f"v{VERSION}" / "release-saga.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
        return [r for r in rows if r["event"] == "operator_confirmed"]

    INCOMPLETE_SUITES = {"test_a.py": {"status": "EMPTY", "tests": 0}}

    def test_complete_with_no_new_or_unknown_red_asks_nothing_more(self):
        self.release({"test_a.py": GREEN})
        code, recorded, asked = self.fire([])
        self.assertEqual(code, 7, "stopped after the yes")
        asked.assert_not_called()
        self.assertEqual(recorded[0]["suite_state"], sc.COMPLETE)
        self.assertIsNone(self.journal()[0]["suite_reason"])

    def test_an_incomplete_state_asks_and_a_reason_is_journaled_but_never_shipped(self):
        self.release(self.INCOMPLETE_SUITES)
        code, recorded, asked = self.fire(["known: the fixture ran no tests"])
        self.assertEqual(code, 7)
        self.assertEqual(asked.call_count, 1)
        self.assertIn("Reason to publish with this suite state:", asked.call_args[0][0])
        entry = self.journal()[0]
        self.assertEqual((entry["suite_state"], entry["suite_reason"]),
                         (sc.INCOMPLETE, "known: the fixture ran no tests"))
        self.assertEqual(entry["suite_counts"]["empty"], 1)
        self.assertEqual(set(recorded[0]), {"version", "zip_sha256", "confirmed_at", "tty", "suite_state"},
                         "free text or counts would ship on the release entry")

    def test_an_empty_reason_eof_or_no_tty_is_no_and_writes_no_confirmation(self):
        for label, answers, tty in (("empty", [""], True), ("eof", EOFError(), True),
                                    ("interrupt", KeyboardInterrupt(), True), ("no tty", [], False)):
            with self.subTest(answer=label):
                self.release(self.INCOMPLETE_SUITES)
                code, recorded, asked = self.fire(answers, tty=tty)
                self.assertEqual(code, 6)
                self.assertEqual(recorded, [], "a NO still journaled a confirmation")
                self.assertEqual(self.journal(), [])

    def test_a_new_red_in_a_complete_capture_also_asks(self):
        self.release({"test_a.py": {"status": "RED", "tests": 1,
                                    "attempts": [("script", 1, "", unittest_fail("test_x (__main__.K)"))]},
                      "test_b.py": GREEN}, listed=self.listing())
        code, recorded, asked = self.fire(["reviewed test_x"])
        self.assertEqual(asked.call_count, 1)
        self.assertEqual(recorded[0]["suite_state"], sc.COMPLETE)

    def test_an_unknown_red_in_a_complete_capture_asks_too(self):
        """A folder captured before f0153453e447 holds a legacy release baseline: its reds read unknown,
        and unknown asks exactly as new does."""
        self.release({"test_a.py": {"status": "RED", "tests": 1,
                                    "attempts": [("script", 1, "", unittest_fail("test_x (__main__.K)"))]},
                      "test_b.py": GREEN}, baseline=self.baseline({}))
        code, recorded, asked = self.fire(["reviewed test_x"])
        self.assertEqual(asked.call_count, 1)
        self.assertEqual(self.journal()[0]["suite_counts"]["unknown_reds"], 1)

    def test_an_accepted_red_in_a_complete_capture_asks_nothing(self):
        """The typed-reason path is unchanged (AC7): it asks exactly when the state is not COMPLETE or
        a new or unknown red exists. A red the archived list names asks nothing."""
        self.release({"test_a.py": {"status": "RED", "tests": 1,
                                    "attempts": [("script", 1, "", unittest_fail("test_x (__main__.K)"))]},
                      "test_b.py": GREEN}, listed=self.listing("test_a.py::K.test_x"))
        code, recorded, asked = self.fire([])
        self.assertEqual(code, 7, "stopped after the yes")
        asked.assert_not_called()
        self.assertEqual(recorded[0]["suite_state"], sc.COMPLETE)
        self.assertEqual(self.journal()[0]["suite_counts"]["accepted_reds"], 1)
        self.assertEqual(self.journal()[0]["suite_counts"]["new_reds"], 0)


NESTED_SUITE = '''import json, os, sys, unittest
from pathlib import Path
sys.path.insert(0, {tests!r})
sys.path.insert(0, {tools!r})
import test_suite_evidence_folder as t

class Nested(unittest.TestCase):
    def test_a_build_inside_a_capture(self):
        work = Path(os.environ["FIXTURE_NESTED_WORK"])
        releases = work / "releases"
        releases.mkdir(parents=True)
        rf = t.load_release_folder()
        with t.stubbed_build(rf, work):
            code = rf.main(["--plan", "p", "--releases", str(releases), "--repo", str(work)])
        summary = json.loads((releases / "v1.2.3" / "suite-evidence.json").read_text())
        Path(os.environ["FIXTURE_NESTED_OUT"]).write_text(json.dumps(
            {{"code": code, "summary": summary}}))

if __name__ == "__main__": unittest.main()
'''


class S9NoRecursion(_Capture):
    """AC9 — no test starts a capture, and a capture never nests."""

    def test_the_release_folder_suite_never_starts_a_capture(self):
        import test_release_folder as trf
        self.assertIn("suite-evidence.json", trf.V198_ARTIFACTS)
        fake = self.tmp / "studio" / "vault" / "tools"
        fake.mkdir(parents=True)
        seen = self.tmp / "argv.json"
        (fake / "tropo-release-folder.py").write_text(
            f"import json, sys\nopen({str(seen)!r}, 'w').write(json.dumps(sys.argv[1:]))\n")
        trf.run_program(self.tmp / "studio", "--plan", "x", cwd=self.tmp)
        argv = json.loads(seen.read_text())
        self.assertEqual(argv[-3:], ["--no-suite-evidence", "--reason", "fixture"],
                         "a release-folder test build would start a full-suite capture")

    def test_an_outer_capture_over_a_nested_build_runs_one_sweep(self):
        from unittest import mock
        self.assertIsNone(os.environ.get(sc.NESTED_ENV),
                          "premise: no capture marker inherited from outside this suite "
                          "(f0153feaae2c); with one, the outer capture itself is skipped")
        out, work = self.tmp / "nested-out.json", self.tmp / "nested-work"
        root = make_root(self.tmp, {"test_ok.py": PASSING, "test_nested.py": NESTED_SUITE.format(
            tests=str(TESTS), tools=str(TOOLS))})
        with mock.patch.dict(os.environ, {"FIXTURE_NESTED_OUT": str(out),
                                          "FIXTURE_NESTED_WORK": str(work)}):
            summary, result = self.capture(root)
        self.assertEqual(result.state, sc.COMPLETE, sc.render_line(result))
        nested = json.loads(out.read_text())
        self.assertEqual(nested["code"], 0)
        self.assertEqual(nested["summary"]["state"], sc.SKIPPED,
                         "the nested build started a second sweep")
        self.assertEqual(nested["summary"]["reason"],
                         f"nested inside capture {summary['run']['capture_id']}")


if __name__ == "__main__":
    unittest.main()
