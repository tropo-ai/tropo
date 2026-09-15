"""Package-entry authority and the one immutable package identity (0a0a6777 AC6-final/AC7).

Stage 6 makes one frozen digest the spine of the release:

    package zip -> package_sha256 -> four Verify receipts -> one private stage
    -> one public fire -> verified public receipt -> recoverable closure

This module owns the first link and nothing after it. It resolves who
authorised a package, hashes the final zip bytes exactly once, and describes
the `package_frozen` event that every downstream reader consults. It contains
no publisher logic, no network, and no verification vocabulary.

Three rulings from A148 (evt_a9360f18f56fe472_00000020) are load-bearing here
and are implemented literally rather than approximated:

**Identity comes from an explicit activation, never a scan.** `--activation-uid`
is required. There is no "find the single open release run" path, because an
implicit-authority resolution is precisely what produced the mount P0 that
closed this morning: a gesture that decided for itself what it was operating on
and was right until it wasn't.

**There is no omission-based legacy path.** A caller cannot opt out of the
freeze gate by leaving the argument off. v2 semantics are derived from the
resolved activation, run and snapshot -- never from a boolean the caller hands
us, which would make the gate advisory.

**The fan-in digest is one source plus an integrity check.** It is recomputed
canonically from the lock's immutable snapshot rows and compared against the
digest the lock recorded. That is not two sources of truth; it is one source
and a proof that it has not moved. Recomputing from live dev-specs would be two
sources, and is refused by construction because live state is never read here.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from lib.governed_path import is_governed_uid_shape, resolve_governed_path
from lib.journal_event import run_journal_event_type

#: The release pipeline root. A run whose pipeline is anything else is a dev
#: run, and a dev run may not authorise a release package.
RELEASE_PIPELINE_UID = "634913c2"

#: One event type, written once per release run. Named here rather than in the
#: build script so every reader imports the same string.
PACKAGE_FROZEN_EVENT = "tropo.release.package_frozen"
PACKAGE_SUPERSEDED_EVENT = "tropo.release.package_superseded"


class PackageRefusal(RuntimeError):
    """Refused before any package byte was written.

    Every refusal in this module happens BEFORE the zip exists. That ordering
    is the whole lesson of 254a360b: a gesture that writes first and validates
    afterwards turns a legitimate refusal into artefacts somebody has to reason
    about. Here, refusing costs nothing.
    """


@dataclass(frozen=True)
class ReleaseIdentity:
    """The chain a package digest is bound to, resolved from one activation."""

    activation_uid: str
    run_uid: str
    root_uid: str
    plan_uid: str
    fan_in_digest: str
    snapshot_path: Optional[Path] = None
    manifest_rows: tuple = field(default_factory=tuple)

    def binding(self) -> dict:
        """The identity fields every downstream record repeats verbatim."""
        return {
            "release_activation_uid": self.activation_uid,
            "release_pipeline_run_uid": self.run_uid,
            "activation_root_uid": self.root_uid,
            "release_plan_uid": self.plan_uid,
            "fan_in_digest": self.fan_in_digest,
        }


def event_type(event) -> str:
    """The event's type, whichever key this surface spells it with.

    Pipeline run JSONL writes `event`; the vault event streams write `type`.
    A reader that checks only one finds NOTHING on the other surface and
    reports a clean empty set — so the freeze idempotency check and the AC7
    receipt gate would both have passed by seeing no events at all, which is
    the worst possible way for a gate to succeed (A148,
    evt_a9360f18f56fe472_00000026 item 2).
    """
    return run_journal_event_type(event)


CANDIDATE_BUILT_EVENT = "tropo.release.candidate_built"
CANDIDATE_INVALIDATED_EVENT = "tropo.release.candidate_invalidated"


def candidate_built_payload(
    identity: "ReleaseIdentity",
    package_path: Path,
    candidate_sha256: str,
    version: str = "",
) -> dict:
    """The body of the one event that opens a candidate.

    dev-spec 2fae6312. Build stops emitting `package_frozen`: bytes existing is
    not the same fact as bytes being verified, and collapsing the two is what
    forced every instrument to run after the freeze it was supposed to justify.
    A candidate is bytes with an identity, nothing more.
    """
    body = dict(identity.binding())
    body.update({
        "package_path": str(package_path),
        "candidate_sha256": candidate_sha256,
    })
    if version:
        body["version"] = version
    return body


def candidate_invalidated_payload(
    run_uid: str, candidate_sha256: str, reason: str,
) -> dict:
    """Retire a candidate whose bytes changed before freeze.

    Distinct from supersession on purpose: `package_superseded` is reserved for
    replacing an already-FROZEN package, which is a public-facing act with
    receipts attached. Invalidating a candidate is the cheap, private case, and
    naming them the same would hide a pre-freeze churn inside a vocabulary that
    means something much heavier.
    """
    return {
        "release_run_uid": run_uid,
        "candidate_sha256": candidate_sha256,
        "reason": reason,
    }


def package_superseded_payload(
    run_uid: str,
    old_package_sha256: str,
    reason: str,
    new_package_sha256: Optional[str] = None,
    superseded_by: Optional[str] = None,
) -> dict:
    """Replace an already-FROZEN package, pre-public, on the record.

    The missing half. `PACKAGE_SUPERSEDED_EVENT` was declared, read by
    `active_frozen_payload`, named as the cure in two refusal messages and
    asserted in one test — and nothing in the studio could ever write one.
    v1.90.0 found it the hard way: the CHANGELOG had to be promoted after the
    freeze, the rebuild produced different bytes, and the freeze reconciliation
    refused with "needs package_superseded, not another freeze" while pointing
    at a door that did not exist.

    Note the asymmetry this must respect: `package_frozen` is matched with a
    fallback (`release_run_uid` OR the ambient run_uid), but supersession is
    matched with NO fallback — a payload missing `release_run_uid` is silently
    skipped rather than refused, so the supersession would appear to succeed
    and the stale freeze would stay active. The field is always written here.

    `reason` is required by the caller and is not decoration: this event is the
    only place the record will ever explain why the bytes people verified are
    not the bytes that shipped.

    metis-g110, 2026-08-22.
    """
    payload = {
        "release_run_uid": run_uid,
        "old_package_sha256": old_package_sha256,
        "reason": reason,
    }
    if new_package_sha256:
        payload["new_package_sha256"] = new_package_sha256
    if superseded_by:
        payload["superseded_by"] = superseded_by
    return payload


def active_candidate(events, run_uid: str) -> Optional[dict]:
    """The one live candidate for this run, after invalidations.

    Exactly one may be active. A second built without invalidating the first is
    a refusal rather than a silent replacement: receipts bind to a candidate
    digest, so two live candidates means the evidence set is ambiguous about
    which bytes it describes.
    """
    active = None
    for event in events or []:
        data = event.get("data") or {}
        kind = event_type(event)
        if str(data.get("release_run_uid") or run_uid) != run_uid:
            continue
        if kind == CANDIDATE_BUILT_EVENT:
            if active is not None:
                previous = str(active.get("candidate_sha256") or "")[:12]
                incoming = str(data.get("candidate_sha256") or "")[:12]
                if previous != incoming:
                    # refusal: priced/false-success — two live candidates stand in one run's stream, so the Verify receipts bound to the first digest are read as attesting bytes they never covered
                    raise PackageRefusal(
                        "run {} already has an active candidate {} and built {} "
                        "without invalidating it. Receipts bind to a candidate "
                        "digest, so two live candidates make the evidence set "
                        "ambiguous about which bytes it describes.".format(
                            run_uid, previous, incoming)
                    )
                continue
            active = data
        elif kind == CANDIDATE_INVALIDATED_EVENT:
            retired = str(data.get("candidate_sha256") or "")
            current = str((active or {}).get("candidate_sha256") or "")
            if not active or current != retired:
                # refusal: priced/false-success — a candidate is retired by an event naming different bytes, so the freeze tool resolves the wrong live digest and binds receipts to bytes that candidate never contained
                raise PackageRefusal(
                    "candidate invalidation names {} but the active candidate "
                    "is {}".format(retired[:12], current[:12] or "absent")
                )
            active = None
    return active


def active_frozen_payload(events, run_uid: str) -> Optional[dict]:
    """Resolve the active package after explicit pre-public supersessions."""
    active = None
    for event in events or []:
        data = event.get("data") or {}
        kind = event_type(event)
        if kind == PACKAGE_FROZEN_EVENT:
            if str(data.get("release_run_uid") or run_uid) == run_uid:
                active = data
        elif kind == PACKAGE_SUPERSEDED_EVENT:
            if str(data.get("release_run_uid") or "") != run_uid:
                continue
            old = str(data.get("old_package_sha256") or "")
            active_digest = str((active or {}).get("package_sha256") or "")
            if not active or active_digest != old:
                # refusal: priced/false-success — a supersession that matches nothing retires the wrong freeze, so the publisher ships a stale package digest while everyone reads the superseded one as replaced
                raise PackageRefusal(
                    f"package supersession names {old[:12]} but active freeze is "
                    f"{active_digest[:12]}"
                )
            active = None
    return active


def _frontmatter(path: Path) -> dict:
    """Parse a governed entry's frontmatter without importing the world.

    Deliberately small and deliberately strict: an entry that does not open
    with a frontmatter block is not a governed entry, and guessing one out of
    a body is how a resolver starts accepting things that merely look right.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        # refusal: misuse — could not read the governed entry at that path
        raise PackageRefusal(f"cannot read {path}: {exc}") from exc
    if not text.startswith("---"):
        # refusal: misuse — the named file carries no frontmatter block
        raise PackageRefusal(f"{path} has no frontmatter; it is not a governed entry")
    end = text.find("\n---", 3)
    if end < 0:
        # refusal: misuse — the frontmatter block is unterminated
        raise PackageRefusal(f"{path} has an unterminated frontmatter block")
    try:
        import yaml  # local import: this module is imported by tools that may not need yaml
        parsed = yaml.safe_load(text[3:end])
    except Exception as exc:  # noqa: BLE001 -- any parse failure is a refusal
        # refusal: misuse — the frontmatter does not parse as YAML
        raise PackageRefusal(f"{path} frontmatter does not parse: {exc}") from exc
    if not isinstance(parsed, dict):
        # refusal: misuse — the parsed frontmatter is not a mapping
        raise PackageRefusal(f"{path} frontmatter is not a mapping")
    return parsed


