#!/usr/bin/env python3
"""tropo-apply-image — the v1.90 lift-and-replace update engine (ea09fc6e).

PLAN computes replace/delete/skip from declared inputs and writes nothing.
The three sets derive ONLY from: (a) the new image, (b) the installed
version's image manifest, (c) the enumerated never-touch list. The
delete-set is NEVER computed by scanning the studio — that is what makes
user content structurally unreachable rather than defended.

APPLY (built in the phases that follow) backs up everything it will touch,
then executes the list mechanically over a fixed total.

The box is the list: a file is Tropo's iff it appears in a shipped image
manifest. Customer files were never in any box, so the mechanism cannot
name them.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from lib import package_state_exclusions  # noqa: E402

IMAGE_MANIFEST_NAME = "tropo-image-manifest.json"

#: 4e9ce4cc row 3 (AC2): the customer's record of what they have applied.
#: Excluded from every image and package (F7_STATE_REASONS), so it is the
#: customer's alone — apply APPENDS one row per attempt and never rewrites.
UPDATE_HISTORY_NAME = "update-history.jsonl"


def _append_history_row(studio_dir, *, version, outcome, mode, backup_dir):
    """AC2: the history grows by exactly one truthful row per apply — success
    OR failure. Called beside the receipt (and beside the failure raise), it
    writes nothing to stdout: the receipt is and stays the ONE JSON document
    the caller parses (bootstrap json.loads that stdout)."""
    from datetime import datetime, timezone

    row = {
        "version": str(version),
        "outcome": outcome,
        "mode": str(mode),
        "backup_dir": str(backup_dir),
        "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    path = studio_dir / "vault" / "updates" / UPDATE_HISTORY_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")


def _image_files(image_dir: Path) -> list[str]:
    """The new image's file list: its own emitted manifest when present
    (the authoritative shipped list), else a walk of the image tree."""
    manifest_path = image_dir / IMAGE_MANIFEST_NAME
    if manifest_path.is_file():
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        return sorted(payload.get("files", {}))
    return sorted(
        p.relative_to(image_dir).as_posix()
        for p in image_dir.rglob("*") if p.is_file()
    )


from lib.governed_path import UID_HEX_PATTERN  # noqa: E402 — the one shape home

_UID_FIELD = re.compile(r"^uid:\s*['\"]?(" + UID_HEX_PATTERN + r")['\"]?\s*$",
                        re.MULTILINE)
# vault/updates/ holds update machinery (backups, applied copies of old OS
# files, receipts), not customer records. On MindBridge's real bytes the
# v1.86 applied copies kept four retired OS playbooks alive.
_SCAN_SKIP_PREFIXES = ("vault/updates/", ".git/", "node_modules/")


def _frontmatter(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    return text[3:end] if end != -1 else ""


def _retain_referenced_records(studio_dir: Path, delete: list[str],
                               image_paths: set[str]):
    """Narrow the delete set: a governed record the prior box shipped is KEPT
    when a record the customer holds still names its uid in frontmatter
    (owner:, principal:, member_of:, inbox_project:, anything).

    v1.96 found on real bytes (Vela V82, MindBridge): the v1.90 box shipped
    the starter vault-entity `7c3a8e91` and inbox `2d5f9b04`; v1.96 ships
    neither (genesis mints them), so the prior-minus-new delete set removed
    the record that owned the customer's own root projects, and the next
    rebuild minted a second vault-entity. Once a customer's records point at
    a shipped record it is part of their graph, whoever wrote it first.

    This can only REMOVE paths from the delete set, never add one, so the
    module invariant holds: user content stays structurally unreachable. A
    retained file is warned, not silently kept (deb77758)."""
    candidates: dict[str, str] = {}
    for rel in delete:
        if not rel.endswith(".md"):
            continue
        match = _UID_FIELD.search(_frontmatter(studio_dir / rel))
        if match:
            candidates[match.group(1)] = rel
    if not candidates:
        return delete, [], []

    leaving = set(delete)
    token = re.compile(r"\b(" + "|".join(map(re.escape, candidates)) + r")\b")
    referrers: dict[str, list[str]] = {}

    def scan(rel: str) -> None:
        fm = _frontmatter(studio_dir / rel)
        own = _UID_FIELD.search(fm)
        for uid in set(token.findall(fm)):
            if own and own.group(1) == uid:
                continue
            referrers.setdefault(uid, []).append(rel)

    for path in studio_dir.rglob("*.md"):
        rel = path.relative_to(studio_dir).as_posix()
        if (rel in leaving or rel in image_paths
                or rel.startswith(_SCAN_SKIP_PREFIXES)):
            continue
        scan(rel)
    # A kept record's own references are kept too: a retained vault-entity
    # whose inbox_project: was deleted would ground new work on nothing.
    scanned: set[str] = set()
    while True:
        newly = {candidates[uid] for uid in referrers} - scanned
        if not newly:
            break
        for rel in sorted(newly):
            scanned.add(rel)
            scan(rel)

    retained = sorted(candidates[uid] for uid in referrers)
    shipped = set(candidates.values())
    warnings = [
        f"kept {candidates[uid]} (uid {uid}): the new image no longer ships "
        f"it, but {len(refs)} record(s) in this Studio reference it "
        f"(e.g. {sorted(refs, key=lambda r: (r in shipped, r))[0]}); "
        f"deleting it would orphan them"
        for uid, refs in sorted(referrers.items())
    ]
    kept = set(retained)
    return [rel for rel in delete if rel not in kept], retained, warnings


def plan(image_dir, studio_dir, prior_manifest) -> dict:
    """Compute the three sets and the fixed total. Writes nothing.

    Mode is full when a prior image manifest resolves, legacy-source
    otherwise: in legacy-source the delete-set is empty and one named WARN
    explains why — warn-safe per deb77758, because a stale OS file left on
    disk is recoverable and halting a customer's only working update path
    over it is not."""
    image_dir = Path(image_dir)
    studio_dir = Path(studio_dir)

    replace = [rel for rel in _image_files(image_dir)
               if not package_state_exclusions.is_studio_state(rel)]

    skip = [rel for rel in _image_files(image_dir)
            if package_state_exclusions.is_studio_state(rel)]

    warnings: list[str] = []
    retained: list[str] = []
    prior_path = Path(prior_manifest) if prior_manifest else (
        studio_dir / IMAGE_MANIFEST_NAME)
    if prior_path.is_file():
        payload = json.loads(prior_path.read_text(encoding="utf-8"))
        prior_files = set(payload.get("files", {}))
        delete = sorted(
            rel for rel in prior_files - set(replace) - set(skip)
            if not package_state_exclusions.is_studio_state(rel)
        )
        delete, retained, retain_warnings = _retain_referenced_records(
            studio_dir, delete, set(replace) | set(skip))
        warnings.extend(retain_warnings)
        mode = "full"
    else:
        delete = []
        mode = "legacy-source"
        warnings.append(
            f"no prior image manifest at {prior_path} — deletions SKIPPED "
            f"(legacy-source mode): stale OS files may remain and are "
            f"recoverable; full mode begins with the next update")

    return {
        "mode": mode,
        "replace": replace,
        "delete": delete,
        "retained": retained,
        "skip": skip,
        "total": len(replace) + len(delete),
        "warnings": warnings,
    }



class ApplyFailure(RuntimeError):
    """A mid-apply failure, naming the operation index and path. No
    rollback is attempted: the applied prefix stays, the backup stays,
    and the receipt says where it stopped (ea09fc6e AC8)."""


#: The Studio's own home for receipts (vault/updates/AGENTS.md).
RECEIPTS_REL = "vault/updates/receipts"


def _keep_receipt(studio_dir, apply_id, receipt):
    """Save the receipt in the Studio, never over an earlier one. Sets
    receipt_path; when it cannot be saved, says so in the receipt's warnings
    instead of failing an apply that has already happened."""
    folder = studio_dir / RECEIPTS_REL
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for number in range(1, 100):
            name = f"{apply_id}-apply-receipt{'' if number == 1 else f'-{number}'}.json"
            try:
                handle = (folder / name).open("x", encoding="utf-8")
            except FileExistsError:
                continue
            with handle:
                receipt["receipt_path"] = f"{RECEIPTS_REL}/{name}"
                handle.write(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
            return
        raise OSError(f"every receipt name for {apply_id} is taken")
    except OSError as exc:
        receipt["receipt_path"] = None
        receipt["warnings"].append(
            f"the apply receipt could not be saved in the Studio: {exc}")


def apply(image_dir, studio_dir, prior_manifest=None, *, version=None):
    """Back up everything the plan touches, then execute it mechanically.

    Backup-everything PRECEDES the first write (AC4); never-touch is
    structurally absent from both sets (AC5); a failure halts with the
    operation named and no rollback (AC8); the receipt carries the backup
    pointer and the image manifest installs as the prior for the next
    update."""
    import shutil
    from datetime import datetime, timezone

    image_dir = Path(image_dir)
    studio_dir = Path(studio_dir)
    result = plan(image_dir, studio_dir, prior_manifest)

    stamp = version or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    backup_dir = studio_dir / "vault" / "updates" / "backups" / str(stamp)

    # 4e9ce4cc row 3: the history row's version comes from the IMAGE
    # MANIFEST (what the customer actually applied), falling back to the
    # stamp when the manifest carries no version — a stamp in the version
    # column is the honest 'unknown' shape, never a fabricated semver.
    history_version = None
    try:
        image_manifest_payload = json.loads(
            (image_dir / IMAGE_MANIFEST_NAME).read_text(encoding="utf-8"))
        history_version = image_manifest_payload.get("version")
    except (OSError, ValueError):
        pass
    history_version = history_version or stamp

    def _receipt(outcome):
        # `version` is what was applied, as in the history row; `apply_id` is
        # the stamp that names this apply's backup folder.
        return {
            "schema": "tropo.apply-receipt/v1",
            "outcome": outcome,
            "mode": result["mode"],
            "version": str(history_version),
            "apply_id": str(stamp),
            "applied_utc": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "total": result["total"],
            "warnings": list(result["warnings"]),
            "backup_dir": str(backup_dir),
        }

    # AC4: capture replace-union-delete BEFORE any mutation.
    operations = (
        [("replace", rel) for rel in result["replace"]]
        + [("delete", rel) for rel in result["delete"]]
    )
    backup_dir.mkdir(parents=True, exist_ok=True)
    for _, rel in operations:
        target = studio_dir / rel
        if target.is_file():
            destination = backup_dir / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, destination)

    # Execute mechanically over the fixed total.
    for index, (kind, rel) in enumerate(operations):
        target = studio_dir / rel
        try:
            if kind == "replace":
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((image_dir / rel).read_bytes())
            else:
                if target.is_file():
                    target.unlink()
        except OSError as exc:
            _append_history_row(
                studio_dir, version=history_version, outcome="failed",
                mode=result["mode"], backup_dir=backup_dir)
            stopped = _receipt("failed")
            stopped.update(completed=index, failed_operation=f"{kind} {rel}",
                           error=str(exc))
            _keep_receipt(studio_dir, str(stamp), stopped)
            raise ApplyFailure(
                f"operation {index} of {result['total']} ({kind} {rel}) "
                f"failed: {exc} — halting; the backup at {backup_dir} is "
                f"intact and inspectable; applied prefix stays (no "
                f"rollback by design); receipt: "
                f"{stopped['receipt_path'] or 'not saved'}") from exc

    # Install the image's manifest as the PRIOR manifest for the next update.
    image_manifest = image_dir / IMAGE_MANIFEST_NAME
    if image_manifest.is_file():
        shutil.copy2(image_manifest, studio_dir / IMAGE_MANIFEST_NAME)

    receipt = _receipt("success")
    receipt.update(
        replaced=len(result["replace"]),
        deleted=len(result["delete"]),
        retained_referenced=result["retained"],
        skipped_never_touch=result["skip"],
    )
    _append_history_row(
        studio_dir, version=history_version, outcome="success",
        mode=result["mode"], backup_dir=backup_dir)
    _keep_receipt(studio_dir, str(stamp), receipt)
    return receipt



class MigrationContractError(RuntimeError):
    """An unwired user-content rewriter is riding in the image (AC10)."""


WIRED_MIGRATIONS: frozenset[str] = frozenset()
#: The declared-and-wired set. v1.90 ships EMPTY by Mike-locked ruling:
#: migrate-file-status (3ca544f2) retires rather than wiring under
#: pre-ship pressure — that was the v1.86 failure shape. A future migration
#: is added here AND wired in the same commit, or the image refuses.


def assert_migration_contract(image_dir) -> bool:
    """Every migration playbook in the box is declared and wired, or the
    image refuses to apply. An unwired user-content rewriter riding in the
    box is its own defect (ea09fc6e AC10)."""
    image_dir = Path(image_dir)
    migrations = image_dir / ".tropo" / "playbooks" / "migrations"
    if not migrations.is_dir():
        return True
    for playbook in sorted(migrations.glob("*.playbook.md")):
        if playbook.stem not in WIRED_MIGRATIONS:
            raise MigrationContractError(
                f"migration {playbook.name} rides in the image undeclared "
                f"and unwired — an unwired user-content rewriter is the "
                f"v1.86 failure shape; declare AND wire it, or remove it")
    return True


def bootstrap(image_dir, studio_dir, prior_manifest=None):
    """AC7: the applier that executes is the one from the NEW image.

    Copies the image's own tropo-apply-image.py to a temp path and runs IT
    (subprocess) with apply semantics — a studio whose installed applier is
    the retired delta engine still receives new semantics. Returns the
    receipt the NEW applier wrote."""
    import shutil
    import subprocess
    import tempfile

    image_dir = Path(image_dir)
    studio_dir = Path(studio_dir)
    assert_migration_contract(image_dir)

    new_applier = image_dir / "vault" / "tools" / "tropo-apply-image.py"
    if not new_applier.is_file():
        raise ApplyFailure(
            "the image carries no applier — bootstrap requires "
            "vault/tools/tropo-apply-image.py in the new image")

    with tempfile.TemporaryDirectory(prefix="v190-bootstrap-") as staging:
        staged = Path(staging) / "tropo-apply-image.py"
        shutil.copy2(new_applier, staged)
        command = [
            sys.executable, str(staged), "apply",
            "--image", str(image_dir),
            "--studio", str(studio_dir),
        ]
        if prior_manifest:
            command += ["--prior-manifest", str(prior_manifest)]
        # The staged applier's __file__ lives in a bare temp dir, so its
        # own _TOOLS resolution cannot find lib/ — the image SHIPS the lib,
        # so put the image's tools dir on the subprocess path explicitly.
        import os
        environment = dict(os.environ)
        image_tools = str(image_dir / "vault" / "tools")
        existing = environment.get("PYTHONPATH", "")
        environment["PYTHONPATH"] = (
            image_tools + (os.pathsep + existing if existing else ""))
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=600,
            env=environment)
        if completed.returncode != 0:
            raise ApplyFailure(
                f"bootstrapped applier failed ({completed.returncode}): "
                # The end of the child's error, not its start: the last lines
                # name the operation and say where the receipt was kept.
                f"{completed.stderr.strip()[-1200:]}")
        # The receipt is the new applier's stdout (it prints exactly the
        # one JSON document, multi-line by indent).
        return json.loads(completed.stdout)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Lift-and-replace update engine: plan (writes nothing), "
                    "then apply (mechanical, backed up, over a fixed total).")
    sub = parser.add_subparsers(dest="command", required=True)
    plan_p = sub.add_parser("plan", help="compute the operation list; write nothing")
    plan_p.add_argument("--image", required=True, dest="image_dir")
    plan_p.add_argument("--studio", required=True, dest="studio_dir")
    plan_p.add_argument("--prior-manifest", default=None, dest="prior_manifest")
    apply_p = sub.add_parser("apply", help="back up, then execute the list")
    apply_p.add_argument("--image", required=True, dest="image_dir")
    apply_p.add_argument("--studio", required=True, dest="studio_dir")
    apply_p.add_argument("--prior-manifest", default=None, dest="prior_manifest")
    boot_p = sub.add_parser(
        "bootstrap", help="run the NEW image's own applier (staged)")
    boot_p.add_argument("--image", required=True, dest="image_dir")
    boot_p.add_argument("--studio", required=True, dest="studio_dir")
    boot_p.add_argument("--prior-manifest", default=None, dest="prior_manifest")
    args = parser.parse_args(argv)

    if args.command == "plan":
        result = plan(args.image_dir, args.studio_dir, args.prior_manifest)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    if args.command == "apply":
        receipt = apply(args.image_dir, args.studio_dir,
                        args.prior_manifest)
        print(json.dumps(receipt, indent=2, sort_keys=True))
        return 0
    if args.command == "bootstrap":
        receipt = bootstrap(args.image_dir, args.studio_dir,
                            args.prior_manifest)
        print(json.dumps(receipt, indent=2, sort_keys=True))
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
