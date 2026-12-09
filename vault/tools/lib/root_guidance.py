"""Read-only checks: which owner files still carry out-of-date shipped wording?

The ordinary upgrade never writes the owner's files (lib/package_state_exclusions.py), because
the owner may have edited them. Updated wording reaches an existing Studio through the owner's own
agent instead: one note in the project playbook (vault/playbooks/57a87001.md, section
ROOT_SECTION) lists every such edit, and the agent shows the owner one preview and makes the edits
only with the owner's yes. This module only notices what is due and says where that note is. It
never writes a file, and nothing that calls it may.

Two kinds of edit are noticed:
  - the project-filing block in the root CLAUDE.md and AGENTS.md (`findings`). The expected
    passage is read from the playbook section, the one shipped copy, never from the owner files;
    the fresh root templates carry the same block, and a test pins that.
  - the compaction-trigger line in the owner files the existing trigger check names
    (`owner_trigger_files`). The caller runs the validator's own check and this reads its
    findings; there is no second scanner here.

A leaf: imports nothing from `lib`, so any tool can load it by path.
"""
from __future__ import annotations

import json
from pathlib import Path

BEGIN = "<!-- tropo:managed:begin project-filing -->"
END = "<!-- tropo:managed:end project-filing -->"
ROOTS = ("CLAUDE.md", "AGENTS.md")
PLAYBOOK_REL = "vault/playbooks/57a87001.md"
ROOT_SECTION = "Owner-file edits after an upgrade"
POINTER = f'{PLAYBOOK_REL}, section "{ROOT_SECTION}"'

#: The phrase the validator's trigger check puts on a FAIL for a file no update writes.
OWNER_FILE_CAUSE = "an update never writes this file"

#: A linked owner file (the file or a folder on its path is a symbolic link, e.g. a
#: .claude/settings.json pointing outside the Studio) is never offered as an edit, for either
#: kind; it is flagged on its own line so the owner hears about it.
LINK_PROBLEM = "is a symbolic link"

#: The compaction-trigger sentences earlier releases shipped, each exactly as TRIGGER_LINE in
#: vault/tools/tropo-compact-continue.py read at the commit named. A file's trigger is offered
#: for replacement only when it carries one of these, character for character, exactly once:
#: never a looser match (a start phrase and the next "before any other work." can run on into the
#: owner's own text, a JSON field or the next paragraph). The current TRIGGER_LINE is not here.
#: The project playbook's part B lists the same sentences (a test pins them equal).
KNOWN_OLD_TRIGGERS = (
    # 9592a67d83 (2026-09-10) until 3642584b77 (2026-12-06); the wording in the v1.104.0 package.
    "If this agent session was compacted or auto-compacted, or you no longer remember completing "
    "boot, do not activate and never run `born`. Run `python3 vault/tools/tropo-compact-continue.py "
    "--agent <slug>` before any other work.",
    # f496f8b48c (2026-09-07) until 9592a67d83 (2026-09-10).
    "If this agent session was compacted, auto-compacted, or resumed, or you no longer remember "
    "completing boot, do not activate and never run `born`. Run `python3 "
    "vault/tools/tropo-compact-continue.py --agent <slug>` before any other work.",
    # d05e19500f (2026-08-12) until f496f8b48c (2026-09-07).
    "If this agent session was compacted or you no longer remember completing boot, do not "
    "activate and never run `born`. Run `python3 vault/tools/tropo-compact-continue.py --agent "
    "<slug>` before any other work.",
)
OUTDATED_TRIGGER = "carries an outdated compaction-trigger line"
EDITED_TRIGGER = "its compaction line has been edited; show it to the owner"
REPEATED_TRIGGER = "its compaction line appears more than once; show it to the owner"
QUOTED_ELSEWHERE = ("the old compaction sentence also appears elsewhere in the file, outside its "
                    "compaction hook; show it to the owner")
