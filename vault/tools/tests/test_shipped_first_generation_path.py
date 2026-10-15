#!/usr/bin/env python3
"""Acceptance suite for dev-spec f01505ef93d0 (Agent Lifecycle v4, contract 4: the shipped
first-generation path). Built by a Talos T114 sub-builder, 2026-10-09.

One class per automated criterion built so far:

  RecipientSkipEmits    AC5  the compaction section skips by design out loud in any recipient tree
  OneFindingPerFile     AC6  each missing or drifted file is one finding, with its cause
  PrincipalForOwnAgent  AC7  principal_for resolves a customer's own agent by check-events' rule
  TierTwoScaffoldInline AC1  the shipped Tier 2 says what it is and asks nothing twice, and the build delivers it unchanged
  StepZeroTwoBothForms  AC2  Step 0.2 decides both Tier 2 forms; no shipped boot instruction names a Tier 2 uid
  DirectivesOneHome     AC3  directives are read at one step (2.6), and no shipped Tier 2 line instructs the read
  ShippedPathNamesItsView AC8 every `--view` / `boot-view.md` of a shipped boot surface sits inside the established-agent rule

(Step C, T116 job 23. AC4 is a Haiku cold read by a non-builder; AC9 and AC10 have runners of their own.)

Sets its own sys.path, so it is green without PYTHONPATH. Every fixture is a temporary Studio
built in a TemporaryDirectory: nothing here writes to the tree it runs from, and nothing runs git.
The code under test is always loaded from THIS tree's vault/tools (ROOT is three levels up from
this file), so a control that copies vault/tools and mutates the copy exercises the copy.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
if str(TOOLS) not in sys.path:
    # The validator and orient_boot_current both do `from lib ...` at top level; under a bare
    # python3 with no PYTHONPATH, `lib` must resolve to this tree's vault/tools/lib.
    sys.path.insert(0, str(TOOLS))

CC_TOOL_REL = "vault/tools/tropo-compact-continue.py"
UPDATE_SOURCE = ".tropo/update-source.json"   # the build writes it; the source Studio has none

# AC5's three absent-by-design surfaces, by path, and the reason each INFO line must give
# (Implementation Contract C2, word for word). The derivations' membership is ALSO asserted
# against lib.package_state_exclusions below, so a change to the build's list says so here.
DERIVATIONS = (".tropo/boot-digest.md", ".tropo/boot-fast-path.md")
CODEX_HOOK = ".codex/hooks.json"
ABSENT_BY_DESIGN = DERIVATIONS + (CODEX_HOOK,)
DERIVATION_REASON = ("absent by design: the build excludes per-Studio boot derivations "
                     "(PER_STUDIO_BOOT_DERIVATIONS); no trigger delivery claimed")
CODEX_REASON = ("installed Studio config, not shipped; Codex reads the trigger from AGENTS.md; "
                "no hook delivery claimed")
CURE = "an update never writes this file; add TRIGGER_LINE from vault/tools/tropo-compact-continue.py to it"

# Where a box puts each shipped template (the C2 census: the template folders are skipped and
# the files land on the root). This describes the fixture's shape, not the rule under test.
BOX_RELOCATIONS = {
    "vault/templates/root-docs/CLAUDE.md": "CLAUDE.md",
    "vault/templates/root-docs/AGENTS.md": "AGENTS.md",
    "vault/templates/root-docs/START-TROPO.md": "START-TROPO.md",
    "vault/templates/root-docs/GEMINI.md": "GEMINI.md",
    "vault/templates/ide-configs/.cursorrules": ".cursorrules",
    "vault/templates/harness-configs/.claude/settings.json": ".claude/settings.json",
    "vault/templates/harness-configs/.gemini/settings.json": ".gemini/settings.json",
}


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _lines(findings, prefix):
    return [line for line in findings if line.startswith(prefix)]


# ---------------------------------------------------------------------------
# Step A: the compaction section (AC5, AC6)
# ---------------------------------------------------------------------------

class _TriggerFixture(unittest.TestCase):
    """A temporary Studio carrying every declared surface with the canonical trigger.

    recipient=True is a box's shape: .tropo/update-source.json present, the shipped templates
    relocated onto the root files, the three absent-by-design surfaces absent. recipient=False
    is the source Studio's shape: every declaration present at its own path, no update-source.
    """

    @classmethod
    def setUpClass(cls):
        cls.validator = _load("sfg_validator", TOOLS / "tropo-validate.py")
        cls.cc = _load("sfg_compact_continue", TOOLS / "tropo-compact-continue.py")
        cls.psx = cls.validator._load_package_state_exclusions()

    def surface_text(self, kind: str, trigger: str | None = None) -> str:
        trigger = self.cc.TRIGGER_LINE if trigger is None else trigger
        if kind == "json":
            hook = {"type": "command", "command": "printf '%s'" % trigger}
            return json.dumps({"hooks": {"SessionStart": [{"matcher": "compact", "hooks": [hook]}]}},
                              indent=2) + "\n"
        return "# A declared surface\n\n" + trigger + "\n"

    def studio(self, *, recipient: bool) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="sfg-trigger-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        tool = root / CC_TOOL_REL
        tool.parent.mkdir(parents=True)
        shutil.copy2(TOOLS / "tropo-compact-continue.py", tool)
        for rel, definition in self.cc.TRIGGER_SURFACES.items():
            kind = definition if isinstance(definition, str) else definition["kind"]
            if recipient:
                if rel in ABSENT_BY_DESIGN:
                    continue
                rel = BOX_RELOCATIONS.get(rel, rel)
            _write(root / rel, self.surface_text(kind))
        if recipient:
            _write(root / UPDATE_SOURCE, "{}\n")
        return root

    def check(self, root: Path, customer: bool = False):
        return self.validator.check_compact_continue_trigger_copy(root, customer_mode=customer)


class RecipientSkipEmits(_TriggerFixture):
    """AC5: in any shipped Studio, the compaction section skips by design out loud."""

    def assert_three_info_lines(self, findings):
        infos = _lines(findings, "[INFO]")
        self.assertEqual(len(infos), 3, infos)
        for rel in DERIVATIONS:
            mine = [line for line in infos if line.startswith(f"[INFO] {rel} — ")]
            self.assertEqual(len(mine), 1, f"{rel}: {infos}")
            self.assertIn(DERIVATION_REASON, mine[0])
        codex = [line for line in infos if line.startswith(f"[INFO] {CODEX_HOOK} — ")]
        self.assertEqual(len(codex), 1, infos)
        self.assertIn(CODEX_REASON, codex[0])

    def test_the_fixture_derivations_are_the_builds(self):
        """Guard: the three paths this class names are what the build excludes and declares."""
        self.assertEqual(set(self.psx.PER_STUDIO_BOOT_DERIVATIONS), set(DERIVATIONS))
        for rel in ABSENT_BY_DESIGN:
            self.assertIn(rel, self.cc.TRIGGER_SURFACES)

    def test_plain_run_on_a_recipient_fails_nothing_and_names_all_three(self):
        root = self.studio(recipient=True)
        findings, checked, defects = self.check(root)          # no --customer, no --release
        self.assertEqual(_lines(findings, "[FAIL]"), [])
        self.assertEqual(defects, 0, findings)
        self.assertGreater(checked, 0)
        # Zero FAILs is also what a tree that never declared the surfaces gives; the INFO lines,
        # by path, are what proves the skip happened and said so.
        self.assert_three_info_lines(findings)

    def test_the_flag_keeps_its_meaning(self):
        findings, _, defects = self.check(self.studio(recipient=True), customer=True)
        self.assertEqual(defects, 0, findings)
        self.assert_three_info_lines(findings)

    def test_a_present_absent_by_design_surface_is_still_checked(self):
        root = self.studio(recipient=True)
        for rel in ABSENT_BY_DESIGN:
            with self.subTest(surface=rel):
                path = root / rel
                kind = "json" if rel.endswith(".json") else "markdown"
                _write(path, "A reworded trigger; no canonical copy.\n")
                findings, _, defects = self.check(root)
                fails = _lines(findings, "[FAIL]")
                self.assertEqual(defects, 1, findings)
                self.assertEqual(len(fails), 1, fails)
                self.assertTrue(fails[0].startswith(f"[FAIL] {rel} — "), fails)
                self.assertFalse(any(line.startswith(f"[INFO] {rel} ") for line in findings))
                _write(path, self.surface_text(kind))
                findings, _, defects = self.check(root)
                self.assertEqual(defects, 0, findings)
                self.assertEqual(len(_lines(findings, "[INFO]")), 2, findings)
                path.unlink()

    def test_outside_a_recipient_deleting_the_fast_path_still_fails(self):
        self.assertFalse((ROOT / UPDATE_SOURCE).exists(), "the source Studio is not a recipient package")
        root = self.studio(recipient=False)
        findings, _, defects = self.check(root)
        self.assertEqual(defects, 0, findings)
        (root / ".tropo/boot-fast-path.md").unlink()
        findings, _, defects = self.check(root)
        self.assertEqual(defects, 1, findings)
        fails = _lines(findings, "[FAIL]")
        self.assertEqual(len(fails), 1, fails)
        self.assertTrue(fails[0].startswith("[FAIL] .tropo/boot-fast-path.md — "), fails)
        self.assertEqual(_lines(findings, "[INFO]"), [])

    def test_outside_a_recipient_every_declaration_is_required(self):
        """The source-mode case today's suite pins, on a tree that is not a recipient package."""
        root = self.studio(recipient=False)
        for rel in ABSENT_BY_DESIGN:
            (root / rel).unlink()
        findings, _, defects = self.check(root)
        self.assertEqual(defects, 3, findings)
        for rel in ABSENT_BY_DESIGN:
            self.assertTrue(any(line.startswith(f"[FAIL] {rel} — ") for line in findings), findings)
        self.assertEqual(_lines(findings, "[INFO]"), [])

    def test_the_derivation_list_is_the_builds_by_identity(self):
        """One home: the check reads lib.package_state_exclusions.PER_STUDIO_BOOT_DERIVATIONS itself.

        A third derivation added to the build's list must be skipped with no second edit. A copy
        of the two paths in the validator gives the same output today; only this test sees it.
        """
        self.assertEqual(Path(self.psx.__file__).resolve(),
                         (TOOLS / "lib" / "package_state_exclusions.py").resolve(),
                         "the validator must read the build's own module, from this tree")
        root = self.studio(recipient=True)
        third = ".tropo-studio/a-third-boot-derivation.md"
        tool = root / CC_TOOL_REL
        text = tool.read_text(encoding="utf-8")
        anchor = '    "vault/playbooks/99341618.md": "markdown",\n'
        self.assertEqual(text.count(anchor), 1, "fixture anchor moved")
        # Declared REQUIRED, not if-present: only membership in the build's list can skip it.
        tool.write_text(text.replace(anchor, anchor + f'    "{third}": "markdown",\n'), encoding="utf-8")
        findings, _, defects = self.check(root)
        self.assertEqual(defects, 1, findings)
        self.assertTrue(any(line.startswith(f"[FAIL] {third} — ") for line in findings), findings)
        extended = tuple(self.psx.PER_STUDIO_BOOT_DERIVATIONS) + (third,)
        with mock.patch.object(self.psx, "PER_STUDIO_BOOT_DERIVATIONS", extended):
            findings, _, defects = self.check(root)
        self.assertEqual(defects, 0, findings)
        mine = [line for line in findings if line.startswith(f"[INFO] {third} — ")]
        self.assertEqual(len(mine), 1, findings)
        self.assertIn(DERIVATION_REASON, mine[0])


