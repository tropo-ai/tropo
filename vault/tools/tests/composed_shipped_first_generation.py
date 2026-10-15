#!/usr/bin/env python3
"""AC9 of dev-spec f01505ef93d0 (the shipped first-generation path): the path end to end on a
throwaway candidate box. Written by a Talos T114 sub-builder, 2026-10-09.

usage: python3 -B vault/tools/tests/composed_shipped_first_generation.py [--control flag-only-skip]
           [--commit SHA] [--keep] [unittest arguments]

No required argument. The commit under test is HEAD of the tree this file sits in (under tropo-verify,
the worktree it makes at the commit being verified); --commit exists only for a person running it by
hand. The scratch space is ONE tempfile.mkdtemp this module creates and removes (--keep leaves it, for
a person debugging, and prints its path). Every subprocess runs with TMPDIR inside that folder, so the
candidate builder's own source workspace (a mkdtemp it never removes) is removed with it.

Each step is one test method, run in order (unittest sorts them by name):

  01  build a candidate box: tropo-build-candidate-box.py --out <mkdtemp>/candidate --commit <sha>
  02  .claude/settings.json and .gemini/settings.json exist in the box, and they, root CLAUDE.md,
      AGENTS.md, START-TROPO.md, GEMINI.md and .cursorrules carry TRIGGER_LINE (AC6's box half)
  02a NOT IN AC9'S LIST (Argus's ruling f015259786f4 item 3): the plain validator on the index-less
      box refuses, exit 2, and its output names the first-use command; the step records it as printed
  02b NOT IN AC9'S LIST (same ruling): that EXACT command, parsed from 02a's output by
      first_use_command() and run from the box root, recorded as printed. AC9 orders the validator
      before any index build, but the validator refuses by design until vault/00-index.jsonl exists
  03  the box's own tropo-validate.py --vault-path <box> -v, plain (no --customer, no --release):
      its Compact-Continue section has no FAIL and carries the three INFO lines of AC5, exactly
  04  a skill-shaped agent (vault/skills/tropo-create-executive-agent.md: charter, briefing, activation
      with charter_file, agent memory, sessions, AGENTS.md, CAPSULE.md, a row under agents: in the
      registry keyed by the charter's uid; no party_uid anywhere) and one active directive
  05  tropo-lineage.py born --no-commit (G1)
  06  tropo-rebuild-index.py --apply
  07  tropo-orient.py --boot --as <slug> --generation G1 --packet --bounded succeeds as Argus's ruling
      f015259786f4 item 4 reads "ok true": exit 0, view.kind == 'orient-boot-bounded/2', NO "ok" key
      at all (a good packet has none, and none is added; a refusal is {"ok": false}, exit 1, and fails
      the step), and the packet's viewer principal and principal_for both the registry row's key (AC7)
  08  a completed activation run is written; tropo-compact-continue.py --agent <slug> --generation G1
      --activation-run <run> exits 0, prints a read list and leaves exactly one born row in the lineage
  09  .claude/settings.json is deleted and the section FAILs once, naming it

Argus accepted both departures from AC9's text (ruling f015259786f4 items 3 and 4); the wording of AC7
and AC9 waits for Mike's amendment. FirstUseRefusalParsing unit-tests first_use_command() against the
validator's real refusal text, with no box.

Every step's command, exit and output digests (and each check's facts) print as ONE JSON document on
stdout from tearDownClass, before unittest's summary, so a receipt's output digest covers them.

--control flag-only-skip: prints `CONTROL APPLIED: flag-only-skip` (tropo-verify's CONTROL_AIM_MARKER)
before it builds, then gives the BOX's own tropo-validate.py today's flag-only skip (the anchor of the
same-named case in acceptance_control_shipped_first_generation.py, placed exactly once), so step 03
must fail.

The shell variables a calling session leaks (TROPO_BOOT_READ_* and every other TROPO_*, GIT_*,
PYTHONPATH) are unset for every subprocess: TROPO_BOOT_READ_* makes continuation refuse
('unsupported or mismatched observed session/root').

Real run: tropo-verify --timeout 3600 (a candidate build plus two full validator runs).
Without a box: `... composed_shipped_first_generation.py FirstUseRefusalParsing` runs only the unit tests.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
TREE = TOOLS.parents[1]

SCHEMA = "tropo.composed-shipped-first-generation/1"
CONTROLS = ("flag-only-skip",)
SLUG = "nimbus"
CC_SECTION = "--- Compact-Continue Trigger Copy"
HOOK_FILES = (".claude/settings.json", ".gemini/settings.json")
ROOT_SURFACES = ("CLAUDE.md", "AGENTS.md", "START-TROPO.md", "GEMINI.md", ".cursorrules")
DERIVATION_REASON = ("absent by design: the build excludes per-Studio boot derivations "
                     "(PER_STUDIO_BOOT_DERIVATIONS); no trigger delivery claimed")
EXPECTED_INFO = (
    f"[INFO] .tropo/boot-digest.md — {DERIVATION_REASON}",
    f"[INFO] .tropo/boot-fast-path.md — {DERIVATION_REASON}",
    "[INFO] .codex/hooks.json — installed Studio config, not shipped; Codex reads the trigger from "
    "AGENTS.md; no hook delivery claimed",
)
READ_LIST_MARK = "READ LIST"
#: Ruling f015259786f4 item 4: what a good bounded boot packet's view says it is.
BOUNDED_VIEW_KIND = "orient-boot-bounded/2"
#: The validator's first-use refusal: its headline, and the line its one cure follows.
REFUSAL_HEADLINE = "has no index yet"
REFUSAL_CURE_INTRO = "Run this once"
REGISTRY_REL = Path(".tropo-studio") / "registries" / "agent-registry.yaml"
PRINCIPAL_PROBE = ("import sys\n"
                   "sys.path.insert(0, sys.argv[1] + '/vault/tools')\n"
                   "from pathlib import Path\n"
                   "from lib.orient_boot_current import principal_for\n"
                   "print(principal_for(Path(sys.argv[1]), sys.argv[2]))\n")


def _sha(text) -> str:
    if isinstance(text, str):
        text = text.encode("utf-8", errors="replace")
    return hashlib.sha256(text).hexdigest()


def _env(root: Path) -> dict:
    """No inherited GIT_*/TROPO_* (TROPO_BOOT_READ_* among them)/PYTHONPATH; TMPDIR and the tool-run
    telemetry inside the run's own folder, so nothing a step makes outlives the run."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "TROPO_")) and k not in ("PYTHONPATH", "CLAUDE_ENV_FILE")}
    env.update(TMPDIR=str(root / "tmp"), TROPO_TELEMETRY_ROOT=str(root / "telemetry"), TROPO_ORIGIN="test")
    return env