#: Problems that are never offered as an edit: each goes on its own [LEFT ALONE] line.
LEFT_ALONE = (LINK_PROBLEM, EDITED_TRIGGER, REPEATED_TRIGGER, QUOTED_ELSEWHERE)

#: A JSON settings file carries its trigger in one structured hook: the hooks.SessionStart entry
#: whose matcher is this (the same matchers test_compact_continue_harness_surfaces checks).
HOOK_MATCHERS = {".claude/settings.json": "compact", ".gemini/settings.json": "compress"}


def _hook_commands(payload, matcher: str) -> list[str]:
    hooks = payload.get("hooks") if isinstance(payload, dict) else None
    entries = hooks.get("SessionStart") if isinstance(hooks, dict) else None
    commands = []
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get("matcher") == matcher:
            for hook in entry.get("hooks") or []:
                if isinstance(hook, dict) and isinstance(hook.get("command"), str):
                    commands.append(hook["command"])
    return commands


def _trigger_disposition(studio, rel: str) -> str:
    """OUTDATED_TRIGGER when the file's live trigger is exactly one KNOWN_OLD_TRIGGERS sentence and
    replacing that one occurrence changes nothing else; otherwise the reason it is left alone.

    In a JSON settings file the sentence counts only inside the compaction hook, and only when no
    copy of it appears anywhere else in the file (an owner preference, a note, another hook)."""
    try:
        text = (Path(studio) / rel).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return EDITED_TRIGGER
    in_file = sum(text.count(old) for old in KNOWN_OLD_TRIGGERS)
    matcher = HOOK_MATCHERS.get(rel)
    if matcher is None:
        return OUTDATED_TRIGGER if in_file == 1 else EDITED_TRIGGER if in_file == 0 else REPEATED_TRIGGER
    try:
        commands = _hook_commands(json.loads(text), matcher)
    except ValueError:
        return EDITED_TRIGGER
    in_hook = sum(command.count(old) for command in commands for old in KNOWN_OLD_TRIGGERS)
    if in_hook == 0:
        return EDITED_TRIGGER
    if in_hook > 1:
        return REPEATED_TRIGGER
    return OUTDATED_TRIGGER if in_file == 1 else QUOTED_ELSEWHERE


def is_linked(studio, rel: str) -> bool:
    """True when `rel` or any folder between the Studio root and it is a symbolic link."""
    path = Path(studio)
    for part in Path(rel).parts:
        path = path / part
        if path.is_symlink():
            return True
    return False


class Unavailable(Exception):
    """The expected passage could not be read, so nothing can be judged."""


def _region(text: str) -> tuple[str | None, str | None]:
    """(the text between the markers, None) when one well-formed region is present;
    (None, None) when there are no markers; (None, why) when the markers do not pair."""
    begins, ends = text.count(BEGIN), text.count(END)
    if begins == 0 and ends == 0:
        return None, None
    if begins != 1 or ends != 1:
        return None, f"its project-filing markers do not pair ({begins} begin, {ends} end)"
    lines = text.splitlines()
    try:
        first = next(i for i, line in enumerate(lines) if line.strip() == BEGIN)
        last = next(i for i, line in enumerate(lines) if line.strip() == END)
    except StopIteration:
        return None, "a project-filing marker shares its line with other text"
    if last < first:
        return None, "its project-filing end marker comes before the begin marker"
    return "\n".join(lines[first + 1:last]).strip(), None


def expected_passage(studio) -> str:
    """The block's paragraph as the shipped playbook section states it."""
    path = Path(studio) / PLAYBOOK_REL
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Unavailable(f"{PLAYBOOK_REL} could not be read ({exc})") from exc
    heading = f"## {ROOT_SECTION}"
    if heading not in text:
        raise Unavailable(f'{PLAYBOOK_REL} has no "{ROOT_SECTION}" section')
    section = text.split(heading, 1)[1].split("\n## ", 1)[0]
    passage, problem = _region(section)
    if not passage:
        raise Unavailable(problem or f'the "{ROOT_SECTION}" section carries no project-filing block')
    return passage


