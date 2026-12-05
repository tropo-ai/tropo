#!/usr/bin/env python3
"""f01562c7263e: a birth on main is committed and pushed, so other clones can see it.

`tropo-lineage.py born` used to append the lineage line, sync the unified entry, send the crew
broadcast and stop. Nothing committed or pushed it: argus-a203's birth sat on one clone for about
seven hours, and this boot (talos T104) was carried to origin by another agent. A birth other
machines cannot see did not happen for them, and one of them could be issued the same generation.

WHAT THIS PINS, each with a scenario that returns a list of violations (empty is good):

  1. A birth on main reaches origin, in a commit of exactly three paths: the lineage file, the
     unified entry it synced, and the ONE event stream its broadcast wrote.
  2. It takes only those paths: a neighbour's dirty tracked file, staged file, untracked file and
     half-written event stream are left exactly as they were.
  3. It never commits from another branch or a detached HEAD (the push is HEAD:main, so that
     would publish the branch; the same harm as f0158609acd0).
  4. It does not carry this machine's tool-call logs (retirement does; a birth does not).
  5. It never costs the birth: an unreachable origin, an origin that moved and --no-commit all
     exit 0 with the line on disk, and nothing is forced.
  6. INTEGRATE BEFORE COMMITTING (argus-a207's gate, 2026-10-04): on main it fetches and fast-forwards
     FIRST. Origin ahead and nothing in the way: integrate, commit, push, and local main equals
     origin main. Origin ahead and a neighbour's dirty file in the way: commit NOTHING, say why, and
     never leave local main unable to fast-forward (a stranded commit diverges main for every agent
     in the shared tree). `retire` shares commit_and_push and gets the same order.
  7. AHEAD of origin (argus-a207's second gate): a neighbour's unpushed commit on main with origin
     unmoved. A push of HEAD:main would publish it, so commit NOTHING and name those commits.
  8. OFF main (f015d5f007db, ruled with the lean): a close from a side branch or a detached HEAD commits by
     pathspec and NEVER pushes HEAD:main (that would fast-forward main to the branch's tip); the step
     says where it committed and that it did not push.
  9. UNREADABLE LOG (argus-a208's should-fix on the G1 landing, evt 2077, M1): when `git log
     origin/main..HEAD` itself FAILS, the wall before the push has nothing to read, and a push of
     HEAD:main would publish whatever it never listed. The step commits by pathspec, does NOT push, and
     says why. The path is real when this tree has no refs/remotes/origin/main and its fetch cannot
     restore it while a push still lands (the G1 probe's shape, with the ref missing).

EVERY CONTROL IS A ONE-LINE MUTANT of the tool that must turn its own scenario red, and each
mutation is asserted to have taken (a mutation that does not apply looks like a test that cannot
fail). The emitter in the fixture is a stub that prints the SHAPE the real emitter printed on
2026-10-04; the parser is also checked against that captured output verbatim.
"""
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1]
TOOL = TOOLS / "tropo-lineage.py"
AGENT = "metis"
ENTRY_REL = "vault/agents/aaaaaaaa.md"
LINEAGE_REL = f"agents/{AGENT}/lineage.jsonl"
WRITER = "0123456789abcdef"
STREAM_REL = f"vault/events/streams/{WRITER}.jsonl"
NEIGHBOUR_STREAM_REL = "vault/events/streams/ffffffffffffffff.jsonl"

# What tropo-emit-event.py really printed on success (2026-10-04, talos T104), verbatim.
REAL_EMIT_OUTPUT = ('{"id": "evt_ccf55e8a79d5023d_00001174", "event_uid": '
                    '"evt_ccf55e8a79d5023d_00001174", "display_seq": 18828, "ts": "2026-10-04T02:13:31Z"}\n')

EMIT_STUB = '''import json, pathlib, sys
streams = pathlib.Path("vault/events/streams"); streams.mkdir(parents=True, exist_ok=True)
with (streams / "%s.jsonl").open("a") as f:
    f.write(json.dumps({"type": "tropo.broadcast.crew", "argv": sys.argv[1:4]}) + "\\n")
print(json.dumps({"id": "evt_%s_00000001", "event_uid": "evt_%s_00000001", "display_seq": 1,
                  "ts": "2026-10-04T00:00:00Z"}))
''' % (WRITER, WRITER, WRITER)

ENTRY = """---
uid: aaaaaaaa
type: agent
agent: metis
status: active
generation: G0
party_uid: bbbbbbbb
state: active
---

# Metis, a fixture entry

The body must survive a birth untouched.
"""


def git(cwd, *args, check=True):
    p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=60)
    if check and p.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {p.stderr}")
    return p.stdout.rstrip("\n")   # not .strip(): it would eat the leading space of the first status line


