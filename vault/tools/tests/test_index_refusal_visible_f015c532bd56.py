"""f015c532bd56: a refused index rebuild is visible, and the snapshot reads only what it compares.

argus-a204 ruled items 1, 2, 4 and 5 of talos-t100's diagnosis (on the record). This module
carries their tests, one class per item as each is built:

    cd vault/tools && python3 -B -m unittest tests.test_index_refusal_visible_f015c532bd56 -v

WHAT TURNS EACH TEST RED (tests/mutate_index_refusal_visible_f015c532bd56.py):
  TheSnapshotReadsOnlyWhatItCompares -> the plan drops a symlink target (the compared blob is
      then read late, in a second batch), or widens back to every blob in HEAD.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


RI = _load("rebuild_index_f015c532bd56", TOOLS / "tropo-rebuild-index.py")


def _git_env() -> dict:
    """No GIT_* from the caller: a fixture must never reach the shared checkout's .git."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", HOME=env.get("HOME", "/tmp"))
    return env


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                           "-c", "commit.gpgsign=false", *args], cwd=str(root), env=_git_env(),
                          capture_output=True, text=True, stdin=subprocess.DEVNULL, check=True)
    return done.stdout


def _record(uid: str, body: str) -> str:
    return f"---\nuid: '{uid}'\ntype: note\ntitle: fixture {uid}\n---\n\n{body}\n"


