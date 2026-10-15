#!/usr/bin/env python3
"""
---
uid: f015f11c121a
name: git-defaults
type: tool
title: "tropo-git-defaults — give a Studio the release's Git defaults, append-only"
status: active
owner: argus
domain: "Merges a release image's .gitignore into this Studio's: creates it when absent, else appends only missing default lines; never edits a line or untracks a file."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-git-defaults.py --template <staged image>/.gitignore [--studio <dir>] [--apply]"
script_path: vault/tools/tropo-git-defaults.py
spawnable_by:
  - all-executives
  - po
input:
  type: object
  required: [template]
  properties:
    template: {type: string, description: "the release image's .gitignore; in the update walk, $STAGING/image/.gitignore. Required, with no default: the template never ships at its own path, so only the staged image carries it"}
    studio: {type: string, description: "the Studio root (default: the current directory)"}
    apply: {type: boolean, description: "write the file; without it the tool only reports what it would do"}
output:
  type: object
  properties:
    status: {type: string, enum: [would-create, would-append, created, appended, unchanged, refused]}
    exit_code: {type: integer, description: "0 done or nothing to do (a dry run included), 2 refused (nothing written)"}
writes_scope:
  - .gitignore
destructive: false
audit_required: false
governance_category: update
created: '2026-10-06'
created_by: argus-a209
modified: '2026-10-06'
modified_by: argus-a209
version: "1.0"
refs:
  - f01576beb22e
  - 166c07db
schema_version: 2
capsule_version: '1.8'
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
extraction_scope: ship
trigger_description: "Reach for this in the update walk right after the bootstrap apply (166c07db Step 6b), or once on any Studio that has no .gitignore: it gives the Studio the release's machine-scope ignore rules without touching a line the owner wrote, and prints, never runs, the git rm --cached line for anything already tracked."
---

## Intent
Give a Studio the release's Git defaults without taking its `.gitignore` away from it. The box ships
a `.gitignore` for a fresh Studio; on an update the applier never writes that file (it is customer
state, `lib/package_state_exclusions.py` `ROOT_FREEZE_REASONS`), so new default lines reach an
existing Studio only through this tool. When the Studio has no `.gitignore`, the tool creates it
from the template. Otherwise it appends the template's rule lines whose exact stripped text is
missing, under one header comment, and leaves every existing line where it is. Do not use it to
remove or reorder rules; it never does either.

## Invocation Protocol
`python3 vault/tools/tropo-git-defaults.py --template "$STAGING/image/.gitignore"` reports what it
would write. Add `--apply` to write. `--studio <dir>` names the Studio root (default: the current
directory). The update walk (166c07db, Step 6b) runs it right after the bootstrap apply.

## Input / Output
Input: the template path (required), the Studio root, and `--apply`. Output: plain lines on stdout
naming what was (or would be) created or appended, any default the owner opted out of with a
`!<pattern>` line, and, when the Studio is a Git repository, a `git rm --cached -- ...` command
naming every tracked path the template's patterns match. Past 100 such paths it prints the count,
ten of them and a `git ls-files -z ... | xargs -0 git rm --cached --` pipeline instead (one line
carrying 12,000 paths was 540 KB); the pipeline makes the same selection, opt-outs included.

## Governance
Writes one file, `<studio>/.gitignore`, and only with `--apply`, through a temporary file in the
Studio and one atomic replace. Existing bytes are kept as an exact prefix: no line is edited,
reordered or removed. A default whose exact `!<pattern>` negation the owner wrote is not added, so
an owner can opt out of one default for good, and no tracked path it matches is offered for
untracking, whether or not the default's own line is still in the file. Reads only the template
and the Studio. The
tracked-path check runs `git ls-files` in the Studio root and never `git rm`: untracking is the
owner's decision, printed for them to run.

## Verification
`vault/tools/tests/test_customer_git_defaults_f01576beb22e.py` (GitDefaultsTool): created when
absent, customer lines intact and in order, each default once, a second run a no-op, dry-run writes
nothing, the tracked path printed and still tracked, and an audit hook proving the tool opens
nothing outside the Studio and the template. `test_customer_git_defaults_corrections_f01576beb22e.py`
(OwnerOptOutBesideTheDefault): an opt-out written below the kept default is honoured in the
single command line and in the pipeline, which is run and leaves the opted-in file tracked.

## Failure Modes
The template missing or not a regular file, the Studio not a directory, or the Studio's
`.gitignore` not a regular file: exit 2, nothing written. Git absent, or the Studio not a
repository root: the tracked-path check is skipped and says so; the merge itself still runs.
A write error is raised with its path; the temporary file is removed and the old file stays.
"""
from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