class Studio:
    """A scratch Studio: a work clone on main with a bare origin, seeded and pushed."""

    def __init__(self):
        self.base = pathlib.Path(tempfile.mkdtemp(prefix="birthpush-"))
        self.origin = self.base / "origin.git"
        self.root = self.base / "work"
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        git(self.origin, "symbolic-ref", "HEAD", "refs/heads/main")
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.root)],
                       check=True, capture_output=True)
        git(self.root, "config", "user.email", "t@t")
        git(self.root, "config", "user.name", "t")
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/main")
        self.put("agents/%s/%s-activation.md" % (AGENT, AGENT), "agent_uid: aaaaaaaa\n")
        self.put(ENTRY_REL, ENTRY)
        self.put("vault/tools/tropo-emit-event.py", EMIT_STUB)
        self.put(STREAM_REL, '{"seed": 1}\n')
        self.put(NEIGHBOUR_STREAM_REL, '{"neighbour": 1}\n')
        self.put("neighbour.txt", "one\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "seed")
        git(self.root, "push", "-q", "origin", "main")

    def put(self, rel, text, append=False):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a" if append else "w", encoding="utf-8") as f:
            f.write(text)

    def born(self, tool=TOOL, *extra, by="mike"):
        p = subprocess.run([sys.executable, str(tool), "--root", str(self.root), "born",
                            "--agent", AGENT, "--by", by, *extra],
                           capture_output=True, text=True, timeout=120)
        out = json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}
        return p.returncode, out, p.stderr

    def origin_files(self):
        """Paths of the newest commit on origin/main, and its parent, to see what a birth added."""
        return set(git(self.origin, "show", "--name-only", "--format=", "main").splitlines())

    def origin_has_line(self):
        return '"gen": "G1"' in git(self.origin, "show", f"main:{LINEAGE_REL}", check=False)

    def move_origin(self, rel, text):
        """Another machine pushes a commit to origin/main behind this clone's back; returns its tip."""
        other = self.base / "other"
        if not other.exists():
            subprocess.run(["git", "clone", "-q", str(self.origin), str(other)], check=True,
                           capture_output=True)
            git(other, "config", "user.email", "o@o")
            git(other, "config", "user.name", "o")
        (other / rel).write_text(text, encoding="utf-8")
        git(other, "add", rel)
        git(other, "commit", "-qm", f"origin moved: {rel}")
        git(other, "push", "-q", "origin", "main")
        return git(self.origin, "rev-parse", "main")

    def head_is_ancestor_of_origin(self):
        """True while this clone's main can still fast-forward to origin's (it is not ahead of it)."""
        return subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", "origin/main"],
                              cwd=str(self.root), capture_output=True).returncode == 0

    def close(self):
        shutil.rmtree(self.base, ignore_errors=True)


# ----------------------------- scenarios: each returns violations -----------------------------

def scenario_reaches_origin(tool, **_):
    s = Studio()
    try:
        rc, out, err = s.born(tool)
        v = []
        if rc != 0:
            v.append(f"exit {rc}: {err[-200:]}")
        if not s.origin_has_line():
            v.append("the lineage line is not on origin/main")
        want = {LINEAGE_REL, ENTRY_REL, STREAM_REL}
        if s.origin_files() != want:
            v.append(f"the birth commit holds {sorted(s.origin_files())}, not exactly {sorted(want)}")
        return v
    finally:
        s.close()


def scenario_only_its_own_paths(tool, **_):
    s = Studio()
    try:
        s.put("neighbour.txt", "two\n", append=True)              # a neighbour's dirty tracked file
        s.put(NEIGHBOUR_STREAM_REL, '{"half": "written"}\n', append=True)  # and their event stream
        s.put("staged.txt", "staged\n"); git(s.root, "add", "staged.txt")  # their staged file
        s.put("scratch.txt", "untracked\n")                        # and an untracked one
        rc, out, err = s.born(tool)
        v = []
        if rc != 0:
            v.append(f"exit {rc}")
        took = s.origin_files() & {"neighbour.txt", NEIGHBOUR_STREAM_REL, "staged.txt", "scratch.txt"}
        if took:
            v.append(f"the birth commit took a neighbour's paths: {sorted(took)}")
        status = git(s.root, "status", "--porcelain")
        for needle, why in ((" M neighbour.txt", "neighbour.txt no longer dirty"),
                            ("A  staged.txt", "staged.txt no longer staged"),
                            ("?? scratch.txt", "scratch.txt no longer untracked")):
            if needle not in status:
                v.append(why)
        return v
    finally:
        s.close()


def scenario_side_branch(tool, detached=False, **_):
    s = Studio()
    try:
        git(s.root, "checkout", "-q", *(["--detach"] if detached else ["-b", "side"]))
        before = git(s.root, "rev-parse", "HEAD")
        rc, out, err = s.born(tool)
        v = []
        if rc != 0:
            v.append(f"exit {rc}")
        if git(s.root, "rev-parse", "HEAD") != before:
            v.append("a commit was made off main")
        if s.origin_has_line():
            v.append("the line reached origin/main from a side branch")
        if not detached and not any("not main" in n for n in out.get("notes", [])):
            v.append(f"a side-branch birth must still say so; notes={out.get('notes')}")
        return v
    finally:
        s.close()


def scenario_tool_log_not_carried(tool, **_):
    s = Studio()
    try:
        s.put("toollog-marker.jsonl", '{"log": 1}\n')   # what the stubbed carry_paths offers
        rc, out, err = s.born(tool)
        v = []
        if rc != 0:
            v.append(f"exit {rc}")
        if "toollog-marker.jsonl" in s.origin_files():
            v.append("a birth carried this machine's tool-call logs")
        if not s.origin_has_line():
            v.append("the birth did not reach origin (the scenario proves nothing)")
        return v
    finally:
        s.close()


