"""AC11: --governed-uids-from-commit, and each of Argus A183's four conditions.

WHY THE FLAG EXISTS. The nightly lane rebuilt the whole studio index — about 40 seconds —
for one reader: build-doc-currency's uid arm, which needs a governed-uid set and resolved
it from `vault/00-index.jsonl`. That file is gitignored, so every clean CI checkout lacks
it and the arm refuses (measured on run 34230892537). Task f015063bf33c taught the guard to
take a SUPPLIED set; this flag is how a CLI caller supplies one, so the index step can go.

Before building it I checked the lane's claim that its index step has exactly one reader
rather than trusting the comment: the only other index reader among the candidate gates is
`studio_identity_problems`, and it reads the BOX's index (`box / "vault/00-index.jsonl"`),
not the source tree's. Argus verified the same independently before ruling.

THE FOUR CONDITIONS, one test each:
  (a) the flag is OPTIONAL and INERT — no flag, nothing changes, no git touched;
  (b) derivation goes through CommitRowSource ONLY, never a second implementation;
  (c) zero uids REFUSES loudly instead of supplying an empty set;
  (d) the supplied count reaches the gate's detail.

Condition (c) is the load-bearing one and it is not defensive programming. An empty set
supplied silently is not a smaller version of working — `doc_currency_problems` classifies
no token as a governed uid and the arm passes having examined nothing. That is the exact
blindness the flag exists to remove, wearing the flag's own clothes.

talos-t84, 2026-09-18.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(TOOLS))
from git_env import git_run, init_repo  # noqa: E402

PREFLIGHT = TOOLS / "tropo-release-preflight.py"

GOVERNED = """---
uid: {uid}
type: playbook
title: a governed playbook
status: published
state: active
---

