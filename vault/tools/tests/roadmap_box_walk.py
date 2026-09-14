#!/usr/bin/env python3
"""AC7: a fresh customer box exposes the whole roadmap gesture, unaided.

  python3 vault/tools/tests/roadmap_box_walk.py --source-commit HEAD

R1 development contract `f015bc9a82a5`, AC7. The behaviour under test is
stated as: "A fresh customer box exposes the complete roadmap gesture and
rendered board without Argo work or required machine-local state."

This is a COMPOSED path. This harness does the half a machine can do -- build
a real candidate from tracked sources at an exact commit, genesis its identity,
register a human principal, rebuild its own index, and run the shipped commands
inside it. It records the artifact path and the ACTUAL output. It does not,
and cannot, satisfy the other half: a NON-AUTHOR runs the shipped commands and
judges whether a stranger could have done it. The harness prints that handoff
rather than pretending the walk is finished.

Why a real box and not a fixture: the thing being tested is what SHIPS. A
fixture assembled by the author tests the author's belief about the ship set.
This build is `git archive` at a commit -- tracked sources only, no derived
state, no local dirt -- which is the only way to find out that something you
wrote never travels.

Nothing here touches the live Studio. Every write lands in a temporary tree.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]

#: Argo's own roadmap. If this reaches a customer box, the box is shipping
#: another company's plans.
ARGO_ROADMAP_UID = "f0150d09d5a7"

#: The surface a stranger needs. Absence of any one of these means the gesture
#: does not exist in the box, however green the author's own tests were.
REQUIRED_IN_BOX = (
    "vault/tools/tropo-roadmap.py",
    "vault/tools/tropo-render-roadmap.py",
    "vault/tools/lib/roadmap.py",
    "vault/capsules/tropo-roadmap.capsule.md",
    "vault/capsules/templates/roadmap.template.md",
)


class WalkFailure(Exception):
    pass


def _clean_env(box: Path) -> dict:
    """A stranger's environment: no TROPO_* state, no author's machine."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("TROPO_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    return env


def run_in_box(box: Path, *argv, check=True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [sys.executable, *[str(a) for a in argv]],
        cwd=str(box), env=_clean_env(box), text=True,
        capture_output=True, timeout=1800,
    )
    if check and proc.returncode != 0:
        raise WalkFailure(
            f"command failed in the box: {' '.join(str(a) for a in argv)}\n"
            f"--- stdout ---\n{proc.stdout[-2000:]}\n"
            f"--- stderr ---\n{proc.stderr[-2000:]}"
        )
    return proc