def scenario_genesis_birth_commits_nothing(tool, **_):
    """`tropo-genesis-companions.py` births each companion with `--by studio-genesis` in the
    middle of an install; a commit per companion would leave a half-installed Studio in the
    customer's history, and genesis is not an agent boot, so no one needs telling."""
    s = Studio()
    try:
        before = git(s.root, "rev-parse", "HEAD")
        rc, out, err = s.born(tool, by="studio-genesis")
        v = []
        if rc != 0:
            v.append(f"exit {rc}")
        if '"gen": "G1"' not in (s.root / LINEAGE_REL).read_text(encoding="utf-8"):
            v.append("the genesis birth did not land on disk (the scenario proves nothing)")
        if git(s.root, "rev-parse", "HEAD") != before:
            v.append("a genesis birth made a commit")
        if s.origin_has_line():
            v.append("a genesis birth reached origin")
        return v
    finally:
        s.close()


def scenario_origin_moved_integrates(tool, **_):
    """Origin is ahead and nothing local is in the way: the birth integrates FIRST, then commits
    and pushes, so local main and origin main end up the same commit (argus-a207's gate)."""
    s = Studio()
    try:
        tip = s.move_origin("other.txt", "moved\n")
        rc, out, err = s.born(tool)
        v = []
        if rc != 0:
            v.append(f"exit {rc}: {err[-200:]}")
        if not s.origin_has_line():
            v.append("the birth did not reach origin after origin moved (it must integrate, then push)")
        if git(s.root, "rev-parse", "HEAD") != git(s.origin, "rev-parse", "main"):
            v.append("local main and origin main differ after the birth")
        if not (s.root / "other.txt").exists():
            v.append("the tree did not integrate origin's commit")
        if subprocess.run(["git", "merge-base", "--is-ancestor", tip, "main"], cwd=str(s.origin),
                          capture_output=True).returncode != 0:
            v.append("origin's own commit is no longer in its history (it was rewritten)")
        return v
    finally:
        s.close()


def scenario_origin_moved_over_a_dirty_file(tool, **_):
    """Argus's morning: origin ahead AND a neighbour's uncommitted file in the way, so the tree cannot
    fast-forward. A commit now would leave main unable to fast-forward for every agent sharing the
    tree. Nothing is committed, the line is on disk, and the note names the cause."""
    s = Studio()
    try:
        s.put("neighbour.txt", "local dirty edit\n", append=True)
        s.move_origin("neighbour.txt", "the origin's version\n")
        before = git(s.root, "rev-parse", "HEAD")
        rc, out, err = s.born(tool)
        v = []
        if rc != 0:
            v.append(f"exit {rc}: {err[-200:]}")
        if git(s.root, "rev-parse", "HEAD") != before:
            v.append("a commit was made while origin was ahead and this tree could not integrate")
        if not s.head_is_ancestor_of_origin():
            v.append("local main was left unable to fast-forward to origin")
        notes = " ".join(out.get("notes", []))
        if "not-committed" not in notes:
            v.append(f"the birth did not say it committed nothing; notes={out.get('notes')}")
        if "neighbour.txt" not in notes:
            v.append("the note does not name the file in the way")
        if '"gen": "G1"' not in (s.root / LINEAGE_REL).read_text(encoding="utf-8"):
            v.append("the lineage line is not on disk")
        if s.origin_has_line():
            v.append("the line reached origin without a commit")
        if "local dirty edit" not in (s.root / "neighbour.txt").read_text(encoding="utf-8"):
            v.append("the neighbour's uncommitted edit was touched")
        return v
    finally:
        s.close()


def _lineage_module(tool):
    """The tool loaded as a module, so a scenario can call commit_and_push with the retirement close's own
    arguments. The directory of `tool` goes first on the path so its own `lib` is the one imported."""
    spec = importlib.util.spec_from_file_location("lineage_scn_" + pathlib.Path(tool).parent.name, tool)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(pathlib.Path(tool).parent))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.pop(0)
    return mod


def scenario_ahead_of_origin(tool, fetch_fails=False, **_):
    """argus-a207's second gate: a neighbour's UNPUSHED commit on main and origin unmoved. A push of
    HEAD:main publishes it, so the birth must commit NOTHING and name those commits, never publish
    someone else's work with exit 0 and no note.

    `fetch_fails` is argus-a208's G1 probe shape (agents/argus/.tropo-capsule/workspace/
    probe_fetchfail_f01562c7263e.py): the fetch URL is broken and the push URL works, so the first
    fetch fails and a push would still land. The answer must be the same."""
    s = Studio()
    try:
        s.put("neighbours-unfinished.txt", "not ready for main\n")
        git(s.root, "add", "neighbours-unfinished.txt")
        git(s.root, "commit", "-qm", "a neighbour's unfinished commit, not pushed")
        theirs = git(s.root, "rev-parse", "HEAD")
        if fetch_fails:
            git(s.root, "remote", "set-url", "origin", str(s.base / "no-such-origin.git"))
            git(s.root, "remote", "set-url", "--push", "origin", str(s.origin))
        rc, out, err = s.born(tool)
        v = []
        if rc != 0:
            v.append(f"exit {rc}: {err[-200:]}")
        if git(s.root, "rev-parse", "HEAD") != theirs:
            v.append("a commit was made on top of unpushed work")
        if subprocess.run(["git", "merge-base", "--is-ancestor", theirs, "main"], cwd=str(s.origin),
                          capture_output=True).returncode == 0:
            v.append("the neighbour's unpushed commit was published")
        notes = " ".join(out.get("notes", []))
        if "not-committed" not in notes:
            v.append(f"the birth did not say it committed nothing; notes={out.get('notes')}")
        if theirs[:9] not in notes:
            v.append("the note does not name the unpushed commit")
        if fetch_fails and "fetch failed" not in notes:
            v.append("the note does not say the comparison was against the last-known origin/main")
        if '"gen": "G1"' not in (s.root / LINEAGE_REL).read_text(encoding="utf-8"):
            v.append("the lineage line is not on disk")
        return v
    finally:
        s.close()


