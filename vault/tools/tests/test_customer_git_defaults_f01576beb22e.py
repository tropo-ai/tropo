#!/usr/bin/env python3
"""f01576beb22e: a customer Studio gets Git defaults, and an upgrade never replaces them.

The defect (MindBridge feedback, v1.102.0, verified by argus-a206): the box shipped no
`.gitignore` at all, so a customer's first `git add -A` after an apply committed
`.tropo/flags/resident.json`, a marker naming whichever agent booted on that machine.
Another clone then failed a fast-forward on it and claimed a false resident. Every other
machine-scope product (the per-machine indexes, locks, cursors) was one `add -A` away too.

The cure has four parts, and each class below measures one:

  1. TemplateKeepsMachineScopeOutOfGit: the box's `.gitignore` comes from the static
     template `vault/templates/root-docs/gitignore` (no leading dot, so it is inert here).
     In a real repository it hides every machine-scope path and nothing a customer owns.
     The template must agree with this Studio's own root `.gitignore`, line for line, or
     name the exception (the agree-lists precedent of test_machine_local_state_untracked).
  2. ShipArtifactCarriesTheTemplate: a ship-artifact cloned from 86ffe86f (the
     `.gitattributes` record) copies it to the box root. The heavy built-box pair lives
     beside the `.gitattributes` pair in test_fresh_box_gate_e52826c5 PortablePackageTests.
  3. CustomerGitignoreIsState: an upgrade puts the customer's `.gitignore` in `skip`,
     never in `replace` or `delete` (lib/package_state_exclusions.py, a sibling dict of
     the A163 identity files with its own reason).
  4. GitDefaultsTool: `vault/tools/tropo-git-defaults.py` creates the file when absent,
     otherwise appends only the default lines whose exact stripped text is missing, under
     one header, never editing or reordering a line; dry-run by default; prints, and never
     runs, `git rm --cached` for a machine-scope path that is already tracked.

Plus UpdateWalkNamesTheTool: the update walk (166c07db) stages the plan's paths explicitly
instead of `git add -A`, and runs the tool right after the apply.

Each in-file negative control is written as its own test, so it is run every time.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

STUDIO_ROOT = Path(__file__).resolve().parents[3]
TOOLS = STUDIO_ROOT / "vault" / "tools"
TESTS = TOOLS / "tests"
for _p in (str(TESTS), str(TOOLS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from git_env import git_run, init_repo, scrubbed_env  # noqa: E402
from test_lift_and_replace_v190 import (  # noqa: E402
    _load_applier,
    _prior_manifest,
    _write_image,
)

TEMPLATE = STUDIO_ROOT / "vault" / "templates" / "root-docs" / "gitignore"
ARGO_GITIGNORE = STUDIO_ROOT / ".gitignore"
TOOL = TOOLS / "tropo-git-defaults.py"
SHIP_RECORD_UID = "f015ae53b94b"
SHIP_RECORD = STUDIO_ROOT / "vault" / "files" / f"{SHIP_RECORD_UID}.md"
GITATTRIBUTES_RECORD = STUDIO_ROOT / "vault" / "files" / "86ffe86f.md"
PLAYBOOK = STUDIO_ROOT / "vault" / "playbooks" / "166c07db.md"
KNOWN_LIMITATIONS = STUDIO_ROOT / "vault" / "templates" / "root-docs" / "KNOWN-LIMITATIONS.md"

#: Machine-scope products a customer Studio writes, one representative per pattern. Each
#: has a writer the box ships (named in the task's design and WIP pages), except the
#: secrets and OS noise, which are generic.
MACHINE_SCOPE = (
    ".tropo/flags/resident.json",
    ".tropo/flags/update-check-2026-10-06.flag",
    ".tropo/flags/uncommitted-x.flag",
    ".tropo/cache/update-manifest.json",
    "vault/00-index.jsonl",
    "vault/00-archive-index.jsonl",
    "vault/00-project-tree.jsonl",
    "vault/00-index.sqlite",
    "vault/00-index.sqlite-wal",
    "vault/00-index.sqlite-shm",
    "vault/00-index.sqlite.tmp",
    "vault/00-index.sqlite.tmp-wal",
    "vault/events/00-events-index.sqlite",
    "vault/events/00-events-index.sqlite-wal",
    "vault/events/00-events-index.sqlite-shm",
    "vault/events/.sqlite-autorebuild-cooldown.json",
    "vault/events/.cursor-cdf9b3ad.json",
    "vault/events/receipts/cdf9b3ad.jsonl",
    "00-index.sqlite",
    "vault/00-group-registry.sqlite",
    "00-tropo-nav/x.md",
    ".tropo-studio/shards/index-rebuild-run.json",
    ".tropo-studio/telemetry/spool.jsonl",
    ".tropo-studio/gardener-wall-clock.json",
    ".tropo-studio/locks/x",
    ".tropo-studio/event-writer-instance.json",
    ".tropo-studio/extract-cache/x.txt",
    ".tropo-studio/compact-continue/x.json",
    ".tropo-studio/pipeline-close/x.json",
    ".tropo-studio/lock-transactions/x.json",
    ".tropo-studio/dirty-counter.json",
    ".tropo-studio/slow-suite-runs.json",
    "playbook-runs/agent-activation-cal-C1-2026-10-06/continuation/drained-events.jsonl",
    "playbook-runs/agent-activation-cal-C1-2026-10-06/continuation/recovery.lock",
    "agents/cal/.tropo-capsule/memory/.fold.lock",
    "vault/updates/backups/1.103.0/vault/tools/x.py",
    ".migration-backup-2026-10-06/x.md",
    ".obsidian/workspace.json",
    ".DS_Store",
    "vault/.DS_Store",
    "Thumbs.db",
    "vault/tools/__pycache__/x.cpython-39.pyc",
    "loose.pyc",
    ".pytest_cache/v/x",
    ".env",
    "certs/server.pem",
    "bundle.p12",
    "credentials.json",
)

#: What must stay visible to `git status`: the tool-call log (tracked by design,
#: package_state_exclusions STATE_DIR_REASONS, spec f0159d2e3913), the Studio's own
#: content, and folders a customer may really own under the names the ruling kept
#: unanchored rules away from (dist/, build/, node_modules/, .next/, coverage/).
STAYS_VISIBLE = (
    ".tropo-studio/tool-log/m1/claude-x.jsonl",
    "vault/files/abc12345.md",
    "vault/events/00-events.jsonl",
    "vault/events/streams/x.jsonl",
    "playbook-runs/agent-activation-cal-C1-2026-10-06/run.jsonl",
    "STUDIO.md",
    ".gitattributes",
    ".obsidian/app.json",
    "dist/index.html",
    "build/out.txt",
    "node_modules/x/package.json",
    ".next/x.json",
    "coverage/lcov.info",
    "test-report.md",
    # Apple Keynote documents use the extension `.key`. `*.key` was in the secrets block
    # until Argus A209's ruling on T107's finding (2026-10-06): an ignored presentation is
    # never committed and `git status` does not say so.
    "presentations/deck.key",
)

#: Template patterns that are not lines of this Studio's own root .gitignore, each with
#: the reason. Every other template pattern must appear there verbatim.
NOT_IN_ARGO_GITIGNORE = {
    # (T107, task f01576beb22e follow-up 3: `vault/00-index.sqlite.tmp` and
    # `.tropo/cache/update-manifest.json` were named here as gaps in Argo's own .gitignore.
    # Argo's .gitignore now carries both, so neither needs an exception.)
    "vault/updates/backups/":
        "apply's backup of every file it is about to replace (tropo-apply-image.py "
        "backup_dir), a customer-side product: Argo never applies a box to itself",
}

#: Ruled out of the customer template (Argo-only, or hides a customer's real folders).
RULED_OUT = (
    "dist/", "build/", "node_modules/", ".next/", "coverage/",
    "tropo-releases/", "/test-report.md", ".claude/tropo-staged-clone/",
    ".tropo-studio/dev-home.json", ".tropo-studio/tool-log/",
    "vault/00-integrity.json", "vault/00-pm-state.json", "vault/00-index.jsonl.bak-*",
)


def _patterns(text: str) -> list:
    """Non-blank, non-comment lines, stripped: the lines git treats as rules."""
    return [ln.strip() for ln in text.splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def _touch(root: Path, rel: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x\n", encoding="utf-8")


def _fixture_repo(root: Path) -> Path:
    """A contained repository that cannot see the caller's global excludes."""
    init_repo(root)
    empty = root.parent / (root.name + "-no-global-excludes")
    empty.write_text("", encoding="utf-8")
    git_run("config", "core.excludesFile", str(empty), cwd=root)
    return root