class OneFindingPerFile(_TriggerFixture):
    """AC6: each missing or drifted file is one finding, naming every declaration and its cause."""

    def assert_cause(self, line: str, resolved: str):
        self.assertTrue(self.psx.is_studio_state(resolved), f"fixture premise: {resolved} is studio state")
        why = self.psx.why_excluded(resolved)
        # why_excluded's own words, shortened, never restated: its opening is in the line.
        self.assertIn(why[:60], line)
        self.assertIn(CURE, line)

    def test_a_missing_relocated_settings_file_is_one_fail_naming_both(self):
        root = self.studio(recipient=True)
        (root / ".claude/settings.json").unlink()
        findings, _, defects = self.check(root)
        fails = _lines(findings, "[FAIL]")
        self.assertEqual(defects, 1, findings)
        self.assertEqual(len(fails), 1, fails)
        line = fails[0]
        self.assertTrue(line.startswith("[FAIL] .claude/settings.json "), line)
        self.assertIn("vault/templates/harness-configs/.claude/settings.json", line)
        self.assertIn("missing", line)
        self.assert_cause(line, ".claude/settings.json")

    def test_a_drifted_claude_md_is_one_fail_with_the_frozen_root_doc_cause(self):
        root = self.studio(recipient=True)
        _write(root / "CLAUDE.md", "# CLAUDE.md\n\nA reworded trigger; no canonical copy.\n")
        findings, _, defects = self.check(root)
        fails = _lines(findings, "[FAIL]")
        self.assertEqual(defects, 1, findings)
        self.assertEqual(len(fails), 1, fails)
        line = fails[0]
        self.assertTrue(line.startswith("[FAIL] CLAUDE.md "), line)
        self.assertIn("vault/templates/root-docs/CLAUDE.md", line)
        self.assertIn("does not carry the canonical trigger", line)
        self.assert_cause(line, "CLAUDE.md")
        self.assertIn("root-level DECLARED FREEZE", line)

    def test_an_upgraded_studio_counts_each_of_five_files_once(self):
        """The synthetic upgraded Studio: no hook files; root docs and .cursorrules carry the
        pre-'auto-compacted' wording. Expected 5 FAILs and 3 INFO lines (spec, AC6 evidence)."""
        old = self.cc.TRIGGER_LINE.replace("compacted or auto-compacted", "compacted")
        self.assertNotEqual(old, self.cc.TRIGGER_LINE, "fixture anchor moved")
        root = self.studio(recipient=True)
        (root / ".claude/settings.json").unlink()
        (root / ".gemini/settings.json").unlink()
        for rel in ("CLAUDE.md", "AGENTS.md", ".cursorrules"):
            _write(root / rel, self.surface_text("markdown", old))
        findings, _, defects = self.check(root)
        fails = _lines(findings, "[FAIL]")
        self.assertEqual(defects, 5, findings)
        self.assertEqual(len(fails), 5, fails)
        heads = sorted(line.split(" ", 2)[1] for line in fails)
        self.assertEqual(heads, sorted([".claude/settings.json", ".gemini/settings.json",
                                        "CLAUDE.md", "AGENTS.md", ".cursorrules"]))
        for line in fails:
            self.assertIn(CURE, line)
        self.assertIn("vault/templates/ide-configs/.cursorrules",
                      next(line for line in fails if line.startswith("[FAIL] .cursorrules ")))
        self.assertEqual(len(_lines(findings, "[INFO]")), 3, findings)

    def test_checked_counts_resolved_paths(self):
        """`checked` counts each resolved file once. The fixture holds exactly the files the
        check resolves to, and each is also a routing-scan target, so checked = 2 x files."""
        root = self.studio(recipient=True)
        files = [p for p in root.rglob("*") if p.is_file()
                 and p.relative_to(root).as_posix() not in (CC_TOOL_REL, UPDATE_SOURCE)]
        checked_declarations = len(self.cc.TRIGGER_SURFACES) - len(ABSENT_BY_DESIGN)
        self.assertLess(len(files), checked_declarations, "fixture premise: relocations collapse")
        findings, checked, defects = self.check(root)
        self.assertEqual(defects, 0, findings)
        self.assertEqual(checked, 2 * len(files))

    def test_a_fail_on_a_file_an_update_writes_carries_no_cause(self):
        """The cause and cure ride only a file is_studio_state() names. A shipped OS file an update
        DOES write (Tier 1, START-TROPO.md) fails plainly in a recipient tree."""
        for rel, fault in ((".tropo/boot-config.md", "missing"), ("START-TROPO.md", "drift")):
            with self.subTest(surface=rel, fault=fault):
                self.assertFalse(self.psx.is_studio_state(rel), f"fixture premise: {rel} is OS, not state")
                root = self.studio(recipient=True)
                if fault == "missing":
                    (root / rel).unlink()
                else:
                    _write(root / rel, "# START-TROPO\n\nA reworded trigger; no canonical copy.\n")
                findings, _, defects = self.check(root)
                fails = _lines(findings, "[FAIL]")
                self.assertEqual(defects, 1, findings)
                self.assertEqual(len(fails), 1, fails)
                self.assertTrue(fails[0].startswith(f"[FAIL] {rel} "), fails)
                self.assertNotIn("an update never writes this file", fails[0])
                self.assertNotIn(self.psx.why_excluded(rel)[:40], fails[0])

    def test_outside_a_recipient_findings_name_the_declaration_alone(self):
        """No relocation in the source tree: each declaration is its own file, no cause added."""
        root = self.studio(recipient=False)
        rel = "vault/templates/harness-configs/.claude/settings.json"
        (root / rel).unlink()
        findings, _, defects = self.check(root)
        fails = _lines(findings, "[FAIL]")
        self.assertEqual(defects, 1, findings)
        self.assertEqual(len(fails), 1, fails)
        self.assertTrue(fails[0].startswith(f"[FAIL] {rel} — "), fails)
        self.assertNotIn("declared as", fails[0])
        self.assertNotIn(CURE, fails[0])