def scenario_close_ahead_warns_and_does_not_push(tool, **_):
    """argus-a208's ruling (evt 2052): a close ahead of origin commits its OWN files by pathspec and does
    NOT push. It returns committed-not-pushed with a WARN naming every commit in origin/main..HEAD it did
    not make, by sha and subject, and the cure (inspect, then `git push origin HEAD:main`, which is the
    explicit confirm). The tool cannot tell an agent's own clone from a shared tree, so the earlier
    commit here is anybody's. Called with the close's own arguments."""
    s = Studio()
    try:
        s.put("earlier.txt", "an earlier local commit\n")
        git(s.root, "add", "earlier.txt")
        git(s.root, "commit", "-qm", "an earlier commit, not pushed")
        earlier = git(s.root, "rev-parse", "HEAD")
        origin_before = git(s.origin, "rev-parse", "main")
        s.put("agents/metis/transfers/G1.md", "a letter\n")
        step = _lineage_module(tool).commit_and_push(s.root, ["agents/metis/transfers/G1.md"],
                                                     "metis G1 retired: one-call close")
        v = []
        if git(s.origin, "rev-parse", "main") != origin_before:
            v.append("the close published a commit it did not make")
        if step["status"] != "committed-not-pushed":
            v.append(f"status {step['status']!r}, wanted committed-not-pushed")
        detail = step["detail"]
        if not detail.startswith("WARN"):
            v.append(f"the step does not WARN: {detail[:120]}")
        if earlier[:9] not in detail or "an earlier commit, not pushed" not in detail:
            v.append("the WARN does not name the other commit by sha and subject")
        if "git push origin HEAD:main" not in detail:
            v.append("the WARN does not give the cure")
        own = git(s.root, "show", "--name-only", "--format=", "HEAD").split()
        if own != ["agents/metis/transfers/G1.md"] or git(s.root, "rev-parse", "HEAD^") != earlier:
            v.append(f"the close's own commit is not exactly its own files on top: {own}")
        return v
    finally:
        s.close()


def scenario_off_main_commits_but_never_pushes(tool, detached=False, **_):
    """f015d5f007db (ruled with the lean): the retirement close from a side branch or a detached HEAD
    commits by pathspec but never pushes HEAD:main, which would fast-forward main to that branch's tip and
    publish every commit on it. Called with the close's own arguments (tool-log carry on, long timeout)."""
    s = Studio()
    try:
        git(s.root, "checkout", "-q", *(["--detach"] if detached else ["-b", "somebody-elses-branch"]))
        s.put("their-unfinished-work.txt", "not ready for main\n")
        git(s.root, "add", "their-unfinished-work.txt")
        git(s.root, "commit", "-qm", "their unfinished commit on their branch")
        theirs = git(s.root, "rev-parse", "HEAD")
        origin_before = git(s.origin, "rev-parse", "main")
        s.put("agents/metis/transfers/G1.md", "a letter\n")
        step = _lineage_module(tool).commit_and_push(s.root, ["agents/metis/transfers/G1.md"],
                                                     "metis G1 retired: one-call close")
        v = []
        if step["status"] != "committed-not-pushed":
            v.append(f"status {step['status']!r}, wanted committed-not-pushed")
        if git(s.origin, "rev-parse", "main") != origin_before:
            v.append("origin/main moved from a side branch")
        if git(s.root, "rev-parse", "HEAD") == theirs or "agents/metis/transfers/G1.md" not in \
                git(s.root, "show", "--name-only", "--format=", "HEAD"):
            v.append("the pathspec commit was not made on the branch")
        named = "a detached HEAD" if detached else "somebody-elses-branch"
        if named not in step["detail"]:
            v.append(f"the step does not name where it committed ({named!r}): {step['detail'][:120]}")
        return v
    finally:
        s.close()