def resolve_release_run(
    activation_uid: Optional[str],
    files_dir: Path,
    runs_dir: Optional[Path] = None,
) -> ReleaseIdentity:
    """Resolve activation -> run -> root, or refuse. Never scans for a run.

    A148's Q1 answer, implemented as written: require the explicit activation,
    resolve the run from it, and require that all three links agree, that the
    run's pipeline is the release pipeline, and that the snapshot resolves.
    Missing, ambiguous or mismatched identity refuses before package writes.
    """
    if not activation_uid or not str(activation_uid).strip():
        # refusal: misuse — no activation uid was supplied, so there is nothing to resolve
        raise PackageRefusal(
            "package production requires --activation-uid. There is no "
            "no-activation path: a package that cannot name the release run "
            "that authorised it cannot be bound to a fan-in, a leg gate, or "
            "any receipt written afterwards (0a0a6777 AC6-final)."
        )
    activation_uid = str(activation_uid).strip()
    # accepts-both (UID_SHAPES): legacy 8-hex uids stay first-class forever;
    # every new governed mint is 12-hex composite since the Stage B flip
    # (2026-08-31). The literal 8-only regex this replaced refused a
    # freshly-minted composite activation uid as "not a governed uid".
    if not is_governed_uid_shape(activation_uid):
        # refusal: misuse — the activation argument is not a governed uid shape
        raise PackageRefusal(
            f"{activation_uid!r} is not a governed uid; refusing rather than "
            f"searching for something that resembles it"
        )

    activation_path = Path(files_dir) / f"{activation_uid}.md"
    if not activation_path.is_file():
        # refusal: misuse — the named activation file does not exist
        raise PackageRefusal(
            f"activation {activation_uid} does not resolve at {activation_path}"
        )
    activation = _frontmatter(activation_path)
    if str(activation.get("type") or "") != "activation":
        # refusal: misuse — the named entry is not an activation
        raise PackageRefusal(
            f"{activation_uid} is type {activation.get('type')!r}, not an activation"
        )

    # Field names read from what tropo-lock-release-plan.py actually renders,
    # not from the dev-side shape: the release activation carries
    # `activation_root_uid`, and the run back-references via `activation`.
    run_uid = str(activation.get("pipeline_run_uid") or "").strip()
    root_uid = str(
        activation.get("activation_root_uid")
        or activation.get("activation_root_project")
        or ""
    ).strip()
    if not run_uid:
        # refusal: misuse — the activation names no pipeline run to resolve
        raise PackageRefusal(
            f"activation {activation_uid} names no pipeline_run_uid, so there "
            f"is no run to bind this package to"
        )
    if not root_uid:
        # refusal: priced/unreconstructable-identity-or-lineage — the package and the public v2 receipt record an empty activation_root_uid, so the root project this release closed is unnameable in the permanent published record
        raise PackageRefusal(
            f"activation {activation_uid} names no activation_root_project"
        )

    run_path = Path(files_dir) / f"{run_uid}.md"
    if not run_path.is_file():
        # refusal: misuse — the named run file does not exist
        raise PackageRefusal(
            f"activation {activation_uid} names run {run_uid}, which does not "
            f"resolve at {run_path}"
        )
    run = _frontmatter(run_path)

    # ALL THREE LINKS MUST AGREE. A run that points back at a different
    # activation, or a root that belongs to another run, is not a paperwork
    # nit: it means two identities are in play and the package would bind to
    # whichever one we happened to read first.
    back_activation = str(
        run.get("activation") or run.get("activation_uid") or ""
    ).strip()
    if back_activation and back_activation != activation_uid:
        # refusal: priced/unreconstructable-identity-or-lineage — two identities are in play and the package binds to whichever record was read first, freezing into every downstream receipt a lineage claim the substrate itself contradicts
        raise PackageRefusal(
            f"identity disagreement: activation {activation_uid} names run "
            f"{run_uid}, but that run names activation {back_activation}"
        )

    pipeline = str(run.get("pipeline") or run.get("pipeline_uid") or "").strip()
    if pipeline != RELEASE_PIPELINE_UID:
        # refusal: priced/unreconstructable-identity-or-lineage — a dev run authorises a release package, so the box and its receipts become indistinguishable from pipeline-produced ones and are believed to have passed release gates that never ran
        raise PackageRefusal(
            f"run {run_uid} belongs to pipeline {pipeline or '(unset)'}, not "
            f"the release pipeline {RELEASE_PIPELINE_UID}. A dev run cannot "
            f"authorise a release package."
        )

    snapshot_path = _snapshot_for(run, run_uid, runs_dir)
    plan_uid = str(run.get("release_plan_uid") or "").strip()
    if not plan_uid:
        # refusal: misuse — the run names no release-plan to resolve
        raise PackageRefusal(
            f"run {run_uid} names no release_plan_uid; the package would have "
            f"no plan to close against"
        )

    # The fan-in digest lives on the PLAN, which is where the lock records it.
    # Reading it from the run would have been convenient and wrong: the run
    # does not carry it, and a resolver that tolerates its absence would treat
    # an unverifiable membership as an acceptable one.
    # Native locks mint readable filenames. Resolve the declared UID through
    # the existing authority, including its duplicate/containment checks.
    plan_path = resolve_governed_path(plan_uid, Path(files_dir).parent.parent,
                                     home="vault/files") or Path(files_dir) / f"{plan_uid}.md"
    if not plan_path.is_file():
        # refusal: misuse — the named release-plan file does not exist
        raise PackageRefusal(
            f"run {run_uid} names release-plan {plan_uid}, which does not "
            f"resolve at {plan_path}"
        )
    plan = _frontmatter(plan_path)
    plan_activation = str(plan.get("release_activation_uid") or "").strip()
    if plan_activation and plan_activation != activation_uid:
        # refusal: priced/unreconstructable-identity-or-lineage — the package closes against a release-plan locked by a different activation, permanently binding the public receipt to a plan this activation never authorised
        raise PackageRefusal(
            f"identity disagreement: release-plan {plan_uid} was locked by "
            f"activation {plan_activation}, not {activation_uid}"
        )
    stored_digest = str(plan.get("fan_in_digest") or "").strip()
    if not stored_digest:
        # refusal: priced/false-success — the package ships and its public v2 receipt records an empty fan_in_digest, so its membership claim rests on nothing and nobody can ever prove which dev-spec set was released
        raise PackageRefusal(
            f"release-plan {plan_uid} carries no fan_in_digest, so there is "
            f"nothing to verify the package's membership against"
        )

    return ReleaseIdentity(
        activation_uid=activation_uid,
        run_uid=run_uid,
        root_uid=root_uid,
        plan_uid=plan_uid,
        fan_in_digest=stored_digest,
        snapshot_path=snapshot_path,
    )