# ---------------------------------------------------------------------------
# Step B: principal_for (AC7)
# ---------------------------------------------------------------------------

REGISTRY_REL = ".tropo-studio/registries/agent-registry.yaml"
NO_PRINCIPAL = "agent principal unavailable; repair the existing agent identity"


class PrincipalForOwnAgent(unittest.TestCase):
    """AC7: principal_for resolves a customer's own agent, and the two registry readers agree.

    The other reader is tropo-check-events.py's own resolve_identity, loaded from this tree with
    its two path constants (AGENTS_DIR, AGENT_REGISTRY) pointed at the fixture Studio. Fixtures
    carry no party_uid anywhere unless a test says so: an ok answer is also what a planted
    party_uid produces, so each test asserts the returned principal IS the registry key.
    """

    @classmethod
    def setUpClass(cls):
        from lib import orient_boot_current
        cls.obc = orient_boot_current
        cls.check_events = _load("sfg_check_events", TOOLS / "tropo-check-events.py")

    def studio(self, registry: str | None, *, slug: str = "vega", activation_extra: str = "") -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="sfg-principal-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        # The activation file the shipped skill writes (vault/templates/tropo-executive-activation
        # .template.md): charter_file and briefing_file, no party_uid, no principal_uid.
        _write(root / "agents" / slug / f"{slug}-activation.md",
               "---\n"
               f'uid: "a1b2c3d4e5f6"\nagent_name: "{slug}"\ntype: activation\nowner: "owner"\n'
               f'charter_file: "agents/{slug}/{slug}-charter.md"\n'
               f'briefing_file: "agents/{slug}/{slug}-briefing.md"\n'
               'boot_playbook: ".tropo/playbooks/agent-activation.playbook.md"\n'
               f"{activation_extra}"
               "---\n\n# Activation\n")
        (root / "vault" / "agents").mkdir(parents=True)
        if registry is not None:
            _write(root / REGISTRY_REL, registry)
        return root

    def principal(self, root: Path, slug: str = "vega"):
        try:
            return self.obc.principal_for(root, slug)
        except ValueError as error:
            self.assertEqual(str(error), NO_PRINCIPAL, "the existing ValueError, word for word")
            return None

    def checked_events(self, root: Path, slug: str = "vega"):
        ce = self.check_events
        with mock.patch.object(ce, "AGENTS_DIR", root / "vault" / "agents"), \
                mock.patch.object(ce, "AGENT_REGISTRY", root / REGISTRY_REL), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                return ce.resolve_identity(slug)[0]
            except SystemExit:
                return None

    def assert_agree(self, root: Path, expected, slug: str = "vega"):
        mine, theirs = self.principal(root, slug), self.checked_events(root, slug)
        self.assertEqual(theirs, expected, "tropo-check-events.py resolve_identity")
        self.assertEqual(mine, expected, "orient_boot_current.principal_for")
        self.assertEqual(mine, theirs)

    def test_a_skill_shaped_row_is_the_principal(self):
        """The row tropo-create-executive-agent.md step 11 writes, under agents:, keyed by uid."""
        root = self.studio(
            "agents:\n"
            "  aaaabbbb:\n"
            "    type: agent\n    name: vega\n    generation-prefix: G\n    class: personal\n"
            '    purpose: "a customer\'s own agent"\n    status: active\n'
            "    path: agents/vega/vega-activation.md\n    owner: founder\n    commissioned: 2026-10-09\n")
        activation = (root / "agents/vega/vega-activation.md").read_text(encoding="utf-8")
        self.assertNotIn("party_uid", activation)
        self.assertNotIn("principal_uid", activation)
        self.assertEqual(list((root / "vault/agents").iterdir()), [])
        self.assert_agree(root, "aaaabbbb")

    def test_user_agents_before_agents(self):
        root = self.studio(
            "agents:\n  aaaabbbb:\n    name: vega\n    path: agents/vega/vega-activation.md\n"
            "user_agents:\n  cccc1111:\n    name: vega\n    path: agents/vega/vega-activation.md\n")
        self.assert_agree(root, "cccc1111")

    def test_a_name_differing_only_in_case_resolves(self):
        root = self.studio("agents:\n  dddd2222:\n    name: Vega\n    status: active\n")
        self.assert_agree(root, "dddd2222")

    def test_a_name_with_surrounding_space_resolves(self):
        root = self.studio("agents:\n  dddd3333:\n    name: '  vega '\n")
        self.assert_agree(root, "dddd3333")

    def test_a_row_matched_only_by_its_path(self):
        for field, path in (("path", "agents/vega/vega-activation.md"),
                            ("path", "Agents/Vega/vega-activation.md"),
                            ("activation-file", "agents/vega/vega-activation.md"),
                            ("activation_file", "agents/vega/activate.md")):
            with self.subTest(field=field, path=path):
                root = self.studio(f"agents:\n  eeee3333:\n    name: someone-else\n    {field}: {path}\n")
                self.assert_agree(root, "eeee3333")

    def test_the_first_matching_row_with_a_hex_key_wins_in_file_order(self):
        root = self.studio(
            "agents:\n"
            "  vega-legacy:\n    name: vega\n"
            "  bbbb2222:\n    name: vega\n"
            "  aaaa1111:\n    name: vega\n")
        self.assert_agree(root, "bbbb2222")

    def test_a_twelve_hex_key_resolves(self):
        root = self.studio("agents:\n  abcdef012345:\n    name: vega\n")
        self.assert_agree(root, "abcdef012345")

    def test_a_hex_key_of_another_width_is_not_a_principal(self):
        """Only 8- or 12-hex keys: a 10-hex and a 16-hex row are passed over by both readers."""
        widths = "agents:\n  abcdef0123:\n    name: vega\n  abcdef0123456789:\n    name: vega\n"
        self.assert_agree(self.studio(widths), None)
        self.assert_agree(self.studio(widths + "  aaaabbbb:\n    name: vega\n"), "aaaabbbb")

    def test_a_slug_with_surrounding_space_resolves_the_same_row(self):
        root = self.studio("agents:\n  aaaabbbb:\n    name: vega\n    path: agents/vega/vega-activation.md\n")
        self.assert_agree(root, "aaaabbbb", slug=" vega ")

    def test_no_matching_row_raises_the_existing_error(self):
        root = self.studio("agents:\n  ffff4444:\n    name: orion\n    path: agents/orion/orion-activation.md\n")
        self.assert_agree(root, None)
        with self.assertRaises(ValueError) as caught:
            self.obc.principal_for(root, "vega")
        self.assertEqual(str(caught.exception), NO_PRINCIPAL)

    def test_an_absent_registry_falls_through_to_the_error(self):
        root = self.studio(None)
        self.assert_agree(root, None)

    def test_a_registry_that_does_not_parse_falls_through_to_the_existing_error(self):
        """Argus's ruling f015259786f4 item 2: a registry that does not parse (a YAML syntax error,
        or a top level that is not a mapping) is the existing refusal, word for word, raised FROM
        the parse error, never a traceback at the four callers that catch only ValueError.

        Not an agreement fixture yet: tropo-check-events.py's own handler does not catch a parse
        error today (task f01529b87857). This fixture joins the agreement set when that task lands.
        """
        for label, registry in (("syntax error", "agents:\n  aaaabbbb: [name: vega\n"),
                                ("top-level list", "- name: vega\n  path: agents/vega/vega-activation.md\n")):
            with self.subTest(registry=label):
                root = self.studio(registry)
                # Any exception is caught here and its TYPE is asserted, so a parse error that escapes
                # (the control parse-error-escapes) FAILS by assertion instead of erroring out of
                # assertRaises(ValueError): AC7 needs a fail, not an error (Argus A215, evt 2958).
                with self.assertRaises(Exception) as caught:
                    self.obc.principal_for(root, "vega")
                self.assertIsInstance(caught.exception, ValueError,
                                      f"principal_for let {type(caught.exception).__name__} escape instead of "
                                      "the existing ValueError")
                self.assertEqual(str(caught.exception), NO_PRINCIPAL)
                self.assertIsNotNone(caught.exception.__cause__, "raised from the parse error")
                self.assertNotIsInstance(caught.exception.__cause__, ValueError)

    def test_the_activation_pointer_still_comes_first(self):
        root = self.studio("agents:\n  aaaabbbb:\n    name: vega\n",
                           activation_extra="party_uid: 99990000\n")
        self.assertEqual(self.obc.principal_for(root, "vega"), "99990000")

    def test_a_unified_entry_still_comes_before_the_registry(self):
        root = self.studio("agents:\n  aaaabbbb:\n    name: vega\n")
        _write(root / "vault/agents/88887777.md",
               "---\nuid: 88887777\nagent: vega\nparty_uid: 99998888\n---\n")
        self.assert_agree(root, "99998888")