def scenario_unreadable_log_does_not_push(tool, close=False, **_):
    """argus-a208's M1 (evt 2077): `git log origin/main..HEAD` fails, so the wall cannot list what a push
    would publish. The tree has no refs/remotes/origin/main (a clone that never saw it, or the ref gone) and
    its fetch URL is broken so the fetch cannot restore it, while the push URL still works. A neighbour's
    unpushed commit is on main. Without the guard the unpushed list reads empty, the wall sees nothing, and
    `git push origin HEAD:main` publishes the neighbour's commit with exit 0. The step must commit its own
    paths, push NOTHING, and say it could not tell what a push would publish.

    `close=True` calls commit_and_push with the retirement close's own arguments: one function, two
    callers, each with its own premise (a birth has no unpushed commit of its own; a close commits its
    letter and meets the same wall)."""
    s = Studio()
    try:
        s.put("neighbours-unfinished.txt", "not ready for main\n")
        git(s.root, "add", "neighbours-unfinished.txt")
        git(s.root, "commit", "-qm", "a neighbour's unfinished commit, not pushed")
        theirs = git(s.root, "rev-parse", "HEAD")
        git(s.root, "update-ref", "-d", "refs/remotes/origin/main")
        git(s.root, "remote", "set-url", "origin", str(s.base / "no-such-origin.git"))
        git(s.root, "remote", "set-url", "--push", "origin", str(s.origin))
        origin_before = git(s.origin, "rev-parse", "main")
        # The fixture must really reach the guard: if the log is readable here the scenario tests nothing.
        if subprocess.run(["git", "log", "origin/main..HEAD"], cwd=str(s.root), capture_output=True).returncode == 0:
            return ["fixture: git log origin/main..HEAD is readable, so the unreadable-log path is not under test"]
        v = []
        if close:
            s.put("agents/metis/transfers/G1.md", "a letter\n")
            step = _lineage_module(tool).commit_and_push(s.root, ["agents/metis/transfers/G1.md"],
                                                         "metis G1 retired: one-call close")
            if step["status"] != "committed-not-pushed":
                v.append(f"status {step['status']!r}, wanted committed-not-pushed")
            if "agents/metis/transfers/G1.md" not in git(s.root, "show", "--name-only", "--format=", "HEAD"):
                v.append("the close's own pathspec commit was not made")
            notes = step["detail"]
        else:
            rc, out, err = s.born(tool)
            if rc != 0:
                v.append(f"exit {rc}: {err[-200:]}")
            if '"gen": "G1"' not in (s.root / LINEAGE_REL).read_text(encoding="utf-8"):
                v.append("the lineage line is not on disk")
            notes = " ".join(out.get("notes", []))
            if "committed-not-pushed" not in notes:
                v.append(f"the birth did not say it did not push; notes={out.get('notes')}")
        if git(s.origin, "rev-parse", "main") != origin_before:
            v.append("origin/main moved though git log could not say what a push would publish")
        if subprocess.run(["git", "merge-base", "--is-ancestor", theirs, "main"], cwd=str(s.origin),
                          capture_output=True).returncode == 0:
            v.append("the neighbour's unpushed commit was published")
        if "could not say what a push would publish" not in notes:
            v.append(f"the step did not say why it did not push; said: {notes[:160]}")
        return v
    finally:
        s.close()


class BirthPushes(unittest.TestCase):
    def test_a_log_git_cannot_read_means_no_push_and_the_birth_says_so(self):
        """M1: the guard before the push, for the birth. Its control is Controls' dropping-the-guard test."""
        self.assertEqual([], scenario_unreadable_log_does_not_push(TOOL))

    def test_the_close_meets_the_same_guard_for_a_log_git_cannot_read(self):
        """The guard sits in commit_and_push, which the retirement close shares: the close's own premise."""
        self.assertEqual([], scenario_unreadable_log_does_not_push(TOOL, close=True))

    def test_a_neighbours_unpushed_commit_is_never_published_by_a_birth(self):
        self.assertEqual([], scenario_ahead_of_origin(TOOL))

    def test_when_the_fetch_fails_and_the_push_works_the_neighbour_still_stays_off_origin(self):
        """G1 (argus-a208's third gate): the ahead check reads the last-known origin/main."""
        self.assertEqual([], scenario_ahead_of_origin(TOOL, fetch_fails=True))

    def test_an_origin_that_moved_is_integrated_first_then_the_birth_is_pushed(self):
        self.assertEqual([], scenario_origin_moved_integrates(TOOL))

    def test_an_origin_that_moved_over_a_dirty_file_commits_nothing_and_never_diverges_main(self):
        self.assertEqual([], scenario_origin_moved_over_a_dirty_file(TOOL))

    def test_a_genesis_placeholder_birth_commits_nothing(self):
        self.assertEqual([], scenario_genesis_birth_commits_nothing(TOOL))

    def test_a_birth_on_main_reaches_origin_in_exactly_its_own_three_paths(self):
        self.assertEqual([], scenario_reaches_origin(TOOL))

    def test_it_takes_only_its_own_paths_and_leaves_a_neighbours_work_alone(self):
        self.assertEqual([], scenario_only_its_own_paths(TOOL))

    def test_a_side_branch_birth_commits_nothing_and_says_so(self):
        self.assertEqual([], scenario_side_branch(TOOL))

    def test_a_detached_head_birth_commits_nothing(self):
        self.assertEqual([], scenario_side_branch(TOOL, detached=True))

    def test_the_entry_body_survives_the_birth(self):
        s = Studio()
        try:
            s.born(TOOL)
            text = (s.root / ENTRY_REL).read_text(encoding="utf-8")
            self.assertIn("The body must survive a birth untouched.", text)
            self.assertIn("generation: G1", text)
        finally:
            s.close()

    def test_an_unreachable_origin_costs_nothing_and_is_said_out_loud(self):
        s = Studio()
        try:
            git(s.root, "remote", "set-url", "origin", str(s.base / "does-not-exist.git"))
            rc, out, err = s.born(TOOL)
            self.assertEqual(rc, 0, err)
            self.assertEqual(out.get("generation"), "G1")
            self.assertTrue(any("committed-not-pushed" in n for n in out["notes"]), out["notes"])
            self.assertIn('"gen": "G1"', (s.root / LINEAGE_REL).read_text(encoding="utf-8"))
            self.assertTrue(git(s.root, "log", "-1", "--format=%s").startswith(f"{AGENT} G1 born"))
        finally:
            s.close()

    def test_no_commit_leaves_the_files_uncommitted_as_before(self):
        s = Studio()
        try:
            head = git(s.root, "rev-parse", "HEAD")
            rc, out, err = s.born(TOOL, "--no-commit")
            self.assertEqual(rc, 0, err)
            self.assertEqual(git(s.root, "rev-parse", "HEAD"), head)
            self.assertIn(LINEAGE_REL, git(s.root, "status", "--porcelain"))
        finally:
            s.close()

    def test_the_stream_parser_reads_the_real_emitters_captured_output(self):
        spec = importlib.util.spec_from_file_location("lineage_under_test", TOOL)
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(TOOLS))
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.path.pop(0)
        self.assertEqual(mod._stream_from_emit(REAL_EMIT_OUTPUT),
                         "vault/events/streams/ccf55e8a79d5023d.jsonl")
        self.assertIsNone(mod._stream_from_emit("warning: something\nnot json\n"))
        self.assertIsNone(mod._stream_from_emit('{"id": "../../etc/passwd"}'))
        self.assertIsNone(mod._stream_from_emit(""))


