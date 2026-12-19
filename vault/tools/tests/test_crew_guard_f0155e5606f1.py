"""f0155e5606f1 (v1.106 item 13): a crew clone never carries work to another Studio.

Argus A228, evt_b51c083be28ac6fe_00004135 and 00004148. Two invented Studios side by side, real repositories.

    python3 -B -m pytest vault/tools/tests/test_crew_guard_f0155e5606f1.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from lib import crew_guard, delivery, scoped_commit  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import git_env  # noqa: E402

WHO = ("-c", "user.name=f", "-c", "user.email=f@example.invalid")


def git(root, *args):
    done = git_env.git_run(*args, cwd=root, check=False)
    assert done.returncode == 0, (args, done.stderr)
    return done.stdout.strip()


def studio(parent: Path, name: str) -> Path:
    origin = parent / "origins" / f"{name}.git"
    git_env.git_run("init", "-q", "--bare", "-b", "main", str(origin), cwd=parent)
    primary = parent / name
    git_env.git_run("clone", "-q", str(origin), str(primary), cwd=parent)
    for key, value in (("user.name", "f"), ("user.email", "f@example.invalid")):
        git(primary, "config", key, value)
    git(primary, "checkout", "-q", "-b", "main")
    (primary / "README.md").write_text(f"{name}\n", encoding="utf-8")
    git(primary, "add", "README.md")
    git(primary, "commit", "-q", "-m", name)
    git(primary, "push", "-q", "-u", "origin", "main")
    return primary


def clone(primary: Path, folder: Path) -> Path:
    git_env.git_run("clone", "-q", git(primary, "remote", "get-url", "origin"), str(folder), cwd=primary)
    for key, value in (("user.name", "f"), ("user.email", "f@example.invalid")):
        git(folder, "config", key, value)
    return folder


@pytest.fixture
def two(tmp_path, monkeypatch):
    """Studio A and Studio B under one parent; `.crew/po` is A's clone."""
    for name in (crew_guard.EXPLICIT_ENV, crew_guard.SESSION_ENV, crew_guard.JOB_ENV):
        monkeypatch.delenv(name, raising=False)
    parent = tmp_path.resolve()
    (parent / "origins").mkdir()
    a, b = studio(parent, "studio-a"), studio(parent, "studio-b")
    (parent / ".crew").mkdir()
    return parent, a, b, clone(a, parent / ".crew" / "po")


def refused(work, *words, **kwargs):
    with pytest.raises(crew_guard.CrewGuardRefusal) as said:
        crew_guard.check(work, **kwargs)
    text = str(said.value)
    assert all(word in text for word in words), text
    return text


def test_the_right_clone_and_the_primary_pass(two):
    parent, a, _b, po = two
    assert crew_guard.check(po, actor="po", primary=a, env={}) == a
    assert crew_guard.check(a, actor="po", env={}) is None
    assert crew_guard.check(po, env={crew_guard.SESSION_ENV: str(a)}) == a


def test_the_other_studios_session_is_refused_and_told_whose_it_is(two):
    _parent, _a, b, po = two
    refused(po, "another Studio", "studio-a.git", "studio-b.git", actor="po", primary=b, env={})


def test_a_binding_that_is_missing_conflicting_or_a_clone_is_refused(two):
    parent, a, b, po = two
    refused(po, "--primary", env={})
    refused(po, "different Studios", primary=a, env={crew_guard.SESSION_ENV: str(b)})
    refused(po, "crew clone", primary=po, env={})
    # a harness launched inside a clone says nothing about the Studio: not a source, and not a conflict
    refused(po, "--primary", env={crew_guard.SESSION_ENV: str(po)})
    assert crew_guard.check(po, primary=a, env={crew_guard.SESSION_ENV: str(po)}) == a