Body.
"""


def _load_preflight():
    spec = importlib.util.spec_from_file_location("_ac11_preflight", PREFLIGHT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def preflight():
    return _load_preflight()


@pytest.fixture
def repo_with_governed_files(tmp_path):
    """A git repo carrying two governed records and NO index file."""
    root = tmp_path / "studio"
    init_repo(root)
    files = root / "vault" / "files"
    files.mkdir(parents=True)
    (files / "aaaaaaaa.md").write_text(GOVERNED.format(uid="aaaaaaaa"), encoding="utf-8")
    (files / "bbbbbbbb.md").write_text(GOVERNED.format(uid="bbbbbbbb"), encoding="utf-8")
    git_run("add", "-A", cwd=root)
    git_run("commit", "-m", "governed", cwd=root)
    assert not (root / "vault" / "00-index.jsonl").exists()
    return root


# ── condition (a): optional and inert ────────────────────────────────────────

def test_without_the_flag_the_commit_row_provider_is_never_reached(preflight, monkeypatch):
    """No flag, no derivation — proven by making the derivation impossible.

    `_load_commit_rows` is replaced with something that raises. If any no-flag path
    reached it, this test would fail loudly rather than the flag quietly becoming
    mandatory. Asserting "nothing changed" by observing a green run proves nothing; this
    asserts it by removing the capability.
    """
    def explode():
        raise AssertionError("the commit-row provider was loaded without the flag")

    monkeypatch.setattr(preflight, "_load_commit_rows", explode)
    exit_code = preflight.main(["--phase", "candidate", "--vault", str(TOOLS.parents[1])])
    assert exit_code in (preflight.EXIT_OK, preflight.EXIT_REFUSED, preflight.EXIT_OPERATIONAL)


def test_the_tool_runs_with_no_flag_in_a_tree_with_no_git(tmp_path):
    """Condition (a), the literal statement: no flag, no git, still runs.

    A subprocess, not an in-process call, because the claim is about the TOOL — that a
    caller in a tree that is not a git repository at all is unaffected by a flag they did
    not pass. Run in-process the ambient repo would satisfy git and the test would pass
    for the wrong reason.
    """
    bare_tree = tmp_path / "not-a-repo"
    (bare_tree / "vault").mkdir(parents=True)
    assert not (bare_tree / ".git").exists()
    proc = subprocess.run(
        [sys.executable, str(PREFLIGHT), "--phase", "candidate", "--vault", str(bare_tree)],
        capture_output=True, text=True, timeout=300)
    combined = proc.stdout + proc.stderr
    assert "governed uids:" not in combined, "the derivation ran without being asked"
    assert "commit_rows" not in combined
    # It may refuse gates for want of a box; it must not fail FOR WANT OF GIT.
    assert "not a git repository" not in combined.lower()


# ── condition (b): CommitRowSource only ──────────────────────────────────────

def test_the_derivation_goes_through_commit_row_source(preflight, monkeypatch,
                                                       repo_with_governed_files, capsys):
    """One provider. If a second implementation ever appears, this stops being green."""
    seen = {}
    real = preflight._load_commit_rows()

    class Recording(real.CommitRowSource):
        def __init__(self, repo, commit="HEAD", **kw):
            seen["repo"], seen["commit"] = repo, commit
            super().__init__(repo, commit, **kw)

    shim = type(sys)("shimmed_commit_rows")
    shim.CommitRowSource = Recording
    monkeypatch.setattr(preflight, "_load_commit_rows", lambda: shim)
    preflight.main(["--phase", "candidate", "--vault", str(repo_with_governed_files),
                    "--governed-uids-from-commit", "HEAD"])
    assert seen["commit"] == "HEAD"
    assert seen["repo"].endswith(".git")
    assert "governed uids: 2" in capsys.readouterr().out


# ── condition (c): zero refuses loudly ───────────────────────────────────────

def test_zero_governed_uids_refuses_instead_of_supplying_an_empty_set(tmp_path):
    """THE CONDITION THAT MATTERS. An empty set supplied is not a smaller version of
    working: the uid arm classifies no token and passes having examined nothing."""
    root = tmp_path / "empty-studio"
    init_repo(root)
    git_run("commit", "--allow-empty", "-m", "no governed files", cwd=root)
    proc = subprocess.run(
        [sys.executable, str(PREFLIGHT), "--phase", "candidate", "--vault", str(root),
         "--governed-uids-from-commit", "HEAD"],
        capture_output=True, text=True, timeout=300)
    assert proc.returncode != 0, "a commit yielding zero governed uids must not exit clean"
    assert "ZERO governed uids" in proc.stderr
    assert "examined nothing" in proc.stderr


# ── condition (d): the count reaches the detail ──────────────────────────────

def test_the_supplied_count_reaches_the_gate_detail(preflight, repo_with_governed_files,
                                                    tmp_path):
    """A reader must be able to tell 'nothing was wrong' from 'nothing was examined'."""
    # The guard imports the scan tool FROM the source tree, so the fixture must carry it or
    # the gate refuses before it ever reaches the pass detail this test is about. Measured
    # the first time this ran: it failed on the absent tool, not on the count.
    import shutil
    src_tools = repo_with_governed_files / "vault" / "tools"
    src_tools.mkdir(parents=True, exist_ok=True)
    shutil.copy(TOOLS / "tropo-check-doc-currency.py",
                src_tools / "tropo-check-doc-currency.py")
    box = tmp_path / "box"
    (box / "vault" / "playbooks").mkdir(parents=True)
    (box / "vault" / "playbooks" / "11112222.md").write_text(
        "---\nuid: 11112222\ntype: playbook\n---\n# walk\n", encoding="utf-8")
    context = {"source_tree": str(repo_with_governed_files), "extracted_tree": str(box),
               "governed_uids": {"aaaaaaaa", "bbbbbbbb"}}
    outcome = preflight._build_doc_currency(context)
    assert "2 governed uid(s) supplied by the caller" in outcome.detail

    # UNSUPPLIED, NO INDEX: this is the lane's original problem, reproduced. A clean CI
    # checkout has no vault/00-index.jsonl because it is gitignored, so the arm refuses —
    # which is why the lane rebuilt a whole studio index for this one reader, and why the
    # flag above exists. Asserted rather than described, so the justification for the flag
    # is a measurement in the suite and not a sentence in a commit message.
    del context["governed_uids"]
    unsupplied = preflight._build_doc_currency(context)
    assert unsupplied.verdict == preflight.VERDICT_REFUSED
    assert "uid arm evaluated nothing" in unsupplied.detail

    # UNSUPPLIED, WITH an index: the pre-existing path, unchanged, and its detail says so.
    (repo_with_governed_files / "vault" / "00-index.jsonl").write_text(
        json.dumps({"uid": "aaaaaaaa", "type": "playbook"}) + "\n", encoding="utf-8")
    with_index = preflight._build_doc_currency(context)
    assert "resolved from the source tree's index" in with_index.detail


# ── the lane, structurally ───────────────────────────────────────────────────

LANE = TOOLS.parents[1] / ".github" / "workflows" / "candidate.yml"


@pytest.mark.skipif(not LANE.is_file(), reason="no candidate lane in this tree")
def test_the_lane_derives_no_studio_index_and_supplies_the_set_instead():
    """AC11: 'the studio index rebuild step is gone'.

    Asserted against the lane file rather than against a run, because a run proves the
    lane is green and this claim is about what the lane no longer DOES. The pair is the
    point: the rebuild must be absent AND the replacement must be present. Asserting only
    the absence would go green on a lane that removed the step and forgot the flag, which
    is the state where build-doc-currency silently refuses every night.

    BOTH HALVES IGNORE COMMENTS, and the second one did not until Metis G136 caught it
    as a non-author (evt_18a966e2925916eb_00000357). The absence check excluded comment
    lines from the start; the presence check read the whole file, and the flag also
    appears in the comment block explaining why the index step went away. So deleting the
    flag from the actual gates command left this test GREEN.

    The control I ran on myself missed it because I deleted EVERY line mentioning the
    flag, comment included. Metis deleted only the command line, which is the regression a
    real hand makes, and the test stayed green. A test satisfied by prose describing the
    mechanism, rather than by the mechanism, is the same defect family this whole session
    has been chasing — written into the test that pins it.
    """
    lines = [ln for ln in LANE.read_text(encoding="utf-8").splitlines()
             if not ln.lstrip().startswith("#")]
    code = "\n".join(lines)
    run_lines = [ln for ln in lines if "tropo-rebuild-index.py" in ln]
    assert run_lines == [], (
        "the candidate lane still derives a studio index: %s" % run_lines)
    assert "--governed-uids-from-commit" in code, (
        "the lane removed the index rebuild without supplying the governed-uid set; "
        "build-doc-currency's uid arm would refuse on every run. (Comment lines are "
        "excluded here: a comment naming the flag is not the lane passing it.)")


@pytest.mark.skipif(not LANE.is_file(), reason="no candidate lane in this tree")
def test_the_rebuild_leg_can_authenticate_its_own_fetch():
    """The leg fetches a commit the shallow checkout does not have, and needs a credential.

    `Check out HEAD` sets `persist-credentials: false`, so the runner holds no git
    credential — right for a lane that only reads the commit it was handed, fatal for the
    one step that must fetch a different one. Measured by metis-g136 on run 35347126037:
    the fetch died with "could not read Username for https://github.com", the leg produced
    no stops line and no digest, and the lane still reported success.

    The token is supplied for that ONE fetch as a header. This test pins both halves —
    the credential is present AND `persist-credentials: false` stays — because "fix the
    fetch" has an easy wrong answer that also makes the symptom go away: turning persisted
    credentials back on for the whole job.
    """
    text = LANE.read_text(encoding="utf-8")
    assert "persist-credentials: false" in text, (
        "the job re-enabled persisted credentials for every step; the narrow fix is a "
        "token on the one fetch that needs it")
    step = text.split("The zero-change rebuild of the last shipped release", 1)[1]
    step = step.split("\n      - name:", 1)[0]
    assert "GH_TOKEN" in step and "github.token" in step, (
        "the rebuild leg has no credential for its fetch; it will die on "
        "'could not read Username' exactly as it did on run 35347126037")
    assert "http.extraheader" in step


@pytest.mark.skipif(not LANE.is_file(), reason="no candidate lane in this tree")
def test_every_failure_path_in_the_rebuild_leg_announces_itself():
    """A failed leg must not read as a passed one — the defect I built, then cured.

    The step is `continue-on-error` by ruling f015e0581314 (the lane decides nothing), and
    that is how a failing rebuild sat inside a green run with no stops line and nothing
    saying why. Keeping the ruling AND making failure visible means every exit path prints
    one greppable `ZERO-CHANGE REBUILD:` verdict, and a failure prints no `stops:` line at
    all — so AC11's own verify, which greps `^stops: `, finds nothing rather than finding
    a green run that implies success.
    """
    text = LANE.read_text(encoding="utf-8")
    step = text.split("The zero-change rebuild of the last shipped release", 1)[1]
    step = step.split("\n      - name:", 1)[0]
    exits = step.count("exit 1")
    verdicts = step.count("ZERO-CHANGE REBUILD:")
    assert exits >= 1, "the leg has no failure path at all, which cannot be right"
    assert verdicts >= exits + 1, (
        "%d exit path(s) but only %d verdict line(s) — at least one way out of this step "
        "is silent, and silence inside continue-on-error reads as success"
        % (exits, verdicts))
    # AND THE REASON, not just the fact. Run 35350453975 printed `stops: 1` and no stop
    # anywhere in the log: the leg said "its stop is above" while `tail -40` had cut it,
    # so the next reader had to infer the cause from which check printed last. The program
    # writes check, file and cure to release-stop.json exactly so nobody has to.
    assert "release-stop.json" in step, (
        "the leg announces a failure without printing the stop the program wrote; a "
        "verdict with no reason sends the reader back to guessing from the tail")


@pytest.mark.skipif(not LANE.is_file(), reason="no candidate lane in this tree")
def test_the_lane_says_the_proof_equality_is_not_yet_active():
    """AC11's last clause: 'the lane says so until then'.

    The content_sha256 equality against a shipped release's own proof cannot run until a
    release entry carries one, and none does. A comparison that cannot run has not passed,
    so the lane has to say it out loud rather than let a green run imply it.
    """
    text = LANE.read_text(encoding="utf-8")
    assert "NOT YET ACTIVE" in text
    assert "has not passed" in text
