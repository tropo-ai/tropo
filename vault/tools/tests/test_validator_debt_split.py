#!/usr/bin/env python3
"""Validator findings split: durable and live counted apart (dev-spec f0152564d217).

V1..V8 map to the spec's acceptance criteria. Surrogate output and small surrogate
Studios; the real validator runs as a subprocess wherever a criterion is about what it
prints. Every validator run pins PYTHONHASHSEED: several sections print Python sets,
whose order otherwise differs run to run, so two runs of ONE program on ONE tree are not
byte-identical without it (measured on main, 2026-09-26).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
VALIDATOR = TOOLS / "tropo-validate.py"
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import studio_debt_classes as debt  # noqa: E402


def run_validator(root: Path, *flags: str) -> str:
    """The real validator over a surrogate Studio: stdout only (tracebacks go to stderr)."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}
    env.update(PYTHONHASHSEED="0", TROPO_ORIGIN="test",
               TROPO_TELEMETRY_ROOT=tempfile.mkdtemp(prefix="debt-split-telemetry-"))
    done = subprocess.run([sys.executable, "-B", str(VALIDATOR), "--vault-path", str(root), "--no-emit", *flags],
                          cwd=str(root), env=env, capture_output=True, text=True, timeout=600)
    return done.stdout


def surrogate_studio(root: Path) -> Path:
    """A small Studio the real validator can read: one mint-governed type (a §Template
    capsule) with its file indexed, three files with a duplicated top-level key (a durable
    class), and one v3 agent-memory surface within its bound."""
    (root / ".tropo").mkdir(parents=True)
    (root / "vault/files").mkdir(parents=True)
    (root / "vault/capsules").mkdir(parents=True)
    (root / "vault/capsules/tropo-note.capsule.md").write_text("# note\n\n## §Template\n\nbody\n")
    (root / "vault/files/aaaa0001.md").write_text("---\nuid: aaaa0001\ntype: note\ntitle: one\n---\nbody\n")
    for i in range(3):
        (root / f"vault/files/bbbb000{i}.md").write_text(
            f"---\nuid: bbbb000{i}\ntype: note\ntitle: a\ntitle: b\n---\nbody\n")
    rows = [{"uid": u, "type": "note", "title": "t", "path": f"vault/files/{u}.md"}
            for u in ("aaaa0001", "bbbb0000", "bbbb0001", "bbbb0002")]
    (root / "vault/00-index.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    memory = root / "agents/probe/.tropo-capsule/memory"
    memory.mkdir(parents=True)
    (memory / "agent-memory.md").write_text('---\nagent: probe\nspec_version: "3.0"\n---\n\n## §Top-of-Mind\n\n- one\n')
    return root


class V1DurableStable(unittest.TestCase):
    """AC1: two -v runs at one commit, between which only live inputs change, give the
    same durable total and per-class durable counts while the live total differs."""

    def test_live_inputs_move_live_and_nothing_durable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = surrogate_studio(Path(tmp) / "studio")
            before = run_validator(root, "-v")
            memory = root / "agents/probe/.tropo-capsule/memory/agent-memory.md"
            memory.write_text(memory.read_text() + ("x" * 80 + "\n") * 500)  # over the 32 KB bound
            index = root / "vault/00-index.jsonl"
            index.write_text("".join(line for line in index.read_text().splitlines(keepends=True)
                                     if "aaaa0001" not in line))  # the local index made stale
            after = run_validator(root, "-v")
        self.assertIn("--- Duplicate Top-Level YAML Keys", before, "the surrogate did not reach its durable class")
        self.assertGreater(debt.durable_total(before), 0, "a durable total of 0 cannot show stability")
        self.assertEqual(debt.durable_counts(before), debt.durable_counts(after))
        self.assertEqual(debt.durable_total(before), debt.durable_total(after))
        live_before, live_after = debt.kind_totals(before)["live"], debt.kind_totals(after)["live"]
        self.assertGreater(live_after, live_before, "the live perturbation must move the live total")
        moved = {k for k in set(debt.class_counts(before)) | set(debt.class_counts(after))
                 if debt.class_counts(before).get(k, 0) != debt.class_counts(after).get(k, 0)}
        self.assertEqual(moved, {"Agent-Memory Surface Bound Gate", "Mint Provenance Fail-Loud Floor"})


# One real summary line per DECLARED_TOTALS entry, as a real -v run printed it (main,
# 2026-09-26). Each is checked against the entry's source literal, so the example cannot
# drift from the validator without this suite saying so.
DECLARED_EXAMPLES = {
    "Spec Coverage Pairing": "[FAIL] 117 test-spec(s) checked; 20 pairing defect(s) detected",
    "test-spec.capsule v1.2 §Validation Checks":
        "[FAIL] 117 test-spec entries checked; 13 strict defect(s), 304 warning(s)",
    "meta_status M1/M2": "[FAIL] M2: 6 dev-spec entries resolve to lifecycle-N/A (no rollup match; "
                         "ERROR — ratcheted per v1.68 S1 post-explained-to-zero)",
    "Archived/Superseded Forward-Pointer Invariant":
        "[ERROR] 296 archived/superseded entry(ies) checked; 1 missing/broken forward-pointer(s)",
    "Undispositioned-Stale Backlog":
        "[ERROR] 1097 owned work-item(s) checked; 304 post-2026-06-28 undispositioned-stale (>45 days)",
}


class V3DeclaredTotals(unittest.TestCase):
    """AC3: a summary-only class counts the number its summary line states."""

    def test_every_declared_total_is_read_from_its_line_and_moves_by_one(self):
        self.assertEqual(set(DECLARED_EXAMPLES), set(debt.DECLARED_TOTALS),
                         "every declared entry needs a real example line here")
        for key, line in DECLARED_EXAMPLES.items():
            with self.subTest(key=key):
                pattern, _literal = debt.DECLARED_TOTALS[key]
                stated = int(re.search(pattern, line).group(1))
                output = f"--- {key} (tag) ---\n{line}\n"
                self.assertEqual(debt.class_counts(output)[key], stated)
                bumped = re.sub(pattern, lambda m: m.group(0).replace(m.group(1), str(stated + 1), 1), line)
                self.assertNotEqual(bumped, line)
                self.assertEqual(debt.class_counts(f"--- {key} (tag) ---\n{bumped}\n")[key], stated + 1)

    def test_the_304_line_counts_304_not_1(self):
        key = "Undispositioned-Stale Backlog"
        output = f"--- {key} (ADR-047 C2) ---\n{DECLARED_EXAMPLES[key]}\n"
        self.assertEqual(debt.class_counts(output)[key], 304)
        self.assertEqual(debt.kind_totals(output)["clock"], 304)

    def test_several_summary_lines_in_one_class_are_summed(self):
        key = "meta_status M1/M2"
        lines = [DECLARED_EXAMPLES[key].replace("6 dev-spec", f"{n} {t}") for n, t in ((6, "dev-spec"), (2, "task"))]
        self.assertEqual(debt.class_counts(f"--- {key} ---\n" + "\n".join(lines) + "\n")[key], 8)

    def test_each_pattern_is_bound_to_a_literal_in_the_validator_source(self):
        source = VALIDATOR.read_text(encoding="utf-8")
        for key, (pattern, literal) in debt.DECLARED_TOTALS.items():
            with self.subTest(key=key):
                self.assertIn(literal, source, f"{key}: its summary was reworded; update the entry")
                self.assertIn(literal, DECLARED_EXAMPLES[key])
                self.assertRegex(DECLARED_EXAMPLES[key], pattern)

    def test_details_win_over_the_declared_total(self):
        key = "Spec Coverage Pairing"
        output = (f"--- {key} ---\n{DECLARED_EXAMPLES[key]}\n"
                  + "".join(f"  [FAIL] spec {i} unpaired\n" for i in range(3)))
        self.assertEqual(debt.class_counts(output)[key], 3)


import contextlib  # noqa: E402
import io  # noqa: E402

import test_post_migration_release_clean as step0a  # noqa: E402

K = "UID Consistency"  # a real durable heading; val-misclassify marks it live and must redden V4


def fail_lines(output: str) -> int:
    """What the validator's Summary counts: every printed [FAIL]/[ERROR] line."""
    return sum(1 for line in output.splitlines() if line.lstrip().startswith(("[FAIL]", "[ERROR]")))


def run_quiet(fn, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*args, **kwargs)
    return rc, buf.getvalue()


class V4HidingIsNotProgress(unittest.TestCase):
    """AC4: an incomplete measurement is never a cure, and a real cure is."""

    OTHER = "--- Duplicate Top-Level YAML Keys (v1.29) ---\n[FAIL] 2 with duplicate keys\n  [FAIL] a\n  [FAIL] b\n"
    BASELINE = {"durable": 5, "durable_classes": {K: 3, "Duplicate Top-Level YAML Keys": 2},
                "failed": 9, "classes": {}, "recorded_at": "2026-09-26"}

    def record(self, output, *argv):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "baseline.json"
            path.write_text(json.dumps(self.BASELINE))
            rc, printed = run_quiet(step0a.record_baseline, list(argv), output=output, path=path)
            return rc, printed, json.loads(path.read_text())

    def test_a_present_section_with_no_failure_is_a_cure(self):
        output = f"--- {K} ---\n[PASS] 10 vault UIDs verified\n" + self.OTHER
        self.assertIn(K, debt.sections_seen(output))
        self.assertEqual(debt.durable_counts(output)[K], 0)
        rc, printed, data = self.record(output, "--reason", "UID Consistency cured", "--by", "test")
        self.assertEqual(rc, 0, printed)
        self.assertEqual(data["durable"], 2)  # lowered by K's 3
        self.assertEqual(data["durable_classes"][K], 0)
        self.assertNotIn("attempts", data)

    def test_an_absent_section_keeps_the_ceiling_and_records_the_attempt(self):
        rc, printed, data = self.record(self.OTHER, "--reason", "should not count", "--by", "test")
        self.assertEqual(rc, 0, printed)
        self.assertEqual(data["durable"], 5)
        self.assertEqual(data["durable_classes"], self.BASELINE["durable_classes"])
        self.assertEqual(len(data["attempts"]), 1)
        self.assertIn(K, " ".join(data["attempts"][0]["warnings"]))
        self.assertIn("did not run", " ".join(data["attempts"][0]["warnings"]))
        self.assertIn("WARNING", printed)

    def test_a_crashed_section_keeps_the_ceiling_and_names_the_crash(self):
        output = f"--- {K} ---\n[FAIL] uid-consistency check CRASHED: boom\n" + self.OTHER
        rc, printed, data = self.record(output, "--reason", "should not count", "--by", "test")
        self.assertEqual(rc, 0, printed)
        self.assertEqual(data["durable"], 5)
        self.assertIn("CRASHED", " ".join(data["attempts"][0]["warnings"]))
        self.assertIn(K, " ".join(data["attempts"][0]["warnings"]))

    def test_a_complete_record_without_a_reason_writes_nothing(self):
        output = f"--- {K} ---\n[PASS] ok\n" + self.OTHER
        rc, printed, data = self.record(output)
        self.assertEqual(rc, 2, printed)
        self.assertEqual(data, self.BASELINE)
        self.assertIn("--record --reason", printed)

    def test_a_raise_needs_by_and_a_reason_naming_the_grown_class(self):
        output = f"--- {K} ---\n[FAIL] 4\n  [FAIL] u1\n  [FAIL] u2\n  [FAIL] u3\n  [FAIL] u4\n" + self.OTHER
        rc, printed, data = self.record(output, "--reason", "vague")
        self.assertEqual((rc, data), (2, self.BASELINE), printed)
        rc, printed, data = self.record(output, "--reason", "vague", "--by", "test")
        self.assertEqual((rc, data), (2, self.BASELINE), printed)
        rc, printed, data = self.record(output, "--reason", f"{K} grew by one (new record)", "--by", "test")
        self.assertEqual(rc, 0, printed)
        self.assertEqual(data["durable"], 6)

    def test_the_known_durable_class_stays_durable(self):
        self.assertNotIn(K, debt.LIVE_CLASSES)
        self.assertNotIn(K, debt.CLOCK_CLASSES)
        output = f"--- {K} ---\n[FAIL] 1\n  [FAIL] u1\n"
        self.assertEqual(debt.durable_counts(output), {K: 1})

    def test_every_live_and_clock_entry_names_a_real_heading_with_a_reason(self):
        source = VALIDATOR.read_text(encoding="utf-8")
        headings = {debt.class_key(h) for h in re.findall(r"--- (.+?) ---", source)}
        for table in (debt.LIVE_CLASSES, debt.CLOCK_CLASSES):
            for key, reason in table.items():
                with self.subTest(key=key):
                    self.assertIn(key, headings, f"{key!r} is not a heading the validator prints")
                    self.assertTrue(reason.strip(), f"{key!r} has no reason")


class V5GateOnDurable(unittest.TestCase):
    """AC5: Step 0a gates on durable only, on BOTH of debt_verdict's inputs."""

    LIVE = "Agent-Memory Surface Bound Gate"
    DURABLE = "--- Duplicate Top-Level YAML Keys (v1.29) ---\n[FAIL] 2 dup\n  [FAIL] a\n  [FAIL] b\n"

    def gate(self, output, **baseline):
        record = {"durable": 2, "durable_classes": {"Duplicate Top-Level YAML Keys": 2},
                  "live": {self.LIVE: 0}, "clock": {}, "recorded_at": "2026-09-26"}
        record.update(baseline)
        return run_quiet(step0a.durable_gate, output, fail_lines(output), record)

    def test_a_curated_live_class_that_grows_passes_as_live_growth(self):
        output = self.DURABLE + f"--- {self.LIVE} (v1.79) ---\n[ERROR] 1 surface over bound\n  [ERROR] probe: 40KB\n"
        rc, printed = self.gate(output, gating_classes={self.LIVE: "a harm"})
        self.assertEqual(rc, 0, printed)
        self.assertIn("never gates", printed)
        self.assertNotIn("gating classes", printed)

    def test_the_excused_list_mode_passes_live_and_clock_growth(self):
        output = (self.DURABLE + f"--- {self.LIVE} ---\n[ERROR] 1\n  [ERROR] probe\n"
                  + DECLARED_EXAMPLES["Undispositioned-Stale Backlog"].join(
                      ["--- Undispositioned-Stale Backlog ---\n", "\n"]))
        rc, printed = self.gate(output, non_gating_classes=[])
        self.assertEqual(rc, 0, printed)

    def test_a_gating_durable_class_that_grows_fails_with_the_gating_reason(self):
        output = "--- Duplicate Top-Level YAML Keys ---\n[FAIL] 3\n  [FAIL] a\n  [FAIL] b\n  [FAIL] c\n"
        rc, printed = self.gate(output, gating_classes={"Duplicate Top-Level YAML Keys": "a harm"})
        self.assertEqual(rc, 1, printed)
        self.assertIn("new finding(s) in gating classes", printed)

    def test_the_build_still_reads_a_clear_receipt_from_the_durable_gate(self):
        """Who else reads this output: the release build's Step 0a parses `Result: N passed,
        M failed` from the ratchet, and a receipt without it is not clear, so the build
        refuses. The regex is read from the build's own source, so drift on either side
        fails here rather than at the first real build."""
        source = (TOOLS / "tropo-build-release.py").read_text(encoding="utf-8")
        literal = re.search(r"r'(Result:[^']*)'", source)
        self.assertIsNotNone(literal, "the build no longer parses a Result line; re-read the seam")
        output = self.DURABLE + "Summary: 7 passed, 3 failed, 0 warnings\n"
        rc, printed = self.gate(output)
        self.assertEqual(rc, 0, printed)
        match = re.search(literal.group(1), printed)
        self.assertIsNotNone(match, printed)
        self.assertEqual(match.groups(), ("7", "3"))

    def test_durable_growth_in_a_non_gating_class_above_the_ceiling_fails(self):
        output = "--- Duplicate Top-Level YAML Keys ---\n[FAIL] 3\n  [FAIL] a\n  [FAIL] b\n  [FAIL] c\n"
        rc, printed = self.gate(output, gating_classes={K: "a harm"})
        self.assertEqual(rc, 1, printed)
        self.assertIn("studio debt UP 1", printed)


import importlib.util  # noqa: E402

#: One recorded pair on one surrogate Studio (the V6 surrogate: a dead member_of, twelve
#: duplicate-key notes, one mint-governed type), plain, PYTHONHASHSEED=0, surrogate paths
#: replaced by placeholders: BEFORE from main's validator at 963ee878b, AFTER from this
#: change's. A recorded pair on purpose (the spec's AC6): a live "main" stops existing the
#: moment this lands, so a live comparison would become the new program against itself.
FIXTURES = TESTS / "fixtures" / "validator-debt-split"
BEFORE = FIXTURES / "plain-main-963ee878b.txt"
AFTER = FIXTURES / "plain-debt-split.txt"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _section(output: str, key: str) -> list[str]:
    lines, inside = [], False
    for line in output.splitlines():
        if line.startswith("--- "):
            inside = line.startswith(f"--- {key}")
            continue
        if inside:
            lines.append(line)
    return lines


class V2FullLists(unittest.TestCase):
    """AC2: the print caps no longer hide debt; plain output is unchanged but for the Debt line.

    What this does NOT prove: that the 114 converted sites print exactly what they printed
    before on EVERY tree. That was proven once at conversion, by the codemod's inverse
    transform reproducing the original AST, and by one real-tree run whose plain stdout was
    byte-identical to main's (receipts in the build record).
    """

    KEY = "Duplicate Top-Level YAML Keys"

    def studio(self, root: Path, n: int) -> Path:
        (root / ".tropo").mkdir(parents=True)
        (root / "vault/files").mkdir(parents=True)
        for i in range(n):
            (root / f"vault/files/dddd{i:04d}.md").write_text(
                f"---\nuid: dddd{i:04d}\ntitle: a\ntitle: b\n---\nbody\n")
        return root

    def test_fifteen_findings_ten_in_plain_all_fifteen_under_v(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.studio(Path(tmp) / "studio", 15)
            plain, full = run_validator(root), run_validator(root, "-v")
            (root / "vault/files/dddd0000.md").write_text("---\nuid: dddd0000\ntitle: a\n---\nbody\n")
            cured = run_validator(root, "-v")
        plain_lines, full_lines = _section(plain, self.KEY), _section(full, self.KEY)
        plain_details = [l for l in plain_lines if l.startswith("  [FAIL]")]
        full_details = [l for l in full_lines if l.startswith("  [FAIL]")]
        self.assertEqual(len(plain_details), 10)
        self.assertIn("  ... and 5 more", plain_lines)
        self.assertEqual(len(full_details), 15)
        self.assertFalse([l for l in full_lines if "... and" in l], "-v must not claim a cut")
        self.assertTrue(set(full_details) - set(plain_details), "-v must show a finding plain omits")
        self.assertEqual(debt.durable_counts(full)[self.KEY], 15)
        self.assertEqual(debt.durable_counts(cured)[self.KEY], 14)

    def test_the_v_summary_counts_every_printed_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.studio(Path(tmp) / "studio", 15)
            plain, full = run_validator(root), run_validator(root, "-v")
        plain_failed, full_failed = step0a.summary_counts(plain)[1], step0a.summary_counts(full)[1]
        self.assertEqual(full_failed - plain_failed, 5)
        self.assertEqual(full_failed, fail_lines(full))

    def test_plain_output_is_main_plus_exactly_the_debt_line(self):
        before = BEFORE.read_text(encoding="utf-8").splitlines(keepends=True)
        after = AFTER.read_text(encoding="utf-8").splitlines(keepends=True)
        self.assertEqual(len([l for l in after if l.startswith("Debt: ")]), 1)
        self.assertEqual([l for l in after if not l.startswith("Debt: ")], before)


class V6ReadersUnchanged(unittest.TestCase):
    """AC6: on one recorded before/after pair, every reader of the output reads the same."""

    def setUp(self):
        self.before = BEFORE.read_text(encoding="utf-8")
        self.after = AFTER.read_text(encoding="utf-8")

    def test_the_summary_line_is_byte_identical(self):
        summary = [l for l in self.before.splitlines() if l.startswith("Summary:")]
        self.assertEqual(len(summary), 1)
        self.assertEqual(summary, [l for l in self.after.splitlines() if l.startswith("Summary:")])

    def test_tropo_test_reads_the_same(self):
        reader = _load("_debt_split_tropo_test", TOOLS / "tropo-test.py")
        parsed = reader.parse_validator_output(self.after)
        self.assertEqual(reader.parse_validator_output(self.before), parsed)
        self.assertEqual(parsed["uid_cross_references"], "FAIL", "the pair must exercise the xref reader")
        self.assertIn("_error_lines_promoted", reader.parse_validator_output(
            re.sub(r"\d+ failed", "0 failed", self.after)), "the [ERROR] promotion must see the pair's lines")
        self.assertEqual(reader.SUMMARY_RE.search(self.before).groups(), reader.SUMMARY_RE.search(self.after).groups())
        self.assertEqual(reader.UID_XREF_SECTION_RE.search(self.before).group(1),
                         reader.UID_XREF_SECTION_RE.search(self.after).group(1))

    def test_disposition_reads_the_same_summary(self):
        # tropo-disposition.py: the FIRST stdout line starting 'Summary', then '(\d+) failed'.
        self.assertIn("l.startswith('Summary')", (TOOLS / "tropo-disposition.py").read_text(encoding="utf-8"))
        pick = lambda out: next(l for l in out.splitlines() if l.startswith("Summary"))  # noqa: E731
        self.assertEqual(pick(self.before), pick(self.after))
        self.assertEqual(re.search(r"(\d+) failed", pick(self.before)).group(1),
                         re.search(r"(\d+) failed", pick(self.after)).group(1))

    def test_rebuild_vault_reads_the_same_summary(self):
        # tropo-rebuild-vault.py: the LAST stdout line starting 'Summary:' (a reverse scan).
        source = (TOOLS / "tropo-rebuild-vault.py").read_text(encoding="utf-8")
        self.assertIn("validate_result.stdout.splitlines()[::-1]", source)
        self.assertIn("line.startswith('Summary:')", source)
        pick = lambda out: next(l for l in out.splitlines()[::-1] if l.startswith("Summary:"))  # noqa: E731
        self.assertEqual(pick(self.before), pick(self.after))

    def test_check_seam_rule_amendment_sees_no_change(self):
        reader = _load("_debt_split_seam_rule", TESTS / "check_seam_rule_amendment.py")
        reader.BEFORE, reader.AFTER = BEFORE, AFTER
        self.assertTrue(run_quiet(reader.ac4)[0])

    def test_the_enumerable_rule_holds_on_both(self):
        reader = _load("_debt_split_enumerable", TESTS / "test_debt_enumerable_v191.py")
        for output in (self.before, self.after):
            counted = int(reader._SUMMARY.search(output).group(2))
            self.assertEqual(counted, sum(1 for l in output.splitlines() if reader._FAIL_LINE_FUNC(l)))

    def test_harness_l2_reads_the_same(self):
        source = (ROOT / ".tropo" / "scripts" / "test-harness-l2.py").read_text(encoding="utf-8")
        self.assertIn("stdout_lines[-5:]", source)
        self.assertIn("'[FAIL]' in l", source)
        before, after = self.before.strip().splitlines(), self.after.strip().splitlines()
        self.assertEqual([l for l in before if "[FAIL]" in l], [l for l in after if "[FAIL]" in l])
        self.assertTrue(any(l.startswith("Summary:") for l in after[-5:]))

    def test_the_debt_line_carries_no_bracket_token(self):
        recorded = [l for l in self.after.splitlines() if l.startswith("Debt: ")]
        with tempfile.TemporaryDirectory() as tmp:
            live = [l for l in run_validator(surrogate_studio(Path(tmp) / "studio"), "-v").splitlines()
                    if l.startswith("Debt: ")]
        self.assertEqual((len(recorded), len(live)), (1, 1))
        for line in recorded + live:
            for token in ("[FAIL]", "[ERROR]", "[WARN]"):
                self.assertNotIn(token, line)


class V8IdentityReplacement(unittest.TestCase):
    """AC8: same count, different defect, named."""

    A = "  [FAIL] vault/files/aaaa0001.md — cause one"
    B = "  [FAIL] vault/files/bbbb0001.md — cause two"
    C = "  [FAIL] vault/files/cccc0001.md — cause three"
    HEAD = f"--- {K} ---\n[FAIL] 2 defects\n"

    def test_a_cure_and_a_new_defect_in_one_class_are_two_events(self):
        recorded = self.HEAD + self.A + "\n" + self.B + "\n"
        later = self.HEAD + self.B + "\n" + self.C + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "baseline.json"
            path.write_text("{}")
            rc, printed = run_quiet(step0a.record_baseline, ["--reason", "first", "--by", "test"],
                                    output=recorded, path=path)
            self.assertEqual(rc, 0, printed)
            baseline = json.loads(path.read_text())
        self.assertEqual(baseline["durable_findings"][K], [self.A.strip(), self.B.strip()])
        self.assertEqual(debt.durable_counts(later), {K: 2})
        moved = debt.durable_delta(baseline["durable_findings"], debt.durable_findings(later))
        self.assertEqual(moved, {K: ([self.C.strip()], [self.A.strip()])})
        line = debt.debt_line(later, baseline, verbose=True)
        self.assertIn(f"{K}: 1 in, 1 out", line)
        self.assertIn("ceiling 2: unchanged", line)

    def test_an_identity_does_not_move_with_the_checkout(self):
        """A few checks print absolute paths (Po Map Render Freshness does). The same finding
        read from two clones at two paths is one finding, and no path reaches the record."""
        finding = "  [FAIL] {root}/boards/po/studio-map.html is stale: rendered from abc, {root}/docs/map.md is now def\n"
        one = self.HEAD + finding.format(root="/one/checkout")
        two = self.HEAD + finding.format(root="/another/clone")
        first = debt.durable_findings(one, "/one/checkout")
        self.assertEqual(first, debt.durable_findings(two, "/another/clone"))
        self.assertNotIn("/one/checkout", first[K][0])
        self.assertEqual(debt.durable_delta(first, debt.durable_findings(two, "/another/clone")), {})


if __name__ == "__main__":
    unittest.main()