GITIGNORE = ".gitignore"

#: The one comment line above every appended block. No date and no source path: the file is
#: the customer's, and a staging path or a clock in it would be noise on their next diff.
HEADER = ("# Tropo machine-scope defaults, appended by vault/tools/tropo-git-defaults.py "
          "(edit freely; a !<pattern> line opts out of that default)")

#: Past this many tracked machine-scope paths the tool prints the count, a sample and a pipeline instead
#: of one command line carrying every path. Measured on a Studio whose first commit swept in 12,000
#: generated files: a single 540 KB line, which nears this machine's 1 MB ARG_MAX at about 23,000 paths and
#: is a very large thing for an agent to read (Argus A209's call, 2026-10-06).
LIST_LIMIT = 100
SAMPLE = 10

#: Variables that point git at another repository. The tracked-path check must ask the
#: Studio's own repository, never one an outer shell happened to export.
_GIT_REDIRECT = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
                 "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM")


class Refusal(Exception):
    """A precondition failed; nothing was written."""


def rule_lines(text: str) -> list:
    """The template's rule lines: non-blank, not comments, stripped, first occurrence kept."""
    seen, rules = set(), []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped in seen:
            continue
        seen.add(stripped)
        rules.append(stripped)
    return rules


def missing_rules(existing: str, template: str) -> tuple:
    """(to_append, opted_out): template rules absent from `existing`, compared by the exact
    stripped text of whole lines. A commented-out copy, or a longer line that merely contains
    a rule, is not the rule. A rule whose exact `!<rule>` negation is present is the owner's
    opt-out and is reported, never appended, whether or not the rule's own line is still
    there: the ordinary edit keeps the shipped `*.pyc` and adds `!*.pyc` below it, and the
    tracked-path check must then never offer a deliberately tracked .pyc for untracking
    (Metis G151, correction 1). The negation is therefore checked first."""
    present = {line.strip() for line in existing.splitlines()}
    to_append, opted_out = [], []
    for rule in rule_lines(template):
        if "!" + rule in present:
            opted_out.append(rule)
            continue
        if rule in present:
            continue
        to_append.append(rule)
    return to_append, opted_out


def appended_text(existing: str, rules: list) -> str:
    """The bytes to add after `existing`: a separating newline when needed, one blank line,
    the header, then the rules, in the existing file's line-ending style."""
    newline = "\r\n" if "\r\n" in existing else "\n"
    lead = ""
    if existing and not existing.endswith(("\n", "\r")):
        lead = newline
    if existing:
        lead += newline
    return lead + newline.join([HEADER, *rules]) + newline


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8", "surrogateescape")


