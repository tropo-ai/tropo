#!/usr/bin/env python3
"""
---
uid: a1b8c2d4
title: build-release — Tool
name: build-release
type: tool
status: active
owner: argus
domain: Build a Tropo-OS release from the Argo vault — versioned folder, manifest, index, ship artifacts.
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-build-release.py --bump <patch|feature|release> [--dry-run] [--force]
script_path: vault/tools/tropo-build-release.py
input:
  type: object
  required:
  - bump
  properties:
    bump:
      type: string
      enum:
      - patch
      - feature
      - release
    dry-run:
      type: boolean
    force:
      type: boolean
      description: Bypass overwrite guard
output:
  type: object
  properties:
    verdict:
      type: string
      enum:
      - pass
      - version-conflict
      - validator-failed
      - fail
    version:
      type: string
    output_dir:
      type: string
destructive: true
audit_required: false
writes_scope:
- releases/**
- .tropo/version.md
governance_category: lifecycle
description: 'The MECHANICAL layer of the build-release playbook. Reads vault index for extraction_scope: ship entries + .tropo/ kernel directory, produces a versioned release folder with file copying, version bumping, manifest generation, index building. Does NOT handle release notes, cold-boot testing, or verification (those are the REASONING layer). Step 0 + Step 0b pre-flight gates run validators before any extract work begins. Overwrite guard refuses to overwrite a stale output directory; --force bypasses (for retries). Composes-with the dev-pipeline activation flow.'
domain_tags:
- build
- release
- ship-pipeline
- version-bump
- manifest
- mechanical-layer
trigger_description: Reach for this when executing Stream I (build + ship) of any dev-pipeline cycle. Run with --bump patch (e.g., v1.13.x → v1.14.0 isn't patch — that's feature; v1.14.0 → v1.14.1 IS patch), --bump feature (v1.14.0 → v1.15.0), or --bump release (v1.14.0 → v2.0.0). Step 0 + Step 0b pre-flight gates run validators automatically and refuse to build on validator failures. Use --dry-run to preview the build without writing. Use --force only on retries after fixing the conflict that triggered the overwrite guard.
created: 2026-05-09
created_by: argus-a53
modified: 2026-05-09
modified_by: argus-a53
governed_by: d5e1b4a3
capsule_version: '2.5'
schema_version: 2
extraction_scope: ship
member_of:
- 8dd772a0
tags:
- tool
- cli
- build
- release
- ship-pipeline
- mechanical-layer
- v1.15-stream-b
subsystem_hub:
- 8dd772a0
---
"""

"""
Build a Tropo-OS release from the Argo vault.

Reads the vault index for scope:ship entries and the .tropo/ kernel directory.
Produces a versioned release folder with the complete tropo-os product.

This is the MECHANICAL layer of the build-release playbook.
It handles: file copying, version bumping, manifest generation, index building.
It does NOT handle: release notes, cold-boot testing, verification (those are the REASONING layer).

Usage:
    python3 .tropo/scripts/build-release.py --bump <patch|feature|release> [--dry-run] [--force]

Example:
    python3 .tropo/scripts/build-release.py --bump patch
    python3 .tropo/scripts/build-release.py --bump feature --dry-run
    python3 .tropo/scripts/build-release.py --bump patch --force   # bypass overwrite guard

Overwrite guard (added 2026-05-01 by vela-v37 per Stream 2 task `87e3b4d6`):
    Before creating the build + testing output directories, the script checks if
    they already exist. If they do AND their internal version.md disagrees with
    the build target version, the script REFUSES to overwrite (exit 2) and
    prints a recovery hint. Catches the V36 2026-04-30 retrospective scenario:
    `--bump patch` from stale source version.md, output directory already
    exists with prior real content, blind overwrite. Use `--force` to bypass
    the guard for legitimate overwrite cases (re-build after intentional source
    change). DRY_RUN bypasses the guard (no actual overwrite occurs).
"""

import json
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import yaml  # vendor-ref manifest generation (S1, v1.80 re-build) — AST-walk frontmatter


def _load_tropo_roots():
    """Load the production-owned roots module outside either ``lib`` package."""
    roots_path = Path(__file__).resolve().with_name("lib") / "tropo_roots.py"
    spec = importlib.util.spec_from_file_location("_tropo_tools_roots", roots_path)
    if spec is None or spec.loader is None:
        # refusal: misuse — could not load the tropo_roots helper
        raise ImportError("tropo_roots helper could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tropo_roots = _load_tropo_roots()

# ─── lib/ship_extract/ engine (v1.43.0 Stream C — substrate UID c47b9d82) ───
# Adds the scripts directory to sys.path so `from lib.ship_extract import ...` resolves
# regardless of how build-release.py is invoked (cwd-independent).
# v1.56 Lane S: script relocated to vault/tools/; lib/ imports from .tropo/scripts/
_SCRIPTS_DIR = str(tropo_roots.STUDIO_ROOT / '.tropo' / 'scripts')
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
from lib.ship_extract import (
    read_manifest_root_uid as _engine_read_manifest_root_uid,
    load_manifest_entries as _engine_load_manifest_entries,
    resolve_source_path as _engine_resolve_source_path,
    should_exclude_kernel as _engine_should_exclude_kernel,
    is_generated_bytecode,
    prune_bytecode,
    validate_manifest_basic as _engine_validate_manifest_basic,
    sha256_file as _engine_sha256_file,
    copy_file as _engine_copy_file,
)
# Pipeline Activation Key gate (dev-spec 2ffdd9d6, brief f8cda3dd) — build + ship
# refuse without a runtime-minted, unforgeable fingerprint of a legitimate pipeline-run.
from lib.release_authorization import require_release_authorization, ReleaseAuthorizationError, attested_build_authorization, check_changelog

# Per-studio state exclusion (velocity item 8). Loaded by path from
# vault/tools/lib/ rather than the .tropo/scripts/lib namespace imported above,
# because those are two different `lib` packages and this rule belongs with the
# vault tooling that also consumes it.
import importlib.util as _psx_util
_psx_spec = _psx_util.spec_from_file_location(
    "tropo_package_state_exclusions",
    Path(__file__).resolve().with_name("lib") / "package_state_exclusions.py",
)
if _psx_spec is None or _psx_spec.loader is None:
    # refusal: misuse — could not load the package_state_exclusions helper
    raise ImportError("package_state_exclusions helper could not be loaded")
package_state_exclusions = _psx_util.module_from_spec(_psx_spec)
_psx_spec.loader.exec_module(package_state_exclusions)


def _load_vault_lib(module_name, file_name):
    """Load a vault/tools/lib module by path.

    Same reason package_state_exclusions is loaded this way: `lib` above is
    `.tropo/scripts/lib`, a different package. Importing `lib.release_package`
    would silently resolve to the wrong namespace or fail, depending on path
    order, which is worse than being explicit.
    """
    spec = _psx_util.spec_from_file_location(
        module_name, Path(__file__).resolve().with_name("lib") / file_name)
    if spec is None or spec.loader is None:
        # refusal: misuse — could not load a vault/tools/lib module
        raise ImportError(f"{file_name} could not be loaded")
    module = _psx_util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


# Stage-6 AC6-final: package-entry authority and the release-leg wait. Both are
# consulted before the zip exists.
#: This script's own registered identity. package_frozen is authored by the
#: TOOL, not by whichever executive invoked it (A148 blocker 2).
BUILD_TOOL_UID = "a1b8c2d4"
BUILD_TOOL_SOURCE = "/tools/build-release"

#: The release-pipeline leaf this tool executes (v1.92 Stream 1, AC2).
#: This declaration is the whole point of AC2 in one line. This file carries 28
#: step functions in its own numbering (3a-3j, 8b, 9b-9d, 10_1, 10_2, 10b, 0_5,
#: phase0) and referenced 634913c2 or any of its step uids ZERO times — the
#: layer that DOES the release had no idea the pipeline governing it existed,
#: and a human stood in that gap telling the runtime what had happened. One
#: leaf, because the twenty-eight internal steps are this tool's business;
#: `produce-release-folder` is what the PIPELINE asked for.
PIPELINE_BINDINGS = (
    {
        "step_uid": "8654900a",
        "kind": "tool",
        "entry": "tropo-build-release.py:main",
        "description": "produce the release folder and the .zip artifact",
    },
)

release_package = _load_vault_lib("tropo_release_package", "release_package.py")
release_legs = _load_vault_lib("tropo_release_legs", "release_legs.py")
release_bindings = _load_vault_lib("tropo_release_bindings", "release_bindings.py")
# F1 step 5b: the package authority reads which legs this release waits on from
# the run's VERIFIED claim-policy binding, the same answer the engine's wait step reads.
release_applicability = _load_vault_lib("tropo_release_applicability", "release_applicability.py")
# accepts-both (UID_SHAPES): the shared governed-uid shape authority, needed by
# the forward-target guard, the vendor-ref manifest builder, and the cascade-
# pipelines-retired gate below — all three carried local 8-hex-only literals
# that reject a valid Stage B 12-hex uid.
_governed_path = _load_vault_lib("tropo_governed_path", "governed_path.py")
is_governed_uid_shape = _governed_path.is_governed_uid_shape
UID_HEX_PATTERN = _governed_path.UID_HEX_PATTERN
# The one reader of a tool's docstring frontmatter, every fence shape (the AST's module
# docstring): Step 10.0 reads .py records through it, never a second parser (argus-a203's
# round-2 re-gate, lens A: a parser that needed the quotes alone on line 1 read 105 of 114).
_tool_frontmatter = _load_vault_lib("tropo_python_tool_frontmatter", "python_tool_frontmatter.py")
# f015064996f3: the private scope's two spellings (`private`, `argo-private`), defined once.
# Standard library only, so Step 10.0 reads the set without lib/segment's third-party imports.
_private_scope = _load_vault_lib("tropo_private_scope", "private_scope.py")


def _step_refusal_text(step_uid, message, harm=None):
    """A refusal message that names the pipeline step it belongs to.

    AC2's second half: "a refusal names the pipeline step it belongs to, not
    only the script that raised it." `StepRefusal` was declared with the
    contract and then wired to NOTHING — an independent adversarial pass
    measured zero production call sites, so AC2's refusal test raised the class
    inside its own body and asserted the string it had just constructed. Green
    over an absent mechanism, in the tests written to prevent exactly that.

    This renders through `StepRefusal` and hands the text to the exception type
    the caller already raises. Composing rather than replacing is deliberate:
    `PackageRefusal` is caught by name in `main`, and swapping the type to
    satisfy a criterion would change control flow in the release build to make
    a test pass.
    """
    names = release_bindings.leaf_names(tropo_roots.STUDIO_ROOT)
    return release_bindings.StepRefusal(
        step_uid, message, harm=harm, step_name=names.get(step_uid)
    ).rendered()

# ─── Configuration ───────────────────────────────────────────────────────────

INDEX_PATH = os.path.join(tropo_roots.VAULT_DIR, '00-index.jsonl')
VERSION_PATH = os.path.join(tropo_roots.STUDIO_ROOT, '.tropo', 'version.md')
# RELEASES_DIR sits OUTSIDE the platform repo entirely — releases are product artifacts,
# not source-repo content. Convention: sibling to the platform repo at <dev-root>/tropo-releases/.
# Path migration history: argo-os/releases/ → tropo-ai/releases/ (2026-05-11 partial move) →
# /tropo-releases/ (2026-05-18 outside-repo final per Mike-V47 directive — eliminates copy step
# for release-cold-boot-walk + clean separation of source vs product artifact).

# Directories and files copied by convention (not through the Vault)
KERNEL_DIR = os.path.join(tropo_roots.STUDIO_ROOT, '.tropo')

# Manifest-driven build (v1.12.1 MVP Phase E) — replaces legacy parallel-mirror handling
# (ROOT_FILES list + SKELETON_DIRS constant + load-vault-ship-files function +
# step_5/5b/6's parallel-mirror fallbacks) with a graph walk over ship-artifact
# entries rooted at the Tropo Release Structure project.
#
# Architecture: ship-artifact.capsule v1.1.4 (UID eeb59ddf) defines the contract;
# Build-Release Pipeline arch-spec v1.0 (UID 747c33c9) defines the pipeline.
# v1.12.1 implements MVP Phase E (Phases 0/1-basic/3/6); full spec compliance
# (Phase 2 orphan-zombie scanner, Phase 4 cleanup engine, Phase 5 link checker,
# 23-check validator, deterministic zip mode, build lock) deferred to v1.12.2/v1.13.

SHIP_ARTIFACT_CAPSULE_PATH = os.path.join(tropo_roots.VAULT_DIR, 'capsules', 'tropo-ship-artifact.capsule.md')  # ADR-045: moved from .tropo/capsules/ (v1.21.0)

# Files to EXCLUDE from the kernel copy (argo-private scripts, migration
# playbooks specific to pre-v1.1 internal transitions, etc.)
# The `migrations/` folder itself stays — the concept is preserved for future
# version transitions — but specific pre-release migration playbooks are not
# shipped to external users. These exclusions are mirrored as ship-artifact
# entries with `source_mode: skip` (UIDs: 0a3aba36, e2ab6063, 5bf88693, 6a559168,
# 72fdd2e3, daf0d9f9, 98528ee9). Kept here as a defensive belt-and-suspenders
# check during the v1.12.1 transition; v1.12.2 evaluates removing this constant
# once manifest-driven exclusions are validated as fully equivalent.
KERNEL_EXCLUDE_PATTERNS = [
    'register-kernel.py',                    # migration-specific, not product
    'build-release.py',                      # v1.5: Argo-only release builder; users don't build Tropo releases from their own vault
    'migrate-file-status.playbook.md',       # pre-v1.1 internal migration
    'migrate-index-format.playbook.md',      # pre-v1.1 internal migration
    'v030-founding-citizens.playbook.md',    # v0.2 → v0.3 — no v0.x users
    'v030-generate-capsule.playbook.md',     # v0.2 → v0.3 — no v0.x users
    'v030-replace-agents.playbook.md',       # v0.2 → v0.3 — no v0.x users
    'boot-digest.md',                        # v1.74: excluded from ship, per-studio derivation only
    'boot-fast-path.md',                     # v1.74: excluded from ship, per-studio derivation only
    'boot-digest.history.md',                # 2026-09-04 (f0153984a89f item 3): the derivations' history siblings follow them out of the box
    'boot-fast-path.history.md',
    'event-streams-v2.enabled',              # v1.86 punch-list item 6 (51dc85ef), talos-t40 2026-08-08.
                                              # Argo's v2-cutover marker, and shipping it BLOCKS the box.
                                              # load_cutover_marker treats presence as an authenticated
                                              # local contract: it demands three evidence UIDs that are
                                              # hardcoded to Argo entries (f15a9b85, 5a195c76, de9ac53c),
                                              # none of which ship, so verification fails and EVERY v2
                                              # emit refuses crew-wide. It also leaks Argo's baseline
                                              # commit and a 6,678-row ledger count into the customer box.
                                              # Absence is the designed state, not a gap: the loader
                                              # returns None ("legacy mode") and the validator prints
                                              # "pre-cutover studio". Shipping nothing lets the box emit;
                                              # shipping the marker, or a disabled one, does not —
                                              # `enabled` must be exactly True or the loader raises, so
                                              # there is no such thing as a ship-disabled marker.
                                              # A future release ships a properly box-derived cutover.
                                              # Same shape as the two entries below.
    'studio-identity.md',                    # Release Coupling (fbe50871), routed via Metis F-2
                                              # (event 00006331): the moment argo-os mints its own
                                              # identity (mint-id.py --kind studio), a box shipping
                                              # this file ships OUR identity — customer genesis
                                              # becomes a silent no-op (mint is idempotent by design).
                                              # A trap, not yet a live defect (argo-os has not run
                                              # --kind studio as of this fix).
]

DRY_RUN = '--dry-run' in sys.argv
FORCE = '--force' in sys.argv   # added 2026-05-01 (vela-v37, Stream 2 task 87e3b4d6) — bypasses overwrite guard
OFFLINE = '--offline' in sys.argv   # Release Coupling (fbe50871): pre-flight carve-out — an
                                    # internal build must never be hostage to a GitHub outage.


# ─── Publish-State Pre-Flight (Release Coupling, fbe50871, Step 0.5) ────────

def step_0_5_publish_state_preflight():
    """Step 0.5 — publish-state pre-flight (Release Coupling, fbe50871).

    Discriminates, offline-safe:
      - internal-ahead (the normal case — we're about to build the next version):
        INFO, proceed.
      - remote-ahead anomaly (something is published that this studio doesn't know
        about): refuse, naming it — this is not a normal state to build over.
      - unreachable: refuse UNLESS --offline, in which case proceed with
        publish_state recorded UNKNOWN in build provenance (never silently
        'assume in sync' — the honesty is in the recorded value, not the refusal).
      - broken/missing version.md: exit 2, never treated as 'drift' (a version we
        can't even read is not comparable to anything).
      - in-sync: INFO, proceed (this build is re-producing an already-published
        version — legitimate for --target retries).

    Returns a dict {"publish_state": ..., ...} recorded into build provenance;
    never raises — either returns normally (proceed) or calls sys.exit itself.
    """
    print('Step 0.5 — Publish-state pre-flight:')
    checker = os.path.join(tropo_roots.VAULT_DIR, 'tools', 'tropo-check-publish-state.py')
    if not os.path.exists(checker):
        print(f'  ⚠ {checker} not found — pre-flight skipped (non-blocking; tool missing).')
        return {"publish_state": "UNKNOWN", "reason": "checker tool not found"}
    try:
        result = subprocess.run(['python3', checker, '--json'],
                                 capture_output=True, text=True, timeout=30)
        state = json.loads(result.stdout)
    except Exception as e:
        print(f'  ⚠ Could not run/parse check-publish-state: {e}')
        if not OFFLINE:
            print('  ✗ Build REFUSED — publish-state pre-flight failed and --offline not passed.',
                  file=sys.stderr)
            print('    Pass --offline to proceed anyway (recorded honestly as UNKNOWN).',
                  file=sys.stderr)
            _record_build_refusal('dependency-missing', 'environment', 'non-retryable')
            # refusal: warn — unpriced: the --offline branch already proceeds recording UNKNOWN, and the zip is byte-identical either way
            sys.exit(2)
        print('  --offline: proceeding, publish_state recorded UNKNOWN.')
        return {"publish_state": "UNKNOWN", "reason": str(e)}

    status = state.get("status")
    if status == "unknown_version":
        print('  ✗ Build REFUSED — .tropo/version.md is missing or unparseable.', file=sys.stderr)
        print('    This is never treated as drift — fix version.md, then re-run.', file=sys.stderr)
        # AC3: this is unreadable INPUT, not a decision about the release, and
        # the message one line up already says it is retryable. It recorded
        # `refused`/`non-retryable` until 2026-08-25 — a verdict nobody reached.
        _record_build_failure('dependency-missing', 'environment', 'retryable')
        # refusal: misuse — .tropo/version.md is missing or unparseable — unreadable input, not a verdict
        sys.exit(2)
    if status == "unreachable":
        if not OFFLINE:
            print(f'  ✗ Build REFUSED — could not reach the publish-state remote: '
                  f'{state.get("error", "")[:200]}', file=sys.stderr)
            print('    Pass --offline to proceed anyway (recorded honestly as UNKNOWN).',
                  file=sys.stderr)
            # refusal: warn — unpriced: an unresolvable network read, and the adjacent --offline path already proceeds honestly
            sys.exit(2)
        print(f'  --offline: remote unreachable ({state.get("error", "")[:150]}), '
              f'proceeding with publish_state recorded UNKNOWN.')
        return {"publish_state": "UNKNOWN", "reason": state.get("error")}
    if status == "remote_ahead_anomaly":
        print(f'  ✗ Build REFUSED — ANOMALY: published v{state.get("latest_published")} is AHEAD of '
              f'internal v{state.get("internal_version")}. Investigate before building over this.',
              file=sys.stderr)
        # refusal: warn — unpriced: version status drift, byte-identical artifact; the outward harm is priced in tropo-publish-release.py
        sys.exit(1)
    if status == "internal_ahead":
        print(f'  ✓ internal v{state.get("internal_version")} ahead of published '
              f'v{state.get("latest_published") or "(none)"} — normal pre-publish state, proceeding.')
        return {
            "publish_state": "STAGED_OR_UNPUBLISHED",
            "internal_version": state.get("internal_version"),
            "latest_published": state.get("latest_published"),
        }
    if status == "in_sync":
        print(f'  ✓ internal v{state.get("internal_version")} already published — '
              f'proceeding (re-produce/retry build).')
        return {
            "publish_state": "LIVE",
            "internal_version": state.get("internal_version"),
            "latest_published": state.get("latest_published"),
        }
    print(f'  ⚠ Unrecognized publish-state status {status!r} — treating as UNKNOWN, proceeding.')
    return {"publish_state": "UNKNOWN", "reason": f"unrecognized status {status!r}"}


def target_publish_state_provenance(preflight: dict, target_version: str) -> dict:
    """Classify the target artifact, not merely the current studio version.

    The publish-state checker compares the current internal version to the
    remote. With ``--target`` the artifact may be newer than both even when
    that comparison reports ``in_sync``. Recording that inherited LIVE result
    against the new target would falsely claim a private build is published.
    """
    result = dict(preflight)
    latest = result.get("latest_published")
    if not latest or result.get("publish_state") == "UNKNOWN":
        return result
    target_key = tuple(int(part) for part in target_version.split("."))
    latest_key = tuple(int(part) for part in str(latest).split("."))
    result["preflight_publish_state"] = result.get("publish_state")
    if target_key > latest_key:
        result["publish_state"] = "STAGED_OR_UNPUBLISHED"
    elif target_key == latest_key:
        result["publish_state"] = "LIVE"
    else:
        result["publish_state"] = "HISTORICAL"
    return result


# ─── Version Management ─────────────────────────────────────────────────────

def read_current_version(version_path):
    """Read the current version from .tropo/version.md frontmatter."""
    with open(version_path, 'r') as f:
        content = f.read()
    match = re.search(r'version:\s*["\']?(\d+\.\d+\.\d+)', content)
    if match:
        return match.group(1)
    # Fallback: look for a version pattern anywhere
    match = re.search(r'(\d+\.\d+\.\d+)', content)
    if match:
        return match.group(1)
    return '0.0.0'


def bump_version(current, bump_type):
    """Apply semver bump."""
    parts = current.split('.')
    major, minor, patch = int(parts[0]), int(parts[1]), int(parts[2])
    if bump_type == 'release':
        return f'{major + 1}.0.0'
    elif bump_type == 'feature':
        return f'{major}.{minor + 1}.0'
    elif bump_type == 'patch':
        return f'{major}.{minor}.{patch + 1}'
    else:
        # refusal: misuse — bump_type is not one of release/feature/patch
        raise ValueError(f'Unknown bump type: {bump_type}')


# ─── Index Reading ───────────────────────────────────────────────────────────

# ─── Ship exclusions: entries the RECIPIENT mints, rather than receives ──────
#
# WHY TWO UIDs ARE DENIED BESIDE A POSITIVE FILTER (read this before "fixing" it
# back). These two entries are the customer's OWN vault identity — not Argo
# content, and not template content either. Shipping Argo's copies hands every
# customer the same two UIDs, so the vault entity a studio boots on is a
# stranger's row that collided across every install. They are instead MINTED
# LOCALLY in the recipient's box at its first index rebuild, which gives each
# studio its own vault entity and its own inbox project, with fresh UIDs.
#
# They still carry `extraction_scope: ship` in the source index, and that is
# deliberate — release-owner ruled (metis-g114, terminal): changing their
# extraction_scope was EXPLICITLY RULED OUT. The vault-entity singleton check
# keys off scope, and every other available value is a semantic lie about what
# these rows are. So the denial lives here, at the single chokepoint both
# tropo-build-release.py and tropo-build-candidate-box.py inherit, where it can
# be named in full instead of encoded as a scope value that means something else.
#
# Removing an entry from this map means the box ships Argo's copy again AND the
# recipient's first rebuild mints a second one — a duplicate, not a fix.
SHIP_EXCLUDED_MINTED_LOCALLY = {
    '7c3a8e91': 'vault-entity "Your Tropo Vault" — minted per-studio at first index rebuild',
    '2d5f9b04': 'inbox project "01-studio-inbox" — minted per-studio at first index rebuild',
}


def load_ship_entries(index_path):
    """Load all entries tagged for release: extraction_scope: ship.

    v1.12.1 amendment: dropped backward-compat fallback for the deprecated
    extraction_scope value (V35 deprecated the legacy value 2026-04-28; v1.10
    enforcement at STRICT mode 2026-05-07 catches stale values; 13-day grace
    period elapsed). Vaults using the deprecated value will not have entries
    extracted; surface via validator.

    Original fix: 2026-04-28 by vela-v36 — surfaced during v1.4 ship-zip
    pre-flight when this function returned 0 entries because all 157 ship-tagged
    vault entries carried the canonical extraction_scope value.

    v1.25.0 note: this function is a positive-filter (opt-in to 'ship'); the
    new `extraction_scope: external` value introduced for vault projections of
    imported user content (per Import Primitive Architecture Specification
    [vault/files/2b49ba79.md] §C.7) is automatically excluded from ship builds
    by virtue of not matching 'ship'. No code change needed; documented for
    clarity.

    v1.93 amendment: the positive filter now has exactly two named exceptions —
    see SHIP_EXCLUDED_MINTED_LOCALLY above for why they are denied here rather
    than by extraction_scope, and why removing them from that map is a
    regression rather than a cleanup.
    """
    entries = []
    excluded = []
    with open(index_path, 'r') as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            scope = row.get('extraction_scope')
            if scope == 'ship':
                uid = row.get('uid')
                if uid in SHIP_EXCLUDED_MINTED_LOCALLY:
                    excluded.append(uid)
                    continue
                entries.append(row)
    for uid in sorted(set(excluded)):
        print(f'  Ship exclusion: {uid} withheld — {SHIP_EXCLUDED_MINTED_LOCALLY[uid]}')
    return entries


# v1.43.0 Stream C refactor: function definitions moved to lib/ship_extract/.
# Thin wrappers preserve existing call signatures while delegating to the shared engine.

resolve_source_path = _engine_resolve_source_path  # signature unchanged
sha256_file = _engine_sha256_file  # signature unchanged
# ─── The ship-verdict chokepoint (v1.94 Stream 5 / B-1, dev-spec 91d951f4) ───
#
# ONE gate, not four hooks. AC1 names four channels that put files in the box -- the
# manifest walk, the scope copy, the six wholesale emitters, and every bare copy_file
# call in main(). Every one of them funnels through copy_file, so the verdict is applied
# HERE and the four channels are covered by construction. That is deliberately stronger
# than hooking each channel: four hooks are four things that must each be correct and
# that a fifth channel can be added beside, while one chokepoint makes "a file entered
# the box without a verdict" unrepresentable.
#
# It only works if nothing bypasses it, so that is a measured claim rather than a hope:
# step_7_create_vault_skeleton used shutil.copytree directly (one of the six wholesale
# emitters, ~19 files, no per-file hook at all) and was converted to walk through
# copy_file as part of this change. test_ship_manifest.NoCopyBypass asserts at source
# level that no new bypass appears.

from lib.ship_verdict import (          # noqa: E402
    build_resolver as _build_verdict_resolver,
    Census as _ShipCensus,
    normalize as _verdict_normalize,
    SHADOW as _V_SHADOW,
    GENERATED as _V_GENERATED,
)

# Populated by init_ship_verdicts() at build start. None means the gate is not armed --
# which is legal for callers that are not building a release box (the candidate-box
# builder and the tests import this module), and is reported rather than assumed.
SHIP_RESOLVER = None
SHIP_CENSUS = None
#: What each packed governed record's SOURCE states as its extraction_scope, keyed by box
#: path and filled at the copy_file chokepoint (f0156dcd2699 What to Do 5). Read by
#: refuse_private_records_packed at Step 10. None means the gate is not armed, as above.
PACKED_SCOPES = None
#: The packed files Step 10.0 did NOT judge by their own scope, because each is a visible mint
#: companion (f015e126ac0f): box path -> source path. Set where PACKED_SCOPES is.
PACKED_COMPANIONS = None
#: Per source root, for this build: (classifier, companion index, why the registry could not be
#: loaded). Emptied whenever the gate is armed, so no build or test reads another's registry.
_COMPANION_INDEXES = {}


def init_ship_verdicts(vault_root, index_path=None, resolver=None):
    """Arm the verdict gate for this build. Returns (resolver, census).

    `resolver` is a ShipVerdictResolver the caller already built — the release-folder
    program builds one from the COMMIT's rows (task f015063bf33c), so no index file needs
    to exist for the gate to be armed. Absent it, the resolver is built from the index
    exactly as before. An unarmed gate ships everything, which is why this seam is explicit.
    """
    global SHIP_RESOLVER, SHIP_CENSUS, PACKED_SCOPES, PACKED_COMPANIONS, _COMPANION_INDEXES
    SHIP_RESOLVER = resolver if resolver is not None else _build_verdict_resolver(
        vault_root, index_path)
    SHIP_CENSUS = _ShipCensus()
    PACKED_SCOPES = {}
    PACKED_COMPANIONS, _COMPANION_INDEXES = {}, {}
    print(f'  Ship verdicts armed: {SHIP_RESOLVER.file_rule_count} file rules, '
          f'{SHIP_RESOLVER.folder_rule_count} folder rules')
    return SHIP_RESOLVER, SHIP_CENSUS


#: The assembly's source root, passed explicitly or defaulted to this Studio.
#:
#: Dev-spec f01509d2252a, activation f01593a569d5, design ruled by Argus A182: additive
#: keyword parameters with defaults equal to today's behaviour, threaded down the
#: emit_box path only. The release-folder program assembles from a `git archive` export,
#: so every step that resolves a source path must resolve it against the EXPORT and not
#: against whichever Studio the tool happens to be running in.
#:
#: NO MODULE-LEVEL FALLBACK, deliberately. A first draft carried a global that any
#: un-threaded site would quietly fall back to, which reads as "the refactor is complete"
#: while a missed step still reads the Studio — a silent default in a change whose whole
#: risk is a step nobody noticed. With the parameter alone, a site I failed to thread
#: keeps reading `tropo_roots.STUDIO_ROOT` in plain sight, greppable, and the old-box
#: versus new-box judge can catch it. A miss should look like a miss.
def assembly_source_tree(explicit=None):
    """The root an assembly step resolves its sources against."""
    return str(explicit) if explicit else str(tropo_roots.STUDIO_ROOT)


def assembly_vault_dir(source_tree=None):
    """`<source tree>/vault`, resolved at call time rather than at import."""
    return os.path.join(assembly_source_tree(source_tree), 'vault')


def assembly_kernel_dir(source_tree=None):
    """`<source tree>/.tropo`, resolved at call time rather than at import.

    The module-level KERNEL_DIR is bound to this Studio when the module loads, and
    copy_file's own refusal names it as the classic cause of a box built from the wrong
    tree: a fixture once patched tropo_roots.STUDIO_ROOT but not this constant, and the
    kernel channel copied the REAL studio's .tropo into a fixture box while the census
    reported the whole channel as correctly default-denied. The constant stays for the
    callers that import it; the assembly path asks this instead.
    """
    return os.path.join(assembly_source_tree(source_tree), '.tropo')


def assembly_version_path(source_tree=None):
    """`<source tree>/.tropo/version.md`, resolved at call time."""
    return os.path.join(assembly_source_tree(source_tree), '.tropo', 'version.md')


def assembly_ship_artifact_capsule_path(source_tree=None):
    """The ship-artifact capsule inside the tree being assembled."""
    return os.path.join(assembly_source_tree(source_tree), 'vault', 'capsules',
                        'tropo-ship-artifact.capsule.md')


def copy_file(src, dst, dry_run=False, verdict_exempt=None, source_tree=None):
    """Copy one file into the box, if and only if its verdict says so.

    verdict_exempt: a reason string for a path the build GENERATED rather than copied
    from a source. Named, never silent -- it lands in the census as GENERATED.
    """
    if SHIP_RESOLVER is None:
        # Gate not armed (candidate-box builder, unit tests). Copy as before; the
        # release path always arms it, and a test asserts the release path does.
        return _engine_copy_file(src, dst, dry_run)

    root = assembly_source_tree(source_tree)
    rel = os.path.relpath(str(src), root)
    if rel.startswith('..'):
        # LOUD, never silent. A source outside the Studio root cannot be addressed by
        # any rule -- every manifest key and every ship-artifact canonical_source is
        # studio-relative -- so it would normalize into a nonsense key, match nothing,
        # resolve UNRULED, and be silently denied. That failure looks exactly like a
        # correct default-deny in the census, which is the worst possible disguise for
        # a build-integrity bug.
        #
        # Found by test_ship_manifest's own fixture: it patched tropo_roots.STUDIO_ROOT
        # but not the import-time KERNEL_DIR constant, so the kernel channel copied the
        # REAL studio's .tropo into a fixture box. The census filled with keys like
        # 'Users/maz/git/.../.tropo/toolbelt.md' and quietly denied the whole channel.
        # refusal: priced/false-success — the alternative is a box silently missing an
        # entire channel while the census reports those files as correctly default-denied.
        raise SystemExit(
            f'BUILD INTEGRITY: copy source escapes the assembly source root and '
            f'cannot carry a verdict.\n  source : {src}\n  root   : {root}\n'
            f'  relpath: {rel}\n'
            f'Every verdict rule is Studio-relative. A source outside the root matches '
            f'no rule and would be silently denied. Usual cause: an import-time path '
            f'constant (KERNEL_DIR, VERSION_PATH, INDEX_PATH) still pointing at a '
            f'different Studio than tropo_roots.STUDIO_ROOT.'
        )
    # The ledger records the REAL path. The verdict key below is normalized, and
    # normalizing strips the leading dot: '.tropo/x' keys as 'tropo/x', a path that does
    # not exist. Recorded as the key, 115 sources on the v1.98.0 box named nothing and
    # read as transformed (talos-t82, measured before it reached a packing list).
    source_rel = rel.replace(os.sep, '/')
    rel = _verdict_normalize(rel)

    if verdict_exempt:
        SHIP_CENSUS.record(SHIP_RESOLVER.generated(rel, verdict_exempt))
        SHIP_CENSUS.copied(dst, source_rel, _V_GENERATED, verdict_exempt)
        _note_packed_scope(src, dst, source_rel, root)
        return _engine_copy_file(src, dst, dry_run)

    decision = SHIP_CENSUS.record(SHIP_RESOLVER.resolve(rel))
    if decision.verdict == _V_SHADOW:
        # The SOURCE does not ship. The TWIN needs no emitter here: it is a governed
        # record carrying its own `extraction_scope: ship`, so the scope channel already
        # ships it at its own vault path. Adding a second emission path for it would be
        # one fact with two writers -- the defect family this spec exists to end. What
        # this build DOES owe is proof that both halves happened, which is
        # verify_shadow_substitutions() below: twin present, source absent, every run.
        return None
    if not decision.ships:
        return None
    SHIP_CENSUS.copied(dst, source_rel, decision.verdict)
    _note_packed_scope(src, dst, source_rel, root)
    return _engine_copy_file(src, dst, dry_run)


# ─── No private record packed, wherever it sits (f0156dcd2699 What to Do 5) ─────
#
# THE PRIMARY INSTRUMENT, READ AT THE CHOKEPOINT. The release shipped two argo-private records
# in v1.101.0 (vault/tools/tests/fixtures/d445af8b_verify/7b921d17.md and a0521adf.md): the
# build copies vault/tools wholesale, the index enumerates it one level deep, so a nested
# record's own scope never withheld it, and the harness's check 6 read vault/files only. Every
# file the box receives passes copy_file, so the scope each packed governed record states AT
# SOURCE is read here, for every channel by construction, and Step 10 refuses on it.
#
# Its reader is YAML's, not check 6's line reader, on purpose: the harness is the second
# instrument, and two instruments that share one parser share its blind spots. YAML takes every
# spelling of the key a YAML reader takes (quoted, escaped, tagged, anchored, explicit), and
# every occurrence, since YAML keeps the last of two; where the block is not YAML, a column-0
# line scan still reads each scope line.

_SCOPE_LINE = re.compile(r"""^(['"]?)extraction_scope\1[ \t]*:(.*)$""", re.M)
#: Either private spelling as a whole word (f015064996f3: `private`, and `argo-private`, its
#: synonym forever). Only `argo-private` was matched before, so a packed record the importer
#: wrote `private` passed this step silently.
_PRIVATE_SCOPE_WORD = _private_scope.PRIVATE_SCOPE_WORD
#: The files a governed record lives in: markdown, and a tool's module docstring, which is
#: where every vault/tools/*.py keeps its frontmatter (argus-a203's round 2, R2-2: 107 shipped
#: tools carry one, and tropo-build-candidate-box.py's said argo-private).
_RECORD_SUFFIXES = ('.md', '.markdown', '.py')
_YAML_MERGE = 'tag:yaml.org,2002:merge'
_BOM = chr(0xFEFF)   # a byte-order mark, spelled out: no invisible character in this source

#: The one named allowance, set only by tropo-release-folder.py for a rebuild of the exact
#: commit it names while that commit is still the last shipped release (argus-a203's round 2,
#: R2-1): box paths Step 10.0 names loud and lets through. Empty for every other build.
PACKED_PRIVATE_ALLOWED = frozenset()
PACKED_PRIVATE_ALLOWANCE = ''


class BuildStop(SystemExit):
    """A build refusal in the release folder's stop shape: check, file, cure, exit 1.

    tropo-release-folder.py records a stop of this shape in release-stop.json, so the
    zero-change leg names the real cause (argus-a203's round 2, R2-3). Every other caller
    sees exit 1, as before."""

    def __init__(self, check, file, cure):
        self.check, self.file, self.cure = check, file, cure
        print(f'check: {check}', file=sys.stderr)
        print(f'file: {file}', file=sys.stderr)
        print(f'cure: {cure}', file=sys.stderr)
        super().__init__(1)


def _fenced_block(text):
    """A file's frontmatter block, read loosely: a byte-order mark before the opening fence and
    blanks after either fence do not hide a record (argus-a203's round 2, R2-4). None when the
    first line is not a fence, which is not a record. A block that opens and never closes is
    read whole, so a private line inside a truncated record still counts."""
    lines = text.lstrip(_BOM).split('\n')
    if lines[0].rstrip() != '---':
        return None
    for end, line in enumerate(lines[1:], 1):
        if line.rstrip() == '---':
            return '\n'.join(lines[1:end])
    return '\n'.join(lines[1:])


def _tool_block(text):
    """(a tool's frontmatter block or None, why unreadable or None), through the one reader,
    lib/python_tool_frontmatter.tool_frontmatter (R2-2; lens A of the round-2 re-gate).
    A byte-order mark is stripped first, as R2-4 strips it before a fence. A module docstring
    whose first line is a fence but which yields no block opened frontmatter and never closed
    it: that is unreadable, never "not a record", as a truncated markdown block is read whole."""
    text = text.lstrip(_BOM)
    block = _tool_frontmatter.tool_frontmatter(text)
    if block is not None:
        return block, None
    doc = _tool_frontmatter.module_docstring(text)
    if doc is not None and doc.lstrip().split('\n', 1)[0].rstrip() == '---':
        return None, 'frontmatter opens in the module docstring and never closes'
    return None, None


def _mapping_scopes(node):
    """Every extraction_scope a YAML mapping states, each occurrence, merge keys followed
    (`<<: *a` carrying a scope; argus-a203's round 2, R2-6)."""
    scopes = []
    for key, value in node.value:
        if isinstance(key, yaml.ScalarNode) and key.tag == _YAML_MERGE:
            for part in (value.value if isinstance(value, yaml.SequenceNode) else [value]):
                if isinstance(part, yaml.MappingNode):
                    scopes += _mapping_scopes(part)
        elif isinstance(key, yaml.ScalarNode) and key.value == 'extraction_scope':
            scopes.append(value.value if isinstance(value, yaml.ScalarNode)
                          else yaml.serialize(value).strip())
    return scopes


def source_extraction_scopes(path):
    """(scopes, why_unreadable) for the file at `path`, as its own frontmatter states them.

    ([], None) for a file with no frontmatter: it is not a governed record. A markdown block
    still open at the fenced reader's ceiling is unreadable. A tool's frontmatter is read from
    its module docstring."""
    path = Path(path)
    if path.suffix.lower() == '.py':
        try:
            block, unreadable = _tool_block(path.read_text(encoding='utf-8', errors='replace'))
        except OSError as exc:
            return [], f'cannot be read ({exc.__class__.__name__})'
        if block is None:
            return [], unreadable
    else:
        try:
            block = _governed_path.frontmatter_text(path)
        except _governed_path.FrontmatterTooLong:
            return [], "frontmatter still open at the reader's ceiling"
        if block is None:
            try:
                with open(path, 'rb') as handle:
                    raw = handle.read(_governed_path.FRONTMATTER_CEILING)
            except OSError as exc:
                return [], f'cannot be read ({exc.__class__.__name__})'
            block = _fenced_block(raw.decode('utf-8', errors='replace'))
            if block is None:
                return [], None
    try:
        document = yaml.compose(block)
    except yaml.YAMLError:
        document = None
    if isinstance(document, yaml.MappingNode):
        return _mapping_scopes(document), None
    return [match.group(2).strip() for match in _SCOPE_LINE.finditer(block)], None


def _companion_index(source_root):
    """(classifier, companion index, why the registry could not be loaded) for the source tree
    at `source_root`, read once per build (f015e126ac0f).

    The registry is read through its one reader, template_leg.load_mint_registry, which proves
    it byte-current against the tree's capsules; nothing here parses the JSON. A registry that
    is missing, stale or unreadable binds nothing, so every file is judged by its own scope as
    before, and Step 10.0 names why."""
    key = str(source_root)
    if key not in _COMPANION_INDEXES:
        try:
            classifier = _load_vault_lib('tropo_mint_companion', 'mint_companion.py')
            leg = _load_vault_lib('tropo_companion_template_leg', 'template_leg.py')
            _COMPANION_INDEXES[key] = (
                classifier, classifier.companion_index(leg.load_mint_registry(Path(key))), None)
        except Exception as exc:   # any failure binds nothing: judged as before, and said
            _COMPANION_INDEXES[key] = (None, {}, f'{type(exc).__name__}: {exc}')
    return _COMPANION_INDEXES[key]


def _note_packed_scope(src, dst, source_rel, source_root=None):
    """Record what a packed governed record states about itself, read at its source.

    Judged by the file the source RESOLVES to as well as its own name: a symlink named
    anything, pointing at a private record, packs that record's bytes (argus-a203's round 2,
    R2-5).

    A visible mint companion is not judged by its own scope (f015e126ac0f, Argus A209's ruling):
    a template the mint registry binds, at the sha256 the registry records, states the DEFAULT
    of what it mints, and whether it ships is the ship list's decision. It is judged against
    `source_root`, the tree whose bytes are packed (copy_file's root), never the running
    Studio's registry. Without a source root nothing is a companion."""
    if PACKED_SCOPES is None:
        return
    if source_root is not None and PACKED_COMPANIONS is not None:
        classifier, index, _why = _companion_index(source_root)
        if index and classifier.is_visible_mint_companion(source_root, src, index):
            PACKED_COMPANIONS[str(dst)] = source_rel
            return
    real = os.path.realpath(src)
    if real.lower().endswith(_RECORD_SUFFIXES):
        judged = real
    elif str(src).lower().endswith(_RECORD_SUFFIXES):
        judged = str(src)
    else:
        return
    scopes, unreadable = source_extraction_scopes(judged)
    if scopes or unreadable:
        PACKED_SCOPES[str(dst)] = (source_rel, scopes, unreadable)


def refuse_private_records_packed(build_dir):
    """Refuse the build when any packed governed record is private at source.

    A private scope anywhere in the box refuses by name, either spelling (`private`, and
    `argo-private`, its synonym forever: f015064996f3; the step's clean and allowance lines
    keep their old wording, which tests pin): the irreversible harm is private
    content published to a public repository (deb77758). A governed record whose scope cannot
    be read refuses too, because it may be private. `argo-reference` outside vault/files warns
    with each name and ships: that label marks reference use, not private content (argus-a203's
    ruling on f0156dcd2699). A record a later step removed from the box does not ship and is
    not counted, except in a dry run, which removes nothing and reports what it would pack.

    A visible mint companion was not judged by its own scope (f015e126ac0f; _note_packed_scope
    says why), and this step names every one it packed in one line. When the source tree's mint
    registry could not be loaded, nothing is a companion, and this step names why."""
    print('Step 10.0 — No private record packed anywhere (each scope read at source):')
    if PACKED_SCOPES is None:
        print('  ⚠ NOT RUN: the ship-verdict gate is not armed, so no copy was recorded and '
              'no source scope was read. The box harness check 6 sweep is this box\'s only '
              'private-scope instrument.')
        return
    private, unreadable, reference, allowed, examined = [], [], [], [], 0
    box = os.path.realpath(build_dir)
    for dst, (source_rel, scopes, why) in sorted(PACKED_SCOPES.items()):
        # Real paths on both sides: /tmp and /private/tmp are one directory on macOS, and a
        # textual relpath would call a copy into this box "outside" it (R2-7).
        rel = os.path.relpath(os.path.realpath(dst), box).replace(os.sep, '/')
        if rel.startswith('..'):
            unreadable.append(f'{dst} (source {source_rel}): recorded outside {build_dir}, '
                              f'so this step cannot judge it')
            continue
        if not (DRY_RUN or os.path.exists(dst)):
            continue
        examined += 1
        hit = next((scope for scope in scopes if _PRIVATE_SCOPE_WORD.search(scope)), None)
        if hit is not None and rel in PACKED_PRIVATE_ALLOWED:
            allowed.append(rel)
        elif hit is not None:
            private.append(f'{rel} (source {source_rel}: extraction_scope {hit})')
        elif why:
            unreadable.append(f'{rel} (source {source_rel}: {why})')
        elif 'argo-reference' in scopes and not re.fullmatch(r'vault/files/[^/]+', rel):
            reference.append(rel)
    # f015e126ac0f: the visible mint companions copy_file did not judge by their own scope. A
    # copy recorded outside this box is refused as above; one a later step removed is not named.
    companions = []
    for dst, source_rel in sorted((PACKED_COMPANIONS or {}).items()):
        at = os.path.relpath(os.path.realpath(dst), box).replace(os.sep, '/')
        if at == '..' or at.startswith('../'):
            unreadable.append(f'{dst} (source {source_rel}): recorded outside {build_dir}, '
                              f'so this step cannot judge it')
        elif DRY_RUN or os.path.exists(dst):
            companions.append(at)
    unloaded = sorted({why for _classifier, _index, why in _COMPANION_INDEXES.values() if why})
    for rel in reference:
        print(f'  ⚠ argo-reference outside vault/files, shipping as reference use: {rel}')
    for rel in allowed:
        print(f'  ⚠ ALLOWED BY NAME, argo-private and packed: {rel} — {PACKED_PRIVATE_ALLOWANCE}')
    for rel in sorted(PACKED_PRIVATE_ALLOWED - set(allowed)):
        print(f'  ⚠ the named allowance lists {rel}, and this build did not pack it as argo-private')
    for why in unloaded:
        print(f'  ⚠ NO MINT COMPANION RECOGNISED: the source tree\'s mint registry could not be '
              f'loaded ({why}), so every packed template was judged by its own scope')
    if companions:
        print(f'  ⚠ NOT JUDGED BY ITS OWN SCOPE, {len(companions)} visible mint companion(s), each '
              f'bound by the source tree\'s mint registry at its recorded sha256 (its scope line '
              f'is the default of what it mints): {", ".join(companions)}')
    if private or unreadable:
        print(f'  ✗ Build REFUSED — {len(private)} private and {len(unreadable)} '
              f'unreadable governed record(s) would be packed:')
        for line in private + unreadable:
            print(f'    - {line}')
        print('  Cure: stop shipping it at the source. A test fixture is never a copy of a real '
              'private record; replace it with a synthetic one, or move it out of the shipped tree.')
        # refusal: priced/outward-publication-and-egress — a private record packed into the box is published to a public repository with the release, and once downloaded it cannot be recalled
        raise BuildStop('no-private-record-packed', (private + unreadable)[0].split(' (')[0],
                        'stop shipping it at the source: replace a copied private record with a '
                        'synthetic one, or move it out of the shipped tree; a mislabelled record '
                        'gets the scope that says what ships')
    print(f'  ✓ no argo-private record packed ({examined} governed record(s) read at source, '
          f'{len(reference)} argo-reference outside vault/files'
          + (f', {len(allowed)} allowed by name' if allowed else '') + ')')


def verify_shadow_substitutions(build_dir, resolver=None):
    """Both halves of every SHADOW pair, checked against the built box.

    A shadow substitution is two claims, and checking only one of them is how a pair
    that was never wired passes: `source absent` is ALSO what you get when the source
    never shipped in the first place. So this asserts BOTH -- the twin is in the box and
    the source is not -- and reports a designation whose twin is missing as a defect
    rather than as a quiet success.

    Returns (ok, findings).
    """
    resolver = resolver or SHIP_RESOLVER
    findings = []
    if resolver is None:
        return True, ['shadow verification skipped: verdict gate not armed']

    pairs = resolver.shadow_pairs()
    if not pairs:
        return True, ['no SHADOW designations in this manifest']

    for source_path, twin in pairs:
        source_in_box = os.path.exists(os.path.join(build_dir, source_path))
        twin_in_box = False
        twin_at = None
        if twin:
            files_dir = os.path.join(build_dir, 'vault', 'files')
            if os.path.isdir(files_dir):
                for fname in os.listdir(files_dir):
                    if str(twin) in fname:
                        twin_in_box, twin_at = True, os.path.join('vault/files', fname)
                        break

        if source_in_box:
            findings.append(
                f'  ✗ SHADOW violated: source {source_path} IS in the box; the twin was '
                f'meant to ship in its place')
        if twin and not twin_in_box:
            findings.append(
                f'  ✗ SHADOW incomplete: {source_path} is designated to twin {twin}, '
                f'which is NOT in the box — the source was withheld and nothing replaced '
                f'it, which is a hole, not a substitution')
        if not source_in_box and twin_in_box:
            findings.append(f'  ✓ SHADOW {source_path} → {twin_at}')

    ok = not any(f.lstrip().startswith('✗') for f in findings)
    return ok, findings


def report_owed_shadow_designations(resolver=None):
    """Ratified pairs whose twin does not exist yet. Named on every build.

    Mike ratified three at the 2026-09-02 walk (two exemplar charter-shadows and one
    real soul letter). Their twins are their source owners' to author -- authoring
    another agent's voice to satisfy a manifest row is not a thing this build may do --
    so the designation cannot be written yet without dangling. Silence would let a
    ratified decision quietly evaporate, so it is reported instead.
    """
    print('  Shadow designations OWED (ratified 2026-09-02, twins not yet authored):')
    print('    · two exemplar charter-shadows — owed by Argus (source owner)')
    print("    · Metis's soul letter as reading material — owed by Metis (her voice)")
    print('    See the ROOT MANIFEST section of b2e7d4a9 for the ratification record.')


def should_exclude_kernel(filepath):
    """Backward-compat wrapper — passes module-level KERNEL_EXCLUDE_PATTERNS to engine."""
    return _engine_should_exclude_kernel(filepath, KERNEL_EXCLUDE_PATTERNS)


# ─── Build Steps ─────────────────────────────────────────────────────────────

def step_1_compute_version(bump_type):
    """Step 4a: Read current version and compute new version."""
    current = read_current_version(VERSION_PATH)
    new_version = bump_version(current, bump_type)
    print(f'  Version: {current} → {new_version} ({bump_type})')
    return current, new_version


def guard_overwrite(new_version, build_dir, testing_dir):
    """Pre-write guard against the V36 2026-04-30 retrospective scenario.

    The scenario: source `.tropo/version.md` is stale (still showing an older
    version while the actual source content is newer). `--bump patch` from
    stale source computes a wrong new_version. The output directory already
    exists at that path with prior real working content. The script blindly
    overwrites. Pure luck saved the v1.3.1 dist zip last time.

    The guard: before any file creation, check if `build_dir` or `testing_dir`
    already exist. If they do, look for an internal version.md stamp. If the
    stamp's version disagrees with `new_version`, REFUSE to overwrite (exit 2)
    with a recovery hint.

    Bypasses:
    - `--force` flag — deliberate overwrite case (re-run after source change).
    - DRY_RUN — never writes; guard not needed.

    Raises:
        SystemExit(2): if existing dir's version.md disagrees with new_version
                       OR if existing dir has no version.md (cannot verify),
                       AND --force not specified.
    """
    if DRY_RUN:
        return
    # Read the releases home from the one place that resolves it, rather than
    # walking back up the three segments step_2_create_output just appended.
    # The round-trip agreed today; it agreed only because both ends derived
    # from the same constant, and it would break silently the day the build
    # path grows or loses a segment. One fact, one reader (task f0159f5c5663).
    releases_dir = Path(tropo_roots.RELEASES_DIR)
    problems = _build_guards.overwrite_problems(new_version, releases_dir, force=FORCE)
    if problems:
        print('\n=== BUILD GUARD: REFUSING OVERWRITE ===', file=sys.stderr)
        for problem in problems:
            print(f'  - {problem}', file=sys.stderr)
        # refusal: priced/deletion-of-governed-substrate — an existing release tree that is unidentifiable or belongs to another version is handed to an unconditional rmtree, destroying content that lives outside git
        sys.exit(2)
    if FORCE:
        print('  ⚠ --force: existing build/testing dirs for this version are overwritten deliberately')


def step_2_create_output(new_version):
    """Step 4b: Create the output directory."""
    product_name = f'tropo-os-v{new_version}'
    build_dir = os.path.join(tropo_roots.RELEASES_DIR, f'v{new_version}', 'builds', product_name)
    testing_dir = os.path.join(tropo_roots.RELEASES_DIR, f'v{new_version}', 'testing', product_name)
    dist_dir = os.path.join(tropo_roots.RELEASES_DIR, f'v{new_version}', 'dist')

    if not DRY_RUN:
        # The pre-write overwrite guard (vela-v37, task 87e3b4d6) runs as gate
        # build-overwrite-guard in the lock-static phase at Step 0.4 (v1.95 Spine
        # B), before anything is written; guard_overwrite() below is the wrapper
        # its own tests call, and the build no longer calls it here.
        # Every build is a clean-room projection. Reusing a partial prior tree
        # makes --force/retry output depend on stale files and can silently
        # inflate the manifest. The version-level provenance/verdict files stay
        # outside these regenerated directories.
        for generated_dir in (build_dir, testing_dir):
            if os.path.isdir(generated_dir):
                shutil.rmtree(generated_dir)
        stale_zip = os.path.join(dist_dir, f'{product_name}.zip')
        if os.path.exists(stale_zip):
            os.remove(stale_zip)
        os.makedirs(build_dir, exist_ok=True)
        os.makedirs(testing_dir, exist_ok=True)
        os.makedirs(dist_dir, exist_ok=True)

    print(f'  Output: {build_dir}')
    return build_dir, testing_dir, dist_dir


# ─── MVP Phase E (v1.12.1) — Manifest-driven build ──────────────────────────
# Phases 0/1-basic/3/6 of the locked Build-Release Pipeline arch-spec (UID 747c33c9).
# Replaces the legacy parallel-mirror handling. Full spec compliance (Phase 2
# orphan/zombie scanner, Phase 4 cleanup engine, Phase 5 link checker, 23-check
# validator, deterministic zip mode, build lock) deferred to v1.12.2 / v1.13.

# v1.43.0 Stream C refactor: read_manifest_root_uid + load_manifest_entries +
# validate_manifest_basic moved to lib/ship_extract/. Thin wrappers below preserve
# the build-release.py call signatures (which take just index_path + manifest_root_uid,
# implicitly target='release').

read_manifest_root_uid = _engine_read_manifest_root_uid  # signature unchanged (capsule_path, target='release')


def load_manifest_entries(index_path, manifest_root_uid):
    """Backward-compat wrapper — calls engine with the Studio root + release target."""
    return _engine_load_manifest_entries(
        index_path, tropo_roots.STUDIO_ROOT, manifest_root_uid, target='release'
    )


def validate_manifest_basic(entries, vault_root):
    """Backward-compat wrapper — calls engine with target='release' (release-only validation rules).

    Engine's validate_manifest_basic does sys.exit on failure (matches pre-Stream-C behavior).
    If we reach the success-path print, validation passed.
    """
    _engine_validate_manifest_basic(entries, vault_root, target='release')
    print(f'  ✓ Phase 1 (basic) PASS — {len(entries)} entries resolved')


def _resolve_argo_path(canonical_source):
    """Strip argo-os/ prefix to get vault-relative path."""
    if canonical_source.startswith('argo-os/'):
        return canonical_source[len('argo-os/'):]
    return canonical_source


def _build_override_index(entries):
    """Build a map from canonical_source path → entry, for files that have
    explicit ship-artifact entries (skip or direct-copy override) under a
    recursive-ship-all parent. Used to honor override-child precedence."""
    overrides = {}
    for e in entries:
        if e.get('kind') != 'file':
            continue
        if e.get('source_mode') not in ('skip', 'direct-copy'):
            continue
        cs = e.get('canonical_source', '')
        if cs:
            overrides[_resolve_argo_path(cs)] = e
    return overrides


# Ship-artifact entries handled by dedicated legacy steps (kept during MVP transition).
# v1.12.2 evaluates folding these into the manifest walker fully.
MANIFEST_SKIP_HANDLED_ELSEWHERE = {
    '0dc0a350',   # .tropo recursive-ship-all → step_3_copy_kernel (has special concierge handling)
    '482c6918',   # .tropo-studio recursive-ship-all → step_7_create_vault_skeleton (wholesale template copy)
    '3d21dbd1',   # vault recursive-ship-tagged → step_4_copy_ship_entries (index-driven; builds shipped index too)
    '79cca015',   # argo-os/ root structure-only → build_dir already created by step_2_create_output
}


def build_from_manifest(build_dir, entries, source_tree=None):
    """Phase 3 (Build Output) — walk graph, apply source_mode per entry, emit recipient tree.

    MVP Phase E: handles all six source_modes per arch-spec §2.4 table.
    Skips entries handled by dedicated legacy steps (set above).
    Does NOT include Phase 4 cleanup (marker stripping, link rewriting) —
    deferred to v1.12.2.
    """
    overrides = _build_override_index(entries)
    # FOLDER-LEVEL SKIPS. `_build_override_index` only indexes `kind: file`, so a
    # `kind: folder` + `source_mode: skip` entry declared real intent that the
    # walker silently ignored. Fresh-Box needs it: the template corpus ships
    # recursively, but root-docs and the two skeletons inside it RELOCATE
    # elsewhere (recipient root, agents/, .tropo-studio/), so without this a box
    # carries two copies of those bytes at different paths — and a recipient
    # edits the copy nobody reads (e52826c5 AC1).
    skip_dirs = tuple(
        os.path.join(_resolve_argo_path(e.get('canonical_source', '')), '')
        for e in entries
        if e.get('kind') == 'folder'
        and e.get('source_mode') == 'skip'
        and e.get('canonical_source')
    )
    counts = {
        'recursive-ship-all': 0,
        'recursive-ship-tagged': 0,
        'explicit-children': 0,
        'structure-only': 0,
        'direct-copy': 0,
        'skip': 0,
    }
    files_emitted = 0
    files_skipped_by_override = 0

    # Topological-walk sort key per arch-spec Required Behavior #15:
    # (parent-UID, canonical_source) lexicographic for determinism.
    sorted_entries = sorted(
        entries,
        key=lambda e: (e.get('parent') or '', e.get('canonical_source', ''))
    )

    for entry in sorted_entries:
        # Skip entries handled by dedicated legacy steps during MVP transition
        if entry.get('uid') in MANIFEST_SKIP_HANDLED_ELSEWHERE:
            continue

        mode = entry.get('source_mode', '')
        kind = entry.get('kind', '')
        cs = entry.get('canonical_source', '')
        op = entry.get('output_path', '')

        # Default output_path: mirror canonical_source minus argo-os/ prefix
        if not op:
            op = _resolve_argo_path(cs)
        op = op.rstrip('/')

        src_abs = os.path.join(assembly_source_tree(source_tree), _resolve_argo_path(cs)) if cs else None
        dst_abs = os.path.join(build_dir, op) if op else None

        counts[mode] = counts.get(mode, 0) + 1

        if mode == 'skip':
            continue

        if kind == 'folder':
            if mode == 'structure-only':
                if not DRY_RUN and dst_abs:
                    os.makedirs(dst_abs, exist_ok=True)
            elif mode == 'recursive-ship-all':
                if not src_abs or not os.path.isdir(src_abs):
                    continue
                if not DRY_RUN and dst_abs:
                    os.makedirs(dst_abs, exist_ok=True)
                for root, dirs, files in os.walk(src_abs):
                    prune_bytecode(dirs, files)
                    rel = os.path.relpath(root, src_abs)
                    rel = '' if rel == '.' else rel
                    if skip_dirs and os.path.join(
                        os.path.relpath(root, assembly_source_tree(source_tree)), ''
                    ).startswith(skip_dirs):
                        dirs[:] = []
                        continue
                    for fname in files:
                        src_file = os.path.join(root, fname)
                        src_file_rel = os.path.relpath(src_file, assembly_source_tree(source_tree))
                        # Honor per-file override (skip or direct-copy under recursive parent)
                        if src_file_rel in overrides:
                            files_skipped_by_override += 1
                            continue
                        # Belt-and-suspenders: respect KERNEL_EXCLUDE_PATTERNS for argo-private files
                        if should_exclude_kernel(src_file):
                            continue
                        dst_file = os.path.join(dst_abs, rel, fname) if rel else os.path.join(dst_abs, fname)
                        copy_file(src_file, dst_file, DRY_RUN, source_tree=source_tree)
                        files_emitted += 1
            elif mode == 'recursive-ship-tagged':
                # MVP: vault/ folder ships via step_4_copy_ship_entries (index-driven).
                # Manifest entry 3d21dbd1 declares the intent; step_4 implements.
                # Skip here — handled separately in main().
                continue
            elif mode == 'explicit-children':
                # MVP: not used in current 31-entry manifest; defer full implementation to v1.12.2.
                if not DRY_RUN and dst_abs:
                    os.makedirs(dst_abs, exist_ok=True)
        elif kind == 'file' and mode == 'direct-copy':
            if src_abs and os.path.exists(src_abs):
                copy_file(src_abs, dst_abs, DRY_RUN, source_tree=source_tree)
                files_emitted += 1
            else:
                # Phase 1 should have caught this; defensive
                print(f'    ⚠ direct-copy source missing: {cs}', file=sys.stderr)

    print(f'  Manifest build: {files_emitted} files emitted; {files_skipped_by_override} skipped by override')
    print(f'    Source-mode breakdown:')
    for mode, n in counts.items():
        print(f'      {mode}: {n} entries')
    return files_emitted


# ONE home (talos-t63, 2026-09-06, G122's candidate #2 ruling): the tuple lives in
# lib/package_state_exclusions.py beside the other never-ship state, and
# tropo-check-doc-currency reads the same object, so a shipped instruction's
# link to a derivation is never called dead by a tool that did not know the
# build excludes it. Re-exported under the name every reader in this file uses.
PER_STUDIO_BOOT_DERIVATIONS = package_state_exclusions.PER_STUDIO_BOOT_DERIVATIONS
PER_STUDIO_BOOT_DERIVATION_UIDS = frozenset({
    '266b0b56',
    'a993f079',
})


#: Where the box tells itself which manifest to ask for updates.
UPDATE_SOURCE_REL = os.path.join('.tropo', 'update-source.json')


#: One declared path and one reader, in vault/tools/lib/briefing_notes.py, shared
#: with the candidate lane and the publisher (dev-spec f015be3da939 items 1-3).
#: Loaded by path because `lib` in this file is .tropo/scripts/lib, a different
#: package — the same ambiguity tropo-publish-release._load_vault_lib documents.
def _load_briefing_notes():
    import importlib.util as _ilu
    existing = sys.modules.get('tropo_build_release_briefing_notes')
    if existing is not None:
        return existing
    # Co-located, resolved exactly as _load_tropo_roots above resolves its own
    # module: the candidate lane execs THIS file out of the candidate source
    # tree, so the reader must come from the same tree, and the release-family
    # root-seam guard (test_tropo_roots) forbids a dirname chain from __file__.
    spec = _ilu.spec_from_file_location(
        'tropo_build_release_briefing_notes',
        Path(__file__).resolve().with_name('lib') / 'briefing_notes.py')
    module = _ilu.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


briefing_notes = _load_briefing_notes()
BRIEFING_NOTES_REL = briefing_notes.BRIEFING_NOTES_REL
briefing_stamp_problem = briefing_notes.briefing_stamp_problem
briefing_version = briefing_notes.briefing_version


def step_3h_stamp_briefing_notes(version):
    """AC2 (cb194126, mechanism ruled by A149 2026-08-15): stamp at BUILD, not at fire.

    The briefing notes SHIP — v1.86 MANIFEST.md line 235 carries
    agents/tropo/briefing-package/current-release-notes.md at 5,467 bytes. The box
    is sealed here; the fire runs afterwards in tropo-publish-release.py. So a
    fire-time stamp would update the studio copy and leave the SEALED copy naming
    the previous version: a studio-side test would pass and the defect would ship.
    That is Mike's own rots-by-physics argument one layer down.

    So the write happens here, before the manifest walker copies the file into the
    box, and the fire VERIFIES the sealed copy instead of writing it.

    Only the mechanical fields are stamped. `description` is authored prose and is
    never generated: it is REQUIRED to name the firing version and refuses if it
    does not, the same shape as requiring an authored RELEASE-NOTES entry to exist.
    """
    src = os.path.join(tropo_roots.STUDIO_ROOT, BRIEFING_NOTES_REL)
    label = f'v{version}'
    if not os.path.exists(src):
        # refusal: misuse — the briefing-notes file this step was asked to stamp is not there
        raise SystemExit(
            f'  ✗ AC2: {BRIEFING_NOTES_REL} not found — it ships in the box, so the '
            f'release cannot be assembled without it.'
        )
    text = open(src, encoding='utf-8').read()
    if not text.startswith('---\n'):
        # refusal: misuse — the briefing-notes file carries no frontmatter to stamp
        raise SystemExit(f'  ✗ AC2: {BRIEFING_NOTES_REL} has no frontmatter to stamp.')
    close = text.index('\n---', 4)
    fm, body = text[4:close], text[close + 4:]

    def _set(block, key, value):
        pattern = re.compile(rf'^{key}:.*$', re.MULTILINE)
        if not pattern.search(block):
            # refusal: misuse — the frontmatter declares no key to substitute
            raise SystemExit(
                f'  ✗ AC2: {BRIEFING_NOTES_REL} declares no `{key}:` field, so the '
                f'build cannot stamp it to {label}.'
            )
        return pattern.sub(f'{key}: {value}', block, count=1)

    fm = _set(fm, 'release_version', label)
    fm = _set(fm, 'release_date', f"'{time.strftime('%Y-%m-%d')}'")
    fm = _set(fm, 'title', f'Tropo Release Notes — {label}')

    description = re.search(r'^description:(.*)$', fm, re.MULTILINE)
    if description and label not in description.group(1):
        # refusal: warn — unpriced: staleness in one shipped markdown field, fixable before egress, and the fire step re-verifies the sealed copy
        raise SystemExit(
            f'  ✗ AC2: {BRIEFING_NOTES_REL} description does not name {label}. The '
            f'version/date/title stamp is mechanical, but the description is authored '
            f'prose and this build will not invent it — write the {label} description, '
            f'then re-run.'
        )
    if not DRY_RUN:
        open(src, 'w', encoding='utf-8').write(f'---\n{fm}\n---{body}')
        # Read the file back through the same seam the candidate path asks. A stamp
        # that wrote and a stamp that took effect are two claims (f015b703271b).
        problem = briefing_stamp_problem(version, root=tropo_roots.STUDIO_ROOT)
        if problem:
            # refusal: misuse — the stamp ran and the file still does not name this release
            raise SystemExit(f'  ✗ AC2: {problem}')
    print(f'  ✓ AC2: briefing notes stamped {label} before assembly')


def step_3g_write_update_source(build_dir):
    """Give the box a concrete update address, or refuse to build it.

    ae5e743c finding 4, found live on the FIRST customer discovery (2026-08-09):
    the box shipped no update-source address at all. The concierge's
    remote-discovery step names "the stable manifest URL" and no such URL existed
    anywhere in the shipped tree, so the check was never testable — and because
    the surrounding contract is "offline = skip, no error state", an address that
    was MISSING looked exactly like a network that was down. That swallowed the
    gap forever.

    THE FIX IS A REFUSAL, NOT A WARNING, and the placement is the point. A box
    with no update address is a box that can never learn about its own updates,
    and the only people who can supply the address are us, at build time. Making
    the customer surface a configuration gap they cannot fix would move the
    report away from the person who can act. So the build stops.

    The URL is DERIVED, never typed: the same public Supabase releases path the
    manifest generator publishes to, so the address the box asks for and the
    address we upload to cannot drift. The previous default,
    `https://api.tropo-ai.com/updates`, was fictional infrastructure whose host
    never resolved — discovered on a real customer's first apply. Nothing here
    invents a host.
    """
    manifest_url = _resolve_update_manifest_url()
    if not manifest_url:
        # refusal: priced/false-success — every shipped box would carry no update address, and a missing address is indistinguishable from offline, so installed studios report nothing to update forever and can never receive the update that would give them one
        raise SystemExit(
            'REFUSED: cannot resolve the update manifest URL, so this box would '
            'ship with no update address — the exact defect found on the first '
            'customer discovery (ae5e743c finding 4).\n'
            '  Cure: set NEXT_PUBLIC_SUPABASE_URL, or provide tropo-app/.env.local, '
            'so the address is DERIVED from where releases actually publish.\n'
            '  Do not hand-write a URL here: the previous hand-written default '
            'pointed at a host that never existed.'
        )

    payload = {
        'schema_id': 'tropo.update-source/v1',
        'manifest_url': manifest_url,
        'note': (
            'Where this studio asks about updates. Absence of this file is a '
            'CONFIGURATION GAP, not an offline condition: report it, do not '
            'silently skip. Generated at build from the publish target so the '
            'address asked for and the address published to cannot drift.'
        ),
    }
    dst = os.path.join(build_dir, UPDATE_SOURCE_REL)
    if not DRY_RUN:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle, indent=2)
            handle.write('\n')
    print(f'  Update source: {manifest_url}')
    return manifest_url


UPDATE_PUBLIC_SHAPE = '/storage/v1/object/public/releases/updates'
TRACKED_UPDATES_MANIFEST_REL = os.path.join('vault', 'updates', 'updates-manifest.json')


def _resolve_update_base_from_tracked_manifest():
    """Derive the public base from PUBLICATION EVIDENCE already in the repo.

    `vault/updates/updates-manifest.json` records the real URLs previous
    releases were published to. That is evidence, not a guess: if a package was
    fetched from an address, that address exists. Deriving from it means a
    machine with no publish credentials can still build a walkable candidate,
    which is what blocked the AC8 walk (verdict 62a22664).

    Nothing here invents a host — the previous hand-written default
    (`api.tropo-ai.com`) pointed at infrastructure that never existed and broke
    a real customer's first update. A URL that does not carry the expected
    public shape is rejected rather than patched into shape.
    """
    manifest_path = os.path.join(tropo_roots.STUDIO_ROOT, TRACKED_UPDATES_MANIFEST_REL)
    try:
        with open(manifest_path, encoding='utf-8') as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None
    for url in sorted(set(re.findall(r'https://[^"\'\s]+', json.dumps(payload)))):
        marker = UPDATE_PUBLIC_SHAPE + '/'
        if url.startswith('https://') and marker in url:
            return url.split(marker)[0] + UPDATE_PUBLIC_SHAPE
    return None


def _reconcile_update_origins(env_base, tracked_base):
    """Two sources of the same address must agree, or the build refuses.

    Silently preferring one would publish a box pointed at a bucket nobody
    uploads to — the same class of failure as the fictional host, arrived at by
    a different route.
    """
    if env_base and tracked_base and env_base.rstrip('/') != tracked_base.rstrip('/'):
        # refusal: priced/false-success — silently picking one of two disagreeing origins bakes a possibly-dead address into every box, producing studios that poll it, read the failure as offline, and stay permanently unreachable
        raise SystemExit(
            'REFUSED: update-source drift — the publish environment resolves '
            f'{env_base!r} but tracked publication evidence in '
            f'{TRACKED_UPDATES_MANIFEST_REL} resolves {tracked_base!r}. '
            'One of them is wrong, and shipping either would point the box at a '
            'bucket that may receive nothing. Reconcile them, then rebuild.'
        )
    return (env_base or tracked_base or '').rstrip('/') or None


def _resolve_update_manifest_url():
    """The published manifest address: publish environment, then evidence.

    Order: the real publish env (NEXT_PUBLIC_SUPABASE_URL / tropo-app/.env.local)
    first, because that is the live target; then the stable public base derived
    from tracked publication evidence. When both resolve they must agree —
    `_reconcile_update_origins` refuses drift rather than choosing.

    Reads the generator's own resolver rather than restating its path, so there
    is one definition of where the manifest lives (velocity item 4's rule
    applied across tools rather than across a tool and its test).
    """
    # The publish environment is consulted through the generator's own resolver,
    # but a failure to LOAD it must not skip the evidence path — that early
    # return is why a machine without publish credentials produced an
    # unwalkable candidate (AC8 verdict 62a22664).
    env_base = None
    spec = importlib.util.spec_from_file_location(
        'tropo_generate_update_manifest_for_source',
        os.path.join(tropo_roots.VAULT_DIR, 'tools', 'tropo-generate-update-manifest.py'),
    )
    if spec is not None and spec.loader is not None:
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except SystemExit:
            pass
        except Exception:
            module = None
        if module is not None:
            try:
                env_base = getattr(module, '_resolve_package_url_base', lambda: None)()
            except Exception:
                env_base = None
    if env_base:
        env_base = env_base.rstrip('/')
    tracked_base = _resolve_update_base_from_tracked_manifest()
    base = _reconcile_update_origins(env_base, tracked_base)
    if not base:
        return None
    return f"{base.rsplit('/', 1)[0]}/updates-manifest.json"


def step_3f_remove_per_studio_boot_derivations(build_dir):
    """Remove source-Studio derivation files and their index rows together."""
    excluded_paths = set(PER_STUDIO_BOOT_DERIVATIONS)
    removed_rows = 0
    if not DRY_RUN:
        for surface_name in ('00-index.jsonl', '00-archive-index.jsonl'):
            surface = Path(build_dir) / 'vault' / surface_name
            if not surface.is_file():
                continue
            kept = []
            for line_number, line in enumerate(
                surface.read_text(encoding='utf-8').splitlines(), start=1
            ):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    # refusal: misuse — a line of the built index is not valid JSON
                    raise SystemExit(
                        f'Cannot prune boot derivation row; invalid JSON at '
                        f'{surface}:{line_number}: {exc}'
                    ) from exc
                if (
                    str(row.get('uid') or '') in PER_STUDIO_BOOT_DERIVATION_UIDS
                    or str(row.get('path') or '') in excluded_paths
                ):
                    removed_rows += 1
                    continue
                kept.append(row)
            staged = surface.with_name(f'.{surface.name}.boot-prune.tmp')
            staged.write_text(
                ''.join(
                    json.dumps(row, ensure_ascii=False) + '\n'
                    for row in kept
                ),
                encoding='utf-8',
            )
            os.replace(staged, surface)

    removed = 0
    for relative in PER_STUDIO_BOOT_DERIVATIONS:
        target = os.path.join(build_dir, relative)
        if DRY_RUN:
            print(f'  [DRY-RUN] Would exclude {relative}')
            continue
        if os.path.lexists(target):
            if os.path.isdir(target) and not os.path.islink(target):
                shutil.rmtree(target)
            else:
                os.remove(target)
            removed += 1
        if os.path.lexists(target):
            # refusal: misuse — post-condition assert on an operation that just reported success
            raise SystemExit(
                f'Per-Studio boot derivation exclusion failed: {relative} remains in build'
            )
    print(
        f'  Per-Studio boot derivations: {removed} files + {removed_rows} index rows '
        'removed; package uses canonical fallback'
    )
    return removed


def step_phase0_bootstrap():
    """Phase 0 — Bootstrap: resolve manifest_root_uid, load graph, verify integrity."""
    print('Phase 0 — Bootstrap (resolve manifest_root_uid + load ship-artifact graph):')
    manifest_root = read_manifest_root_uid(assembly_ship_artifact_capsule_path())
    print(f'  manifest_root_uid: {manifest_root}')
    entries = load_manifest_entries(INDEX_PATH, manifest_root)
    print(f'  Ship-artifact entries: {len(entries)}')
    # Basic integrity: at least one entry, at least one root (parent: null or empty)
    if not entries:
        print(f'  ✗ BOOTSTRAP HALT: no ship-artifact entries with member_of: [{manifest_root}]', file=sys.stderr)
        # refusal: priced/false-success — with an empty entry set the walker copies nothing, so the build seals and green-lights a zip missing the entire ship-artifact corpus
        sys.exit(64)
    return entries


# ─── Legacy build steps (preserved for kernel + vault entries) ───────────────

def step_3_copy_kernel(build_dir, source_tree=None):
    """Step 4c: Copy the .tropo/ kernel directory.

    NOTE (v1.12.1 MVP Phase E): This kernel copy is ALSO covered by ship-artifact
    entry 0dc0a350 (.tropo recursive-ship-all). For MVP we keep this function as
    the canonical kernel copy because it has special concierge handling that the
    manifest walker doesn't yet replicate. v1.12.2 evaluates collapsing into the
    manifest walker fully.
    """
    src_kernel = assembly_kernel_dir()
    dst_kernel = os.path.join(build_dir, '.tropo')
    copied = 0
    skipped = 0

    # Precise match for the concierge directory only — NOT concierge-paths
    # (prior substring match `'concierge' in root` also caught
    # `.tropo/playbooks/concierge-paths/` and dropped the v1.2.0 outcome
    # playbooks from the ship. Bug surfaced by Gate 4 cold-boot on v1.3.0
    # build, 2026-04-22.)
    concierge_dir = os.path.join(src_kernel, 'concierge')
    for root, dirs, files in os.walk(src_kernel):
        prune_bytecode(dirs, files)
        # Skip concierge subtree — copied separately below with its own governance
        if root == concierge_dir or root.startswith(concierge_dir + os.sep):
            continue

        for fname in files:
            src = os.path.join(root, fname)
            if should_exclude_kernel(src):
                skipped += 1
                continue

            rel = os.path.relpath(src, src_kernel)

            # Per-studio STATE, excluded by PATH — the basename list above cannot
            # express "everything under .tropo/flags/". v1.86.0 shipped 24 of our
            # flags into every customer box, including the attendant-mode offer
            # gate whose documented meaning is "the offer was made, do not repeat
            # it", so a brand-new studio was told its owner had already been
            # through onboarding (talos-t40, velocity item 8, 2026-08-09).
            if package_state_exclusions.is_studio_state(
                (Path('.tropo') / rel).as_posix()
            ):
                skipped += 1
                continue
            dst = os.path.join(dst_kernel, rel)
            copy_file(src, dst, DRY_RUN, source_tree=source_tree)
            copied += 1

    # Also copy the concierge (it ships — it's the first-boot experience)
    concierge_src = os.path.join(src_kernel, 'concierge')
    if os.path.exists(concierge_src):
        for root, dirs, files in os.walk(concierge_src):
            prune_bytecode(dirs, files)
            for fname in files:
                src = os.path.join(root, fname)
                rel = os.path.relpath(src, src_kernel)
                dst = os.path.join(dst_kernel, rel)
                copy_file(src, dst, DRY_RUN, source_tree=source_tree)
                copied += 1

    print(f'  Kernel: {copied} files copied, {skipped} excluded')
    return copied


def _applier_wired_migrations():
    """A2 (4e9ce4cc): the migration strip's allow-list comes from the ENFORCEMENT
    point itself. tropo-apply-image.py's WIRED_MIGRATIONS is the declaration the
    bootstrap gate refuses against; a second copy here would be one fact with
    two readers — the studio's costliest defect family. Load the applier module
    (import-safe: its CLI is __main__-guarded) and read its set. A load failure
    REFUSES the build rather than stripping blind: a strip that cannot ask the
    applier what is wired must not guess.
    """
    applier_path = Path(__file__).resolve().with_name('tropo-apply-image.py')
    spec = importlib.util.spec_from_file_location('_applier_wired_migrations', applier_path)
    if spec is None or spec.loader is None:
        # refusal: misuse — could not load the applier for the migration strip
        raise ImportError("tropo-apply-image.py could not be loaded for the migration strip")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    wired = getattr(module, 'WIRED_MIGRATIONS', None)
    if not isinstance(wired, frozenset):
        # refusal: misuse — the applier's contract shape changed under us
        raise ImportError("applier WIRED_MIGRATIONS is missing or reshaped; the strip cannot proceed")
    return wired


def step_4_copy_ship_entries(build_dir, entries, source_tree=None):
    """Step 4d-e: Copy scope:ship vault entries and build the output index."""
    dst_files = os.path.join(build_dir, 'vault', 'files')
    dst_index = os.path.join(build_dir, 'vault', '00-index.jsonl')

    if not DRY_RUN:
        os.makedirs(dst_files, exist_ok=True)

    copied = 0
    missing = 0
    index_rows = []
    wired_migrations = _applier_wired_migrations()

    for entry in entries:
        # Skip kernel entries — they're already copied via the kernel directory
        if entry.get('type') == 'kernel':
            continue

        # A2 (4e9ce4cc): the migration strip at the SHIP-ENTRY surface. The
        # kernel copy has excluded migration playbooks since v1.12-era
        # KERNEL_EXCLUDE_PATTERNS, but a ship-scoped index row that ADDRESSES
        # the same playbook by path (3ca544f2 →
        # .tropo/playbooks/migrations/migrate-file-status.playbook.md) rides
        # the box anyway — the second path into a package, and the one the
        # fleet RAN: v1.90–v1.93 boxes shipped the undeclared migration, so
        # bootstrap's assert_migration_contract refuses on every one of them
        # (MigrationContractError). The strip mirrors the applier's own rule:
        # a migration playbook ships only if its stem is WIRED_MIGRATIONS.
        entry_path = entry.get('path', '')
        if entry_path.startswith('.tropo/playbooks/migrations/') and entry_path.endswith('.playbook.md'):
            stem = Path(entry_path).stem
            if stem not in wired_migrations:
                print(f'    migration strip (A2): {entry["uid"]} — {entry_path} rides undeclared; '
                      f'not in the applier\'s WIRED_MIGRATIONS, excluded from the box')
                continue

        src = resolve_source_path(entry, assembly_source_tree(source_tree))
        if not os.path.exists(src):
            print(f'    MISSING: {entry["uid"]} — {src}')
            missing += 1
            continue

        # Preserve each entry's real path verbatim in the build (One-Home,
        # ADR-045). GENERALIZED per Argus A122 sign-off (event 00004975/00005008,
        # board-item 71472692): mirror src_rel exactly — not just the vault/
        # subdir, the FULL relative path — so any current or future governed
        # location ships correctly by construction, including trees outside
        # vault/ entirely (e.g. the starter-agent templates at bare
        # agents/sa/<name>/<name>.md — readable-named, not vault/agents/,
        # so a vault/-only regex misses them and a 'files' fallback wrongly
        # dumps their readable names into vault/files/, which only tolerates
        # <uid>.md — this was the bug in the first cut of this fix, caught by
        # the UID Consistency check on the first real build). Fallback to
        # vault/files/<uid>.md ONLY when path: is absent from the entry.
        src_rel = entry.get('path', '')
        if src_rel:
            dst = os.path.join(build_dir, src_rel)
            dst_dir = os.path.dirname(dst)
        else:
            dst_dir = os.path.join(build_dir, 'vault', 'files')
            dst = os.path.join(dst_dir, f'{entry["uid"]}.md')
        if not DRY_RUN:
            os.makedirs(dst_dir, exist_ok=True)
        copy_file(src, dst, DRY_RUN, source_tree=source_tree)
        copied += 1

        # Build the output index row (strip argo-private fields)
        out_row = {k: v for k, v in entry.items()
                   if k not in ('extraction_scope',)}
        index_rows.append(out_row)

    # v1.9.0 Round 3: filter member_of arrays so user vault has no dangling
    # references. Source vault keeps full historical refs; build extract only
    # carries refs to UIDs whose files are also shipping. Closes concierge B4
    # finding §3.2 (6 dangling parent references in shipped vault content).
    shipped_uids = {row['uid'] for row in index_rows if row.get('uid')}
    pruned_total = 0
    for row in index_rows:
        if isinstance(row.get('member_of'), list):
            original = row['member_of']
            filtered = [u for u in original if u in shipped_uids]
            n_pruned = len(original) - len(filtered)
            if n_pruned > 0:
                row['member_of'] = filtered
                pruned_total += n_pruned
        # Also strip agent_root_uid when it references a non-shipping UID.
        # Shipped vault/agents/ entries (e.g. the concierge 566770f7) carry
        # agent_root_uid pointing to studio-internal projects that don't ship.
        # Argus A118 2026-06-21 — extend dangling-ref filter to agent scalar refs.
        if row.get('agent_root_uid') and row['agent_root_uid'] not in shipped_uids:
            del row['agent_root_uid']
            pruned_total += 1
    if pruned_total > 0:
        print(f'  member_of dangling-ref filter: pruned {pruned_total} parent refs to non-shipping UIDs')

    if not DRY_RUN:
        os.makedirs(os.path.dirname(dst_index), exist_ok=True)
        with open(dst_index, 'w') as f:
            for row in index_rows:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')

    print(f'  Vault entries: {copied} copied, {missing} missing, {len(index_rows)} index rows')
    return copied, missing, index_rows


# step_5_copy_root_files: REMOVED v1.12.1 — replaced by manifest-driven Phase 3
# (build_from_manifest). Root-doc ship-artifact entries (UIDs 0132f318 AGENTS.md,
# 6cf8e659 README.md, 7f746921 CAPSULE.md, 93a75e93 STUDIO.md, ca667939 CLAUDE.md,
# 45233d71 START-TROPO.md, 5013db2a operating-agreement.md, 4a7e1c9b LICENSE
# [v1.12.1 NEW], 5b8f2d0c .cursorrules [v1.12.1 NEW], 6c9a3e1d .github/ [v1.12.1 NEW],
# f3473526 TROPO-CAPABILITIES.md) declare canonical_source under
# .tropo/templates/root-docs/ + .tropo/templates/ide-configs/ with output_path
# overrides relocating to recipient root. The manifest walker emits each file.
#
# RELEASE-NOTES.md remains a generated artifact (NOT a ship-artifact); per
# arch-spec 747c33c9 §1 Thesis the build-equivalence test confirms no functional
# regression. Generation logic moves to a v1.12.2 dedicated step
# (Talos-lane / future implementation); v1.12.1 ships without RELEASE-NOTES.md
# auto-generation — agent authors it before ship per existing v1.10/v1.11/v1.12
# practice.


# load_starter_vault_files + step_5b_copy_starter_vault_files: REMOVED v1.12.1 —
# the parallel argo-os/starter/ mirror walker is replaced by the manifest-driven
# Phase 3 (build_from_manifest). The recursive-ship-tagged behavior for vault/
# entries is declared by ship-artifact 3d21dbd1 and implemented by
# step_4_copy_ship_entries (index-driven, kept during MVP transition).
# Files tagged extraction_scope:ship outside vault/ would need their own
# ship-artifact entries — gap surfaced for v1.12.2 if any exist.
#
# step_6_create_skeleton: REMOVED v1.12.1 — replaced by manifest-driven Phase 3.
# Top-level structure-only directories (boards/, channels/, collections/,
# decisions/, playbooks/, projects/, settings/, system/) are created by
# ship-artifact entries with source_mode: structure-only (8 entries; UIDs
# 50a7c8d3, 53f289af, 854d7fb6, ae9e70fb, b772b854, c343a672, cf27103e,
# db3477d1). agents/ user-facing directory ships from agents-skeleton template
# via 0c93cf7a recursive-ship-all (covers governance files + visitors/ +
# directors/ + sa/ subdirs; agent-subdir bulk copy is handled by manifest walk).
# Runtime subdirectories (system/updates/applied|failed|pending,
# system/vault-steward, agents/.tropo-capsule/memory) are created on first
# use by other code paths — not needed at install time.


def step_3a_regenerate_catalogs():
    """Step 4c.1: Regenerate capability catalogs before kernel copy.

    Orpheus O17 finding e4c2f9a1 (2026-06-12): the generator moved from
    .tropo/scripts/generate-capability-catalogs.py → vault/tools/tropo-generate-capability-catalogs.py at v1.76
    but build-release.py had no regen step, causing catalogs to freeze at 2026-05-14.
    This step ensures .tropo/{tool,skill,sa-agent}-catalog.md is current-as-of-build
    so a new Studio agent can discover all ship-scoped tools.

    Must run BEFORE step_3_copy_kernel (which copies .tropo/ into the build).
    """
    catalog_gen = os.path.join(tropo_roots.VAULT_DIR, 'tools', 'tropo-generate-capability-catalogs.py')
    if not os.path.exists(catalog_gen):
        print(f'  ⚠ catalog generator not found at vault/tools/tropo-generate-capability-catalogs.py — catalogs NOT regenerated')
        return
    if DRY_RUN:
        print(f'  [DRY-RUN] Would run: python3 vault/tools/tropo-generate-capability-catalogs.py --apply')
        return
    import subprocess as _sp
    result = _sp.run(
        [sys.executable, catalog_gen, '--apply'],
        capture_output=True, text=True, cwd=str(tropo_roots.STUDIO_ROOT),
        stdin=_sp.DEVNULL, timeout=60,
    )
    if result.returncode != 0:
        print(f'  ⚠ catalog regen failed (exit {result.returncode}): {result.stderr[:200]}')
    else:
        lines = [l for l in (result.stdout or '').splitlines() if l.strip()]
        for l in lines[-3:]:
            print(f'  {l}')
        print(f'  ✓ capability catalogs regenerated (current-as-of-build)')



# Directories under vault/tools/ never worth shipping — build-time caches only,
# never the target of any .tropo/scripts/ shim. Excluded from the recursive walk.
VAULT_TOOLS_EXCLUDE_DIRS = {'__pycache__', '.pytest_cache'}

# Files under vault/tools/ that never ship, as posix paths relative to it. THIS Studio's accepted-failures
# list (dev-spec f0153453e447 AC10) names the reds this Studio has decided to live with, so a shipped Studio
# must start with none: the box carries no list at all, and `tropo-accepted-failures.py check` treats an
# absent list as the empty one (as does the capture, which archives the empty form). The path is read from
# the list's one home, never retyped here.
from lib.accepted_failures import LIST_REL as _ACCEPTED_FAILURES_REL  # noqa: E402
VAULT_TOOLS_EXCLUDE_FILES = {_ACCEPTED_FAILURES_REL[len('vault/tools/'):]}


def step_3b_copy_vault_tools(build_dir, source_tree=None):
    """Step 4c.2: Copy vault/tools/ wholesale alongside the kernel — RECURSIVELY.

    vault/tools/ holds the canonical tool implementations that .tropo/scripts/
    shims forward to. The shims ship as part of .tropo/ (step_3_copy_kernel);
    their targets must also ship or the scripting layer is dead in a stranger's
    download. Ships wholesale — not per-tool extraction_scope — per Argus A92
    ruling fdef56ea: the scripting layer is atomic infrastructure; per-tool
    tagging re-opens the exact omission bug.

    Ship-gap fix (G1, Argus A123 v1.78 artifact verification, 2026-07-02): this
    function did a SHALLOW os.listdir() copy — any subdirectory under
    vault/tools/ (lib/, tests/) was silently skipped (os.path.isfile() on a
    directory is False, no recursion). vault/tools/lib/tropo_update_namespace.py
    (the Gate-2 covenant predicate itself) and all 25+ files under
    vault/tools/tests/ (pre-existing regression gates: test_no_two_homes_gate.py,
    test_one_open_activation_gate.py, etc. — this predates Gate 2 entirely) had
    NEVER shipped to any customer studio. Fixed to walk recursively via os.walk,
    excluding known build-cache directories (VAULT_TOOLS_EXCLUDE_DIRS).

    Added: v1.63 P0 fix (Talos T12) per ruling fdef56ea + directive 03b17aaa.
    Fixed to recurse: v1.78 (Talos T23) per Argus A123 finding G1.
    """
    src_tools = os.path.join(assembly_vault_dir(source_tree), 'tools')
    dst_tools = os.path.join(build_dir, 'vault', 'tools')

    if not os.path.isdir(src_tools):
        print(f'  ✗ vault/tools/ not found at {src_tools} — scripting layer targets cannot ship',
              file=sys.stderr)
        # refusal: priced/false-success — the box seals with .tropo/scripts shims present and every vault/tools forward target absent, so the scripting layer is dead on a stranger's first invocation
        sys.exit(1)

    if not DRY_RUN:
        os.makedirs(dst_tools, exist_ok=True)

    copied = 0
    for root, dirs, files in os.walk(src_tools):
        prune_bytecode(dirs, files)
        dirs[:] = sorted(d for d in dirs if d not in VAULT_TOOLS_EXCLUDE_DIRS)
        for fname in sorted(files):
            src_file = os.path.join(root, fname)
            rel = os.path.relpath(src_file, src_tools)
            if rel.replace(os.sep, '/') in VAULT_TOOLS_EXCLUDE_FILES:
                continue   # this Studio's accepted-failures list: a shipped Studio starts with none
            dst_file = os.path.join(dst_tools, rel)
            copy_file(src_file, dst_file, DRY_RUN, source_tree=source_tree)
            copied += 1

    print(f'  vault/tools/: {copied} files copied recursively (scripting layer targets, incl. lib/ + tests/)')
    return copied


def step_3d_copy_vault_playbooks(build_dir, source_tree=None):
    """Step 4c.3: Copy vault/playbooks/ wholesale alongside the kernel.

    vault/playbooks/ holds the canonical playbook implementations that
    .tropo/playbooks/ thin-pointers target (the two-file pattern).
    The thin-pointers ship as part of the kernel (step_3_copy_kernel);
    their targets MUST ship or the boot contract is dead in a stranger's
    download. Ships wholesale mirroring the vault/tools/ logic (fdef56ea).

    Added: v1.70 fix (Talos T18) per Orpheus finding b1f9c3d2.
    """
    src_playbooks = os.path.join(assembly_vault_dir(source_tree), 'playbooks')
    dst_playbooks = os.path.join(build_dir, 'vault', 'playbooks')

    if not os.path.isdir(src_playbooks):
        print(f'  ✗ vault/playbooks/ not found at {src_playbooks} — playbook targets cannot ship',
              file=sys.stderr)
        # refusal: priced/false-success — the box ships .tropo/playbooks thin-pointers with no targets behind them, so first-boot activation dead-ends in a customer studio while the verdict says complete
        sys.exit(1)

    if not DRY_RUN:
        os.makedirs(dst_playbooks, exist_ok=True)

    copied = 0
    superseded = []
    for fname in sorted(os.listdir(src_playbooks)):
        src_file = os.path.join(src_playbooks, fname)
        if not os.path.isfile(src_file):
            continue
        # v1.95 (Metis G121 ruling 2026-09-05 23:51Z on Orpheus O38's classification,
        # landed by Argus A172): SUPERSEDED PLAYBOOKS DO NOT SHIP. Exclusion by the
        # file's own `status: superseded` declaration, never a widened skip list.
        # Three superseded playbooks (7f2efd7c, f4a81b29, 71f186cf) carried 20 of
        # the 55 dead shipped instruction paths the doc-currency gate found on the
        # v1.94 box: a superseded procedure's dead references are not content to
        # cure, they are a file that should not be in a stranger's download. The
        # manifest channel already refused them (status-gated); this wholesale
        # channel was the one shipping them.
        if _playbook_status(src_file) == 'superseded':
            superseded.append(fname)
            continue
        dst_file = os.path.join(dst_playbooks, fname)
        copy_file(src_file, dst_file, DRY_RUN, source_tree=source_tree)
        copied += 1

    print(f'  vault/playbooks/: {copied} files copied (playbook targets); '
          f'{len(superseded)} superseded excluded by declaration'
          + (': ' + ', '.join(superseded) if superseded else ''))
    return copied


def _playbook_status(path):
    """The `status:` a playbook declares in its own frontmatter ('' if none) -- read
    from the file, never from the index: a build must not depend on a per-machine
    projection to decide what ships."""
    try:
        with open(path, encoding='utf-8') as fh:
            head = fh.read(4096)
    except OSError:
        return ''
    if not head.startswith('---'):
        return ''
    fm = head.split('\n---', 1)[0]
    m = re.search(r'^status:\s*[\'"]?([A-Za-z_-]+)', fm, re.MULTILINE)
    return m.group(1).strip().lower() if m else ''


def step_3e_copy_vault_updates(build_dir, source_tree=None):
    """Step 4c.4: Copy vault/updates/ wholesale alongside the kernel — RECURSIVELY.

    Ship-gap fix (G2, Argus A123 v1.78 artifact verification, 2026-07-02): the
    update apply state machine (re-homed from the dissolved system/updates/ at
    Gate 2, dev-spec fc4874f4) was not shipping at all — a fresh v1.78 studio
    would have neither the old system/updates/ tree (retired — 2 stale
    ship-artifact entries sourcing from vault/templates/root-docs/system/updates/
    were still manufacturing it every build; see assert_no_stale_system_dir())
    nor the new vault/updates/ one, while the
    concierge (v1.5.0) and the apply-update playbook (v2.2) both point at
    vault/updates/ unconditionally. Ships wholesale mirroring the
    vault/tools/ / vault/playbooks/ pattern (ruling fdef56ea: infrastructure
    the runtime unconditionally depends on ships atomically, not per-file
    extraction_scope). Recursive from the start (walks pending/applied/failed/
    receipts/ and their keeper files) — G1 proved a shallow copy silently drops
    subdirectories.

    Added: v1.78 (Talos T23) per Argus A123 finding G2.
    """
    src_updates = os.path.join(assembly_vault_dir(source_tree), 'updates')
    dst_updates = os.path.join(build_dir, 'vault', 'updates')

    if not os.path.isdir(src_updates):
        print(f'  ✗ vault/updates/ not found at {src_updates} — update apply state machine cannot ship',
              file=sys.stderr)
        # refusal: priced/false-success — the box ships without the update apply state machine the concierge references unconditionally, so a studio can download an update and has nothing to apply it with
        sys.exit(1)

    if not DRY_RUN:
        os.makedirs(dst_updates, exist_ok=True)

    copied = 0
    skipped_manifest_copy = False
    for root, dirs, files in os.walk(src_updates):
        prune_bytecode(dirs, files)
        dirs[:] = sorted(dirs)
        for fname in sorted(files):
            src_file = os.path.join(root, fname)
            rel = os.path.relpath(src_file, src_updates)
            # A7 (4e9ce4cc, v1.94 Stream 1): the box must NOT carry the
            # discovery manifest. It is a dev copy that names its own version
            # current, so a fresh install reading it believes it is one
            # release behind on day one — a customer-visible defect measured
            # on the shipped v1.93 box. The box's version truth is
            # .tropo/version.md plus the FIRST manifest fetch (update-source
            # addresses it); no shipped copy is the cure. Only the manifest:
            # the rest of vault/updates/ is the apply state machine this step
            # exists to ship.
            if rel == 'updates-manifest.json':
                skipped_manifest_copy = True
                continue
            # The folder ships; this Studio's own apply receipts never do.
            if (rel.replace(os.sep, '/').startswith('receipts/')
                    and package_state_exclusions.is_studio_state(
                        'vault/updates/' + rel.replace(os.sep, '/'))):
                continue
            dst_file = os.path.join(dst_updates, rel)
            copy_file(src_file, dst_file, DRY_RUN, source_tree=source_tree)
            copied += 1

    if skipped_manifest_copy:
        print('  updates-manifest.json: EXCLUDED from the box (A7 — a shipped dev '
              'copy makes fresh installs believe they are behind; version truth is '
              '.tropo/version.md + the fetched manifest)')
    print(f'  vault/updates/: {copied} files copied recursively (update apply state machine)')
    return copied


def step_3c_assert_forward_targets(build_dir):
    """Step 4c.3: Assert every .tropo/scripts/ shim's vault/tools/ target is present.

    Scans every .py file in the build's .tropo/scripts/. For each that references
    vault/tools/<uid>.py (in any comment or code), asserts that file exists in
    the build's vault/tools/. Fails the build if any forward-target is missing.

    This is the load-bearing half of ruling fdef56ea: even if ship-scoping ever
    changes, this guard makes 'shipped shim with dead target' structurally
    impossible at build time — caught here, never by a stranger.

    Added: v1.63 P0 fix (Talos T12) per ruling fdef56ea + directive 03b17aaa.
    """
    import re as _re
    # accepts-both (UID_SHAPES): Stage B mints 12-hex tool uids; a shim referencing
    # vault/tools/<12-hex-uid>.py must still be resolved by this forward-target guard.
    _UID_PATTERN = _re.compile(r'vault/tools/(%s)\.py' % UID_HEX_PATTERN)

    scripts_dir = os.path.join(build_dir, '.tropo', 'scripts')
    tools_dir = os.path.join(build_dir, 'vault', 'tools')

    if DRY_RUN:
        # In dry-run, scan the source dirs (build dirs don't exist yet).
        scripts_dir = os.path.join(tropo_roots.STUDIO_ROOT, '.tropo', 'scripts')
        tools_dir = os.path.join(tropo_roots.VAULT_DIR, 'tools')
        print(f'  [DRY-RUN] Forward-target guard: scanning source dirs')

    if not os.path.isdir(scripts_dir):
        print(f'  ⚠ .tropo/scripts/ not found — forward-target guard skipped')
        return

    dead = []
    checked = 0
    for fname in sorted(os.listdir(scripts_dir)):
        if not fname.endswith('.py'):
            continue
        try:
            with open(os.path.join(scripts_dir, fname), 'r') as f:
                content = f.read()
        except Exception:
            continue
        for uid in _re.findall(_UID_PATTERN, content):
            checked += 1
            target = os.path.join(tools_dir, f'{uid}.py')
            if not os.path.exists(target):
                dead.append((fname, uid))

    if dead:
        print(f'\n  ✗ BUILD REFUSED — forward-target guard: {len(dead)} dead forwarder(s):',
              file=sys.stderr)
        for shim, uid in dead:
            print(f'    .tropo/scripts/{shim} → vault/tools/{uid}.py — MISSING', file=sys.stderr)
        print(f'    Ensure vault/tools/ ships every target referenced by .tropo/scripts/ shims.',
              file=sys.stderr)
        # refusal: priced/false-success — the release seals with named, apparently-working shims whose targets are not in the box, so the failure surfaces only when a stranger runs the tool
        sys.exit(1)

    print(f'  Forward-target guard: {checked} shim→target pair(s) checked — all present')


# ── The tree-resident files the manifest channel does not carry ──────────────
# These three steps were inline in main() until 2026-09-08 and were therefore
# unreachable from anywhere else. tropo-build-candidate-box.py calls the named
# emitters and could not call these, so every candidate box ever built was
# missing all seven files they place -- including `.tropo-studio/mission-brief.md`,
# a Required:Yes boot read. Three of the twelve box gates then refused on the
# builder's gap rather than on the product (task f0158df832b1, the keystone).
#
# One producer, two callers: the release build and the candidate build now run
# the SAME functions, so the two boxes cannot drift on this content again.
# Hand-copying the seven filenames into the candidate builder would have
# recreated the two-producers defect in a smaller form; the task said so and it
# is the studio's costliest family. `test_candidate_builder_parity.py` asserts
# the inclusion direction with a mutation control.
# [talos-t65, 2026-09-08]


def step_5c_copy_changelog(build_dir, source_tree=None):
    """The public user-facing changelog (Keep a Changelog), studio → box root.

    RELEASE-NOTES.md deliberately does NOT ship (Mike-ruled 2026-08-15, weld
    batch cb194126 AC1). It describes the LIVING product -- release history keeps
    growing after the zip is sealed -- so an immutable artifact carrying it is
    stale by physics, not by neglect: v1.87 shipped a copy two releases out of
    date, and no freshness weld can fix a document whose subject moves after the
    box closes. Its live home is the website. CHANGELOG.md is the in-box answer
    to "what is this version", and it is frozen-and-accurate forever because it
    describes THIS box. The studio still authors RELEASE-NOTES.md at every ship
    (the validator's version-section check reads the studio copy, not the box).

    The ship gate (require_release_authorization with version) enforces this file
    is current before upload is authorized (Metis G83 anti-drift gate, v1.74).
    """
    cl_src = os.path.join(assembly_source_tree(source_tree), 'CHANGELOG.md')
    if os.path.exists(cl_src):
        cl_dst = os.path.join(build_dir, 'CHANGELOG.md')
        copy_file(cl_src, cl_dst, DRY_RUN, source_tree=source_tree)
        print('  CHANGELOG.md: copied from argo-os/CHANGELOG.md to build root')
    else:
        print(f'  ⚠ CHANGELOG.md not found at {cl_src} — ship gate will block until it exists')


# D2 — folder-mirror AGENTS.md + package.json (dev-spec f8b51f4d D2, v1.74).
# These files exist in the studio but the manifest-driven Phase 3 doesn't ship them.
# channels/AGENTS.md, context/AGENTS.md, operating-agreement/AGENTS.md: required by the
# AGENTS_MD_REQUIRED_DIRS check in the validator; their absence causes FAIL in release.
# package.json: ships so a downloader's `npm test` (the studio health check) actually runs.
# Each entry is (source_rel_path, dest_dir[, dest_name]). dest_name defaults to
# the source basename; supply it explicitly when the SHIPPED filename must differ
# from the source filename (source ≠ dest).
D2_FOLDER_MIRROR_FILES = [
    ('package.json', ''),                                    # root → root
    (os.path.join('vault', 'templates', 'agents-skeleton', 'AGENTS.md'),
     'agents'),
    (os.path.join('vault', 'templates', 'agents-skeleton', 'CAPSULE.md'),
     'agents'),  # the existing agents contract requires its ruled folder capsule
    (os.path.join('channels', 'AGENTS.md'), 'channels'),
    (os.path.join('context', 'AGENTS.md'), 'context'),
    (os.path.join('operating-agreement', 'AGENTS.md'), 'operating-agreement'),
    # NOTE: the mission-brief boot slot is seeded AFTER step_7_create_vault_skeleton
    # (step_7_1_seed_mission_brief_slot), NOT here — its destination now lives inside
    # .tropo-studio/, which step_7 rmtree's + recreates, so a copy placed in this
    # pre-skeleton loop would be clobbered. Relocated from context/ per task 2ffda37e
    # defect #4 (Mike-approved).
]


def step_5d_copy_folder_mirror_files(build_dir, source_tree=None):
    """D2: the folder-level AGENTS.md contracts and package.json."""
    for _entry in D2_FOLDER_MIRROR_FILES:
        rel_path, dest_dir = _entry[0], _entry[1]
        dest_name = _entry[2] if len(_entry) > 2 else os.path.basename(rel_path)
        src = os.path.join(assembly_source_tree(source_tree), rel_path)
        if os.path.exists(src):
            dst_folder = os.path.join(build_dir, dest_dir) if dest_dir else build_dir
            if not DRY_RUN:
                os.makedirs(dst_folder, exist_ok=True)
            dst = os.path.join(dst_folder, dest_name)
            copy_file(src, dst, DRY_RUN, source_tree=source_tree)
            print(f'  D2: {rel_path} → build root/{os.path.join(dest_dir, dest_name) if dest_dir else dest_name}')
        else:
            print(f'  ⚠ D2: {rel_path} not found at {src} — skipped')


def step_7_1_seed_mission_brief_slot(build_dir, source_tree=None):
    """Step 7.1 — Seed the mission-brief boot slot (task 2ffda37e defects #1+#4).

    Ship the GENERIC <FILL> TEMPLATE, not Argo's real internal mission brief, into the
    authoritative boot slot .tropo-studio/mission-brief.md (activation playbook Step 2.3
    + Tier 2 read at every boot; relocated from context/ per Mike's decision, defect #4).
    MUST run AFTER step_7_create_vault_skeleton: that step rmtree's + recreates
    .tropo-studio/ from the skeleton, so a copy placed in the pre-skeleton D2 loop would
    be clobbered. Sourcing the single canonical template (no content duplication) keeps
    the boot read resolvable while shipping only <FILL: …> placeholders. Argo's real
    brief (.tropo-studio/mission-brief.md, extraction_scope: argo-reference) never ships;
    it ships separately as the labeled example (vault/templates/examples/mission-brief.example.md)
    — do not touch that.
    """
    _mb_src = os.path.join(assembly_vault_dir(source_tree), 'templates', 'root-docs', 'mission-brief.template.md')
    _mb_dst = os.path.join(build_dir, '.tropo-studio', 'mission-brief.md')
    if not os.path.exists(_mb_src):
        # refusal: misuse — the source mission-brief template is absent; missing input, and assert_mission_brief_slot re-checks the box
        raise SystemExit(
            f'Mission-brief template not found at {_mb_src}.\n'
            f'The boot slot .tropo-studio/mission-brief.md is a Required:Yes read at Step 2.3 of the\n'
            f'activation playbook (99341618) and a Tier-2 read-at-every-boot (cf8c3be9) — shipping a box\n'
            f'without it makes every customer agent hit a missing required read on first boot.\n'
            f'Path-base / tier-reachability failure — halting rather than silent-skipping, '
            f'per ADR-032 amendment 2026-04-19.'
        )
    # The slot is GENERATED from the template, not a copy of a shipped path: the template's
    # own ship-artifact (d340faf1) is DENY so the template never ships at its template path,
    # and without a named exemption the resolver refused this copy on every v1.94 build attempt
    # (census: deny-pruned by d340faf1) while this step still printed success; the end guard
    # assert_mission_brief_slot then failed the build. Named exemption, never silent (GENERATED
    # in the census); the guard still verifies the slot IS the generic template. metis-g119, 2026-09-04.
    copy_file(_mb_src, _mb_dst, DRY_RUN,
              verdict_exempt='mission-brief boot slot seeded from the generic template (task 2ffda37e); '
                             'the template path stays DENY by d340faf1; assert_mission_brief_slot checks the content', source_tree=source_tree)
    print('  Mission-brief slot: template → build root/.tropo-studio/mission-brief.md')


def step_7_2_seed_score_formula_doctrine(build_dir, source_tree=None):
    """Step 7.2 — place the memory score-formula doctrine (ship-artifact f0155122c0b8).

    MUST run AFTER step_7_create_vault_skeleton, for exactly the reason step_7_1
    above must: that step rmtree's and recreates .tropo-studio/ from the skeleton,
    so anything placed in the pre-skeleton direct-copy loop is deleted before the
    box is sealed.

    MEASURED, not assumed. metis-g126 built from HEAD 2026-09-08 and found the
    walk reporting 29 direct-copy entries read — including this one — while the
    file was still absent from the box. This is the only direct-copy entry whose
    destination lives under .tropo-studio/, which is why it is the only one the
    skeleton step could eat, and why the defect survived six releases without
    anyone noticing a copy that reported success.

    Sourced from the canonical doctrine, NOT duplicated into the skeleton
    template. The other available cure was to add the file to
    vault/templates/.tropo-studio-skeleton/, which works and is one line shorter,
    and was rejected: it would put a second copy of live content inside a template
    tier, free to drift from the real one, which is the studio's most expensive
    defect family. One source, placed late.

    The shipped memory curator (session-agent 50c0bdce) reads this path at boot —
    it is a Required read, not a nicety, and its absence is why beat 4 of the
    first-day walk could not score.

    Implemented by talos-t66 on Mike's explicit authorization 2026-09-08, after
    argus-a175 (owner of the record) set it down mid-retirement. Ownership of
    f0155122c0b8 remains his line's; this is implementation, not adoption.
    """
    _sfd_src = os.path.join(assembly_source_tree(source_tree), '.tropo-studio',
                            'score-formula-doctrine.md')
    _sfd_dst = os.path.join(build_dir, '.tropo-studio', 'score-formula-doctrine.md')
    if not os.path.exists(_sfd_src):
        # refusal: priced/false-success — the box seals without a document the
        # shipped curator reads at boot, and the build reports a complete release.
        raise SystemExit(
            f'Score-formula doctrine not found at {_sfd_src}.\n'
            f'The shipped memory curator (50c0bdce) reads '
            f'.tropo-studio/score-formula-doctrine.md at boot; a box without it '
            f'cannot rank memory at all.\n'
            f'Path-base / tier-reachability failure — halting rather than '
            f'silent-skipping, per ADR-032 amendment 2026-04-19.'
        )
    os.makedirs(os.path.dirname(_sfd_dst), exist_ok=True)
    copy_file(_sfd_src, _sfd_dst, DRY_RUN,
              verdict_exempt='score-formula doctrine placed after the skeleton step '
                             '(ship-artifact f0155122c0b8); the pre-skeleton copy is '
                             'destroyed by step_7_create_vault_skeleton', source_tree=source_tree)
    print('  Score-formula doctrine: → build root/.tropo-studio/score-formula-doctrine.md')


def step_7_create_vault_skeleton(build_dir, source_tree=None):
    """Step 4g: Copy the .tropo-studio/ skeleton template into the release.

    Per 2026-04-20 amendment (Vela V31 per Mike direction), the .tropo-studio/
    skeleton is a proper template that ships a structured vault-admin tier,
    not ad-hoc stubs. Template lives at .tropo/templates/.tropo-studio-skeleton/
    and is copied wholesale into the build.

    This closes the Tier Reachability ship gap — a new user unzipping the
    release now has every Tier 2 file the v2.2 activation playbook expects,
    so first-boot activation doesn't HALT.

    Fail-loud on template missing, per ADR-032 Tier Reachability amendment:
    declared-present-but-unreachable halts the build instead of silent-skip.
    """
    skeleton_src = os.path.join(assembly_vault_dir(source_tree), 'templates', '.tropo-studio-skeleton')  # ADR-045: moved from .tropo/templates/ (v1.21.0)
    vault_dst = os.path.join(build_dir, '.tropo-studio')

    if not os.path.exists(skeleton_src):
        # refusal: priced/false-success — the box seals with no .tropo-studio tier, so a new user's first boot halts on missing Tier 2 files while the build reported a complete release
        raise SystemExit(
            f'.tropo-studio/ skeleton template not found at {skeleton_src}.\n'
            f'Expected location per Tropo-OS convention (vault/templates/.tropo-studio-skeleton/).\n'
            f'If this vault predates Tropo-OS v1.2, install or update.\n'
            f'Path-base / tier-reachability failure — halting rather than silent-skipping, '
            f'per ADR-032 amendment 2026-04-19.'
        )

    if not DRY_RUN:
        # Remove any pre-existing destination to ensure clean copy
        if os.path.exists(vault_dst):
            shutil.rmtree(vault_dst)

    # v1.94 Stream 5 (B-1): this used shutil.copytree, which walked straight past the
    # verdict chokepoint. It is one of the six wholesale emitters AC1 names, so the
    # census was structurally blind to every file in it -- a hole of exactly the shape
    # the spec describes as "a census that cannot see 749 files is not a census."
    # Converted to a per-file walk through copy_file so the skeleton is ruled like
    # everything else. The ignore-patterns behaviour is preserved by prune_bytecode.
    file_count = 0
    for root, dirs, files in os.walk(skeleton_src):
        prune_bytecode(dirs, files)
        for fname in sorted(files):
            src_file = os.path.join(root, fname)
            rel = os.path.relpath(src_file, skeleton_src)
            dst_file = os.path.join(vault_dst, rel)
            if not DRY_RUN:
                os.makedirs(os.path.dirname(dst_file), exist_ok=True)
            copy_file(src_file, dst_file, DRY_RUN, source_tree=source_tree)
            file_count += 1

    print(f'  .tropo-studio/: skeleton copied from template ({file_count} files, verdict-ruled)')


def step_8_write_version(build_dir, new_version):
    """Step 4h: Write the canonical bare one-line version contract."""
    dst = os.path.join(build_dir, '.tropo', 'version.md')
    if not DRY_RUN:
        with open(dst, 'w') as f:
            f.write(f'v{new_version}\n')
    print(f'  Version file: v{new_version}')


# Version-stamping targets — stranger-facing files that must claim the same
# Tropo-OS version as .tropo/version.md at build time. Prevents the
# stranger-visible drift that v1.3.0 ship surfaced (7+ files declaring 3
# different versions on the same zip).
#
# Each entry: (relative_path_in_build, regex_pattern, replacement_template).
# {version} in the replacement is substituted with the new version at build.
# Patterns target ONLY stranger-facing version-claim sites — NOT historical
# changelog entries, NOT the concierge's own version declarations.
#
# Added 2026-04-22 by Vela V33 as v1.3.1 Stream 1 D1.1 deliverable.
VERSION_STAMP_SITES = [
    ('.tropo/TROPO-CONTROL.md', r'tropo_version:\s*"\d+\.\d+\.\d+"', 'tropo_version: "{version}"'),
    (
        '.tropo/TROPO-CONTROL.md',
        r'(\| Tropo-OS version \| )\d+\.\d+\.\d+',
        r'\g<1>{version}',
    ),
    ('.tropo/concierge/activate.md', r'\*Tropo Concierge \| Tropo-OS v\d+\.\d+\.\d+\*', '*Tropo Concierge | Tropo-OS v{version}*'),
    # package.json ships (D2: `npm test` runs in the box) and carried
    # "version": "1.33.0" in the sealed v1.95 candidate #2 -- Vela's harness
    # record f015570b8fd9, a false claim in what ships (G123, 2026-09-06 B1).
    ('package.json', r'"version":\s*"\d+\.\d+\.\d+"', '"version": "{version}"'),
]
# f015450313f2/f015f5391494 (2026-09-01): README.md and START-TROPO.md no
# longer carry a "Tropo-OS vX.Y.Z" claim — README.md carries none at all,
# START-TROPO.md points readers at the canonical `.tropo/version.md` instead
# of duplicating the number, which is the drift-proof shape this stamp step
# exists to approximate elsewhere. Both removed as sites: stamping them
# would either match nothing forever (a check that cannot return healthy)
# or reintroduce the duplicate-claim class this step is meant to prevent.
# `boards/CAPSULE.md` never existed at this path in the repo's history —
# a dead entry from the start, not a rotted one. The TROPO-CONTROL.md table
# row's pattern is widened (capture + backreference) to survive the
# parenthetical explanation already living in that cell, rather than
# clobbering it on stamp.
# 2026-09-16 (talos-t82, Argus A182 bus evt_b51c083be28ac6fe_00000936): AGENTS.md and
# operating-agreement.md removed as sites, the same reason as above. The box ships them
# from vault/templates/root-docs, where AGENTS.md says its tropo_version field was removed
# at v1.43.0 and operating-agreement.md carries no version at all; measured in the shipped
# v1.98.0 zip and a rebuild, neither matched, so every correct build warned "matched
# nothing". The studio's own AGENTS.md still carries the field, which is why a check
# against the live tree matched all six; this step stamps boxes, not the studio.


def step_8b_stamp_versions(build_dir, new_version):
    """Step 4h.5: stamp Tropo-OS version strings across stranger-facing files.

    Enforces version consistency between .tropo/version.md and all other
    version-claim sites. Prevents stranger-visible drift.
    """
    total = 0
    for rel_path, pattern, replacement_tmpl in VERSION_STAMP_SITES:
        path = os.path.join(build_dir, rel_path)
        if not os.path.exists(path):
            print(f'  WARN: version stamp site missing: {rel_path}', file=sys.stderr)
            continue
        try:
            with open(path, 'r') as f:
                text = f.read()
        except Exception as exc:
            print(f'  WARN: version stamp site unreadable: {rel_path} ({exc})', file=sys.stderr)
            continue
        replacement = replacement_tmpl.replace('{version}', new_version)
        new_text, n = re.subn(pattern, replacement, text)
        if n > 0:
            if not DRY_RUN:
                with open(path, 'w') as f:
                    f.write(new_text)
            total += n
            print(f'  Version stamp: {rel_path} — {n} sites -> v{new_version}')
        else:
            print(
                f'  WARN: version stamp site matched nothing: {rel_path} '
                f'(pattern: {pattern})',
                file=sys.stderr,
            )
    print(
        f'  Version stamping: {total} total stamps at v{new_version} '
        f'(of {len(VERSION_STAMP_SITES)} configured sites)'
    )
    return total


def step_9b_regenerate_tropo_nav(build_dir):
    """v1.5 S2 (Truthful Ship): regenerate 00-tropo-nav/ from the SHIPPED ledger.

    Without this step, 00-tropo-nav/ ships as a stale snapshot from whatever
    source-vault state existed when the build started — symlinks point at content
    that may have been retagged out of ship-scope. Mike Maziarz cold-boot of
    v1.4.4 (2026-05-03) caught this directly. v1.5 closes it structurally.

    Two sub-steps:
      9b.1 — Run rebuild-vault.py against the build dir to regenerate
             00-index.jsonl + 00-project-tree.jsonl from the SHIPPED ledger
             (the build's vault/files/ — only entries that survived the scope walker).
      9b.2 — Run rehydrate.py against the freshly-rebuilt build ledger to produce
             00-tropo-nav/ with symlinks pointing at SHIPPED entries only.
    """
    build_nav = os.path.join(build_dir, '00-tropo-nav')
    if os.path.exists(build_nav):
        shutil.rmtree(build_nav)
        print('  Removed pre-existing 00-tropo-nav/ from build dir (will regenerate from shipped ledger)')

    rebuild_path = os.path.join(build_dir, 'vault', 'tools', 'tropo-rebuild-vault.py')  # rebuild-vault (v1.56 migrated)
    rehydrate_path = os.path.join(build_dir, 'vault', 'tools', 'tropo-rehydrate.py')  # rehydrate (v1.56 migrated). RT1 fix argus-a118 2026-06-21: was .tropo/scripts/rehydrate.py — moved at v1.56, so nav regen silently skipped + a fresh download shipped with no 00-tropo-nav. Mirrors L998 (rebuild-vault at vault/tools/).

    if not os.path.exists(rebuild_path):
        print(f'  ⚠ rebuild-vault.py not found at {rebuild_path} — 00-tropo-nav/ NOT regenerated')
        return
    if not os.path.exists(rehydrate_path):
        print(f'  ⚠ rehydrate.py not found at {rehydrate_path} — 00-tropo-nav/ NOT regenerated')
        return

    if DRY_RUN:
        print(f'  [DRY-RUN] Would regenerate 00-index.jsonl + 00-project-tree.jsonl + 00-tropo-nav/ via build dir tools')
        return

    import subprocess

    # Step 4 writes a provisional current index for the manifest walker. It is
    # not a complete index generation: no archive/SQLite/meta companions exist,
    # so the transactional index writer correctly refuses to adopt it. The
    # build directory is scratch output, not user state; clear that provisional
    # generation before asking the shipped rebuilder to derive the authoritative
    # current+archive pair and navigation from shipped source files.
    for rel in (
        'vault/00-index.jsonl',
        'vault/00-archive-index.jsonl',
        'vault/00-index.sqlite',
        'vault/00-project-tree.jsonl',
        '.tropo-studio/locks/index-surfaces.meta.json',
        '.tropo-studio/locks/index-surfaces.ratchet.json',
    ):
        candidate = os.path.join(build_dir, rel)
        if os.path.isfile(candidate):
            os.unlink(candidate)

    # 9b.1: rebuild-vault.py against build dir (writes 00-index.jsonl + 00-project-tree.jsonl
    # from the shipped vault files only — eats our own dogfood for v1.5 S5 ports)
    # --no-genesis (v1.95 Spine A AC1, f015de6b3a18): this rebuild runs INSIDE the
    # assembled box. Without the flag it minted .tropo/studio-identity.md and the
    # starter vault-entity + 01-studio-inbox pair into the box, which is why every
    # v1.94 zip shipped studio_id b4e250caf19a. The box ships no identity; the
    # customer genesises their own at first boot (Mike ruled 2026-09-05,
    # f015e5ee0ede §RULED). assert_no_studio_identity() below proves it before the zip.
    result = subprocess.run(
        ['python3', rebuild_path, '--apply', '--no-genesis', '--vault-path', build_dir],
        cwd=build_dir,
        capture_output=True,
        text=True,
    )
    # Exit 8 is rebuild's documented "index written; substrate has known FAIL findings"
    # signal (B8, v1.62) — the write SUCCEEDED. Treating it as failure here deleted the
    # provisional index (clearing loop above) and then shipped an indexless box that the
    # L2 harness caught at v1.88 (FAIL 9/11, vault/00-index.jsonl MISSING). Only genuinely
    # non-8 exits abort the regeneration.
    if result.returncode not in (0, 8):
        print(f'  ⚠ rebuild-vault.py exited {result.returncode}')
        if result.stderr:
            print(f'    stderr: {result.stderr[:300]}')
        return
    else:
        # Echo a one-line summary
        for line in result.stdout.splitlines():
            if 'Wrote' in line or 'records' in line.lower():
                print(f'    {line.strip()}')

    # 9b.2: rehydrate.py against freshly-rebuilt build ledger
    result = subprocess.run(
        ['python3', rehydrate_path, '00-tropo-nav', '--vault-path', build_dir],
        cwd=build_dir,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f'  ⚠ rehydrate.py exited {result.returncode}')
        if result.stderr:
            print(f'    stderr: {result.stderr[:300]}')
    else:
        # Count what was generated
        nav_root = os.path.join(build_dir, '00-tropo-nav')
        if os.path.exists(nav_root):
            counts = {}
            for sub in ('00-tropo-active', '00-tropo-all', '00-tropo-archived'):
                p = os.path.join(nav_root, sub)
                if os.path.isdir(p):
                    counts[sub] = len(os.listdir(p))
            count_str = ', '.join(f'{k}: {v}' for k, v in counts.items())
            print(f'  Regenerated 00-tropo-nav/ from shipped ledger ({count_str})')


# ─── Vendor-ref manifest (S1, v1.80 re-build) ───────────────────────────────
# The v1.80 customer-mode health surface (tropo-validate.py --customer) needs to
# classify a not-in-index UID reference as an "expected vendor outward-ref" vs a
# "real defect" using DATA, not guesswork. Prior to this fix, no such data existed
# — customer-mode just reused the pre-build release_mode's blanket "not in subset
# index -> safe by construction" downgrade, which swallowed a planted genuinely-
# broken ref (refs:[ffffffff]) as INFO. This step builds the manifest: the set of
# UID references from shipped files that point at real, legitimately-existing
# source-studio UIDs that simply didn't ship (studio-internal, not customer-facing).
# A ref that resolves to nothing anywhere in the source studio is NOT a vendor ref
# — it's excluded from the manifest, so customer-mode will still [FAIL] it.

_VENDOR_MANIFEST_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---", re.DOTALL)
# accepts-both (UID_SHAPES): a 12-hex studio-internal uid was wrongly excluded
# from the vendor-ref manifest by this 8-only literal, so customer-mode then
# failed it as a defect instead of recognizing it as a legitimate unshipped ref.
_VENDOR_MANIFEST_UID_RE = re.compile(r'^(?:%s)$' % UID_HEX_PATTERN)
# The identity fields the walker skips are lib/identifier_fields.py IDENTIFIER_FIELDS, the ONE set the
# validator's check_uid_cross_references imports too. This file kept its own frozenset "mirroring" the
# validator's until they drifted (close_change_id was in neither) and the candidate's packaged self-test
# went red; a mirror of a set is a second set.
from lib.identifier_fields import IDENTIFIER_FIELDS  # noqa: E402
from lib.python_docstring_metadata import split_py_docstring_frontmatter  # noqa: E402
_VENDOR_MANIFEST_EXCLUDE_TOP = {'node_modules', '.git', 'archive', 'recycle', 'releases'}


def _vendor_manifest_split_frontmatter(text):
    m = _VENDOR_MANIFEST_FRONTMATTER_RE.match(text)
    return m.group(1) if m else None


def _vendor_manifest_governed_files(root_path):
    """Yield Markdown entries and Python-hosted tool entries."""
    for path in root_path.rglob('*'):
        if not path.is_file() or path.suffix not in {'.md', '.py'}:
            continue
        try:
            rel = path.relative_to(root_path)
        except ValueError:
            continue
        if rel.parts and rel.parts[0] in _VENDOR_MANIFEST_EXCLUDE_TOP:
            continue
        yield path


def _vendor_manifest_file_frontmatter(path):
    try:
        text = path.read_text(errors='replace')
    except OSError:
        return None
    if path.suffix == '.py':
        return split_py_docstring_frontmatter(text)
    return _vendor_manifest_split_frontmatter(text)


def _vendor_manifest_uid_value(node):
    if isinstance(node, str):
        candidate = node
    elif isinstance(node, int) and not isinstance(node, bool):
        candidate = str(node)
    else:
        return None
    return candidate if _VENDOR_MANIFEST_UID_RE.match(candidate) else None


def _vendor_manifest_walk_for_uids(node, hits, at_root=False):
    """Recursively collect UID-shaped strings, mirroring tropo-validate.py's
    check_uid_cross_references._walk_for_uids exclusions (root uid: + identity
    fields skipped — those are self-identity, not graph references)."""
    if isinstance(node, dict):
        for key, value in node.items():
            key_str = str(key) if key is not None else ''
            if key_str in IDENTIFIER_FIELDS:
                continue
            if key_str == 'uid' and at_root:
                continue
            _vendor_manifest_walk_for_uids(value, hits, at_root=False)
    elif isinstance(node, list):
        for item in node:
            _vendor_manifest_walk_for_uids(item, hits, at_root=False)
    else:
        uid = _vendor_manifest_uid_value(node)
        if uid:
            hits.append(uid)


def _vendor_manifest_collect_all_uids(root):
    """All uid: frontmatter values in Markdown/Python surfaces under `root`, same exclusions as
    tropo-validate.py main()'s full-studio UID sweep (node_modules/.git/archive/
    recycle/releases skipped; non-governed)."""
    uids = set()
    root_path = Path(root)
    if not root_path.is_dir():
        return uids
    for governed_file in _vendor_manifest_governed_files(root_path):
        fm_text = _vendor_manifest_file_frontmatter(governed_file)
        if not fm_text:
            continue
        try:
            fm = yaml.safe_load(fm_text)
        except yaml.YAMLError:
            continue
        if not isinstance(fm, dict):
            continue
        uid = _vendor_manifest_uid_value(fm.get('uid'))
        if uid:
            uids.add(uid)
    return uids


def _vendor_manifest_collect_referenced_uids(root):
    """All UID-shaped reference values (any field, any nesting) across every
    shipped .md/.py file under `root`, excluding self-identity per the walker."""
    refs = set()
    root_path = Path(root)
    if not root_path.is_dir():
        return refs
    for governed_file in _vendor_manifest_governed_files(root_path):
        fm_text = _vendor_manifest_file_frontmatter(governed_file)
        if not fm_text:
            continue
        try:
            fm = yaml.safe_load(fm_text)
        except yaml.YAMLError:
            continue
        if not isinstance(fm, dict):
            continue
        hits = []
        _vendor_manifest_walk_for_uids(fm, hits, at_root=True)
        refs.update(hits)
    return refs



def step_9b2_render_studio_map(build_dir):
    """v1.95 Spine A AC8, build-step half (f015de6b3a18; plan f015ba71c711 row A5,
    Mike: "I want it shipped. If we ship it with a release, it should be clean.").

    Render the Studio Map INSIDE the box, with the box's own renderer, against the
    box's own governed files (never an index, f015bd6183c8), in --box mode: no
    overlay, no identity, no absolute path from this machine. The output lands at
    boards/po/studio-map.html in the box; boards/ ships explicit-children only, so
    nothing else puts it there. The render is derived, never copied from this
    studio: a copied render would carry Argo's counts and Argo's fingerprint.

    Refuses the build on a failed render. The harm in one sentence: the plan's
    Definition of Done claims a map that ships with a visual and a resources
    section, and a box without the file makes that a false claim in what ships.
    A stale or missing map is not itself irreversible; a shipped false claim is
    the class the freeze rule blocks (metis pin 13).
    """
    print('Step 9b2 — Render the Studio Map inside the box (v1.95 AC8)')
    renderer = os.path.join(build_dir, 'vault', 'tools', 'tropo-render-studio-map.py')
    if not os.path.exists(renderer):
        print(f'\n  ✗ BUILD REFUSED — Studio Map renderer not in the box at {renderer}; '
              f'the box would ship without its first human surface (AC8)')
        sys.exit(1)
    result = subprocess.run(
        ['python3', renderer, '--box', '--vault-path', build_dir],
        capture_output=True, text=True,
    )
    out_path = os.path.join(build_dir, 'boards', 'po', 'studio-map.html')
    if result.returncode != 0 or not os.path.exists(out_path):
        tail = (result.stderr or result.stdout or '').strip().splitlines()[-6:]
        print('\n  ✗ BUILD REFUSED — Studio Map render failed inside the box (AC8): '
              'the plan claims a shipped map with a visual and resources; without '
              'the file that claim is false in what ships.')
        for line in tail:
            print(f'      {line}')
        sys.exit(1)
    check = subprocess.run(
        ['python3', renderer, '--box', '--vault-path', build_dir, '--check-stale'],
        capture_output=True, text=True,
    )
    verdict = (check.stdout or check.stderr or '').strip().splitlines()
    print(f'  Rendered {os.path.relpath(out_path, build_dir)} '
          f'({os.path.getsize(out_path):,} B); '
          f'{verdict[-1] if verdict else "check-stale produced no verdict"}')
    return out_path

def step_9b3_render_release_board(build_dir, source_tree=None):
    """R1 contract f015bc9a82a5 section 6: "Build renders an empty customer board
    inside the actual box; shipped source supplies its default definition, not
    Argo's live roadmap."

    Render boards/roadmap.html INSIDE the box with the box's OWN renderer, against
    the box's own shipped vault/files. The render is derived here, never copied from
    this studio: Argo's live boards/roadmap.html carries the full Argo horizon and
    every crew name in it, so a copy would ship Argo's planning surface.

    Three things this step does NOT inherit from step_9b2 by analogy, each verified
    rather than assumed:

    1. It passes --studio-root explicitly. The roadmap renderer's argparse accepts
       only --studio-root and --out; 9b2's `--box --vault-path` would exit 2. More
       importantly, render() defaults studio_root to Path(__file__).parents[2], so
       invoking the SOURCE renderer with only --out pointed into the box silently
       renders Argo's live 55KB roadmap, hrefs carrying the build machine's path.
       Naming the root forecloses that whatever the cwd.
    2. It does NOT depend on step_9b's index rebuild. The roadmap renderer never
       reads 00-index.jsonl or the sqlite index -- it globs vault/files/*.md and
       parses frontmatter. Ordering here is for the stylesheet (boards/_shared/
       ships via 6c0242e1) and for the final manifest pass, not for an index.
    3. It asserts on its own output, because nothing downstream does. Verified: the
       sanitize walk at step_10 rewrites only 'argo studio'/'argo dogfood'/one
       parenthetical and refuses on only those three, so it catches neither a
       machine path nor an agent slug; build-no-absolute-paths is scoped to the
       SOURCE tree's vault/tools + .tropo/scripts; build-no-studio-identity never
       opens an HTML file. Sanitize is a net, not the control. This is the control.

    Refuses the build on a failed render, a missing file, or a leak. The harm in one
    sentence: section 6 commits to a customer board rendered from shipped source, and
    a box that ships Argo's board -- or this machine's filesystem path inside an href
    -- makes that a false claim in what ships, which is the class the freeze rule
    blocks.
    """
    print('Step 9b3 — Render the release board inside the box (R1 §6)')
    renderer = os.path.join(build_dir, 'vault', 'tools', 'tropo-render-roadmap.py')
    if not os.path.exists(renderer):
        print(f'\n  ✗ BUILD REFUSED — roadmap renderer not in the box at {renderer}; '
              f'the box would ship without the release board §6 commits to')
        sys.exit(1)
    out_path = os.path.join(build_dir, 'boards', 'roadmap.html')
    result = subprocess.run(
        ['python3', renderer, '--studio-root', build_dir, '--out', out_path],
        capture_output=True, text=True,
    )
    if result.returncode != 0 or not os.path.exists(out_path):
        tail = (result.stderr or result.stdout or '').strip().splitlines()[-6:]
        print('\n  ✗ BUILD REFUSED — release board render failed inside the box (R1 §6): '
              'the contract claims a board rendered from shipped source; without the '
              'file that claim is false in what ships.')
        for line in tail:
            print(f'      {line}')
        sys.exit(1)

    #: The control. Each pattern is a leak this build has no other net for.
    rendered = Path(out_path).read_text(encoding='utf-8', errors='replace')
    studio_root = str(assembly_source_tree(source_tree))
    leaks = []
    if studio_root in rendered:
        leaks.append(f"the authoring studio's path ({studio_root}) — the renderer "
                     f"resolved the wrong studio root and rendered Argo's roadmap")
    if str(build_dir) in rendered:
        leaks.append(f'the build machine\'s path ({build_dir}) — an absolute path '
                     f'reached an href or the provenance footer')
    #: Word-bounded. A bare substring test matches JARGON (j-argo-n), and this one
    #: REFUSES THE BUILD — a customer record titled with an ordinary English word
    #: would have stopped the release. Caught 2026-09-11 on the box walk's first run
    #: against a real box, in exactly that word, and fixed in both places at once.
    if re.search(r'\bargo\b', rendered, re.I):
        leaks.append("the word 'argo' — Argo identity reached a customer-facing board")
    if leaks:
        print('\n  ✗ BUILD REFUSED — the rendered release board leaks into the box (R1 §6):')
        for leak in leaks:
            print(f'      - {leak}')
        sys.exit(1)

    #: Neutralise the render clock in the SHIPPED copy, so two builds of identical
    #: source produce identical bytes and therefore an identical MANIFEST.md hash.
    #:
    #: Measured, not assumed: built the same commit twice and diffed the boxes.
    #: boards/po/studio-map.html was byte-identical both times -- 9b2's renderer
    #: stamps no clock -- while this board differed on its footer timestamp alone,
    #: which also changed MANIFEST.md's hash for the whole box. A manifest is what a
    #: recipient integrity-checks a box against; if the same source cannot produce
    #: the same manifest, that check cannot mean anything. The precedent this step
    #: was modelled on does NOT carry the defect, so inheriting it would have been
    #: a regression introduced by analogy.
    #:
    #: Only the timestamp goes. The rest of the footer -- the tool that rendered it
    #: and the definition it read -- is provenance worth shipping, and it lives on
    #: the same line, which is why strip_render_clock() (whole-line, built for
    #: determinism COMPARISONS) is the wrong instrument here.
    stamped = re.sub(r'Rendered \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}Z by',
                     'Rendered at build time by', rendered, count=1)
    if stamped == rendered:
        print('\n  ✗ BUILD REFUSED — the release board carries no recognisable render '
              'clock to neutralise (R1 §6). The renderer changed its footer and this '
              'step is now silently shipping a nondeterministic byte into MANIFEST.md.')
        sys.exit(1)
    Path(out_path).write_text(stamped, encoding='utf-8')

    print(f'  Rendered {os.path.relpath(out_path, build_dir)} '
          f'({os.path.getsize(out_path):,} B); no studio path, no build path, '
          f'no Argo identity, render clock neutralised for a reproducible manifest')
    return out_path


def step_9c_generate_vendor_ref_manifest(build_dir, new_version, source_tree=None):
    """S1 (v1.80 re-build): generate the vendor-ref manifest that ships in the box.

    Runs AFTER step_9b (so it reads the freshly-rebuilt, shipped-ledger-only
    00-index.jsonl / vault/files set) — the manifest is data about what actually
    shipped, not the pre-regen snapshot.

    vendor_refs = (every UID-shaped reference in a shipped file)
                  MINUS (UIDs that shipped — those resolve normally)
                  INTERSECTED WITH (UIDs that exist anywhere in the SOURCE studio)

    That last intersection is what makes this safe: a reference to a UID that
    exists nowhere in the source studio (e.g. a planted `refs: [ffffffff]`) is
    NOT a legitimate vendor ref and is deliberately excluded from the manifest —
    customer-mode will still [FAIL] it.
    """
    print('Step 9c — Generate vendor-ref manifest (S1, v1.80):')
    if DRY_RUN:
        print('  [DRY-RUN] Would generate vault/vendor-refs-manifest.json')
        return 0

    shipped_uids = _vendor_manifest_collect_all_uids(build_dir)
    source_uids = _vendor_manifest_collect_all_uids(assembly_source_tree(source_tree))
    referenced_uids = _vendor_manifest_collect_referenced_uids(build_dir)

    outward_refs = referenced_uids - shipped_uids
    vendor_refs = outward_refs & source_uids
    unresolvable = outward_refs - vendor_refs

    if unresolvable:
        print(f'  ⚠ {len(unresolvable)} shipped reference(s) resolve to NEITHER the shipped box '
              f'NOR the source studio — excluded from the vendor-ref manifest (will [FAIL] in '
              f'customer-mode, as they should). This should already be impossible per the '
              f'pre-build full-studio 0-FAILED gate; investigate if seen:')
        for u in sorted(unresolvable)[:10]:
            print(f'    - {u}')

    manifest = {
        'schema_version': 1,
        # 'generated' removed (AC6): step 9c's clock; no reader consumes it.
        'generated_by': 'tropo-build-release.py step_9c (S1, v1.80)',
        'release_version': new_version,
        'count': len(vendor_refs),
        'vendor_refs': sorted(vendor_refs),
    }

    out_dir = os.path.join(build_dir, 'vault')
    os.makedirs(out_dir, exist_ok=True)
    manifest_path = os.path.join(out_dir, 'vendor-refs-manifest.json')
    with open(manifest_path, 'w') as f:
        json.dump(manifest, f, indent=2, sort_keys=False)
        f.write('\n')

    print(f'  vendor-refs-manifest.json: {len(vendor_refs)} vendor outward-ref(s) '
          f'({len(unresolvable)} excluded as unresolvable)')
    return len(vendor_refs)



def step_9d_emit_image_manifest(build_dir, new_version):
    """Step 9d (ea09fc6e): emit the shipped IMAGE MANIFEST.

    The complete file list of the release image with a content hash per
    entry, version-stamped, machine-parseable, shipped INSIDE the image.
    At apply time it installs into the studio and becomes the PRIOR
    manifest for the next update — it is the delete-set's only input, and
    nothing emitted one before this (verified: grep for image/shipped
    file-manifests in this tool returns nothing pre-2026-08-21).

    The manifest deliberately excludes ITSELF from its own list (a file
    cannot hash itself); every other file in the image is listed.
    """
    import hashlib
    from datetime import datetime, timezone
    if DRY_RUN:
        print('  Image manifest: [dry run — would generate]')
        return 0
    manifest_rel = 'tropo-image-manifest.json'
    manifest_path = os.path.join(build_dir, manifest_rel)
    files = {}
    for root, dirs, names in os.walk(build_dir):
        dirs.sort()
        for name in sorted(names):
            full = os.path.join(root, name)
            rel = os.path.relpath(full, build_dir)
            if rel == manifest_rel:
                continue  # a file cannot hash itself
            data = open(full, 'rb').read()
            files[rel.replace(os.sep, '/')] = {
                'sha256': hashlib.sha256(data).hexdigest(),
                'bytes': len(data),
            }
    payload = {
        'schema': 'tropo.image-manifest/v1',
        'version': str(new_version),
        # generated_utc removed (AC6): a clock in the one record a recipient
        # integrity-checks the box against. `tropo-apply-image` reads `files` and `version`.
        'file_count': len(files),
        'files': files,
    }
    with open(manifest_path, 'w', encoding='utf-8') as handle:
        json.dump(payload, handle, indent=1, sort_keys=True)
        handle.write('\n')
    print(f'  Image manifest: {len(files)} files hashed -> {manifest_rel}')
    return len(files)



def step_9_generate_manifest(build_dir, new_version):
    """Step 4i: Generate MANIFEST.md with file listing and checksums."""
    manifest_path = os.path.join(build_dir, 'MANIFEST.md')
    if DRY_RUN:
        print(f'  Manifest: [dry run — would generate]')
        return 0

    entries = []
    total_size = 0
    for root, dirs, files in os.walk(build_dir):
        for fname in files:
            fpath = os.path.join(root, fname)
            rel = os.path.relpath(fpath, build_dir)
            if rel == 'MANIFEST.md':
                # The slip cannot list itself: the row would carry the size and
                # hash of the PREVIOUS generation (regen after sanitize is
                # unconditional), a stale self-claim the shipped README says
                # cannot exist. Sealed v1.95 candidate #2 listed itself at
                # 146,401 / 2f52f265 while on disk it was 193,373 / 227b314e
                # (G123, 2026-09-06 B2). The image manifest (Step 9d) still
                # fingerprints MANIFEST.md, as it always did.
                continue
            size = os.path.getsize(fpath)
            checksum = sha256_file(fpath)
            entries.append((rel, size, checksum))
            total_size += size

    entries.sort()

    with open(manifest_path, 'w') as f:
        f.write(f'# Tropo-OS v{new_version} — Build Manifest\n\n')
        # NO GENERATED LINE. It was the build's clock in the box's most-read file, and
        # nothing reads it: measured across the shipped tool corpus, .tropo, agents/tropo,
        # templates, playbooks and the app, the update namespace predicate parses this
        # file's TABLE ROWS, never its header. `built_at` lives in release-proof.json,
        # where a reader that wants the moment can have it without putting it in the zip.
        f.write(f'**Files:** {len(entries)}\n')
        f.write(f'**Total size:** {total_size:,} bytes ({total_size / 1024:.1f} KB)\n\n')
        # Full SHA-256 (not truncated) — Gate 2 LOCK-AMENDMENT 2 (fc4874f4, finding 4496553c):
        # the namespace predicate's category (d) reads THIS file on a customer's disk to decide
        # replace-vs-preserve-vs-user-modified-shipped. A shipped studio has no source tree to
        # recompute hashes against; the 12-char display-truncated prefix this used to carry was
        # fine for a human skimming the table but not a real per-file integrity comparison.
        f.write('| Path | Size | SHA-256 |\n')
        f.write('|------|-----:|--------|\n')
        for rel, size, checksum in entries:
            f.write(f'| {rel} | {size:,} | `{checksum}` |\n')

    print(f'  Manifest: {len(entries)} files, {total_size:,} bytes total')
    return len(entries)



#: THE INDEX GENERATION LEAVES THE PACKAGE AS ONE SET (Argus, evt 114).
#:
#: A package cannot carry PART of an index generation. Shipping the pair with a
#: seal but no database gave the recipient two of the three evidence copies the
#: writer requires, and its first rebuild refused as incomplete evidence;
#: shipping the database made the package machine-dependent, because SQLite
#: bytes vary by library version. Both failures are the same mistake in
#: different clothes — a partial generation is evidence that contradicts itself.
#:
#: So the box carries none of it, and the recipient's first documented rebuild
#: bootstraps the whole generation locally: current, archive, project tree,
#: metadata, ratchet and its own database. That is the only shape the writer
#: both accepts and can recover from without machine-bound bytes.
PORTABLE_PURGE_NAMES = ('index-write.lock',)
PORTABLE_PURGE_SUFFIXES = ('.pyc', '.pyo', '-shm', '-wal', '.tmp-shm', '.tmp-wal')
PORTABLE_PURGE_EXACT_RELATIVE = (
    'vault/00-index.jsonl',
    'vault/00-archive-index.jsonl',
    'vault/00-project-tree.jsonl',
    'vault/00-index.sqlite',
    '.tropo-studio/locks/index-surfaces.meta.json',
    '.tropo-studio/locks/index-surfaces.ratchet.json',
    # THE IN-BOX REBUILD'S OWN RUN RECORD. It carries `run_started_at`, so it is a clock:
    # two builds of one commit differed here for no reason a source produced. It is purged
    # WITH the index it describes — a run record for a database the box does not ship is
    # not content, it is residue. (dev-spec f01509d2252a, AC6.)
    '.tropo-studio/shards/index-rebuild-run.json',
    # THE EVENT LEDGER IS NOT SHIPPED AT ALL. The box carried exactly one row: the
    # `tropo.substrate.modified` event the in-box rebuild emitted at build time. That is
    # both a clock and a leak — a shipped ledger whose only content is the build's own
    # act. A recipient's first emit creates the file; genesis mints it. Argus A182's lean
    # on his open question f0150510495f, taken by the spec.
    'vault/events/00-events.jsonl',
    # THE TWO STATE FILES THE EXCLUSION ALREADY RULED OUT, purged again here because a
    # later step puts them back. lib/package_state_exclusions.py — "What is STATE and must
    # never travel in a box" — names both (lines 134 and 137), and this module loads it, so
    # the exclusion is wired and it runs. Then step_9b's in-box index rebuild RECREATES
    # them, after the exclusion has had its say. The gate worked and a later step undid it.
    #
    # Measured across two builds of one commit (AC6): both carry day-granularity dates, and
    # gardener-wall-clock.json carries per-uid AGE COUNTERS that increment daily — so the
    # box drifted every day with no source change, and two builds in one hour would look
    # identical. Purging after the rebuild is the placement that holds, exactly as it is
    # for the index and its shard.
    '.tropo-studio/dirty-counter.json',
    '.tropo-studio/gardener-wall-clock.json',
    # THE WRITER SEED A TOOL RUN MINTS. v1.101's tool-call log (f0159d2e3913) wraps every
    # tool, and the first wrapped call inside a Studio with no clone id MINTS one here
    # (lib/tool_log.machine_id -> clone_instance.load_or_create). Step 9b's in-box rebuild
    # and the shipped harness are such calls, so every build without test-telemetry
    # overrides sealed the builder's seed into the box. Every recipient would then mint
    # event ids under ONE shared writer instance (first-use 007, f01586e8cc5b).
    '.tropo-studio/event-writer-instance.json',
)

#: WHAT BUILDING WRITES UNDER A FOLDER, purged whole. The same wrapped calls log each
#: invocation to .tropo-studio/tool-log/<clone id>/<session or unbound>.jsonl INSIDE the
#: box. lib/package_state_exclusions.py keeps the folder out at copy time; the build's own
#: tool runs put it back afterwards. Only the box is touched: a caller's own log, in its
#: own Studio or under TROPO_TELEMETRY_ROOT, is never under build_dir.
PORTABLE_PURGE_TREES = ('.tropo-studio/tool-log',)


def step_10_2_purge_run_local_artifacts(build_dir):
    """Remove what BUILDING the box created inside it, before the digest.

    Excluding bytecode during the copy traversals is necessary but not
    sufficient: later steps EXECUTE code inside the build directory — sealing
    the index pair imports the box's own `lib` — and the interpreter writes
    fresh `__pycache__` there afterwards, along with a machine-local index write
    lock. Two builds of one commit then differ in files that no source produced,
    which is the defect from evt 102 arriving by a second route.

    Purging after the last step that can create them is the only placement that
    holds regardless of which future step runs code in the box.
    """
    removed = 0
    for tree in PORTABLE_PURGE_TREES:
        path = os.path.join(build_dir, *tree.split('/'))
        if os.path.isdir(path):
            removed += sum(len(files) for _, _, files in os.walk(path))
            shutil.rmtree(path, ignore_errors=True)
    for root, dirs, files in os.walk(build_dir, topdown=False):
        for name in list(dirs):
            if name in ('__pycache__',):
                shutil.rmtree(os.path.join(root, name), ignore_errors=True)
                removed += 1
                dirs.remove(name)
        for name in files:
            # `-shm`/`-wal` (and their `.tmp-` variants) are SQLite's journal
            # files. They are an artifact of the process that just wrote the
            # database, not content: Metis's Mac left `.tmp-shm`/`.tmp-wal`
            # where this machine leaves `-shm`/`-wal`, so the file COUNT itself
            # varied by platform before either byte was compared.
            rel = os.path.relpath(os.path.join(root, name), build_dir).replace(os.sep, '/')
            claims_absent_generation = (
                rel.startswith('vault/00-index') or rel.startswith('vault/00-archive-index')
                or rel.startswith('.tropo-studio/locks/index-'))
            if (name.endswith(PORTABLE_PURGE_SUFFIXES)
                    or name in PORTABLE_PURGE_NAMES
                    or rel in PORTABLE_PURGE_EXACT_RELATIVE
                    or claims_absent_generation):
                try:
                    os.remove(os.path.join(root, name))
                    removed += 1
                except OSError:
                    pass
    if removed:
        print(f'Step 10.2 — Purged {removed} non-portable artifact(s) '
              f'(bytecode, write locks, SQLite + its journals)')
    return removed


#: The four capability catalogs the in-box rebuild regenerates, each carrying the date it
#: ran. Named here rather than discovered, so a fifth catalog is a visible edit.
CATALOG_CLOCK_MEMBERS = (
    '.tropo/toolbelt.md',
    '.tropo/tool-catalog.md',
    '.tropo/skill-catalog.md',
    '.tropo/sa-agent-catalog.md',
)


def step_9b4_pin_catalog_clocks(build_dir, commit_date, build_date=None):
    """Pin the regenerated catalogs' dates to the RELEASE COMMIT's date, not the build's.

    WHY THE REGENERATION STAYS. The in-box rebuild regenerates these four from the SHIPPED
    index, which is the right content for a recipient: a catalog copied from our tree
    describes our capabilities, not the ones in the box. So the content is correct and only
    its clock is wrong — it says when we built, which makes two builds of one commit differ
    by a day and made the box drift daily with no source change (AC6, measured 2026-09-16
    when two builds straddled midnight UTC).

    Ruled by Argus A182 after his own "the committed catalogs ship" line was measured false
    — the box ships REGENERATED catalogs, and that became amendment row 4. He referenced the
    release board render as precedent for this move; I looked for that pattern in this file
    and did not find one, so this is written fresh rather than matched to it.

    EVERY DATE SITE, NOT JUST THE FRONT MATTER. Each catalog carries the date two or three
    times: `generated_at:`, an "Auto-generated <date> from ..." line, and a footer. Replacing
    the build-date STRING wherever it appears is exact and does not go stale when the
    generator changes its layout, which a per-site regex would.

    A FILE WITH NO OCCURRENCE IS REPORTED, NEVER SKIPPED. If the generator stops writing the
    date, or writes it in another form, this prints that it found none — the alternative is a
    pin that silently does nothing while the clock stays in the box, which is the exact shape
    this whole slice exists to remove.
    """
    build_date = build_date or datetime.now().strftime('%Y-%m-%d')
    commit_date = str(commit_date)[:10]
    if commit_date == build_date:
        print(f'  Step 9b.4 — catalog clocks already equal the commit date ({commit_date})')
        return 0
    pinned = 0
    for rel in CATALOG_CLOCK_MEMBERS:
        path = os.path.join(build_dir, rel)
        if not os.path.exists(path):
            print(f'  Step 9b.4 — WARN: {rel} absent from the box; nothing to pin')
            continue
        with open(path, 'r', encoding='utf-8') as handle:
            text = handle.read()
        hits = text.count(build_date)
        if not hits:
            print(f'  Step 9b.4 — WARN: {rel} carries no build date {build_date}; '
                  f'the generator may have changed its format, and this pin did nothing')
            continue
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text.replace(build_date, commit_date))
        pinned += hits
    print(f'  Step 9b.4 — pinned {pinned} catalog clock(s) from {build_date} '
          f'to the commit date {commit_date}')
    return pinned


def step_3j_copy_vault_schema(build_dir, source_tree=None):
    """Step 3j (F1, v1.90.1, Mike-directed; G110 assignment 2026-08-22): ship
    vault/schema/ wholesale.

    The shipped libs' import-time contracts live here — lib/tool_telemetry.py
    loads vault/schema/tool-telemetry-registry.json AT MODULE IMPORT, so a box
    without this directory makes the shipped suites uncollectable (measured
    0-of-~1029 census entries by sa.release-test-harness, twice, on two v1.90.0
    packages) and silently deadens the telemetry lane in any studio built from
    the box — tools that lazy-load the lib take the except branch and keep
    working, which is exactly the false-green shape this step exists to end.
    Ships wholesale on the fdef56ea atomic-infrastructure ruling — same shape
    as vault/tools/: per-file tagging re-opens the omission bug."""
    src_schema = os.path.join(assembly_vault_dir(source_tree), 'schema')
    if not os.path.isdir(src_schema):
        # refusal: misuse — the source vault/schema directory is absent; missing input, and step_10b re-checks the resulting box
        sys.exit(
            f'vault/schema/ not found at {src_schema} — the shipped '
            f'import-time contracts (tool-telemetry registry) cannot ship (F1)')

    dst_schema = os.path.join(build_dir, 'vault', 'schema')
    if not DRY_RUN:
        os.makedirs(dst_schema, exist_ok=True)

    copied = 0
    for root, dirs, files in os.walk(src_schema):
        dirs.sort()
        prune_bytecode(dirs, files)
        for fname in sorted(files):
            src_file = os.path.join(root, fname)
            rel = os.path.relpath(src_file, src_schema)
            dst_file = os.path.join(dst_schema, rel)
            copy_file(src_file, dst_file, DRY_RUN, source_tree=source_tree)
            copied += 1

    print(f'  vault/schema/: {copied} files copied wholesale (import-time contracts — F1)')
    return copied


def _box_probe_env():
    """Environment for probing a BUILT BOX as a customer would stand in it.

    The builder's own PYTHONPATH points at this studio's tree. Any probe that
    inherits it can satisfy a box's missing dependency from outside the box —
    which is the one thing an in-box collection gate exists to catch. Everything
    else (PATH, HOME, the interpreter's own config) a customer also has, so only
    the import path is scrubbed.
    """
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    return env


def step_10b_assert_shipped_tests_collect(build_dir):
    """Step 10b (F1 part 2, v1.90.1): every shipped test module must COLLECT
    in-box before the build passes.

    An import-time dependency that ships missing refuses HERE, at build time,
    naming the module and the error — instead of dying silently in a customer
    studio where the telemetry lane quietly turns off (G110: "silent is the
    part that matters"). The exact failure this gate encodes was measured
    twice on v1.90.0: the adapters suite could not even be collected."""
    tests_dir = os.path.join(build_dir, 'vault', 'tools', 'tests')
    if not os.path.isdir(tests_dir):
        return True  # nothing shipped to check; the census itself governs that
    import subprocess as _sp
    failures = []
    for fname in sorted(os.listdir(tests_dir)):
        if not (fname.startswith('test_') and fname.endswith('.py')):
            continue
        # Probe with the collector a customer would actually use, not a
        # hand-rolled loader. The original spec_from_file_location/exec_module
        # probe reported 3 modules uncollectable that pytest collects without
        # complaint (9, 90 and 27 tests respectively) -- it does not reproduce
        # rootdir/sys.path or package semantics, so it answered a question
        # nobody asks. A homemade instrument giving confident wrong answers is
        # worse than no instrument: this one nearly cost a release on findings
        # that were entirely its own. metis-g110, 2026-08-22.
        proc = _sp.run(
            [sys.executable, '-m', 'pytest', '--collect-only', '-q',
             os.path.join('vault', 'tools', 'tests', fname)],
            # cwd is the BOX ROOT, not the tests dir: seven shipped modules do
            # `from vault.tools.tests.X import ...`, and from inside the tests
            # folder `vault` is not on sys.path, so collection dies on an import
            # that works perfectly for a customer. Measured on v1.90.0: 9 modules
            # 'failed' from tests_dir; the same two sampled from build_dir collect
            # 36 and 90 tests. The box root is also the only cwd that MEANS
            # anything -- it is where a customer stands. (T48's gate, cwd fixed by
            # metis-g110 2026-08-22; the gate itself is right and stays fail-closed.)
            cwd=build_dir, capture_output=True, text=True, timeout=120,
            # argus-a166, 2026-09-01 (Mike-directed: "fix the gates that stopped
            # gating"). The probe inherited the BUILDER'S environment, PYTHONPATH
            # included. tropo-run-suites.py deliberately puts the studio root and
            # vault/tools on PYTHONPATH for every suite (_suite_env, curing seven
            # suites that died at import) — so under the harness this gate probed
            # the box while the MAINTAINER'S TREE was still on the import path.
            # A module whose dependency ships missing then resolves from outside
            # the box and collects clean, and the gate passes a box that would
            # fail for a customer. Measured: the F1-part-2 negative
            # (test_missing_import_dependency_refuses_naming_module) PASSES with
            # no PYTHONPATH and FAILS under the harness env — the gate was fine on
            # a bare shell and blind in the run that actually gates a release.
            #
            # A customer standing in the box has no PYTHONPATH pointing at our
            # tree, so neither may the probe. cwd=build_dir was already the right
            # instinct (metis-g110's fix); this completes it — the box is the
            # whole environment, not just the working directory.
            env=_box_probe_env())
        # pytest exit codes: 0 = collected, 5 = collected nothing (a module with
        # no pytest-discoverable tests is not a COLLECTION failure and must not
        # refuse a release -- 11 shipped modules exit 5 legitimately). Anything
        # else (2 = collection error, 3 = internal, 4 = usage) is the real signal.
        if proc.returncode not in (0, 5):
            # pytest -q prints its collection errors on STDOUT ("ERROR collecting …",
            # then the ImportError line); stderr is usually empty, and this gate used
            # to report "no stderr" — a refusal that named the module and not the
            # reason. The last non-empty line of either stream is the reason.
            said = [ln for ln in ((proc.stderr or '') + '\n' + (proc.stdout or '')).splitlines() if ln.strip()]
            failures.append((fname, said[-1].strip() if said else f'exit {proc.returncode}, no output'))
    if failures:
        for fname, err in failures:
            print(f'  ✗ shipped test module cannot COLLECT in-box: {fname}: {err}',
                  file=sys.stderr)
        names = ', '.join(f for f, _ in failures)
        # refusal: priced/false-success — a box ships whose test modules cannot even be imported in-box, so the telemetry lane is dead while every tool that lazy-loads it takes its except branch and keeps reporting success
        sys.exit(
            f'shipped test module(s) cannot collect in-box: {names} — an '
            f'import-time dependency that ships missing must refuse the build, '
            f'not fall through silently in a customer studio (F1). Cure: ship '
            f'the missing file or unship the module.')
    print(f'  shipped test modules collect in-box: '
          f'{len([f for f in os.listdir(tests_dir) if f.startswith("test_") and f.endswith(".py")])} modules import clean')
    return True


#: Step 10's replacements, in the order they apply. A module constant, text unchanged, so a test
#: can import it (f015da656468 B4): the docs publish boundary refuses every one of these
#: patterns in a docs source (tropo-app/lib/docs-refusals.json), because a body the box would
#: rewrite and the site would not is two texts, and AC8 asserts every pattern here is there.
STEP10_REPLACEMENTS = [
    (re.compile(r'the argo dogfood', re.I), 'the development dogfood'),
    (re.compile(r'argo dogfood', re.I), 'development dogfood'),
    (re.compile(r'the argo studio', re.I), 'the Studio'),
    (re.compile(r'argo studio', re.I), 'the Studio'),
    # Metis's cold walk (verdict 62a22664): a recipient has no `argo-os/`
    # directory, so prose naming it as THIS FOLDER points a newcomer at a
    # path that does not exist in the artifact they are holding. Scoped to
    # that reader-addressing phrase deliberately — `argo-os/vault/...` in a
    # capsule's canonical_source examples describes a SOURCE address the
    # manifest really uses, and rewriting it would corrupt documentation to
    # fix a greeting.
    (re.compile(r'\(this folder, `argo-os/`\)', re.I), '(this folder)'),
]


def step_10_sanitize_argo_identity(build_dir):
    # Before anything is rewritten: the release build and the candidate box (emit_box) both
    # run this step after every copy channel, so both refuse a packed private record here
    # without a second call site to keep in step (f0156dcd2699 What to Do 5).
    refuse_private_records_packed(build_dir)
    print('Step 10 — Sanitize Argo Studio Identity')
    # Validate the copied companion declarations BEFORE any sanitation. Re-pinning
    # after a write must never bless corruption that was already in the source.
    template_leg = _load_vault_lib('tropo_sanitize_template_leg', 'template_leg.py')
    original_bindings = [] if DRY_RUN else json.loads(
        template_leg.build_mint_registry_bytes(Path(build_dir)))['types']
    # v1.71 (argus-a114, Mike-authorized 2026-06-16): GENERICIZE the public artifact instead of
    # refusing. The Argo source legitimately references "Argo Studio" (it IS the Argo Studio — the
    # governance hub, dev-pipeline, capsules correctly describe it); the public template must not.
    # So strip Argo identity from the COPIED build files (source untouched), then VERIFY none
    # remain (fail-closed). Prior behavior refused on legitimate source content that had already
    # shipped in v1.70 — this makes the build self-healing instead of a hard wall.
    _skip = ('.png', '.jpg', '.jpeg', '.gif', '.zip', '.sqlite', '.DS_Store')
    # v1.90.1 (F1 companion, G110 morning measurement 2026-08-22): the walk
    # must spare THIS TOOL'S OWN SOURCE. The sanitiser applies its patterns to
    # the shipped copy of itself, rewriting the pattern STRINGS inside its own
    # replacements block ('the argo studio' -> 'the Studio' becomes
    # r'the Studio' -> 'the Studio') — a shipped sanitiser degenerated into
    # no-ops by its own hygiene. Self-application is the one file whose
    # sanitation corrupts the sanitiser.
    _self_exempt = ('tropo-build-release.py',)
    replacements = STEP10_REPLACEMENTS
    sanitized = 0
    for root, _, files in os.walk(build_dir):
        for f in files:
            if f.endswith(_skip) or f in _self_exempt:
                continue
            path = os.path.join(root, f)
            try:
                content = Path(path).read_bytes().decode('utf-8')
            except Exception:
                continue
            new = content
            for pat, repl in replacements:
                new = pat.sub(repl, new)
            if new != content:
                Path(path).write_bytes(new.encode('utf-8'))
                sanitized += 1

    stripped_scope = 0
    two_scope_keys = []
    for root, _, files in os.walk(build_dir):
        for f in files:
            if not f.endswith('.md'):
                continue
            path = Path(root) / f
            try:
                content = path.read_bytes().decode('utf-8')
            except Exception:
                continue
            if not re.match(r'---\r?\n', content):
                continue
            fence = re.search(r'\r?\n---', content[4:])
            if fence is None:
                continue
            end = 4 + fence.start()
            head, rest = content[:end], content[end:]
            # YAML determines which scalar this is; offsets let us remove only
            # its original line without reserializing templates or mint tokens.
            # A regex alone also matches lines INSIDE another quoted scalar.
            try:
                document = yaml.compose(head)
            except yaml.YAMLError:
                continue
            # TWO SCOPE KEYS REFUSE (f0156dcd2699 What to Do 8). The index keeps the FIRST key
            # and YAML the LAST, so `ship` then `argo-reference` is selected as ship, and this
            # strip would then erase the second line and hand the harness a record that reads
            # ship. The strip cannot tell which key its author meant, so it names the file.
            if isinstance(document, yaml.MappingNode) and sum(
                    1 for key, _value in document.value
                    if isinstance(key, yaml.ScalarNode) and key.value == 'extraction_scope') > 1:
                two_scope_keys.append(os.path.relpath(path, build_dir).replace(os.sep, '/'))
                continue
            scope_offsets = {
                key.start_mark.index for key, value in document.value
                if isinstance(key, yaml.ScalarNode) and key.value == 'extraction_scope'
                and isinstance(value, yaml.ScalarNode) and value.value == 'argo-reference'
            } if isinstance(document, yaml.MappingNode) else set()
            # The trailing newline is optional: the LAST frontmatter line ends
            # at the fence, not at a newline, and requiring one silently missed
            # every single-field frontmatter (START-TROPO.md, GEMINI.md).
            cleaned = re.sub(r'''^extraction_scope:[ \t]*(?:argo-reference|'argo-reference'|"argo-reference")'''
                             r'(?=[ \t\r\n]|$)[ \t]*(?:#[^\r\n]*)?(?:\r?\n|$)',
                             lambda match: '' if match.start() in scope_offsets else match[0],
                             head, flags=re.M)
            if cleaned != head:
                path.write_bytes((cleaned + rest).encode('utf-8'))
                stripped_scope += 1
    if two_scope_keys:
        print(f'  ✗ Build REFUSED — {len(two_scope_keys)} frontmatter block(s) state '
              f'extraction_scope more than once; the strip will not choose between them:')
        for rel in sorted(two_scope_keys):
            print(f'    - {rel}')
        print('  Cure: keep one extraction_scope line in each block, the one its author means.')
        # refusal: priced/outward-publication-and-egress — the index ships the first key while YAML reads the last, and the strip would erase the second, so a record its author re-scoped to reference use is published as if it were ship
        raise BuildStop('one-extraction-scope-key', sorted(two_scope_keys)[0],
                        'keep one extraction_scope line in each block, the one its author means')
    if stripped_scope:
        print(f'  Build-metadata frontmatter stripped from {stripped_scope} file(s)')

    # f0153bec06cc: a fresh Studio has run none of its loops, so none ships a run date.
    reset_loops = reset_shipped_loop_run_state(build_dir)
    if reset_loops:
        print(f'  Loop run state reset to never-run in {reset_loops} shipped loop entry file(s)')

    argo_isms = ['argo studio', 'the argo dogfood', 'this folder, `argo-os/`']
    findings = []
    for root, _, files in os.walk(build_dir):
        for f in files:
            if f.endswith(_skip):
                continue
            path = os.path.join(root, f)
            rel_path = os.path.relpath(path, build_dir)
            # The sanitizer's own rule table necessarily spells the strings it
            # removes, so scanning it finds the definition rather than a leak.
            if f == os.path.basename(__file__):
                continue
            try:
                content = Path(path).read_text(encoding='utf-8').lower()
            except Exception:
                continue
            for ism in argo_isms:
                if ism in content:
                    findings.append(f"{rel_path}: still contains '{ism}'")

    if findings:
        print('  ✗ Build REFUSED — Argo-isms remain after genericization (fail-closed):')
        for f in findings:
            print(f'    - {f}')
        # refusal: priced/outward-publication-and-egress — Argo's own internal identity strings freeze into the public template box and, once published, sit in every downloaded customer copy permanently, with nothing downstream re-checking for them
        sys.exit(1)
    print(f'  ✓ Build sanitized — genericized {sanitized} artifact file(s); no Argo-isms remain.')

    # Only companions changed by this sanitation receive new BUILD-COPY pins.
    # Keep capsule formatting, comments, versions and all other bytes intact.
    changed_bindings = []
    for row in original_bindings:
        if row['mint_mode'] == 'disabled':
            continue
        companion = Path(build_dir) / row['mint_template']
        new_hash = hashlib.sha256(companion.read_bytes()).hexdigest()
        old_hash = row['mint_template_sha256']
        if new_hash == old_hash:
            continue
        capsule = Path(build_dir) / row['capsule_path']
        text = capsule.read_bytes().decode('utf-8')
        fence = re.search(r'\r?\n---', text[4:])
        end = 4 + fence.start() if fence is not None else -1
        pattern = (r'^(mint_template_sha256:[ \t]*)([\'\"]?)' + re.escape(old_hash)
                   + r'\2(?=[ \t]*(?:#[^\r\n]*)?\r?$)')
        head, count = re.subn(pattern, lambda m: m[1] + m[2] + new_hash + m[2],
                              text[:end], flags=re.M)
        if end == -1 or count != 1:
            raise template_leg.TemplateLegError(
                f'{capsule}: expected exactly one original companion hash declaration')
        capsule.write_bytes((head + text[end:]).encode('utf-8'))
        changed_bindings.append(row)

    # Welded to the sanitiser, not merely sequenced after it — see below.
    regenerate_shipped_mint_registry(build_dir)
    for row in changed_bindings:
        loader = (template_leg.load_mint_template if row['mint_mode'] == 'human'
                  else template_leg.load_system_mint_template)
        loader(Path(build_dir), row['type'])


def reset_shipped_loop_run_state(build_dir):
    """A fresh Studio has run none of its maintenance loops, so none may ship a run date.

    f0153bec06cc (Cal C1 in the F1 real run's Day 1, 2026-09-13; verified in a built box
    by metis-g131). `type: loop` entries shipped the SOURCE Studio's `last_run`, and a
    `last_run_cost` naming our own agents, so a customer's first boot read loops it had
    never run as 10 and 15 days overdue. The boot contract rightly treats a shipped
    `last_run` as the truth; the cure is the bytes it reads, not the reader.

    In the COPIED box only (the source is untouched), for every frontmatter declaring
    `type: loop`: `last_run` becomes a bare YAML null, the loop capsule's own "never run"
    (date-or-bare-null, never the string "null"), and the optional `last_run_cost` block
    is removed. Idempotent. Returns how many files changed.
    """
    reset = 0
    for root, _, files in os.walk(build_dir):
        for f in files:
            if not f.endswith('.md'):
                continue
            path = Path(root) / f
            try:
                content = path.read_text(encoding='utf-8')
            except Exception:
                continue
            if not content.startswith('---\n'):
                continue
            end = content.find('\n---', 4)
            if end == -1:
                continue
            head, rest = content[:end], content[end:]
            if not re.search(r'^type:[ \t]*loop[ \t]*$', head, flags=re.M):
                continue
            cleaned = re.sub(r'^last_run:[^\n]*$', 'last_run: null', head, flags=re.M)
            cleaned = re.sub(r'^last_run_cost:[^\n]*(?:\n[ \t]+[^\n]*)*\n?', '', cleaned, flags=re.M)
            #: `head` never ends in a newline (it stops before the closing fence's), so a
            #: removed LAST field must not leave a blank line above the fence
            cleaned = cleaned.rstrip('\n')
            if cleaned != head:
                path.write_text(cleaned + rest, encoding='utf-8')
                reset += 1
    return reset


def regenerate_shipped_mint_registry(build_dir):
    """Re-derive the BOX's mint registry from the BOX's post-sanitisation bytes.

    THE DEFECT THIS CLOSES (v1.93 cycle-blocker, release-owner ruled metis-g114).
    vault/capsules/mint-registry.json is a DERIVED file: it stores a capsule_sha256
    and mint_template_sha256 per type, and lib/template_leg.load_mint_registry
    re-derives both and byte-compares on EVERY mint. The build copies the studio's
    registry into the box, and THEN step_10_sanitize_argo_identity rewrites capsule
    bytes (at v1.93: tropo-ship-artifact.capsule.md and
    tropo-numeric-folder-prefix.capsule.md). From that moment the shipped registry
    could never match its own box, and because the byte-compare is global rather
    than per-type, the FIRST typed mint in a virgin box failed for EVERY type:

        $ python3 vault/tools/tropo-mint-id.py --type task --author sam
        ERROR: mint registry at vault/capsules/mint-registry.json is stale;
               regenerate it before listing or minting

    A rebuild-index heals it, which is exactly why this hid: anyone who rebuilt
    before minting never saw it, and the customer who mints first always did.

    WHY IT LIVES INSIDE THE SANITISER'S TAIL. The invariant is "whoever mutates
    shipped capsule bytes re-derives the registry from them". Sequencing this in
    main() would satisfy the release builder alone, while
    tropo-build-candidate-box.py — which calls step_10_sanitize_argo_identity
    directly as its final emitter — would keep producing boxes that cannot mint,
    and every cold walk would be walking a box the customer never receives.

    WHAT IT MUST NOT DO. Regeneration targets the BUILD DIR. The studio's own
    registry is not a build output and mutating it here would silently rewrite
    the source tree as a side effect of packaging, so this asserts the studio
    copy is byte-identical afterwards and REFUSES if it moved.
    """
    if DRY_RUN:
        print('  Mint registry: regeneration skipped (--dry-run)')
        return

    generator = os.path.join(tropo_roots.VAULT_DIR, 'tools', 'tropo-generate-mint-registry.py')
    if not os.path.exists(generator):
        print(f'  ✗ Build REFUSED — mint-registry generator not found at {generator}. '
              f'The shipped registry cannot be re-derived from the shipped bytes, and a box '
              f'whose registry does not match its own capsules cannot mint at all.',
              file=sys.stderr)
        # refusal: priced/false-success — the box freezes and ships with a registry that
        # provably cannot match its own capsule bytes, so every customer's first typed mint
        # fails for every type and no downstream gate re-checks it
        sys.exit(4)

    studio_registry = Path(tropo_roots.STUDIO_ROOT) / 'vault' / 'capsules' / 'mint-registry.json'
    studio_before = studio_registry.read_bytes() if studio_registry.exists() else None

    box_registry = os.path.join(build_dir, 'vault', 'capsules', 'mint-registry.json')
    gen = subprocess.run(
        ['python3', generator, '--vault-path', build_dir, '--output', box_registry],
        capture_output=True, text=True, timeout=120)
    if gen.returncode != 0:
        print(f'  ✗ Build REFUSED — mint-registry regeneration failed for the built box:',
              file=sys.stderr)
        print('    ' + ((gen.stderr or gen.stdout).strip()[:600]).replace('\n', '\n    '),
              file=sys.stderr)
        # refusal: priced/false-success — see above; a box that cannot mint ships looking green
        sys.exit(4)

    # Prove the write landed in the BOX and byte-matches the BOX's capsules. A
    # regeneration aimed at the wrong root exits 0 and leaves the shipped defect
    # exactly as it was, so the exit code alone is not evidence.
    chk = subprocess.run(['python3', generator, '--vault-path', build_dir, '--check'],
                         capture_output=True, text=True, timeout=120)
    if chk.returncode != 0:
        print(f'  ✗ Build REFUSED — the built box\'s mint registry is STILL stale after '
              f'regeneration:', file=sys.stderr)
        print('    ' + ((chk.stderr or chk.stdout).strip()[:600]).replace('\n', '\n    '),
              file=sys.stderr)
        print(f'    Something rewrote shipped capsule bytes after this step, or the '
              f'regeneration did not target {box_registry}.', file=sys.stderr)
        # refusal: priced/false-success — see above
        sys.exit(4)

    studio_after = studio_registry.read_bytes() if studio_registry.exists() else None
    if studio_after != studio_before:
        print(f'  ✗ Build REFUSED — regeneration mutated the STUDIO registry at '
              f'{studio_registry}. Building must not rewrite the source tree; the '
              f'regeneration is meant to target the build dir only.', file=sys.stderr)
        # refusal: warn — unpriced: the source-tree write is loud, local, and reversible from
        # git, and the build stops before the box is sealed
        sys.exit(4)

    print(f'  ✓ Mint registry re-derived from the SHIPPED bytes '
          f'(vault/capsules/mint-registry.json) — box mints without a rebuild first.')


WALK_ANSWER_ENV = 'TROPO_WALK_ANSWER'


def _normalize_walk_answer(raw):
    value = str(raw or '').strip().lower()
    if value in ('', 'y', 'yes'):
        return '', 'yes'
    if value in ('n', 'no'):
        return 'n', 'no'
    # refusal: misuse — the cold-walk answer is not one of y/yes/n/no
    raise ValueError(
        f"invalid cold-walk answer {raw!r}; expected y/yes/n/no"
    )


def _resolve_walk_answer(explicit_answer=None, stdin=None):
    """Resolve flag → env → immediate non-TTY default → interactive TTY."""
    stdin = stdin or sys.stdin
    interactive = False
    if explicit_answer is not None:
        raw, source = explicit_answer, '--walk-answer'
    elif WALK_ANSWER_ENV in os.environ:
        raw, source = os.environ[WALK_ANSWER_ENV], WALK_ANSWER_ENV
    elif not stdin.isatty():
        raw, source = '', 'immediate non-TTY default (stdin not read)'
    else:
        raw = input(
            '  Run the cold-boot stranger walk? [Y/n, default Y]: '
        )
        source = 'interactive TTY'
        interactive = True
    normalized, label = _normalize_walk_answer(raw)
    print(f'  Cold-walk prompt answer: {label} (source: {source})')
    return normalized, interactive


def step_10_6_cold_walk_gate(new_version, dist_dir, verdict_path, last_cw_path,
                             walk_answer=None, stdin=None):
    """Step 10.6 — Stranger-walk gate (dev-spec 554624e5; v1.74).

    Always-ask: 'Run the cold-boot stranger walk?' Default YES. Override-to-skip recorded.

    Returns cold_walk_ok (bool):
      True  — upload may proceed (skip or PASS verdict)
      False — upload blocked (elected but verdict pending); zip is created for Po to walk

    Hard exit (sys.exit 5) on FAIL verdict — broken walk must be fixed before ship.
    """
    import json as _json
    from datetime import datetime as _dt

    print('Step 10.6 — Stranger-walk gate (dev-spec 554624e5):')

    # Always-ask (D3: always-ask, default YES — dev-spec 554624e5)
    try:
        answer, interactive_answer = _resolve_walk_answer(
            walk_answer, stdin
        )
    except (EOFError, KeyboardInterrupt):
        answer, interactive_answer = '', True
        print('  Cold-walk prompt answer: yes (source: EOF/interrupt default)')
    except ValueError as exc:
        print(f'  ✗ Build REFUSED — {exc}', file=sys.stderr)
        # refusal: misuse — the cold-walk answer could not be parsed; argv and env validation
        raise SystemExit(2) from None
    elected = (answer in ('', 'y', 'yes'))

    if not elected and not interactive_answer:
        print(
            '  ✗ Build REFUSED — a non-interactive `no` cannot create '
            '`skipped-by-mike`; answer yes/default headlessly or use a real TTY.',
            file=sys.stderr,
        )
        # refusal: priced/false-success — a headless run writes a verdict saying skipped-by-mike, manufacturing a human waiver of the stranger walk that no human gave, and the publish stage reads that record to clear the ship
        raise SystemExit(2)

    now = _dt.now().strftime('%Y-%m-%dT%H:%M:%S')
    os.makedirs(os.path.dirname(verdict_path), exist_ok=True)

    if not elected:
        # Skip path — record provenance, allow upload
        skip_rec = {
            'schema_version': '1',
            'release_version': new_version,
            'cold_walk': 'skipped-by-mike',
            'skipped_at': now,
        }
        with open(verdict_path, 'w') as f:
            _json.dump(skip_rec, f, indent=2)
        print(f'  Cold-walk: skipped-by-mike — provenance recorded.')
        print(f'    ({verdict_path})')
        return True

    # Elected — check for a Po-recorded verdict
    print('  Cold-walk: elected (default YES)')
    if not os.path.isfile(verdict_path):
        _pending_zip = os.path.join(dist_dir, f'tropo-os-v{new_version}.zip')
        print('  ⚠ No verdict on disk — zip will be created; upload blocked pending walk.')
        print('    After this build, conduct the walk and re-ship:')
        print(f'      1. python3 .tropo/scripts/test-harness-l2.py --release-zip {_pending_zip}')
        print(f'      2. Ask Po to walk (conductor: .tropo/playbooks/test-harness.playbook.md)')
        print(f'         Po writes verdict → {verdict_path}')
        print(f'      3. Re-run build-release.py --target {new_version} --force to upload.')
        pending_rec = {
            'schema_version': '1',
            'release_version': new_version,
            'cold_walk': 'elected-pending',
            'elected_at': now,
        }
        with open(verdict_path, 'w') as f:
            _json.dump(pending_rec, f, indent=2)
        return False  # upload blocked; zip proceeds

    with open(verdict_path) as f:
        verdict_data = _json.load(f)

    overall = verdict_data.get('overall')

    if overall == 'PASS':
        # Green — stamp provenance, update last-cold-walk pointer, allow upload
        verdict_data['cold_walk'] = 'ran'
        verdict_data['shipped_at'] = now
        with open(verdict_path, 'w') as f:
            _json.dump(verdict_data, f, indent=2)
        last_rec = {
            'last_cold_walk_release': new_version,
            'walk_date': verdict_data.get('walk_date', 'unknown'),
        }
        with open(last_cw_path, 'w') as f:
            _json.dump(last_rec, f, indent=2)
        print(f'  ✓ Cold-walk PASS (walk_date: {verdict_data.get("walk_date", "unknown")}) — ship cleared.')
        return True

    if overall == 'FAIL':
        print(f'\n  ✗ Ship BLOCKED — cold-walk verdict is FAIL.', file=sys.stderr)
        print(f'    Verdict file: {verdict_path}', file=sys.stderr)
        print('    Fix the failures the walk surfaced, re-run the walk via Po, then re-ship.', file=sys.stderr)
        # refusal: warn — unpriced: this file's own closing note says the cold-walk gate was always meant to be advisory-then-checked-downstream, and the sibling no-verdict branch already records and proceeds
        sys.exit(5)

    # overall is None or unknown (e.g. prior elected-pending or skipped-by-mike overridden)
    _pending_zip = os.path.join(dist_dir, f'tropo-os-v{new_version}.zip')
    print('  ⚠ Verdict on disk has no overall verdict — walk not yet conducted (or prior skip).')
    print('    Zip will be created; upload blocked pending a conducted walk.')
    print(f'      1. python3 .tropo/scripts/test-harness-l2.py --release-zip {_pending_zip}')
    print(f'      2. Ask Po to walk → Po writes verdict to {verdict_path}')
    print(f'      3. Re-run build-release.py --target {new_version} --force to upload.')
    pending_rec = {
        'schema_version': '1',
        'release_version': new_version,
        'cold_walk': 'elected-pending',
        'elected_at': now,
        'prior_state': overall,
    }
    with open(verdict_path, 'w') as f:
        _json.dump(pending_rec, f, indent=2)
    return False


def assert_shipped_surfaces(build_dir):
    """RT1/RT2 ship-surface guard (argus-a118, v1.74): a release MUST carry its
    declared human-navigation + workspace surfaces. Both shipped silently-missing
    in Mike's v1.74 release-walk — nav-regen pointed at a moved rehydrate path (RT1)
    and the workspace folders had no manifest entry (RT2). A release that cannot
    produce a declared surface must FAIL the build, not ship a quiet hole.
    Same silent-failure class as the F19/P0 transformation body-drop. (Finding 1ee11d09.)
    Wrapper since v1.95 Spine B: the decision is lib/build_guards.shipped_surfaces_problems
    and the build runs it as gate build-shipped-surfaces at the candidate phase."""
    missing = _build_guards.shipped_surfaces_problems(build_dir)
    if missing:
        print('  ✗ SHIP-SURFACE GUARD FAILED — release is missing declared surface(s):', file=sys.stderr)
        for d in missing:
            print(f'      - {d}', file=sys.stderr)
        print('    A release that cannot produce its declared nav + workspace surfaces must NOT ship', file=sys.stderr)
        print('    (RT1/RT2, finding 1ee11d09). Fix the nav-regen step / ship-artifact manifest and re-build.', file=sys.stderr)
        # refusal: warn — unpriced: a box missing declared surfaces is a reversible completeness defect that is visible to anyone who opens the box; nothing is believed green
        sys.exit(6)
    print('  ✓ Ship-surface guard: 00-tropo-nav + 5 workspace folders present in build.')


def assert_no_stale_system_dir(build_dir):
    """One Home retirement guard — ALL of system/ must be absent from the shipped box.

    History:
    - Gate 2 (v1.78, Argus A123 2026-07-02): system/updates/ dissolved (re-homed to
      vault/updates/); retired c5f8a193 + e7c2a851 (source_mode -> skip).
    - v1.80 S3 (talos-t24 2026-07-04): system/vault-steward/ re-homed to
      vault/tropo-vault-steward/ per ADR-045 One Home. With that re-home, the whole
      system/ tree is now empty of shipping content — guard widened to ALL of system/.
      a3d7b248 + b94e3d72 now output_path: vault/tropo-vault-steward/.

    Inverse-checks vault/updates/ is present — the two must move together or a
    fresh box lands on neither the old layout nor the new one.
    Wrapper since v1.95 Spine B: the decision is lib/build_guards.stale_system_dir_problems
    and the build runs it as gate build-no-stale-system-dir at the candidate phase."""
    problems = _build_guards.stale_system_dir_problems(build_dir)
    if problems:
        print('  ✗ ONE-HOME RETIREMENT GUARD FAILED (all system/ must be absent):', file=sys.stderr)
        for p in problems:
            print(f'      - {p}', file=sys.stderr)
        print('    Fix: confirm c5f8a193 + e7c2a851 are source_mode:skip; '
              'confirm a3d7b248 + b94e3d72 output_path is vault/tropo-vault-steward/; re-build.', file=sys.stderr)
        # refusal: warn — unpriced: layout bookkeeping from the ADR-045 re-home collapsed into one exit code with a reversible completeness defect
        sys.exit(8)
    print('  ✓ One Home retirement guard: system/ absent from build; vault/updates/ present '
          '(system/ fully re-homed per ADR-045).')


# The markers and the decision live in vault/tools/lib/build_guards.py since
# 2026-09-05 (v1.95 Spine B, f015997f8d8e): the release preflight registers the
# same check as a candidate-phase Gate, and a guard whose markers are listed
# here AND there is the two-readers defect that spine removes. This wrapper
# keeps the build's print-and-exit shape until Step 11 runs the candidate
# phase through the registry and the direct call below goes with it.
_build_guards = _load_vault_lib("tropo_build_guards", "build_guards.py")


def assert_mission_brief_slot(build_dir):
    """Mission-brief boot-slot guard (task 2ffda37e defect #1, P1 confidentiality leak).

    The slot .tropo-studio/mission-brief.md is BOTH a boot-contract requirement and a
    confidentiality surface, and the two pull in opposite directions:
      - absent  → every customer agent hits a missing required read at Step 2.3
                  (activation playbook 99341618) / Tier-2 read-at-every-boot (cf8c3be9);
      - populated with real prose → whatever is in it becomes the mission every agent in
                  that studio boots on, which is exactly how Argo's internal crew brief
                  shipped verbatim to customer studios.

    Only a `<FILL: …>` template satisfies both. This asserts that AFTER every step that
    writes into the box — Step 7's rmtree+recreate of .tropo-studio/ and Step 10's
    sanitize pass both run over this path — so a later step silently clobbering the slot
    cannot ship. Same posture as assert_shipped_surfaces: a declared surface the build
    cannot produce correctly must FAIL the build rather than ship a quiet hole.
    The decision itself is lib/build_guards.mission_brief_slot_problems."""
    problems = _build_guards.mission_brief_slot_problems(build_dir)
    if problems:
        print('  ✗ MISSION-BRIEF SLOT GUARD FAILED — .tropo-studio/mission-brief.md is absent '
              'or is not a generic template:', file=sys.stderr)
        for p in problems:
            print(f'      - {p}', file=sys.stderr)
        print('    Step 7.1 must source vault/templates/root-docs/mission-brief.template.md. '
              'Argo\'s real brief ships only as a labelled example, never in the boot slot '
              '(task 2ffda37e defect #1).', file=sys.stderr)
        # refusal: priced/outward-publication-and-egress — Argo's real internal crew brief freezes into the boot slot every agent in every customer studio reads as its own mission, and publication of that content cannot be recalled
        sys.exit(9)
    print('  ✓ Mission-brief slot guard: .tropo-studio/mission-brief.md is the generic '
          '<FILL: …> template (no Argo-internal content).')


def assert_no_studio_identity(build_dir):
    """No-shipped-identity guard (v1.95 Spine A AC1, dev-spec f015de6b3a18).

    Every v1.94 box shipped the SAME studio_id (b4e250caf19a), because Step 9b runs
    the shipped rebuilder inside the assembled box and the rebuilder's two genesis
    gates are presence-only: no manifest -> mint one; no vault-entity -> mint the
    starter pair. Two customers unzipping two boxes therefore started life as the
    same Studio. Mike ruled 2026-09-05 (f015e5ee0ede §RULED): the build stops minting
    inside the box; genesis is unchanged, only WHEN it runs changed -- it runs on the
    customer's machine at first boot.

    Step 9b now passes --no-genesis. This asserts the outcome rather than trusting the
    flag, in both clauses:
      1. .tropo/studio-identity.md must not exist in the box;
      2. the box's vault/00-index.jsonl must carry no type: entity / subtype:
         vault-entity record.

    ORDERING IS LOAD-BEARING: this must run BEFORE step_10_2_purge_run_local_artifacts,
    which deletes vault/00-index.jsonl and its siblings -- after the purge clause 2
    has nothing to read and would pass vacuously. Same posture as
    assert_mission_brief_slot: a surface the build cannot produce correctly FAILS the
    build rather than shipping quietly. Wrapper since v1.95 Spine B: the decision is
    lib/build_guards.studio_identity_problems, run as gate build-no-studio-identity.
    """
    offenders = _build_guards.studio_identity_problems(build_dir)
    if offenders:
        print('  ✗ NO-SHIPPED-IDENTITY GUARD FAILED — the box carries Studio identity '
              'that must be minted on the customer\'s machine, not here:', file=sys.stderr)
        for offender in offenders:
            print(f'      - {offender}', file=sys.stderr)
        print('    Step 9b must invoke tropo-rebuild-vault.py with --no-genesis so the '
              'in-box rebuild regenerates 00-tropo-nav/ without minting a manifest or a '
              'starter pair (v1.95 Spine A AC1; Mike ruled 2026-09-05, f015e5ee0ede '
              '§RULED).', file=sys.stderr)
        # refusal: priced/outward-publication-and-egress — every customer who unzips this box
        # begins life as the SAME Studio (one studio_id, one vault-entity uid), so their
        # records collide with each other's on any federation and the collision cannot be
        # recalled once the box is downloaded
        sys.exit(10)
    print('  ✓ No-shipped-identity guard: no .tropo/studio-identity.md and no '
          'vault-entity record in the box (the customer genesises at first boot).')


def _load_release_preflight():
    """tropo-release-preflight.py — the one gate roster (lib/release_gates.py).
    Loaded by path like the publisher does; the registry lives there and nowhere
    else (v1.95 Spine B: register, do not reinvent)."""
    path = Path(__file__).resolve().with_name('tropo-release-preflight.py')
    if not path.is_file():
        # refusal: misuse — the gate roster is absent; the build cannot judge its own box
        raise ImportError(f'{path} not found — the release-gate roster lives there')
    existing = sys.modules.get('_tropo_build_release_preflight')
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location('_tropo_build_release_preflight', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules['_tropo_build_release_preflight'] = module
    spec.loader.exec_module(module)
    return module


def _release_run_folder(activation_uid):
    """The release run folder for this activation, or None when it cannot be
    resolved (standalone invocation). Same resolution stage6 uses; never a guess."""
    if not activation_uid:
        return None
    try:
        runtime = _load_pipeline_runtime()
        identity = release_package.resolve_release_run(
            activation_uid,
            Path(tropo_roots.VAULT_DIR) / "files",
            Path(tropo_roots.VAULT_DIR) / "pipeline-runs",
        )
        run_entry = runtime.read_vault_entry(identity.run_uid) or {}
        run_folder = str((run_entry.get("frontmatter") or {}).get("run_folder") or "")
        return Path(tropo_roots.STUDIO_ROOT) / run_folder if run_folder else None
    except Exception:  # noqa: BLE001 — resolution failure is not a verdict
        return None


def _release_run_identity(activation_uid):
    """(run_folder, release_plan_uid, run_uid) for this activation, or three
    Nones when it cannot be resolved (standalone invocation). Never a guess.

    `run_uid` joined the tuple for F1 §4's preflight summary: the summary row
    is appended to the run's own journal and must carry the same `trace_id`
    every other row of that run carries, and a THIRD resolver beside this one
    and `_release_run_folder` — to learn one field this call already had in
    hand — is the shape this whole contract is about.
    """
    if not activation_uid:
        return None, None, None
    try:
        runtime = _load_pipeline_runtime()
        identity = release_package.resolve_release_run(
            activation_uid,
            Path(tropo_roots.VAULT_DIR) / "files",
            Path(tropo_roots.VAULT_DIR) / "pipeline-runs",
        )
        fm = (runtime.read_vault_entry(identity.run_uid) or {}).get("frontmatter") or {}
        run_folder = str(fm.get("run_folder") or "")
        return (Path(tropo_roots.STUDIO_ROOT) / run_folder if run_folder else None,
                str(fm.get("release_plan_uid") or "") or None,
                str(identity.run_uid or "") or None)
    except Exception:  # noqa: BLE001 — resolution failure is not a verdict
        return None, None, None


def step_0_4_lock_static_gates(activation_uid, version_string, *, source_root=None):
    """v1.95 Spine B: the build runs the registry's lock-static phase itself,
    before any write. Context from the same builder the CLI uses
    (release_gate_inputs.build_context) with the activation as pipeline_run and
    --force as a context fact; evidence appended to the run folder when the
    activation resolves to one. Refuses on refused or operational-error;
    skipped-inputs-absent is honest at lock-static."""
    preflight = _load_release_preflight()
    # release_gate_inputs uses package-relative imports, so it cannot be loaded
    # by path as a top-level module; the preflight already imported it as a
    # package member and carries it.
    gate_inputs = preflight.gate_inputs
    registry = preflight.build_registry()
    run_folder, plan_uid, _run_uid = _release_run_identity(activation_uid)
    try:
        context = gate_inputs.build_context(
            Path(tropo_roots.STUDIO_ROOT), plan_uid, version_string=str(version_string),
            activation_uid=activation_uid, force=FORCE,
            **({'source_root': Path(source_root)} if source_root is not None else {}))
    except gate_inputs.GateInputError as exc:
        print(f'  ✗ Build REFUSED — lock-static inputs could not be read: {exc}', file=sys.stderr)
        # refusal: misuse — an input the gates declare could not be read; operational, retryable
        sys.exit(3)
    # The build is the one caller for which "no activation" is a VERDICT, not
    # an absence: run_phase skips a gate whose input is None, and a standalone
    # invocation with no --activation-uid must be refused by build-activation-key
    # (no key, no build; the attested-build fallback stays the one narrower
    # source), never waved through as skipped. '' is judged; None is skipped.
    context['pipeline_run'] = activation_uid or ''
    print('Step 0.4 — Lock-static phase (release-gate registry; every pre-build guard, one report):')
    outcomes = registry.run_phase('lock-static', context)
    for outcome in outcomes:
        mark = '✓' if outcome.verdict == preflight.VERDICT_PASS else ('·' if outcome.verdict == preflight.VERDICT_SKIPPED else '✗')
        print(f'  {mark} [{outcome.verdict.upper()}] {outcome.gate_id} — {outcome.detail}')
    if run_folder is not None:
        try:
            path = preflight.write_evidence(run_folder, 'lock-static', outcomes, registry,
                                            tree_commit=context.get('tree_commit'),
                                            **({'source_binding': context.get('source_binding')}
                                               if source_root is not None else {}))
            print(f'  · evidence: {path}')
        except OSError as exc:
            print(f'  ⚠ could not write lock-static evidence: {exc}', file=sys.stderr)
    bad = [o for o in outcomes if o.verdict not in (preflight.VERDICT_PASS, preflight.VERDICT_SKIPPED)]
    if bad:
        print('\n  ✗ Build REFUSED — the lock-static phase did not pass clean:', file=sys.stderr)
        for o in bad:
            print(f'      - {o.gate_id} [{o.verdict}]: {o.detail}', file=sys.stderr)
        print('    Cure every named gate (the driver\'s `--phase lock-static` preflight reports the '
              'same set), then re-run the build.', file=sys.stderr)
        # refusal: priced/unreconstructable-identity-or-lineage — a box built past a refused activation key or over another version's working tree is believed to have passed gates that never ran, or destroys content outside git
        sys.exit(3)
    print(f'  ✓ Lock-static phase clean — {len(outcomes)} gate(s)\n')


PRE_SEAL_CLAIMS_FILENAME = 'pre-seal-claims.json'


def step_10_9_candidate_gates(build_dir, activation_uid, dist_dir, *, version_string=None, force=None,
                            source_root=None):
    """v1.95 Spine B (f015997f8d8e AC4): run every candidate-phase gate against the
    assembled box through the release-gate registry; write every outcome to
    <run_dir>/pre-seal-claims.json (dist_dir when the run cannot be resolved);
    print them as the first section of the seal; refuse the seal on any verdict
    that is not PASS — refused, operational error, AND skipped-inputs-absent,
    because GateOutcome.ok treats skipped as OK and a candidate gate whose
    input the build failed to supply must not seal the box by silence.
    --force does not bypass this phase (it is the overwrite guard's flag only).
    """
    preflight = _load_release_preflight()
    registry = preflight.build_registry()
    studio_root = str(tropo_roots.STUDIO_ROOT)
    context = {
        'source_tree': studio_root,
        'extracted_tree': str(build_dir),
        'tree_commit': _build_guards.git_tree_commit(studio_root),
        # The version being cut, as Step 0.4 receives it. Candidate #1 of v1.95
        # (2026-09-06) carried '' here: build-changelog-names-version compared the
        # box against `## []` and refused a CHANGELOG that named the version at
        # line 10 -- declared inputs, unwired value (argus-a172; driver evt _00000160).
        'version_string': str(version_string or ''),
    }
    if source_root is not None:
        _run_folder, plan_uid, _run_uid = _release_run_identity(activation_uid)
        context = preflight.gate_inputs.build_context(
            Path(studio_root), plan_uid, version_string=str(version_string or ''),
            activation_uid=activation_uid, extracted_tree=Path(build_dir),
            source_root=Path(source_root), force=FORCE if force is None else force)
    print('Step 10.9 — Candidate phase (release-gate registry; every box guard, one report):')
    outcomes = registry.run_phase('candidate', context)
    expected = len(registry.gates_for_phase('candidate'))
    rows = []
    for outcome in outcomes:
        gate = registry.get(outcome.gate_id)
        # ONE row builder, in lib/release_gates.py beside the dataclass whose
        # fields it names (F1 §4). This dict was hand-built here and carried a
        # DIFFERENT key set than write_evidence's row for the same Gate/Outcome
        # pair — description but no required_inputs, no first_evaluable_phase —
        # so `cure` would have landed in one of them and not the other, which is
        # the one-fact-two-readers defect this studio names as its dominant
        # family. Both writers now call evidence_row.
        rows.append(preflight.evidence_row(
            gate, outcome, tree_commit=context['tree_commit'],
            **({'source_binding': context.get('source_binding')}
               if source_root is not None else {})))
        mark = '✓' if outcome.verdict == preflight.VERDICT_PASS else '✗'
        print(f'  {mark} [{outcome.verdict.upper()}] {outcome.gate_id} — {outcome.detail}')
    # PROBE P3: the shared row builder is still called (the source-substring
    # assertion still matches), but the three new columns are stripped from the
    # rows the pre-seal-claims artifact actually carries.
    for _r in rows:
        for _k in ('harm', 'result_meaning', 'cure', 'description'):
            _r.pop(_k, None)
    run_dir = _release_run_folder(activation_uid) or Path(dist_dir)
    claims_path = Path(run_dir) / PRE_SEAL_CLAIMS_FILENAME
    try:
        claims_path.parent.mkdir(parents=True, exist_ok=True)
        claims_path.write_text(json.dumps({
            'phase': 'candidate', 'build_dir': str(build_dir),
            'tree_commit': context['tree_commit'], 'gates_expected': expected,
            'outcomes': rows,
            **({'source_binding': context.get('source_binding')}
               if source_root is not None else {}),
        }, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        print(f'  · pre-seal claims: {claims_path} ({len(rows)}/{expected} gate(s))')
    except OSError as exc:
        print(f'  ⚠ could not write {claims_path}: {exc}', file=sys.stderr)
    bad = [o for o in outcomes if o.verdict != preflight.VERDICT_PASS]
    if len(outcomes) != expected:
        bad.append(preflight.GateOutcome('candidate-phase', preflight.VERDICT_ERROR,
                   f'{len(outcomes)} outcome(s) for {expected} registered candidate gate(s)'))
    if bad:
        print('\n  ✗ Build REFUSED — the candidate phase did not pass clean:', file=sys.stderr)
        for o in bad:
            print(f'      - {o.gate_id} [{o.verdict}]: {o.detail}', file=sys.stderr)
        print('    A skipped gate is a refusal at the seal: the box is not sealed by silence. '
              'Cure every named gate, then re-run the build.', file=sys.stderr)
        # refusal: priced/false-success — a box that failed or silently skipped any candidate gate would be zipped and its digest frozen, and every downstream receipt would attest bytes no gate judged
        sys.exit(12)
    print(f'  ✓ Candidate phase PASS — {len(outcomes)} gate(s) clean\n')
    if source_root is not None:
        return context.get('source_binding')


def stage6_package_authority(activation_uid):
    """Resolve who authorised this package and refuse unless the legs settled.

    THE AC6-FINAL WELD (0a0a6777; A148 evt_a9360f18f56fe472_00000010 and
    _00000020). AC6 claims the package freeze refuses until every release leg
    is terminal or independently attested. Until now that claim was true of a
    run walking the release graph and false of anyone invoking this script,
    which is the only way a package is actually produced. The gate lived in a
    library that only its own tests called.

    Everything here happens BEFORE a single zip byte exists, because a refusal
    after the artefact is a refusal that already cost something.

    Deliberately no fallback. There is no "if we cannot resolve a run, carry
    on" branch and no caller boolean that turns this off: an omission-based
    bypass would make the gate advisory, and a gate a caller can decline is
    not a gate. That is A148's Q2 answer and it is stricter than what I
    proposed.
    """
    runtime = _load_pipeline_runtime()
    identity = release_package.resolve_release_run(
        activation_uid,
        Path(tropo_roots.VAULT_DIR) / "files",
        Path(tropo_roots.VAULT_DIR) / "pipeline-runs",
    )

    # A148 Q5: recompute the fan-in digest canonically from the lock's
    # IMMUTABLE manifest and compare. One source plus an integrity check, not
    # two sources — the rows are never read from live dev-specs, so a spec
    # edited since the lock cannot change what this package claims to contain.
    _verify_fan_in_against_manifest(identity, runtime)

    run_entry = runtime.read_vault_entry(identity.run_uid) or {}
    run_folder = str((run_entry.get("frontmatter") or {}).get("run_folder") or "")
    if not run_folder:
        # refusal: priced/false-success — a package is built and its identity recorded without the release-leg wait ever being evaluated, so the candidate_built event asserts settled legs that nothing checked
        raise release_package.PackageRefusal(
            f"release run {identity.run_uid} declares no run_folder, so its "
            f"leg events cannot be read and the wait cannot be evaluated"
        )
    events = runtime.read_events(Path(tropo_roots.STUDIO_ROOT) / run_folder)

    # F1 step 5b (design r4.1 §5): WHICH legs this release waits on is the run's
    # VERIFIED binding's answer, through `release_legs.leg_answer` — the same
    # function the engine's wait step asks, so a package cannot wait on a leg the
    # engine did not, or skip one it did. A run with no verified binding waits on
    # both, as before. A DRIFTED binding refuses here: no package is produced
    # against bound evidence that no longer matches (Q7).
    # The release/dev decision is made against the ACTIVATION entry's own
    # pipeline, never the run entry's mutable field (5a correction 1).
    _activation_fm = (runtime.read_vault_entry(identity.activation_uid) or {}).get("frontmatter") or {}
    context = release_applicability.bound_policy(
        events, run_entry.get("frontmatter") or {},
        activation_uid=identity.activation_uid, run_uid=identity.run_uid,
        release_root_uid=release_package.RELEASE_PIPELINE_UID,
        declared_pipeline_uid=release_applicability.declared_pipeline_uid(
            _activation_fm, events) or None)
    if context.status == release_applicability.CONTEXT_DRIFTED:
        # refusal: priced/false-success — a package built against a claim-policy binding that no longer verifies would carry legs and instruments chosen by a policy nobody can attribute to the lock that authorized this run
        raise release_package.PackageRefusal(
            f"release run {identity.run_uid}'s bound claim policy has drifted — "
            f"{context.reason}. No package is produced against a binding that no "
            f"longer verifies; restore the run's locked records, or abandon and "
            f"re-lock the plan.")
    required, binding_sha256 = release_legs.leg_answer(context)

    # One definition, two readers: the same derivation the engine uses at the
    # wait step. A package must not be able to disagree with the engine about
    # whether the legs settled.
    leg_records = release_legs.leg_records_from_events(events)
    states = release_legs.assert_ready_to_freeze(
        identity.run_uid, leg_records, runtime.read_vault_entry, required=required
    )
    return identity, states, release_legs.leg_wait_record(
        required, states, binding_sha256=binding_sha256)


def _verify_fan_in_against_manifest(identity, runtime):
    """Prove the membership recorded at lock time has not moved since.

    The manifest is the lock's own immutable artefact. Reading the rows from
    there and recomputing gives one source and a proof of integrity; reading
    them from the current dev-specs would give two sources, and the newer one
    would silently win.
    """
    plan = runtime.read_vault_entry(identity.plan_uid) or {}
    ref = str((plan.get("frontmatter") or {}).get("fan_in_manifest_ref") or "")
    if not ref:
        # refusal: priced/false-success — the fan-in membership digest is trusted with no manifest to check it against, so the box claims to contain the dev-spec set locked at fan-in while nothing proved that set has not moved
        raise release_package.PackageRefusal(_step_refusal_text(
            "f9365ede",
            f"release-plan {identity.plan_uid} names no fan_in_manifest_ref, "
            f"so the digest it recorded cannot be checked against anything",
            harm="a package claiming a verified fan-in whose digest was never "
                 "checked against anything",
        ))
    path = Path(tropo_roots.STUDIO_ROOT) / ref
    if not path.is_file():
        # refusal: priced/false-success — the recorded fan-in digest is accepted as proof of package membership with its manifest missing entirely, so the package's contents rest on a number nothing can verify
        raise release_package.PackageRefusal(_step_refusal_text(
            "f9365ede",
            f"fan-in manifest for {identity.plan_uid} does not resolve at "
            f"{path}; refusing rather than trusting a digest with no manifest",
            harm="package membership resting on a number nothing can verify",
        ))
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        # refusal: misuse — the fan-in manifest does not parse; unreadable input
        raise release_package.PackageRefusal(
            f"fan-in manifest at {path} does not parse: {exc}"
        ) from exc
    release_package.verify_fan_in_digest(identity, manifest.get("rows") or [])


def _load_pipeline_runtime():
    """The engine, imported by path. Its event reader is the one we reuse."""
    path = os.path.join(tropo_roots.VAULT_DIR, 'tools', '9e7003b1.py')
    spec = importlib.util.spec_from_file_location('_pipeline_runtime', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules['_pipeline_runtime'] = module
    spec.loader.exec_module(module)
    return module


def _refresh_run_state(runtime, run_folder_abs, run_frontmatter, activation_uid):
    """Rewrite run.state.json from the journal, exactly as an engine action does.

    F1 step 5a piece F — design step5 §6 "The external writers refresh the
    projection", closing critic B's M2. This tool appends candidate rows to a
    release run's journal from OUTSIDE the engine, and nothing rewrote the
    projection afterwards. The walker (the release runner, deleted with the old
    release path, f015578a82ba) re-read run.state.json before every binding, so
    between a rebuild here and the next engine action it read a retired
    candidate's passes as still done:
    full-validator and release-harness came back verified instead of STALE with
    their `reverify-step` commands, the walk ran on, and it failed at the freeze
    with a refusal that writes nothing — leaving the stale file in place.

    Deliberately the engine's own line and not a projection assembled here.
    Every action in 9e7003b1.py refreshes with exactly
    `write_run_state_json(run_folder, pr["frontmatter"], derive_state(read_events(run_folder)), activation_uid)`,
    and the journal is RE-READ rather than reusing events read before the
    append: the row just written is the whole reason for the refresh.
    """
    runtime.write_run_state_json(
        run_folder_abs, run_frontmatter,
        runtime.derive_state(runtime.read_events(run_folder_abs)),
        activation_uid)


def stage6_freeze_package(identity, zip_file, new_version, actor='tropo-build-release.py',
                          legs=None, reused=None):
    """Hash the shipped bytes once and record the one package identity.

    `legs` (F1 step 5b) is what `stage6_package_authority` recorded about the
    leg wait it evaluated — which legs, on what basis, and the binding that said
    so — and goes on the candidate_built payload verbatim, so the candidate
    names the proof it was built on (Argus Q2: "bind the actual proof used into
    both relevant payloads").

    The digest is taken from the final zip on disk — not the build directory,
    not a value a caller supplies. Every AC7 instrument afterwards names its
    subject by this number, so a digest sourced from anything else makes all
    four of them describe an artefact that never shipped.

    Both candidate appends are followed by `_refresh_run_state`, so the run's
    projection never lags its own journal (piece F). It is not wrapped: a
    refresh that cannot run is the same class of failure as an append that
    cannot run, and this function already lets that one out.
    """
    package_sha256 = release_package.hash_final_zip(Path(zip_file))
    runtime = _load_pipeline_runtime()
    run_entry = runtime.read_vault_entry(identity.run_uid) or {}
    run_folder = str((run_entry.get("frontmatter") or {}).get("run_folder") or "")
    events = runtime.read_events(Path(tropo_roots.STUDIO_ROOT) / run_folder)

    # v1.91 S2 AC1 (3fb41c99): the build writes BYTES-PRODUCED, not evidence.
    # The old package_frozen emit here carried "these are the bytes I produced"
    # while the freeze tool's same-named event carried "these bytes have four
    # passing receipts" -- one name, two assertions, and a precondition the
    # build guaranteed true (the freeze step could never run). The split:
    # candidate_built is the build's event; package_frozen belongs to the
    # freeze tool alone. Idempotency keys the candidate axis.
    existing = release_package.active_candidate(events, identity.run_uid)
    if existing and existing.get("candidate_sha256") == package_sha256:
        if reused and 'source_binding' in reused:
            prior_reuse = existing.get('reused_candidate_archive') or {}
            if prior_reuse.get('source_binding') != reused['source_binding']:
                raise release_package.PackageRefusal(
                    'existing same-byte candidate has a different or absent source binding; '
                    're-evaluate the existing candidate context before retrying')
        print(f'  ✓ candidate already built at {package_sha256[:12]}… (idempotent retry)')
        return package_sha256
    if release_package.active_frozen_payload(events, identity.run_uid):
        # refusal: priced/false-success — a second candidate is appended to a run that already carries a frozen package, so receipts bound to the old digest are read as attesting bytes they never touched
        raise release_package.PackageRefusal(
            f'cannot record a new candidate for run {identity.run_uid} while an '
            f'active package_frozen exists. The tool that superseded a frozen '
            f'package was retired with the old release path (dev-spec '
            f'f015578a82ba): bytes change, evidence does not transfer')

    # INVALIDATE THE SUPERSEDED CANDIDATE BEFORE APPENDING THE NEW ONE.
    #
    # Three cases were handled above and a fourth was not: an active candidate
    # with a DIFFERENT sha and no frozen payload fell straight through to the
    # append, putting two live candidate_built events in one run's stream.
    # active_candidate() then refuses on replay — correctly, because receipts
    # bind to a candidate digest and two live candidates make the evidence set
    # ambiguous. The guard is right; this writer was wrong.
    #
    # It is self-compounding, which is what made it expensive: once two exist,
    # the idempotency check at the top of this function is itself a call to
    # active_candidate(), so the next build crashes before it can record its own
    # candidate. Append-only plus strict-order replay means a later invalidation
    # cannot repair it — the refusal fires earlier in the replay than the fix
    # lands. Run 42261546 was made permanently unreadable on this axis that way.
    #
    # The cure needed no new vocabulary. candidate_invalidated_payload already
    # existed, and its own docstring describes exactly this case: "retire a
    # candidate whose bytes changed before freeze ... the cheap, private case",
    # deliberately distinct from package_superseded which is reserved for an
    # already-FROZEN package. The primitive was built and this caller never used
    # it — the same writer-and-reader-never-introduced shape as the rest of this
    # cycle's findings, at the level of a call that was never made.
    #
    # Found by vela-v74 while rebuilding after the profile lock; diagnosis
    # reproduced live before this fix (argus-a158, 2026-08-26).
    if existing:
        _old_sha = str(existing.get("candidate_sha256") or "")
        try:
            _inval = runtime.make_event(
                release_package.CANDIDATE_INVALIDATED_EVENT,
                BUILD_TOOL_UID,
                actor_label=BUILD_TOOL_SOURCE,
                data=release_package.candidate_invalidated_payload(
                    identity.run_uid, _old_sha,
                    "bytes changed before freeze: rebuild produced "
                    f"{package_sha256[:12]}, retiring {_old_sha[:12]}",
                ),
                trace_id=identity.run_uid,
            )
            runtime.append_event(
                Path(tropo_roots.STUDIO_ROOT) / run_folder, _inval)
        except Exception as exc:  # noqa: BLE001
            # refusal: priced/false-success — appending a second live candidate would leave two active digests in one run's stream, so receipts bound to the first are read as attesting bytes they never covered
            raise release_package.PackageRefusal(
                f"could not invalidate superseded candidate {_old_sha[:12]} for "
                f"run {identity.run_uid}: {exc}. Refusing rather than appending "
                f"a second live candidate, which would make this run's evidence "
                f"set permanently unreadable."
            ) from exc
        _refresh_run_state(runtime, Path(tropo_roots.STUDIO_ROOT) / run_folder,
                           run_entry.get("frontmatter") or {},
                           identity.activation_uid)
        print(f'  ✓ candidate {_old_sha[:12]}… invalidated (bytes changed '
              f'before freeze)')

    payload = release_package.candidate_built_payload(
        identity, Path(zip_file), package_sha256, version=new_version
    )
    if legs is not None:
        payload["release_legs"] = dict(legs)
    if reused:
        # F1 step 14a: these bytes are a candidate-lane archive reused unchanged;
        # the candidate names it, so a reader of the run knows the package's
        # provenance and that its digest is the candidate's archive_sha256.
        payload["reused_candidate_archive"] = {
            "archive": str(reused.get("archive") or ""),
            "archive_sha256": str(reused.get("archive_sha256") or ""),
            "manifest": str(reused.get("manifest") or ""),
        }
        if 'source_binding' in reused:
            payload["reused_candidate_archive"].update({
                name: reused[name] for name in ('source_root', 'source_commit',
                    'operator_root', 'operator_commit', 'source_binding')})
    # A148 addendum item 1: package_frozen is a RUN-LOCAL event and belongs on
    # the runtime's own writer, not a subprocess to tropo-emit-event.py. The
    # subprocess call was wrong three ways at once — it passed --run-folder,
    # which is not a flag that exists; it omitted --lifecycle, which is
    # required; and it hardcoded --as talos, so identical bytes would carry
    # different provenance depending on who ran the build.
    #
    # It would have failed on every real invocation. It never did here because
    # nothing had yet driven this path end to end, which is precisely the
    # helper-green gap this whole NO-GO is about.
    #
    # The tool is the author: a1b8c2d4 is this script's registered uid, and it
    # is the same whoever is at the keyboard.
    try:
        event = runtime.make_event(
            release_package.CANDIDATE_BUILT_EVENT,
            BUILD_TOOL_UID,
            actor_label=BUILD_TOOL_SOURCE,
            data=payload,
            trace_id=identity.run_uid,
        )
        runtime.append_event(Path(tropo_roots.STUDIO_ROOT) / run_folder, event)
    except Exception as exc:  # noqa: BLE001 -- a package with no identity cannot ship
        # refusal: priced/unreconstructable-identity-or-lineage — a zip sits in dist with no candidate_built appended to the run's stream, leaving a permanent hole in that run's package lineage and no digest a receipt can bind to
        raise release_package.PackageRefusal(
            f"candidate_built could not be recorded for run {identity.run_uid}: "
            f"{exc}. A package whose identity was never recorded cannot be "
            f"verified or published, so this refuses rather than leaving a zip "
            f"nobody can bind a receipt to."
        ) from exc
    _refresh_run_state(runtime, Path(tropo_roots.STUDIO_ROOT) / run_folder,
                       run_entry.get("frontmatter") or {},
                       identity.activation_uid)
    print(f'  ✓ candidate_built recorded: {package_sha256[:12]}… '
          f'(run {identity.run_uid})')
    return package_sha256


def states_summary(payload):
    """The identity fields carried on the freeze, for the operator line."""
    return [key for key in payload if key.endswith('_uid') or key == 'fan_in_digest']


def step_11_zip_and_upload(build_dir, new_version, dist_dir, dry_run=False):
    """Step 11 — Zip ONLY (Release Coupling, fbe50871). The upload (Supabase zip +
    update-manifest) that used to live here moved to tropo-publish-release.py --fire —
    the build now ends fully private, on every channel, by construction. Name kept
    (not renamed to step_11_zip) to minimize call-site churn; the docstring is the
    source of truth for what it actually does now."""
    print('Step 11 — Zip (private; upload moved to tropo-publish-release.py --fire)')
    if dry_run:
        print('  --dry-run: skipping zip')
        return

    zip_path_base = os.path.join(dist_dir, f"tropo-os-v{new_version}")
    shutil.make_archive(zip_path_base, 'zip', build_dir)
    zip_file = f"{zip_path_base}.zip"
    print(f'  ✓ Zipped to {zip_file}')
    print('  PUBLISH: not-staged — nothing left this machine. '
          'Run tropo-publish-release.py to stage, then --fire to publish.')
    # S3 AC6 (176a8995): the zip is the moment a build becomes a completed
    # build, so this is where the built-but-unpublished marker is written.
    marker = _write_publish_pending_marker(new_version)
    print(f'  ✓ publish-pending marker written: {marker} (publish_state=not-staged; '
          f'boot 5.1.8 nags until fire or defer; verify-live green clears it)')


#: S3 AC6 (176a8995): the built-but-unpublished marker boot step 5.1.8 reads
#: (fbe50871 owns the contract). Written HERE by the zip step — the step that
#: turns a build into a completed build — and flipped to publish_state "live"
#: by tropo-verify-release-live.py on COMPLETE. Before v1.91 nothing wrote it
#: (Argus F-07), so the boot line had never once spoken.
PUBLISH_PENDING_REL = os.path.join('.tropo', 'publish-pending.json')


def _write_publish_pending_marker(new_version):
    """S3 AC6 (176a8995): write STUDIO_ROOT/.tropo/publish-pending.json.

    publish_state "not-staged" is the same word this step already prints on the
    PUBLISH line; it is outside fbe50871's {live, deferred-by-mike} silent set,
    so the boot line fires on it. The write is atomic (tmp + replace) so a
    death mid-write cannot leave a half-marker the boot reader trips on.
    """
    path = Path(tropo_roots.STUDIO_ROOT) / PUBLISH_PENDING_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    # S2 (f0155dd8ab09): the marker is STUDIO state — tracked, read by boot —
    # so it is written only when the publish state actually changes. A rebuild
    # of the same version that is still not-staged leaves the file byte-for-
    # byte alone; otherwise every build attempt from whichever clone built
    # rewrote it and the founder's fast-forward refused on a timestamp.
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding='utf-8')) or {}
        except (OSError, ValueError):
            existing = {}
        if (str(existing.get("version")) == str(new_version)
                and existing.get("publish_state") == "not-staged"):
            return path
    body = {
        "version": str(new_version),
        "publish_state": "not-staged",
        "written_at": datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        "written_by": "tropo-build-release.py step_11_zip_and_upload",
        "cure": "python3 vault/tools/tropo-publish-release.py stage --version "
                f"{new_version}; then preflight + fire, or defer",
    }
    staged = path.with_name(f'.{path.name}.tmp')
    staged.write_text(json.dumps(body, indent=2, sort_keys=True) + '\n',
                      encoding='utf-8')
    os.replace(staged, path)
    return path


#: Wall-clock ceiling for the studio validator-debt ratchet subprocess. Named
#: because it has been bumped three times and its test asserted a copy of the
#: literal, so the third bump (420 -> 1080, metis-g105 07f13225) left the test
#: red on the release path it was bumped for. One definition, two readers.
STUDIO_DEBT_RATCHET_TIMEOUT_S = 1080

#: Wall-clock ceiling for the Step 0 full vault rebuild. The retrospective named
#: this one as "300s vs 25min" — a limit set when the rebuild was fast, left
#: alone while the vault grew, and finally discovered by a build that could never
#: pass its own first step. Bumped 300 -> 2400 by metis-g105 on the strength of a
#: 24m22s measurement.
#:
#: RE-MEASURED 2026-08-09 (talos-t40): 278.3s on this machine before velocity
#: item 1, and 204.4s after. That is 7x below the measurement this ceiling was
#: sized against, on the same command and the same vault, which is a machine
#: difference nobody has reconciled yet — see the open question with Metis.
#: The ceiling stays at 2400 deliberately: it costs nothing when the rebuild is
#: healthy, and the failure it guards against is a build hanging unattended.
#: Do not lower it on the strength of the faster machine alone.
STEP0_VAULT_REBUILD_TIMEOUT_S = 2400


_VALIDATOR_SNAPSHOT_EXCLUDES = frozenset({
    '.git', '__pycache__', '.pytest_cache', 'node_modules',
    'archive', 'recycle', 'tropo-releases',
})


def _validator_tree_snapshot(root):
    digest = hashlib.sha256()
    count = 0
    root_path = Path(root).resolve()
    for path in sorted(root_path.rglob('*'), key=lambda item: item.as_posix()):
        relative = path.relative_to(root_path)
        if any(part in _VALIDATOR_SNAPSHOT_EXCLUDES for part in relative.parts):
            continue
        if path.is_symlink():
            raw = os.readlink(path).encode('utf-8')
            kind = b'L'
        elif path.is_file():
            try:
                raw = path.read_bytes()
            except OSError:
                continue
            kind = b'F'
        else:
            continue
        digest.update(kind)
        digest.update(relative.as_posix().encode('utf-8'))
        digest.update(b'\0')
        digest.update(hashlib.sha256(raw).digest())
        count += 1
    return digest.hexdigest(), count


def _write_build_provenance(new_version, enforcement_bypassed=False, _publish_state_provenance=None,
                            studio_health_ran=True):
    """v1.91 S1 AC5: the build's permanent record carries its enforcement
    state. A bypassed build says so (v1.90 shipped bypassed with provenance
    identical to a clean build — the gap this closes); a clean build records
    skipped:false so a MISSING field is detectable drift, never ambiguous
    silence.

    `studio_health_ran` closes the SAME gap one turn later. When the
    source-studio checks moved off the release switch (2026-08-25), this record
    would otherwise have said "enforcement gate ran" for a gate that did not run
    — provenance identical to a build that actually gated, which is precisely
    the defect the paragraph above describes. A record that cannot distinguish
    "passed" from "not attempted" is not provenance."""
    if DRY_RUN:
        return
    _prov_dir = os.path.join(tropo_roots.RELEASES_DIR, f'v{new_version}')
    os.makedirs(_prov_dir, exist_ok=True)
    _prov_path = os.path.join(_prov_dir, 'build-provenance.json')
    payload = {
        "version": new_version,
        "built_at": datetime.now().strftime('%Y-%m-%dT%H:%M:%SZ'),
        "enforcement_bypass": {
            "skipped": bool(enforcement_bypassed),
            "env": 'TROPO_SKIP_ENFORCEMENT_GATE=1' if enforcement_bypassed else None,
            "note": ('TRUE-EMERGENCY use only (post-v1.50.0 ruling); a routine '
                     'ship invoking the bypass is a substrate-discipline '
                     'violation') if enforcement_bypassed
                    else ('enforcement gate ran' if studio_health_ran
                          else 'enforcement gate NOT ATTEMPTED — source-studio '
                               'health is off the release switch; this is not a '
                               'pass'),
        },
        "studio_health_checks": {
            "ran": bool(studio_health_ran),
            "steps": ["step_0a_debt_ratchet", "step_1_capability_membership"],
            "note": ('gated this build' if studio_health_ran
                     else 'relocated off the release switch — they examine no '
                          'byte that ships; run `npm test`, or set '
                          'TROPO_BUILD_STUDIO_HEALTH=1'),
        },
    }
    if _publish_state_provenance:
        payload.update(_publish_state_provenance)
    with open(_prov_path, 'w') as f:
        json.dump(payload, f, indent=2)
    _ps = (_publish_state_provenance or {}).get('publish_state')
    print(f'  Build provenance: {_prov_path} (publish_state={_ps}, '
          f'enforcement_bypass={bool(enforcement_bypassed)})')


def _write_validation_receipt(receipt):
    path = (
        tropo_roots.STUDIO_ROOT
        / '.tropo-studio'
        / 'locks'
        / 'build-validation-receipt.json'
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(f'.{path.name}.tmp')
    staged.write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + '\n',
        encoding='utf-8',
    )
    os.replace(staged, path)
    return path


def _run_post_rebuild_validation(attempt_id):
    """Run the one authoritative validator after rebuild and seal its receipt."""
    ratchet = os.path.join(
        tropo_roots.VAULT_DIR,
        'tools',
        'tests',
        'test_post_migration_release_clean.py',
    )
    print(
        'Step 0a — Authoritative post-rebuild validation '
        f'(attempt={attempt_id}):'
    )
    started = datetime.now().astimezone().isoformat()
    try:
        result = subprocess.run(
            [sys.executable, ratchet],
            capture_output=True,
            text=True,
            cwd=tropo_roots.STUDIO_ROOT,
            timeout=STUDIO_DEBT_RATCHET_TIMEOUT_S,
        )
        output = (result.stdout or '') + (result.stderr or '')
        returncode = result.returncode
    except (OSError, subprocess.SubprocessError) as exc:
        output = f'validator ratchet could not run: {exc}'
        returncode = 2
    if output:
        print('  ' + output.strip().replace('\n', '\n  '))
    match = re.search(
        r'Result:\s*(\d+) passed,\s*(\d+) failed',
        output,
    )
    tree_sha256, tree_file_count = _validator_tree_snapshot(
        tropo_roots.STUDIO_ROOT
    )
    receipt = {
        'schema_version': 1,
        'attempt_id': attempt_id,
        'phase': 'post-rebuild',
        'started_at': started,
        'finished_at': datetime.now().astimezone().isoformat(),
        'validator_returncode': returncode,
        'summary': (
            {
                'passed': int(match.group(1)),
                'failed': int(match.group(2)),
            }
            if match else None
        ),
        'tree_sha256': tree_sha256,
        'tree_file_count': tree_file_count,
        'output_sha256': hashlib.sha256(output.encode('utf-8')).hexdigest(),
        'output_tail': '\n'.join(output.splitlines()[-40:]),
        'clear': returncode == 0 and match is not None,
    }
    receipt_path = _write_validation_receipt(receipt)
    print(
        f'  Validation receipt: {receipt_path} '
        f'(tree={tree_sha256[:12]}…, files={tree_file_count}, '
        f'clear={receipt["clear"]})'
    )
    if not receipt['clear']:
        print(
            '  ✗ Build REFUSED — post-rebuild validator/ratchet did not '
            'produce a clear, parseable receipt.'
        )
    return receipt


# ═══════════════════════════════════════════════════════════════════════════
# F1 §4 (f01534a55e2b) — THE NO-SEAL SCRATCH PREFLIGHT
#
# The task this folds in (f0158b5e17e0) is Mike's sentence: "It's as if we
# can't figure out what our release machinery does and then ensure that we
# will pass all its requirements before we say build. I debugged my C code by
# compiling it. I let the compiler find errors that I should have caught."
# The v1.94 journal is the measurement — build step 8654900a redeclared six
# times on one day, each redeclaration a real requirement discovered by
# tripping it, because the build stops at the first failing guard.
#
# This mode is the other half of the cure (the requirements table in
# tropo-release-preflight.py --requirements is the first). It assembles a
# candidate in a scratch directory, runs BOTH guard phases through the SAME
# registry the real build runs, collects every result, and seals nothing.
#
# WHAT IT DELIBERATELY IS NOT:
#   * not a second gate list — it calls preflight.build_registry(), the one
#     roster, and never a guard function directly;
#   * not a third copy of the build step order — it calls the candidate-box
#     tool's assemble_for_preflight(), for the reason that tool's own comment
#     at :281-289 gives about the two copies that already exist;
#   * not a waiver mechanism. The older task's item 3 asked for
#     `--preflight-waived --reason`; §4 refuses it in as many words ("Do not
#     add the older task's generic preflight-waiver CLI: the established
#     explicit skip/disposition mechanism is the one exception path"), so
#     there is no flag here that turns a red preflight green.
# ═══════════════════════════════════════════════════════════════════════════

#: The scratch home, under the resolved DEV HOME and pointedly NOT under
#: tropo_roots.RELEASES_DIR. §4: "assemble in a fresh scratch directory outside
#: the release output location". The refusal below re-checks it rather than
#: trusting this constant, because the two are only different as long as
#: nobody renames one of them.
PREFLIGHT_SCRATCH_DIRNAME = 'tropo-preflight-scratch'

#: The older task's item 2, by name: "write nothing to the run journal except
#: one `tropo.release.preflight_completed` row carrying the pass/fail per row."
PREFLIGHT_SUMMARY_EVENT = 'tropo.release.preflight_completed'

PREFLIGHT_EXIT_OK = 0
PREFLIGHT_EXIT_NOT_GREEN = 2
PREFLIGHT_EXIT_OPERATIONAL = 3


def _tree_dirty_paths(root):
    """Every path git reports dirty at `root`, or None when it is not a git tree.

    §4: "bind the summary to the actual source tree, including dirty-state
    honesty". A preflight judges the WORKING tree, not HEAD — that is the
    point of running it before the build — so a summary that names only the
    commit describes a tree that may not exist anywhere. None (cannot tell)
    and [] (clean) are different answers and are reported differently.
    """
    try:
        result = subprocess.run(
            ['git', '-C', str(root), 'status', '--porcelain'],
            capture_output=True, text=True, timeout=60)
    except Exception:  # noqa: BLE001 — cannot tell is not a verdict
        return None
    if result.returncode != 0:
        return None
    paths = []
    for line in (result.stdout or '').splitlines():
        if not line.strip():
            continue
        # porcelain v1: two status columns, a space, then the path (or
        # "old -> new" for a rename; the new name is what exists now).
        entry = line[3:].strip() if len(line) > 3 else line.strip()
        if ' -> ' in entry:
            entry = entry.split(' -> ', 1)[1]
        paths.append(entry.strip('"'))
    return sorted(paths)


def candidate_archive_reusable(manifest_path, current_tree, target_version):
    """(eligible, reason, archive_path) — may THIS candidate directory's sealed archive
    be the release's package, unchanged?

    F1 step 14a, the archive half over the step 9 tree half: `candidate_box_reusable`
    proves the tree (manifest shape, source commit, clean tree, the box on disk
    re-folded to its manifest digest); this proves the ARCHIVE, in the ZIP-byte
    domain the release identity actually lives in (Argus, steps 13/14 decisions:
    a tree fold and a ZIP hash "cannot be equated"). Eligibility additionally
    needs: the box to declare the target version (a candidate is never re-stamped —
    a version it does not already carry is a named mismatch, not a rewrite); a
    bound archive identity (`archive_name`/`archive_sha256` — an older box with
    none falls back by name); the archive present beside the manifest; and its
    bytes re-hashing to the recorded `archive_sha256`. Every mismatch is NAMED.
    """
    manifest_path = Path(manifest_path)
    if manifest_path.is_dir():
        manifest_path = manifest_path / 'CANDIDATE-BOX-MANIFEST.json'
    ok, reason = candidate_box_reusable(manifest_path, current_tree)
    if not ok:
        return False, reason, None
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    declared = str(manifest.get('box_declared_version') or '').strip()
    if declared != str(target_version):
        return False, (f'the box declares version {declared or "(none)"} and this release is '
                       f'{target_version}; a reused box is never re-stamped'), None
    archive_name = str(manifest.get('archive_name') or '').strip()
    recorded = str(manifest.get('archive_sha256') or '').strip()
    if not archive_name or not recorded:
        return False, ('the manifest binds no archive identity (archive_name/archive_sha256): an '
                       'older box with no sealed archive cannot prove ZIP-byte equality from a '
                       'tree fold'), None
    archive = manifest_path.parent / archive_name
    if not archive.is_file():
        return False, f'the sealed archive {archive} named by the manifest is not there', None
    actual = release_package.hash_final_zip(archive)
    if actual != recorded:
        return False, (f'the sealed archive hashes to {actual[:12]} but the manifest recorded '
                       f'{recorded[:12]}; the archive changed after it was sealed'), None
    #: THE ARCHIVE MUST CONTAIN THE TREE (Argus's pre-handoff review, finding 1). The
    #: tree predicate proved the box directory and the byte hash proved the archive is
    #: unchanged since sealing; neither says the archive holds THAT tree. Its members
    #: are digested with the candidate tool's own definition and must equal the
    #: manifest's per-file inventory exactly — every file, no extra member, every
    #: digest — and fold to the manifest's tree digest. A ZIP of other content with an
    #: accurate archive_sha256 is named for what it is and never becomes the package.
    cbox = _candidate_box_tool()
    try:
        members, archive_fold, _archive_content = cbox.digest_archive(archive)
    except Exception as exc:  # noqa: BLE001 — cannot read is not eligible
        return False, (f'the sealed archive {archive.name} cannot be read as a box '
                       f'({type(exc).__name__}: {exc})'), None
    expected = manifest.get('files') if isinstance(manifest.get('files'), dict) else None
    tree_digest = str(manifest.get('package_sha256') or '')
    if expected is None or members != expected or archive_fold != tree_digest:
        difference = (cbox.describe_tree_difference(expected, members) if expected is not None
                      else 'the manifest lists no files, so no member can be matched to one')
        return False, (f'the sealed archive {archive.name} does not contain the tree its manifest '
                       f'describes ({difference}); its bytes hash correctly, but they are not this '
                       f'box'), None
    return True, (f'the sealed archive {archive.name} re-hashes to {recorded[:12]} in the ZIP-byte '
                  f'domain and its {len(members)} members fold to the manifest\'s tree digest '
                  f'{tree_digest[:12]}, over a tree that {reason}'), archive


def _candidate_box_tool():
    """The candidate-box tool, loaded once by path: `digest_tree`, `digest_archive` and
    `describe_tree_difference` are ITS definitions, never re-written here."""
    name = '_tropo_candidate_box_archive'
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, Path(__file__).resolve().with_name('tropo-build-candidate-box.py'))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _extract_sealed_archive(archive, build_dir):
    """Unpack the sealed archive into the build directory, member by member.

    F1 step 14a (Argus's pre-handoff review, finding 1: "the release gates must
    inspect those same eventual archive bytes, not a separately trusted
    directory"). The gates read what will BE the package. The box directory
    beside the manifest is never copied — the seal stopped trusting it the
    moment the archive was validated against the manifest, and a directory copy
    would also walk around the copy_file verdict census this build keeps for
    every file it places. Refuses a member that would land outside the build
    directory. A build directory that already holds something (a retried
    `--target` build) is cleared first — it is this build's own output, exactly
    as step 2 clears the generated directory — so the gates never read a tree
    that is neither the archive nor the assembly.
    """
    import zipfile  # noqa: PLC0415

    build = Path(build_dir).resolve()
    if build.is_dir() and any(build.iterdir()):
        shutil.rmtree(str(build))
        print(f'  · cleared the previous contents of {build} (a reused archive is the whole build)')
    build.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            target = (build / info.filename).resolve()
            if target != build and build not in target.parents:
                # refusal: priced/false-success — a member escaping the build directory would write outside the package the gates then judge
                raise release_package.PackageRefusal(
                    f'archive member {info.filename!r} would land outside {build}; the archive is not a box')
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, 'wb') as dst:
                shutil.copyfileobj(src, dst)
            mode = (info.external_attr >> 16) & 0o7777
            if mode:
                os.chmod(target, mode)


def _reuse_candidate_box(reuse_dir, new_version, build_dir, dist_dir, activation_uid, *, source_root=None):
    """Take the reuse path if the offered candidate is the exact eligible artifact; else None.

    On reuse: the sealed archive is UNPACKED into the build directory ONLY so the
    release-only validation gates (`step_3c`, `step_10b`, `step_10_9`) run over
    the archive's own content; nothing is re-stamped, regenerated or re-zipped;
    the sealed archive's bytes are copied unchanged to the release's package
    path, which `stage6_freeze_package` then hashes — so the release's
    package_sha256 IS the candidate's `archive_sha256`. The publish-pending
    marker the zip step would have written is written here. Any refusal from
    the gates propagates exactly as on the assembly path.
    """
    ok, reason, archive = candidate_archive_reusable(
        reuse_dir, source_root if source_root is not None else tropo_roots.STUDIO_ROOT, new_version)
    print('F1 step 14a — candidate-box reuse:')
    if not ok:
        if source_root is not None:
            raise release_package.PackageRefusal(
                f'explicit candidate source is no longer eligible: {reason}; no assembly fallback')
        print(f'  ✗ not reusable: {reason}')
        print('  building through the current path instead.')
        print()
        return None
    print(f'  ✓ reusable: {reason}')
    manifest_path = Path(reuse_dir)
    if manifest_path.is_dir():
        manifest_path = manifest_path / 'CANDIDATE-BOX-MANIFEST.json'
    _extract_sealed_archive(archive, build_dir)
    print(f'  ✓ sealed archive unpacked to {build_dir} for the release-only gates '
          f'(the archive\'s own bytes, not the box directory; no assembly)')
    step_3c_assert_forward_targets(build_dir)
    step_10b_assert_shipped_tests_collect(build_dir)
    source_binding = step_10_9_candidate_gates(
        build_dir, activation_uid, dist_dir, version_string=new_version,
        **({'source_root': Path(source_root)} if source_root is not None else {}))
    if source_root is not None and not isinstance(source_binding, dict):
        raise release_package.PackageRefusal('explicit candidate source has no exact gate source binding')
    os.makedirs(dist_dir, exist_ok=True)
    zip_file = os.path.join(dist_dir, f'tropo-os-v{new_version}.zip')
    shutil.copyfile(str(archive), zip_file)
    reused_sha = release_package.hash_final_zip(Path(zip_file))
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if reused_sha != str(manifest.get('archive_sha256') or ''):
        # refusal: priced/false-success — the copied bytes are not the sealed archive's
        raise release_package.PackageRefusal(
            f'the reused package at {zip_file} hashes to {reused_sha[:12]}, not the sealed '
            f'archive {str(manifest.get("archive_sha256") or "")[:12]}; the copy did not preserve the bytes')
    print(f'  ✓ sealed archive reused unchanged as {zip_file}  ({reused_sha[:12]}…, ZIP-byte identity)')
    print('  PUBLISH: not-staged — nothing left this machine.')
    _write_publish_pending_marker(new_version)
    print()
    result = {'archive': str(archive), 'archive_sha256': reused_sha, 'manifest': str(manifest_path)}
    if source_root is not None:
        result.update(source_root=source_binding['source_root'],
                      source_commit=source_binding['source_commit'],
                      operator_root=source_binding['metadata_root'],
                      operator_commit=source_binding['metadata_commit'],
                      source_binding=source_binding)
    return result


def candidate_box_reusable(box_manifest, current_tree):
    """(eligible, reason) — may this candidate-lane box be reused as-is?

    F1 §6: "Reuse a candidate-lane box when existing source/input/provenance
    checks prove it is the exact eligible artifact; seal those bytes without
    rebuilding. Otherwise name the mismatch and build through the current
    path." This is the READ-ONLY half: the predicate, and nothing that calls
    it. The build does not take the reuse path here — wiring it in is a later
    step, and a predicate that is wired before it is proven is how the reused
    box and the freshly built one silently diverge.

    `box_manifest` is a parsed CANDIDATE-BOX-MANIFEST.json (or the path to
    one). `current_tree` is the source tree the release would otherwise build
    from. Eligibility is bytes-and-provenance, never intent:

      * the manifest must BE a candidate-box manifest (schema_id) and must say
        `not_a_release` — a release box is not a candidate-lane artifact;
      * its `source_commit` must equal the current tree's HEAD;
      * it must carry a `package_sha256`, because the digest is the artifact's
        identity and a manifest without one names nothing;
      * when the manifest is given as a PATH and its box is beside it, those
        bytes must still fold to that digest. A commit comparison alone says
        "reuse" about a box somebody edited afterwards, and the whole reason to
        reuse is to seal these bytes without rebuilding them. The fold is the
        candidate-box tool's own `digest_tree`, called rather than re-written,
        because a second digest definition would decide eligibility by a number
        the manifest's author never computed;
      * the current tree must be clean. A dirty tree shares HEAD with the box
        and not its bytes, which is the exact case where a commit comparison
        alone says "reuse" about a box that no longer matches the tree.

    Every mismatch is NAMED. "Not eligible" with no reason is how a reuse path
    gets quietly disabled and nobody notices the rebuild cost, and how a
    driver argues with the tool instead of reading it.
    """
    manifest_path = None
    manifest = box_manifest
    if isinstance(manifest, (str, Path)):
        path = Path(manifest)
        if not path.is_file():
            return False, f'no candidate-box manifest at {path}'
        manifest_path = path
        try:
            manifest = json.loads(path.read_text(encoding='utf-8'))
        except Exception as exc:  # noqa: BLE001
            return False, f'{path} is not readable JSON: {type(exc).__name__}: {exc}'
    if not isinstance(manifest, dict):
        return False, ('candidate-box manifest is %s, not an object'
                       % type(manifest).__name__)

    schema = str(manifest.get('schema_id') or '')
    if not schema.startswith('tropo.candidate-box/'):
        return False, (f'schema_id is {schema!r}, not a tropo.candidate-box/* '
                       f'manifest — this is not a candidate-lane box')
    if not manifest.get('not_a_release'):
        return False, ('manifest does not declare not_a_release; a release box '
                       'is not a candidate-lane artifact and must not be reused '
                       'as one')

    box_commit = str(manifest.get('source_commit') or '').strip()
    if not box_commit:
        return False, 'manifest names no source_commit, so it binds to no tree'
    tree_commit = _build_guards.git_tree_commit(str(current_tree))
    if not tree_commit:
        return False, (f'{current_tree} is not a git tree (no HEAD), so the box '
                       f'commit {box_commit[:12]} cannot be compared to it')
    if box_commit != tree_commit:
        return False, (f'source commit mismatch: box was built at '
                       f'{box_commit[:12]}, the tree is at {tree_commit[:12]}')

    digest = str(manifest.get('package_sha256') or '').strip()
    if not digest:
        return False, ('manifest carries no package_sha256, so these bytes have '
                       'no identity a receipt could bind to')

    bytes_verified = False
    if manifest_path is not None:
        box_dir = manifest_path.parent / 'box'
        if box_dir.is_dir():
            try:
                spec = importlib.util.spec_from_file_location(
                    '_tropo_candidate_box_digest',
                    Path(__file__).resolve().with_name('tropo-build-candidate-box.py'))
                cbox = importlib.util.module_from_spec(spec)
                sys.modules['_tropo_candidate_box_digest'] = cbox
                spec.loader.exec_module(cbox)
                _files, package_sha, _content = cbox.digest_tree(box_dir)
            except Exception as exc:  # noqa: BLE001 — cannot tell is not eligible
                return False, (f'the box at {box_dir} could not be digested '
                               f'({type(exc).__name__}: {exc}), so "these are the '
                               f'bytes the manifest names" cannot be established')
            if package_sha != digest:
                return False, (f'package digest mismatch: the manifest names '
                               f'{digest[:12]}, the box at {box_dir} folds to '
                               f'{package_sha[:12]} — those bytes changed after '
                               f'the manifest was written')
            bytes_verified = True

    dirty = _tree_dirty_paths(current_tree)
    if dirty is None:
        return False, (f'the dirty state of {current_tree} could not be read, so '
                       f'"the box matches the tree" cannot be established')
    if dirty:
        return False, ('the tree is dirty at %d path(s) (%s), so it shares HEAD '
                       'with the box and not its bytes'
                       % (len(dirty), ', '.join(dirty[:5])
                          + ('…' if len(dirty) > 5 else '')))

    return True, (
        'candidate box at commit %s matches the clean tree; package_sha256 %s %s'
        % (box_commit[:12], digest[:12],
           '(re-folded from the box on disk)' if bytes_verified
           else '(taken from the manifest; no box beside it to re-fold, so the '
                'bytes were NOT re-verified)'))


def preflight_is_green(*, failures, untested, assembled, journal_note):
    """(green, reasons) — THE strict rule, as one named predicate.

    §4 settles a disagreement the two real build steps still carry:
    `step_0_4_lock_static_gates` treats skipped-inputs-absent as ok, and
    `step_10_9_candidate_gates` treats it as not ok. For THIS mode the rule is
    the strict one, applied to both phases — "Missing inputs produce named
    untested rows and a non-green preflight, not skipped-green."

    It is a function rather than a boolean expression inside
    :func:`run_scratch_preflight` because each clause has to be falsifiable on
    its own. Inlined, a test asserting "an all-skipped run is not green" passes
    while the skip clause is deleted, as long as any OTHER clause is also
    false — which is the vacuous-assertion shape this studio keeps finding, and
    it happened here: the first draft of the mutation control for this rule
    stayed green because the fixture also had no reachable run journal.
    """
    reasons = []
    if failures:
        reasons.append('%d gate failure(s)' % len(failures))
    if untested:
        reasons.append('%d untested row(s) — a gate that did not run is not a pass'
                       % len(untested))
    if not assembled:
        reasons.append('the scratch candidate was not assembled')
    if journal_note:
        reasons.append(journal_note)
    return (not reasons), reasons


def _preflight_scratch_dir(target_version):
    """(scratch_dir, dev_home, source_label) — resolved through ONE seam.

    §4: "Reuse lib/tropo_roots.py:resolve_dev_home() and its source label for
    release/staging location; never re-derive parent hops." The label is
    RETURNED and printed rather than logged and discarded, because the whole
    reason it exists is so a driver can see which rule won — env, a per-machine
    declaration, or structural derivation — before development-tree rules are
    applied to what might be a customer directory.
    """
    dev_home, source = tropo_roots.resolve_dev_home(tropo_roots.STUDIO_ROOT)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
    scratch = (Path(dev_home) / PREFLIGHT_SCRATCH_DIRNAME
               / f'v{target_version}-{stamp}-{uuid.uuid4().hex[:8]}')
    return scratch, Path(dev_home), source


def _preflight_assemble(box_dir):
    """(ok, note) — assemble a candidate into `box_dir` through THE assembler.

    Never a local enumeration of step_3*/step_7*/step_9*: the candidate-box
    tool owns the sequence and this calls it. The ship-verdict resolver is
    armed first, exactly as that tool's own `load_builder` arms it before
    calling the assembler — unarmed, `copy_file` ships everything and no
    ship-artifact DENY applies to anything the preflight then judges.
    """
    spec = importlib.util.spec_from_file_location(
        '_tropo_candidate_box_assembler',
        Path(__file__).resolve().with_name('tropo-build-candidate-box.py'))
    if spec is None or spec.loader is None:
        return False, 'tropo-build-candidate-box.py could not be loaded'
    assembler = importlib.util.module_from_spec(spec)
    sys.modules['_tropo_candidate_box_assembler'] = assembler
    try:
        spec.loader.exec_module(assembler)
    except Exception as exc:  # noqa: BLE001
        return False, f'assembler could not be imported: {type(exc).__name__}: {exc}'
    box_dir.mkdir(parents=True, exist_ok=True)
    #: S9-10: the assembler's own `load_builder` establishes TWO invariants
    #: before calling assemble — it arms the ship-verdict resolver AND sets
    #: `builder.DRY_RUN = False`. This sibling path armed the resolver and
    #: dropped the other half, so a preflight invoked as
    #: `--preflight --dry-run` would have assembled a box with copy_file in
    #: dry-run and then judged the empty result. Forced here rather than
    #: guarded against, so the state is unrepresentable rather than merely
    #: unreached.
    global DRY_RUN
    DRY_RUN = False
    try:
        init_ship_verdicts(tropo_roots.STUDIO_ROOT, INDEX_PATH)
        stats = assembler.assemble_for_preflight(sys.modules[__name__], box_dir)
    except BaseException as exc:  # noqa: BLE001 — SystemExit from a step is a result
        return False, ('assembly did not complete: %s: %s'
                       % (type(exc).__name__, str(exc)[:400]))
    return True, ('assembled %s entries, manifest root %s, box version %s'
                  % (stats.get('entries'), stats.get('manifest_root'),
                     stats.get('box_version')))


def _preflight_journal_events(run_folder):
    """The run journal's event names, or None when there is no reachable run.

    Read through `9e7003b1.read_events`, the canonical run-journal reader, so
    the no-seal measurement below and every other consumer of a run journal
    agree about what a row is. Swallows its own failure: this is an OBSERVATION
    used to describe what the preflight did, never a gate, and a run whose
    journal cannot be read is already reported by `journal_notes`.
    """
    if run_folder is None:
        return None
    try:
        runtime = _load_pipeline_runtime()
        return [str(row.get('event') or '') for row in runtime.read_events(run_folder)]
    except Exception:  # noqa: BLE001 — an observation, never a verdict
        return None


def run_scratch_preflight(target_version, activation_uid):
    #: NO `force` PARAMETER, DELIBERATELY. It used to take one and thread it
    #: into build_context, where it turned the overwrite guard from a refusal
    #: into a PASS carrying a detail that denied the conflicting directory
    #: existed — and that false row was written into <run>/preflight.jsonl and
    #: into the summary as evidence. §4 forbids a generic preflight waiver; the
    #: established skip/disposition mechanism is the one exception path. Made
    #: unrepresentable rather than merely unreached: a parameter that does not
    #: exist cannot be passed back in by the next caller.
    """Run every guard whose inputs can be provided. Seal nothing. Return.

    §4, sentence by sentence:

      "assemble in a fresh scratch directory outside the release output
      location"  — :func:`_preflight_scratch_dir`, re-checked against
      tropo_roots.RELEASES_DIR below rather than assumed.

      "run every source/candidate guard whose inputs can be provided, collect
      all results"  — both phases through `registry.run_phase`, the same
      non-fatal collect-all path the standalone CLI uses. NOT
      step_0_4_lock_static_gates / step_10_9_candidate_gates: those sys.exit on
      the first bad phase, which is the compiler loop this mode exists to end.

      "Missing inputs produce named untested rows and a non-green preflight,
      not skipped-green"  — the STRICT rule, applied to BOTH phases. The two
      real build steps disagree today (Step 0.4 treats SKIPPED as ok, Step 10.9
      as not ok); §4 settles it for this mode and the settlement is that a gate
      that did not run is named and is not green.

      "seal/upload nothing and never advance the real release step"  — this
      function returns an exit code. It does not call step_11_zip_and_upload,
      stage6_freeze_package, step_2_create_output or anything that writes under
      RELEASES_DIR, and the summary row it writes records those three facts as
      data so a reader of the journal can check the claim rather than trust it.

      "Emit the existing per-guard evidence and one summary on the current
      run"  — write_evidence (the SAME preflight.jsonl rows every other caller
      writes) plus one `tropo.release.preflight_completed` event.

    A preflight that cannot reach the run journal SAYS SO and is not green: a
    preflight whose result nobody can read afterwards did not happen, and the
    runner's current-tree predicate reads exactly these rows.
    """
    preflight = _load_release_preflight()
    gate_inputs = preflight.gate_inputs
    registry = preflight.build_registry()
    studio_root = str(tropo_roots.STUDIO_ROOT)

    print('=' * 78)
    print(f'RELEASE PREFLIGHT (scratch; nothing is sealed) — target v{target_version}')
    print('=' * 78)

    scratch, dev_home, dev_home_source = _preflight_scratch_dir(target_version)
    releases_dir = Path(tropo_roots.RELEASES_DIR).resolve()
    print(f'  dev home:      {dev_home}  (source: {dev_home_source})')
    print(f'  releases dir:  {releases_dir}  (NOT written by this mode)')
    print(f'  scratch:       {scratch}')
    #: The PATH is the explicit origin §4 asks for. The CATEGORY -- "the
    #: development working tree, not a customer directory" -- was never
    #: measured by anything: no predicate decides whether STUDIO_ROOT is a
    #: development tree, and this tool ships (extraction_scope: ship). In an
    #: installed Studio it would print that sentence while running
    #: development-tree guards over a customer's files. Deleted rather than
    #: replaced with a predicate, which would be a new reader of a fact the
    #: `assembled` field below already witnesses.
    print(f'  source tree:   {studio_root}  (the extraction origin)')

    #: The "before" halves of the two no-seal measurements, taken before any
    #: guard runs. `_release_run_identity` is hoisted here from after the
    #: assembly for the same reason: it swallows its own failures and returns
    #: Nones, so moving it earlier changes nothing except making the journal
    #: baseline observable.
    run_folder, plan_uid, run_uid = _release_run_identity(activation_uid)
    releases_before = (
        sorted(q.relative_to(releases_dir).as_posix()
               for q in releases_dir.rglob('*'))
        if releases_dir.is_dir() else [])
    journal_before = _preflight_journal_events(run_folder)

    try:
        scratch.resolve().relative_to(releases_dir)
        inside = True
    except ValueError:
        inside = False
    #: S9-13: the SOURCE TREE is the other boundary, and it was never checked.
    #: The refusal above guards the release output location; a scratch inside
    #: the Studio being judged is the worse case, because the mode then writes
    #: into the very tree its guards are scanning. `dev_home` is resolvable to
    #: somewhere inside the Studio (an env var, a declaration), so this is not
    #: hypothetical.
    try:
        scratch.resolve().relative_to(Path(studio_root).resolve())
        in_source = True
    except ValueError:
        in_source = False
    if inside or in_source:
        where = ('the release output location %s' % releases_dir if inside
                 else 'the source tree it is judging, %s' % studio_root)
        print(f'\n  ✗ PREFLIGHT REFUSED — the scratch directory {scratch} is '
              f'inside {where}. A preflight that writes where it reads is not '
              f'a preflight.',
              file=sys.stderr)
        return PREFLIGHT_EXIT_OPERATIONAL

    tree_commit = _build_guards.git_tree_commit(studio_root)
    dirty = _tree_dirty_paths(studio_root)
    if dirty is None:
        print('  tree state:    UNKNOWN — git could not report the working tree; '
              'this preflight cannot claim it judged a clean tree')
    elif dirty:
        print(f'  tree state:    DIRTY at {len(dirty)} path(s) — this preflight '
              f'judged the WORKING tree, not commit {(tree_commit or "?")[:12]}:')
        for path in dirty:
            print(f'                   · {path}')
    else:
        #: "clean" is scoped, because git's answer is scoped. The largest
        #: single input to the assembly — vault/00-index.jsonl — is gitignored
        #: and per-machine, so a tree git calls clean can still be assembled
        #: from a different index than the commit implies. Saying "clean at
        #: <sha>" unqualified invited exactly the reading the bytes do not
        #: support.
        print(f'  tree state:    clean at {(tree_commit or "?")[:12]} '
              f'(git-tracked paths only)')
    #: The index is measured by its own bytes rather than inferred from the
    #: commit, through sha256_file — the module's existing canonical digest
    #: reader — over the same INDEX_PATH the assembler is handed. Not a second
    #: path list and not a second definition of identity.
    index_sha = sha256_file(INDEX_PATH) if os.path.isfile(INDEX_PATH) else None
    print(f'  vault index:   '
          + (f'{index_sha[:12]} ({INDEX_PATH})' if index_sha
             else f'ABSENT at {INDEX_PATH} — gitignored and per-machine; the '
                  f'assembly reads it, so its identity is not in the commit'))
    print()

    # ── 1. assemble, through the ONE assembler ──────────────────────────────
    box_dir = scratch / 'box'
    print('Preflight 1/4 — assembling a candidate in scratch '
          '(tropo-build-candidate-box.assemble_for_preflight):')
    assembled, assembly_note = _preflight_assemble(box_dir)
    print(('  ✓ ' if assembled else '  ✗ ') + assembly_note)
    #: S9-7: say what this box is NOT. It differs from the release box by the
    #: assembler's own declared RELEASE_ONLY_STEPS, and these four change box
    #: CONTENT — so a driver reading a PASS knows which release-only steps were
    #: not represented rather than inferring equality from silence. Read off the
    #: assembler module's constant, the single home of that fact.
    _box_delta = getattr(
        sys.modules.get('_tropo_candidate_box_assembler'),
        'CONTENT_AFFECTING_RELEASE_ONLY_STEPS', ())
    if _box_delta:
        print('    note: this is the candidate-lane box, not the release box — '
              + ', '.join(_box_delta) + ' are release-only and change box '
              'content, so it is staler than what a real build produces.')
    print()

    # ── 2. lock-static, collect-all ─────────────────────────────────────────
    try:
        #: force=False, not a threaded parameter. This mode writes nothing to
        #: the release output directory, so the overwrite guard's verdict here
        #: is a real reading of the world and never a waived one.
        context = gate_inputs.build_context(
            Path(studio_root), plan_uid, version_string=str(target_version),
            activation_uid=activation_uid, force=False)
    except gate_inputs.GateInputError as exc:
        print(f'  ✗ PREFLIGHT OPERATIONAL — lock-static inputs could not be read: '
              f'{exc}', file=sys.stderr)
        return PREFLIGHT_EXIT_OPERATIONAL

    phase_outcomes = {}
    provenance = {}
    print('Preflight 2/4 — lock-static phase (every source guard, one report):')
    try:
        phase_outcomes['lock-static'] = registry.run_phase('lock-static', context)
    except preflight.ReleaseGateError as exc:
        # Registry MISUSE, not a verdict — the same classification the standalone
        # CLI makes at its own run_phase (EXIT_MISUSE). Letting it escape as a
        # traceback would hand the driver an unclassified nonzero exit, which is
        # the thing this whole registry exists to remove.
        print(f'  ✗ PREFLIGHT MISUSE — the gate registry refused to run: {exc}',
              file=sys.stderr)
        return PREFLIGHT_EXIT_OPERATIONAL
    provenance['lock-static'] = {
        gate.gate_id: gate.inputs_fingerprint(context)
        for gate in registry.gates_for_phase('lock-static')
    }
    for outcome in phase_outcomes['lock-static']:
        print(f'  [{outcome.verdict.upper()}] {outcome.gate_id} — {outcome.detail}')
    print()

    # ── 3. candidate, collect-all, against the scratch box ──────────────────
    candidate_context = {
        'source_tree': studio_root,
        'extracted_tree': str(box_dir) if assembled else None,
        'tree_commit': tree_commit,
        'version_string': str(target_version),
    }
    print('Preflight 3/4 — candidate phase (every box guard, one report):')
    try:
        phase_outcomes['candidate'] = registry.run_phase('candidate', candidate_context)
    except preflight.ReleaseGateError as exc:
        print(f'  ✗ PREFLIGHT MISUSE — the gate registry refused to run: {exc}',
              file=sys.stderr)
        return PREFLIGHT_EXIT_OPERATIONAL
    provenance['candidate'] = {
        gate.gate_id: gate.inputs_fingerprint(candidate_context)
        for gate in registry.gates_for_phase('candidate')
    }
    for outcome in phase_outcomes['candidate']:
        print(f'  [{outcome.verdict.upper()}] {outcome.gate_id} — {outcome.detail}')
    print()

    #: S9-6: every REGISTERED gate owes this report a row. A gate whose
    #: first_evaluable_phase this mode never runs was invisible to it — not
    #: reported, not counted, and so not blocking GREEN, which is
    #: indistinguishable from having passed. The registry answers the coverage
    #: question itself (`unreached_gates`); this mode does not re-derive it,
    #: which would be a second reader of what is scheduled where.
    for gate in registry.unreached_gates(list(phase_outcomes)):
        phase_outcomes.setdefault(gate.first_evaluable_phase, []).append(
            preflight.GateOutcome(
                gate_id=gate.gate_id,
                verdict=preflight.VERDICT_SKIPPED,
                detail=(f'registered at phase {gate.first_evaluable_phase}, '
                        f'which this scratch preflight does not run')))

    # ── 4. the verdict, STRICT on both phases ───────────────────────────────
    failures, untested, gate_rows = [], [], []
    for phase, outcomes in phase_outcomes.items():
        for outcome in outcomes:
            gate_rows.append({'phase': phase, 'gate_id': outcome.gate_id,
                              'verdict': outcome.verdict,
                              'detail': outcome.detail,
                              'cure': registry.get(outcome.gate_id).cure})
            if outcome.verdict == preflight.VERDICT_SKIPPED:
                untested.append((phase, outcome.gate_id, outcome.detail))
            elif outcome.verdict != preflight.VERDICT_PASS:
                failures.append((phase, outcome.gate_id, outcome.verdict,
                                 outcome.detail))
    if not assembled:
        untested.append(('candidate', 'scratch-box-assembly', assembly_note))

    #: S9-9: notes ACCUMULATE, and the verdict is computed once after every
    #: writer that could add one has run. Previously `green` was decided here,
    #: "GREEN" was printed, the summary file was written claiming green, and
    #: only THEN did the run-journal write happen — whose failure set
    #: `green = False` far too late to affect either the line the operator read
    #: or the file on disk.
    journal_notes = []
    if run_folder is None:
        journal_notes.append(
            'the run journal could not be reached: '
            + (f'activation {activation_uid} does not resolve to a release run '
               f'with a run_folder' if activation_uid
               else 'no --activation-uid was given, so there is no run to write to'))

    # ── evidence on the CURRENT run, BEFORE the verdict ─────────────────────
    if run_folder is not None:
        for phase, outcomes in phase_outcomes.items():
            try:
                path = preflight.write_evidence(run_folder, phase, outcomes,
                                                registry, tree_commit=tree_commit)
                print(f'  · evidence ({phase}): {path}')
            except OSError as exc:
                journal_notes.append(
                    f'{phase} evidence could not be written to {run_folder}: '
                    f'{type(exc).__name__}: {exc}')

    green, not_green_because = preflight_is_green(
        failures=failures, untested=untested, assembled=assembled,
        journal_note='; '.join(journal_notes))

    #: S9-5: MEASURED, not asserted. These four were the literals `False`,
    #: `False`, `False`, `False` under a comment calling them "data a reader can
    #: check rather than a promise" — which made every test that read them a
    #: tautology, true of any code whatsoever. They are now two observed deltas:
    #: what appeared under the release output directory, and what this run
    #: appended to its own journal. A no-seal claim that cannot be wrong is not
    #: a claim.
    releases_after = (
        sorted(q.relative_to(releases_dir).as_posix()
               for q in releases_dir.rglob('*'))
        if releases_dir.is_dir() else [])
    releases_added = [entry for entry in releases_after
                      if entry not in set(releases_before)]
    #: None, not [], when the journal is unobservable — there is no run, or it
    #: could not be read. An empty list would read as "this run appended
    #: nothing", which is a measurement; None says the measurement was not
    #: possible. Same convention as `tree_dirty` in this dict, and the reason
    #: the whole finding exists: a field that cannot be wrong is not evidence.
    journal_after = _preflight_journal_events(run_folder)
    if journal_before is None or journal_after is None:
        journal_added = None
    else:
        journal_added = list(journal_after)
        for event_name in journal_before:
            if event_name in journal_added:
                journal_added.remove(event_name)

    summary = {
        'schema_id': 'tropo.release.preflight/v1',
        'target_version': str(target_version),
        'activation_uid': activation_uid or None,
        'release_plan_uid': plan_uid,
        'run_uid': run_uid,
        'source_tree': studio_root,
        #: The measured origin, not an asserted category. Whether
        #: development-tree rules validly apply is witnessed by `assembled`
        #: below: the candidate-box assembler is argo-private and exists only
        #: in the development working tree, so a tree that assembled one has
        #: proved it — and preflight_is_green already requires it.
        'extraction_origin': str(studio_root),
        'tree_commit': tree_commit or None,
        'tree_dirty': (None if dirty is None else bool(dirty)),
        #: Measured separately from tree_commit on purpose: the index is
        #: gitignored, so the commit says nothing about it (S9-8).
        'vault_index_sha256': index_sha,
        'dirty_paths': (None if dirty is None else list(dirty)),
        'dev_home': str(dev_home),
        'dev_home_source': dev_home_source,
        'scratch_dir': str(scratch),
        'box_dir': str(box_dir),
        'scratch_outside_releases_dir': True,
        'releases_dir': str(releases_dir),
        'assembled': bool(assembled),
        'assembly_note': assembly_note,
        'phases': sorted(phase_outcomes),
        'input_provenance': provenance,
        'gates': gate_rows,
        'failures': [{'phase': p, 'gate_id': g, 'verdict': v, 'detail': d}
                     for p, g, v, d in failures],
        'untested': [{'phase': p, 'gate_id': g, 'detail': d}
                     for p, g, d in untested],
        'green': bool(green),
        'not_green_because': list(not_green_because),
        'journal_note': '; '.join(journal_notes) or None,
        # The no-seal claim, as data a reader can check rather than a promise.
        # Both are OBSERVED deltas over this invocation, not constants.
        'releases_dir_entries_added': releases_added,
        #: Measured up to the moment this row was COMPOSED, so the summary row
        #: itself is necessarily not in it — and that is the point. The no-seal
        #: claim is that the preflight appends nothing to the run but its own
        #: summary, so the honest measurement is "what else did it append", and
        #: the honest value on a clean run is the empty list. A seal, a
        #: candidate_built or a step advance would appear here.
        'run_journal_events_appended_before_summary': journal_added,
    }

    #: S9-12, RETIRED with the release runner (dev-spec f015578a82ba commit 2, argus-a189,
    #: 2026-09-20). This block asked the runner's `require_clean_lock_static` for ITS
    #: reading of the same rows and recorded it as `runner_would_accept_lock_static`, so an
    #: operator could see both accept-sets. The runner is deleted; there is one reading now,
    #: this mode's strict one, and the two summary keys went with the second reader rather
    #: than staying behind as a constant `None` that reads like an answer.

    #: The event goes out BEFORE the summary file and before the printed
    #: verdict, and it carries the COMPLETE summary. Nothing after this point
    #: can change the verdict, so a row that exists always agrees with the file
    #: and the line the operator read; if this write fails there is no row at
    #: all, and the note below makes the file, the print and the exit code all
    #: say so together.
    if run_folder is not None:
        try:
            runtime = _load_pipeline_runtime()
            event = runtime.make_event(
                PREFLIGHT_SUMMARY_EVENT, BUILD_TOOL_UID,
                actor_label=BUILD_TOOL_SOURCE, data=summary,
                trace_id=run_uid or activation_uid or str(target_version))
            runtime.append_event(run_folder, event)
            print(f'  · {PREFLIGHT_SUMMARY_EVENT} recorded on run {run_uid}')
        except Exception as exc:  # noqa: BLE001
            journal_notes.append(
                f'{PREFLIGHT_SUMMARY_EVENT} could not be recorded on '
                f'{run_folder}: {type(exc).__name__}: {exc}')
            green, not_green_because = preflight_is_green(
                failures=failures, untested=untested, assembled=assembled,
                journal_note='; '.join(journal_notes))
            summary['green'] = bool(green)
            summary['not_green_because'] = list(not_green_because)
            summary['journal_note'] = '; '.join(journal_notes) or None

    summary_path = scratch / 'preflight-summary.json'
    try:
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n',
                                encoding='utf-8')
    except OSError as exc:
        print(f'  ⚠ could not write {summary_path}: {exc}', file=sys.stderr)

    print('Preflight 4/4 — result:')
    if failures:
        print(f'  ✗ {len(failures)} FAILURE(S) — every one, in one run:')
        for phase, gate_id, verdict, detail in failures:
            print(f'      - [{verdict}] {gate_id} ({phase}): {detail}')
            print(f'        cure: {registry.get(gate_id).cure}')
    if untested:
        print(f'  ✗ {len(untested)} UNTESTED ROW(S) — named, not skipped-green '
              f'(§4: missing inputs are not a pass):')
        for phase, gate_id, detail in untested:
            print(f'      - [untested] {gate_id} ({phase}): {detail}')
    for note in journal_notes:
        print(f'  ✗ {note}')
    if green:
        print(f'  ✓ GREEN — {len(gate_rows)} gate(s) passed, nothing skipped, '
              f'nothing sealed.')
    else:
        print('  · NOT GREEN because: ' + '; '.join(not_green_because))
    print(f'  · full requirements table: python3 vault/tools/'
          f'tropo-release-preflight.py --requirements')
    print()
    print(f'  · summary: {summary_path}')

    if green:
        return PREFLIGHT_EXIT_OK
    if failures:
        return PREFLIGHT_EXIT_NOT_GREEN
    return PREFLIGHT_EXIT_OPERATIONAL


# ─── Main ────────────────────────────────────────────────────────────────────

#: AC9 pilot 2/3 (3f38521a): build pre-flight refusals record telemetry at
#: the gate boundary, swallowed by contract — never affects the refusal.
def _record_build_failure(reason_code, category, retryability):
    """The build could not COMPLETE. Never a verdict on the release.

    AC3 (5b608d28, v1.92 Stream 1). `_record_build_refusal` writes
    `record_refused` — "execution never began", a determinate verdict that the
    studio declined to build. An unreadable `.tropo/version.md` is not that: the
    build began, ran its preflight, and hit input it could not parse. Recording
    it as a refusal writes a decision nobody made into build provenance, and
    stamps it `non-retryable` beside a message that says "fix version.md, then
    re-run" — which is the definition of retryable.

    The distinction is not invented here. `tool_telemetry` has carried
    `record_failed` ("execution began and did not complete") beside
    `record_refused` all along and this tool never called it, exactly as
    `tropo-release-preflight.py` already separates exit 2 (a verdict) from exit
    3 (the retryable operational class, "deliberately not 2").
    """
    _record_build_outcome(tool_telemetry_outcome="failed",
                          reason_code=reason_code, category=category,
                          retryability=retryability)


def _record_build_refusal(reason_code, category, retryability):
    """The studio DECLINED to build. A determinate verdict on the release."""
    _record_build_outcome(tool_telemetry_outcome="refused",
                          reason_code=reason_code, category=category,
                          retryability=retryability)


def _record_build_outcome(tool_telemetry_outcome, reason_code, category,
                          retryability):
    try:
        import importlib.util as ilu
        from datetime import datetime, timezone
        tools_dir = tropo_roots.VAULT_DIR / "tools"  # module-level seam object
        spec = ilu.spec_from_file_location(
            "tool_telemetry", tools_dir / "lib" / "tool_telemetry.py")
        telemetry = ilu.module_from_spec(spec)
        spec.loader.exec_module(telemetry)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        recorder = (
            telemetry.record_failed
            if tool_telemetry_outcome == "failed"
            else telemetry.record_refused
        )
        recorder(
            tool_uid="a1b8c2d4",
            invocation_uid="build:%s" % stamp,
            operation_uid="build:%s" % stamp[:8],
            attempt=1,
            reason_category=category,
            reason_code=reason_code,
            retryability=retryability,
            segment_inputs=["argo-private"],
            harm_class="reversible-write",
        )
        drain_spec = ilu.spec_from_file_location(
            "tropo_drain_tool_telemetry",
            tools_dir / "tropo-drain-tool-telemetry.py")
        drainer_mod = ilu.module_from_spec(drain_spec)
        drain_spec.loader.exec_module(drainer_mod)
        drainer = drainer_mod.TelemetryDrainer(tropo_roots.STUDIO_ROOT)
        drainer.ingest(telemetry.drain())
        drainer.seal_all()
    except Exception as exc:  # telemetry must never move a verdict
        print('WARN: build telemetry handoff failed (non-blocking): %s' % exc,
              file=sys.stderr)


def _explicit_candidate_source(source_root, reuse_dir, target_version, *, preflight=False,
                               dry_run=False, bump=None):
    """Validate the explicit reuse-only source before build mutation (f0152093984e)."""
    if source_root is None:
        return None
    if (not source_root or not reuse_dir or not target_version or preflight or dry_run or bump
            or not re.fullmatch(r"\d+\.\d+\.\d+", str(target_version))):
        raise release_package.PackageRefusal(
            '--candidate-source-root requires --reuse-candidate-box and --target X.Y.Z; '
            '--preflight, --dry-run and --bump are not supported')
    try:
        root = Path(source_root).resolve(strict=True)
    except OSError as exc:
        raise release_package.PackageRefusal(f'explicit candidate source unavailable: {exc}') from exc
    top = subprocess.run(['git', '-C', str(root), 'rev-parse', '--show-toplevel'],
                         capture_output=True, text=True, timeout=60)
    if (top.returncode or Path(top.stdout.strip()).resolve() != root
            or not (root / '.tropo').is_dir() or not (root / 'vault').is_dir()):
        raise release_package.PackageRefusal('explicit candidate source must be a Studio Git checkout root')
    ok, reason, _archive = candidate_archive_reusable(reuse_dir, root, target_version)
    if not ok:
        raise release_package.PackageRefusal(
            f'explicit candidate source/archive is not eligible: {reason}; no assembly fallback')
    return root


def stamp_briefing_only(version):
    """Stamp the briefing for `version` and exit — no build, no release.

    The command every stamp-or-refuse message names (dev-spec f015be3da939
    item 4). A refusal that names no way forward is half a refusal, and the
    only stamper used to be reachable solely by running a whole release. It
    runs step_3h, which refuses on an unauthored description exactly as it does
    mid-build, then reports what the file now says.
    """
    label = f"v{str(version).lstrip('v')}"
    step_3h_stamp_briefing_notes(label.lstrip('v'))
    print(f'  ✓ {BRIEFING_NOTES_REL} now names '
          f'{briefing_version(briefing_notes.briefing_text(tropo_roots.STUDIO_ROOT))}')
    return 0


STAMP_VERSION_COMMAND = 'python3 vault/tools/tropo-build-release.py --stamp-version {version}'


def stamp_version_only(version, studio_root=None):
    """Stamp `.tropo/version.md` for `version` in the WORKING TREE and exit — no build.

    MOVED HERE under dev-spec f015578a82ba AC3 (argus-a189, 2026-09-20), beside
    `stamp_briefing_only` and for the same reason. The only code that ever wrote
    `.tropo/version.md` was `step_8_write_version`, reachable solely through the
    old `--bump` main this spec deletes — and it wrote into the BUILD directory.
    The new release program builds from a named commit and, by argus-a182's
    ruling, "writes a version nowhere": the commit must already carry its stamp.
    So v1.98 and v1.99 were stamped by hand, and the refusal that demands the
    stamp (`tropo-release-folder.check_version_is_stamped`) named no command.
    Deleting the old main would have removed the last code that knew the
    file's one-line contract. This is that contract, reachable on its own.

    What it writes: ONE file, `v<X.Y.Z>` and a newline. Nothing else. The other
    version sites (VERSION_STAMP_SITES) are stamped into the BOX by the assembly
    and are deliberately stale in the source tree; CHANGELOG.md is prose a human
    authors, so this reports whether its `## [X.Y.Z]` section exists and never
    writes it. It refuses a string that is not X.Y.Z, because a malformed stamp
    is refused three steps later with a worse message.
    """
    bare = str(version).strip().lstrip('v')
    if not re.fullmatch(r'\d+\.\d+\.\d+', bare):
        print(f'REFUSED: {version!r} is not a version of the form X.Y.Z; nothing was written.',
              file=sys.stderr)
        return 2
    root = Path(studio_root or tropo_roots.STUDIO_ROOT)
    target = root / '.tropo' / 'version.md'
    before = target.read_text(encoding='utf-8').strip() if target.is_file() else '(absent)'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f'v{bare}\n', encoding='utf-8')
    print(f'  ✓ .tropo/version.md: {before} -> v{bare}')
    changelog = root / 'CHANGELOG.md'
    named = changelog.is_file() and f'## [{bare}]' in changelog.read_text(
        encoding='utf-8', errors='replace')
    print(f"  {'✓' if named else '⚠'} CHANGELOG.md "
          f"{'carries' if named else 'has NO'} '## [{bare}]' section"
          f"{'' if named else ' — write it before naming the release commit; this gesture never writes prose'}")
    return 0


def stamp_only_dispatch(argv):
    """The exit code of a stamp-only gesture when `argv` asks for one, else None.

    THE TWO STAMP GESTURES ARE REACHED FROM HERE, NOT FROM `main()`, ON PURPOSE
    (metis-g142's condition on dev-spec f015578a82ba, 2026-09-20). That spec
    deletes the old `main()` as part of this file's Tier A share; the inventory
    carved out one branch of it, `--stamp-briefing`, and noted "when main goes,
    this needs a small CLI of its own". `--stamp-version` was added later, INSIDE
    main and OUTSIDE the carve-out — so deleting main as planned would have left
    `stamp_version_only` defined and uncallable, while two refusals in
    tropo-release-folder.py and `lib/briefing_notes.STAMP_COMMAND` tell a refused
    operator to run exactly these commands. A declared thing with no wiring, in
    the release about that. This IS the small CLI: it survives main, and the
    test for it deletes main from a scratch copy and requires both to still work.

    Each gesture writes one file in the working tree and needs no activation
    key, which is why it is decided before anything else looks at argv.
    """
    for index, arg in enumerate(argv):
        if index + 1 >= len(argv):
            break
        if arg == '--stamp-briefing':
            return stamp_briefing_only(argv[index + 1])
        if arg == '--stamp-version':
            return stamp_version_only(argv[index + 1])
    return None


def main():
    # Parse args
    bump_type = None
    target_version = None
    activation_uid = None
    walk_answer = None
    reuse_candidate_box = None
    candidate_source_root = None
    # F1 §4: the scratch preflight. A flag on the same manual loop rather than a
    # second entry point, because "run the guards this build will run" is only
    # true if it is THIS file that runs them.
    preflight_only = '--preflight' in sys.argv
    for i, arg in enumerate(sys.argv):
        if arg == '--bump' and i + 1 < len(sys.argv):
            bump_type = sys.argv[i + 1]
        elif arg == '--target' and i + 1 < len(sys.argv):
            target_version = sys.argv[i + 1]
        elif arg == '--activation-uid' and i + 1 < len(sys.argv):
            activation_uid = sys.argv[i + 1]
        elif arg == '--walk-answer' and i + 1 < len(sys.argv):
            walk_answer = sys.argv[i + 1]
        elif arg == '--candidate-source-root':
            candidate_source_root = (sys.argv[i + 1] if i + 1 < len(sys.argv)
                                     and not sys.argv[i + 1].startswith('--') else '')
        elif arg == '--reuse-candidate-box' and i + 1 < len(sys.argv):
            # F1 step 14a: a candidate-lane directory (CANDIDATE-BOX-MANIFEST.json,
            # box/, candidate-box.zip) whose sealed archive this build may reuse
            # unchanged when every source/input/provenance check proves it is the
            # exact eligible artifact. Never inferred; the walker passes it from
            # --candidate-box.
            reuse_candidate_box = sys.argv[i + 1]

    try:
        candidate_source_root = _explicit_candidate_source(
            candidate_source_root, reuse_candidate_box, target_version,
            preflight=preflight_only, dry_run=DRY_RUN, bump=bump_type)
    except release_package.PackageRefusal as exc:
        print(f'REFUSED before build: {exc}', file=sys.stderr)
        sys.exit(2)  # No refusal journal/write before source eligibility.

    # ── THE PREFLIGHT BRANCH — before every step, and it returns ────────────
    # Placed at the TOP of main() on purpose: everything below this point can
    # write. stage6_package_authority resolves authority, Step 0 rebuilds the
    # vault, Step 2 creates directories under RELEASES_DIR. A preflight that
    # ran any of them would not be a preflight, and "it stops before the zip"
    # is not the same promise.
    if preflight_only:
        if not target_version:
            print('Usage: python3 vault/tools/tropo-build-release.py --preflight '
                  '--target <X.Y.Z> [--activation-uid <uid>]')
            print('')
            print('  Assembles a candidate in a scratch directory OUTSIDE the release')
            print('  output location, runs every lock-static and candidate guard whose')
            print('  inputs can be provided through the one gate registry, reports every')
            print('  failure and every untested row, and seals nothing. --bump is not')
            print('  accepted here: a preflight names the version it is checking, it does')
            print('  not compute the next one.')
            print('')
            print('  The requirements this checks, as one readable table:')
            print('    python3 vault/tools/tropo-release-preflight.py --requirements')
            # refusal: misuse — --preflight needs the explicit target version it is checking
            sys.exit(1)
        if not re.match(r'^\d+\.\d+\.\d+$', target_version):
            print(f'Invalid --target version: {target_version}. Must match X.Y.Z (semver).')
            # refusal: misuse — target version is not X.Y.Z semver
            sys.exit(1)
        if bump_type:
            print('ERROR: --preflight takes --target, never --bump. A preflight '
                  'checks a named version; computing one from the tree would make '
                  'the preflight and the build disagree about what was checked.')
            # refusal: misuse — --preflight and --bump are mutually exclusive
            sys.exit(1)
        if FORCE:
            print('ERROR: --preflight does not take --force. --force is the '
                  "build's deliberate-overwrite flag for the release output "
                  'directory, and this mode writes nothing there — so it could '
                  'only waive the overwrite guard\'s verdict and record a false '
                  '"no conflicting build/testing dir" row into the run evidence. '
                  'Move or archive the directory the guard names, then re-run '
                  'the preflight.')
            # refusal: misuse — --preflight and --force are mutually exclusive
            sys.exit(1)
        # refusal: warn — unpriced: this is not a refusal of the release at all. It carries the preflight's OWN exit code (0 green / 2 a gate failure / 3 an untested row or an unreachable run journal), and nothing was built, sealed, uploaded or advanced either way — the whole point of the mode is that reading it costs nothing.
        sys.exit(run_scratch_preflight(target_version, activation_uid))

    if not bump_type and not target_version:
        print('Usage: python3 build-release.py (--bump <patch|feature|release> | --target <X.Y.Z>) '
              '[--dry-run] [--force] [--offline]')
        print('')
        print('  --bump <type>      Compute target version from current .tropo/version.md + bump type.')
        print('  --target <X.Y.Z>   Build a specific version explicitly. Use when ship + on-disk-build')
        print('                     split across sessions and .tropo/version.md is already at the target')
        print('                     (vela-v46 2026-05-16 addition per Mike-V46 captain-mode authorization;')
        print('                     fixes the v1.34.0 packaging gap where Argus updates version.md at')
        print('  --candidate-source-root <path>  Clean source of --reuse-candidate-box; requires --target, no assembly modes.')
        print('                     substrate ship but --bump expects source to LAG one cycle behind build).')
        print('  --offline          Skip the Step 0.5 publish-state pre-flight if the remote is')
        print('                     unreachable (Release Coupling, fbe50871) — proceeds with')
        print('                     publish_state recorded UNKNOWN in build provenance, never silently')
        print('                     assumed in-sync. Build ends fully private regardless; publish via')
        print('                     tropo-publish-release.py when ready to go live.')
        print('  --walk-answer y|n  Explicit cold-walk answer for headless builds; '
              f'env fallback: {WALK_ANSWER_ENV}. Non-interactive `no` refuses.')
        # refusal: misuse — neither --bump nor --target was given; usage
        sys.exit(1)

    if bump_type and bump_type not in ('patch', 'feature', 'release'):
        print(f'Invalid bump type: {bump_type}. Must be patch, feature, or release.')
        # refusal: misuse — bump type is not patch, feature or release
        sys.exit(1)

    if target_version and not re.match(r'^\d+\.\d+\.\d+$', target_version):
        print(f'Invalid --target version: {target_version}. Must match X.Y.Z (semver).')
        # refusal: misuse — target version is not X.Y.Z semver
        sys.exit(1)

    if bump_type and target_version:
        print(f'ERROR: --bump and --target are mutually exclusive. Pick one.')
        # refusal: misuse — --bump and --target are mutually exclusive
        sys.exit(1)

    print(f'=== Tropo-OS Build {"[DRY RUN]" if DRY_RUN else ""} ===\n')

    # ── S3 AC3 (176a8995): CHANGELOG [version] is a BUILD-time gate ──────────
    # First refusal of the build, dry-run included, BEFORE the activation key,
    # the publish-state pre-flight and Step 0's 4-25 minute vault rebuild. It
    # is a static file check, and S3's principle is that everything that can
    # refuse refuses before the cost. Until v1.91 the only [version] check on
    # the release path was tropo-publish-release.py's stage-time equality
    # assert — AFTER the freeze — so promoting [Unreleased] late forced a
    # rebuild that voided every instrument receipt (v1.90 lost a full cycle and
    # its box shipped a CHANGELOG with no 1.90.0 section; Argus F-06). The
    # check itself is lib/release_authorization.check_changelog — the G83 gate
    # stage still runs — consumed here too rather than redefined.
    _changelog_target = target_version or bump_version(
        read_current_version(VERSION_PATH), bump_type)
    _changelog_path = Path(candidate_source_root or tropo_roots.STUDIO_ROOT) / 'CHANGELOG.md'
    try:
        check_changelog(_changelog_target, _changelog_path)
        print(f'  ✓ CHANGELOG.md carries [{_changelog_target}] (+ [Unreleased] above it) — '
              f'{_changelog_path}\n')
    except ReleaseAuthorizationError as exc:
        print(f'REFUSED at build: CHANGELOG gate for v{_changelog_target} — {exc}',
              file=sys.stderr)
        print(f'    File: {_changelog_path}', file=sys.stderr)
        print(f'    Promote [Unreleased] -> [{_changelog_target}] NOW, before the build: '
              f'the build freezes the package and every instrument receipt binds to its '
              f'bytes, so a later promotion forces a rebuild that voids them all '
              f'(S3 AC3, 176a8995). Nothing was built; no step ran.', file=sys.stderr)
        if not DRY_RUN:
            _record_build_refusal('gate-refused', 'policy-gate', 'retryable')
        # refusal: warn — unpriced: the code's own rationale is cost rather than harm, and tropo-publish-release.py re-checks changelog equality at stage time
        sys.exit(1)

    # ── Pipeline Activation Key gate (dev-spec 2ffdd9d6) ──────────────────────
    # A real build refuses without a runtime-minted key proving this release went
    # through the pipeline (activation + doc/test cascade + gates). Fail-closed.
    # No break-glass: --force does NOT bypass this (it only overwrites a stale dir).
    # --dry-run is exempt (it produces no artifact).
    # ── AC6-final: package-entry authority + the release-leg wait ────────────
    # Before anything is built, not after. A refusal here costs nothing; the
    # same refusal after the zip is a refusal that already produced an
    # artefact somebody has to reason about (254a360b).
    _stage6_identity = None
    _stage6_legs = None
    if not DRY_RUN:
        try:
            _stage6_identity, _stage6_states, _stage6_legs = stage6_package_authority(activation_uid)
            _settled = (", ".join(s.leg + ":" + s.basis for s in _stage6_states)
                        or f'no legs: {_stage6_legs["basis"]}')
            print(f'  ✓ release run {_stage6_identity.run_uid} resolved; legs settled '
                  f'({_settled})\n')
        except release_package.PackageRefusal as exc:
            print(f'REFUSED: {exc}')
            print(f'  No package was produced. Re-run after correcting: '
                  f'python3 vault/tools/tropo-build-release.py '
                  f'--activation-uid {activation_uid or "<uid>"} '
                  f'{"--bump " + bump_type if bump_type else "--target " + str(target_version)}')
            _record_build_refusal('gate-refused', 'policy-gate', 'retryable')
            # refusal: priced/false-success — a package is produced for a run whose release legs are still open, so the box asserts a completed run and receipts bind to bytes containing work nobody closed or attested
            sys.exit(1)
        except Exception as exc:  # noqa: BLE001 -- the wait fails loudly, never warns
            # AC3, 2026-08-25. This handler CANNOT be the unsettled-legs case:
            # the arm directly above already catches PackageRefusal, which is
            # the type that carries that verdict. What reaches here is
            # everything else — an ImportError out of _load_pipeline_runtime's
            # exec_module, an AttributeError, a path error. It printed "release
            # legs are not settled for this package" for all of them and
            # recorded a `gate-refused` policy verdict, so a loader crash was
            # written into build provenance as a governance decision about the
            # release. Now it says what actually happened and records `failed`.
            print(f'BUILD FAILED: the release-leg check could not complete: {exc}')
            print(f'  No package was produced. This is a tool failure, not a '
                  f'verdict on the release — the legs were never evaluated. '
                  f'Re-run after correcting: python3 vault/tools/tropo-build-release.py '
                  f'--activation-uid {activation_uid or "<uid>"} '
                  f'{"--bump " + bump_type if bump_type else "--target " + str(target_version)}')
            _record_build_failure('leg-check-unavailable', 'environment', 'retryable')
            # refusal: misuse — the release-leg check could not complete; PackageRefusal is caught above, so this arm is never the verdict
            sys.exit(1)

    # Step 0.4 — THE LOCK-STATIC PHASE, the build's own pass (v1.95 Spine B,
    # f015997f8d8e AC1). The activation-key check and the overwrite guard were
    # direct calls here and in step_2_create_output; both are registered gates
    # now (build-activation-key, build-overwrite-guard), beside the covenant
    # floor, the absolute-path scan, the python floor and the governance
    # preconditions. The driver runs this phase clean before the runner will
    # invoke this tool (AC3); the build runs it AGAIN here, before any write,
    # so a standalone invocation is guarded by the same registry and never by
    # a second list. Refuses on any refusal or operational error; skipped is
    # honest at lock-static (the box does not exist yet). DRY_RUN skips it, as
    # it skipped the two direct calls it replaces.
    if not DRY_RUN:
        step_0_4_lock_static_gates(activation_uid, _changelog_target,
            **({'source_root': candidate_source_root} if candidate_source_root is not None else {}))

    # ── Step 0.5 — Publish-state pre-flight (Release Coupling, fbe50871) ─────
    _publish_state_provenance = {"publish_state": "UNKNOWN"}
    if not DRY_RUN:
        _publish_state_provenance = step_0_5_publish_state_preflight()
        print()

    # =====================================================================
    # Pre-flight: Vault rebuild — ALWAYS-RUN (hoisted from Step 0c at v1.41.0
    # Stream C; first authored captain-mode by Vela V47 2026-05-18 during
    # v1.40.0 build-incident response; formalized under v1.41.0 cycle ceremony
    # by Argus A71 2026-05-18 per brief 800c3352 Stream C)
    # =====================================================================
    # Per Mike-V47 directive 2026-05-18 after v1.40.0 build excluded the
    # canonical doctrine entry 0aefe71d because the index hadn't been rebuilt
    # after Argus authored it. Vault index currency is substrate-quality, not
    # enforcement — it MUST run unconditionally before the enforcement gate
    # so the build manifest sees the current vault state. The previous v1.30.0
    # design gated Step 0c inside TROPO_SKIP_ENFORCEMENT_GATE=1, which created
    # the silent-stale-index defect. Halt-mode failure locked per Mike-A71
    # 2026-05-18 R1 Locked Decision LD-3 (brief 800c3352).
    print('Step 0 — Vault rebuild (always-run; substrate currency pre-flight):')
    rebuild_path = os.path.join(tropo_roots.VAULT_DIR, 'tools', 'tropo-rebuild-vault.py')  # rebuild-vault (v1.56 migrated)
    validation_attempt_id = uuid.uuid4().hex
    try:
        rebuild_result = subprocess.run(
            [
                sys.executable,
                rebuild_path,
                '--vault-path',
                tropo_roots.STUDIO_ROOT,
                '--apply',
                '--skip-validator',
                '--validator-run-id',
                validation_attempt_id,
            ],
            capture_output=True, text=True, cwd=tropo_roots.STUDIO_ROOT,
            timeout=STEP0_VAULT_REBUILD_TIMEOUT_S
        )
    except subprocess.TimeoutExpired:
        # 300s was set when the vault was a fraction of its current size; the full rebuild
        # MEASURED 24m22s on 2026-08-08 (4,900+ files, belt + three catalogs). 2400s gives
        # headroom without letting a genuine hang run unbounded. (metis-g105, v1.86 stage)
        print(f'  ✗ Substrate rebuild timed out after {STEP0_VAULT_REBUILD_TIMEOUT_S}s. Investigate vault size or rebuild regression.')
        # refusal: misuse — the substrate rebuild timed out; operational and retryable
        sys.exit(2)
    except FileNotFoundError:
        print(f'  ✗ rebuild-vault.py not found at {rebuild_path}. v1.30.0 substrate missing.')
        # refusal: misuse — rebuild-vault.py is not present to run
        sys.exit(2)

    if rebuild_result.returncode != 0:
        tail = '\n'.join(rebuild_result.stdout.splitlines()[-30:])
        print(tail)
        # S1 AC3-family (0a0e94d1, metis-g111 2026-08-23): the reason for a
        # non-zero rebuild arrives on STDERR (argparse refusals, tracebacks,
        # sqlite lock errors). Printing only stdout produced a refusal that
        # named nothing on the first v1.91 dry-run; print the stderr tail too.
        err_tail = '\n'.join(rebuild_result.stderr.splitlines()[-30:])
        if err_tail.strip():
            print('  --- rebuild-vault.py stderr (last 30 lines) ---')
            print('  ' + err_tail.replace('\n', '\n  '))
        print(f'  (rebuild-vault.py exit code {rebuild_result.returncode})')
        print('\n  ✗ Build REFUSED — rebuild-vault.py returned non-zero.')
        print('    Vault rebuild is always-run; this failure is NOT bypassable via')
        print('    TROPO_SKIP_ENFORCEMENT_GATE=1 (substrate quality is separate from')
        print('    capability-membership enforcement).')
        print('    The authoritative validator runs only after rebuild succeeds.')
        # refusal: misuse — a prerequisite subprocess failed; the tool could not complete, and the harm it guards is index staleness
        sys.exit(1)

    summary = '\n'.join(rebuild_result.stdout.splitlines()[-10:])
    print('  ' + summary.replace('\n', '\n  '))
    print('  ✓ Vault rebuild PASS\n')
    # STEP 0a IS OFF THE RELEASE SWITCH (Mike-approved 2026-08-25, Metis G112
    # release-owner ruling, Option B scoped).
    #
    # This is a debt ratchet over the SOURCE STUDIO. Measured before moving it:
    # zero of its eighteen validator classes examine a byte that reaches a
    # customer — the shipped package carries no vault/files, no index, no event
    # log and no agent memory. Nine of the eighteen are pinned at a print cap and
    # cannot register growth at all. Of 148 findings live at the time, ONE sat in
    # a class that warrants stopping a ship. Its own refusal comment already
    # admitted the mismatch ("the subject is a debt ratchet over the source
    # studio rather than the shipped box"), and the suite's own docstring says
    # "the word 'release' in that name is wrong ... has never looked at a release
    # extract".
    #
    # It sat here because the build is the only thing anyone reliably runs, so it
    # became the studio's health check and the release paid for it on every
    # attempt — up to an 1,800s ceiling, and the reason an agent's memory file
    # 663 bytes over a bound could stop a release whose total debt had gone DOWN.
    # That is a scheduling failure wearing a governance costume.
    #
    # NOT DELETED, RELOCATED. The check keeps running, keeps its ratchet, and has
    # an existing home that needs no new machinery: `npm test`. Opt in here with
    # TROPO_BUILD_STUDIO_HEALTH=1 when you want the old behaviour.
    _studio_health_on = os.environ.get('TROPO_BUILD_STUDIO_HEALTH') == '1'
    if _studio_health_on:
        validation_receipt = _run_post_rebuild_validation(
            validation_attempt_id
        )
        if not validation_receipt['clear']:
            # refusal: warn — unpriced: the subject is a debt ratchet over the source studio rather than the shipped box, and the receipt is already written and sealed before this fires
            sys.exit(1)
    else:
        # `clear: null` and never `true` — a receipt that reports a clean result
        # for a check nobody ran is the false-success class, and this file is
        # read later as evidence.
        validation_receipt = {
            'clear': None,
            'ran': False,
            'reason': 'studio-health check is off the release switch; it '
                      'examines no byte that ships. Run `npm test`, or set '
                      'TROPO_BUILD_STUDIO_HEALTH=1 to gate the build on it.',
            'attempt': validation_attempt_id,
        }
        print('Step 0a — studio debt ratchet: NOT RUN (source-studio health, not '
              'package correctness).')
        print('         It examines no byte that ships. Run it with `npm test`, '
              'or set TROPO_BUILD_STUDIO_HEALTH=1 to gate the build on it again.')

    # Step 1 (was Step 0 pre-v1.41.0 Stream C — v1.10 Pure Enforcement gate — Argus A50 + Mike pair-design 2026-05-07):
    # Run validate-capability-membership.py in STRICT mode before building.
    # Build refuses if any ERROR (Rule 11 + Rule 12 + structural-consistency +
    # Checks 19-23). Pre-v1.40 cycles grandfathered (v1.50.0 threshold extension
    # per Mike-A79 substrate-honesty walk 2026-05-22; rationale in validator
    # source). Cycle's own substrate gets exercised at this gate — v1.40 + later
    # cycles' release entries + release plans pass through hardened validator
    # before B6 atomic-triangle ship.
    #
    # TROPO_SKIP_ENFORCEMENT_GATE=1 — RETIRED FOR ROUTINE USE POST-v1.50.0.
    # Mike-V50 Path B directive 2026-05-22: v1.49 ships clean (no bypass) or v1.49
    # doesn't ship. Pattern-break locked at substrate level by Argus A79 v1.50.0
    # registry primitive establishment (registry.capsule + Registries hub + 5
    # wrapper entries + subsystem-registry.jsonl populated + rebuild-vault.py
    # auto-derives going-forward via derive-subsystem-registry.py).
    #
    # Bypass remains as TRUE EMERGENCY mechanism only — disaster recovery if
    # registry corrupts, vault index broken, validator regression discovered
    # mid-ship. Routine ship invoking the bypass is a substrate-discipline
    # violation; should be surfaced to Mike as substrate-coherence finding.
    # See v1.50.0 priority elevation brief [08e4a7c2] for full pattern history.
    # STEP 1 IS ALSO OFF THE RELEASE SWITCH, for the same measured reason and by
    # the same authorization. It invokes the membership validator with NO scope
    # flag, so it walks all 3,484 governed entries — 2,993 of which never ship.
    # Contrast Step 1b immediately below, which passes `--extraction-scope ship`
    # and therefore DOES examine the shipping set: 1b stays on the switch, and
    # that distinction is the whole basis for moving this one and not that one.
    #
    # Same reunion as Step 0a: not deleted, relocated to `npm test`, opt back in
    # with TROPO_BUILD_STUDIO_HEALTH=1.
    #
    # Note what this also retires: the TROPO_SKIP_ENFORCEMENT_GATE bypass was one
    # of the sixteen unearned refusals, and its own refusal message printed its
    # own override — a gate that documents its bypass is human-overridable by
    # definition. It still works; it is simply no longer the only way past a
    # check that was never about the package.
    _enforcement_bypassed = os.environ.get('TROPO_SKIP_ENFORCEMENT_GATE') == '1'
    if not _studio_health_on:
        print('Step 1 — capability-membership STRICT: NOT RUN (source-studio '
              'health; scans 3,484 entries, 2,993 of which never ship).')
        print('         Run it with `npm test`, or set '
              'TROPO_BUILD_STUDIO_HEALTH=1 to gate the build on it again.')
    elif not _enforcement_bypassed:
        print('Step 1 — v1.10 Pure Enforcement gate (validate-capability-membership.py STRICT mode):')
        # v1.56 Lane S captain-mode fix-on-see (Vela V54 2026-05-27):
        # validate-capability-membership.py migrated to vault/tools/tropo-validate-capability-membership.py;
        # legacy .tropo/scripts/ path no longer exists. Use canonical vault/tools/ path.
        validator_path = os.path.join(tropo_roots.VAULT_DIR, 'tools',
                                      'tropo-validate-capability-membership.py')
        try:
            result = subprocess.run(
                ['python3', validator_path],
                capture_output=True, text=True, cwd=tropo_roots.STUDIO_ROOT, timeout=600
            )
        except subprocess.TimeoutExpired:
            print('  ✗ Validator timed out after 600s. Investigate vault size or validator regression.')
            # refusal: misuse — the capability-membership validator timed out; operational and retryable
            sys.exit(2)
        except FileNotFoundError:
            print(f'  ✗ Validator not found at {validator_path}. v1.10 substrate missing.')
            # refusal: misuse — the capability-membership validator is not present to run
            sys.exit(2)

        if result.returncode != 0:
            # Print summary + last lines (full output likely large)
            tail = '\n'.join(result.stdout.splitlines()[-25:])
            print(tail)
            print('\n  ✗ Build REFUSED — validator returned ERROR(s) in STRICT mode.')
            print('    Fix the violations above (Rule 11 / Rule 12 / structural-consistency /')
            print('    Checks 19-23 / capability hub-membership) and re-run build.')
            print('    Bypass (emergency only): TROPO_SKIP_ENFORCEMENT_GATE=1 python3 ' + sys.argv[0] + ' ...')
            # refusal: warn — unpriced: this refusal's own message documents its bypass, and a gate with a documented override is human-overridable by definition
            sys.exit(1)
        # Print just the summary tail on success
        summary = '\n'.join(result.stdout.splitlines()[-5:])
        print('  ' + summary.replace('\n', '\n  '))
        print('  ✓ Pre-build enforcement gate PASS (0 ERRORs)\n')

        # NOTE: original Step 0c (substrate-rebuild gate, v1.30.0) was hoisted
        # out of this conditional at v1.40.1 per Mike-V47 directive 2026-05-18
        # and is now Step 0 (always-run; see above). The hoisting fixes the
        # silent-stale-index defect that surfaced at v1.40.0 build when
        # TROPO_SKIP_ENFORCEMENT_GATE=1 also bypassed the rebuild — letting
        # the canonical doctrine entry 0aefe71d ship-fail because the index
        # hadn't been rebuilt after Argus authored it.
    else:
        print('Step 1 — v1.10 enforcement gate BYPASSED (TROPO_SKIP_ENFORCEMENT_GATE=1).')
        print('  ⚠ Emergency-only bypass; capability-membership Rule 11/12 enforcement skipped.')
        print('    Vault rebuild already ran at Step 0 (always-run pre-flight; not bypassable).')
        print('    Canonical L0 verification still runs at Step 1b (always-run; not bypassable since v1.46.0.1).\n')

    # Step 1b — v1.13.5 Canonical L0 verification (validate-canonical-l0.py)
    # v1.46.0.1 discipline patch (Argus A76 2026-05-20 per Vela V48 catch + Mike-A76 directive):
    # HOISTED OUT of the `if not bypass:` branch so canonical-L0 verification always
    # runs regardless of TROPO_SKIP_ENFORCEMENT_GATE. Validator-as-discipline pattern
    # ensures the bypass-as-standard pattern can never silence this class again.
    # Same hoist shape v1.40.1 applied to Step 0c (vault rebuild). Catches L0 drift
    # caused by speculative reparenting or backfill scripts that mutate member_of:
    # arrays without preserving true-L0 status. Validates against active state only;
    # archived L0 cleanup is a separate carry-forward. v1.14 schema split (v1.47.0
    # candidate) will eliminate the underlying ambiguity that makes this check necessary.
    print('Step 1b — v1.13.5 Canonical L0 verification (validate-canonical-l0.py; always-run since v1.46.0.1):')
    # v1.56 Lane S captain-mode fix-on-see (Vela V54 2026-05-27):
    # validate-canonical-l0.py migrated to vault/tools/tropo-validate-canonical-l0.py.
    l0_validator_path = os.path.join(tropo_roots.VAULT_DIR, 'tools',
                                     'tropo-validate-canonical-l0.py')
    try:
        l0_result = subprocess.run(
            ['python3', l0_validator_path, '--state', 'active',
             '--extraction-scope', 'ship'],
            capture_output=True, text=True, cwd=tropo_roots.STUDIO_ROOT, timeout=30
        )
    except subprocess.TimeoutExpired:
        print('  ⚠ L0 validator timed out after 30s. Continuing build (non-blocking warning).')
        l0_result = None
    except FileNotFoundError:
        print(f'  ⚠ L0 validator not found at {l0_validator_path}. Continuing build (non-blocking warning).')
        l0_result = None

    if l0_result is not None:
        if l0_result.returncode == 0:
            print('  ✓ Canonical L0 verification PASS '
                  '(ship-scoped active L0 set matches canonical).\n')
        elif l0_result.returncode == 1:
            tail = '\n'.join(l0_result.stdout.splitlines()[-15:])
            print(tail)
            print('\n  ✗ Build REFUSED — rendered L0 set does not match canonical declaration.')
            print('    Either fix the project member_of: edges so the rendered L0 set matches')
            print('    .tropo-studio/registries/canonical-l0-projects.yaml, OR amend the registry')
            print('    with Mike approval if the canonical L0 set has legitimately changed.')
            print('    NOTE: this check is NOT bypassable since v1.46.0.1 (Argus + Vela catch 2026-05-20).')
            print('    Substrate-fix scope: v1.14 schema split (v1.47.0 candidate per Captain\'s Read v2.0).')
            # refusal: warn — unpriced: the surrounding code already warns and continues on every other outcome, and the documented remedy is a reconciliation rather than an irreversible harm
            sys.exit(1)
        else:
            print(f'  ⚠ L0 validator setup error (exit {l0_result.returncode}). Continuing build.')
            if l0_result.stderr:
                print('    ' + l0_result.stderr.strip().replace('\n', '\n    '))
            print()

    # Step 1c — v1.59 Lane B: cascade-pipelines-retired check (V3 pre-flip gate)
    # Refuses build if triggered doc/test pipeline activations are not status:retired.
    # Composes with v1.51 three-pipeline coupling enforcement; structural fix for
    # 3-cycle-recurring R11+R12 substrate-population-residue defect class.
    try:
        _scripts_lib = tropo_roots.STUDIO_ROOT / '.tropo' / 'scripts'
        import sys as _sys
        if str(_scripts_lib) not in _sys.path:
            _sys.path.insert(0, str(_scripts_lib))
        from lib.release_validators import check_cascade_pipelines_retired
        # Find the active dev-spec for this activation (from dev-spec index or env)
        _dev_spec_uid = os.environ.get('DEV_SPEC_UID', '')
        # accepts-both (UID_SHAPES): an 8-only literal here made the gate fail
        # open — a 12-hex DEV_SPEC_UID would fall through this condition and the
        # cascade-pipelines-retired check would silently never run.
        if _dev_spec_uid and is_governed_uid_shape(_dev_spec_uid):
            print('Step 1c — v1.59 Lane B: cascade-pipelines-retired gate:')
            _casc_findings, _all_retired = check_cascade_pipelines_retired(
                tropo_roots.STUDIO_ROOT, _dev_spec_uid
            )
            if _casc_findings:
                for _f in _casc_findings:
                    print(_f)
            if not _all_retired:
                print('\n  ✗ Build REFUSED — cascade pipelines not retired. '
                      'Close doc-pipeline + test-pipeline activations before ship-flip.')
                print('    Bypass: unset DEV_SPEC_UID (disables this check; emergency only).')
                # refusal: warn — unpriced: lifecycle status bookkeeping, skipped unless DEV_SPEC_UID is set, wrapped in a non-blocking except, and its own message advertises the bypass
                sys.exit(1)
            else:
                if _casc_findings:
                    print('  ⚠ Cascade check complete with warnings (non-blocking).')
                else:
                    print('  ✓ All cascade pipelines retired — ship-flip gate PASS.')
        else:
            print('Step 1c — v1.59 Lane B: cascade-pipelines-retired gate: '
                  'SKIPPED (set DEV_SPEC_UID=<uid> to enable).')
    except Exception as _e:
        print(f'Step 1c — cascade gate skipped ({_e}; non-blocking).')

    # Step 1: Version
    if target_version:
        current = read_current_version(VERSION_PATH)
        new_version = target_version
        print(f'  Version: {current} → {new_version} (--target override; bump skipped)')
    else:
        current, new_version = step_1_compute_version(bump_type)

    if not DRY_RUN:
        receipt_dir = tropo_roots.RELEASES_DIR / f'v{new_version}'
        receipt_dir.mkdir(parents=True, exist_ok=True)
        receipt_path = receipt_dir / 'build-validation-receipt.json'
        receipt_path.write_text(
            json.dumps(validation_receipt, indent=2, sort_keys=True) + '\n',
            encoding='utf-8',
        )
        print(f'  Post-rebuild validation receipt copied to {receipt_path}')

    _pre_target_publish_state = _publish_state_provenance.get("publish_state")
    _publish_state_provenance = target_publish_state_provenance(
        _publish_state_provenance, new_version
    )
    if _publish_state_provenance.get("publish_state") != _pre_target_publish_state:
        print(
            f'  Target publish-state: {_publish_state_provenance["publish_state"]} '
            f'(latest published v{_publish_state_provenance.get("latest_published")})'
        )

    # Step 2: Output directory
    build_dir, testing_dir, dist_dir = step_2_create_output(new_version)

    # Load ship entries from index
    entries = load_ship_entries(INDEX_PATH)
    print(f'  Scope:ship entries: {len(entries)}')

    # Arm the ship-verdict chokepoint BEFORE any copy happens (v1.94 Stream 5 / B-1).
    # Order is the whole contract: a file copied before this line carries no verdict and
    # is invisible to the census, so arming late is the same defect as not arming.
    init_ship_verdicts(tropo_roots.STUDIO_ROOT, INDEX_PATH)
    report_owed_shadow_designations()
    print()

    # F1 step 14a: an eligible candidate-lane archive is reused UNCHANGED and the
    # assembly below does not run; anything short of eligible names its mismatch
    # here and builds through the current path. `reused` is None on that path.
    reused = None
    if reuse_candidate_box and not DRY_RUN:
        reused = _reuse_candidate_box(reuse_candidate_box, new_version, build_dir, dist_dir,
                                      activation_uid,
                                      **({'source_root': candidate_source_root}
                                         if candidate_source_root is not None else {}))
    # The build-complete report below reads this count; the assembly is what counts it,
    # and a reused archive copies nothing from the index, so nothing is missing from it.
    missing = 0

    if reused is None:
        # F1 step 14a: the whole assembly, exactly as before, unless an eligible
        # candidate archive was reused above (then the gates ran over its tree
        # and its bytes already sit at the package path, unchanged).
        # Step 3: Copy kernel
        print('Phase 2 — Mechanical Build:')

        # Step 3a: Regenerate capability catalogs (Orpheus finding e4c2f9a1; run BEFORE kernel copy)
        step_3a_regenerate_catalogs()

        kernel_count = step_3_copy_kernel(build_dir)

        # Step 3b: Copy vault/tools/ wholesale (scripting layer targets — ruling fdef56ea)
        step_3b_copy_vault_tools(build_dir)

        # Step 3d: Copy vault/playbooks/ wholesale (playbook targets — finding b1f9c3d2)
        step_3d_copy_vault_playbooks(build_dir)

        # Step 3e: Copy vault/updates/ wholesale (update apply state machine — finding G2, Gate 2)
        step_3e_copy_vault_updates(build_dir)

        # Step 3j: Copy vault/schema/ wholesale (import-time contracts — F1, v1.90.1)
        step_3j_copy_vault_schema(build_dir)

        # Step 3c: Assert every shim's forward-target is present in build (ruling fdef56ea)
        step_3c_assert_forward_targets(build_dir)

        # Step 4: Copy ship entries
        entry_count, missing, index_rows = step_4_copy_ship_entries(build_dir, entries)

        # Phase 0 + 1 + 3 — MVP Phase E manifest-driven build (v1.12.1).
        # Replaces legacy step_5_copy_root_files + step_5b_copy_starter_vault_files +
        # step_6_create_skeleton. Per locked Build-Release Pipeline arch-spec
        # (UID 747c33c9) consuming ship-artifact.capsule v1.1.4 (UID eeb59ddf).
        print()
        manifest_entries = step_phase0_bootstrap()

        print()
        print('Phase 1 (basic) — Validate Manifest:')
        validate_manifest_basic(manifest_entries, tropo_roots.STUDIO_ROOT)

        print()
        print('Phase 3 — Build Output (manifest-driven):')
        # AC2: stamp BEFORE the walker copies it — the box seals below this line.
        step_3h_stamp_briefing_notes(new_version)
        build_from_manifest(build_dir, manifest_entries)
        step_3f_remove_per_studio_boot_derivations(build_dir)
        step_3g_write_update_source(build_dir)

        # The tree-resident files the manifest channel does not carry. Extracted to
        # named steps 2026-09-08 (talos-t65, task f0158df832b1) so the candidate
        # builder runs the SAME code: they were inline here, unreachable from
        # anywhere else, and every candidate box was missing all seven.
        step_5c_copy_changelog(build_dir)
        step_5d_copy_folder_mirror_files(build_dir)

        # Step 7: .tropo-studio/ skeleton
        step_7_create_vault_skeleton(build_dir)

        # Step 7.1 — the mission-brief boot slot. MUST follow step_7: that step
        # rmtree's + recreates .tropo-studio/ from the skeleton.
        step_7_1_seed_mission_brief_slot(build_dir)

        # Step 7.2 — the score-formula doctrine. Same rule as 7.1: after step_7,
        # which rmtree's .tropo-studio/ and would delete a pre-skeleton copy.
        step_7_2_seed_score_formula_doctrine(build_dir)

        # Step 8: Version file
        step_8_write_version(build_dir, new_version)

        # Step 8.1 — Record Step 0.5's publish-state pre-flight result into build provenance
        # (Release Coupling, fbe50871: "unreachable... recorded in build provenance as
        # publish_state UNKNOWN"). tropo-publish-release.py's STAGE step reads this.
        _write_build_provenance(new_version, _enforcement_bypassed, _publish_state_provenance,
                                studio_health_ran=_studio_health_on)

        # Step 7.9 — THE SHIP CENSUS (v1.94 Stream 5 / B-1, dev-spec 91d951f4).
        # Runs after every copying step and before the manifest, so it reports on the box as
        # copied. Loud by construction: every path that resolved, every DENY prune by rule,
        # every unruled path named, every shadow substitution checked on BOTH halves.
        # Silence is not a report -- "nothing unruled" is stated, never implied by absence.
        if SHIP_CENSUS is not None:
            SHIP_CENSUS.render()
            # Folder-SHIP vs record-withholding collisions. Each is a question only a human
            # can settle: does the folder's ruling govern, or the record's? While unsettled
            # the safe direction wins (DENY -- never leak), and this report is what stops
            # that being silent. Six of these were found on the first real run and settled
            # with explicit file rows under Argus A92's atomic-infrastructure ruling; had
            # they stayed silent, six tools would have quietly left the box.
            _collisions = SHIP_RESOLVER.folder_ship_collisions(
                d.path for d in SHIP_CENSUS.decisions)
            if _collisions:
                print(f'  ⚠ {len(_collisions)} folder-SHIP / record-withholding '
                      f'collision(s), denied pending an explicit file-grain row:')
                for _path, _rule in _collisions:
                    print(f'    unsettled: {_path}  (folder row {_rule} says SHIP; the '
                          f'record withholds)')
            # SHADOW verification moved to the candidate phase (v1.95 Spine B,
            # f015997f8d8e AC1): gate build-shadow-substitutions in the release-gate
            # registry runs it against the sealed box at Step 10.9 with every other
            # box guard, one report, never first-failure. verify_shadow_substitutions()
            # above stays as the wrapper its own tests call; the build no longer calls it.

        # Step 8b: Version stamping across stranger-facing files (v1.3.1 D1.1)
        step_8b_stamp_versions(build_dir, new_version)

        # Step 9: Manifest
        file_count = step_9_generate_manifest(build_dir, new_version)

        # Step 9d MOVED (F1, 33d5bca1): the shipped IMAGE MANIFEST is now emitted
        # immediately before the zip, not here. Emitting it at this position hashed
        # files that step_9b, step_9c, step_10_sanitize_argo_identity, step_10.8 and
        # step_10.9 then rewrote, so 33 of 1,054 entries shipped with stale digests —
        # including START-TROPO.md, CLAUDE.md, GEMINI.md, AGENT-ORIENTATION.md and
        # MANIFEST.md, the first files a stranger opens. See the final-freeze block
        # below, which already did exactly this for MANIFEST.md.

        # Step 9b: Regenerate 00-tropo-nav/ from the SHIPPED ledger (v1.5 S2)
        # Ensures shipped 00-tropo-nav reflects the SHIPPED ledger, not the source-vault state.
        # Closes Mike Maziarz cold-boot finding 2026-05-03 ("you did ship a 00-tropo-nav/ that was stale").
        step_9b_regenerate_tropo_nav(build_dir)

        # Step 9b2 (v1.95 Spine A AC8, build-step half): render the Studio Map inside
        # the box from the box's own governed files (f015bd6183c8), --box mode. After 9b,
        # before Step 10 (the sanitize walk) and the final manifest passes.
        step_9b2_render_studio_map(build_dir)

        # Step 9b3 (R1 §6, f015bc9a82a5): render the release board inside the box from
        # the box's OWN shipped vault/files, with --studio-root named explicitly. After
        # step_4 (which supplies the records it reads) and build_from_manifest (which
        # supplies boards/_shared/board.css); before the FINAL manifest pass at the end
        # of this function, which is the binding constraint — anything present then is
        # hashed and listed. It does NOT depend on step_9b's index: this renderer reads
        # source frontmatter, not the index.
        step_9b3_render_release_board(build_dir)

        # Step 9c: Generate the vendor-ref manifest (S1, v1.80) — the box now carries
        # data for customer-mode classification instead of relying on guesswork.
        step_9c_generate_vendor_ref_manifest(build_dir, new_version)

        # Step 10: Sanitize Argo Studio identity
        step_10_sanitize_argo_identity(build_dir)

        # Step 10b (F1): every shipped test module must collect in-box — an
        # import-time dependency that ships missing refuses here, not silently.
        step_10b_assert_shipped_tests_collect(build_dir)
        # The in-box gates below still need a working index, so the generation
        # survives until the final freeze before the zip. It is NOT sealed: a seal
        # is evidence about surfaces this package does not ship (evt 114), and the
        # recipient seals the generation its own first rebuild creates.

        # Steps 10.5 (release test-harness), 10.5a (shipped self-test in the box,
        # registry rows) and 10.7 (THE FLOOR TEST) are REGISTERED GATES since v1.95
        # Spine B (f015997f8d8e AC1): build-release-harness, build-box-self-test and
        # build-box-registry-rows run at the candidate phase in Step 10.9 below;
        # build-covenant-floor reads only the source tree, so the registry computes
        # it to LOCK-STATIC — it now speaks in the driver's preflight BEFORE a build
        # is attempted, and the runner refuses to invoke this tool without that row
        # (AC3). Their decisions live in vault/tools/lib/build_guards.py. Eight v1.94
        # attempts stopped at the first failing guard; the registry reports them all.

        # Step 10.8 — Generate the Update API static manifest (task f1d4b9e6; transport-lean
        # per the A122 walk: no live server, a stable-URL JSON manifest). Release Coupling
        # (fbe50871): GENERATION ONLY here — the manifest UPLOAD moved to tropo-publish-release.py
        # --fire, alongside the zip's own upload (the build ends fully private; nothing public
        # happens until Mike's hand is on the trigger). Generate-only runs here unconditionally
        # so the manifest is always current-as-of-build for local inspection.
        if not DRY_RUN:
            print('Step 10.8 — Update API manifest (generate-only; upload moved to --fire):')
            _manifest_gen = os.path.join(tropo_roots.VAULT_DIR, 'tools', 'tropo-generate-update-manifest.py')
            if os.path.exists(_manifest_gen):
                _mr = subprocess.run(['python3', _manifest_gen],
                                      capture_output=True, text=True, cwd=tropo_roots.STUDIO_ROOT, timeout=30)
                print('  ' + (_mr.stdout or '').strip().replace('\n', '\n  '))
                if _mr.returncode != 0:
                    print(f'  ⚠ Manifest generation failed (exit {_mr.returncode}) — non-blocking; '
                          f'fire will need a fresh manifest before it can upload.')
            else:
                print(f'  ⚠ Manifest generator not found at {_manifest_gen} — skipped (non-blocking).')

        # Step 10.9 — delivery watermark ONLY. `release_version` moved to step_3h (AC2).
        #
        # This step used to advance release_version here too, and that is why the shipped
        # notes stayed stale while the studio copy looked correct. Phase 3 copies the file
        # into build_dir; this runs at step 10; Step 11 zips build_dir. So a write here
        # lands on the STUDIO copy AFTER the box already took its snapshot — the refresh
        # could never reach the artifact, and being non-blocking it never said so. That is
        # the v1.87 shipped-stale-notes defect, and duplicating the write in two places
        # would have left the earlier one true and this one merely redundant.
        #
        # release_version is now stamped by step_3h_stamp_briefing_notes BEFORE assembly,
        # where it reaches the box, and verified against the sealed zip at fire.
        # last_delivered_version stays here: it is a post-build studio concern (it resets
        # so the release-liaison re-delivers) and never needed to be in the box.
        if not DRY_RUN:
            import re as _re
            _rn_path = os.path.join(tropo_roots.STUDIO_ROOT, 'agents', 'tropo', 'briefing-package', 'current-release-notes.md')
            if os.path.exists(_rn_path):
                try:
                    _rn_text = open(_rn_path).read()
                    _rn_new = _re.sub(
                        r'^(last_delivered_version:\s*).*$', '\\g<1>null', _rn_text, flags=_re.MULTILINE)
                    if _rn_new != _rn_text:
                        open(_rn_path, 'w').write(_rn_new)
                        print('Step 10.9 — Release-news delivery watermark reset '
                              '(last_delivered_version: null)')
                    else:
                        print('Step 10.9 — Release-news delivery watermark: already reset (no-op)')
                except Exception as _e:
                    print(f'Step 10.9 — Release-news watermark update failed (non-blocking): {_e}')
            else:
                print(f'Step 10.9 — Release-news surface not found at {_rn_path} — '
                      f'non-blocking; refresh manually before ship.')

        # Step 11: Zip ONLY (Release Coupling, fbe50871) — the build ends fully private here.
        # Upload (Supabase zip + update-manifest) moved to tropo-publish-release.py --fire;
        # the outward-ship human-key gate (require_release_authorization with
        # require_human_signoff=True) moved there too — composition law 1: "one outward gate,
        # consulted twice (stage and fire)", never here. Build's own produce-gate check (above,
        # no require_human_signoff) is unchanged — that one only proves the pipeline ran, it
        # was never the outward gate.
        _build_clean = True
        if not DRY_RUN:
            # Step 10.6 — Stranger-walk gate (dev-spec 554624e5; v1.74) stays as the build's
            # OWN inherited in-build human touch (composition law 4 / AC-2: "a third in-build
            # touch, named and inherited, not re-litigated"). Always-ask; default YES;
            # override-to-skip recorded as honest provenance. No longer gates any upload here
            # (nothing uploads from build) — it gates whether THIS build is clean enough to stage.
            # Step 10.6 is a v1 artefact on the v2 release path. AC7 moves the
            # stranger walk into Verify as one of four instruments bound to the
            # frozen digest; running it here too would create a second definition
            # of "walk passed", and the older one would be the one that ran
            # against bytes that did not exist yet.
            if _stage6_identity is None:
                _cw_verdict_path = os.path.join(tropo_roots.RELEASES_DIR, f'v{new_version}', 'cold-walk-verdict.json')
                _last_cw_path = os.path.join(tropo_roots.RELEASES_DIR, 'last-cold-walk-release.json')
                _build_clean = step_10_6_cold_walk_gate(
                    new_version,
                    dist_dir,
                    _cw_verdict_path,
                    _last_cw_path,
                    walk_answer=walk_answer,
                )
            else:
                _build_clean = True
                print('Step 10.6 — skipped on the v2 release path: the stranger walk '
                      'is an AC7 Verify instrument bound to the frozen package digest '
                      '(0a0a6777).')

            # Step 10.9 — THE CANDIDATE PHASE (v1.95 Spine B, f015997f8d8e AC4): every
            # box guard that used to be a direct call here — shipped surfaces, One Home
            # layout, mission-brief slot, no shipped identity, shadow pairs, the
            # harness, the in-box self-test, registry rows — runs through the
            # release-gate registry against this box, in one pass, every outcome
            # reported. The seal refuses on any refusal AND on any skipped gate: a
            # candidate gate whose input the build failed to supply must not seal the
            # box by silence. MUST run before the purge below — build-no-studio-identity
            # reads vault/00-index.jsonl, which the purge deletes.
            step_10_9_candidate_gates(build_dir, activation_uid, dist_dir,
                                      version_string=new_version)

        # FINAL PORTABLE FREEZE (Argus, evt 112/113). The in-box mechanical gates
        # above RUN the box — they import its tools and may compose its index — so
        # they put bytecode, journals and a machine-local SQLite back after the
        # earlier purge. Purging once more immediately before the zip is what makes
        # the shipped bytes portable, and the manifest is regenerated afterwards so
        # it cannot list files the freeze removed.
        if not DRY_RUN:
            step_10_2_purge_run_local_artifacts(build_dir)
            # UNCONDITIONAL, as 9d already is (f015b6182652, argus-a172). This rode
            # on the purge's return until now, so on a QUIET build — nothing for
            # 10.2 to remove — every file step_10_sanitize_argo_identity had
            # rewritten shipped with a hash stamped BEFORE the rewrite. MANIFEST.md
            # is what lib/tropo_update_namespace.classify reads on a customer's disk
            # to decide replace-vs-preserve, so those untouched shipped files would
            # read as USER_MODIFIED_SHIPPED and Po would ask the customer to approve
            # overwriting files they never touched. The regeneration was gated on
            # another step's litter: 10b runs the box, leaves bytecode, and the
            # purge's non-zero count was doing the work. 9d's own comment already
            # names the shape — gating on a purge that may legitimately be a no-op
            # leaves exactly the same hole on the quiet path.
            step_9_generate_manifest(build_dir, new_version)

        # Step 9d (ea09fc6e), MOVED HERE by F1 (33d5bca1, argus-a155 2026-08-24).
        # The IMAGE MANIFEST must be the LAST thing written before the zip, because
        # it is the only record a recipient can integrity-check the box against. It
        # is emitted unconditionally rather than inside the purge branch above: the
        # staleness it suffered had nothing to do with the purge — the sanitize step
        # rewrote entry points 70-113 seconds after the manifest was stamped — so
        # gating it on a purge that may legitimately be a no-op would leave exactly
        # the same hole on the quiet path. The manifest excludes itself by design,
        # so emitting it last is self-consistent.
        step_9d_emit_image_manifest(build_dir, new_version)

        step_11_zip_and_upload(build_dir, new_version, dist_dir, DRY_RUN)

    # The one immutable package identity, taken from the bytes that shipped.
    if _stage6_identity is not None and not DRY_RUN:
        _zip_file = os.path.join(dist_dir, f'tropo-os-v{new_version}.zip')
        stage6_freeze_package(_stage6_identity, _zip_file, new_version, legs=_stage6_legs,
                              reused=reused)

    # Copy build to testing directory
    if not DRY_RUN:
        if os.path.exists(testing_dir):
            shutil.rmtree(testing_dir)
        shutil.copytree(build_dir, testing_dir, symlinks=True)

    # Step 12 — Durable pipeline closure (dev-spec c392d833, activation 63988cfb;
    # metis-g91 diagnosis 1d689277). WELD close-to-ship — the symmetric mirror of
    # ADR-052's lock→open. Opening is welded atomically (spec-lock → pipeline-activate
    # authors the activation root at state:active); closing was coupled to nothing, so
    # 93 roots piled up state:active (dev 81% closed / test 17% / doc 9%) and final_commit
    # had effectively no writer (16/180 hand-typed). Now that the release artifact is
    # produced, this invokes pipeline-runtime.py's close-out hook as a GUARANTEED side
    # effect: the cycle's own activation root flips state:active → state:archived and
    # gets final_commit=<ship SHA> stamped. No honor-system step to forget; a ship can
    # no longer leave its own root state:active.
    #   - Idempotent: safe if complete-workflow already closed the root (no re-stamp).
    #   - Per-root, never a global lock: parallel cycles stay legal (Mike-A94
    #     concurrency_model: independent) — it closes exactly THIS root at THIS ship.
    #   - Non-blocking: the artifact already exists; a close-out hiccup must not fail the
    #     build. The tropo-sweep-stale-roots.py backstop + the Rule-10 terminal-invariant
    #     validator check catch any root left state:active.
    #   - Skipped on --dry-run (no artifact) and when no --activation-uid was supplied
    #     (e.g. attested builds with no pipeline-run — the sweep backstop covers those).
    # P10 / A148 blocker 1: NOT on the v2 release path. Legacy close-out here
    # fires immediately after packaging — before Verify, before Publish, before
    # any receipt exists — so a v2 release would close its own substrate while
    # the artefact it just built is still unverified and unpublished. The
    # release closes from its public receipt or it does not close.
    #
    # Guarded by the same `_stage6_identity` predicate as step 10.6, so the two
    # cannot disagree about which path this build is on.
    if not DRY_RUN and activation_uid and _stage6_identity is None:
        print('Step 12 — Durable pipeline closure (weld close-to-ship; dev-spec c392d833):')
        try:
            _ship_sha = subprocess.run(['git', 'rev-parse', 'HEAD'],
                                       capture_output=True, text=True,
                                       cwd=tropo_roots.STUDIO_ROOT, timeout=15).stdout.strip()
        except Exception:
            _ship_sha = ''
        _runtime = os.path.join(tropo_roots.VAULT_DIR, 'tools', '9e7003b1.py')  # pipeline-runtime.py
        _co_cmd = ['python3', _runtime, '--activation-uid', activation_uid,
                   '--actor', 'tropo-build-release.py', 'close-out']
        if _ship_sha:
            _co_cmd += ['--final-commit', _ship_sha]
        try:
            _co = subprocess.run(_co_cmd, capture_output=True, text=True,
                                 cwd=tropo_roots.STUDIO_ROOT, timeout=60)
            _co_out = (_co.stdout or '').strip()
            if _co_out:
                print('  ' + _co_out.replace('\n', '\n  '))
            if _co.returncode != 0:
                print(f'  ⚠ close-out returned exit {_co.returncode} (non-blocking); '
                      f'root may remain state:active — sweep backstop + Rule-10 check will surface it. '
                      f'stderr: {(_co.stderr or "").strip()[:200]}')
            else:
                print(f'  ✓ Activation root closed + archived '
                      f'(final_commit={(_ship_sha[:12] + "…") if _ship_sha else "n/a"})\n')
        except Exception as _e:
            print(f'  ⚠ close-out invocation failed (non-blocking): {_e}')

    # EXIT + EVENT HONESTY (Release Coupling, fbe50871, AC-8): tropo.release.shipped is
    # NO LONGER emitted from build. Build performs zero public distribution now (upload
    # moved to --fire) — emitting a "shipped" event here would claim something that did
    # not happen. The real, verified signal is tropo.release.published, emitted by
    # tropo-publish-release.py --fire ONLY on full green (tag + main sha + release object
    # all verified live). If _build_clean is False (cold-walk gate did not pass), that is
    # recorded in cold-walk-verdict.json for tropo-publish-release.py's STAGE step to read
    # and refuse on, rather than build itself exiting nonzero for a gate that was always
    # meant to be advisory-then-checked-downstream (the cold-walk gate's own prompt already
    # handles the interactive override case).

    print(f'\n=== Build Complete ===')
    print(f'  Version: {new_version}')
    print(f'  Build: {build_dir}')
    print(f'  Testing: {testing_dir}')
    if missing > 0:
        print(f'  ⚠ {missing} entries referenced in index but file not found')
    _cw_verdict_path_display = os.path.join(tropo_roots.RELEASES_DIR, f'v{new_version}', 'cold-walk-verdict.json')
    _expected_zip_display = os.path.join(tropo_roots.RELEASES_DIR, f'v{new_version}', 'dist', f'tropo-os-v{new_version}.zip')
    print(f'\nNext steps (reasoning layer — agent executes):')
    print(f'  1. Run cold-boot-test.playbook.md against {testing_dir}')
    print(f'     (artifact self-sufficiency testing — Argus-lane R1 verification primitive)')
    print(f'  2. Stranger-walk gate (dev-spec 554624e5; v1.74 — built-in at Step 10.6):')
    print(f'     The always-ask prompt ran above. If upload was blocked pending a walk:')
    print(f'       a. python3 .tropo/scripts/test-harness-l2.py --release-zip {_expected_zip_display}')
    print(f'       b. Ask Po to conduct the walk (conductor: .tropo/playbooks/test-harness.playbook.md)')
    print(f'          Po writes verdict → {_cw_verdict_path_display}')
    print(f'       c. Re-run: python3 vault/tools/tropo-build-release.py --target {new_version} --force --activation-uid <uid>')
    print(f'          (--target is idempotent: re-uses the existing build, does NOT re-bump to next version)')
    print(f'  3. Generate RELEASE-NOTES.md')
    print(f'  4. The driver bumps .tropo/version.md to v{new_version}')
    # THE PUBLISH SEQUENCE IS GONE FROM HERE, and nothing replaced it with more
    # prose (C6/AC7 of f015ee0c7ea5, talos-t65 2026-09-08).
    #
    # Three printed steps stood here, ending in a command for a human to paste.
    # That is the release's whole thesis in one place: prose addressed to an
    # agent is not a wire, it is a request. The build composed a five-step
    # runbook — including a shell literal it wrote itself, for a file the driver
    # already bumps — and then waited for hands. v1.95 took four separate pastes
    # of a correct fire command, each stopped by a different defect in our own
    # machinery, and the founder came within one message of ending the project
    # over it.
    #
    # Publishing is now one gesture on the promotion lane, not a sequence read
    # off a terminal: `promote --version X.Y.Z --activation-uid <uid>` resolves
    # the named record, runs both verdicts and asks once. The procedure lives in
    # RELEASING.md, where a human can read it before they need it, rather than
    # scrolling back through build output to find it. Steps 1-3 above stay
    # because they are reasoning a person still has to do; step 4 is now a
    # statement of what the driver does, not an instruction to do it by hand.
    #
    # Do not re-add a command here. If the next reader believes something is
    # missing, the missing thing belongs in the lane or in RELEASING.md.


def _cli_entry():
    """The whole command line as one callable, so the invocation record sees every path.

    The stamp dispatch sat in the __main__ guard ahead of the wrapped main() call until
    Metis G146's review of 4259336f4: a successful stamp exited before tool_run and left
    no record while coverage called this tool wrapped. It lives here now, unchanged and
    at this indentation, because test_release_moved_checks anchors on its three lines.
    """
    # Stamp-only gestures first, and NOT via main(): see stamp_only_dispatch.
    _stamp_rc = stamp_only_dispatch(sys.argv)
    if _stamp_rc is not None:
        raise SystemExit(_stamp_rc)
    main()


if __name__ == '__main__':
    # Multi-statement guard, wrapped by hand (f015cb578f43): the stamp dispatch and the
    # main() call are wrapped together in _cli_entry. run_bare keeps the bare call's
    # semantics: main()'s return is discarded; a stamp's SystemExit passes through as is.
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run_bare(_cli_entry, __file__)
    else:
        _cli_entry()