def test_the_layouts_accepted_and_refused(two):
    parent, a, _b, po = two
    git(a, "worktree", "add", "-q", "--detach", str(parent / ".crew" / "po-w" / "t1"))
    git(po, "worktree", "add", "-q", "--detach", str(parent / ".crew" / "po-w" / "t2"))
    git(a, "worktree", "add", "-q", "--detach", str(a / ".crew" / "po-w" / "inside"))
    for tree in (parent / ".crew" / "po-w" / "t1", parent / ".crew" / "po-w" / "t2", a / ".crew" / "po-w" / "inside"):
        assert crew_guard.check(tree, actor="po", primary=a, env={}) == a, tree
    for bad in (parent / ".crew", parent / ".crew" / "po-w", parent / ".crew" / "po" / "vault",
                parent / ".crew" / "a" / "b" / "c"):
        bad.mkdir(parents=True, exist_ok=True)
        refused(bad, "layout", primary=a, env={})


def test_a_tree_that_is_a_worktree_of_neither_is_refused(two):
    parent, a, _b, _po = two
    stray = parent / ".crew" / "po-w" / "stray"
    stray.parent.mkdir(parents=True)
    clone(a, stray)  # the right remote, its own repository
    refused(stray, "not a worktree", primary=a, env={})


def test_a_folder_that_is_not_beside_the_studio_is_refused(two, tmp_path):
    _parent, a, _b, _po = two
    far = tmp_path / "elsewhere" / ".crew" / "po"
    far.parent.mkdir(parents=True)
    clone(a, far)
    refused(far, "not beside", primary=a, env={})


def test_the_agent_acting_must_be_the_folders_and_only_the_night_job_is_excepted(two):
    parent, a, _b, po = two
    refused(po, "po's folder", actor="vela", primary=a, env={})
    refused(po, "po's folder", actor="vela", primary=a, env={crew_guard.JOB_ENV: crew_guard.NIGHT_JOB})
    night = clone(a, parent / ".crew" / crew_guard.NIGHT_JOB)
    refused(night, "folder", actor="vela", primary=a, env={})
    assert crew_guard.check(night, actor="vela", primary=a, env={crew_guard.JOB_ENV: crew_guard.NIGHT_JOB}) == a


@pytest.mark.parametrize("change", ["push elsewhere", "no origin"])
def test_a_differing_or_missing_target_is_refused(two, change):
    _parent, a, b, po = two
    if change == "no origin":
        git(po, "remote", "remove", "origin")
        refused(po, "no origin", primary=a, env={})
    else:
        git(po, "remote", "set-url", "--push", "origin", git(b, "remote", "get-url", "origin"))
        refused(po, "another Studio", primary=a, env={})


def test_relative_and_symlinked_remotes_resolve_to_the_same_target(two):
    parent, a, _b, po = two
    (parent / "link").symlink_to(parent / "origins")
    git(po, "remote", "set-url", "origin", str(parent / "link" / "studio-a.git"))
    assert crew_guard.check(po, primary=a, env={}) == a
    git(po, "remote", "set-url", "origin", os.path.relpath(parent / "origins" / "studio-a.git", po))
    assert crew_guard.check(po, primary=a, env={}) == a


def test_no_credential_reaches_a_message(two):
    _parent, a, _b, po = two
    git(po, "remote", "set-url", "origin", "https://someone:s3cret-token@example.invalid/x/other.git?key=s3cret")
    text = refused(po, "example.invalid", primary=a, env={})
    assert "s3cret" not in text and "someone" not in text, text
    git(a, "remote", "set-url", "origin", "https://example.invalid/x/other.git?key=s3cret")
    assert crew_guard.check(po, primary=a, env={})  is not None


def wrong_session(two, monkeypatch):
    parent, a, b, po = two
    monkeypatch.setenv(crew_guard.SESSION_ENV, str(b))
    (po / "note.md").write_text("an invented note\n", encoding="utf-8")
    return a, po