class TheStepRetirementShares(unittest.TestCase):
    """`retire` calls the same commit_and_push with its own arguments (tool-log carry on, the long
    timeout, its own paths). Called directly with exactly that shape, so the integrate-first order is
    shown for the close and not only for the birth."""

    def _step(self, s, paths):
        spec = importlib.util.spec_from_file_location("lineage_for_retire_shape", TOOL)
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(TOOLS))
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.path.pop(0)
        return mod.commit_and_push(s.root, paths, "metis G1 retired: one-call close")   # retire's defaults

    def test_a_close_with_origin_ahead_over_a_dirty_file_commits_nothing(self):
        s = Studio()
        try:
            s.put("neighbour.txt", "local dirty edit\n", append=True)
            s.move_origin("neighbour.txt", "the origin's version\n")
            s.put("agents/metis/transfers/G1.md", "a letter\n")
            before = git(s.root, "rev-parse", "HEAD")
            step = self._step(s, ["agents/metis/transfers/G1.md"])
            self.assertEqual("not-committed", step["status"], step)
            self.assertIn("neighbour.txt", step["detail"])
            self.assertEqual(before, git(s.root, "rev-parse", "HEAD"))
            self.assertTrue(s.head_is_ancestor_of_origin())
            self.assertTrue((s.root / "agents/metis/transfers/G1.md").exists(), "the letter must still be on disk")
        finally:
            s.close()

    def test_a_close_from_a_side_branch_commits_but_never_pushes_head_main(self):
        self.assertEqual([], scenario_off_main_commits_but_never_pushes(TOOL))

    def test_a_close_from_a_detached_head_commits_but_never_pushes_head_main(self):
        self.assertEqual([], scenario_off_main_commits_but_never_pushes(TOOL, detached=True))

    def test_a_close_ahead_of_origin_commits_its_own_files_and_warns_instead_of_pushing(self):
        """argus-a208's ruling (evt 2052) replaces T104's push-and-name: naming after publishing is a
        warning without the confirm. The T12TwoClone case (tropo-commit without --push, then the close)
        now pushes its own earlier commit first; that suite's subject is tool-log travel."""
        self.assertEqual([], scenario_close_ahead_warns_and_does_not_push(TOOL))

    def test_a_close_with_origin_ahead_and_nothing_in_the_way_integrates_then_pushes(self):
        s = Studio()
        try:
            s.move_origin("other.txt", "moved\n")
            s.put("agents/metis/transfers/G1.md", "a letter\n")
            step = self._step(s, ["agents/metis/transfers/G1.md"])
            self.assertEqual("pushed", step["status"], step)
            self.assertEqual(git(s.root, "rev-parse", "HEAD"), git(s.origin, "rev-parse", "main"))
            self.assertIn("agents/metis/transfers/G1.md",
                          git(s.origin, "show", "--name-only", "--format=", "main"))
        finally:
            s.close()


