#!/usr/bin/env python3
"""
---
uid: 41b7c9e2
title: tropo-close-dev — the one-command dev-spec close
name: tropo-close-dev
type: tool
status: active
owner: metis
domain: "Close a dev-spec in one ungated gesture: canonical dev_closed receipt for the release fan-in, status flip, close note, best-effort root archive. Mirrors tropo-lineage retire (5fffbbe9). Never refuses a close."
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-close-dev.py --dev-spec-uid <uid> --actor <who> [--evidence u1,u2] [--note "..."]
script_path: vault/tools/tropo-close-dev.py
destructive: false
governance_category: lifecycle
created: 2026-08-21
created_by: metis-g109
governed_by: 9a640a8a
---

Mike, 2026-08-21: "All the machinery we have still resulted in our agents failing to
complete work properly and the unwind is crazy long. I just don't see any value.
I think you fix it now."

The close records what happened; it does not gate it. Facts that used to be
refusals (dirty tree, wedged ceremony state, superseded prior runs) are recorded
on the receipt instead. The ONLY hard stop is a spec/activation/run that does not
resolve, because a receipt needs a journal to live in. Idempotent: a run already
holding a canonical receipt is reported, never double-stamped — the release
fan-in requires exactly one.
"""
from __future__ import annotations

import argparse, json, re, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

# 3d430852 (close-dev row): spec read/write resolve via the authority — a
# bare-path write-back on a slug-named record forks or misses it post-D7.
# The completion report is a crew pipeline record and stays bare: it is
# written to the file that already carries its uid, else to `<uid>.md`; it
# does not go through mint_basename (v1.106 item 7, Argus 4213).
import importlib.util as _ilu
_gp_spec = _ilu.spec_from_file_location(
    "_close_dev_governed_path", Path(__file__).resolve().parent / "lib" / "governed_path.py")
gp = _ilu.module_from_spec(_gp_spec)
_gp_spec.loader.exec_module(gp)
# f01519144119: the close compares the spec's component digests against the
# run's lock-time snapshot; the digest function is the lock's own (lib/ignition).
_ig_spec = _ilu.spec_from_file_location(
    "_close_dev_ignition", Path(__file__).resolve().parent / "lib" / "ignition.py")
ig = _ilu.module_from_spec(_ig_spec)
sys.modules[_ig_spec.name] = ig  # dataclasses resolve their annotations through sys.modules
_ig_spec.loader.exec_module(ig)
# f015d02b8a7e: the canonical receipt's name and its existence-reader, shared
# with the runtime producer and the release consumer.
_cr_spec = _ilu.spec_from_file_location(
    "_close_dev_close_receipt", Path(__file__).resolve().parent / "lib" / "close_receipt.py")
cr = _ilu.module_from_spec(_cr_spec)
_cr_spec.loader.exec_module(cr)
# §322's projection refresh, shared with the runtime closer (talos-t87).
# Loaded BY PATH like its siblings above, not `from lib import ...`: this tool is
# itself loaded by path from tests, where `lib` is not on sys.path. I used the
# import form first and it broke AC6's behaviour tests within the minute with
# `ModuleNotFoundError: No module named 'lib'` — the same failure I had diagnosed
# for argus-a188 an hour earlier in two other suites. A tool that gains a `lib`
# import breaks every test that loads that tool by path.
_pr_spec = _ilu.spec_from_file_location(
    "_close_dev_projection_refresh",
    Path(__file__).resolve().parent / "lib" / "projection_refresh.py")
pr_refresh = _ilu.module_from_spec(_pr_spec)
_pr_spec.loader.exec_module(pr_refresh)


COMPARED_COMPONENTS = ("acceptance_criteria_sha256", "committed_substrate_sha256")


