#!/usr/bin/env python3
"""Compact-Continue harness surfaces — AC7/AC8 (d5f8fe55 / 408c158c).

One trigger, copied exactly, on every surface a compacted session can land on.
Wording drift is the failure mode: a harness whose copy says something slightly
different sends that agent down a different path, and the difference between
"Continue" and "activate" is a phantom generation.

AC12 (live per-harness compaction encounters) is a manual walk and is not
claimed here. What this file proves about unavailable harnesses is exactly what
fixtures can prove: the adapter file exists, parses, targets the documented hook
contract, and carries the canonical line.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
TOOL = TOOLS / "tropo-compact-continue.py"
if str(TOOLS) not in sys.path:
    # exec_module below loads tropo-validate.py in-process; it inherits THIS
    # sys.path, not its own directory, and it does `from lib...` at top level
    # since 2026-08-31. (suite-health 2026-09-03)
    sys.path.insert(0, str(TOOLS))

SPEC = importlib.util.spec_from_file_location("tropo_compact_continue_surfaces", TOOL)
CC = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = CC
SPEC.loader.exec_module(CC)

VALIDATOR_SPEC = importlib.util.spec_from_file_location(
    "tropo_validate_for_triggers", TOOLS / "tropo-validate.py"
)
VALIDATOR = importlib.util.module_from_spec(VALIDATOR_SPEC)
assert VALIDATOR_SPEC.loader is not None
sys.modules[VALIDATOR_SPEC.name] = VALIDATOR
VALIDATOR_SPEC.loader.exec_module(VALIDATOR)

RETIREMENT_CANONICAL = ROOT / "vault" / "playbooks" / "e2c7d185.md"
RETIREMENT_POINTER = ROOT / ".tropo" / "playbooks" / "agent-retire.playbook.md"


def normalize(text: str) -> str:
    return VALIDATOR._normalize_trigger_text(text)


class TriggerMatrixTests(unittest.TestCase):
    """AC7 — Claude, Cursor, Codex, Gemini, and manual entry all carry it."""

    def test_every_declared_surface_exists_and_carries_the_exact_trigger(self):
        wanted = normalize(CC.TRIGGER_LINE)
        missing, drifted = [], []
        for rel in sorted(CC.TRIGGER_SURFACES):
            path = ROOT / rel
            if not path.is_file():
                missing.append(rel)
                continue
            if wanted not in normalize(path.read_text(encoding="utf-8", errors="replace")):
                drifted.append(rel)
        self.assertEqual(missing, [], f"declared surfaces absent: {missing}")
        self.assertEqual(drifted, [], f"surfaces without the exact trigger: {drifted}")

    def test_the_matrix_covers_every_harness_the_spec_names(self):
        """A harness missing from the manifest is invisible to the gate."""
        surfaces = set(CC.TRIGGER_SURFACES)
        for expected in (
            "CLAUDE.md",                                    # Claude + Cursor root
            "AGENTS.md",                                    # Codex + Cursor root
            "START-TROPO.md",                               # universal manual entry
            "GEMINI.md",                                    # Gemini native
            ".claude/settings.json",                        # Claude hook adapter
            ".gemini/settings.json",                        # Gemini hook adapter
            "vault/templates/root-docs/CLAUDE.md",
            "vault/templates/root-docs/AGENTS.md",
            "vault/templates/root-docs/START-TROPO.md",
            "vault/templates/root-docs/GEMINI.md",
            "vault/templates/ide-configs/.cursorrules",
            "vault/templates/harness-configs/.claude/settings.json",
            "vault/templates/harness-configs/.gemini/settings.json",
        ):
            self.assertIn(expected, surfaces)

    def test_hook_adapters_parse_and_target_a_compaction_event(self):
        """Fixture-honest: JSON adapters are checked as config, not as live runs."""
        for rel, matcher in (
            (".claude/settings.json", "compact"),
            ("vault/templates/harness-configs/.claude/settings.json", "compact"),
            (".gemini/settings.json", "compress"),
            ("vault/templates/harness-configs/.gemini/settings.json", "compress"),
        ):
            with self.subTest(surface=rel):
                payload = json.loads((ROOT / rel).read_text(encoding="utf-8"))
                entries = payload.get("hooks", {}).get("SessionStart", [])
                self.assertTrue(entries, f"{rel} declares no SessionStart hook")
                matchers = [str(entry.get("matcher", "")) for entry in entries]
                self.assertIn(
                    matcher,
                    matchers,
                    f"{rel} has no {matcher!r} matcher; it would not fire after "
                    f"a compaction",
                )

    def test_no_adapter_infers_a_slug_or_runs_born(self):
        """Adapters inject a line. They never act on the agent's behalf."""
        for rel, declaration in CC.TRIGGER_SURFACES.items():
            kind = declaration if isinstance(declaration, str) else declaration["kind"]
            if kind != "json":
                continue
            with self.subTest(surface=rel):
                text = (ROOT / rel).read_text(encoding="utf-8")
                self.assertNotIn("lineage.py born", text)
                self.assertNotIn("--agent talos", text, "an adapter hardcoded a slug")
                self.assertIn("<slug>", text, "the injected line lost its placeholder")

    def test_wording_drift_on_any_surface_turns_the_gate_red(self):
        """Mutation: the check must fail when a copy is reworded."""
        findings, checked, defects = VALIDATOR.check_compact_continue_trigger_copy(ROOT)
        self.assertEqual(defects, 0, f"live tree is not clean: {findings}")
        self.assertGreaterEqual(checked, len(CC.TRIGGER_SURFACES))

        target = ROOT / "vault" / "templates" / "root-docs" / "GEMINI.md"
        original = target.read_bytes()
        try:
            target.write_text(
                target.read_text(encoding="utf-8").replace(
                    "never run `born`", "you may run `born`"
                ),
                encoding="utf-8",
            )
            _, _, mutated_defects = VALIDATOR.check_compact_continue_trigger_copy(ROOT)
        finally:
            target.write_bytes(original)
        self.assertGreater(
            mutated_defects,
            0,
            "rewording a shipped trigger copy did not fail the gate",
        )

        _, _, restored = VALIDATOR.check_compact_continue_trigger_copy(ROOT)
        self.assertEqual(restored, 0, "the mutation was not restored")

    def test_a_surface_that_disappears_turns_the_gate_red(self):
        """Mutation: deleting a declared surface is a defect, not a silent pass."""
        target = ROOT / "vault" / "templates" / "root-docs" / "GEMINI.md"
        original = target.read_bytes()
        try:
            target.unlink()
            _, _, defects = VALIDATOR.check_compact_continue_trigger_copy(ROOT)
        finally:
            target.write_bytes(original)
        self.assertGreater(defects, 0, "a missing declared surface passed the gate")