class Controls(unittest.TestCase):
    """Each mutant removes ONE decision the tool makes and must turn its scenario red."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="birthpush-mutants-"))
        cls.lib = cls.tmp / "lib"
        shutil.copytree(TOOLS / "lib", cls.lib, ignore=shutil.ignore_patterns("__pycache__"))
        with (cls.lib / "tool_log.py").open("a", encoding="utf-8") as f:   # offer a marker file
            f.write("\n\ndef carry_paths(repo_root, studio=None, env=None):\n"
                    "    return ['toollog-marker.jsonl'], []\n")
        cls.src = TOOL.read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def mutant(self, name, old, new):
        """The tool with `old` replaced by `new`, asserted to have applied exactly once."""
        self.assertEqual(self.src.count(old), 1, f"mutation {name!r} does not apply: the control is void")
        d = self.tmp / name
        d.mkdir()
        (d / "lib").symlink_to(self.lib, target_is_directory=True)
        path = d / "tropo-lineage.py"
        path.write_text(self.src.replace(old, new, 1), encoding="utf-8")
        return path

    def mutant_many(self, name, *pairs):
        """The tool with several decisions removed at once, each asserted to apply exactly once: for a
        harm two stops guard, removing one stop must not publish and removing both must."""
        src = self.src
        for old, new in pairs:
            self.assertEqual(src.count(old), 1, f"mutation {name!r} ({old[:40]!r}) does not apply: void")
            src = src.replace(old, new, 1)
        d = self.tmp / name
        d.mkdir()
        (d / "lib").symlink_to(self.lib, target_is_directory=True)
        path = d / "tropo-lineage.py"
        path.write_text(src, encoding="utf-8")
        return path

    def unmutated(self):
        d = self.tmp / "unmutated"
        d.mkdir(exist_ok=True)
        if not (d / "lib").exists():
            (d / "lib").symlink_to(self.lib, target_is_directory=True)
        path = d / "tropo-lineage.py"
        path.write_text(self.src, encoding="utf-8")
        return path

    def test_green_control_the_unmutated_copy_passes_every_scenario(self):
        tool = self.unmutated()
        for fn in (scenario_reaches_origin, scenario_only_its_own_paths, scenario_side_branch,
                   scenario_tool_log_not_carried, scenario_genesis_birth_commits_nothing,
                   scenario_origin_moved_integrates, scenario_origin_moved_over_a_dirty_file,
                   scenario_ahead_of_origin, scenario_off_main_commits_but_never_pushes,
                   scenario_close_ahead_warns_and_does_not_push, scenario_unreadable_log_does_not_push):
            self.assertEqual([], fn(tool), fn.__name__)
        self.assertEqual([], scenario_off_main_commits_but_never_pushes(tool, detached=True), "detached")
        self.assertEqual([], scenario_ahead_of_origin(tool, fetch_fails=True), "fetch fails")
        self.assertEqual([], scenario_unreadable_log_does_not_push(tool, close=True), "unreadable log, close")

    def test_no_commit_step_leaves_the_birth_off_origin(self):
        tool = self.mutant("nocommit", 'if (not getattr(args, "no_commit", False)',
                           'if (False and not getattr(args, "no_commit", False)')
        self.assertNamed(scenario_reaches_origin(tool), "is not on origin/main")

    def test_dropping_the_main_check_publishes_a_side_branch(self):
        tool = self.mutant("anybranch", "            and on_main(root)):", "            and True):")
        self.assertNamed(scenario_side_branch(tool), "a commit was made off main")

    def test_dropping_the_genesis_rule_commits_mid_install(self):
        tool = self.mutant("genesis", 'getattr(args, "no_commit", False) and args.by != "studio-genesis"',
                           'getattr(args, "no_commit", False)')
        self.assertNamed(scenario_genesis_birth_commits_nothing(tool), "a genesis birth made a commit")

    def test_committing_the_whole_events_folder_takes_a_neighbours_stream(self):
        # (anchor moved by f015357f9b6c, which added the crew brief to the path list after `*wrote,`)
        tool = self.mutant("eventsdir", "             *wrote,\n", '             "vault/events",\n')
        self.assertNamed(scenario_only_its_own_paths(tool), "took a neighbour's paths")

    def test_carrying_tool_logs_is_caught(self):
        tool = self.mutant("carry", "carry_tool_log=False, timeout=30, refuse_ahead=True)",
                           "carry_tool_log=True, timeout=30, refuse_ahead=True)")
        self.assertNamed(scenario_tool_log_not_carried(tool), "carried this machine's tool-call logs")

    # argus-a207's gate: commit-first order, restored, is the divergence he measured at his own boot.
    COMMIT_FIRST = ('        if main_tree:\n            fetched = git("fetch", "origin", "--quiet").returncode == 0',
                    '        if False:\n            fetched = git("fetch", "origin", "--quiet").returncode == 0')

    # Two stops guard a neighbour's unpushed commit: the ahead check before the commit (argus-a207's
    # second gate) and the wall before the push (G1, argus-a208's third gate). Each alone keeps the
    # neighbour off origin, so each control removes one and expects the OTHER stop's evidence, and
    # the pair removes both and expects publication.
    NO_AHEAD = ('                    if ahead not in ("", "0"):', "                    if False:")
    NO_WALL = ('        if others:\n            shown = "; ".join(',
               '        if False:\n            shown = "; ".join(')
    FETCH_GATED = ('            if git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main").returncode == 0:',
                   "            if fetched:")

    # argus-a208's M1 (evt 2077): the guard for a `git log origin/main..HEAD` that fails. No other stop
    # covers this path (the pre-commit ahead check is skipped when the ref is missing), so the one-line
    # mutant alone must publish.
    NO_UNREADABLE_GUARD = ("        if listed.returncode != 0:\n            return _report(",
                           "        if False:\n            return _report(")

    def test_dropping_the_unreadable_log_guard_publishes_what_it_could_not_list(self):
        tool = self.mutant("nounreadable", *self.NO_UNREADABLE_GUARD)
        for close in (False, True):          # one line shared by two callers: the mutant must red both
            with self.subTest(close=close):
                violations = scenario_unreadable_log_does_not_push(tool, close=close)
                self.assertNamed(violations, "the neighbour's unpushed commit was published")
                self.assertNamed(violations, "origin/main moved though git log could not say")

    def test_dropping_the_ahead_check_alone_commits_on_top_and_the_wall_keeps_it_off_origin(self):
        violations = scenario_ahead_of_origin(self.mutant("noahead", *self.NO_AHEAD))
        self.assertNamed(violations, "a commit was made on top of unpushed work")
        self.assertFalse(any("was published" in v for v in violations), violations)

    def test_dropping_the_ahead_check_and_the_wall_publishes_a_neighbours_unpushed_commit(self):
        tool = self.mutant_many("noahead-nowall", self.NO_AHEAD, self.NO_WALL)
        self.assertNamed(scenario_ahead_of_origin(tool), "was published")

    def test_restoring_the_fetch_gated_ahead_check_commits_on_top_when_the_fetch_fails(self):
        """G1 cure part 2's control: the check gated on a successful fetch again (the shape A208 found)."""
        violations = scenario_ahead_of_origin(self.mutant("fetchgated", *self.FETCH_GATED), fetch_fails=True)
        self.assertNamed(violations, "a commit was made on top of unpushed work")
        self.assertFalse(any("was published" in v for v in violations), violations)

    def test_restoring_the_fetch_gate_and_dropping_the_wall_is_the_probe_printing_true(self):
        """G1 parts 1 and 2 both removed: the tip A208 returned, where his probe printed True."""
        tool = self.mutant_many("fetchgated-nowall", self.FETCH_GATED, self.NO_WALL)
        self.assertNamed(scenario_ahead_of_origin(tool, fetch_fails=True), "was published")

    def test_restoring_push_and_name_publishes_from_a_close_a_commit_it_did_not_make(self):
        """argus-a208's ruling (evt 2052) part 4's control: the wall removed, the close pushes again."""
        tool = self.mutant("closepush", *self.NO_WALL)
        self.assertNamed(scenario_close_ahead_warns_and_does_not_push(tool),
                         "the close published a commit it did not make")

    # f015d5f007db, ruled with the lean: off main the pathspec commit lands and NOTHING is pushed.
    OFF_MAIN_PUSH = ("        if not main_tree:\n            named = git(", "        if False:\n            named = git(")

    def test_restoring_the_unconditional_push_alone_meets_the_wall_and_names_no_branch(self):
        """Since G1 the wall is a second stop here too: the side branch's own commit is in origin/main..HEAD."""
        violations = scenario_off_main_commits_but_never_pushes(self.mutant("offmainpush", *self.OFF_MAIN_PUSH))
        self.assertNamed(violations, "the step does not name where it committed")
        self.assertFalse(any("origin/main moved" in v for v in violations), violations)

    def test_restoring_the_unconditional_push_without_the_wall_publishes_a_side_branch_from_a_close(self):
        tool = self.mutant_many("offmainpush-nowall", self.OFF_MAIN_PUSH, self.NO_WALL)
        self.assertNamed(scenario_off_main_commits_but_never_pushes(tool), "origin/main moved from a side branch")

    def test_restoring_commit_first_order_commits_over_a_move_it_cannot_integrate(self):
        tool = self.mutant("commitfirst", *self.COMMIT_FIRST)
        self.assertNamed(scenario_origin_moved_over_a_dirty_file(tool),
                         "a commit was made while origin was ahead")
        self.assertNamed(scenario_origin_moved_over_a_dirty_file(tool),
                         "local main was left unable to fast-forward to origin")

    def test_restoring_commit_first_order_also_fails_to_reach_origin_when_nothing_is_in_the_way(self):
        tool = self.mutant("commitfirst2", *self.COMMIT_FIRST)
        self.assertNamed(scenario_origin_moved_integrates(tool), "did not reach origin after origin moved")

    def test_a_new_status_the_birth_does_not_read_is_silent(self):
        """Declared but not wired: `not-committed` exists in the commit step, and the birth must turn
        it into a note. Drop it from the shared set and the birth says nothing."""
        tool = self.mutant("unwired",
                           'COMMIT_TROUBLE = ("failed", "committed-not-pushed", "not-committed")',
                           'COMMIT_TROUBLE = ("failed", "committed-not-pushed")')
        self.assertNamed(scenario_origin_moved_over_a_dirty_file(tool), "did not say it committed nothing")

    def assertNamed(self, violations, phrase):
        """The mutant must fail for the reason it was built to cause, not for any reason."""
        self.assertTrue(any(phrase in v for v in violations),
                        f"expected a violation naming {phrase!r}; got {violations}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