def spec_drift_since_lock(run_folder: Path, spec_path: Path) -> tuple:
    """(amended_components, detail, warnings) — the reader the snapshot never had.

    f01519144119 (argus-a172, found verifying T62's Spine B run): the lock pins
    `acceptance_criteria_sha256` and `committed_substrate_sha256` into
    `<run>/declaration-snapshot.json` and NOTHING compared them at close, so a
    run could close against acceptance criteria rewritten after its lock and the
    instrument that says "the spec moved under you" stayed a declared primitive
    with no caller. WARN-SAFE (deb77758; Mike 2026-09-01: gates assert shape,
    not truth): a mismatch is reported and recorded on the receipt, never
    refused — an amendment can be Mike-ruled, and the one measured was.
    """
    warnings = []
    snap_path = run_folder / "declaration-snapshot.json"
    if not snap_path.is_file():
        warnings.append(f"no declaration-snapshot.json in {run_folder.name}; the lock-time "
                        "digests cannot be compared (run predates the snapshot, or it was removed)")
        return [], {}, warnings
    try:
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        warnings.append(f"declaration-snapshot.json unreadable ({exc}); digests not compared")
        return [], {}, warnings
    try:
        current = ig.spec_component_digests(spec_path.read_text(encoding="utf-8"))
    except ig.IgnitionRefusal as exc:
        # f0156ff72bc9: this used to arrive as {} and every pinned digest then
        # read as "amended since lock" -- a false amendment, stated as fact.
        warnings.append(f"spec front matter unreadable ({exc}); digests not compared")
        return [], {}, warnings
    amended, detail = [], {}
    for key in COMPARED_COMPONENTS:
        pinned = str(snap.get(key) or "")
        now = str(current.get(key) or "")
        if not pinned:
            continue  # the lock never pinned this component; nothing to compare
        detail[key] = {"pinned_at_lock": pinned, "at_close": now}
        if pinned != now:
            amended.append(key)
    return amended, detail, warnings

STUDIO = Path(__file__).resolve().parents[2]
FILES = STUDIO / "vault" / "files"
RUNS = STUDIO / "vault" / "pipeline-runs"

FM_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_fm(uid: str) -> dict | None:
    p = gp.resolve_governed_path(uid, STUDIO, home="vault/files") or (FILES / f"{uid}.md")
    if p is None or not p.is_file():
        p = FILES / f"{uid}.md"  # authority answered bare; the fallback stays until D7 emission
    if not p.is_file():
        return None
    # Same guard as read_fm_path, for the same reason: a malformed record must
    # produce a NAMED stop, not a traceback. Here the caller (resolve_run) turns
    # a None into "dev-spec <uid> does not resolve", which is a close refusing in
    # words a human can act on rather than a ScannerError from inside a walk.
    return read_fm_path(p)


def read_fm_path(p: Path, *, unreadable: list | None = None) -> dict | None:
    """Frontmatter of a file we already hold, read from the path — never by
    re-resolving its stem as a uid. Slug-named governed files
    (`<slug>-<uid>.md`) are canonical since the 2026-08-31 filename ruling, and
    their stem is not a uid shape; `read_fm(f.stem)` raised UnsafeGovernedPath
    on the first one the vault-wide scans below met, so no dev-spec could close
    in a vault containing any. The name proposes; the frontmatter decides.
    (metis-g117, 2026-09-03 — the same class T60 cured in tropo-recycle.py.)

    A RECORD IT CANNOT PARSE IS SKIPPED AND NAMED, NEVER FATAL — f0155913b62c
    defect 1, found by argus-a189's own retirement at 08:33:47Z. This call was
    an unguarded `yaml.safe_load` inside a walk over every file in vault/files.
    ONE record with an unquoted `list_purpose:` containing ": " raised
    ScannerError, and `tropo-verify --show` died for ALL ELEVEN specs in his
    close: "11 locked spec(s): 11 view-unreadable".

    Curing the writer that produced that scalar was necessary and is NOT this
    cure (629844f20). A hand edit bypasses every writer, and argus-a190 proved
    it the same morning by putting an unquoted colon into a lock amendment by
    hand. A walk over governed records must survive one bad record; otherwise
    every reader in the Studio is one typo away from reporting nothing.

    argus-a183 cured this exact class once already, for activation discovery —
    "one malformed 2026-05 journal caused the refusal for every agent".

    Skipping SILENTLY would be the other half of the defect, so the reason
    always reaches stderr, and `unreadable` collects (path, reason) for callers
    that surface it in their own output. Deduped per collector: these walks
    visit the same tree more than once per call.
    """
    if not p.is_file():
        return None
    import yaml
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as exc:
        _name_unreadable(p, f"could not be read ({type(exc).__name__}: {exc})", unreadable)
        return None
    m = FM_RE.match(text)
    if not m:
        return None
    try:
        return yaml.safe_load(m.group(1))
    except Exception as exc:  # noqa: BLE001 — see the docstring: never fatal
        first = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        _name_unreadable(p, f"frontmatter did not parse ({first})", unreadable)
        return None


