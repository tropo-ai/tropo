#!/usr/bin/env python3
"""AC15 of f01592f200c8: the saving measured, not claimed.

usage: python3 -B vault/tools/tests/measure_boot_view_bytes_f01592f200c8.py [--before <commit>] [--after <commit>]
           [--agents argus,metis,talos,vela,orpheus] [--json]

With no flags the two commits come from the commit under test, resolved in the tree the script runs in: --after is HEAD and
--before is HEAD^1 (A213/A210, Mike's word 2026-10-07: tropo-verify runs the criterion in a worktree at the landing merge, so
HEAD^1 is the pre-landing main). Explicit flags override.

For each agent, at each commit (checked out in a throwaway worktree, its index rebuilt there), it
counts the bytes a booting agent reads:

  declared  every tropo-boot-read the boot-read report would count for the agent (the fast path's
            markers plus the agent's own), resolved to files; plus the predecessor's letter, read
            by every pre-slice boot though never declared (the view carries it after);
  output    what the boot commands print into the session: the soul step (plain before, --terse
            after) and orient's boot output (the bounded packet before, the --view receipt after);
  retained  what a harness loads on its own: Claude Code the root CLAUDE.md and the activation
            pointer; Codex the root AGENTS.md and the files its read order names. Counted per
            harness and never left out of a total.

There is no pass threshold. A file the measure cannot read is NAMED, never counted as zero.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CREW = ("argus", "metis", "talos", "vela", "orpheus")


#: The commit under test is HEAD of the tree the script runs in; the one before it is its first parent.
DEFAULT_BEFORE, DEFAULT_AFTER = "HEAD^1", "HEAD"


def git(*args, cwd=ROOT):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)


def resolve(rev: str, cwd=ROOT) -> str:
    """The commit `rev` names in `cwd`'s repository, as a full sha; a name that resolves to no commit stops the run."""
    done = git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", cwd=cwd)
    if done.returncode != 0 or not done.stdout.strip():
        raise SystemExit(f"cannot resolve {rev!r} to a commit in {cwd}: {done.stderr.strip() or 'no such revision'}")
    return done.stdout.strip()


def commits(argv, cwd=ROOT) -> tuple:
    """(before, after) as full shas for these arguments: the flags if given, else HEAD^1 and HEAD in `cwd`."""
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--before", default=DEFAULT_BEFORE)
    ap.add_argument("--after", default=DEFAULT_AFTER)
    known, _rest = ap.parse_known_args(argv)
    return resolve(known.before, cwd), resolve(known.after, cwd)


def live_generation(tree: Path, slug: str) -> str:
    rows = [json.loads(l) for l in (tree / f"agents/{slug}/lineage.jsonl").read_text().splitlines() if l.strip()]
    return [r for r in rows if r.get("t") == "born"][-1]["gen"]


def declared_paths(tree: Path, slug: str) -> list:
    sys.path.insert(0, str(tree / "vault/tools"))
    try:
        import importlib
        for mod in [m for m in list(sys.modules) if m == "lib" or m.startswith("lib.")]:
            del sys.modules[mod]
        boot_reads = importlib.import_module("lib.boot_reads")
        _binding, items = boot_reads.manifest_for(tree, agent=slug)
        return [i["path"] for i in items]
    finally:
        sys.path.pop(0)


def size(tree: Path, rel: str, missing: list) -> int:
    path = tree / rel
    try:
        return len(path.read_bytes())
    except OSError:
        missing.append(rel)
        return 0


def run_bytes(tree: Path, argv: list, missing: list, label: str) -> int:
    done = subprocess.run([sys.executable, *argv], cwd=str(tree), capture_output=True, text=True, timeout=600)
    if done.returncode not in (0,) and not done.stdout:
        missing.append(f"{label}: exit {done.returncode} {done.stderr.strip()[-160:]}")
    return len((done.stdout or "").encode("utf-8"))


def agents_md_reads(tree: Path) -> list:
    """Count the numbered read order and the explicit non-Claude retained route."""
    text = (tree / "AGENTS.md").read_text(encoding="utf-8") if (tree / "AGENTS.md").is_file() else ""
    paths = set(re.findall(r"\*\*`([^`]+\.md)`\*\*", text))
    paths.update(re.findall(
        r"If your harness is not Claude Code,\s+read\s+`([^`]+\.md)`\s+in this folder before operating",
        text, re.IGNORECASE))
    return sorted(paths)


