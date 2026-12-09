#!/usr/bin/env python3
"""f015fd5ec9ab: the mutation harness for `tropo-project.py continue`.

Each mutation is a slip a person could make in the code the new suite guards, named as a sentence about that person.
The harness copies the tools, capsules and tests into a throwaway Studio, applies ONE named mutation there, runs the
test that must turn red and a pair that must stay green, and restores. The real tree is never edited.

    python3 -B tests/mutate_continue_files_drops_f015fd5ec9ab.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red BY ASSERTION and leave
        its pair green; exit 0 only then. A red by error, a timeout, zero tests, a skip, or an anchor that does not
        match exactly once is never caught.

Run from vault/tools.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
SUITE = "tests.test_continue_files_drops_f015fd5ec9ab"
T = SUITE + "."
CONT, BRING, TOOL = "lib/project_continue.py", "lib/project_bring.py", "tropo-project.py"
FILE_CALL = "                receipt = project_inbox.file_project(root, run.home, actor_uid, slug, None)\n"
SYNC_CALL = "            reason = project_bring.sync_reason(run)  # before the index lock, as bring syncs (AC11)\n"
VISIBLE = "        seen = uid is not None and uid in visible_to(root, actor_uid, uid)\n"
UNSEEN_SAID = "        return refused(UNSEEN.format(project=project))\n"
PENDING = ('            except (Exception, SystemExit) as exc:  # noqa: BLE001 - said, with the retry, never swallowed\n'
           '                failures = [failure_line(*one) for one in getattr(exc, "failed", ())]\n'
           '                pending.extend(failures or [str(exc) or type(exc).__name__])\n'
           '                receipt = getattr(exc, "receipt", "")  # what the pass filed before it failed, with its uid '
           'lines\n')
PARTIAL = '                receipt = getattr(exc, "receipt", "")  # what the pass filed before it failed, with its uid lines\n'
NO_DROPS = '    if not more and len(lines) == 1 and first["filed"] == "0" and first["refreshed"] == "0":\n'
SKIPPED = "            left = skipped(run)\n"
HELD = ('    held = [line.strip()[len("Held "):] for line in lines if line.strip().startswith("Held ")]\n'
        '    lines = [line for line in lines if not line.strip().startswith("Held ")]\n')
# The post-resolution refusals end with the unfiled-files closing check (`refused_waiting`, which calls `refused`).
PERSON_RETRY = 'return refused_waiting(reason, "  retry: " + retry_command(agent_retry(root, actor, kind), uid))\n'
UF = "lib/unfiled_files.py"  # the walk of a project folder moved here from `skipped` (the unfiled-files warning)
IGNORED_FOLDER_NAMED = '                left.append(((here / name).relative_to(root).as_posix() + "/", IGNORED_FOLDER))\n'
UNRESOLVED_CATCH = ('    try:\n'
                    '        with contextlib.redirect_stdout(sys.stderr):  # every tool\'s chatter goes to stderr; '
                    'stdout is the receipt\n'
                    '            actor_uid, slug, kind = project_bring.actor_of(root, actor)\n'
                    '    except Exception as exc:  # noqa: BLE001 - said on stdout with what to do, never only REFUSED\n'
                    '        return refused(UNRESOLVED.format(actor=actor, exc=exc))\n')
ACTIVATE = "../../.tropo/concierge/activate.md"
WHOLE_FOLDER = "anywhere in that project's folder, its `01-inbox/` included"
BOARD = ('            if args.verb == "board":\n'
         '                result = renderer.render_local_board(root, project)\n')
OUTSIDE = ('{self.home_rel}/01-inbox/ yourself, and the next activation of the project\'s agent files it, as "\n'
           '                f"does continuing the project: python3 vault/tools/tropo-project.py --as {self.slug} continue "\n'
           '                f"{self.project}")')

# name -> (edits [(file under vault/tools, anchor, replacement), ...], the test it must turn red, its pair)
MUTATIONS = {
    "someone-scans-every-projects-inbox": (
        [(CONT, FILE_CALL,
          "                for home in sorted(p for p in (root / 'projects').iterdir() if p.is_dir()):\n"
          "                    receipt = project_inbox.file_project(root, home, actor_uid, slug, None)\n")],
        T + "OnlyTheSelectedProject.test_a_sibling_projects_drop_is_untouched",
        T + "TheConciergeRoute.test_the_concierge_files_a_drop_in_a_project_that_is_not_its_home"),
    "someone-skips-the-sync-check-for-a-person": (
        [(CONT, SYNC_CALL,
          "            reason = project_bring.sync_reason(run) if run.actor_kind == 'agent' else None\n")],
        T + "ASharedCheckout.test_a_persons_call_in_a_shared_checkout_files_nothing_and_says_why",
        T + "ASharedCheckout.test_control_an_agents_call_syncs_first_then_files"),
    "someone-skips-the-sync-for-everyone": (
        [(CONT, SYNC_CALL, "            pass\n")],
        T + "ASharedCheckout.test_control_an_agents_call_syncs_first_then_files",
        T + "TheConciergeRoute.test_the_concierge_files_a_drop_in_a_project_that_is_not_its_home"),
    "someone-swallows-the-filing-error-and-still-prints-the-board": (
        [(CONT, PENDING,
          "            except (Exception, SystemExit):  # a slip: swallowed\n"
          "                receipt = ''\n")],
        T + "APendingDrop.test_a_drop_that_cannot_be_filed_says_why_and_how_to_retry",
        T + "TheConciergeRoute.test_the_concierge_files_a_drop_in_a_project_that_is_not_its_home"),
    "someone-forgets-who-may-see-the-project": (
        [(CONT, VISIBLE, "        seen = uid is not None\n")],
        T + "TheAccessRule.test_an_actor_who_may_not_see_the_project_is_refused_and_nothing_changes",
        T + "TheAccessRule.test_control_the_same_actor_files_once_the_project_is_public"),
    "someone-makes-the-board-file-drops": (
        [(TOOL, BOARD,
          '            if args.verb == "board":\n'
          '                from lib.project_inbox import file_project\n'
          '                with contextlib.redirect_stdout(sys.stderr):\n'
          '                    file_project(root, root / index[project]["original_path"], "aaaa00000046", "po", None)\n'
          '                result = renderer.render_local_board(root, project)\n')],
        T + "TheBoardIsARead.test_board_alone_files_nothing",
        T + "TheBoardIsARead.test_control_continue_then_board_shows_the_drop"),
    "someone-says-no-drops-whenever-nothing-new-was-filed": (
        [(CONT, NO_DROPS, '    if first["filed"] == "0":\n')],
        T + "NoDrops.test_control_a_filed_drop_edited_since_is_reported_not_called_none",
        T + "NoDrops.test_no_drops_at_all_says_so_in_one_line"),
    "someone-prints-the-raw-zero-receipt": (
        [(CONT, NO_DROPS, "    if False:\n")],
        T + "NoDrops.test_no_drops_at_all_says_so_in_one_line",
        T + "NoDrops.test_control_with_a_drop_it_does_not_say_none"),
    "someone-leaves-bring-promising-the-agents-activation": (
        [(BRING, OUTSIDE,
          '{self.home_rel}/01-inbox/ yourself, and the next activation of the project\'s agent files it")')],
        T + "TheInstructions.test_bring_of_a_file_outside_the_studio_names_the_continue_that_files_it",
        T + "TheConciergeRoute.test_the_concierge_files_a_drop_in_a_project_that_is_not_its_home"),
    # The review of 603bbb2eba (rv-d-scratch/review.md), one slip per finding.
    "someone-drops-what-the-pass-filed-before-it-failed": (     # F1
        [(CONT, PARTIAL, "                receipt = ''\n")],
        T + "SomeFiledSomePending.test_the_drops_filed_beside_a_pending_one_are_named_with_their_uids",
        T + "APendingDrop.test_a_drop_that_cannot_be_filed_says_why_and_how_to_retry"),
    # Vela V92, 8 December: the failures printed as the program holds them.
    "someone-prints-the-failure-list-at-the-person": (
        [(CONT, "                pending.extend(failures or [str(exc) or type(exc).__name__])\n",
          "                pending.append(str(exc) or type(exc).__name__)\n")],
        T + "SomeFiledSomePending.test_each_drop_that_cannot_be_filed_gets_one_plain_line_with_what_to_fix",
        T + "SomeFiledSomePending.test_the_drops_filed_beside_a_pending_one_are_named_with_their_uids"),
    "someone-passes-over-the-files-intake-skips": (             # F2
        [(CONT, SKIPPED, "            left = []\n")],
        T + "SkippedOnPurpose.test_a_link_and_a_tilde_draft_are_named_not_filed_with_why",
        T + "SkippedOnPurpose.test_control_hidden_files_and_the_board_are_not_named"),
    "someone-says-only-the-inbox-is-filed": (                    # F3
        [(ACTIVATE, WHOLE_FOLDER, "in that project's `01-inbox/`")],
        T + "TheInstructions.test_the_paragraph_says_the_whole_project_folder_is_filed_and_names_not_filed",
        T + "TheInstructions.test_the_concierges_command_as_written_files_the_drop"),
    "someone-retries-a-person-as-themselves": (                  # F5
        [(CONT, PERSON_RETRY, 'return refused_waiting(reason, "  retry: " + retry_command(actor, uid))\n')],
        T + "RetriesThatCanWork.test_a_persons_refusal_in_a_shared_checkout_prints_a_retry_as_an_agent_that_files",
        T + "RetriesThatCanWork.test_control_an_agents_failed_sync_retries_as_the_same_agent"),
    "someone-lets-a-held-drop-pass-as-filed": (                  # F6
        [(CONT, HELD, "    held = []\n")],
        T + "AHeldDrop.test_a_held_drop_is_still_pending_with_its_reason_and_the_retry",
        T + "AHeldDrop.test_control_once_the_bring_is_finished_nothing_is_pending"),
    "someone-leaves-an-unresolved-actor-to-refused": (           # the upgraded Studio
        [(CONT, UNRESOLVED_CATCH, "    with contextlib.redirect_stdout(sys.stderr):\n"
                                  "        actor_uid, slug, kind = project_bring.actor_of(root, actor)\n")],
        T + "RetriesThatCanWork.test_an_actor_that_does_not_resolve_says_nothing_filed_and_what_to_do",
        T + "RetriesThatCanWork.test_control_the_concierge_resolves"),
    # Round 3 (the coordinator's read of b6adeef459).
    "someone-tells-an-unseen-caller-the-projects-uid": (
        [(CONT, UNSEEN_SAID, '        return refused(f"the project {uid} is unavailable to this actor")\n')],
        T + "TheAccessRule.test_a_project_the_caller_may_not_see_reads_like_a_name_that_matches_nothing",
        T + "TheAccessRule.test_control_a_permitted_caller_gets_the_header_and_the_uid"),
    # Round 4 (Argus A225's gate of de3cf438aa).
    "someone-prunes-an-ignored-folder-without-a-word": (
        [(UF, IGNORED_FOLDER_NAMED, "                pass\n")],
        T + "SkippedOnPurpose.test_an_ignored_inbox_folder_is_named_once_and_its_file_files_when_the_rule_goes",
        T + "SkippedOnPurpose.test_control_hidden_and_kernel_folders_stay_quiet"),
    "someone-tells-the-person-a-retry-files-a-skip": (
        [(ACTIVATE, "and no retry changes that", "and the retry printed under it files it")],
        T + "TheInstructions.test_the_paragraph_says_a_skip_on_purpose_is_not_changed_by_a_retry",
        T + "TheInstructions.test_the_concierges_command_as_written_files_the_drop"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC.parent / "playbooks", tools.parent / "playbooks", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / ".tropo" / "concierge").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SRC.parents[1] / ".tropo" / "concierge" / "activate.md",
                    studio / ".tropo" / "concierge" / "activate.md")
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> "subprocess.CompletedProcess | None":
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done: "subprocess.CompletedProcess | None") -> int:
    """0 passed, 1 failed by assertion, 2 anything else (error, timeout, zero tests, a skip)."""
    if done is None:
        return 2
    lines = done.stderr.splitlines()
    ran = [line for line in lines if line.startswith("Ran ")]
    if not ran or ran[-1].startswith("Ran 0 "):
        return 2
    if done.returncode == 0:
        return 2 if any("skipped=" in line for line in lines if line.startswith("OK")) else 0
    summary = [line for line in lines if line.startswith("FAILED (")]
    if summary and "failures=" in summary[-1] and "errors=" not in summary[-1]:
        return 1
    return 2


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f015fd5ec9ab-") as tmp:
        tools = _stage(Path(tmp))
        base = _verdict(_run(tools, SUITE))
        print("baseline (unmutated copy):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            return 2
        for name, (edits, test, pair) in MUTATIONS.items():
            originals = {}
            broken = None
            for rel, old, _new in edits:
                text = originals.get(rel)
                if text is None:
                    text = originals[rel] = (tools / rel).read_text(encoding="utf-8")
                if text.count(old) != 1:
                    broken = f"anchor appears {text.count(old)} times in {rel}: {old[:60]!r}"
                    break
            if broken:
                print(f"BROKEN MUTATION   {name}: {broken}")
                missed += 1
                continue
            for rel, old, new in edits:
                path = tools / rel
                path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
            try:
                verdict = _verdict(_run(tools, test))
                pair_verdict = _verdict(_run(tools, pair))
            finally:
                for rel, text in originals.items():
                    (tools / rel).write_text(text, encoding="utf-8")
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}  |  pair {pair.rsplit('.', 1)[-1]}")
    print(f"mutations missed: {missed} of {len(MUTATIONS)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if args.all:
        return every()
    parser.error("give --all")


if __name__ == "__main__":
    sys.exit(main())