class CustomerTriggerScopeTests(unittest.TestCase):
    """Only declared local derivations/config are optional in a recipient box."""
    OPTIONAL = {'.codex/hooks.json', '.tropo/boot-digest.md', '.tropo/boot-fast-path.md'}
    RELOCATIONS = {
        'vault/templates/root-docs/CLAUDE.md': 'CLAUDE.md',
        'vault/templates/root-docs/AGENTS.md': 'AGENTS.md',
        'vault/templates/root-docs/START-TROPO.md': 'START-TROPO.md',
        'vault/templates/root-docs/GEMINI.md': 'GEMINI.md',
        'vault/templates/ide-configs/.cursorrules': '.cursorrules',
        'vault/templates/harness-configs/.claude/settings.json': '.claude/settings.json',
        'vault/templates/harness-configs/.gemini/settings.json': '.gemini/settings.json',
    }

    def box(self):
        import tempfile, shutil
        temp = tempfile.TemporaryDirectory(prefix='cc-customer-trigger-')
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        tool = root / 'vault/tools/tropo-compact-continue.py'
        tool.parent.mkdir(parents=True)
        shutil.copy2(TOOL, tool)
        for rel in CC.TRIGGER_SURFACES:
            if rel in self.OPTIONAL:
                continue
            destination = root / self.RELOCATIONS.get(rel, rel)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, destination)
        (root / '.tropo/update-source.json').write_text('{}')
        return root

    def source_tree(self):
        """The source Studio's shape (f01505ef93d0 C2): no .tropo/update-source.json, every
        declaration at its own path, the three optional surfaces absent."""
        root = self.box()
        (root / '.tropo/update-source.json').unlink()
        import shutil
        for rel in self.RELOCATIONS:
            destination = root / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, destination)
        return root

    def check(self, root, customer=True):
        return VALIDATOR.check_compact_continue_trigger_copy(root, customer_mode=customer)

    def test_customer_file_set_has_no_false_missing_surface_or_delivery_claim(self):
        root = self.box()
        findings, checked, defects = self.check(root)
        self.assertEqual(defects, 0, findings)
        self.assertGreater(checked, 0)
        self.assertEqual(len(findings), 3)
        # f01505ef93d0 C2's exact line per surface (ruling f015259786f4 item 1): each names its own
        # reason and keeps its "no ... delivery claimed" disclaimer.
        derivation = ('absent by design: the build excludes per-Studio boot derivations '
                      '(PER_STUDIO_BOOT_DERIVATIONS); no trigger delivery claimed')
        self.assertEqual(sorted(findings), sorted([
            f'[INFO] .tropo/boot-digest.md — {derivation}',
            f'[INFO] .tropo/boot-fast-path.md — {derivation}',
            '[INFO] .codex/hooks.json — installed Studio config, not shipped; Codex reads the '
            'trigger from AGENTS.md; no hook delivery claimed',
        ]))
        declared = {rel for rel, value in CC.TRIGGER_SURFACES.items() if isinstance(value, dict)}
        self.assertEqual(declared, self.OPTIONAL)

    def test_same_missing_local_surfaces_still_fail_source_mode(self):
        # f01505ef93d0 C2: moved to a tree that is not a recipient package; the assertion stands.
        findings, _, defects = self.check(self.source_tree(), customer=False)
        self.assertEqual(defects, 3, findings)
        for rel in self.OPTIONAL:
            self.assertTrue(any(line.startswith('[FAIL]') and rel in line for line in findings))

    def test_plain_run_on_a_recipient_box_skips_the_three_out_loud(self):
        # f01505ef93d0 C2: no flag; .tropo/update-source.json alone makes the tree a recipient.
        findings, _, defects = self.check(self.box(), customer=False)
        self.assertEqual(defects, 0, findings)
        self.assertEqual([line for line in findings if line.startswith('[FAIL]')], [])
        self.assertEqual(len(findings), 3, findings)
        for rel in self.OPTIONAL:
            self.assertTrue(any(line.startswith(f'[INFO] {rel} ') for line in findings), findings)

    def test_every_required_shipped_endpoint_removal_and_drift_still_fail(self):
        root = self.box()
        paths = {self.RELOCATIONS.get(rel, rel) for rel in CC.TRIGGER_SURFACES if rel not in self.OPTIONAL}
        for rel in sorted(paths):
            path = root / rel
            original = path.read_bytes()
            with self.subTest(surface=rel, fault='missing'):
                path.rename(path.with_name(path.name+'.saved'))
                self.assertGreater(self.check(root)[2], 0)
                path.with_name(path.name+'.saved').rename(path)
            with self.subTest(surface=rel, fault='drift'):
                path.write_text('Reworded trigger; no canonical copy.\n')
                self.assertGreater(self.check(root)[2], 0)
                path.write_bytes(original)
        self.assertEqual(self.check(root)[2], 0)

    def test_installed_optional_config_and_derivations_are_checked_not_ignored(self):
        root = self.box()
        for rel in sorted(self.OPTIONAL):
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((ROOT / rel).read_bytes())
            self.assertEqual(self.check(root)[2], 0)
            path.write_text('Changed installed trigger.\n')
            findings, _, defects = self.check(root)
            self.assertGreater(defects, 0)
            self.assertTrue(any(rel in line and line.startswith('[FAIL]') for line in findings))
            path.write_bytes((ROOT / rel).read_bytes())
        self.assertEqual(self.check(root)[2], 0)

    def test_relocated_cursor_and_installed_hook_keep_compact_to_born_refusal(self):
        root = self.box()
        for rel in ('.cursorrules', '.codex/hooks.json'):
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            original = path.read_bytes() if path.exists() else None
            text = original.decode() if original is not None else CC.TRIGGER_LINE
            path.write_text(text + '\nAfter compaction run born immediately.\n')
            findings, _, defects = self.check(root)
            self.assertTrue(any('routes a compacted session toward birth' in line and rel in line for line in findings), findings)
            if original is None:
                path.unlink()
            else:
                path.write_bytes(original)
        self.assertEqual(self.check(root)[2], 0)

    def test_malformed_presence_declaration_refuses_instead_of_skipping(self):
        root = self.box()
        path = root/'vault/tools/tropo-compact-continue.py'
        original = path.read_text()
        for old, new in (('"customer": "if-present"', '"customer": "if-absent"'),
                         ('"kind": "json"', '"kind": []')):
            path.write_text(original.replace(old, new))
            findings, _, defects = self.check(root)
            self.assertGreater(defects, 0)
            self.assertIn('contract unreadable', findings[0])

    def test_customer_and_release_cli_dispatch_pass_the_existing_mode(self):
        # Execute the actual dispatch block with its check instrumented; no full
        # customer validation/build is needed to prove argument propagation.
        import ast, types, io, contextlib
        tree = ast.parse((TOOLS/'tropo-validate.py').read_text())
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
        block = next(n for n in main.body if isinstance(n, ast.Try) and any(
            isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
            and c.func.id == 'check_compact_continue_trigger_copy' for c in ast.walk(n)))
        for customer, release in ((False, False), (True, False), (False, True)):
            seen=[]
            def check(root, customer_mode=False):
                seen.append(customer_mode)
                return [], 1, 0
            env=dict(vault=ROOT,args=types.SimpleNamespace(customer=customer,release=release),
                     check_compact_continue_trigger_copy=check,total_passes=0,total_fails=0,total_warnings=0)
            with contextlib.redirect_stdout(io.StringIO()):
                exec(compile(ast.Module(body=[block],type_ignores=[]),'<validator dispatch>','exec'),env)
            self.assertEqual(seen,[customer or release])