def _name_unreadable(p: Path, reason: str, collector: list | None) -> None:
    """Say it once per collector, and always say it somewhere."""
    try:
        rel = str(p.relative_to(STUDIO))
    except ValueError:
        rel = str(p)
    if collector is not None:
        if any(existing[0] == rel for existing in collector):
            return
        collector.append((rel, reason))
    print(f"[WARN] SKIPPED an unreadable record: {rel} — {reason}. The walk "
          f"continues; every other record is still read (f0155913b62c).",
          file=sys.stderr)


def git(*args) -> str:
    r = subprocess.run(["git", *args], cwd=STUDIO, capture_output=True, text=True, timeout=30)
    return (r.stdout or "").strip()


def _author_completion_report(spec_uid: str, act_uid: str, run_uid: str, head: str,
                              tree_state: str, actor: str, evidence: list, note: str) -> str:
    """Author the completion-report the fan-in row hashes.

    gather_row demands completion_report_uid on the spec (A153's 1/9 ignition
    finding, 2026-08-21). This is the report the old complete-workflow gate used
    to author — authored without the gate, naming its basis.
    """
    r = subprocess.run([sys.executable, str(STUDIO / "vault/tools/tropo-mint-id.py"),
                        "--reason", f"completion report for {spec_uid} close",
                        "--minted-by", actor], capture_output=True, text=True, timeout=60)
    uid = (r.stdout or "").strip().splitlines()[-1].strip()
    # Ownership is the LINE, authorship is the GENERATION (Mike-ruled 2026-09-01 on
    # f01564310146: the bare line-slug cannot orphan; the generation-qualified form is
    # what made an entry unreachable when its owner retired). vela-v77 governance sweep
    # 008 caught five reports at owner:metis-g118 on 2026-09-03; fixed here at the source.
    owner = re.sub(r"-[a-z]\d+$", "", actor)
    rel_lines = "\n".join(f"  - rel: references\n    to: {u}" for u in [spec_uid, *evidence])
    ev_links = ", ".join(f"[{u}]({u}.md)" for u in evidence) if evidence else "named in the close note"
    body = f"""---
uid: '{uid}'
type: completion-report
title: "Completion report — {spec_uid} (activation {act_uid})"
description: "Machine-authored at single-source close (9a640a8a); the run-ended receipt the release fan-in hashes."
status: done
verdict: pass
state: active
owner: "{owner}"
author: "{actor}"
reports_on_dev_spec: {spec_uid}
relationships:
{rel_lines}
created: '{now()[:10]}'
created_by: "{actor}"
modified: '{now()[:10]}'
modified_by: "{actor}"
schema_version: 2
governed_by: 9a640a8a
---

# Completion report — {spec_uid}

Single-source close (9a640a8a, ungated) by {actor} at `{head[:12]}` (tree {tree_state}).
The canonical dev_closed receipt in run {run_uid}'s journal is the record; this report is
the completion attestation the fan-in row hashes. Acceptance evidence: {ev_links}.
{note}
"""
    (gp.resolve_governed_path(uid, STUDIO, home="vault/files") or (FILES / f"{uid}.md")).write_text(body, encoding="utf-8")
    return uid


def _freshen_index_best_effort(uids: list[str]) -> list[str]:
    """§322 refresh, now a thin wrapper over the one shared home.

    The body moved to `lib/projection_refresh.freshen` (talos-t87, 2026-09-19) so
    the RUNTIME closer could use the same one rather than growing a copy — the
    runtime carried no index reference of any spelling, which was AC6's red.

    This wrapper stays, and stays reading the module-level `STUDIO` at CALL time,
    because AC6's behaviour tests point this producer at a scratch Studio by
    setting `mod.STUDIO`. Resolving the root inside the shared helper would make
    those two cases — missing rebuild tool, planted failing one — unreachable.
    """
    return pr_refresh.freshen(uids, studio_root=STUDIO)