def measure(tree: Path, slug: str, after: bool) -> dict:
    missing: list = []
    gen = live_generation(tree, slug)
    reads = declared_paths(tree, slug)
    view_rel = f"agents/{slug}/.tropo-capsule/boot-view.md"
    out = dict(agent=slug, generation=gen, missing=missing)
    output = 0
    if after:
        output += run_bytes(tree, ["vault/tools/tropo-orient.py", "--boot", "--as", slug, "--generation", gen, "--view"],
                            missing, "orient --view")
        output += run_bytes(tree, ["vault/tools/tropo-boot-identity.py", "soul", "--agent", slug, "--terse", "--no-journal"],
                            missing, "soul --terse")
    else:
        output += run_bytes(tree, ["vault/tools/tropo-orient.py", "--boot", "--as", slug, "--generation", gen,
                                   "--packet", "--bounded"], missing, "orient --packet --bounded")
        output += run_bytes(tree, ["vault/tools/tropo-boot-identity.py", "soul", "--agent", slug, "--no-journal"],
                            missing, "soul")
        prior = [json.loads(l) for l in (tree / f"agents/{slug}/lineage.jsonl").read_text().splitlines() if l.strip()]
        letters = [r.get("letter") for r in prior if r.get("t") == "retired" and r.get("letter")]
        if letters:
            reads = reads + [letters[-1]]
    out["declared"] = sum(size(tree, rel, missing) for rel in reads)
    out["declared_files"] = reads
    out["view"] = size(tree, view_rel, []) if after else 0
    out["output"] = output
    activation = f"agents/{slug}/{slug}-activation.md"
    out["retained"] = {
        "claude": size(tree, "CLAUDE.md", missing) + size(tree, activation, missing),
        "codex": size(tree, "AGENTS.md", missing) + sum(size(tree, r, missing) for r in agents_md_reads(tree)),
    }
    return out


def at_commit(commit: str, agents: list, after: bool) -> list:
    tmp = Path(tempfile.mkdtemp(prefix="measure-boot-view-")).resolve()   # /var is /private/var on macOS
    tree = tmp / "tree"
    try:
        add = git("worktree", "add", "-q", "--detach", str(tree), commit)
        if add.returncode != 0:
            raise SystemExit(f"cannot check out {commit}: {add.stderr.strip()}")
        subprocess.run([sys.executable, "vault/tools/tropo-rebuild-index.py", "--apply"], cwd=str(tree),
                       capture_output=True, text=True, timeout=900)
        return [measure(tree, slug, after) for slug in agents]
    finally:
        git("worktree", "remove", "--force", str(tree))
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--before", default=DEFAULT_BEFORE, help=f"the commit before landing (default {DEFAULT_BEFORE})")
    ap.add_argument("--after", default=DEFAULT_AFTER, help=f"the landing commit (default {DEFAULT_AFTER})")
    ap.add_argument("--agents", default=",".join(CREW))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    agents = [a for a in args.agents.split(",") if a]
    before_commit, after_commit = resolve(args.before), resolve(args.after)
    before, after = at_commit(before_commit, agents, False), at_commit(after_commit, agents, True)
    if args.json:
        print(json.dumps(dict(before=before, after=after, before_commit=before_commit, after_commit=after_commit), indent=1))
        return 0
    print(f"before {before_commit}, after {after_commit}; bytes; harness = Claude Code (CLAUDE.md + pointer) | Codex (AGENTS.md + its read order)")
    print("| Agent | Declared reads before -> after | Boot-command output before -> after | Total, Claude Code | Total, Codex |")
    print("|---|---|---|---|---|")
    for b, a in zip(before, after):
        tb = b["declared"] + b["output"]
        ta = a["declared"] + a["output"]
        print(f"| {b['agent']} | {b['declared']:,} -> {a['declared']:,} | {b['output']:,} -> {a['output']:,} | "
              f"{tb + b['retained']['claude']:,} -> {ta + a['retained']['claude']:,} | "
              f"{tb + b['retained']['codex']:,} -> {ta + a['retained']['codex']:,} |")
    for row in before + after:
        if row["missing"]:
            print(f"NOT COUNTED for {row['agent']} {row['generation']}: {row['missing']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