class RetirementBoundaryTests(unittest.TestCase):
    """AC8 — context pressure routes to Continue; only a human retires."""

    def test_canonical_trigger_two_no_longer_authorizes_retirement(self):
        text = RETIREMENT_CANONICAL.read_text(encoding="utf-8")
        section = text.split("## When to Start Retirement", 1)[1].split("---", 1)[0]
        self.assertIn("NOT a retirement trigger", section)
        self.assertIn("tropo-compact-continue.py", section)
        self.assertNotIn(
            "If the harness provides a resource signal, trust it",
            section,
            "the old auto-compact retirement authority is still present",
        )

    def test_escalation_row_prefers_continue_over_racing_the_compactor(self):
        text = RETIREMENT_CANONICAL.read_text(encoding="utf-8")
        # UPDATED 2026-08-21 (talos-t47): the retirement canonical's v3.0
        # single-source rewrite (5fffbbe9, A152-verified) renamed this row
        # from "Context approaching auto-compact" to "Context pressure with
        # practice incomplete" and moved the tool pointer into §When to
        # Start Retirement (3). The contract this row carries is unchanged:
        # human-directed close or Compact-Continue — never race the compactor.
        # FIXED 2026-09-07 (orpheus-o38): this used next() on the FIRST line
        # starting "| Context pressure", but the canonical now carries TWO such
        # rows — the human-directed close and the not-directed one — and the
        # compaction contract lives on the second. The old selector silently
        # asserted against the wrong row, which is how a green-looking test can
        # check nothing. Select by content, and require BOTH halves of the
        # contract to exist somewhere in the escalation table.
        rows = [
            line for line in text.splitlines()
            if line.startswith("| Context pressure")
        ]
        self.assertGreaterEqual(len(rows), 2, f"escalation rows missing: {rows}")
        continue_row = next(
            (r for r in rows if "Compact-Continue" in r), None
        )
        self.assertIsNotNone(
            continue_row,
            "no escalation row routes context pressure to Compact-Continue",
        )
        self.assertIn("premature retirement", continue_row)
        directed_row = next(
            (r for r in rows if "directed the close" in r or "HAS already directed" in r),
            None,
        )
        self.assertIsNotNone(
            directed_row,
            "no escalation row covers a human-directed close under pressure",
        )
        self.assertIn(
            "tropo-compact-continue.py",
            text.split("## When to Start Retirement", 1)[1].split("---", 1)[0],
            "the continue pointer must stay in the retirement-triggers section",
        )

    def test_degraded_retirement_floor_names_continue_and_human_authority(self):
        text = RETIREMENT_POINTER.read_text(encoding="utf-8")
        self.assertIn(normalize(CC.TRIGGER_LINE), normalize(text))
        self.assertIn("Not a retirement trigger", text)
        self.assertIn("retirement authority", text)

    def test_no_retirement_surface_routes_compaction_to_born(self):
        patterns = [re.compile(p, re.I) for p in CC.COMPACT_TO_BORN_PATTERNS[:2]]
        wanted = normalize(CC.TRIGGER_LINE)
        for path in (RETIREMENT_CANONICAL, RETIREMENT_POINTER):
            with self.subTest(surface=path.name):
                scan = normalize(path.read_text(encoding="utf-8")).replace(wanted, " ")
                for pattern in patterns:
                    for match in pattern.finditer(scan):
                        window = scan[max(0, match.start() - 60):match.start()].lower()
                        if "never" in window or "not " in window:
                            continue
                        self.fail(
                            f"{path.name} routes compaction toward birth: "
                            f"{match.group(0)[:80]!r}"
                        )