def _uid() -> str:
    """A 12-hex uid that YAML reads as a string (it starts with a letter)."""
    return secrets.choice("abcdef") + secrets.token_hex(6)[1:]


def _section(output: str) -> list:
    """The Compact-Continue section's lines, header excluded, up to the next section."""
    lines = output.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith(CC_SECTION)]
    if not starts:
        return []
    body = []
    for line in lines[starts[0] + 1:]:
        if line.startswith("--- "):
            break
        body.append(line)
    return body


def first_use_command(output: str):
    """The command the validator's first-use refusal names, exactly as printed, or None.

    The refusal (tropo-validate.py, the no-index precondition) prints a headline saying the Studio
    has no index yet, then 'Run this once, from the Studio root:' and the cure as the next non-blank,
    indented line. Pure: it reads text and runs nothing. None when the headline is absent, when no
    such line follows, or when what follows is not indented as a command.
    """
    lines = output.splitlines()
    if not any(REFUSAL_HEADLINE in line for line in lines):
        return None
    for index, line in enumerate(lines):
        if line.strip().startswith(REFUSAL_CURE_INTRO):
            for following in lines[index + 1:]:
                if following.strip():
                    return following.strip() if following[:1].isspace() else None
            return None
    return None


def _validator():
    """This tree's tropo-validate.py, loaded the way its suites load it."""
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location("composed_sfg_validator", TOOLS / "tropo-validate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _harness_case(name: str) -> dict:
    spec = importlib.util.spec_from_file_location(
        "composed_sfg_controls", TESTS / "acceptance_control_shipped_first_generation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CASES[name]


class ComposedShippedFirstGeneration(unittest.TestCase):
    """AC9's steps, in order, over one candidate box. main() sets CONTROL, COMMIT and KEEP."""

    CONTROL = None
    COMMIT = None
    KEEP = False
    root = None
    box = None
    env = None
    steps: list = []
    state: dict = {}
    doc: dict = {}

    # ------------------------------------------------------------------ plumbing
    @classmethod
    def setUpClass(cls):
        cls.root = Path(tempfile.mkdtemp(prefix="composed-shipped-first-generation-")).resolve()
        for name in ("tmp", "telemetry"):
            (cls.root / name).mkdir()
        cls.env = _env(cls.root)
        cls.steps = []
        cls.state = {}
        cls.doc = {"schema": SCHEMA, "spec": "f01505ef93d0", "criterion": "AC9", "control": cls.CONTROL,
                   "root": str(cls.root), "kept": cls.KEEP, "steps": cls.steps}
        if cls.CONTROL:
            print(f"CONTROL APPLIED: {cls.CONTROL}: the box's own vault/tools/tropo-validate.py gets "
                  f"today's flag-only skip after the build; step 03 must fail", flush=True)

    @classmethod
    def tearDownClass(cls):
        removed = None
        if not cls.KEEP and cls.root is not None:
            shutil.rmtree(cls.root, ignore_errors=True)
            removed = not cls.root.exists()
        cls.doc["scratch_removed"] = removed
        print(json.dumps(cls.doc, indent=2, sort_keys=True), flush=True)
        if cls.KEEP:
            print(f"KEPT: {cls.root}", file=sys.stderr, flush=True)

    def run_step(self, name: str, argv, cwd: Path, timeout: int = 1800, ok=(0,)):
        """One command, recorded with its exit and output digests whatever happens."""
        argv = [str(a) for a in argv]
        record = {"step": name, "command": argv, "cwd": str(cwd)}
        self.steps.append(record)
        started = time.monotonic()
        try:
            proc = subprocess.run(argv, cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
                                  env=self.env)
        except subprocess.TimeoutExpired as exc:
            record.update(exit=None, timed_out=True, seconds=round(time.monotonic() - started, 1))
            self.fail(f"{name}: timed out after {timeout}s ({exc})")
        record.update(exit=proc.returncode, stdout_sha256=_sha(proc.stdout), stderr_sha256=_sha(proc.stderr),
                      seconds=round(time.monotonic() - started, 1),
                      stdout_tail=proc.stdout[-1200:], stderr_tail=proc.stderr[-1200:])
        if ok is not None and proc.returncode not in ok:
            self.fail(f"{name}: exit {proc.returncode}: {proc.stderr[-600:] or proc.stdout[-600:]}")
        return proc

    def note(self, name: str, **facts) -> dict:
        record = {"step": name, "command": None, **facts}
        self.steps.append(record)
        return record

    def need_box(self):
        if self.box is None or not self.box.is_dir():
            self.skipTest("no candidate box: step 01 did not build one")

    def validator_section(self, name: str) -> list:
        box = self.box
        proc = self.run_step(name, [sys.executable, "-B", box / "vault/tools/tropo-validate.py",
                                    "--vault-path", box, "-v"], cwd=box, timeout=1800, ok=None)
        body = _section(proc.stdout)
        self.steps[-1]["section"] = body[:40]
        self.assertTrue(body, f"{name}: no Compact-Continue section in the validator's output")
        return body

    # ------------------------------------------------------------------ the steps
    def test_01_build_candidate_box(self):
        commit = self.COMMIT or subprocess.run(["git", "-C", str(TREE), "rev-parse", "HEAD"],
                                               capture_output=True, text=True, env=self.env).stdout.strip()
        self.assertRegex(commit, r"^[0-9a-f]{40}$", "the commit under test")
        self.doc["commit"] = commit
        out = self.root / "candidate"
        self.run_step("01 build the candidate box", [sys.executable, "-B", TOOLS / "tropo-build-candidate-box.py",
                      "--out", out, "--commit", commit], cwd=TREE, timeout=3600)
        box = out / "box"
        self.assertTrue(box.is_dir(), "the builder exited 0 and left no box")
        manifest = json.loads((out / "CANDIDATE-BOX-MANIFEST.json").read_text(encoding="utf-8"))
        self.doc["package_sha256"] = manifest.get("package_sha256")
        type(self).box = box
        self.assertTrue((box / ".tropo/update-source.json").is_file(), "the box is a recipient package")
        if self.CONTROL:
            case = _harness_case(self.CONTROL)
            target = box / case["file"]
            text = target.read_text(encoding="utf-8")
            hits = text.count(case["old"])
            if hits != 1:
                print(f"CONTROL REFUSED: {self.CONTROL}: the anchor places {hits} times in the box's "
                      f"{case['file']}", flush=True)
                self.fail(f"control {self.CONTROL} could not be placed ({hits} anchors)")
            target.write_text(text.replace(case["old"], case["new"], 1), encoding="utf-8")
            self.note("control placed", control=self.CONTROL, file=case["file"])
            print(f"CONTROL APPLIED: {self.CONTROL}: placed once in the box's {case['file']}", flush=True)

    def test_02_trigger_surfaces_in_the_box(self):
        self.need_box()
        box = self.box
        # The validator's own reader of the contract and its own comparison, from the tree the box was
        # built from: TRIGGER_LINE is read out of the BOX's tropo-compact-continue.py.
        validator = _validator()
        trigger, _surfaces, error = validator._load_compact_continue_contract(box)
        self.assertFalse(error, f"the box's trigger contract: {error}")
        normal = validator._normalize_trigger_text
        facts = {}
        for rel in HOOK_FILES + ROOT_SURFACES:
            path = box / rel
            facts[rel] = {"exists": path.is_file(),
                          "carries_trigger": path.is_file()
                          and normal(trigger) in normal(path.read_text(encoding="utf-8", errors="replace"))}
        self.note("02 trigger surfaces in the box", surfaces=facts)
        for rel in HOOK_FILES:
            self.assertTrue(facts[rel]["exists"], f"{rel} is not in the box")
        missing = [rel for rel, fact in facts.items() if not fact["carries_trigger"]]
        self.assertEqual(missing, [], "surfaces in the box without TRIGGER_LINE")

    DEVIATION = ("not in AC9's step list; accepted by Argus, ruling f015259786f4 item 3: the validator "
                 "refuses (exit 2) until vault/00-index.jsonl exists, so the index is built first with the "
                 "command the refusal prints; AC9's wording waits for Mike's amendment")

    def test_02a_plain_validator_refuses_on_the_index_less_box(self):
        """A customer's first plain run meets this refusal, so the composed path asserts it."""
        self.need_box()
        box = self.box
        self.assertFalse((box / "vault/00-index.jsonl").exists(), "the box ships with no index")
        proc = self.run_step("02a tropo-validate.py plain on the index-less box (refusal)",
                             [sys.executable, "-B", box / "vault/tools/tropo-validate.py", "--vault-path", box,
                              "-v"], cwd=box, timeout=600, ok=None)
        command = first_use_command(proc.stdout + proc.stderr)
        self.steps[-1].update(deviation=self.DEVIATION, first_use_command_as_printed=command)
        type(self).state["first_use_command"] = command
        self.assertEqual(proc.returncode, 2, "the first-use refusal's exit")
        self.assertIsNotNone(command, "the refusal names no first-use command")

    def test_02b_first_use_index_build(self):
        """The EXACT command 02a's refusal printed, run from the box root as the refusal says."""
        self.need_box()
        box = self.box
        command = self.state.get("first_use_command")
        self.assertIsNotNone(command, "step 02a captured no first-use command")
        self.run_step("02b the first-use command, as the validator printed it", shlex.split(command),
                      cwd=box, timeout=1200)
        self.steps[-1].update(deviation=self.DEVIATION, command_as_printed=command)
        self.assertTrue((box / "vault/00-index.jsonl").is_file(), "the first-use build left no index")

    def test_03_plain_validator_run_skips_out_loud(self):
        self.need_box()
        body = self.validator_section("03 tropo-validate.py plain on the box")
        fails = [line.strip() for line in body if "[FAIL]" in line]
        self.assertEqual(fails, [], "the plain run's Compact-Continue section FAILs")
        findings = [line.strip() for line in body if line.startswith("  [")]
        for line in EXPECTED_INFO:
            self.assertIn(line, findings)

    def test_04_skill_shaped_agent_and_active_directive(self):
        self.need_box()
        box = self.box
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        uids = {"charter": _uid(), "briefing": _uid(), "activation": _uid(), "directive": _uid()}
        home = box / "agents" / SLUG
        (home / "workspace").mkdir(parents=True)
        templates = box / "vault" / "templates"
        names = {"charter": f"{SLUG}-charter.md", "briefing": f"{SLUG}-briefing.md",
                 "activation": f"{SLUG}-activation.md"}
        written = []
        for kind, name in names.items():
            text = (templates / f"tropo-executive-{kind}.template.md").read_text(encoding="utf-8")
            for old, new in (("[uid as minted by tropo-mint-id.py]", uids[kind]), ('"[uid]"', f'"{uids[kind]}"'),
                             ("[agent-name]", SLUG), ("[Agent Name]", SLUG.title()),
                             ("[founder-name]", "composed-owner"), ("[Founder Name]", "Composed Owner"),
                             ("[YYYY-MM-DD]", today)):
                text = text.replace(old, new)
            (home / name).write_text(text, encoding="utf-8")
            written.append(f"agents/{SLUG}/{name}")
        memory = (templates / "tropo-memory.template.md").read_text(encoding="utf-8")
        for old, new in (("[agent-slug]", SLUG), ("[Agent Name]", SLUG.title()),
                         ("[founder-name]", "composed-owner"), ("[YYYY-MM-DD]", today)):
            memory = memory.replace(old, new)
        (home / ".tropo-capsule" / "memory").mkdir(parents=True)
        (home / ".tropo-capsule" / "memory" / "agent-memory.md").write_text(memory, encoding="utf-8")
        sessions = (templates / "tropo-sessions.template.md").read_text(encoding="utf-8")
        (home / "sessions.md").write_text(sessions.replace("[Agent Name]", SLUG.title())
                                          .replace("[agent-name]", SLUG), encoding="utf-8")
        shutil.copy2(templates / "AGENTS.md", home / "AGENTS.md")
        (home / "CAPSULE.md").write_text(
            f"---\nfolder_type: workspace\nowner: {SLUG}\nwrite_access: [{SLUG}, composed-owner]\n---\n\n"
            f"# {SLUG.title()} workspace\n", encoding="utf-8")
        written += [f"agents/{SLUG}/.tropo-capsule/memory/agent-memory.md", f"agents/{SLUG}/sessions.md",
                    f"agents/{SLUG}/AGENTS.md", f"agents/{SLUG}/CAPSULE.md"]
        activation = (home / names["activation"]).read_text(encoding="utf-8")
        self.assertIn("charter_file:", activation)
        self.assertNotIn("party_uid", activation)
        self.assertNotIn("principal_uid", activation)
        import yaml
        registry_path = box / REGISTRY_REL
        registry = yaml.safe_load(registry_path.read_text(encoding="utf-8")) or {}
        self.assertIsInstance(registry.get("agents"), dict, "the box's registry has an agents: map")
        registry["agents"][uids["charter"]] = {
            "type": "agent", "name": SLUG, "generation-prefix": "G", "class": "personal",
            "purpose": "a customer's own agent (AC9 fixture)", "status": "active",
            "path": f"agents/{SLUG}/{SLUG}-activation.md", "owner": "composed-owner", "commissioned": today}
        registry_path.write_text(yaml.safe_dump(registry, sort_keys=False, allow_unicode=True), encoding="utf-8")
        directive = box / ".tropo-studio" / "directives" / "composed-canary.directive.md"
        directive.parent.mkdir(parents=True, exist_ok=True)
        directive.write_text(
            f"---\nuid: {uids['directive']}\ntitle: \"Composed canary\"\ntype: directive\nstatus: active\n"
            f"owner: composed-owner\ncreated: \"{today}\"\nscope: all-agents\n---\n\n# Composed canary\n\n"
            "Put the line COMPOSED-CANARY-ACTIVE in your startup signal.\n", encoding="utf-8")
        written += [REGISTRY_REL.as_posix(), directive.relative_to(box).as_posix()]
        type(self).state.update(uids=uids, registry_key=uids["charter"])
        self.note("04 a skill-shaped agent and an active directive", agent=SLUG, uids=uids, written=written)

    def test_05_born(self):
        self.need_box()
        box = self.box
        proc = self.run_step("05 tropo-lineage.py born --no-commit", [sys.executable, "-B",
                             box / "vault/tools/tropo-lineage.py", "--root", box, "born", "--agent", SLUG,
                             "--by", "composed-ac9", "--no-commit"], cwd=box, timeout=600)
        generation = json.loads(proc.stdout.strip().splitlines()[0]).get("generation")
        type(self).state["generation"] = generation
        self.assertEqual(generation, "G1")

    def test_06_rebuild_index(self):
        self.need_box()
        box = self.box
        self.run_step("06 tropo-rebuild-index.py --apply", [sys.executable, "-B",
                      box / "vault/tools/tropo-rebuild-index.py", "--apply", "--vault-path", box],
                      cwd=box, timeout=1200)
        self.assertTrue((box / "vault/00-index.jsonl").is_file(), "the rebuild left no index")

    def test_07_bounded_boot_packet(self):
        self.need_box()
        box = self.box
        generation = self.state.get("generation", "G1")
        proc = self.run_step("07 tropo-orient.py --boot --packet --bounded", [sys.executable, "-B",
                             box / "vault/tools/tropo-orient.py", "--boot", "--as", SLUG, "--generation",
                             generation, "--packet", "--bounded"], cwd=box, timeout=600, ok=None)
        try:
            answer = json.loads(proc.stdout or "{}")
        except ValueError:
            answer = {}
        # Argus's ruling f015259786f4 item 4 reads AC7's "ok true": exit 0, view.kind is the bounded
        # boot view, and no "ok" key at all (a good packet carries none and none is added; a refusal
        # prints {"ok": false, "error": ...} and exits 1). AC7's wording waits for Mike's amendment.
        answer = answer if isinstance(answer, dict) else {}
        kind = (answer.get("view") or {}).get("kind") if isinstance(answer.get("view"), dict) else None
        viewer = ((answer.get("evidence") or {}).get("viewer") or {}).get("principal_uid")
        self.steps[-1].update(view_kind=kind, ok_key_present="ok" in answer, packet_error=answer.get("error"),
                              viewer_principal=viewer, packet_bytes=len(proc.stdout),
                              reading="ruling f015259786f4 item 4")
        probe = self.run_step("07 principal_for in the box", [sys.executable, "-B", "-c", PRINCIPAL_PROBE,
                              box, SLUG], cwd=box, timeout=120, ok=None)
        self.assertEqual(proc.returncode, 0, f"the bounded boot packet's exit: {answer.get('error')}")
        self.assertNotIn("ok", answer, "a good bounded packet carries no ok key")
        self.assertEqual(kind, BOUNDED_VIEW_KIND, "the packet's view.kind")
        self.assertEqual(viewer, self.state.get("registry_key"), "the packet's viewer is the row's key")
        self.assertEqual(probe.stdout.strip(), self.state.get("registry_key"), "principal_for is the row's key")

    def test_08_continuation(self):
        self.need_box()
        box = self.box
        generation = self.state.get("generation", "G1")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        run_rel = Path("playbook-runs") / f"agent-activation-{SLUG}-{generation}-{now[:10]}"
        rows = [{"event": "run_created", "run_uid": secrets.token_hex(4), "agent": SLUG, "generation": generation,  # RUN-RECORD DEFERRAL MARKER (3d430852): a synthesized boot run record, as tropo-boot-run.py mints its own
                 "vault_root": str(box), "timestamp": now, "status": "active"},
                {"event": "activation_entry_opened", "generation": generation, "timestamp": now}]
        rows += [{"event": "milestone_fired", "milestone": milestone, "group": f"Group {n}", "timestamp": now}
                 for n, milestone in enumerate(("Boot Config Chain Complete", "Identity Gates Clear",
                                                "Context Loaded", "Operationally Grounded",
                                                "Diagnostic Complete"))]
        rows.append({"event": "milestone_fired", "milestone": "Agent Active", "group": "Group 5",
                     "timestamp": now, "run_status": "complete"})
        (box / run_rel).mkdir(parents=True)
        (box / run_rel / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.note("08 a completed activation run", run=run_rel.as_posix(), rows=len(rows))
        proc = self.run_step("08 tropo-compact-continue.py", [sys.executable, "-B",
                             box / "vault/tools/tropo-compact-continue.py", "--studio", box, "--agent", SLUG,
                             "--generation", generation, "--activation-run", run_rel], cwd=box, timeout=600)
        self.assertIn(READ_LIST_MARK, proc.stdout, "continuation printed no read list")
        lineage = box / "agents" / SLUG / "lineage.jsonl"
        born = [json.loads(line) for line in lineage.read_text(encoding="utf-8").splitlines()
                if line.strip() and json.loads(line).get("t") == "born"]
        self.steps[-1]["born_rows"] = len(born)
        self.assertEqual(len(born), 1, "continuation must leave exactly one born row")

    def test_09_missing_hook_fails_once(self):
        self.need_box()
        box = self.box
        (box / ".claude/settings.json").unlink()
        self.note("09 delete .claude/settings.json")
        body = self.validator_section("09 tropo-validate.py plain on the box, hook deleted")
        fails = [line.strip() for line in body if line.startswith("  [FAIL]")]
        self.assertEqual(len(fails), 1, f"the section's FAIL findings: {fails}")
        self.assertTrue(fails[0].startswith("[FAIL] .claude/settings.json "), fails[0])
        self.assertTrue(any("1 trigger defect(s)" in line for line in body if not line.startswith("  ")), body[:3])


class FirstUseRefusalParsing(unittest.TestCase):
    """first_use_command() against the validator's REAL refusal text, made without a box: this tree's
    tropo-validate.py run on a bare temporary Studio (vault/, .tropo/, an empty
    vault/tools/tropo-rebuild-index.py and no index), which is exactly its first-use precondition."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory(prefix="composed-sfg-refusal-") as tmp:
            studio = Path(tmp)
            (studio / ".tropo").mkdir()
            (studio / "vault" / "tools").mkdir(parents=True)
            (studio / "vault" / "tools" / "tropo-rebuild-index.py").write_text("", encoding="utf-8")
            env = _env(studio)
            (studio / "tmp").mkdir()
            (studio / "telemetry").mkdir()
            cls.proc = subprocess.run([sys.executable, "-B", str(TOOLS / "tropo-validate.py"), "--vault-path",
                                       str(studio), "-v"], capture_output=True, text=True, timeout=300, env=env)
        cls.text = cls.proc.stdout + cls.proc.stderr

    def test_the_real_refusal_names_its_command(self):
        self.assertEqual(self.proc.returncode, 2, self.text[-500:])
        command = first_use_command(self.text)
        self.assertIsNotNone(command, self.text)
        self.assertIn(command, [line.strip() for line in self.text.splitlines()], "returned exactly as printed")
        argv = shlex.split(command)
        script = next(part for part in argv if part.endswith(".py"))
        self.assertTrue((TREE / script).is_file(), f"the printed command runs a tool this tree has: {script}")
        self.assertIn("--apply", argv)

    def test_a_refusal_that_names_no_command_gives_none(self):
        lines = self.text.splitlines()
        intro = next(i for i, line in enumerate(lines) if line.strip().startswith(REFUSAL_CURE_INTRO))
        command_line = next(i for i in range(intro + 1, len(lines)) if lines[i].strip())
        without = "\n".join(lines[:command_line] + lines[command_line + 1:])
        self.assertIsNone(first_use_command(without), "the command line removed")
        self.assertIsNone(first_use_command("\n".join(lines[:intro])), "the cure's introduction removed")

    def test_text_that_is_not_the_refusal_gives_none(self):
        self.assertIsNone(first_use_command(""))
        self.assertIsNone(first_use_command("Run this once, from the Studio root:\n\n    python3 x.py\n"),
                          "a command without the refusal's headline is not the refusal's command")
        self.assertIsNone(first_use_command("This Studio has no index yet\nRun this once:\nnot indented\n"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AC9: the shipped first-generation path end to end.",
                                     add_help=True)
    parser.add_argument("--control", choices=CONTROLS, help="apply a named control to the box")
    parser.add_argument("--commit", help="for a person: the commit to build (default: HEAD of this tree)")
    parser.add_argument("--keep", action="store_true", help="keep the run's folder (its path is printed)")
    args, rest = parser.parse_known_args(argv)
    ComposedShippedFirstGeneration.CONTROL = args.control
    ComposedShippedFirstGeneration.COMMIT = args.commit
    ComposedShippedFirstGeneration.KEEP = args.keep
    program = unittest.main(module=__name__, argv=[sys.argv[0], *rest], verbosity=2, exit=False)
    return 0 if program.result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
