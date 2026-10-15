#!/usr/bin/env python3
"""Declared acceptance controls for dev-spec f01505ef93d0 (the shipped first-generation path).

usage: python3 -B vault/tools/tests/acceptance_control_shipped_first_generation.py <case>

Built by a Talos T114 sub-builder, 2026-10-09. Shape (the house pattern of
acceptance_control_boot_view_f01592f200c8.py): positive -> one named fault -> the criterion's own
test class must fail.

  1. vault/tools (and .tropo/scripts, which the validator puts on sys.path) is copied into a
     throwaway folder; the test class runs there, against the copy, which is the product's own
     code: the class loads whatever vault/tools sits three levels above it.
  2. The unmutated copy must pass the class first (the positive).
  3. The fault's anchor must occur exactly once in the product file it names, and the write must
     land exactly as computed and change the file (the mutation took).
  4. The class runs again on the mutated copy; its real failing exit status is returned, so
     tropo-verify reads `control_expect: fail` from the bytes.
  5. The tree this runs from is never written. The product file a case names, and the test
     module, are hashed before and after; a changed byte is exit 125.

Exit 126 means the control could not be established: the positive failed, the anchor did not
place exactly once, the mutation did not take, or the fault run passed. A 126 is never evidence.

Each fault is the regression a real hand would make, not the clean removal of a mechanism. The
named controls are the spec's. The cases marked `builder mutant` are the builder's own partial
regressions, kept here so a verifier can run them the same way.

census-sees-red (AC10) is the one case of another shape: no copy, no positive run (the positive is
AC10's own command, a whole census). It makes an unreferenced commit, prints CONTROL APPLIED, runs
census_gate_shipped_first_generation.py with that commit as --tip, and is red only when
test_no_row_differs fails naming test_shipped_first_generation_path. Unrun at build: AC10 waits for
Step C (Argus's ruling).

This file is outside the runner's test_*.py glob on purpose: it is an instrument, not a suite.
Step C's controls (T116, job 23): placeholder-back (AC1), tier1-names-a-uid and step-02-inline-branch-deleted
(AC2), scaffold-directive-line (AC3) and view-on-shipped-path (AC8). They mutate boot text, not code, so the
throwaway copy also carries the files Step C's classes read (BOOT_TEXT below).
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEST = "vault/tools/tests/test_shipped_first_generation_path.py"
VALIDATOR = "vault/tools/tropo-validate.py"
OBC = "vault/tools/lib/orient_boot_current.py"
CANON = "vault/playbooks/99341618.md"
TIER1 = ".tropo/boot-config.md"
SCAFFOLD = "vault/templates/.tropo-studio-skeleton/agent-boot.extension.md"

# The boot text Step C's classes read (files, then folders), copied beside vault/tools into every throwaway tree:
# the classes load whatever tree they sit in, so a fault in one of these exercises the copy.
BOOT_TEXT = (CANON, TIER1, "vault/capsules/tropo-os-config.capsule.md", ".tropo/orientation.md", ".tropo/AGENTS.md",
             "vault/templates/root-docs/CLAUDE.md", "vault/templates/root-docs/AGENTS.md",
             "vault/templates/root-docs/START-TROPO.md", "vault/templates/root-docs/GEMINI.md",
             "vault/files/b2e7d4a9.md",                       # the ship manifest the AC1 delivery check arms its gate from
             "vault/templates/.tropo-studio-skeleton")

# Tier 1's line 41, whole, and the same line as a careful hand would regress it: the right file named, a uid kept in a parenthesis.
TIER1_LINE = ("Studio additions resolve through this Studio's Tier 2 file, [`.tropo-studio/agent-boot.extension.md`]"
              "(../.tropo-studio/agent-boot.extension.md) (activation playbook Step 0.2): a pointer to a canonical where "
              "it declares one, otherwise the extension itself.\n")
TIER1_LINE_WITH_A_UID = ("Studio additions resolve through this Studio's Tier 2 file, [`.tropo-studio/agent-boot.extension.md`]"
                         "(../.tropo-studio/agent-boot.extension.md) (activation playbook Step 0.2): a pointer to a canonical where "
                         "it declares one, otherwise the extension itself (this Studio's points at cf8c3be9).\n")
INLINE_BRANCH = ("3. **Inline form.** If it declares none, the file is this Studio's inline extension and its body is the Tier 2 "
                 "content: apply its additions in their groups. Bracketed frontmatter values are the owner's to fill: one `[warn]` "
                 "line naming the keys, as for unfilled soul values, and never an instruction.\n")
STEP_3_0 = "#### Step 3.0 — Fetch Origin, Then Drain Events\n"

# principal_for's registry step, whole: deleting it restores today's function byte for byte.
REGISTRY_STEP = (
    "    # The agent registry (dev-spec f01505ef93d0 C3): an agent the shipped skill made has no\n"
    "    # party_uid and no unified entry; its row under agents: is its identity. This is the\n"
    "    # registry rule of tropo-check-events.py resolve_identity, taken whole so the two readers\n"
    "    # cannot disagree (test_shipped_first_generation_path.PrincipalForOwnAgent holds them\n"
    "    # equal): user_agents before agents, rows in file order; a row matches by its name,\n"
    "    # stripped and lower-cased, or by a path containing /<slug>/; the first matching row whose\n"
    "    # key is 8- or 12-hex wins, with no ambiguity check. An unreadable registry falls through.\n"
    "    # A registry that does not parse (a YAML error, or a top level that is not a mapping) also\n"
    "    # falls through to the same refusal, raised from the parse error (Argus's ruling\n"
    "    # f015259786f4 item 2); check-events' own handler does not catch it yet (task f01529b87857).\n"
    "    import re\n"
    "    import yaml\n"
    "    from lib import fast_yaml\n"
    "    name_lower = agent.strip().lower()\n"
    "    try:\n"
    "        registry = fast_yaml.safe_load(\n"
    "            (root / '.tropo-studio/registries/agent-registry.yaml').read_text()) or {}\n"
    "        if not isinstance(registry, dict):\n"
    "            raise yaml.YAMLError(f'the agent registry top level is a {type(registry).__name__}, '\n"
    "                                 f'not a mapping')\n"
    "        for section in ('user_agents', 'agents'):\n"
    "            rows = registry.get(section) or {}\n"
    "            if not isinstance(rows, dict):\n"
    "                continue\n"
    "            for key, row in rows.items():\n"
    "                if not isinstance(row, dict):\n"
    "                    continue\n"
    "                name = str(row.get('name') or '').strip().lower()\n"
    "                path = str(row.get('path') or row.get('activation-file')\n"
    "                           or row.get('activation_file') or '').lower()\n"
    "                if name == name_lower or f'/{name_lower}/' in path:\n"
    "                    if re.fullmatch(r'[0-9a-f]{8}(?:[0-9a-f]{4})?', str(key)):\n"
    "                        return str(key)\n"
    "    except yaml.YAMLError as exc:\n"
    "        raise ValueError('agent principal unavailable; repair the existing agent identity') from exc\n"
    "    except (OSError, ValueError, TypeError):\n"
    "        pass\n"
)
# Ruling f015259786f4 item 2's handler: the parse error becomes the existing refusal's cause.
PARSE_HANDLER = (
    "    except yaml.YAMLError as exc:\n"
    "        raise ValueError('agent principal unavailable; repair the existing agent identity') from exc\n"
)

CASES = {
    # --- Step C (T116, job 23): boot text, so the faults are lines of boot text ----------------------
    # AC1: a bracket placeholder comes back into the scaffold (the pre-Step-C file carried `vault: "[vault name]"` on line 7).
    "placeholder-back": dict(file=SCAFFOLD, cls="TierTwoScaffoldInline",
        expect=("carries a bracket placeholder", "agent-boot.extension.md:8: vault:"),
        old="governed_by: e6c3f410\n", new="governed_by: e6c3f410\nvault: \"[vault name]\"\n"),
    # AC2: Tier 1 line 41 names the right file and keeps a parenthetical uid (v0.1's own wording): a phrase check passes it,
    # the literal check names .tropo/boot-config.md:41.
    "tier1-names-a-uid": dict(file=TIER1, cls="StepZeroTwoBothForms", old=TIER1_LINE, new=TIER1_LINE_WITH_A_UID,
        expect=("names the vendor's Tier 2 uid", ".tropo/boot-config.md:41")),
    # AC2 (the second case): Step 0.2 loses its inline branch and the step fails naming it.
    "step-02-inline-branch-deleted": dict(file=CANON, cls="StepZeroTwoBothForms", old=INLINE_BRANCH, new="",
        expect=("Step 0.2 does not decide both forms", "**Inline form.**")),
    # AC3: the scaffold's old `Vault directives, required read` block comes back, a second home for the read.
    "scaffold-directive-line": dict(file=SCAFFOLD, cls="DirectivesOneHome",
        expect=("instructs the directive read", "agent-boot.extension.md:"),
        old="Add further Studio-specific Group 2 reads below this line, if you have any.",
        new=("**Vault directives — required read (default):**\n"
             "- All files in [`.tropo-studio/directives/`](directives/) — standing instructions to all crew.\n\n"
             "Add further Studio-specific Group 2 reads below this line, if you have any.")),
    # AC8: a `--view` instruction is added to Step 3.0, outside the established-agent rule.
    "view-on-shipped-path": dict(file=CANON, cls="ShippedPathNamesItsView", old=STEP_3_0,
        expect=("outside the established-agent rule", "99341618.md:"),
        new=STEP_3_0 + "\nBuild your view with `python3 vault/tools/tropo-orient.py --boot --as <slug> --generation <gen> --view`.\n"),
    # --- AC5 (RecipientSkipEmits) ---------------------------------------------------------
    # Today's code: only the --customer/--release flag enables the skip, so a plain run on a
    # recipient FAILs the three absent-by-design surfaces.
    "flag-only-skip": dict(file=VALIDATOR, cls="RecipientSkipEmits",
        old="        if recipient and absent and (rel in derivations or declared_if_present):\n",
        new="        if customer_mode and absent and (rel in derivations or declared_if_present):\n"),
    # The skip happens and says nothing: zero FAILs, no INFO line.
    "silent-skip": dict(file=VALIDATOR, cls="RecipientSkipEmits",
        old="            findings.append(f'[INFO] {rel} — {reason}')\n",
        new=""),
    # A code-shape check, not a behaviour regression: the validator holds its own copy of the two
    # paths. Output is unchanged today; only the identity assertion sees it.
    "copied-derivation-list": dict(file=VALIDATOR, cls="RecipientSkipEmits",
        old="    derivations = psx.PER_STUDIO_BOOT_DERIVATIONS\n",
        new="    derivations = ('.tropo/boot-digest.md', '.tropo/boot-fast-path.md')\n"),
    # --- AC6 (OneFindingPerFile) ----------------------------------------------------------
    # Each declaration is its own finding, so one missing file is reported under two names.
    "count-relocations-twice": dict(file=VALIDATOR, cls="OneFindingPerFile",
        old="        group = by_file.setdefault(resolved, {\n",
        new="        group = by_file.setdefault(rel, {\n"),
    # --- AC7 (PrincipalForOwnAgent) -------------------------------------------------------
    # Today's code: no registry step, so a skill-made agent has no principal.
    "no-registry-fallback": dict(file=OBC, cls="PrincipalForOwnAgent", old=REGISTRY_STEP, new=""),
    # A hand reimplementing the rule reads agents: before user_agents:.
    "agents-first": dict(file=OBC, cls="PrincipalForOwnAgent",
        old="        for section in ('user_agents', 'agents'):\n",
        new="        for section in ('agents', 'user_agents'):\n"),
    # A hand reimplementing the rule compares the name as written.
    "case-sensitive-name": dict(file=OBC, cls="PrincipalForOwnAgent",
        old="                name = str(row.get('name') or '').strip().lower()\n",
        new="                name = str(row.get('name') or '').strip()\n"),
    # Ruling f015259786f4 item 2: the handler is removed, so a registry that does not parse
    # escapes principal_for as a YAML error instead of the existing ValueError.
    "parse-error-escapes": dict(file=OBC, cls="PrincipalForOwnAgent", old=PARSE_HANDLER, new=""),

    # --- builder mutants, Step A ----------------------------------------------------------
    # The skip applies in any tree, recipient or not: the source Studio stops failing.
    "skip-outside-recipient": dict(file=VALIDATOR, cls="RecipientSkipEmits", mutant=True,
        old="        if recipient and absent and (rel in derivations or declared_if_present):\n",
        new="        if absent and (rel in derivations or declared_if_present):\n"),
    # The skip keys on the if-present declaration alone; the build's list decides nothing.
    "skip-by-declaration-only": dict(file=VALIDATOR, cls="RecipientSkipEmits", mutant=True,
        old="        if recipient and absent and (rel in derivations or declared_if_present):\n",
        new="        if recipient and absent and declared_if_present:\n"),
    # Relocation keeps today's flag-only predicate while the skip moves: templates FAIL plainly.
    "relocate-only-with-flag": dict(file=VALIDATOR, cls="RecipientSkipEmits", mutant=True,
        old="        if not path.is_file() and recipient and rel in recipient_relocations:\n",
        new="        if not path.is_file() and customer_mode and rel in recipient_relocations:\n"),
    # The cause and cure are dropped: the FAIL no longer says no update writes the file.
    "drop-the-cause": dict(file=VALIDATOR, cls="OneFindingPerFile", mutant=True,
        old="        if recipient and psx.is_studio_state(resolved):\n",
        new="        if False:\n"),
    # The cause rides only the missing-file FAIL; a drifted frozen root doc gets none.
    "cause-on-missing-only": dict(file=VALIDATOR, cls="OneFindingPerFile", mutant=True,
        old="                f'a compacted session gets different instructions per harness{cause}'\n",
        new="                f'a compacted session gets different instructions per harness'\n"),
    # `checked` counts declarations, not resolved files.
    "checked-counts-declarations": dict(file=VALIDATOR, cls="OneFindingPerFile", mutant=True,
        old="        total_checked += 1  # one per resolved file\n",
        new="        total_checked += len(group['declared'])  # one per resolved file\n"),
    # Talos T114's: the cause and cure ride every recipient FAIL, studio state or not.
    "cause-on-any-recipient-fail": dict(file=VALIDATOR, cls="OneFindingPerFile", mutant=True,
        old="        if recipient and psx.is_studio_state(resolved):\n",
        new="        if recipient:\n"),
    # --- builder mutants, Step B ----------------------------------------------------------
    # The path clause is stripped but not lower-cased.
    "path-clause-case-sensitive": dict(file=OBC, cls="PrincipalForOwnAgent", mutant=True,
        old="                           or row.get('activation_file') or '').lower()\n",
        new="                           or row.get('activation_file') or '')\n"),
    # user_agents: is read and agents: is ignored.
    "agents-section-ignored": dict(file=OBC, cls="PrincipalForOwnAgent", mutant=True,
        old="        for section in ('user_agents', 'agents'):\n",
        new="        for section in ('user_agents',):\n"),
    # The first matching row wins whatever its key looks like.
    "non-hex-key-accepted": dict(file=OBC, cls="PrincipalForOwnAgent", mutant=True,
        old="                    if re.fullmatch(r'[0-9a-f]{8}(?:[0-9a-f]{4})?', str(key)):\n",
        new="                    if True:\n"),
    # Rows are taken in sorted key order, not file order.
    "rows-sorted-not-file-order": dict(file=OBC, cls="PrincipalForOwnAgent", mutant=True,
        old="            for key, row in rows.items():\n",
        new="            for key, row in sorted(rows.items()):\n"),
    # Talos T114's: the key pattern widened to any 8 to 16 hex characters.
    "hex-width-widened": dict(file=OBC, cls="PrincipalForOwnAgent", mutant=True,
        old="                    if re.fullmatch(r'[0-9a-f]{8}(?:[0-9a-f]{4})?', str(key)):\n",
        new="                    if re.fullmatch(r'[0-9a-f]{8,16}', str(key)):\n"),
    # Talos T114's: the slug is lower-cased but not stripped.
    "slug-not-stripped": dict(file=OBC, cls="PrincipalForOwnAgent", mutant=True,
        old="    name_lower = agent.strip().lower()\n",
        new="    name_lower = agent.lower()\n"),
    # The refusal is right but the parse error is dropped from it.
    "parse-error-cause-dropped": dict(file=OBC, cls="PrincipalForOwnAgent", mutant=True,
        old="        raise ValueError('agent principal unavailable; repair the existing agent identity') from exc\n",
        new="        raise ValueError('agent principal unavailable; repair the existing agent identity')\n"),
    # --- AC10 (census_gate_shipped_first_generation.py) -----------------------------------
    # An unreferenced commit (git commit-tree; no ref moves, no working tree changes) whose tree is
    # HEAD's with principal_for's registry step removed while the new test stays; its parent HEAD^.
    # The gate runs with it as --tip and test_no_row_differs must fail naming the suite. It runs a
    # whole census (hours): there is no positive run here, because the positive IS AC10's command.
    "census-sees-red": dict(kind="census", file=OBC, old=REGISTRY_STEP, new=""),
}

GATE = "vault/tools/tests/census_gate_shipped_first_generation.py"
SUITE_THE_CONTROL_BREAKS = "test_shipped_first_generation_path"


def _git(*args, stdin=None, extra_env=None) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
    env.update(GIT_AUTHOR_NAME="census-control", GIT_AUTHOR_EMAIL="census-control@example.invalid",
               GIT_COMMITTER_NAME="census-control", GIT_COMMITTER_EMAIL="census-control@example.invalid")
    env.update(extra_env or {})
    done = subprocess.run(["git", "-C", str(ROOT), *args], input=stdin, capture_output=True,
                          encoding="utf-8", env=env)
    if done.returncode != 0:
        raise RuntimeError("git {} exited {}: {}".format(" ".join(args), done.returncode, done.stderr.strip()[:300]))
    return done.stdout


def census_control(name: str, case: dict) -> int:
    """census-sees-red: the regression as an unreferenced commit, then the gate with it as tip."""
    scratch = Path(tempfile.mkdtemp(prefix="sfg-census-control-"))
    try:
        text = _git("show", "HEAD:" + case["file"])
        count = text.count(case["old"])
        if count != 1:
            print("126: the fault {!r} places {} times in HEAD:{}, not once".format(name, count, case["file"]))
            return 126
        blob = _git("hash-object", "-w", "--stdin", stdin=text.replace(case["old"], case["new"], 1)).strip()
        index = {"GIT_INDEX_FILE": str(scratch / "control-index")}
        _git("read-tree", "HEAD", extra_env=index)
        mode = _git("ls-tree", "HEAD", "--", case["file"]).split()[0]
        _git("update-index", "--cacheinfo", "{},{},{}".format(mode, blob, case["file"]), extra_env=index)
        tree = _git("write-tree", extra_env=index).strip()
        commit = _git("commit-tree", tree, "-p", "HEAD^", "-m",
                      "census-sees-red control: an unreferenced commit (no ref names it)").strip()
        parent = _git("rev-parse", "HEAD^").strip()
    except (RuntimeError, IndexError) as exc:
        print("126: the control commit could not be made: {}".format(exc))
        return 126
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print("CONTROL APPLIED: {}: unreferenced commit {} ({}: principal_for's registry step removed), "
          "parent {}".format(name, commit[:12], case["file"], parent[:12]), flush=True)
    proc = subprocess.run([sys.executable, "-B", GATE, "--tip", commit, "--parent", parent, "CensusGate"],
                          cwd=str(ROOT), capture_output=True, text=True, env=_env())
    sys.stdout.write(proc.stdout)
    blocks = proc.stderr.split("=" * 70)
    caught = [b for b in blocks if "FAIL: test_no_row_differs" in b and SUITE_THE_CONTROL_BREAKS in b]
    for line in proc.stderr.splitlines():
        if line.startswith(("FAIL:", "ERROR:", "Ran ", "OK", "FAILED")):
            print("  " + line)
    if caught:
        print("red: test_no_row_differs fails naming {}; the gate exits {}".format(
            SUITE_THE_CONTROL_BREAKS, proc.returncode))
        return proc.returncode or 1
    if proc.returncode == 0:
        print("126: the gate passed on the regressed commit; the census cannot see this regression")
    else:
        print("126: the gate is red, but not by test_no_row_differs naming {}".format(SUITE_THE_CONTROL_BREAKS))
    return 126


def _env() -> dict:
    """The caller's environment minus anything that would point the run elsewhere: the suite must be
    green without PYTHONPATH, and a calling session's boot-read variables or GIT_* never apply."""
    return {k: v for k, v in os.environ.items()
            if k != "PYTHONPATH" and not k.startswith(("TROPO_BOOT_READ_", "GIT_"))}