class SnapshotFixture:
    """A throwaway git Studio: two sources, one of them edited after the commit; a third
    source that is a symlink to a tracked file that is not itself an input; and a large
    tracked file that is no input at all. Only the first three's committed blobs are compared."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="f015c532bd56-")).resolve()
        files = self.root / "vault" / "files"
        files.mkdir(parents=True)
        (self.root / "notes").mkdir()
        (files / "aaaa0001.md").write_text(_record("aaaa0001", "clean"), encoding="utf-8")
        (files / "aaaa0002.md").write_text(_record("aaaa0002", "as committed"), encoding="utf-8")
        (self.root / "notes" / "target.md").write_text(_record("aaaa0003", "the target"), encoding="utf-8")
        (files / "aaaa0003.md").symlink_to(Path("..") / ".." / "notes" / "target.md")
        (self.root / "notes" / "large.bin").write_bytes(b"x" * 200_000)
        _git(self.root, "init", "-q")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "fixture")
        (files / "aaaa0002.md").write_text(_record("aaaa0002", "edited after the commit"), encoding="utf-8")

    def head_oid(self, relative: str) -> str:
        return _git(self.root, "rev-parse", f"HEAD:{relative}").strip()

    def all_head_oids(self) -> set:
        return {line.split()[2] for line in _git(self.root, "ls-tree", "-r", "HEAD").splitlines()}

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


class TheSnapshotReadsOnlyWhatItCompares(unittest.TestCase):
    """Item 2 (argus-a204's condition): reading only the compared blobs changes how the snapshot
    is taken, never what it records. Measured on the primary at 5f87a6a71: 8,903 blobs and
    84.7 MB where every blob in HEAD was 25,956 and 1.46 GB, the snapshot identical."""

    def setUp(self):
        self.fx = SnapshotFixture()
        self.addCleanup(self.fx.close)

    def snapshot(self, *, widen: bool = False):
        """The snapshot, and every batch read it made. widen=True reads every blob in HEAD, as
        before item 2, which is the reference the recorded snapshot must equal."""
        real, calls = RI._read_git_blob_batch, []
        everything = self.fx.all_head_oids()

        def recording(vault_root, object_ids):
            requested = set(everything) if (widen and not calls) else set(object_ids)
            calls.append(requested)
            return real(vault_root, requested)

        RI._read_git_blob_batch = recording
        try:
            snapshot, reason = RI._capture_exact_derivation_snapshot(self.fx.root)
        finally:
            RI._read_git_blob_batch = real
        self.assertEqual(reason, "complete", "fixture premise: the snapshot completes")
        return snapshot, calls

    def test_one_read_of_exactly_the_compared_blobs(self):
        snapshot, calls = self.snapshot()
        compared = {self.fx.head_oid(p) for p in ("vault/files/aaaa0001.md", "vault/files/aaaa0002.md",
                                                  "vault/files/aaaa0003.md", "notes/target.md")}
        self.assertEqual(len(calls), 1, f"the planned read missed a compared blob: {len(calls)} reads")
        self.assertEqual(calls[0], compared)
        self.assertNotIn(self.fx.head_oid("notes/large.bin"), calls[0], "a blob no input compares was read")
        self.assertEqual([row[0] for row in snapshot["uncommitted_inputs"]], ["vault/files/aaaa0002.md"],
                         "fixture premise: the edited source is the one uncommitted input")

    def test_what_it_records_is_what_reading_everything_recorded(self):
        planned, _calls = self.snapshot()
        everything, calls = self.snapshot(widen=True)
        self.assertIn(self.fx.head_oid("notes/large.bin"), calls[0], "fixture premise: the reference read all")
        self.assertEqual(json.dumps(planned, sort_keys=True, default=list),
                         json.dumps(everything, sort_keys=True, default=list))

    def test_a_blob_the_plan_missed_is_read_late_never_taken_as_missing(self):
        """An input that became a symlink between the plan and its comparison: the plan has no
        target blob for it. The comparison reads it on demand, and the snapshot is the same."""
        reference, _calls = self.snapshot(widen=True)
        real_plan = RI._compared_head_oids
        target = self.fx.head_oid("notes/target.md")
        RI._compared_head_oids = lambda *args: real_plan(*args) - {target}
        try:
            missed, calls = self.snapshot()
        finally:
            RI._compared_head_oids = real_plan
        self.assertEqual([len(c) for c in calls][1:], [1], "fixture premise: one late read, of one blob")
        self.assertEqual(json.dumps(missed, sort_keys=True, default=list),
                         json.dumps(reference, sort_keys=True, default=list),
                         "a blob the plan missed changed what the snapshot records")


class EveryRefusalNamesItsCode(unittest.TestCase):
    """Item 4 (argus-a204's ruling, evt 1921): one enumeration of refusal reasons feeds the
    RESULT line and the tool-log end line. Every non-zero return in rebuild_index is preceded
    by _refused(code, detail), so a new refusal site without a code turns this red; and
    'other' may be the fallback of at most OTHER_CAP sites, so it cannot become the default."""

    OTHER_CAP = 2

    def refusal_sites(self):
        import ast
        tree = ast.parse((TOOLS / "tropo-rebuild-index.py").read_text(encoding="utf-8"))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "rebuild_index")
        sites = []
        for node in ast.walk(fn):
            for field in ("body", "orelse", "finalbody"):
                stmts = getattr(node, field, None)
                if not isinstance(stmts, list):
                    continue
                for index, statement in enumerate(stmts):
                    if (isinstance(statement, ast.Return) and isinstance(statement.value, ast.Constant)
                            and statement.value.value not in (0, None)):
                        before = stmts[index - 1] if index else None
                        call = (before.value if isinstance(before, ast.Expr)
                                and isinstance(before.value, ast.Call)
                                and getattr(before.value.func, "id", "") == "_refused" else None)
                        sites.append((statement.lineno, call))
        return sites

    def test_every_non_zero_return_is_preceded_by_a_code(self):
        sites = self.refusal_sites()
        self.assertGreaterEqual(len(sites), 19, "fixture premise: rebuild_index's refusal sites")
        self.assertEqual([line for line, call in sites if call is None], [],
                         "a refusal in rebuild_index returns without naming its code")

    def test_other_is_a_fallback_at_few_sites_and_every_code_is_declared(self):
        import ast
        sites = [call for _line, call in self.refusal_sites() if call is not None]
        codes = {node.value for call in sites for node in ast.walk(call.args[0])
                 if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        self.assertEqual(sorted(codes - set(RI.REFUSAL_CODES)), [], "a site uses an undeclared code")
        others = [call for call in sites if "other" in ast.unparse(call.args[0])]
        self.assertLessEqual(len(others), self.OTHER_CAP, f"'other' is the code at {len(others)} sites")
        from lib import tool_log
        for code in RI.REFUSAL_CODES:
            self.assertTrue(tool_log._SHAPES["reason"](code), f"{code!r} does not fit the log's shape")

    def test_the_snapshot_blockers_message_is_the_one_the_classifier_reads(self):
        """_snapshot_failure_code keys on the capture's one blockers message: reword it and
        this goes red, never a quiet move of every blocker into derivation-unreadable."""
        source = (TOOLS / "tropo-rebuild-index.py").read_text(encoding="utf-8")
        self.assertIn("'exact derivation manifest is incomplete; blocking paths '", source)
        self.assertEqual(RI._snapshot_failure_code(
            "exact derivation manifest is incomplete; blocking paths (land/revert/isolate first): x"),
            "inputs-incomplete")
        self.assertEqual(RI._snapshot_failure_code("cannot read committed derivation blobs: timed out"),
                         "derivation-unreadable")


class TheReasonReachesTheLog(unittest.TestCase):
    """Item 4's log half: `reason` is an optional key on a tool-log end line (v=1), written only
    in its shape, read by tool_log's reader, and counted by the report."""

    def setUp(self):
        from lib import tool_log, tool_run
        self.tl, self.tr = tool_log, tool_run
        self.tmp = Path(tempfile.mkdtemp(prefix="f015c532bd56-log-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {"TROPO_TELEMETRY_ROOT": str(self.tmp), "TROPO_ORIGIN": "test"}

    def call(self, reason=None, *, via_set_reason=False):
        call = os.urandom(16).hex()
        shard = self.tl.begin(call, str(TOOLS / "tropo-rebuild-index.py"), env=self.env)
        if via_set_reason:
            self.tr._REASON.clear()
            self.tr.set_reason(reason)
            reason = self.tr._REASON[0] if self.tr._REASON else None
        self.tl.end(shard, call, "failed", 1, 5, reason=reason)
        return call

    def ends(self):
        log = self.tl.read_log(self.tl.log_root(self.tmp, self.env))
        return {line["row"]["i"]: line["row"] for line in log["lines"] if line["row"]["k"] == "end"}

    def test_a_reason_is_written_and_read_back(self):
        call = self.call("derivation-moved", via_set_reason=True)
        ends = self.ends()
        self.assertIn(call, ends, "the end line that carried a reason was not written or not read")
        self.assertEqual(ends[call].get("reason"), "derivation-moved")

    def test_a_reason_outside_its_shape_leaves_the_end_line_standing(self):
        call = self.call("Free Text, not a code")
        ends = self.ends()
        self.assertIn(call, ends, "a bad reason cost the call its end line")
        self.assertNotIn("reason", ends[call])

    def test_the_next_call_does_not_inherit_a_reason(self):
        from unittest.mock import patch
        with patch.dict(os.environ, self.env):   # the begin line goes to this test's log, and
            self.tr.set_reason("derivation-moved")   # TROPO_TOOL_PARENT is restored after
            self.tr._begin(str(TOOLS / "tropo-rebuild-index.py"))
        self.assertEqual(self.tr._REASON, [], "a call began carrying the last call's reason")

    def test_an_end_line_without_a_reason_is_still_legal(self):
        call = self.call()
        self.assertNotIn("reason", self.ends()[call])


# The Studio a real full rebuild runs in: test_orient_adoption's BootFixture (tools, capsules, a
# studio identity, the audience authority, one full --apply). Loaded by path, never imported by
# name, so its own test classes are not collected here.
OA = _load("orient_adoption_fixture_f015c532bd56", TESTS / "test_orient_adoption.py")


class TheRebuildIndexesWhatItMissedAndSaysSoLast(OA.BootFixture):
    """Item 1 (argus-a204's ruling): a refused or late full --apply still indexes every missing
    source through freshen_one, keeps its exit code, and ends on one RESULT line printed after
    everything else. The exact-derivation guard is unchanged: it still refuses."""

    def plant(self, uid, *, extra=""):
        path = self.root / "vault" / "files" / f"{uid}.md"
        path.write_text(f"---\nuid: {uid}\ntitle: Planted after the rebuild\ntype: task\n"
                        f"status: active\nstate: active\nowner: sage\n{extra}---\nOn disk, not indexed.\n",
                        encoding="utf-8")
        return path

    def indexed(self, uid) -> bool:
        return any(json.loads(line).get("uid") == uid
                   for name in ("00-index.jsonl", "00-archive-index.jsonl")
                   for line in (self.root / "vault" / name).read_text().splitlines() if line.strip())

    def main(self, rebuild=None):
        """RI.main against the fixture in THIS process; `rebuild` stands in for rebuild_index."""
        import contextlib
        import io
        from unittest.mock import patch
        out, err = io.StringIO(), io.StringIO()
        argv = ["tropo-rebuild-index.py", "--vault-path", str(self.root), "--apply", "--skip-rehydrate"]
        patches = [patch.object(sys, "argv", argv)]
        if rebuild is not None:
            patches.append(patch.object(RI, "rebuild_index", rebuild))
        with contextlib.ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = RI.main()
        return code, out.getvalue(), err.getvalue()

    def test_the_finder_is_uid_exact_over_both_indexes(self):
        self.assertEqual(RI.unindexed_canonical_sources(self.root), [], "fixture premise: clean")
        self.plant("abcd0901")
        self.assertEqual(RI.unindexed_canonical_sources(self.root), [("abcd0901", "vault/files/abcd0901.md")])
        archived = self.plant("abcd0902", extra="").read_text().replace("state: active", "state: archived")
        (self.root / "vault/files/abcd0902.md").write_text(archived)
        self.command("tropo-rebuild-index.py", "--vault-path", str(self.root), "--apply", "--skip-rehydrate")
        self.assertTrue(self.indexed("abcd0902"), "fixture premise: the full rebuild indexed it")
        self.assertEqual(RI.unindexed_canonical_sources(self.root), [],
                         "a source in the archive index read as missing")

    def test_a_refused_rebuild_still_indexes_the_missing_source_and_keeps_its_exit(self):
        self.plant("abcd0903")

        def refused(*args, **kwargs):
            print("REFUSAL: exact derivation provenance is unavailable (fixture)", file=sys.stderr)
            RI._refused("derivation-moved", "exact derivation provenance is unavailable (fixture)")
            return 1

        code, out, err = self.main(refused)
        self.assertEqual(code, 1, "the missing-source pass changed the refusal's exit code")
        self.assertTrue(self.indexed("abcd0903"), "a refused rebuild left the missing source unindexed")
        last = out.rstrip("\n").splitlines()[-1]
        self.assertTrue(last.startswith("RESULT: full rebuild REFUSED (derivation-moved): exact derivation "
                                        "provenance is unavailable (fixture) (exit 1"), last)
        self.assertIn("indexed 1 missing source(s): abcd0903", last)
        self.assertIn("exit 1", last)
        self.assertIn("REFUSAL: exact derivation provenance is unavailable", err)

    def test_a_late_source_is_indexed_after_an_ok_rebuild(self):
        """R3: a file that lands after the rebuild's second fingerprint is left out of a run
        that exits 0; the missing-source pass indexes it the same run."""
        real = RI.rebuild_index

        def lands_late(*args, **kwargs):
            code = real(*args, **kwargs)
            self.plant("abcd0904")
            return code

        code, out, _err = self.main(lands_late)
        self.assertEqual(code, 0)
        self.assertTrue(self.indexed("abcd0904"))
        self.assertEqual(out.rstrip("\n").splitlines()[-1],
                         "RESULT: full rebuild OK; indexed 1 missing source(s): abcd0904; exit 0")

    def test_a_real_refusal_names_its_code_in_result_the_log_and_the_report(self):
        """End to end, the wrapped CLI: a tracked source deleted from the worktree is a blocking
        path, so the snapshot fails (inputs-incomplete) and the full rebuild refuses. RESULT
        names the code and the refusal's first line; the call's tool-log end line carries the
        same code; the report counts it."""
        import subprocess
        from unittest.mock import patch
        self.env = {k: v for k, v in self.env.items() if not k.startswith("GIT_")}
        for args in (("init", "-q"), ("config", "user.name", "Fixture"),
                     ("config", "user.email", "fixture@example.invalid"), ("add", "."),
                     ("commit", "-q", "-m", "fixture")):
            done = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True,
                                  env=self.env, stdin=subprocess.DEVNULL)
            self.assertEqual(0, done.returncode, done.stderr)
        self.work.unlink()                     # a tracked source, deleted and not committed
        telemetry = Path(tempfile.mkdtemp(prefix="f015c532bd56-telemetry-"))
        self.addCleanup(shutil.rmtree, telemetry, True)
        self.env.update(TROPO_TELEMETRY_ROOT=str(telemetry), TROPO_ORIGIN="test")
        done = self.command("tropo-rebuild-index.py", "--vault-path", str(self.root), "--apply",
                            "--skip-rehydrate", expected=1)
        last = done.stdout.rstrip("\n").splitlines()[-1]
        self.assertTrue(last.startswith("RESULT: full rebuild REFUSED (inputs-incomplete): "), last)
        self.assertIn("blocking paths", last)
        from lib import tool_log
        with patch.dict(os.environ, {"TROPO_TELEMETRY_ROOT": str(telemetry), "TROPO_ORIGIN": "test"}):
            log = tool_log.read_log(tool_log.log_root(self.root))
            drain = _load("drain_telemetry_f015c532bd56", TOOLS / "tropo-drain-tool-telemetry.py")
            report = drain.report(self.root, since="2000-01-01", until="2999-12-31")
        begins = {line["row"]["i"] for line in log["lines"]
                  if line["row"]["k"] == "begin" and line["row"]["tool"] == "tropo-rebuild-index.py"}
        reasons = [line["row"].get("reason") for line in log["lines"]
                   if line["row"]["k"] == "end" and line["row"]["i"] in begins]
        self.assertEqual(reasons, ["inputs-incomplete"], "the end line does not carry RESULT's code")
        self.assertEqual(report["tools"]["tropo-rebuild-index.py"]["reasons"], {"inputs-incomplete": 1})

    def test_a_leaked_test_plant_is_declined_never_indexed(self):
        import subprocess
        self.env = {k: v for k, v in self.env.items() if not k.startswith("GIT_")}
        for args in (("init", "-q"), ("config", "user.name", "Fixture"),
                     ("config", "user.email", "fixture@example.invalid"), ("add", "."),
                     ("commit", "-q", "-m", "fixture")):
            done = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True,
                                  env=self.env, stdin=subprocess.DEVNULL)
            self.assertEqual(0, done.returncode, done.stderr)
        self.plant("abcd0905", extra="tags: [test-fixture]\n")
        missing = RI._index_missing_sources(self.root)
        self.assertEqual(missing, {"indexed": [], "plants": ["abcd0905"], "failed": []})
        self.assertFalse(self.indexed("abcd0905"), "the missing-source pass indexed a leaked test plant")


if __name__ == "__main__":
    unittest.main()
