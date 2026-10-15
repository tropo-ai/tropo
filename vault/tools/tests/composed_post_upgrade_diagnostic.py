#!/usr/bin/env python3
"""AC9 of dev-spec f0152d36c336 (post-upgrade self-diagnostic): an upgrade, end to end, on throwaway
boxes. Talos T110, builder D1 (phase 5).

UNRUN AT BUILD. Its author never ran it against candidate boxes: builder rules forbid a box build,
and Talos T110 runs it. `--rehearse` runs the same logic on two FIXTURE boxes assembled from this
tree's files (no candidate build, no git, the validator seeded as the acceptance suite seeds it):
that proves the plumbing (argument parsing, imports, every step, every assertion helper, the control
hook) and nothing about a real upgrade. A rehearsal is NOT a verdict, and its output says so.

usage: python3 -B vault/tools/tests/composed_post_upgrade_diagnostic.py [--control exercise-in-live]
           [--rehearse] [--keep]

The run, as AC9 states it:
  1. candidate boxes at HEAD^ and HEAD of the tree it runs in, each by
     tropo-build-candidate-box.py --out <mkdtemp>/<prev|head> --commit <sha> (the box is <out>/box);
  2. the HEAD^ box made an installed Studio: copied to <mkdtemp>/studio, tropo-rebuild-index.py
     --apply --vault-path <studio> WITH genesis, and the contract's fixture actor planted;
  3. upgraded with the walk's own commands (166c07db Steps 4, 6 and 7, the fresh-box shape), the
     HEAD box staged OUTSIDE the Studio at <mkdtemp>/staging/image;
  4. the installed diagnostic run with --as upgrade-probe-actor --receipt <mkdtemp>/diagnostic-receipt.json;
  5. asserted: PASS with six primitives run; the Studio's tropo-image-manifest.json is the HEAD box's
     (sha256); vault/updates/update-history.jsonl gained exactly one row, its earlier rows an
     untouched prefix (a row, not a version string: HEAD and HEAD^ may carry one version); the
     Studio's non-observational inventory identical across the diagnostic run; the release gate
     (build_guards.post_upgrade_diagnostic_on_initialized_copy) passes on the HEAD box.
Every step's command, exit and output digests, and every assertion, print as ONE JSON document on
stdout. Every interpreter runs with -B except the diagnostic, whose own bytecode pin is in scope.

Exit: 0 every assertion holds; 1 an assertion failed (what the control expects); 3 a step could not
run, so the assertions were not reached; 2 called wrongly or the control could not be placed.

--control exercise-in-live: before the apply, the HEAD box's diagnostic gets the controls driver's
own exercise-in-live mutation (exercise A run with the live Studio as cwd, one cwd forgotten); the
run prints CONTROL APPLIED on stderr, the installed diagnostic then writes a list in the Studio, and
the inventory assertion must fail.

Real run (Talos): python3 -B vault/tools/tropo-verify.py with --timeout 3600 on this command (two
candidate box builds; tropo-verify's default timeout is 1200).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True
TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
TREE = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))
from lib import build_guards  # noqa: E402
from lib import post_upgrade_diagnostic as pud  # noqa: E402

SCHEMA = "tropo.composed-post-upgrade-diagnostic/1"
ACTOR = build_guards.POST_UPGRADE_FIXTURE_ACTOR
SIX = [p["id"] for p in pud.REGISTRY]
CONTROLS = ("exercise-in-live",)
HISTORY_REL = Path("vault") / "updates" / "update-history.jsonl"
MANIFEST = "tropo-image-manifest.json"
EXIT_OK, EXIT_ASSERTION, EXIT_MISUSE, EXIT_COULD_NOT_RUN = 0, 1, 2, 3
NOT_A_VERDICT = "REHEARSAL: fixture boxes, not candidate builds. This is NOT a verdict on AC9."


class StepFailed(RuntimeError):
    """A step that must succeed did not: the assertions cannot be reached."""


class ControlRefused(RuntimeError):
    """The control's mutation could not be placed exactly once."""


def _sha(data) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8", errors="replace")
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path):
    return _sha(path.read_bytes()) if path.is_file() else None