def _project_run_record_best_effort(activation_uid: str, actor: str) -> list[str]:
    """§376's forward half: flip THIS run's record from the receipt just written.

    THE MEASURED DEFECT (f015dfd68fa7, over all 215 run journals on this Studio):
    the dev-spec goes `done` on every route, 59 of 59 — but the pipeline-run
    record went `complete` only 12 times. Every run through `complete-workflow`
    flipped, without exception; the native close left 46 of 50 at `active`. Not
    a conditional projection: THIS PATH NEVER HAD THAT HALF AT ALL. So boards
    that read run records show long-finished work as live, which is the other
    end of f0154c2ecc30's "90 runs open and quiet" — some of that population is
    not stale work, it is closed work whose record was never flipped.

    It calls the SAME receipt-bound projection the repair path calls, with
    `mode="close"`. §376's words are that every closure writer shares one
    projection, so a second implementation here would be the defect wearing the
    cure's clothes. It appends no event: `derive_state` already replays this run
    to complete from the `dev_closed` written moments ago.

    BEST EFFORT, LIKE EVERY OTHER POST-RECEIPT STEP IN THIS FILE, and the tool's
    own domain line says why: "Never refuses a close." The receipt is the record;
    this is a projection of it. A projection that cannot be written is a WARN and
    the repair path (`repair-projection`) can finish it later from the same
    receipt — it must never be able to undo a close that already succeeded.
    """
    warn: list[str] = []
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_pipeline_runtime_for_close", str(STUDIO / "vault" / "tools" / "9e7003b1.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result = module.repair_run_projection_from_receipt(
            activation_uid, actor, mode="close")
    except Exception as exc:  # noqa: BLE001 — a close is never failed by its projection
        return [f"could not project the run record's terminal status "
                f"({type(exc).__name__}: {exc}); the close stands and "
                f"`9e7003b1.py repair-projection` can finish it from the same receipt"]
    if result.get("repaired"):
        print(f"projected: pipeline-run {result.get('run_uid')} "
              f"{result.get('from_status')!r} -> complete")
    elif result.get("partial"):
        warn.append(f"run record not projected: {result.get('reason')}")
    for extra in result.get("warns") or []:
        warn.append(str(extra))
    return warn


