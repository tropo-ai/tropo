"""v1.106 item 13: a crew clone never carries work to another Studio.

A crew clone lives at `<parent>/.crew/<name>`. Two Studios beside each other can each have an agent of one name, and
the second then works in the first one's clone and pushes to the first one's remote. `check` refuses that before a
managed tool writes, commits or pushes. It does NOT protect raw `git commit` or `git push`.

Which Studio a session came from is said from OUTSIDE the suspect clone (Argus A228, evt_b51c083be28ac6fe_00004135):
`--primary`, `TROPO_STUDIO_PRIMARY`, or the folder the harness was launched in (`TROPO_BOOT_READ_ROOT`). Never the
clone's own config, its path, or the copy of the tool being run.

Accepted layouts (evt_b51c083be28ac6fe_00004148), beside the primary or inside it:
    .crew/<name>              that agent's clone
    .crew/<name>-w/<tree>     a linked worktree of the primary, or of that verified clone
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

EXPLICIT_ENV = "TROPO_STUDIO_PRIMARY"
SESSION_ENV = "TROPO_BOOT_READ_ROOT"
#: The night job sends as an agent but works in its own clone. Only the job says it is the job, and only for this folder.
JOB_ENV = "TROPO_CREW_JOB"
NIGHT_JOB = "fleet-ops-night"


class CrewGuardRefusal(Exception):
    """The message is safe to print: no credential and no raw remote URL is in it."""


def _git(root, *args):
    env = {k: v for k, v in os.environ.items()
           if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_NAMESPACE")}
    env["GIT_OPTIONAL_LOCKS"] = "0"  # a refusal changes nothing, the index included
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, env=env, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def spellings(path):
    """The names a folder goes by: as written, as the shell spells the current folder ($PWD), and resolved. A `.crew`
    that is a symlink shows only in the first two."""
    written = os.path.abspath(str(path))
    found = [written]
    shell = os.environ.get("PWD")
    if shell and os.path.isabs(shell):
        here = os.path.realpath(os.getcwd())
        if os.path.realpath(shell) == here:
            rest = os.path.relpath(os.path.realpath(str(path)), here)
            if rest != os.pardir and not rest.startswith(os.pardir + os.sep):
                found.append(os.path.normpath(os.path.join(shell, rest)))
    found.append(os.path.realpath(str(path)))
    return found


def under_crew(path) -> bool:
    return any(".crew" in Path(name).parts for name in spellings(path))


def place(work):
    """(folder holding `.crew`, agent name, tree or None) for a path under `.crew`; None outside one."""
    parts = next((Path(name).parts for name in spellings(work) if ".crew" in Path(name).parts), None)
    if parts is None:
        return None
    at = len(parts) - 1 - parts[::-1].index(".crew")
    holder, rest = Path(os.path.realpath(str(Path(*parts[:at])))), parts[at + 1:]
    if len(rest) == 1 and not rest[0].endswith("-w"):
        return holder, rest[0], None
    if len(rest) == 2 and rest[0].endswith("-w") and len(rest[0]) > 2:
        return holder, rest[0][:-2], rest[1]
    raise CrewGuardRefusal(f"{Path(*parts)} is not a crew layout this tool accepts: .crew/<name> or .crew/<name>-w/<tree>")


def bound_primary(primary=None, env=None):
    """The Studio this session came from, as a resolved folder. Refuses a missing, conflicting or clone binding."""
    env = os.environ if env is None else env
    said = [(name, value) for name, value in (("--primary", primary), (EXPLICIT_ENV, env.get(EXPLICIT_ENV))) if value]
    session = env.get(SESSION_ENV)
    # A harness launched inside a clone says where it is, not which Studio it came from.
    if session and not under_crew(session):
        said.append((SESSION_ENV, session))
    if not said:
        raise CrewGuardRefusal(f"nothing outside this clone says which Studio this session came from. Name it: "
                               f"--primary <that Studio's folder>, or set {EXPLICIT_ENV}, or work from that Studio's "
                               "primary folder.")
    folders = {os.path.realpath(value) for _name, value in said}
    if len(folders) > 1:
        raise CrewGuardRefusal("two sources name different Studios: "
                               + "; ".join(f"{name} is {os.path.realpath(value)}" for name, value in said))
    folder = Path(folders.pop())
    if any(under_crew(value) for _name, value in said):
        raise CrewGuardRefusal(f"the Studio named ({folder}) is itself a crew clone; name the primary folder")
    return folder


def _common_dir(root):
    said = _git(root, "rev-parse", "--git-common-dir")
    if said is None:
        return None
    return os.path.realpath(said if os.path.isabs(said) else os.path.join(str(root), said))


def _target(root, url):
    """One remote destination in comparable form: a local path resolved (from `root`, symlinks too). A URL without its
    web password or token, with the spellings of one repository made one: a trailing slash or `.git`, the host's case,
    and `git@host:path` for `ssh://git@host/path`. https and ssh stay different targets."""
    local = url[len("file://"):] if url.startswith("file://") else url
    if "://" not in local and not re.match(r"^[^/\\]{2,}:", local):
        return os.path.realpath(local if os.path.isabs(local) else os.path.join(str(root), local))
    url = url.rstrip("/")
    if url.endswith(".git"):
        url = url[:-len(".git")]
    short = re.match(r"^([^/:@]+@)?([^/:]{2,}):(?!//)(.*)$", url)
    if short:
        url = f"ssh://{short.group(1) or ''}{short.group(2)}/{short.group(3).lstrip('/')}"
    parts = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*)://([^/]*@)?([^/]*)(.*)$", url)
    if not parts:
        return url
    scheme, user = parts.group(1).lower(), parts.group(2) or ""
    if scheme in ("http", "https"):
        user = ""
    return f"{scheme}://{user}{parts.group(3).lower()}{parts.group(4)}"


def destinations(root):
    """(fetch targets, push targets) of `origin` as git resolves them, or None when either is missing."""
    found = []
    for extra in ((), ("--push",)):
        said = _git(root, "remote", "get-url", *extra, "--all", "origin")
        if not said:
            return None
        found.append(tuple(sorted(_target(root, url) for url in said.splitlines())))
    return tuple(found)


def redacted(targets):
    """For a message: no user, token or query string."""
    return ", ".join(re.sub(r"\?.*$", "", re.sub(r"://[^/@]*@", "://", t)) for t in targets)


def refusal(work, **said) -> str:
    """`check` as text for a caller that reports instead of raising: "" when the work may go ahead."""
    try:
        check(work, **said)
    except CrewGuardRefusal as exc:
        return str(exc)
    return ""


def check(work, *, actor=None, primary=None, env=None):
    """Raise CrewGuardRefusal unless `work` may be written, committed and pushed from. Returns the bound primary, or
    None outside any `.crew` folder, where there is nothing to check. Reads only."""
    env = os.environ if env is None else env
    found = place(work)
    if found is None:
        return None
    holder, name, _tree = found
    home = bound_primary(primary, env)
    named_by = " and ".join(source for source, value in (("--primary", primary), (EXPLICIT_ENV, env.get(EXPLICIT_ENV)),
                                                         (SESSION_ENV, env.get(SESSION_ENV)))
                            if value and os.path.realpath(value) == str(home))
    if holder not in (home, home.parent):
        raise CrewGuardRefusal(f"{work} is not beside or inside the Studio named by {named_by} ({home})")
    if actor and actor != name and not (name == NIGHT_JOB and env.get(JOB_ENV) == NIGHT_JOB):
        raise CrewGuardRefusal(f"{work} is {name}'s folder and the agent acting is {actor}")
    mine, theirs = destinations(work), destinations(home)
    if mine is None or theirs is None:
        raise CrewGuardRefusal(f"no origin to compare between {work} and {home}, so whose clone this is cannot be told")
    if mine != theirs:
        raise CrewGuardRefusal(f"{work} belongs to another Studio than the one {named_by} names. It fetches from "
                               f"{redacted(mine[0])} and pushes to {redacted(mine[1])}; {home} uses "
                               f"{redacted(theirs[0])} and {redacted(theirs[1])}")
    allowed = {_common_dir(home)}
    clone = holder / ".crew" / name
    if (clone / ".git").is_dir() and destinations(clone) == theirs:
        allowed.add(_common_dir(clone))
    common = _common_dir(work)
    if common is None or common not in allowed:
        raise CrewGuardRefusal(f"{work} is not a worktree of {home} or of {name}'s verified clone")
    return home