def _env() -> dict:
    """No inherited GIT_*/TROPO_*/PYTHONPATH; the tool-call log goes to the run's own folder."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "TROPO_")) and k not in ("PYTHONPATH", "CLAUDE_ENV_FILE")}
    return env


class Run:
    """The steps of one run, each recorded with its command, exit and output digests."""

    def __init__(self, root: Path):
        self.root = root
        self.steps = []
        self.env = _env()
        self.env.update(TROPO_TELEMETRY_ROOT=str(root / "telemetry"), TROPO_ORIGIN="test")

    def step(self, name: str, argv, cwd: Path, timeout: int = 3600, ok=(0,)):
        started = time.monotonic()
        proc = subprocess.run([str(a) for a in argv], cwd=str(cwd), capture_output=True, text=True,
                              timeout=timeout, env=self.env)
        record = {"step": name, "argv": [str(a) for a in argv], "cwd": str(cwd), "exit": proc.returncode,
                  "stdout_sha256": _sha(proc.stdout), "stderr_sha256": _sha(proc.stderr),
                  "seconds": round(time.monotonic() - started, 3)}
        self.steps.append(record)
        if proc.returncode not in ok:
            record["stderr_tail"] = proc.stderr[-1500:]
            record["stdout_tail"] = proc.stdout[-1500:]
            raise StepFailed(f"{name} exited {proc.returncode}")
        return proc

    def note(self, name: str, **facts) -> None:
        self.steps.append({"step": name, **facts})


def _git(*args) -> str:
    done = subprocess.run(["git", "-C", str(TREE), *args], capture_output=True, text=True, env=_env())
    if done.returncode != 0:
        raise StepFailed(f"git {' '.join(args)} exited {done.returncode}: {done.stderr.strip()[:300]}")
    return done.stdout.strip()


def build_real_boxes(run: Run, root: Path) -> tuple:
    """Step 1: candidate boxes at HEAD^ and HEAD (two builds; the run's long part)."""
    commits = {"prev": _git("rev-parse", "HEAD^"), "head": _git("rev-parse", "HEAD")}
    for name in ("prev", "head"):
        run.step(f"build the {name} candidate box", [sys.executable, "-B",
                 TOOLS / "tropo-build-candidate-box.py", "--out", root / name, "--commit", commits[name]],
                 cwd=TREE, timeout=3600)
    return root / "prev" / "box", root / "head" / "box", commits


def build_fixture_boxes(run: Run, root: Path) -> tuple:
    """--rehearse: two boxes from this tree's files by the acceptance suite's own _assemble() and
    validator seed. Each gets a tropo-image-manifest.json (the applier reads its `files` and
    `version`), the head box one file the prev box lacks, and neither the five unwired migration
    playbooks .tropo carries (bootstrap refuses an unwired migration; a real box ships none)."""
    spec = importlib.util.spec_from_file_location("composed_rehearsal_suite",
                                                  TESTS / "test_post_upgrade_diagnostic.py")
    suite = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = suite
    spec.loader.exec_module(suite)
    boxes = {}
    for name in ("prev", "head"):
        box = root / name / "box"
        suite._assemble(box)
        suite._standin(box)
        dropped = sorted(p.name for p in (box / ".tropo" / "playbooks" / "migrations").glob("*.playbook.md"))
        for playbook in dropped:
            (box / ".tropo" / "playbooks" / "migrations" / playbook).unlink()
        if name == "head":
            (box / "REHEARSAL-HEAD-ONLY.md").write_text(
                "Only the head fixture box carries this file (the apply must add it).\n",
                encoding="utf-8")
        files = {p.relative_to(box).as_posix(): _sha(p.read_bytes())
                 for p in sorted(box.rglob("*")) if p.is_file() and not p.is_symlink()}
        (box / MANIFEST).write_text(json.dumps({"version": f"rehearsal-{name}", "files": files},
                                               indent=1, sort_keys=True) + "\n", encoding="utf-8")
        run.note(f"assemble the {name} fixture box", box=str(box), files=len(files),
                 migrations_dropped=dropped)
        boxes[name] = box
    return boxes["prev"], boxes["head"], {"prev": "fixture", "head": "fixture"}


def _driver_case(name: str) -> dict:
    spec = importlib.util.spec_from_file_location(
        "composed_controls_driver", TESTS / "acceptance_control_post_upgrade_diagnostic.py")
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    return driver.CASES[name]


def apply_control(run: Run, control: str, head_box: Path) -> None:
    """The control's mutation, in the HEAD box's own diagnostic, before the apply."""
    case = _driver_case(control)
    target = head_box / case["file"]
    text = target.read_text(encoding="utf-8")
    hits = text.count(case["old"])
    if hits != 1:
        raise ControlRefused(f"{control}: the anchor places {hits} times in the HEAD box's {case['file']}")
    target.write_text(text.replace(case["old"], case["new"], 1), encoding="utf-8")
    print(f"CONTROL APPLIED: {control}: the HEAD box's {case['file']}: "
          f"{case['old'].strip()[:80]!r} -> {case['new'].strip()[:80]!r}", file=sys.stderr)
    run.note("control applied", control=control, file=case["file"])


def install(run: Run, prev_box: Path, root: Path) -> Path:
    """Step 2: the HEAD^ box as an installed Studio: genesis, then the fixture actor."""
    studio = root / "studio"
    shutil.copytree(prev_box, studio, symlinks=True)
    run.step("genesis on the HEAD^ Studio", [sys.executable, "-B", studio / "vault" / "tools" /
             "tropo-rebuild-index.py", "--apply", "--vault-path", studio], cwd=studio, timeout=600)
    if not (studio / ".tropo" / "studio-identity.md").is_file():
        raise StepFailed("genesis exited 0 and left no .tropo/studio-identity.md")
    actor = studio / build_guards.POST_UPGRADE_FIXTURE_ACTOR_REL
    actor.parent.mkdir(parents=True, exist_ok=True)
    actor.write_text(build_guards.POST_UPGRADE_FIXTURE_ACTOR_TEXT, encoding="utf-8")
    run.note("plant the fixture actor", path=str(build_guards.POST_UPGRADE_FIXTURE_ACTOR_REL))
    return studio


def upgrade(run: Run, studio: Path, head_box: Path, root: Path) -> Path:
    """Step 3: 166c07db Steps 3 (staged outside), 4 (plan), 6 (bootstrap) and 7 (fresh-box rebuild)."""
    staging = root / "staging"
    image = staging / "image"
    shutil.copytree(head_box, image, symlinks=True)
    applier = image / "vault" / "tools" / "tropo-apply-image.py"
    common = ["--image", image, "--studio", ".", "--prior-manifest", MANIFEST]
    plan = run.step("plan (166c07db Step 4)", [sys.executable, "-B", applier, "plan", *common], cwd=studio)
    (staging / "plan.json").write_text(plan.stdout, encoding="utf-8")
    applied = run.step("bootstrap (166c07db Step 6)", [sys.executable, "-B", applier, "bootstrap", *common],
                       cwd=studio)
    (staging / "apply-receipt.json").write_text(applied.stdout, encoding="utf-8")
    run.step("rebuild (166c07db Step 7, fresh-box)", [sys.executable, "-B", Path("vault") / "tools" /
             "tropo-rebuild-index.py", "--apply"], cwd=studio, timeout=1200)
    return staging


def _rows(path: Path) -> list:
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


def assess(run: Run, studio: Path, head_box: Path, receipt_path: Path, rows_before: list) -> list:
    """Steps 4 and 5: the installed diagnostic between two inventories, then the five assertions."""
    checks = []

    def check(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    before = pud.take_inventory(studio)
    diagnosed = run.step("the installed diagnostic (166c07db Step 9)",
                         [sys.executable, studio / "vault" / "tools" / "tropo-post-upgrade-diagnostic.py",
                          "--as", ACTOR, "--receipt", receipt_path], cwd=studio, ok=(0, 1, 3))
    after = pud.take_inventory(studio)
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        receipt = {}
    vector = [[p.get("id"), p.get("verdict"), bool(p.get("runs"))] for p in receipt.get("primitives") or []]
    check("PASS with six primitives run",
          receipt.get("verdict") == "PASS" and diagnosed.returncode == 0
          and [v[0] for v in vector] == SIX and all(v[2] for v in vector),
          {"verdict": receipt.get("verdict"), "exit": diagnosed.returncode, "vector": vector,
           "live_inventory": (receipt.get("inventory") or {}).get("verdict")})
    studio_manifest, head_manifest = _file_sha(studio / MANIFEST), _file_sha(head_box / MANIFEST)
    check("the Studio's image manifest is the HEAD box's",
          studio_manifest is not None and studio_manifest == head_manifest,
          {"studio": studio_manifest, "head_box": head_manifest})
    rows_after = _rows(studio / HISTORY_REL)
    check("update-history.jsonl gained exactly one row",
          len(rows_after) == len(rows_before) + 1 and rows_after[:len(rows_before)] == rows_before,
          {"rows_before": len(rows_before), "rows_after": len(rows_after),
           "new_row": rows_after[-1] if len(rows_after) > len(rows_before) else None})
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    check("the Studio's non-observational inventory is identical across the diagnostic run",
          not changed, {"changed": changed[:20], "changed_count": len(changed),
                        "before_sha256": pud.inventory_digest(before), "after_sha256": pud.inventory_digest(after)})
    outcome, problems, evidence = build_guards.post_upgrade_diagnostic_on_initialized_copy(head_box)
    check("the release gate passes on the HEAD box", outcome == build_guards.DIAGNOSTIC_PASS,
          {"outcome": outcome, "problems": problems[:3], "verdict_line": evidence.get("verdict_line")})
    run.note("the release gate on the HEAD box", outcome=outcome, verdict_line=evidence.get("verdict_line"))
    return checks


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AC9: an upgrade, end to end, on throwaway boxes.")
    parser.add_argument("--control", choices=CONTROLS, help="apply a named control before the apply")
    parser.add_argument("--rehearse", action="store_true",
                        help="fixture boxes instead of candidate builds: plumbing only, NOT a verdict")
    parser.add_argument("--keep", action="store_true", help="keep the run's folder (its path is printed)")
    args = parser.parse_args(argv)
    if args.rehearse:
        print(NOT_A_VERDICT, file=sys.stderr)
    root = Path(tempfile.mkdtemp(prefix="composed-post-upgrade-diagnostic-")).resolve()
    run = Run(root)
    doc = {"schema": SCHEMA, "rehearsal": args.rehearse, "control": args.control,
           "verdict_note": NOT_A_VERDICT if args.rehearse else None, "root": str(root),
           "kept": args.keep, "steps": run.steps, "assertions": None}
    code = EXIT_COULD_NOT_RUN
    try:
        prev_box, head_box, commits = (build_fixture_boxes if args.rehearse else build_real_boxes)(run, root)
        doc["commits"] = commits
        if args.control:
            apply_control(run, args.control, head_box)
        studio = install(run, prev_box, root)
        rows_before = _rows(studio / HISTORY_REL)
        upgrade(run, studio, head_box, root)
        checks = assess(run, studio, head_box, root / "diagnostic-receipt.json", rows_before)
        doc["assertions"] = checks
        code = EXIT_OK if all(c["ok"] for c in checks) else EXIT_ASSERTION
    except ControlRefused as exc:
        doc["refused"] = str(exc)
        print(f"CONTROL REFUSED: {exc}", file=sys.stderr)
        code = EXIT_MISUSE
    except (StepFailed, subprocess.TimeoutExpired, OSError) as exc:
        doc["could_not_run"] = f"{type(exc).__name__}: {exc}"
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)
    doc["exit"] = code
    doc["result"] = {EXIT_OK: "every assertion holds", EXIT_ASSERTION: "an assertion failed",
                     EXIT_MISUSE: "refused", EXIT_COULD_NOT_RUN: "a step could not run"}[code]
    print(json.dumps(doc, indent=2, sort_keys=True))
    if args.rehearse:
        print(NOT_A_VERDICT, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