def _archive_root_best_effort(root_uid: str | None, head: str) -> list[str]:
    """Rule 12 best-effort: flip the activation root to done/archived with final_commit.
    A failure is a WARN, never a block. Slug-aware. Shared by the normal close and the
    already-receipted (idempotent) branch — before 2026-09-03 only the normal path did
    this, so a close that wedged after its receipt left the root active forever."""
    warn: list[str] = []
    if not root_uid:
        warn.append("no activation_root_uid resolved; receipt stands regardless")
        return warn
    rp = gp.resolve_governed_path(root_uid, STUDIO, home="vault/files") or (FILES / f"{root_uid}.md")
    if rp.is_file():
        try:
            rt = rp.read_text(encoding="utf-8")
            rt = re.sub(r"^status: .*$", "status: done", rt, count=1, flags=re.MULTILINE)
            rt = re.sub(r"^state: .*$", "state: archived", rt, count=1, flags=re.MULTILINE)
            if "final_commit:" in rt:
                rt = re.sub(r"^final_commit: .*$", f"final_commit: {head}", rt, count=1, flags=re.MULTILINE)
            else:
                rt = rt.replace("state: archived", f"state: archived\nfinal_commit: {head}", 1)
            rp.write_text(rt, encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            warn.append(f"root archive best-effort failed: {e}")
    else:
        warn.append(f"root {root_uid} did not resolve; not archived")
    return warn

def _emit_cycle_closed_best_effort(spec_uid: str, act_uid: str, run_uid: str, head: str,
                                   report_uid: str, actor: str) -> list[str]:
    """2fe61817 §S2.4 emit-on-completion: a terminal close carries a correlated
    tropo.cycle.closed event (correlationid = the spec uid), which Check 32 reads.
    Before 2026-09-03 this tool wrote the receipt and the report and emitted
    nothing, so an archived spec read as a silent close. Best-effort: a failed
    emit is a WARN, never a block -- the receipt is the record."""
    line = re.sub(r"-[a-z]\d+$", "", actor)
    data = {"dev_spec_uid": spec_uid, "activation_uid": act_uid, "pipeline_run_uid": run_uid,
            "completion_report_uid": report_uid, "tested_commit_sha": head, "closed_by": actor,
            "receipt_kind": cr.CANONICAL_RECEIPT_KIND}
    try:
        r = subprocess.run([sys.executable, str(STUDIO / "vault/tools/tropo-emit-event.py"),
                            "--type", "tropo.cycle.closed", "--as", line, "--source", f"/agents/{line}",
                            "--lifecycle", "evergreen", "--subject", spec_uid, "--correlationid", spec_uid,
                            "--final", "--data", json.dumps(data)], capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return [f"tropo.cycle.closed emit failed (rc {r.returncode}): {(r.stderr or r.stdout)[-160:].strip()}"]
    except Exception as e:  # noqa: BLE001
        return [f"tropo.cycle.closed emit failed: {e}"]
    return []

def _stamp_spec_completion(spec_path: Path, report_uid: str, evidence: list) -> list:
    """completion_report_uid + acceptance_evidence onto the spec frontmatter, idempotently.

    Returns warnings; the close never refuses on them (warn-safe, deb77758).

    f015a59ed5ca — THE SKIP MUST EMIT. `--evidence` is optional and defaults to
    empty, and this function used to pass over the acceptance_evidence write in
    silence when it was, while the completion report said "named in the close
    note" as though that were the plan. Measured on v1.100: five members closed
    `done`, every one carrying a completion_report_uid, and ZERO carrying
    acceptance_evidence. The release lock reads that field as mandatory and
    typed (`_assert_typed_passing_evidence`), so one fact had two writers that
    disagreed and nothing detected it, because nothing said anything. The
    write stays optional; the silence does not.
    """
    warns = []
    txt = spec_path.read_text(encoding="utf-8")
    if "completion_report_uid:" not in txt:
        txt = re.sub(r"^(status: .*)$", r"\1" + f"\ncompletion_report_uid: {report_uid}",
                     txt, count=1, flags=re.MULTILINE)
    if "acceptance_evidence:" not in txt:
        if evidence:
            ev_yaml = "acceptance_evidence:\n" + "".join(f"- {u}\n" for u in evidence)
            txt = re.sub(r"^(completion_report_uid: .*)$", r"\1\n" + ev_yaml.rstrip(),
                         txt, count=1, flags=re.MULTILINE)
        else:
            warns.append(
                f"no typed acceptance_evidence written to {spec_path.name}: --evidence was "
                f"empty, so the field stays absent and the completion report reads 'named in "
                f"the close note'. THE COMPLETION REPORT SAYS THE RUN ENDED; ACCEPTANCE "
                f"EVIDENCE SAYS THE ACs PASSED, and a cycle closed without the second fans in "
                f"looking identical to one that passed (9e7003b1 closure_refused, whose "
                f"wording this borrows because it is the same contract). The release lock "
                f"reads this field and refuses on it. TWO CURES, both real: (a) re-run with "
                f"--evidence <uid,...> naming records that are typed "
                f"(completion-report/test-spec/release/vela-test-plan/verification-report) AND "
                f"at a passing verdict; (b) land the paired test-spec carrying "
                f"triggering_dev_spec: {spec_path.stem.split('-')[-1]} or triggered_by_dev_cycle, "
                f"and bring it to a passing status — that is the binding "
                f"9e7003b1.discover_acceptance_evidence reads, and a draft test-spec does not "
                f"count. f015a59ed5ca.")
    spec_path.write_text(txt, encoding="utf-8")
    return warns


def resolve_run(spec_uid: str, studio: Path | None = None) -> dict:
    """A dev-spec's live pipeline run, found the one way this Studio finds it.

    spec -> its activation (`dev_spec_activation_uid`, else an activation naming the
    spec) -> the pipeline-run that activation authored (live first; a superseded run
    only when no live one exists) -> that run's folder under vault/pipeline-runs.

    Lifted out of main() for tropo-verify (f0153d5c0e74 V2), which must write its
    receipt into the same run this close reads: "located the way tropo-close-dev.py
    locates it (imported, not re-derived)". The lookup was inline, so the only way to
    reuse it was to copy it, which is how one fact grows two readers. Returns
    {spec, activation_uid, run_fm, run_uid, run_folder, stop}; `stop` names the first
    link that did not resolve, in the words main() has always printed.
    """
    studio = Path(studio) if studio is not None else STUDIO
    files, runs = studio / "vault" / "files", studio / "vault" / "pipeline-runs"
    unreadable: list = []
    out = {"spec": None, "activation_uid": None, "run_fm": None, "run_uid": None,
           "run_folder": None, "stop": None, "unreadable": unreadable}
    if studio == STUDIO:
        spec = read_fm(spec_uid)
    else:
        p = gp.resolve_governed_path(spec_uid, studio, home="vault/files") or (files / f"{spec_uid}.md")
        spec = read_fm_path(p if p is not None and p.is_file() else files / f"{spec_uid}.md")
    if spec is None:
        out["stop"] = f"dev-spec {spec_uid} does not resolve — a close needs a spec to close"
        return out
    out["spec"] = spec

    act_uid = spec.get("dev_spec_activation_uid")
    if not act_uid:
        # fall back: scan activations naming this spec
        for f in sorted(files.glob("*.md")):
            fm = read_fm_path(f, unreadable=unreadable)
            if fm and fm.get("type") == "activation" and fm.get("dev_spec_uid") == spec_uid:
                act_uid = str(fm.get("uid") or f.stem)
                break
    if not act_uid:
        out["stop"] = f"no activation resolves for dev-spec {spec_uid}"
        return out
    out["activation_uid"] = act_uid

    # LIVE run first; superseded runs yield (the pilot's resolver lesson).
    run_fm, run_fallback = None, None
    for f in sorted(files.glob("*.md")):
        fm = read_fm_path(f, unreadable=unreadable)
        if fm and fm.get("type") == "pipeline-run" and fm.get("substrate_authored_by") == act_uid:
            if fm.get("activation_superseded"):
                run_fallback = run_fallback or fm
            else:
                run_fm = fm
                break
    run_fm = run_fm or run_fallback
    if run_fm is None:
        out["stop"] = f"no pipeline-run resolves for activation {act_uid}"
        return out
    out["run_fm"] = run_fm
    run_uid = out["run_uid"] = run_fm.get("uid")

    for d in runs.glob(f"*{run_uid}*"):
        if d.is_dir():
            out["run_folder"] = d
            break
    if out["run_folder"] is None:
        out["stop"] = f"no run folder resolves for run {run_uid}"
    return out


def pinned_evidence_uids(studio: Path | None = None) -> set:
    """The record uids the event cutover marker pins, read from the marker itself.

    Every emit verifies these records' bytes (lib/event_identity), so closing one
    through this tool, which edits the spec it closes, stops every emit in the Studio
    until someone restores it (task f015007cf0c6; it happened on f15a9b85 twice). The
    marker is the one declared source of which records those are.
    """
    studio = Path(studio) if studio is not None else STUDIO
    marker = studio / ".tropo" / "event-streams-v2.enabled"
    if not marker.is_file():
        return set()
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        from lib import event_identity as _ei
        return {str(data[key]) for key, _ in _ei.CUTOVER_EVIDENCE_FIELDS if data.get(key)}
    except Exception:
        return set()


def print_receipt_split(spec: dict, run_folder: Path) -> list:
    """Per criterion: a receipted pass from a non-author, or prose only (f0153d5c0e74 AC7).

    Printed at close and never refused on (deb77758): the close records what it
    can see, so a reader can tell a spec whose criteria were run by someone who
    did not build it from one whose criteria are sentences. The reader is the one
    `tropo-verify --show` uses, so the two cannot disagree. Returns the lines.
    """
    try:
        from lib import verification_receipt as _vr
    except Exception as exc:  # the close never depends on this
        print(f"[WARN] receipt split unavailable: {exc}", file=sys.stderr)
        return []
    ids = [str(c.get("id")) for c in (spec.get("acceptance_criteria") or []) if isinstance(c, dict)]
    if not ids:
        return []
    rec = _vr.criterion_receipts(run_folder, ids)
    lines = []
    for cid, r in rec["by_criterion"].items():
        if r is None:
            label = "prose only"
        elif r.get("verdict") == "pass" and not r.get("verifier_is_author_line"):
            label = (f"receipted pass from a non-author ({r.get('verifier')}, "
                     f"{str(r.get('commit') or 'no commit')[:12]})")
        elif r.get("verdict") == "pass":
            label = f"receipted pass, but from the author's line ({r.get('verifier')})"
        else:
            label = f"receipt says {r.get('verdict')} ({r.get('verifier')})"
        lines.append(f"[receipts] {cid}: {label}")
    for where in rec["unreadable"]:
        lines.append(f"[WARN] receipts: journal line {where} is not JSON; a receipt on it cannot be counted")
    for line in lines:
        print(line)
    return lines


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev-spec-uid", required=True)
    ap.add_argument("--actor", required=True)
    ap.add_argument("--evidence", default="", help="comma-separated evidence uids")
    ap.add_argument("--note", default="")
    a = ap.parse_args()

    spec_uid = a.dev_spec_uid
    # Slug-aware (2026-09-03, metis-g118): <slug>-<uid>.md is canonical since 08-31; the bare
    # path crashed this tool AFTER it had welded the receipt (B-7, f01564310146), leaving a
    # receipted-but-locked spec. read_fm() already resolves by uid; the path must too.
    if spec_uid in pinned_evidence_uids():
        # The one stop that is not an unresolved link, and its harm in one sentence
        # (deb77758): closing edits these bytes, and every emit in the Studio verifies
        # them, so the whole bus would stop until someone restored the file.
        print(f"[STOP] {spec_uid} is pinned cutover evidence (.tropo/event-streams-v2.enabled): "
              f"closing it would edit bytes every emit verifies and stop every emit in the "
              f"Studio until restored (f015007cf0c6). Nothing was written. Record the close "
              f"on the backlog ledger or in a closure note that cites {spec_uid}; its bytes "
              f"stay as they are.", file=sys.stderr)
        return 2
    spec_path = gp.resolve_governed_path(spec_uid, STUDIO, home="vault/files") or (FILES / f"{spec_uid}.md")
    resolved = resolve_run(spec_uid)
    if resolved["stop"]:
        print(f"[STOP] {resolved['stop']}", file=sys.stderr)
        return 2
    spec = resolved["spec"]
    act_uid = resolved["activation_uid"]
    run_fm = resolved["run_fm"]
    run_uid = resolved["run_uid"]
    run_folder = resolved["run_folder"]

    journal = run_folder / "run.jsonl"
    root_uid = None
    # f015d02b8a7e: this scan was inline here, which is why the runtime producer
    # could not reuse it -- the uniqueness rule existed in one of two producers
    # with no way for the other to call it. Shared reader, one spelling.
    existing = cr.find_canonical_receipt(run_folder)
    if existing:
        sha = cr.receipt_tested_sha(existing)
        print(f"already-receipted: canonical receipt exists in {run_folder.name} (tested {str(sha)[:12]}) — the fan-in requires exactly one; receipt untouched")
        # Complete the PROJECTION idempotently: a wedged ceremony often welded its
        # receipt and then died at the completion gates, leaving the spec still
        # status:locked. The receipt is the record; finish the projection.
        head = str(sha) if sha else git("rev-parse", "HEAD")
        txt = spec_path.read_text(encoding="utf-8")
        if not re.search(r"^status: done$", txt, flags=re.MULTILINE):
            txt = re.sub(r"^status: .*$", "status: done", txt, count=1, flags=re.MULTILINE)
            txt = re.sub(r"^modified: .*$", f"modified: '{now()[:10]}'", txt, count=1, flags=re.MULTILINE)
            txt = re.sub(r"^modified_by: .*$", f"modified_by: {a.actor}", txt, count=1, flags=re.MULTILINE)
            evidence = [u for u in a.evidence.split(",") if u.strip()]
            note_block = (
                f"\n\n## Close note ({now()[:10]}, {a.actor} — single-source close, 9a640a8a)\n\n"
                f"Receipt already welded at `{head[:12]}` by the prior ceremony; this close completes "
                f"the projection the ceremony's completion gates blocked. "
                + (f"Evidence: {', '.join('[' + u + '](' + u + '.md)' for u in evidence)}. " if evidence else "")
                + (a.note if a.note else "") + "\n"
            )
            spec_path.write_text(txt.rstrip() + note_block, encoding="utf-8")
            print(f"projection completed: {spec_uid} -> done (receipt was already welded)")
        # The fan-in also demands completion_report_uid + typed passing evidence
        # (A153's 1/9 ignition finding) — backfill idempotently.
        if "completion_report_uid:" not in spec_path.read_text(encoding="utf-8"):
            evidence = [u for u in a.evidence.split(",") if u.strip()]
            report_uid = _author_completion_report(
                spec_uid, act_uid, run_uid, str(sha) if sha else git("rev-parse", "HEAD"),
                "receipt-welded-prior", a.actor, evidence, a.note)
            for w in _stamp_spec_completion(spec_path, report_uid, evidence):
                print(f"[WARN] {w}")
            print(f"completion report backfilled: {report_uid}")
        root_uid = (read_fm(act_uid) or {}).get("activation_root_project")
        for w in _archive_root_best_effort(root_uid, head):
            print(f"[WARN] {w}")
        _rep = re.search(r"^completion_report_uid: *['\"]?([0-9a-f]{8,12})", spec_path.read_text(encoding="utf-8"), flags=re.MULTILINE)
        for w in _emit_cycle_closed_best_effort(spec_uid, str(act_uid), str(run_uid), head, _rep.group(1) if _rep else "", a.actor):
            print(f"[WARN] {w}")
        return 0

    head = git("rev-parse", "HEAD")
    dirty = git("status", "--porcelain", "--untracked-files=no")
    tree_state = "clean" if not dirty else f"dirty ({len(dirty.splitlines())} tracked file(s) modified)"

    evidence = [u for u in a.evidence.split(",") if u.strip()]

    # f01519144119 — compare the spec's component digests against the lock-time
    # snapshot and SAY what moved, on the receipt and on stderr. Warn-safe.
    amended, drift_detail, drift_warnings = spec_drift_since_lock(run_folder, spec_path)
    for w in drift_warnings:
        print(f"[WARN] {w}", file=sys.stderr)
    if amended:
        touching = git("log", "--format=%h %ad %s", "--date=short", "-n", "5", "--", str(spec_path))
        for key in amended:
            d = drift_detail[key]
            print(f"[WARN] spec amended after lock: {key} pinned {d['pinned_at_lock'][:12]} at lock, "
                  f"{d['at_close'][:12]} at close -- the run is closing against "
                  f"{'acceptance criteria' if key.startswith('acceptance') else 'a committed-substrate declaration'} "
                  f"that changed under it; recorded on the receipt, not refused (deb77758). "
                  f"Recent commits touching the spec: {touching.replace(chr(10), ' | ') or 'none in git'}",
                  file=sys.stderr)
    print_receipt_split(spec, run_folder)

    data = {
        "receipt_kind": cr.CANONICAL_RECEIPT_KIND,
        "dev_spec_uid": spec_uid,
        "activation_uid": act_uid,
        "pipeline_run_uid": run_uid,
        "activation_root_uid": (read_fm(act_uid) or {}).get("activation_root_project")
                               or run_fm.get("activation_root_project"),
        "tested_sha": head,
        "tested_commit_sha": head,
        "tree_state_at_close": tree_state,
        "acceptance_evidence": evidence,
        "closed_by": a.actor,
        "close_mode": "single-source (9a640a8a; ungated)",
        "note": a.note,
    }
    if amended:
        data["spec_amended_after_lock"] = True
        data["spec_amended_components"] = list(amended)
        data["spec_digests"] = drift_detail
    ev = {"event": "dev_closed", "trace_id": act_uid, "actor": a.actor, "ts": now(), "data": data}
    with journal.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")

    # Flip the spec: status done + close note. A projection of the receipt, never the record.
    txt = spec_path.read_text(encoding="utf-8")
    txt = re.sub(r"^status: .*$", "status: done", txt, count=1, flags=re.MULTILINE)
    if not re.search(r"^closed_at:", txt, flags=re.MULTILINE):
        # dev-spec.capsule Check 8: status:done + state:active requires closed_at.
        # The first single-source close (49c93363, 2026-09-03) landed without it
        # and check-one WARNed; stamp it from the receipt's own timestamp.
        txt = re.sub(r"^status: done$", f"status: done\nclosed_at: '{ev['ts']}'", txt,
                     count=1, flags=re.MULTILINE)
    txt = re.sub(r"^modified: .*$", f"modified: '{now()[:10]}'", txt, count=1, flags=re.MULTILINE)
    txt = re.sub(r"^modified_by: .*$", f"modified_by: {a.actor}", txt, count=1, flags=re.MULTILINE)
    note_block = (
        f"\n\n## Close note ({now()[:10]}, {a.actor} — single-source close, 9a640a8a)\n\n"
        f"Closed ungated at `{head[:12]}` (tree {tree_state}). "
        + (f"Evidence: {', '.join('[' + u + '](' + u + '.md)' for u in evidence)}. " if evidence else "")
        + (a.note if a.note else "")
        + "\nReceipt: canonical dev_closed in the live run journal (the record; this note is the projection).\n"
    )
    spec_path.write_text(txt.rstrip() + note_block, encoding="utf-8")

    # Best-effort root archive + final_commit (Rule 12). A failure here is a WARN, never a block.
    warn = []
    # §376 forward projection, BEFORE the root archive: the run record is the
    # surface every board reads, and the measured gap (f015dfd68fa7) was that
    # this route never wrote it.
    warn += _project_run_record_best_effort(str(act_uid), a.actor)
    root_uid = data["activation_root_uid"]
    warn += _archive_root_best_effort(root_uid, head)

    report_uid = _author_completion_report(spec_uid, act_uid, run_uid, head,
                                           tree_state, a.actor, evidence, a.note)
    warn += _stamp_spec_completion(spec_path, report_uid, evidence)
    warn += _emit_cycle_closed_best_effort(spec_uid, str(act_uid), str(run_uid), head, report_uid, a.actor)
    # §322: the affected UIDs, after their source writes are committed. Last,
    # because it must never be able to undo a close that already succeeded.
    warn += _freshen_index_best_effort([spec_uid, report_uid])

    for w in warn:
        print(f"[WARN] {w}", file=sys.stderr)
    print(f"closed: {spec_uid} (run {run_uid}, tested {head[:12]}, tree {tree_state}, report {report_uid})")
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