def _snapshot_for(run: dict, run_uid: str, runs_dir: Optional[Path]) -> Optional[Path]:
    """The run's immutable declaration snapshot, which must exist."""
    folder = str(run.get("run_folder") or "").strip()
    if runs_dir is None or not folder:
        return None
    # `run_folder` is written STUDIO-relative by tropo-lock-release-plan.py
    # ("vault/pipeline-runs/<name>"), so joining it under runs_dir doubles the
    # path. Accept either form: the bare name a caller might pass, or the
    # stored studio-relative one. Caught by driving the real resolver against a
    # fixture shaped like what the lock actually writes — the previous
    # reference run passed a bare name and never exercised this.
    tail = Path(folder).name if folder.startswith("vault/") else folder
    path = Path(runs_dir) / tail / "declaration-snapshot.json"
    if not path.is_file():
        # refusal: warn — unpriced: nothing in the build or publish path reads identity.snapshot_path, the two sibling branches above return the same missing-snapshot end state silently, and the zip is identical either way
        raise PackageRefusal(
            f"run {run_uid} declares run_folder {folder} but its immutable "
            f"snapshot does not resolve at {path}; a package cannot be frozen "
            f"against a contract that is not there"
        )
    return path


def verify_fan_in_digest(identity: ReleaseIdentity, manifest_rows) -> str:
    """Recompute the digest canonically and prove it has not moved.

    A148's Q5 answer. The rows come from the lock's immutable manifest, never
    from live dev-specs -- this function cannot read live state, which is the
    structural reason it cannot become a second source of truth. What it adds
    is an integrity check: if the recomputation disagrees with what the lock
    recorded, something has edited the manifest since, and the package refuses
    rather than freezing against a membership nobody approved.
    """
    from lib import fan_in  # local import keeps this module's surface small

    rows = [fan_in.validate_row(row) if isinstance(row, dict) else row
            for row in manifest_rows]
    recomputed = fan_in.manifest_digest(rows)
    if recomputed != identity.fan_in_digest:
        # refusal: priced/false-success — the locked manifest moved after the lock and the package ships a dev-spec set nobody approved while its recorded digest still asserts the approved one
        raise PackageRefusal(
            f"fan-in digest mismatch for run {identity.run_uid}: the lock "
            f"recorded {identity.fan_in_digest[:12]} and the manifest now "
            f"computes {recomputed[:12]}. The membership changed after the "
            f"lock, so this package would ship a set nobody approved."
        )
    return recomputed