def snapshot(root: Path):
    return (git(root, "rev-parse", "HEAD"), (root / ".git" / "index").read_bytes(), git(root, "status", "--porcelain"))


def test_a_commit_in_the_wrong_studios_clone_is_refused_and_changes_nothing(two, monkeypatch):
    _a, po = wrong_session(two, monkeypatch)
    before = snapshot(po)
    made = scoped_commit.commit_paths(po, ["note.md"], "an invented commit")
    assert made.status == scoped_commit.REFUSED and "another Studio" in made.detail, made
    assert snapshot(po) == before


def test_a_push_from_the_wrong_studios_clone_is_refused(two, monkeypatch):
    a, po = wrong_session(two, monkeypatch)
    git(po, *WHO, "add", "note.md")
    git(po, *WHO, "commit", "-q", "-m", "made by hand, which the guard does not cover")
    held = git(a, "ls-remote", "origin", "main")
    tip = git(po, "rev-parse", "HEAD")
    sent, why = delivery.deliver(po, tip, [tip])
    assert not sent and "another Studio" in why, why
    pushed, detail = scoped_commit.push_fast_forward(po)
    assert not pushed and "another Studio" in detail, detail
    assert git(a, "ls-remote", "origin", "main") == held


def night_job():
    import importlib.util
    spec = importlib.util.spec_from_file_location("crew_guard_night_job", TOOLS / "tropo-fleet-ops-night.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_night_job_pushes_only_for_the_studio_its_settings_name(two, monkeypatch):
    parent, a, b, _po = two
    night = clone(a, parent / ".crew" / crew_guard.NIGHT_JOB)
    (night / "log.txt").write_text("an invented line\n", encoding="utf-8")
    git(night, *WHO, "add", "log.txt")
    git(night, *WHO, "commit", "-q", "-m", "fleet-ops-night: an invented line")
    job, held = night_job(), git(a, "ls-remote", "origin", "main")
    monkeypatch.setattr(os, "environ", dict(os.environ))  # the job sets its own marker; it must not leak between tests
    for settings in ({}, {crew_guard.EXPLICIT_ENV: str(b)}):
        os.environ.pop(crew_guard.EXPLICIT_ENV, None)
        os.environ.update(settings)
        assert job.push_bookkeeping(str(night)).startswith("push: refused"), settings
        assert git(a, "ls-remote", "origin", "main") == held
    os.environ[crew_guard.EXPLICIT_ENV] = str(a)
    assert job.push_bookkeeping(str(night)) == "pushed"
    assert git(a, "ls-remote", "origin", "main") != held


# ------------------------------------------------------------------------------------------------------------------ #
# Before the first write: the Studio's own tools, run as the clone's copy.
# ------------------------------------------------------------------------------------------------------------------ #

SHIPPED = ("tropo-emit-event.py", "tropo-lineage.py", "tropo-mint-id.py", "tropo-project.py", "tropo-preflight.py",
           "tropo-check-events.py")


def with_tools(folder: Path):
    """Copies the real tools into an existing folder, uncommitted, as the copy the agent would run."""
    (folder / "vault" / "tools").mkdir(parents=True, exist_ok=True)
    for name in SHIPPED:
        shutil.copy2(TOOLS / name, folder / "vault" / "tools" / name)
    shutil.copytree(TOOLS / "lib", folder / "vault" / "tools" / "lib", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    (folder / "vault" / "events").mkdir(parents=True, exist_ok=True)
    (folder / ".tropo").mkdir(exist_ok=True)  # with vault/, the marker the tools find a Studio's root by
    return folder


def run_tool(folder: Path, name, *args, session=None, explicit=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TROPO_", "GIT_")) and k != "CLAUDE_ENV_FILE"}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if session:
        env[crew_guard.SESSION_ENV] = str(session)
    if explicit:
        env[crew_guard.EXPLICIT_ENV] = str(explicit)
    return subprocess.run([sys.executable, str(folder / "vault" / "tools" / name), *args], cwd=str(folder), env=env,
                          capture_output=True, text=True, timeout=120)


def every_file(folder: Path):
    """Every file and its bytes, .git included: a refusal changes nothing, the index and telemetry among them."""
    return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


WRITES = (
    ("tropo-emit-event.py", "--type", "tropo.broadcast.crew", "--source", "/agents/po", "--as", "po", "--lifecycle",
     "ephemeral", "--data", "{}"),
    ("tropo-lineage.py", "born", "--agent", "po", "--by", "mike", "--model", "m"),
    ("tropo-mint-id.py",),
    ("tropo-project.py", "--as", "po", "new", "An invented project"),
    ("tropo-check-events.py", "--as", "po"),
)


@pytest.mark.parametrize("command", WRITES, ids=[c[0] for c in WRITES])
@pytest.mark.parametrize("who", ["another Studio's session", "no one says"])
def test_a_writing_tool_in_the_wrong_clone_changes_nothing(two, command, who):
    _parent, _a, b, po = two
    with_tools(po)
    before = every_file(po)
    done = run_tool(po, *command, session=b if who.startswith("another") else None)
    assert done.returncode == 1 and done.stderr.startswith("REFUSED: ") and "Nothing was written" in done.stderr, (
        done.returncode, done.stdout, done.stderr)
    assert every_file(po) == before


def test_the_right_session_is_not_refused_and_primary_on_the_command_is_enough(two):
    _parent, a, b, po = two
    with_tools(po)
    emit = WRITES[0]
    for said in ({"session": a}, {"explicit": a}):
        assert "REFUSED" not in run_tool(po, *emit, **said).stderr, said
    done = run_tool(po, *emit, "--primary", str(a))
    assert "REFUSED" not in done.stderr and "unrecognized arguments" not in done.stderr, done.stderr
    assert "different Studios" in run_tool(po, *emit, "--primary", str(a), explicit=b).stderr
    assert "another Studio" in run_tool(po, *emit, "--primary", str(b)).stderr


def test_the_primary_and_a_folder_outside_crew_are_never_asked(two):
    _parent, a, b, _po = two
    with_tools(a)
    assert "REFUSED" not in run_tool(a, *WRITES[0], session=b).stderr


BORN = ("tropo-lineage.py", "born", "--agent", "po", "--by", "mike", "--model", "m")
BOOT_TOOLS = ("tropo-boot-run.py", "tropo-compact-continue.py", "tropo-boot-read-report.py")


@pytest.mark.parametrize("binding,words", [("missing", "primary folder"), ("another Studio's", "another Studio"),
                                           ("conflicting", "different Studios")])
def test_born_without_one_right_binding_claims_no_birth(two, binding, words):
    """Argus 4159: lineage is permanent and two Studios both have a `po`, so the name cannot say which Studio this is."""
    _parent, a, b, po = two
    with_tools(po)
    before = every_file(po)
    said = {"missing": {}, "another Studio's": {"session": b}, "conflicting": {"session": a, "explicit": b}}[binding]
    done = run_tool(po, *BORN, **said)
    assert done.returncode == 1 and words in done.stderr and done.stdout == "", (done.returncode, done.stderr)
    assert every_file(po) == before


def test_a_bound_clone_boots_through_the_read_report(two):
    """Argus 4159's control: with the primary known, birth and the boot steps after it run in the clone."""
    _parent, a, _b, po = two
    with_tools(po)
    for name in BOOT_TOOLS:
        shutil.copy2(TOOLS / name, po / "vault" / "tools" / name)
    born = run_tool(po, *BORN, session=a)
    assert born.returncode == 0, born.stderr
    generation = json.loads(born.stdout.strip().splitlines()[-1])["generation"]
    who = ("--agent", "po", "--generation", generation)
    begun = run_tool(po, "tropo-boot-read-report.py", "--begin", "--agent", "po", "--harness", "claude", session=a)
    assert begun.returncode == 0 and "REFUSED" not in begun.stderr, begun.stderr
    for step in (("tropo-boot-run.py", "open", *who),
                 ("tropo-boot-run.py", "milestone", "Context Loaded", "--group", "Group 2", *who),
                 ("tropo-boot-read-report.py", "--window-id", begun.stdout.strip(), "--harness", "claude", *who),
                 ("tropo-boot-run.py", "close", *who)):
        done = run_tool(po, *step, session=a)
        assert "REFUSED" not in done.stderr and done.returncode == 0, (step, done.stdout, done.stderr)


def test_a_tool_sent_to_work_in_a_crew_folder_is_checked_there_too(two):
    _parent, a, b, po = two
    with_tools(a)
    before = every_file(po)
    done = run_tool(a, "tropo-lineage.py", "--root", str(po), "born", "--agent", "po", "--by", "mike", "--model", "m",
                    session=b)
    assert done.returncode == 1 and "another Studio" in done.stderr and every_file(po) == before, done.stderr


def test_the_read_only_check_still_runs_and_leaves_no_line(two):
    _parent, _a, b, po = two
    with_tools(po)
    before = every_file(po)
    assert "REFUSED" not in run_tool(po, "tropo-preflight.py", session=b).stderr
    assert every_file(po) == before


def test_a_stray_help_word_does_not_turn_the_guard_off(two):
    _parent, _a, b, po = two
    with_tools(po)
    before = every_file(po)
    done = run_tool(po, *WRITES[0], "-h", session=b)
    assert done.returncode == 1 and done.stderr.startswith("REFUSED: ") and every_file(po) == before, done.stderr


@pytest.mark.parametrize("tool", ["born", "retire"])
def test_a_birth_in_another_agents_folder_is_refused_and_a_retirement_is_not(two, tool):
    _parent, a, _b, po = two
    with_tools(po)
    before = every_file(po)
    args = (("born", "--agent", "talos", "--by", "mike", "--model", "m") if tool == "born"
            else ("retire", "--agent", "talos", "--letter", "none.md"))
    done = run_tool(po, "tropo-lineage.py", *args, session=a)
    refused_as_folder = "po's folder and the agent acting is talos" in done.stderr
    assert refused_as_folder == (tool == "born"), done.stderr
    if tool == "born":
        assert every_file(po) == before


def test_a_crew_folder_that_is_a_symlink_is_still_a_crew_folder(tmp_path, monkeypatch):
    for name in (crew_guard.EXPLICIT_ENV, crew_guard.SESSION_ENV, crew_guard.JOB_ENV):
        monkeypatch.delenv(name, raising=False)
    parent = tmp_path.resolve()
    (parent / "origins").mkdir()
    a, b = studio(parent, "studio-a"), studio(parent, "studio-b")
    (parent / "elsewhere").mkdir()
    (parent / ".crew").symlink_to(parent / "elsewhere")
    po = clone(a, parent / "elsewhere" / "po")
    through = parent / ".crew" / "po"
    refused(through, "another Studio", primary=b, env={})
    assert crew_guard.check(through, primary=a, env={}) == a
    # as the shell and git see it: the current folder is resolved, $PWD keeps the name
    monkeypatch.chdir(through)
    monkeypatch.setenv("PWD", str(through))
    assert Path.cwd() == po
    refused(Path.cwd(), "another Studio", primary=b, env={})


@pytest.mark.parametrize("one,other,same", [
    ("https://example.invalid/x/repo", "https://Example.invalid/x/repo.git/", True),
    ("git@example.invalid:x/repo.git", "ssh://git@example.invalid/x/repo", True),
    ("https://token@example.invalid/x/repo", "https://example.invalid/x/repo", True),
    ("https://example.invalid/x/repo", "git@example.invalid:x/repo", False),
    ("https://example.invalid/x/repo", "https://example.invalid/x/repo-two", False),
    ("ssh://git@example.invalid/x/repo", "ssh://other@example.invalid/x/repo", False),
])
def test_one_repository_spelled_two_ways_is_one_target(tmp_path, one, other, same):
    assert (crew_guard._target(tmp_path, one) == crew_guard._target(tmp_path, other)) == same


def test_a_job_told_to_work_elsewhere_leaves_no_line_of_its_own(two):
    parent, a, _b, po = two
    for folder in (a, po):
        with_tools(folder)
        shutil.copy2(TOOLS / "tropo-fleet-ops-night.py", folder / "vault" / "tools")
    before = every_file(a), every_file(po)
    done = job_run(a, po)
    assert done.returncode == 1 and "TROPO_STUDIO_PRIMARY" in done.stderr, done.stderr
    assert (every_file(a), every_file(po)) == before


def job_run(script_in: Path, clone_to_work_in: Path, primary=None):
    """The job as launchd starts it: the script, the clone as its argument, the plist's variables and no session."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TROPO_", "GIT_")) and k != "CLAUDE_ENV_FILE"}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if primary:
        env[crew_guard.EXPLICIT_ENV] = str(primary)
    return subprocess.run([sys.executable, str(script_in / "vault" / "tools" / "tropo-fleet-ops-night.py"),
                           str(clone_to_work_in)], cwd=str(clone_to_work_in), env=env, capture_output=True, text=True,
                          timeout=300)


@pytest.mark.parametrize("from_clone", [True, False], ids=["run from its clone", "run from the primary's copy"])
@pytest.mark.parametrize("settings", ["missing", "another Studio's"])
def test_the_job_stops_before_anything_when_its_settings_do_not_name_its_studio(two, from_clone, settings):
    parent, a, b, _po = two
    night = clone(a, parent / ".crew" / crew_guard.NIGHT_JOB)
    for folder in (night, a):
        with_tools(folder)
        shutil.copy2(TOOLS / "tropo-fleet-ops-night.py", folder / "vault" / "tools")
    before = every_file(night)
    done = job_run(night if from_clone else a, night, primary=None if settings == "missing" else b)
    assert done.returncode != 0 and "REFUSED" in done.stderr and "TROPO_STUDIO_PRIMARY" in done.stderr, (
        done.returncode, done.stdout, done.stderr)
    assert every_file(night) == before


def test_the_job_sends_as_vela_from_its_clone_and_no_other_folder_may(two):
    parent, a, _b, po = two
    night = with_tools(clone(a, parent / ".crew" / crew_guard.NIGHT_JOB))
    with_tools(po)
    emit = ("tropo-emit-event.py", "--type", "tropo.broadcast.crew", "--source", "/agents/vela", "--as", "vela",
            "--lifecycle", "ephemeral", "--data", "{}", "--no-push")
    env_job = {crew_guard.JOB_ENV: crew_guard.NIGHT_JOB, crew_guard.EXPLICIT_ENV: str(a)}
    for folder, expected in ((night, False), (po, True)):
        env = {**{k: v for k, v in os.environ.items() if not k.startswith(("TROPO_", "GIT_"))}, **env_job,
               "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run([sys.executable, str(folder / "vault" / "tools" / emit[0]), *emit[1:]], cwd=str(folder),
                              env=env, capture_output=True, text=True, timeout=120)
        assert ("REFUSED" in done.stderr) == expected, (folder, done.stderr)


def test_the_right_session_commits_and_pushes(two, monkeypatch):
    _parent, a, _b, po = two
    monkeypatch.setenv(crew_guard.SESSION_ENV, str(a))
    (po / "note.md").write_text("an invented note\n", encoding="utf-8")
    made = scoped_commit.commit_paths(po, ["note.md"], "an invented commit")
    assert made.status == scoped_commit.COMMITTED, made
    assert scoped_commit.push_fast_forward(po)[0]