# ---------------------------------------------------------------------------
# Step C: the shipped Tier 2, Step 0.2, directives, and the established-agent rule (AC1 to AC3, AC8)
# ---------------------------------------------------------------------------

CANON_REL = "vault/playbooks/99341618.md"
TIER1_REL = ".tropo/boot-config.md"
SCAFFOLD_REL = "vault/templates/.tropo-studio-skeleton/agent-boot.extension.md"
DIRECTIVES_CAPSULE_REL = "vault/templates/.tropo-studio-skeleton/directives/CAPSULE.md"
OS_CONFIG_CAPSULE_REL = "vault/capsules/tropo-os-config.capsule.md"
VENDOR_TIER2_UID = "cf8c3be9"
#: the shipped boot surfaces AC8 names: the kernel pointer, Tier 1, the canonical, the Tier 2 scaffold, the four root docs,
#: and .tropo/orientation.md
SHIPPED_BOOT_SURFACES = (".tropo/AGENTS.md", TIER1_REL, CANON_REL, SCAFFOLD_REL,
                         "vault/templates/root-docs/CLAUDE.md", "vault/templates/root-docs/AGENTS.md",
                         "vault/templates/root-docs/START-TROPO.md", "vault/templates/root-docs/GEMINI.md",
                         ".tropo/orientation.md")