def hash_final_zip(zip_path: Path) -> str:
    """SHA-256 of the final zip bytes, read once, in chunks.

    THE BYTES THAT SHIP ARE THE BYTES WE HASH. Not the build directory, not a
    caller-supplied value, not a re-zip. Every AC7 instrument later identifies
    its subject by this digest, so a digest taken from anything other than the
    artefact makes all four of them describe something that was never released.
    """
    path = Path(zip_path)
    if not path.is_file():
        # refusal: misuse — there is no zip at that path to hash
        raise PackageRefusal(f"no package to hash at {path}")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_frozen_payload(
    identity: ReleaseIdentity,
    package_path: Path,
    package_sha256: str,
    version: str = "",
) -> dict:
    """The one event body every downstream reader consults."""
    body = dict(identity.binding())
    body.update({
        "package_path": str(package_path),
        "package_sha256": package_sha256,
    })
    if version:
        body["version"] = version
    return body


def reconcile_existing_freeze(
    existing: Optional[dict],
    package_sha256: str,
    run_uid: str,
) -> bool:
    """Decide whether this freeze is an idempotent retry or a contradiction.

    Returns True when the caller should emit a fresh `package_frozen`, False
    when an identical one already exists and re-emitting would be a duplicate.

    Same run and same bytes is a retry -- builds get interrupted, and making
    the operator hand-clean state before retrying is how people learn to
    delete evidence. Same run and DIFFERENT bytes is the dangerous case and
    refuses: two digests for one release run means the receipts written before
    this moment describe an artefact that is no longer the one shipping.
    """
    if not existing:
        return True
    recorded = str(existing.get("package_sha256") or "").strip()
    if not recorded:
        # refusal: misuse — the existing freeze event records no digest to compare against
        raise PackageRefusal(
            f"run {run_uid} already carries a package_frozen event with no "
            f"digest; refusing to guess whether this build supersedes it"
        )
    if recorded == package_sha256:
        return False
    # refusal: priced/false-success — one release run carries two package identities, so every receipt already written against the first digest is read as attesting the bytes this build replaced
    raise PackageRefusal(
        f"run {run_uid} was already frozen at {recorded[:12]} and this build "
        f"produced {package_sha256[:12]}. One release run has one package "
        f"identity: any receipt already written against {recorded[:12]} "
        f"describes an artefact this build would replace."
    )