LAST_STDERR = [""]   # the stderr of the last run_class, for a case's `expect`


def run_class(tree: Path, cls: str) -> int:
    proc = subprocess.run([sys.executable, "-B", TEST, cls], cwd=str(tree), capture_output=True,
                          text=True, env=_env(), timeout=900)
    LAST_STDERR[0] = proc.stderr
    names = []
    for ln in proc.stderr.splitlines():
        if ln.startswith(("FAIL:", "ERROR:")):
            name = ln.split(" (")[0]
            if name not in names:
                names.append(name)
    summary = [ln for ln in proc.stderr.splitlines() if ln.startswith(("Ran ", "OK", "FAILED"))]
    print("  " + "\n  ".join(names + summary))
    if proc.returncode != 0:
        # The first exception line, so a red run says WHY it is red.
        for ln in proc.stderr.splitlines():
            if re.match(r"^[A-Za-z_][\w.]*(Error|Exception)(:|$)", ln):
                print("  first reason: " + ln[:300])
                break
    return proc.returncode


def copy_tree(dest: Path) -> Path:
    """vault/tools, and .tropo/scripts beside it: the validator puts .tropo/scripts on sys.path
    (its `lib` namespace carries lib/_identity.py), so a copy without it cannot load the validator."""
    for rel in ("vault/tools", ".tropo/scripts"):
        shutil.copytree(ROOT / rel, dest / rel, ignore=shutil.ignore_patterns("__pycache__"))
    for rel in BOOT_TEXT:                      # Step C's boot text (a file is copied, a folder is copied whole)
        source = ROOT / rel
        if source.is_dir():
            shutil.copytree(source, dest / rel, ignore=shutil.ignore_patterns("__pycache__"))
        elif source.is_file():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest / rel)
    return dest


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv) -> int:
    if len(argv) != 2 or argv[1] not in CASES:
        print("usage: {} <case>\ncases: {}".format(argv[0], ", ".join(CASES)))
        return 2
    name, case = argv[1], CASES[argv[1]]
    if case.get("kind") == "census":
        return census_control(name, case)
    guarded = {rel: _digest(ROOT / rel) for rel in {case["file"], TEST}}
    tmp = Path(tempfile.mkdtemp(prefix="sfg-control-"))
    try:
        print("{}: {} ({})".format("builder mutant" if case.get("mutant") else "named control",
                                   name, case["file"]))
        print("positive: {} on the unmutated copy".format(case["cls"]))
        if run_class(copy_tree(tmp / "positive"), case["cls"]) != 0:
            print("126: the positive failed; the control is not established")
            return 126
        tree = copy_tree(tmp / "fault")
        path = tree / case["file"]
        text = path.read_text(encoding="utf-8")
        count = text.count(case["old"])
        if count != 1:
            print("126: the fault {!r} places {} times in {}, not once".format(name, count, case["file"]))
            return 126
        mutated = text.replace(case["old"], case["new"], 1)
        path.write_text(mutated, encoding="utf-8")
        after = path.read_text(encoding="utf-8")
        if after != mutated or after == text:
            print("126: the mutation did not take in {}".format(case["file"]))
            return 126
        print("CONTROL APPLIED: {}: placed once in {} (a throwaway copy); {} must fail".format(
            name, case["file"], case["cls"]))
        code = run_class(tree, case["cls"])
        if code == 0:
            print("126: the fault run passed; the test cannot see this regression")
            return 126
        missing = [text for text in case.get("expect", ()) if text not in LAST_STDERR[0]]
        if missing:
            print("126: the fault run is red, but not for the reason this control names: its failure lacks {!r}".format(missing))
            return 126
        print("red: the fault run exits {}".format(code))
        return code
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        changed = [rel for rel, digest in guarded.items() if _digest(ROOT / rel) != digest]
        if changed:
            print("125: the tree this ran from changed: {}".format(", ".join(changed)))
            sys.exit(125)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