# Implementation Contract C1's quoted words, which Mike locked: the os-config capsule carries them exactly.
RULE_1 = (
    "1. **Pointer integrity**: `.tropo/boot-config.md` resolves to canonical playbook `99341618`. "
    "`.tropo-studio/agent-boot.extension.md` takes one of two forms, decided by its own frontmatter. "
    "**Pointer form:** it declares `canonical_substrate_uid`, and that uid resolves to a live os-config; "
    "in the vendor Studio it is `cf8c3be9`. **Inline form:** it declares no `canonical_substrate_uid`, "
    "and its own body is the Studio's Tier 2 extension. This is the form a shipped Studio receives. "
    "It is customer state that no update replaces, and it is not an os-config instance, so Rule 3 does "
    "not apply to it. Tier 1, and a Tier 2 file in pointer form, stay minimal; shrink floors, never "
    "delete them. A Tier 2 file in inline form is never deleted either.")
CHECK_2 = (
    "2. Tier-1 pointer resolves `99341618`; a Tier-2 file in pointer form resolves its "
    "`canonical_substrate_uid` to a live os-config (`cf8c3be9` in the vendor Studio), and a Tier-2 file in "
    "inline form declares none and is not an os-config instance; every retired os-config names a retained "
    "`superseded_by`. No validator implements this check today, and this amendment adds none.")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _read(rel: str) -> str:
    path = ROOT / rel
    if not path.is_file():
        raise AssertionError(f"FIXTURE DID NOT PLANT: {rel} is not in the tree this runs from")
    return path.read_text(encoding="utf-8")