def findings(studio) -> list[tuple[str, str]]:
    """(file, plain problem) for each root file without the current block. Empty means both match.
    Raises Unavailable when the expected passage itself cannot be read."""
    studio = Path(studio)
    expected = expected_passage(studio)
    found = []
    for name in ROOTS:
        path = studio / name
        if is_linked(studio, name):
            found.append((name, LINK_PROBLEM))
            continue
        if not path.exists():
            found.append((name, "does not exist, so it has no project-filing guidance"))
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            found.append((name, f"could not be read ({type(exc).__name__})"))
            continue
        current, problem = _region(text)
        if problem:
            found.append((name, problem))
        elif current is None:
            found.append((name, "is missing the project-filing guidance"))
        elif current != expected:
            found.append((name, "has outdated project-filing guidance"))
    return found


def owner_trigger_files(validator_findings, studio=None) -> list[tuple[str, str]]:
    """(file, plain problem) for each owner file the validator's trigger check failed.

    Reads the findings of tropo-validate's check_compact_continue_trigger_copy, which the caller
    runs: only a [FAIL] carrying OWNER_FILE_CAUSE is an owner file, because the check adds that
    cause only for a file no update writes. Everything else in the findings is left to the check's
    own report. Given `studio`, a linked file is reported as LINK_PROBLEM, and an outdated line
    that is not exactly one KNOWN_OLD_TRIGGERS sentence as EDITED_TRIGGER or REPEATED_TRIGGER:
    none of these is ever an edit."""
    found = []
    for line in validator_findings:
        if not line.startswith("[FAIL] ") or OWNER_FILE_CAUSE not in line:
            continue
        name = line[len("[FAIL] "):].split(" — ", 1)[0].split(" (", 1)[0]
        if studio is not None and is_linked(studio, name):
            problem = LINK_PROBLEM
        elif "does not carry the canonical trigger" in line:
            problem = OUTDATED_TRIGGER
            if studio is not None:
                problem = _trigger_disposition(studio, name)
        elif "unreadable" in line:
            problem = "could not be read, so its compaction-trigger line could not be checked"
        else:
            problem = "is missing, so it carries no compaction-trigger line"
        found.append((name, problem))
    return found


def advisory_lines(studio, indent: str = "  ", trigger_files=()) -> list[str]:
    """The human advisory, or [] when nothing is due.

    Always covers the filing block. `trigger_files` adds the owner files from
    owner_trigger_files, so one advisory names every due edit and points at the one note."""
    lines = []
    try:
        found = findings(studio)
    except Unavailable as exc:
        found = []
        lines.append(f"{indent}[WARN] root guidance could not be checked: {exc}")
    found = list(found) + list(trigger_files)
    linked = sorted({name for name, problem in found if problem == LINK_PROBLEM})
    kept = [(name, problem) for name, problem in found if problem in LEFT_ALONE and problem != LINK_PROBLEM]
    edits = [(name, problem) for name, problem in found if problem not in LEFT_ALONE]
    lines += [f"{indent}[ADVISORY] {name} {problem}." for name, problem in edits]
    if edits:
        lines.append(f"{indent}Do not edit yet. In your next message SHOW the owner every edit above (each file, "
                     f"the current text, the new text), each block and sentence in full: never summarise it and "
                     f"never point to a file instead. End that message by asking whether you may make exactly "
                     f"those edits, as {POINTER} says. Only a yes to that question, given after they have seen the "
                     f"edits, counts: a yes to the update, to an offer, or to \"shall I show you?\" does not. "
                     f"Nothing has been changed.")
    lines += [f"{indent}[LEFT ALONE] {name} {LINK_PROBLEM}: it is not offered as an edit. The "
              f"owner's agent leaves it alone and tells the owner, as {POINTER} says."
              for name in linked]
    lines += [f"{indent}[LEFT ALONE] {name}: {problem}. It is not offered as an edit." for name, problem in kept]
    return lines
