#!/usr/bin/env python3
"""f01576beb22e, the two corrections Metis G151 returned (git-acceptance.md, items 1 and 2).

1. OwnerOptOutBesideTheDefault. The box's `.gitignore` ships `*.pyc`. An owner who wants
   their .pyc files tracked does the ordinary thing: keeps the shipped line and appends
   `!*.pyc`, the opt-out the template and the tool both document. `missing_rules` checked
   for the positive line before the negation, so that opt-out was dropped, and the tool
   then offered the deliberately tracked file for `git rm --cached`: in the single command
   line, and past LIST_LIMIT in the `git ls-files ... | xargs -0 git rm --cached --`
   pipeline, which untracks it when run. A file holding only the negation was already
   right and must stay right (the control below). The owner's bytes stay an exact prefix.

2. SupervisedUpgradeMergesGitDefaults. The supervised-upgrade playbook f015d66283d0
   bootstrapped (166c07db Step 6), restored the ruled records, then landed the commit with
   the 166c07db Step 7 staging block, and never ran Step 6b. The applier keeps the
   customer's root `.gitignore` (ROOT_FREEZE_REASONS), so on that path no new default rule
   ever reached the Studio. The steps are checked in order, and then walked in document
   order in a contained repository, running the commands the Git-default step names and
   the canonical staging block where the landing step calls it: the merged `.gitignore`
   must be in the apply commit. The other statements of the walk (the canonical 166c07db,
   its thin pointer, the concierge's two summaries) are checked for the same order.

The helpers come from test_customer_git_defaults_f01576beb22e.py; nothing here edits it.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_customer_git_defaults_f01576beb22e as base  # noqa: E402
from git_env import git_run, scrubbed_env  # noqa: E402

SUPERVISED = base.STUDIO_ROOT / "vault" / "playbooks" / "supervised-studio-upgrade-f015d66283d0.md"
POINTER = base.STUDIO_ROOT / ".tropo" / "playbooks" / "update-walk-box-flow.playbook.md"
CONCIERGE = base.STUDIO_ROOT / ".tropo" / "concierge" / "activate.md"

#: The file the owner keeps tracked on purpose, and the opt-out line that says so.
KEPT = "deliberately-tracked.pyc"
OPT_OUT = "!*.pyc"


def _load_tool():
    spec = importlib.util.spec_from_file_location("tropo_git_defaults_corrections", base.TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _lines_starting(text: str, prefix: str) -> list:
    return [ln.strip() for ln in text.splitlines() if ln.strip().startswith(prefix)]


class OwnerOptOutBesideTheDefault(unittest.TestCase):

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="git-defaults-optout-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = self.tmp / "studio"
        self.template = self.tmp / "image" / ".gitignore"
        self.template.parent.mkdir(parents=True)
        shutil.copyfile(base.TEMPLATE, self.template)
        self.assertIn("*.pyc", base._patterns(self.template.read_text(encoding="utf-8")),
                      "these cases need a template that ships *.pyc")
        self.tool = _load_tool()

    @property
    def gitignore(self) -> Path:
        return self.studio / ".gitignore"

    def _commit(self, nav: int) -> None:
        """A first commit made before any ignore rule: `nav` nav-tree files (machine-scope), the
        .pyc the owner keeps, and a file the owner writes."""
        base._fixture_repo(self.studio)
        for i in range(nav):
            base._touch(self.studio, f"00-tropo-nav/node-{i:04d}.md")
        base._touch(self.studio, KEPT)
        base._touch(self.studio, "notes.md")
        git_run("add", "-A", cwd=self.studio)
        git_run("commit", "-q", "-m", "first commit, before any ignore rule", cwd=self.studio)

    def _ordinary_edit(self) -> bytes:
        """What an owner does: the box's `.gitignore` (the tool creates it from the template),
        then one line appended by hand. Returns the owner's bytes."""
        proc = base._run_tool(self.studio, self.template, "--apply")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.gitignore.read_bytes(), self.template.read_bytes())
        with open(self.gitignore, "ab") as handle:
            handle.write((OPT_OUT + "\n").encode("utf-8"))
        return self.gitignore.read_bytes()

    def _ok(self, *extra: str, template: Path = None):
        proc = base._run_tool(self.studio, template or self.template, *extra)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc

    def _still_tracked(self, rel: str) -> bool:
        return git_run("ls-files", "--error-unmatch", "--", rel, cwd=self.studio,
                       check=False).returncode == 0

    def _tracked(self) -> set:
        return set(git_run("ls-files", "-z", cwd=self.studio).stdout.split("\0")) - {""}

    # -- the function both recommendation paths read ------------------------------------------

    def test_the_opt_out_is_reported_when_the_default_line_stays(self):
        """Whenever the exact negation exists, in either order, it is the owner's opt-out."""
        for existing in ("*.pyc\n!*.pyc\n", "!*.pyc\n*.pyc\n"):
            with self.subTest(existing=existing):
                self.assertEqual(self.tool.missing_rules(existing, "*.pyc\n.DS_Store\n"),
                                 ([".DS_Store"], ["*.pyc"]))

    # -- the short list: one `git rm --cached` line -----------------------------------------------

    def test_short_list_the_kept_file_is_never_offered_for_git_rm(self):
        self._commit(nav=3)
        before = self._ordinary_edit()
        for extra in ((), ("--apply",)):
            with self.subTest(mode=extra or "dry-run"):
                proc = self._ok(*extra)
                self.assertIn("[TRACKED] 3 machine-scope path(s)", proc.stdout,
                              "the count included the file the owner opted back in")
                rm = _lines_starting(proc.stdout, "git rm --cached")
                self.assertEqual(len(rm), 1, proc.stdout)
                self.assertNotIn(KEPT, rm[0], "a deliberately tracked file was offered for untracking")
                self.assertIn("00-tropo-nav/node-0000.md", rm[0], "the machine-scope files must still be named")
                opted = _lines_starting(proc.stdout, "[OPTED-OUT]")
                self.assertEqual(len(opted), 1, proc.stdout)
                self.assertIn(OPT_OUT, opted[0])
                self.assertEqual(self.gitignore.read_bytes(), before,
                                 "nothing was missing, so the owner's file must not change")
        self.assertTrue(self._still_tracked(KEPT))

    # -- past LIST_LIMIT: the count, a sample and a pipeline -------------------------------------

    def test_large_list_the_pipeline_carries_the_opt_out_and_the_kept_file_stays_tracked(self):
        nav = self.tool.LIST_LIMIT + 50
        self._commit(nav=nav)
        before = self._ordinary_edit()
        proc = self._ok()
        self.assertIn(f"[TRACKED] {nav} machine-scope path(s)", proc.stdout,
                      "the count included the file the owner opted back in")
        self.assertEqual(_lines_starting(proc.stdout, "git rm --cached --"), [], proc.stdout)
        pipeline = _lines_starting(proc.stdout, "git ls-files -z --cached --ignored --exclude-from=")
        self.assertEqual(len(pipeline), 1, proc.stdout)
        self.assertIn(shlex.quote("--exclude=" + OPT_OUT), pipeline[0],
                      "the pipeline does not carry the owner's opt-out")
        run = subprocess.run(["bash", "-c", pipeline[0]], cwd=str(self.studio), env=scrubbed_env(),
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        tracked = self._tracked()
        self.assertIn(KEPT, tracked, "the printed pipeline untracked the file the owner opted back in")
        self.assertIn("notes.md", tracked)
        self.assertEqual([p for p in tracked if p.startswith("00-tropo-nav/")], [],
                         "the pipeline left machine-scope files tracked")
        self.assertTrue((self.studio / KEPT).is_file())
        self.assertEqual(self.gitignore.read_bytes(), before)

    # -- the control that was already right, and the upgrade after the ordinary edit ------------

    def test_control_a_negation_only_file_suppresses_the_recommendation(self):
        self._commit(nav=3)
        self.gitignore.write_text(OPT_OUT + "\n", encoding="utf-8")
        before = self.gitignore.read_bytes()
        proc = self._ok()
        rm = _lines_starting(proc.stdout, "git rm --cached")
        self.assertEqual(len(rm), 1, proc.stdout)
        self.assertNotIn(KEPT, rm[0])
        self.assertIn("00-tropo-nav/node-0000.md", rm[0])
        self.assertIn(OPT_OUT, " ".join(_lines_starting(proc.stdout, "[OPTED-OUT]")))
        self.assertEqual(self.gitignore.read_bytes(), before, "a dry run wrote")
        self._ok("--apply")
        after = self.gitignore.read_text(encoding="utf-8")
        self.assertTrue(after.encode("utf-8").startswith(before))
        self.assertNotIn("*.pyc", [ln.strip() for ln in after.splitlines()],
                         "an opted-out default was added back")
        self.assertTrue(self._still_tracked(KEPT))

    def test_a_later_release_appends_only_its_new_default_and_keeps_the_opt_out(self):
        """The next upgrade after the ordinary edit: append-only, the owner's bytes an exact
        prefix, `*.pyc` still once, and the kept file still not offered."""
        self._commit(nav=3)
        before = self._ordinary_edit()
        newer = self.tmp / "newer-image" / ".gitignore"
        newer.parent.mkdir()
        newer.write_text(self.template.read_text(encoding="utf-8") + "new-machine-scope/\n",
                         encoding="utf-8")
        proc = self._ok("--apply", template=newer)
        after = self.gitignore.read_bytes()
        self.assertTrue(after.startswith(before), "a line the owner had was edited or moved")
        self.assertEqual(base._patterns(after[len(before):].decode("utf-8")), ["new-machine-scope/"])
        stripped = [ln.strip() for ln in after.decode("utf-8").splitlines()]
        self.assertEqual(stripped.count("*.pyc"), 1)
        self.assertEqual(stripped.count(OPT_OUT), 1)
        rm = _lines_starting(proc.stdout, "git rm --cached")
        self.assertEqual(len(rm), 1, proc.stdout)
        self.assertNotIn(KEPT, rm[0])


# ---------------------------------------------------------------------------------------------
# Correction 2: the supervised upgrade runs the Git-default gesture after the restores and
# before staging.
# ---------------------------------------------------------------------------------------------

def _supervised_steps(text: str) -> list:
    """The numbered top-level items of the playbook's `## Steps` section, as (number, text)."""
    start = text.index("\n## Steps\n")
    end = text.index("\n## ", start + 1)
    section = text[start:end]
    marks = list(re.finditer(r"^(\d+)\. ", section, re.M))
    return [(int(m.group(1)), section[m.start(): marks[i + 1].start() if i + 1 < len(marks) else len(section)])
            for i, m in enumerate(marks)]


def _flat(text: str) -> str:
    return " ".join(text.split())


def _canonical_staging_block() -> str:
    """166c07db Step 7's staging commands, verbatim, up to and including the commit."""
    text = base.PLAYBOOK.read_text(encoding="utf-8")
    blocks = re.findall(r"^```bash\n(.*?)^```", text, re.S | re.M)
    block = [b for b in blocks if '"$STAGING/plan.json"' in b and "git commit" in b]
    if len(block) != 1:
        raise AssertionError("166c07db Step 7 has no single staging block that reads the plan")
    lines = block[0].splitlines(keepends=True)
    end = next(i for i, ln in enumerate(lines) if "git commit" in ln)
    return "".join(lines[: end + 1])


GIT_DEFAULTS_COMMAND = "python3 vault/tools/tropo-git-defaults.py"


class SupervisedUpgradeMergesGitDefaults(unittest.TestCase):

    def setUp(self) -> None:
        self.text = SUPERVISED.read_text(encoding="utf-8")
        self.steps = _supervised_steps(self.text)

    def _index(self, label: str, predicate) -> int:
        found = [i for i, (_, body) in enumerate(self.steps) if predicate(_flat(body))]
        self.assertEqual(len(found), 1, f"expected exactly one {label} step, found {len(found)}")
        return found[0]

    def _git_defaults_step(self) -> str:
        return self.steps[self._index("Git-default", lambda b: "166c07db Step 6b" in b)][1]

    def test_the_steps_are_numbered_one_to_n(self):
        """A hand-numbered `7b.` is no list item in Markdown: it would fold into step 7."""
        self.assertEqual([n for n, _ in self.steps], list(range(1, len(self.steps) + 1)))

    def test_the_git_default_step_comes_after_the_restores_and_before_staging(self):
        bootstrap = self._index("bootstrap", lambda b: b.split("**")[1].startswith("Bootstrap"))
        restore = self._index("restore", lambda b: b.split("**")[1].startswith("Restore"))
        merge = self._index("Git-default", lambda b: "166c07db Step 6b" in b)
        land = self._index("staging", lambda b: "166c07db Step 7" in b)
        self.assertLess(bootstrap, restore)
        self.assertLess(restore, merge, "the Git defaults must merge after the restores")
        self.assertLess(merge, land, "the Git defaults must merge before the apply is staged")
        for i, (_, body) in enumerate(self.steps):
            if i != merge:
                with self.subTest(step=self.steps[i][0]):
                    self.assertNotIn("tropo-git-defaults.py --template", body,
                                     "the tool is run from a second step")

    def test_the_git_default_step_names_the_report_then_the_apply(self):
        body = self._git_defaults_step()
        commands = [c for c in re.findall(r"`([^`]+)`", body) if c.startswith(GIT_DEFAULTS_COMMAND)]
        self.assertEqual(commands, [
            GIT_DEFAULTS_COMMAND + ' --template "$STAGING/image/.gitignore"',
            GIT_DEFAULTS_COMMAND + ' --template "$STAGING/image/.gitignore" --apply',
        ], "the step must name the dry run, then the apply, with the staged image's template")

    def test_untracking_keeps_the_principals_gate(self):
        body = _flat(self._git_defaults_step())
        self.assertRegex(body, r"git rm --cached`[^.]*MIKE-WORD",
                         "a `git rm --cached` line must wait for its own MIKE-WORD")
        self.assertIn("deletes nothing from disk", body)

    def test_the_landing_step_stages_the_merged_gitignore(self):
        land = self.steps[self._index("staging", lambda b: "166c07db Step 7" in b)][1]
        self.assertIn("`.gitignore`", land, "the landing step must say the merged .gitignore is committed")

    def test_walking_the_steps_in_order_lands_the_defaults_in_the_apply_commit(self):
        """Walk the steps in document order in a contained repository: where a step names the
        Git-default commands, run them; where it lands the commit with 166c07db Step 7, run the
        canonical staging block. The merged `.gitignore` must be in HEAD, nothing left behind."""
        staging_block = _canonical_staging_block()
        with tempfile.TemporaryDirectory(prefix="supervised-walk-") as tmp:
            tmp = Path(tmp).resolve()
            repo = base._fixture_repo(tmp / "studio")
            customer = "# ours\nsecret-notes/\n"
            (repo / ".gitignore").write_text(customer, encoding="utf-8")
            for rel in ("a.txt", "vault/updates/update-history.jsonl"):
                base._touch(repo, rel)
            git_run("add", "-A", cwd=repo)
            git_run("commit", "-q", "-m", "before the apply", cwd=repo)
            # Step 6, bootstrap, as its effect: the plan's paths written, the tool shipped, a history row.
            (repo / "a.txt").write_text("replaced\n", encoding="utf-8")
            (repo / "vault/updates/update-history.jsonl").write_text("row\n", encoding="utf-8")
            base._touch(repo, "tropo-image-manifest.json")
            (repo / "vault" / "tools").mkdir(parents=True)
            shutil.copyfile(base.TOOL, repo / "vault" / "tools" / base.TOOL.name)
            staging = tmp / "staging"
            (staging / "image").mkdir(parents=True)
            shutil.copyfile(base.TEMPLATE, staging / "image" / ".gitignore")
            (staging / "plan.json").write_text(json.dumps({"replace": ["a.txt"], "delete": []}),
                                               encoding="utf-8")
            env = scrubbed_env({"STAGING": str(staging)})
            ran = []
            for number, body in self.steps:
                flat = _flat(body)
                for command in re.findall(r"`([^`]+)`", body):
                    if command.startswith(GIT_DEFAULTS_COMMAND):
                        line = shlex.quote(sys.executable) + " -B" + command[len("python3"):]
                        proc = subprocess.run(["bash", "-c", line], cwd=str(repo), env=env,
                                              capture_output=True, text=True, timeout=120)
                        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                        ran.append((number, "git-defaults"))
                if "166c07db Step 7" in flat:
                    proc = subprocess.run(["bash", "-c", staging_block], cwd=str(repo), env=env,
                                          capture_output=True, text=True, timeout=120)
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                    ran.append((number, "staged and committed"))
            self.assertIn("git-defaults", [what for _, what in ran], f"no step ran the tool: {ran}")
            committed = git_run("show", "HEAD:.gitignore", cwd=repo).stdout
            self.assertTrue(committed.startswith(customer), "the owner's lines were not kept as a prefix")
            committed_rules = base._patterns(committed)
            for rule in (".tropo/flags/", "vault/00-index.jsonl", "*.pyc"):
                with self.subTest(rule=rule):
                    self.assertIn(rule, committed_rules,
                                  f"the apply commit lacks the default {rule}: {ran}")
            self.assertEqual(git_run("status", "--porcelain", "--", ".gitignore", cwd=repo).stdout, "",
                             f"the merged .gitignore was left out of the apply commit: {ran}")


class EveryStatementOfTheWalkRunsStep6b(unittest.TestCase):
    """The other statements of the upgrade walk, read for the same order. These were already
    right at the base tip; they guard the order from here on."""

    def test_the_canonical_walk_orders_apply_git_defaults_then_staging(self):
        text = base.PLAYBOOK.read_text(encoding="utf-8")
        apply_at = text.index("## Step 6 ")
        merge_at = text.index("## Step 6b ")
        stage_at = text.index("## Step 7 ")
        tool_at = text.index(GIT_DEFAULTS_COMMAND + ' --template "$STAGING/image/.gitignore"')
        commit_at = text.index("git commit", stage_at)
        self.assertLess(apply_at, merge_at)
        self.assertLess(merge_at, tool_at)
        self.assertLess(tool_at, stage_at)
        self.assertLess(stage_at, commit_at)

    def test_each_summary_puts_step_6b_between_bootstrap_and_the_rebuild(self):
        summaries = [ln for path in (POINTER, CONCIERGE)
                     for ln in path.read_text(encoding="utf-8").splitlines()
                     if "BOOTSTRAP" in ln and "→" in ln]
        self.assertEqual(len(summaries), 3, "the pointer's chain and the concierge's two chains")
        for line in summaries:
            with self.subTest(line=line[:80]):
                bootstrap = line.index("BOOTSTRAP")
                merge = line.index("Step 6b", bootstrap)
                self.assertLess(merge, line.index("rebuild", merge))


if __name__ == "__main__":
    unittest.main(verbosity=2)