def _split_frontmatter(text: str):
    """(frontmatter lines, body lines, the body's first line number) of a markdown file with a YAML header."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return [], lines, 1
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return [], lines, 1
    return lines[1:end], lines[end + 1:], end + 2


def _section(text: str, heading_prefix: str) -> str:
    """The lines from the heading that starts with `heading_prefix` up to the next heading of the same or a higher level."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(heading_prefix)), None)
    if start is None:
        return ""
    level = len(lines[start]) - len(lines[start].lstrip("#"))
    for end in range(start + 1, len(lines)):
        stripped = lines[end]
        if stripped.startswith("#") and (len(stripped) - len(stripped.lstrip("#"))) <= level and stripped.lstrip("#").startswith(" "):
            return "\n".join(lines[start:end])
    return "\n".join(lines[start:])


def _paragraph(text: str, prefix: str):
    """(paragraph, first line number) of the blank-line-delimited paragraph that begins with `prefix`, else ("", 0)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(prefix):
            j = i
            while j + 1 < len(lines) and lines[j + 1].strip():
                j += 1
            return "\n".join(lines[i:j + 1]), i + 1
    return "", 0


def _lines_matching(rel: str, pattern: str) -> list:
    return [(n, line) for n, line in enumerate(_read(rel).splitlines(), 1) if re.search(pattern, line)]


class TierTwoScaffoldInline(unittest.TestCase):
    """AC1: the shipped Tier 2 says what it is and asks nothing twice (vault/templates/.tropo-studio-skeleton/
    agent-boot.extension.md, uid e615bfd4, the file step_7_create_vault_skeleton copies to
    .tropo-studio/agent-boot.extension.md), and the build delivers it byte for byte."""

    @classmethod
    def setUpClass(cls):
        cls.text = _read(SCAFFOLD_REL)
        cls.front, cls.body, cls.body_from = _split_frontmatter(cls.text)
        cls.fm = yaml.safe_load("\n".join(cls.front)) or {}

    def test_it_is_the_shipped_scaffold_and_declares_the_inline_form(self):
        self.assertEqual(str(self.fm.get("uid")), "e615bfd4", "this is not the shipped scaffold (the wrong-file guard)")
        self.assertNotIn("canonical_substrate_uid", self.fm, "the scaffold declares a canonical_substrate_uid: it is not inline")
        self.assertNotIn("type", self.fm, "the scaffold carries a type field: it would read as an os-config pointer")
        aligned = [line for line in self.front if line.startswith("aligned_with:")]
        self.assertEqual(len(aligned), 1, f"aligned_with is declared {len(aligned)} times")
        self.assertRegex(aligned[0], r"^aligned_with: ['\"]?99341618['\"]?\s*$",
                         f"aligned_with is not '99341618' with no version text: {aligned[0]!r}")

    def test_the_body_opens_with_one_sentence_saying_what_it_is(self):
        first = next((line for line in self.body if line.strip() and not line.lstrip().startswith("#")), "")
        self.assertTrue(first, "the scaffold has no opening sentence")
        sentences = re.split(r"(?<=[.!?])\s+", first.strip())
        self.assertEqual(len(sentences), 1, f"the opening is {len(sentences)} sentences: {first[:120]!r}")
        for needle in ("inline", "Tier 2", "Step 0.2"):
            self.assertIn(needle, first, f"the opening sentence does not say `{needle}`: {first[:160]!r}")

    def test_it_carries_no_bracket_placeholder(self):
        found = []
        for number, line in enumerate(self.text.splitlines(), 1):
            value = line.split(":", 1)[1].strip() if (number < self.body_from and ":" in line) else ""
            if re.match(r"""^["']?\[""", value) or "`[your " in line or "[your " in line:
                found.append(f"{SCAFFOLD_REL}:{number}: {line.strip()[:90]}")
        self.assertEqual(found, [], f"the scaffold carries a bracket placeholder: {found}")

    def test_it_lists_no_read_a_canonical_step_already_makes(self):
        repeated = ("operating-principles", "mission-brief", "memory-current", "directives/", "00-crew-brief",
                    "query-events --type", "channels/")
        found = [f"{SCAFFOLD_REL}:{n}: {line.strip()[:80]}" for n, line in enumerate(self.body, self.body_from)
                 if any(token in line for token in repeated) or re.match(r"^\s*[-*]\s+`check-events`", line)]
        self.assertEqual(found, [], f"the scaffold repeats a read a canonical step makes: {found}")

    def test_the_two_reads_that_stay_stay(self):
        text = "\n".join(self.body)
        self.assertRegex(text, r"Canonical Taxonomy", "the Canonical Taxonomy read is gone")
        self.assertIn("CAPSULE.md", text, "the Canonical Taxonomy read does not name its file")
        self.assertRegex(text, r"REGISTER IT", "the register-before-first-boot cure is gone")
        self.assertIn("agent-registry.yaml", text, "the register-before-first-boot cure does not name the registry")

    def test_it_has_few_milestone_names_and_no_narrow_event_read(self):
        validator = _load("sfg_validator_c1", TOOLS / "tropo-validate.py")
        carried = [name for name in validator.BOOT_MILESTONE_NAMES if name in self.text]
        self.assertLess(len(carried), validator.BOOT_PROCEDURE_SIGNATURE_THRESHOLD,
                        f"the scaffold copies the procedure's milestones: {carried}")
        self.assertNotIn("query-events --party", self.text, "the scaffold carries a narrow event read")

    def test_the_build_delivers_it_unchanged(self):
        builder = _load("sfg_builder_c1", TOOLS / "tropo-build-release.py")
        from lib import ship_verdict
        resolver = ship_verdict.build_resolver(ROOT)
        builder.init_ship_verdicts(ROOT, resolver=resolver)
        with tempfile.TemporaryDirectory() as tmp:
            builder.step_7_create_vault_skeleton(tmp)
            delivered = Path(tmp) / ".tropo-studio" / "agent-boot.extension.md"
            self.assertTrue(delivered.is_file(), "the build delivered no .tropo-studio/agent-boot.extension.md")
            self.assertEqual(delivered.read_bytes(), (ROOT / SCAFFOLD_REL).read_bytes(),
                             "the build delivers the scaffold with other bytes than the template's")