def _untracked(root: Path) -> set:
    proc = git_run("status", "--porcelain", "--untracked-files=all", cwd=root)
    return {line[3:] for line in proc.stdout.splitlines() if line.startswith("?? ")}


class TemplateKeepsMachineScopeOutOfGit(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="git-defaults-template-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = _fixture_repo(self.tmp / "studio")
        for rel in MACHINE_SCOPE + STAYS_VISIBLE:
            _touch(self.repo, rel)

    def test_the_template_hides_every_machine_scope_path_and_nothing_the_customer_owns(self):
        shutil.copyfile(TEMPLATE, self.repo / ".gitignore")
        listed = _untracked(self.repo)
        self.assertEqual(sorted(set(MACHINE_SCOPE) & listed), [],
                         "machine-scope paths a customer's `git add -A` would commit")
        self.assertEqual(sorted(set(STAYS_VISIBLE) - listed), [],
                         "paths the template hides but a customer owns or tracks by design")

    def test_negative_control_without_the_flags_line_the_resident_marker_appears(self):
        lines = TEMPLATE.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [ln for ln in lines if ln.strip() != ".tropo/flags/"]
        self.assertEqual(len(lines) - len(kept), 1, "the control must remove exactly one line")
        (self.repo / ".gitignore").write_text("".join(kept), encoding="utf-8")
        listed = _untracked(self.repo)
        self.assertIn(".tropo/flags/resident.json", listed)

    def test_every_template_pattern_is_in_argo_gitignore_or_a_named_exception(self):
        argo = set(_patterns(ARGO_GITIGNORE.read_text(encoding="utf-8")))
        template = _patterns(TEMPLATE.read_text(encoding="utf-8"))
        unexplained = [p for p in template if p not in argo and p not in NOT_IN_ARGO_GITIGNORE]
        self.assertEqual(unexplained, [], "template patterns that agree with nothing")
        stale = [p for p in NOT_IN_ARGO_GITIGNORE if p not in template]
        self.assertEqual(stale, [], "exceptions naming a pattern the template no longer has")
        now_agreeing = [p for p in NOT_IN_ARGO_GITIGNORE if p in argo]
        self.assertEqual(now_agreeing, [], "an exception Argo's .gitignore now carries; drop it")
        self.assertEqual(len(template), len(set(template)), "a pattern is listed twice")

    def test_ruled_out_entries_are_absent(self):
        template = _patterns(TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual([p for p in template if p in RULED_OUT], [])
        self.assertEqual([p for p in template if p.startswith(("tropo-app/", "!", ".tmp-"))], [])
        self.assertEqual([p for p in template if "tool-log" in p], [],
                         ".tropo-studio/tool-log/ is tracked by design (f0159d2e3913)")

    def test_the_secrets_block_carries_a_one_line_comment(self):
        lines = [ln.strip() for ln in TEMPLATE.read_text(encoding="utf-8").splitlines()]
        for secret in (".env", "*.pem", "*.p12", "credentials.json"):
            self.assertIn(secret, lines)
        self.assertNotIn("*.key", lines, "`*.key` hides Apple Keynote documents without saying so")
        first = min(lines.index(s) for s in (".env", "*.pem", "*.p12", "credentials.json"))
        self.assertTrue(lines[first - 1].startswith("#"), "the secrets block opens without a comment")


def _frontmatter(path: Path) -> dict:
    import yaml
    text = path.read_text(encoding="utf-8")
    end = text.find("\n---", 4)
    return yaml.safe_load(text[4:end])


class ShipArtifactCarriesTheTemplate(unittest.TestCase):
    """Light half: the record, and the build's own direct-copy branch run on it."""

    def test_the_record_is_a_direct_copy_cloned_from_the_gitattributes_record(self):
        self.assertTrue(SHIP_RECORD.is_file(),
                        "the manifest loader reads vault/files/<uid>.md and nothing else")
        mine, model = _frontmatter(SHIP_RECORD), _frontmatter(GITATTRIBUTES_RECORD)
        self.assertEqual(str(mine["uid"]), SHIP_RECORD_UID)
        self.assertEqual(mine["canonical_source"], "argo-os/vault/templates/root-docs/gitignore")
        self.assertEqual(mine["output_path"], ".gitignore")
        for field in ("type", "kind", "target", "source_mode", "ship_verdict", "parent",
                      "member_of", "state"):
            with self.subTest(field=field):
                self.assertEqual(mine[field], model[field])

    def test_the_build_direct_copy_branch_puts_it_at_the_box_root(self):
        spec = importlib.util.spec_from_file_location(
            "tropo_build_release_git_defaults", TOOLS / "tropo-build-release.py")
        builder = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = builder
        spec.loader.exec_module(builder)
        builder.DRY_RUN = False
        fm = _frontmatter(SHIP_RECORD)
        entry = {k: str(fm[k]) for k in ("uid", "kind", "source_mode", "canonical_source",
                                         "output_path", "parent")}
        with tempfile.TemporaryDirectory(prefix="git-defaults-box-") as tmp:
            box = Path(tmp) / "box"
            box.mkdir()
            builder.build_from_manifest(str(box), [entry], source_tree=str(STUDIO_ROOT))
            self.assertEqual((box / ".gitignore").read_bytes(), TEMPLATE.read_bytes())
            self.assertFalse((box / "vault" / "templates" / "root-docs" / "gitignore").exists())
            empty = Path(tmp) / "without-the-record"
            empty.mkdir()
            builder.build_from_manifest(str(empty), [], source_tree=str(STUDIO_ROOT))
            self.assertFalse((empty / ".gitignore").exists())


class CustomerGitignoreIsState(unittest.TestCase):
    CUSTOMER = "# ours\nsecret-notes/\n.tropo/flags/\n"
    DEFAULTS = ".tropo/flags/\nvault/00-index.jsonl\n"

    def setUp(self) -> None:
        self.applier = _load_applier()
        from lib import package_state_exclusions as psx
        self.psx = psx
        self.tmp = Path(tempfile.mkdtemp(prefix="git-defaults-state-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = self.tmp / "studio"
        self.studio.mkdir()
        (self.studio / ".gitignore").write_text(self.CUSTOMER, encoding="utf-8")

    def test_plan_puts_a_shipped_gitignore_in_skip_never_replace(self):
        image = _write_image(self.tmp, {".gitignore": self.DEFAULTS, "vault/tools/t.py": "1"})
        prior = _prior_manifest(self.tmp, {".gitignore": self.DEFAULTS})
        plan = self.applier.plan(image_dir=image, studio_dir=self.studio, prior_manifest=prior)
        self.assertIn(".gitignore", plan["skip"])
        self.assertNotIn(".gitignore", plan["replace"])
        self.assertNotIn(".gitignore", plan["delete"])

    def test_plan_never_deletes_it_when_a_later_image_stops_shipping_it(self):
        image = _write_image(self.tmp, {"vault/tools/t.py": "1"})
        prior = _prior_manifest(self.tmp, {".gitignore": self.DEFAULTS, "vault/tools/t.py": "0"})
        plan = self.applier.plan(image_dir=image, studio_dir=self.studio, prior_manifest=prior)
        self.assertNotIn(".gitignore", plan["delete"])

    def test_apply_leaves_the_customers_file_byte_identical(self):
        image = _write_image(self.tmp, {".gitignore": self.DEFAULTS, "vault/tools/t.py": "1"})
        prior = _prior_manifest(self.tmp, {".gitignore": self.DEFAULTS})
        self.applier.apply(image_dir=image, studio_dir=self.studio, prior_manifest=prior)
        self.assertEqual((self.studio / ".gitignore").read_text(encoding="utf-8"), self.CUSTOMER)

    def test_control_without_the_state_entry_the_customers_lines_are_replaced(self):
        image = _write_image(self.tmp, {".gitignore": self.DEFAULTS, "vault/tools/t.py": "1"})
        prior = _prior_manifest(self.tmp, {".gitignore": self.DEFAULTS})
        self.assertIn(".gitignore", self.psx.STATE_FILES)
        with mock.patch.object(self.psx, "STATE_FILES", self.psx.STATE_FILES - {".gitignore"}):
            self.applier.apply(image_dir=image, studio_dir=self.studio, prior_manifest=prior)
        self.assertEqual((self.studio / ".gitignore").read_text(encoding="utf-8"), self.DEFAULTS)

    def test_the_freeze_is_root_exact(self):
        self.assertTrue(self.psx.is_studio_state(".gitignore"))
        self.assertTrue(self.psx.is_studio_state("./.gitignore"))
        for nested in ("boards/local/.gitignore", "tropo-app/.gitignore", "vault/.gitignore"):
            with self.subTest(path=nested):
                self.assertFalse(self.psx.is_studio_state(nested))

    def test_the_reason_is_its_own_and_not_the_a163_text(self):
        self.assertNotIn(".gitignore", self.psx.A163_IDENTITY_REASONS)
        self.assertIn(".gitignore", self.psx.ROOT_FREEZE_REASONS)
        reason = self.psx.why_excluded(".gitignore")
        self.assertNotIn("A163", reason)
        self.assertNotIn("identity", reason)
        self.assertIn("tropo-git-defaults.py", reason)


def _run_tool(studio: Path, template: Path, *extra: str, tool: Path = TOOL):
    return subprocess.run(
        [sys.executable, "-B", str(tool), "--studio", str(studio), "--template", str(template),
         *extra],
        env=scrubbed_env(), capture_output=True, text=True, timeout=120)


class GitDefaultsTool(unittest.TestCase):
    CUSTOMER = (
        "# my project\n"
        "secret-notes/\n"
        "\n"
        "vault/00-index.jsonl   \n"      # a default the customer already has, trailing blanks
        "*.log\n"
        "# .tropo/flags/\n"              # commented out: NOT the rule
        "vault/00-index.jsonl.old\n"     # a superstring of a default: NOT the rule
        ".DS_Store\n"
    )

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="git-defaults-tool-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = self.tmp / "studio"
        (self.studio / ".tropo").mkdir(parents=True)
        self.template = self.tmp / "image" / ".gitignore"
        self.template.parent.mkdir()
        shutil.copyfile(TEMPLATE, self.template)
        self.defaults = _patterns(self.template.read_text(encoding="utf-8"))

    @property
    def gitignore(self) -> Path:
        return self.studio / ".gitignore"

    def _ok(self, *extra: str):
        proc = _run_tool(self.studio, self.template, *extra)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc

    def test_an_absent_gitignore_is_created_from_the_template(self):
        self._ok("--apply")
        self.assertEqual(self.gitignore.read_bytes(), self.template.read_bytes())

    def test_customer_lines_stay_intact_and_in_order(self):
        self.gitignore.write_text(self.CUSTOMER, encoding="utf-8")
        self._ok("--apply")
        after = self.gitignore.read_text(encoding="utf-8")
        self.assertTrue(after.startswith(self.CUSTOMER), "a customer line was edited or moved")
        added = after[len(self.CUSTOMER):]
        header = [ln for ln in added.splitlines() if ln.startswith("#")]
        self.assertEqual(len(header), 1, "the appended block carries exactly one header comment")
        appended = _patterns(added)
        expected = [p for p in self.defaults if p not in ("vault/00-index.jsonl", ".DS_Store")]
        self.assertEqual(appended, expected, "appended lines are the missing defaults, in template order")

    def test_every_default_appears_exactly_once(self):
        self.gitignore.write_text(self.CUSTOMER, encoding="utf-8")
        self._ok("--apply")
        stripped = [ln.strip() for ln in self.gitignore.read_text(encoding="utf-8").splitlines()]
        for pattern in self.defaults:
            with self.subTest(pattern=pattern):
                self.assertEqual(stripped.count(pattern), 1)

    def test_a_commented_or_longer_line_is_not_mistaken_for_the_default(self):
        self.gitignore.write_text(self.CUSTOMER, encoding="utf-8")
        self._ok("--apply")
        stripped = [ln.strip() for ln in self.gitignore.read_text(encoding="utf-8").splitlines()]
        self.assertIn(".tropo/flags/", stripped,
                      "a commented-out `# .tropo/flags/` was read as the rule itself")
        self.assertIn("vault/00-index.sqlite", stripped,
                      "a longer customer line hid a default it merely contains")

    def test_a_second_run_is_a_no_op(self):
        self.gitignore.write_text(self.CUSTOMER, encoding="utf-8")
        self._ok("--apply")
        once = self.gitignore.read_bytes()
        second = self._ok("--apply")
        self.assertEqual(self.gitignore.read_bytes(), once)
        self.assertIn("nothing to add", second.stdout)

    def test_dry_run_is_the_default_and_writes_nothing(self):
        proc = self._ok()
        self.assertFalse(self.gitignore.exists(), "a dry run created the file")
        self.assertIn("--apply", proc.stdout)
        self.gitignore.write_text(self.CUSTOMER, encoding="utf-8")
        before = (self.gitignore.read_bytes(), self.gitignore.stat().st_mtime_ns)
        proc = self._ok()
        self.assertEqual((self.gitignore.read_bytes(), self.gitignore.stat().st_mtime_ns), before)
        self.assertIn(".tropo/flags/", proc.stdout, "a dry run must show what it would append")

    def test_a_customer_negation_opts_out_of_that_default(self):
        self.gitignore.write_text("!.tropo/flags/\n", encoding="utf-8")
        proc = self._ok("--apply")
        stripped = [ln.strip() for ln in self.gitignore.read_text(encoding="utf-8").splitlines()]
        self.assertNotIn(".tropo/flags/", stripped)
        self.assertIn("vault/00-index.jsonl", stripped)
        self.assertIn("!.tropo/flags/", proc.stdout)

    def test_a_tracked_machine_scope_path_is_named_with_git_rm_cached_and_never_removed(self):
        _fixture_repo(self.studio)
        for rel in (".tropo/flags/resident.json", "vault/00-index.jsonl", "notes.md"):
            _touch(self.studio, rel)
        git_run("add", "-A", cwd=self.studio)
        git_run("commit", "-q", "-m", "before any .gitignore", cwd=self.studio)
        for extra in ((), ("--apply",)):
            with self.subTest(mode=extra or "dry-run"):
                proc = self._ok(*extra)
                rm = [ln.strip() for ln in proc.stdout.splitlines()
                      if ln.strip().startswith("git rm --cached")]
                self.assertEqual(len(rm), 1, proc.stdout)
                self.assertIn(".tropo/flags/resident.json", rm[0])
                self.assertIn("vault/00-index.jsonl", rm[0])
                self.assertNotIn("notes.md", rm[0])
                for rel in (".tropo/flags/resident.json", "vault/00-index.jsonl"):
                    self.assertEqual(git_run("ls-files", "--error-unmatch", rel, cwd=self.studio,
                                             check=False).returncode, 0, f"{rel} was untracked")
                    self.assertTrue((self.studio / rel).is_file(), f"{rel} was deleted")

    def test_an_opted_out_default_is_not_offered_for_git_rm(self):
        """An owner who wrote `!.tropo/flags/` chose to track flags: the tool must not then
        hand them a command that untracks the very path they opted back in."""
        _fixture_repo(self.studio)
        for rel in (".tropo/flags/resident.json", "vault/00-index.jsonl"):
            _touch(self.studio, rel)
        git_run("add", "-A", cwd=self.studio)
        git_run("commit", "-q", "-m", "before any defaults", cwd=self.studio)
        self.gitignore.write_text("!.tropo/flags/\n", encoding="utf-8")
        proc = self._ok()
        rm = [ln.strip() for ln in proc.stdout.splitlines()
              if ln.strip().startswith("git rm --cached")]
        self.assertEqual(len(rm), 1, proc.stdout)
        self.assertIn("vault/00-index.jsonl", rm[0])
        self.assertNotIn(".tropo/flags/resident.json", rm[0])

    def test_a_missing_template_refuses_and_writes_nothing(self):
        proc = _run_tool(self.studio, self.tmp / "image" / "absent", "--apply")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertFalse(self.gitignore.exists())

    def test_the_template_is_required_because_it_never_ships_at_its_own_path(self):
        proc = subprocess.run([sys.executable, "-B", str(TOOL), "--studio", str(self.studio),
                               "--apply"], env=scrubbed_env(), capture_output=True, text=True,
                              timeout=60)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertFalse(self.gitignore.exists())

    def test_the_tool_needs_no_studio_library_and_no_argo_file(self):
        bare = self.tmp / "bare"
        bare.mkdir()
        lone = bare / TOOL.name
        shutil.copyfile(TOOL, lone)
        proc = _run_tool(self.studio, self.template, "--apply", tool=lone)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.gitignore.read_bytes(), self.template.read_bytes())

    def test_the_tool_reads_nothing_outside_the_studio_and_the_template(self):
        _fixture_repo(self.studio)
        _touch(self.studio, ".tropo/flags/resident.json")
        git_run("add", "-A", cwd=self.studio)
        git_run("commit", "-q", "-m", "tracked marker", cwd=self.studio)
        self.gitignore.write_text(self.CUSTOMER, encoding="utf-8")
        child = (
            "import contextlib, importlib.util, io, json, sys\n"
            "tool, studio, template = sys.argv[1:4]\n"
            "spec = importlib.util.spec_from_file_location('git_defaults_audited', tool)\n"
            "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
            "seen, on = [], [True]\n"
            "WATCH = {'open', 'os.rename', 'os.remove', 'os.listdir', 'os.scandir', 'os.mkdir',\n"
            "         'shutil.copyfile', 'subprocess.Popen'}\n"
            "def hook(event, args):\n"
            "    if on[0] and event in WATCH:\n"
            "        seen.append([event, [a if isinstance(a, (int, type(None))) else\n"
            "                             (list(map(str, a)) if isinstance(a, (list, tuple)) else str(a))\n"
            "                             for a in args[:3]]])\n"
            "sys.addaudithook(hook)\n"
            "with contextlib.redirect_stdout(io.StringIO()):\n"
            "    rc = mod.main(['--studio', studio, '--template', template, '--apply'])\n"
            "on[0] = False\n"
            "print(json.dumps({'rc': rc, 'seen': seen}))\n"
        )
        proc = subprocess.run([sys.executable, "-B", "-c", child, str(TOOL), str(self.studio),
                               str(self.template)], env=scrubbed_env(), capture_output=True,
                              text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(report["rc"], 0)
        studio = os.path.realpath(self.studio)
        template = os.path.realpath(self.template)
        python_home = tuple(os.path.realpath(p) for p in {
            sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix,
            getattr(sys, "pycache_prefix", None) or sys.prefix})

        def allowed(path: str) -> bool:
            real = os.path.realpath(path)
            return (real == template or real == studio or real.startswith(studio + os.sep)
                    or real == os.devnull or real.startswith(python_home))

        outside = []
        popens = []
        for event, args in report["seen"]:
            if event == "subprocess.Popen":
                popens.append(args)
                argv, cwd = args[1], args[2]
                paths = [a.split("=", 1)[-1] for a in argv if os.path.isabs(a.split("=", 1)[-1])]
                if cwd:
                    paths.append(cwd)
                outside += [(event, p) for p in paths if not allowed(p)]
                continue
            for value in args:
                if isinstance(value, str) and os.path.isabs(value) and not allowed(value):
                    outside.append((event, value))
        self.assertEqual(outside, [], "the tool touched a path outside the Studio and the template")
        self.assertTrue(popens, "the tracked-path check never ran, so this case measured nothing")
        self.assertTrue(any(e == "open" and os.path.realpath(a[0]) == template
                            for e, a in report["seen"]), "the template was never read")


class UpdateWalkNamesTheTool(unittest.TestCase):

    def setUp(self) -> None:
        self.text = PLAYBOOK.read_text(encoding="utf-8")

    def test_the_walk_stages_explicit_paths_never_add_all(self):
        code = "\n".join(re.findall(r"^```[a-z]*\n(.*?)^```", self.text, re.S | re.M))
        staging = [ln for ln in code.splitlines() if re.search(r"\bgit\b.*\badd\b", ln)]
        self.assertTrue(staging, "the walk no longer stages anything")
        for line in staging:
            with self.subTest(line=line):
                self.assertNotRegex(line, r"git add -A\s*(&&|$)")
                self.assertIn("--pathspec-from-file", line)
        self.assertIn('"$STAGING/plan.json"', self.text, "the plan the commit stages is not kept")

    def test_the_git_defaults_tool_is_the_step_after_apply(self):
        apply_at = self.text.index("## Step 6")
        tool_at = self.text.index("vault/tools/tropo-git-defaults.py", apply_at)
        commit_at = self.text.index("git commit", apply_at)
        self.assertLess(tool_at, commit_at)
        self.assertNotIn("tropo-git-defaults.py", self.text[:apply_at])
        self.assertIn('--template "$STAGING/image/.gitignore"', self.text)

    def _staging_block(self) -> str:
        """Step 7's staging commands, verbatim from the walk, up to and including the commit."""
        blocks = re.findall(r"^```bash\n(.*?)^```", self.text, re.S | re.M)
        block = [b for b in blocks if '"$STAGING/plan.json"' in b and "git commit" in b]
        self.assertEqual(len(block), 1, "Step 7 has no single staging block that reads the plan")
        lines = block[0].splitlines(keepends=True)
        end = next(i for i, ln in enumerate(lines) if "git commit" in ln)
        return "".join(lines[: end + 1])

    def _walk_fixture(self, tmp: Path, plan: dict) -> Path:
        repo = _fixture_repo(tmp / "studio")
        for rel in ("a.txt", "gone.txt", "vault/updates/update-history.jsonl"):
            _touch(repo, rel)
        git_run("add", "-A", cwd=repo)
        git_run("commit", "-q", "-m", "before the apply", cwd=repo)
        staging = tmp / "staging"
        staging.mkdir()
        (staging / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        return repo

    def _run_block(self, repo: Path, staging: Path):
        return subprocess.run(["bash", "-c", self._staging_block()], cwd=str(repo),
                              env=scrubbed_env({"STAGING": str(staging)}),
                              capture_output=True, text=True, timeout=120)

    def test_the_staging_block_commits_the_plans_paths_and_nothing_else(self):
        with tempfile.TemporaryDirectory(prefix="walk-staging-") as tmp:
            tmp = Path(tmp).resolve()
            repo = self._walk_fixture(tmp, {
                "replace": ["a.txt", "new.txt", "vault/00-index.jsonl"],
                "delete": ["gone.txt", "never-existed.txt"]})
            (repo / "a.txt").write_text("replaced\n", encoding="utf-8")
            (repo / "gone.txt").unlink()
            for rel in ("new.txt", "vault/00-index.jsonl", "tropo-image-manifest.json",
                        "scratch.txt", "vault/updates/backups/9.9.9/a.txt"):
                _touch(repo, rel)
            (repo / "vault/updates/update-history.jsonl").write_text("row\n", encoding="utf-8")
            (repo / ".gitignore").write_text("vault/00-index.jsonl\nvault/updates/backups/\n",
                                             encoding="utf-8")
            proc = self._run_block(repo, tmp / "staging")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            shown = git_run("show", "--no-renames", "--name-status", "--format=", "HEAD",
                            cwd=repo).stdout.split()
            committed = dict(zip(shown[1::2], shown[0::2]))
            self.assertEqual(committed, {
                "a.txt": "M", "new.txt": "A", "gone.txt": "D", ".gitignore": "A",
                "tropo-image-manifest.json": "A", "vault/updates/update-history.jsonl": "M"})
            self.assertIn("scratch.txt", _untracked(repo), "a path outside the plan was committed")

    def test_an_empty_staging_list_commits_nothing_rather_than_the_whole_tree(self):
        with tempfile.TemporaryDirectory(prefix="walk-staging-empty-") as tmp:
            tmp = Path(tmp).resolve()
            repo = self._walk_fixture(tmp, {"replace": ["absent.txt"], "delete": []})
            (repo / "vault/updates/update-history.jsonl").unlink()
            git_run("rm", "-q", "--cached", "vault/updates/update-history.jsonl", cwd=repo)
            git_run("commit", "-q", "-m", "no history file", cwd=repo)
            head = git_run("rev-parse", "HEAD", cwd=repo).stdout
            _touch(repo, "scratch.txt")
            proc = self._run_block(repo, tmp / "staging")
            self.assertNotEqual(proc.returncode, 0, "an empty list must stop the walk, loudly")
            self.assertEqual(git_run("rev-parse", "HEAD", cwd=repo).stdout, head)
            self.assertIn("scratch.txt", _untracked(repo))

    def test_known_limitations_item_12_names_the_box_gitignore_and_the_tool(self):
        text = KNOWN_LIMITATIONS.read_text(encoding="utf-8")
        start = text.index("**12.")
        item = text[start:text.index("**13.", start)]
        self.assertIn("`.gitignore`", item)
        self.assertIn("vault/tools/tropo-git-defaults.py", item)


if __name__ == "__main__":
    unittest.main(verbosity=2)