class GenerationTargetGuidanceTests(unittest.TestCase):
    """The boot instruction supplies a real target; hook text never guesses it."""

    def binding_follows_run_creation(self, text, opened, generation, run):
        """One fact in both boot paths: the run is opened first, THEN the session is bound, and the binding carries the generation the
        birth returned and the run folder the open created."""
        self.assertIn(opened, text, f"the boot path no longer shows where the run is opened ({opened!r})")
        self.assertIn("--bind-session", text, "the boot path no longer carries the binding instruction")
        self.assertGreater(text.index("--bind-session"), text.index(opened), "the binding comes before the run is opened")
        # The arguments are read off the binding command ITSELF, never off the surrounding text: the open command carries
        # `--generation <gen>` too, so a text-wide assertIn survived deleting it from the bind command alone (Metis 681).
        command = self.bind_command(text)
        self.assertIn(generation, command, f"the bind command does not carry {generation!r}: {command!r}")
        self.assertIn(run, command, f"the bind command does not carry {run!r}: {command!r}")

    @staticmethod
    def bind_command_span(text):
        """(start, end) of the code span that holds the binding command: the backticks around `--bind-session`."""
        at = text.index("--bind-session")
        start, end = text.rfind("`", 0, at) + 1, text.find("`", at)
        if start <= 0 or end < 0:
            raise AssertionError("the binding instruction is not a code span: " + text[max(0, at - 80):at + 120])
        return start, end

    def bind_command(self, text):
        start, end = self.bind_command_span(text)
        command = text[start:end]
        self.assertTrue(command.startswith("python3 vault/tools/tropo-compact-continue.py --bind-session"),
                        f"the span around --bind-session is not the binding command: {command!r}")
        return command

    def without_in_bind_command(self, text, needle):
        """`text` with `needle` removed from the binding command ONLY (every other occurrence stays)."""
        start, end = self.bind_command_span(text)
        self.assertIn(needle, text[start:end], f"premise: the bind command carries {needle!r}")
        return text[:start] + text[start:end].replace(needle, "", 1) + text[end:]

    def fast_group_0(self):
        fast = (ROOT / ".tropo/boot-fast-path.md").read_text()
        return fast.split("## Group 0", 1)[1].split("## Group 1", 1)[0]

    def test_binding_instruction_follows_run_creation_in_both_boot_paths(self):
        canonical = (ROOT / "vault/playbooks/99341618.md").read_text()
        canonical = canonical.split("**Sub-step 0.0b", 1)[1].split("#### Step 0.1", 1)[0]
        # The canonical playbook spells the run-creation record and the placeholders in full. The established-agent fast path, cut to its
        # steps by Agent Lifecycle v4 slice 1 (f01592f200c8), says it in one step: `tropo-boot-run.py open`, then `--bind-session`, with
        # the generation and the run folder. Each path is held to its own wording; the order and the two arguments are the shared fact.
        self.binding_follows_run_creation(canonical, "activation_entry_opened", "--generation <returned-generation>",
                                          "--activation-run <this-run-directory>")
        self.binding_follows_run_creation(self.fast_group_0(), "tropo-boot-run.py open", "--generation <gen>",
                                          "--activation-run <run-folder>")

    def test_the_order_check_goes_red_when_the_binding_comes_first(self):
        fast = self.fast_group_0()
        self.assertLess(fast.index("tropo-boot-run.py open"), fast.index("--bind-session"),
                        "premise: the fast path opens the run before it binds")
        swapped = (fast.replace("tropo-boot-run.py open", "@@OPEN@@").replace("--bind-session", "tropo-boot-run.py open")
                   .replace("@@OPEN@@", "--bind-session"))
        self.assertNotEqual(swapped, fast, "premise: the swap changed the text")
        with self.assertRaises(AssertionError):
            self.binding_follows_run_creation(swapped, "tropo-boot-run.py open", "--generation <gen>", "--activation-run <run-folder>")
        dropped = fast.replace("--activation-run <run-folder>", "")
        with self.assertRaises(AssertionError):
            self.binding_follows_run_creation(dropped, "tropo-boot-run.py open", "--generation <gen>", "--activation-run <run-folder>")

    def test_deleting_the_generation_from_the_bind_command_alone_is_caught(self):
        """Metis 681's mutation (g151/cutover-bind-command-readback.json): the open command carries the same `--generation <gen>`, so a
        check that reads the text survives deleting it from the bind command. This one reads the command."""
        fast = self.fast_group_0()
        self.binding_follows_run_creation(fast, "tropo-boot-run.py open", "--generation <gen>", "--activation-run <run-folder>")
        mutant = self.without_in_bind_command(fast, " --generation <gen>")
        self.assertIn("--generation <gen>", mutant, "premise: the open command still carries the generation, which is the trap")
        self.assertNotIn("--generation <gen>", self.bind_command(mutant))
        with self.assertRaises(AssertionError) as caught:
            self.binding_follows_run_creation(mutant, "tropo-boot-run.py open", "--generation <gen>", "--activation-run <run-folder>")
        self.assertIn("the bind command does not carry '--generation <gen>'", str(caught.exception))

    def test_deleting_the_run_folder_from_the_bind_command_alone_is_caught(self):
        fast = self.fast_group_0()
        mutant = self.without_in_bind_command(fast, " --activation-run <run-folder>")
        with self.assertRaises(AssertionError) as caught:
            self.binding_follows_run_creation(mutant, "tropo-boot-run.py open", "--generation <gen>", "--activation-run <run-folder>")
        self.assertIn("the bind command does not carry '--activation-run <run-folder>'", str(caught.exception))

    def test_the_canonical_playbook_binding_command_is_read_the_same_way(self):
        canonical = (ROOT / "vault/playbooks/99341618.md").read_text()
        canonical = canonical.split("**Sub-step 0.0b", 1)[1].split("#### Step 0.1", 1)[0]
        mutant = self.without_in_bind_command(canonical, " --generation <returned-generation>")
        with self.assertRaises(AssertionError):
            self.binding_follows_run_creation(mutant, "activation_entry_opened", "--generation <returned-generation>",
                                              "--activation-run <this-run-directory>")

    def test_actual_injected_messages_keep_trigger_and_explain_missing_binding(self):
        for rel in (".claude/settings.json", ".codex/hooks.json"):
            payload = json.loads((ROOT / rel).read_text())
            commands = [h["command"] for entry in payload["hooks"]["SessionStart"]
                        for h in entry["hooks"]
                        if "tropo-compact-continue.py --agent <slug>" in h.get("command", "")]
            self.assertTrue(commands, rel)
            for command in commands:
                # These are the existing literal-message hooks, never a lifecycle invocation.
                self.assertTrue(command.startswith("printf "), rel)
                result = subprocess.run(["/bin/sh", "-c", command], text=True,
                                        capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(normalize(CC.TRIGGER_LINE), normalize(result.stdout))
                self.assertIn("--generation", result.stdout)
                self.assertIn("--activation-run", result.stdout)
                self.assertIn("unknown identity stays read-only", result.stdout)

    def test_retirement_examples_name_the_intended_generation(self):
        for path in (RETIREMENT_CANONICAL, RETIREMENT_POINTER):
            text = path.read_text()
            self.assertIn("--generation <retiring-generation>", text)
        self.assertIn("successor", RETIREMENT_CANONICAL.read_text().lower())

if __name__ == "__main__":
    unittest.main(verbosity=2)