def build_candidate(commit: str, out: Path, log) -> Path:
    log(f"building a real candidate box from {commit} (tracked sources only)")
    proc = subprocess.run(
        [sys.executable, str(TOOLS / "tropo-build-candidate-box.py"),
         "--out", str(out), "--commit", commit],
        cwd=str(ROOT), text=True, capture_output=True, timeout=3600,
    )
    if proc.returncode != 0:
        raise WalkFailure(
            f"candidate build failed:\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
    candidates = [p for p in out.iterdir() if p.is_dir() and (p / "vault").is_dir()]
    if not candidates:
        raise WalkFailure(f"no Studio-shaped directory produced under {out}")
    box = sorted(candidates)[0]
    log(f"box: {box}")
    return box


def assert_ships(box: Path, log) -> list[str]:
    """What actually travelled. The check the author most wants to skip."""
    findings = []
    for relative in REQUIRED_IN_BOX:
        present = (box / relative).is_file()
        log(f"  {'ok ' if present else 'MISSING'}  {relative}")
        if not present:
            findings.append(f"{relative} did not ship")
    return findings


def assert_no_argo(box: Path, log) -> list[str]:
    """No Argo work, no maintainer machine paths.

    Strengthened 2026-09-11 by talos-t68 at Mike's explicit word, after both halves
    of this function were found blind while it reported ok. It is AC7's gate, so the
    only direction it may ever move is stricter.

    What was wrong, measured not guessed:

    1. It globbed `vault/files/*<ARGO_ROADMAP_UID>*` and never looked at `boards/`.
       This harness builds by `git archive`, `boards/roadmap.html` is tracked, so
       Argo's fully rendered board rode into every box carrying 82 crew-name
       mentions and the very UID this check hunts for -- sitting in a file the check
       did not open. It passed every time.
    2. The maintainer-path test matched the literal `/Users/`, i.e. one maintainer's
       Mac. On a cloud VM the path is `/home/<user>/...`, so the test could not fail
       there at all, and it had been inert for at least two generations of Talos who
       worked on cloud VMs. It also read only tool SOURCES, never the rendered board
       -- the one artifact where a build-time render actually leaks a path.
    """
    findings = []
    files = box / "vault" / "files"
    argo = list(files.glob(f"*{ARGO_ROADMAP_UID}*")) if files.is_dir() else []
    if argo:
        findings.append(f"Argo's roadmap shipped in the box: {[p.name for p in argo]}")
    log(f"  {'MISSING' if argo else 'ok '}  Argo roadmap {ARGO_ROADMAP_UID} absent")

    #: Argo identity in ANY rendered surface, not just the roadmap record. The board
    #: is the file that carries Argo's plans in human-readable form, so it is the
    #: file most worth checking and was the one never checked.
    argo_surfaces = []
    boards = box / "boards"
    if boards.is_dir():
        for path in sorted(boards.rglob("*.html")):
            text = path.read_text(encoding="utf-8", errors="replace")
            hits = []
            #: `\bargo\b`, not `"argo" in text`. The substring form matched the word
            #: JARGON (j-argo-n) on this check's first run against a real box, and a
            #: gate that cries wolf on ordinary prose gets switched off. Word-bounded
            #: still catches what matters: "Argo", "Argo's", "argo-os", "the Studio"
            #: — the hyphen and apostrophe are both non-word characters.
            if re.search(r"\bargo\b", text, re.I):
                hits.append("the word 'argo'")
            if ARGO_ROADMAP_UID in text:
                hits.append(f"Argo's roadmap uid {ARGO_ROADMAP_UID}")
            if hits:
                argo_surfaces.append(f"{path.relative_to(box)}: {', '.join(hits)}")
    if argo_surfaces:
        findings.append(f"Argo identity in a rendered board: {argo_surfaces}")
    log(f"  {'MISSING' if argo_surfaces else 'ok '}  no Argo identity in any rendered board")

    #: Any maintainer absolute path, on any platform, in shipped tools AND in
    #: rendered output. `/Users/` alone is one operating system's answer.
    machine_roots = ("/Users/", "/home/", "/root/", "C:\\Users\\")
    scanned = [box / rel for rel in REQUIRED_IN_BOX]
    if boards.is_dir():
        scanned.extend(sorted(boards.rglob("*.html")))
    leaked = []
    for path in scanned:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for marker in machine_roots:
            if marker in text:
                leaked.append(f"{path.relative_to(box)}: {marker}")
                break
    if leaked:
        findings.append(f"maintainer machine paths in shipped files: {leaked}")
    log(f"  {'MISSING' if leaked else 'ok '}  no maintainer machine paths "
        f"(any platform) in the roadmap surface or rendered boards")
    return findings


def genesis(box: Path, log) -> str:
    """Identity, then a founder. The prerequisites a stranger's box needs."""
    log("minting studio identity (--kind studio, idempotent genesis)")
    run_in_box(box, box / "vault" / "tools" / "tropo-mint-id.py", "--kind", "studio")

    log("deriving the box's own index (a tracked-source tree has none)")
    run_in_box(box, box / "vault" / "tools" / "tropo-rebuild-index.py", "--apply")

    log("registering a human principal")
    sys.path.insert(0, str(box / "vault" / "tools"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_box_minter", box / "vault" / "tools" / "tropo-mint-id.py")
    minter = importlib.util.module_from_spec(spec)
    sys.modules["_box_minter"] = minter
    spec.loader.exec_module(minter)
    uid = minter.mint_founder_principal(
        studio_root=box, name="Stranger Founder")
    if isinstance(uid, (tuple, list)):
        uid = uid[0]
    log(f"  founder principal: {uid}")
    return str(uid)


def rebuild(box: Path, log) -> None:
    log("rebuilding the box's own index from its own sources")
    run_in_box(box, box / "vault" / "tools" / "tropo-rebuild-index.py", "--apply")


def walk_the_gesture(box: Path, founder: str, log) -> list[dict]:
    """The shipped commands, exactly as a stranger would type them."""
    steps = [
        ("place the first thing",
         ["vault/tools/tropo-roadmap.py", "add",
          "Try the roadmap out", "--release", "1.0", "--as", founder]),
        ("look at it",
         ["vault/tools/tropo-roadmap.py", "show"]),
        ("render the board",
         ["vault/tools/tropo-roadmap.py", "board"]),
    ]
    transcript = []
    for label, argv in steps:
        #: shlex.join, not " ".join. The argv EXECUTES correctly either way —
        #: run_in_box takes it as a list — but this string is the transcript a
        #: non-author copies, and " ".join renders the multiword title as bare
        #: words: `add Try the roadmap out --release 1.0` places a row titled
        #: "Try" with three stray positionals. The walker is then running a
        #: DIFFERENT command from the one the harness ran and recorded as
        #: evidence. Caught by argus-a178's R1 acceptance walk, whose
        #: commission had to supply corrected argv by hand to proceed.
        shown = "python3 " + shlex.join(argv)
        log(f"  $ {shown}")
        proc = run_in_box(box, *argv, check=False)
        transcript.append({
            "step": label,
            "command": shown,
            "exit_code": proc.returncode,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        })
        for line in (proc.stdout or "").strip().splitlines()[:6]:
            log(f"      {line}")
        if proc.returncode != 0:
            log(f"      exit={proc.returncode}")
            for line in (proc.stderr or "").strip().splitlines()[:6]:
                log(f"      ! {line}")
    return transcript


def assert_outcome(box: Path, transcript: list[dict], log) -> list[str]:
    findings = []
    for step in transcript:
        if step["exit_code"] != 0:
            findings.append(f"{step['step']}: exit {step['exit_code']}")

    board = box / "boards" / "roadmap.html"
    if not board.is_file():
        findings.append("the board was never rendered")
        log("  MISSING  boards/roadmap.html")
        return findings

    page = board.read_text(encoding="utf-8", errors="replace")
    log(f"  ok   boards/roadmap.html ({len(page)} bytes)")
    for needle, why in (("Try the roadmap out", "the placed work is on the board"),
                        ("1.0.0", "the release it was placed on")):
        if needle not in page:
            findings.append(f"the board does not show {why} ({needle!r})")
        log(f"  {'ok ' if needle in page else 'MISSING'}  {why}")

    if ARGO_ROADMAP_UID in page:
        findings.append("the rendered board contains Argo's roadmap")
    return findings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="AC7: run the shipped roadmap gesture inside a real box.")
    parser.add_argument("--source-commit", default="HEAD")
    parser.add_argument("--out", default=None,
                        help="where to build (default: a temp dir, removed after)")
    parser.add_argument("--keep", action="store_true",
                        help="keep the box for a non-author to walk by hand")
    args = parser.parse_args(argv)

    lines: list[str] = []

    def log(message: str) -> None:
        print(message, flush=True)
        lines.append(message)

    workspace = Path(args.out).resolve() if args.out else Path(
        tempfile.mkdtemp(prefix="roadmap-box-walk-"))
    keep = args.keep or bool(args.out)
    findings: list[str] = []
    transcript: list[dict] = []
    box = None

    try:
        box = build_candidate(args.source_commit, workspace / "candidate", log)

        log("\n[1/4] does the roadmap surface actually ship?")
        findings += assert_ships(box, log)

        log("\n[2/4] is the box free of Argo work and machine paths?")
        findings += assert_no_argo(box, log)

        if findings:
            # No point walking a box that does not contain the gesture; say so
            # plainly rather than producing a confusing downstream failure.
            log("\nrefusing to walk: the box does not carry the gesture")
        else:
            log("\n[3/4] first-use prerequisites, as a stranger's box needs them")
            # Order matters and the box taught it: a tracked-source tree has no
            # index (they are gitignored), and the founder mint runs a real
            # index transaction. Genesis, THEN derive the index, THEN register
            # the founder. The first attempt here did founder-before-rebuild and
            # the box refused -- naming the exact cure, which is task
            # f015cc421896's first-mint guidance working on its own author.
            founder = genesis(box, log)

            log("\n[4/4] the shipped gesture")
            transcript = walk_the_gesture(box, founder, log)
            findings += assert_outcome(box, transcript, log)

    except WalkFailure as exc:
        findings.append(str(exc))
        log(f"\nFAILED: {exc}")
    except Exception as exc:  # noqa: BLE001 - report, never a bare traceback
        findings.append(f"{type(exc).__name__}: {exc}")
        log(f"\nFAILED: {type(exc).__name__}: {exc}")

    evidence = {
        "acceptance_criterion": "AC7",
        "contract": "f015bc9a82a5",
        "source_commit": subprocess.run(
            ["git", "rev-parse", args.source_commit], cwd=str(ROOT),
            text=True, capture_output=True).stdout.strip(),
        "box_path": str(box) if box else None,
        "kept": keep,
        "transcript": transcript,
        "findings": findings,
        "verdict": "PASS" if not findings else "FAIL",
        "composed_path_note": (
            "This harness proves the machine half only. AC7 is satisfied when a "
            "NON-AUTHOR runs the commands in `transcript` inside the box at "
            "`box_path` and records their own reading of the output."
        ),
    }
    record = (Path(args.out).resolve() if args.out else workspace) / "ac7-evidence.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(evidence, indent=2), encoding="utf-8")

    print("\n" + "=" * 68)
    print(f"AC7 machine half: {evidence['verdict']}")
    print(f"evidence: {record}")
    if findings:
        for finding in findings:
            print(f"  - {finding[:300]}")
    if keep and box:
        print(f"\nNON-AUTHOR HANDOFF — the half this harness cannot do:")
        print(f"  cd {box}")
        for step in transcript or []:
            print(f"  {step['command']}")
        print("  Then say whether a stranger could have done that unaided.")
    elif not keep:
        shutil.rmtree(workspace, ignore_errors=True)
        print("\n(temporary box removed; pass --keep to hand one to a non-author)")

    return 0 if not findings else 1


if __name__ == "__main__":
    sys.exit(main())