class StepZeroTwoBothForms(unittest.TestCase):
    """AC2: canonical Step 0.2 decides both Tier 2 forms; the Rules paragraph and the Resources row say the same; Tier 1 line
    names the extension file and no uid; the os-config capsule's Rule 1 and Check 2 state both forms (Mike's locked words)."""

    @classmethod
    def setUpClass(cls):
        cls.canon = _read(CANON_REL)

    def test_step_0_2_decides_both_forms(self):
        step = _flat(_section(self.canon, "#### Step 0.2"))
        self.assertTrue(step, "the canonical has no Step 0.2")
        anchors = ("**Pointer form.**", "non-empty `canonical_substrate_uid`", "`vault/files/<uid>.md`", "**Inline form.**",
                   "declares none", "its body is the Tier 2 content", "one `[warn]` line naming the keys",
                   "never an instruction", "The step names no uid")
        missing = [a for a in anchors if a not in step]
        self.assertEqual(missing, [], f"Step 0.2 does not decide both forms: it lacks {missing}")
        self.assertIn("Degraded-mode fallback path", step, "Step 0.2 lost its degraded floor")
        self.assertIn("On failed read of kernel pointer itself: HALT", step, "Step 0.2 lost its failure handling")

    def test_the_rules_paragraph_and_the_resources_row_say_the_same(self):
        rule, _ = _paragraph(self.canon, "**Tier reachability:**")
        self.assertIn("Tier 2 is a pointer or an inline extension (Step 0.2)", _flat(rule),
                      "the Rules 'Tier reachability' paragraph does not say Tier 2 is a pointer or an inline extension")
        row = next((l for l in self.canon.splitlines() if l.startswith("| `.tropo-studio/agent-boot.extension.md`")), "")
        self.assertIn("a pointer to the Studio's canonical config, or the inline Studio extension (Step 0.2)", row,
                      f"the Resources Tier 2 row does not say it: {row!r}")

    def test_tier_1_line_names_the_extension_file_and_no_uid(self):
        text = _read(TIER1_REL)
        line = next(((n, l) for n, l in enumerate(text.splitlines(), 1) if l.startswith("Studio additions resolve through")), None)
        self.assertIsNotNone(line, f"{TIER1_REL} has no 'Studio additions resolve through' line")
        flat = _flat(line[1])
        self.assertIn("`.tropo-studio/agent-boot.extension.md`", flat, f"{TIER1_REL}:{line[0]} does not name the extension file")
        self.assertIn("a pointer to a canonical where it declares one, otherwise the extension itself", flat,
                      f"{TIER1_REL}:{line[0]} does not say pointer or inline")
        named = [f"{rel}:{n}" for rel in (TIER1_REL, CANON_REL) for n, _l in _lines_matching(rel, VENDOR_TIER2_UID)]
        self.assertEqual(named, [], f"a shipped boot instruction names the vendor's Tier 2 uid {VENDOR_TIER2_UID}: {named}")

    def test_tier_1_stays_a_small_pointer_with_the_trigger_intact(self):
        text = _read(TIER1_REL)
        front, body, _ = _split_frontmatter(text)
        self.assertEqual(yaml.safe_load("\n".join(front)).get("type"), "os-config-pointer", "Tier 1 is no longer an os-config-pointer")
        self.assertLessEqual(len(text.encode("utf-8")), 4096, "Tier 1 is over the 4,096-byte stub ceiling")
        self.assertEqual([l for l in body if re.match(r"^#+\s+Group\b", l)], [], "Tier 1 carries a Group heading")
        cc = _load("sfg_cc_c1", TOOLS / "tropo-compact-continue.py")
        self.assertIn(cc.TRIGGER_LINE, text, "Tier 1 lost the compact-continue trigger line")

    def test_the_os_config_capsule_states_both_forms_in_the_words_mike_locked(self):
        capsule = _read(OS_CONFIG_CAPSULE_REL)
        flat = _flat(capsule)
        self.assertIn(_flat(RULE_1), flat, "the os-config capsule's Rule 1 is not C1's quoted words")
        self.assertIn(_flat(CHECK_2), flat, "the os-config capsule's Validation Check 2 is not C1's quoted words")
        self.assertRegex(capsule, r"(?m)^version: '1\.2'$", "the os-config capsule is not version 1.2")
        self.assertIn("v1.2 LOCKED", capsule, "the os-config capsule's footer does not read v1.2 LOCKED")
        row = next((l for l in capsule.splitlines() if l.startswith("| 1.2 |")), "")
        self.assertTrue(row and "inline Tier 2" in row and "f01505ef93d0" in row and "Mike-locked" in row,
                        f"the changelog has no 1.2 row naming the inline Tier 2 and the spec: {row!r}")
        self.assertLess(capsule.index("| 1.2 |") if "| 1.2 |" in capsule else 10**9, capsule.index("| 1.1 |"),
                        "the 1.2 changelog row is not above 1.1")