def _write_atomic(path: Path, text: str) -> None:
    handle, temp = tempfile.mkstemp(prefix=".gitignore.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(text.encode("utf-8", "surrogateescape"))
        if path.exists():
            os.chmod(temp, path.stat().st_mode & 0o7777)
        else:
            os.chmod(temp, 0o644)
        os.replace(temp, str(path))
    except BaseException:
        if os.path.exists(temp):
            os.remove(temp)
        raise


def tracked_machine_scope(studio: Path, template: Path, opted_out=()):
    """Tracked paths the template's patterns match, or None with a reason when the check
    cannot run. `git ls-files -c -i --exclude-from` applies real gitignore semantics
    (anchoring, directory rules, globs), relative to the repository root, which is why the
    check runs only when the Studio itself is that root. Each opted-out rule goes back in
    as a command-line negation, which git ranks above every --exclude-from pattern, so a
    path the owner chose to track is never offered for untracking."""
    if not (studio / ".git").exists():
        return None, "the Studio root is not a Git repository root (no .git here)"
    env = {k: v for k, v in os.environ.items() if k not in _GIT_REDIRECT}
    try:
        proc = subprocess.run(
            ["git", "-C", str(studio), "ls-files", "-z", "--cached", "--ignored",
             "--exclude-from=" + str(template), *("--exclude=!" + rule for rule in opted_out)],
            cwd=str(studio), env=env, stdin=subprocess.DEVNULL, capture_output=True,
            timeout=120)
    except FileNotFoundError:
        return None, "git is not installed"
    except subprocess.TimeoutExpired:
        return None, "git ls-files did not answer within 120s"
    if proc.returncode != 0:
        return None, "git ls-files failed: " + proc.stderr.decode("utf-8", "replace").strip()[:300]
    paths = [p for p in proc.stdout.decode("utf-8", "surrogateescape").split("\0") if p]
    return paths, None


def untrack_pipeline(template: Path, opted_out=()) -> str:
    """The selection tracked_machine_scope() made, as one runnable command that does not carry every path:
    `git ls-files` with the template's patterns (each opt-out back in as a command-line negation, which git
    ranks above them), NUL-separated, into `xargs -0 git rm --cached --`, which splits the list however long it
    is. Run from the Studio root, like the single-line form."""
    negations = "".join(" " + shlex.quote("--exclude=!" + rule) for rule in opted_out)
    return ("git ls-files -z --cached --ignored --exclude-from=" + shlex.quote(str(template)) + negations
            + " | xargs -0 git rm --cached --")


def run(studio: Path, template: Path, apply: bool) -> int:
    if not studio.is_dir():
        raise Refusal(f"the Studio root {studio} is not a directory")
    if not template.is_file():
        raise Refusal(f"the template {template} is not a file (pass the staged image's "
                      f".gitignore, e.g. --template \"$STAGING/image/.gitignore\")")
    target = studio / GITIGNORE
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise Refusal(f"{target} exists but is not a regular file; not touching it")

    template_text = _read(template)
    mode = "" if apply else "[DRY-RUN] "
    opted_out: list = []
    if not target.exists():
        count = len(rule_lines(template_text))
        if apply:
            _write_atomic(target, template_text)
            print(f"[CREATED] {GITIGNORE} from {template} ({count} default rules).")
        else:
            print(f"{mode}would create {GITIGNORE} from {template} ({count} default rules).")
    else:
        existing = _read(target)
        to_append, opted_out = missing_rules(existing, template_text)
        kept = {line.strip() for line in existing.splitlines()}
        for rule in opted_out:
            if rule in kept:
                print(f"[OPTED-OUT] !{rule} is in your {GITIGNORE}, so no tracked path the default "
                      f"{rule} matches is offered for untracking.")
            else:
                print(f"[OPTED-OUT] !{rule} is in your {GITIGNORE}, so the default {rule} is not added.")
        if not to_append:
            print(f"[OK] {GITIGNORE} already carries every default rule in {template}; nothing to add.")
        else:
            if apply:
                _write_atomic(target, existing + appended_text(existing, to_append))
                print(f"[APPENDED] {len(to_append)} rule(s) to {GITIGNORE} under one header; "
                      f"every line you had is unchanged:")
            else:
                print(f"{mode}would append {len(to_append)} rule(s) to {GITIGNORE} under one header:")
            for rule in to_append:
                print(f"  + {rule}")

    tracked, why_not = tracked_machine_scope(studio, template, opted_out)
    if tracked is None:
        print(f"[INFO] tracked-path check skipped: {why_not}.")
    elif len(tracked) > LIST_LIMIT:
        print(f"[TRACKED] {len(tracked)} machine-scope path(s) are already in Git history. An "
              f"ignore rule does not untrack them, and this tool never runs git rm. Review the "
              f"sample, then run this yourself from the Studio root and commit:")
        print(f"  first {SAMPLE} of {len(tracked)}: " + " ".join(shlex.quote(p) for p in tracked[:SAMPLE]))
        print("  " + untrack_pipeline(template, opted_out))
    elif tracked:
        print(f"[TRACKED] {len(tracked)} machine-scope path(s) are already in Git history. An "
              f"ignore rule does not untrack them, and this tool never runs git rm. Review the "
              f"list, then run this yourself and commit:")
        print("  git rm --cached -- " + " ".join(shlex.quote(p) for p in tracked))
    else:
        print("[OK] no machine-scope path is tracked.")
    if not apply and (not target.exists() or missing_rules(_read(target), template_text)[0]):
        print("Re-run with --apply to write.")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Give this Studio the release's Git defaults: create .gitignore when "
                    "absent, else append only the missing default rules. Dry run unless --apply.")
    parser.add_argument("--template", required=True,
                        help="the release image's .gitignore (in the update walk: "
                             "\"$STAGING/image/.gitignore\")")
    parser.add_argument("--studio", default=".", help="the Studio root (default: .)")
    parser.add_argument("--apply", action="store_true", help="write; default is a dry run")
    args = parser.parse_args(argv)
    try:
        return run(Path(args.studio).resolve(), Path(args.template).resolve(), args.apply)
    except Refusal as exc:
        print(f"[REFUSED] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