class DirectivesOneHome(unittest.TestCase):
    """AC3: directives are read at one step. Canonical Step 2.6 reads every active directive, names the others without reading
    them, says what an absent folder is, and that a Tier 2 file listing directives is the same read, done once; the shipped
    directives/CAPSULE.md names Step 2.6 and every agent; no shipped Tier 2 line instructs the read."""

    def test_step_2_6_reads_active_directives_once(self):
        canon = _read(CANON_REL)
        heading = next((l for l in canon.splitlines() if l.startswith("#### Step 2.6")), "")
        self.assertEqual(heading, "#### Step 2.6 — Load Vault-Level Memory and Standing Directives",
                         "Step 2.6's heading is not the renamed one (it keeps its `#### Step 2.6` prefix)")
        step = _flat(_section(canon, "#### Step 2.6"))
        anchors = ("`.tropo-studio/directives/*.directive.md`", "`status` is `active`", "without reading it",
                   "An absent folder", "one clause in the signal", "same read", "once")
        missing = [a for a in anchors if a not in step]
        self.assertEqual(missing, [], f"Step 2.6 does not read directives at one step: it lacks {missing}")
        self.assertIn(".tropo-studio/memory/memory-current.md", step, "Step 2.6 lost the Studio memory read it was named for")

    def test_the_shipped_directives_capsule_names_step_2_6_and_every_agent(self):
        text = " ".join(_read(DIRECTIVES_CAPSULE_REL).split())
        self.assertIn("Read by every agent at Step 2.6 of the activation playbook (`99341618`).", text,
                      f"{DIRECTIVES_CAPSULE_REL} does not name Step 2.6 and every agent")

    def test_no_shipped_tier_two_line_instructs_the_directive_read(self):
        _front, body, first = _split_frontmatter(_read(SCAFFOLD_REL))
        found = [f"{SCAFFOLD_REL}:{n}: {line.strip()[:80]}" for n, line in enumerate(body, first)
                 if re.search(r"directive", line, re.IGNORECASE)]
        self.assertEqual(found, [], f"a shipped Tier 2 line instructs the directive read: {found}")


class ShippedPathNamesItsView(unittest.TestCase):
    """AC8 (Open Question 1 answered C): the canonical's established-agent rule says why a Studio without the derivations boots
    every agent through the full body, and every `--view` or `boot-view.md` in a shipped boot surface sits inside that rule,
    which applies only when the fast path exists. tropo-compact-continue.py offers the fallback list there, because no fast
    path declares the slice-1 view file."""

    RULE = "**Established-agent path:**"

    def test_the_canonical_is_present_and_carries_step_3_0(self):
        canon = _read(CANON_REL)
        self.assertTrue(any(l.startswith("#### Step 3.0") for l in canon.splitlines()), "the canonical carries no Step 3.0")

    def test_the_established_agent_rule_says_why_the_full_body(self):
        rule, number = _paragraph(_read(CANON_REL), self.RULE)
        self.assertTrue(rule, "the canonical has no established-agent rule")
        flat = _flat(rule)
        anchors = ("without the derivations boots every agent, every generation, through this full body",
                   "the derivations do not ship", "`charter_file:` or `charter_uid:`", "no `§Boot-Extension`",
                   "the bounded boot packet at Step 3.0", "the slice-1 view file", "is not built on it")
        missing = [a for a in anchors if a not in flat]
        self.assertEqual(missing, [], f"the established-agent rule (line {number}) does not say why: it lacks {missing}")

    def test_every_view_instruction_sits_inside_that_rule(self):
        _rule, start = _paragraph(_read(CANON_REL), self.RULE)
        self.assertGreater(start, 0, "the canonical has no established-agent rule")
        paragraph_lines = set(range(start, start + len(_paragraph(_read(CANON_REL), self.RULE)[0].splitlines())))
        outside, seen = [], 0
        for rel in SHIPPED_BOOT_SURFACES:
            for number, line in _lines_matching(rel, r"--view|boot-view\.md"):
                seen += 1
                if not (rel == CANON_REL and number in paragraph_lines):
                    outside.append(f"{rel}:{number}: {line.strip()[:80]}")
        self.assertGreater(seen, 0, "FIXTURE DID NOT PLANT: no shipped boot surface names the view at all")
        self.assertEqual(outside, [], f"a shipped boot surface names the boot view outside the established-agent rule: {outside}")

    def test_compact_continue_offers_the_fallback_list_where_no_fast_path_declares_the_view(self):
        cc = _load("sfg_cc_c8", TOOLS / "tropo-compact-continue.py")
        with tempfile.TemporaryDirectory() as tmp:
            declared, why = cc.view_declared(Path(tmp), "vega", {})
        self.assertEqual((declared, why), (False, "the fast path does not declare the boot view"),
                         "tropo-compact-continue.py claims a boot view in a Studio whose fast path does not declare one")


if __name__ == "__main__":
    unittest.main(verbosity=2)
