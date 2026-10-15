#!/usr/bin/env python3
"""
---
uid: 5a91c3f0
title: generate-update-manifest — Tool
name: generate-update-manifest
type: tool
status: active
owner: talos
domain: Generate the Update API's static manifest JSON (transport lean per fc4874f4 A122 walk) from governed type:release vault entries, and optionally upload it to the Supabase releases bucket at a stable, non-expiring URL.
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-generate-update-manifest.py [--upload] [--out <path>]
script_path: vault/tools/tropo-generate-update-manifest.py
input:
  type: object
  properties:
    upload:
      type: boolean
      description: Upload the generated manifest to the Supabase releases bucket at a stable path.
    out:
      type: string
      description: Local path to write the manifest JSON (default vault/updates/updates-manifest.json).
output:
  type: object
  properties:
    manifest:
      type: object
destructive: false
audit_required: false
writes_scope:
- vault/updates/updates-manifest.json
governance_category: lifecycle
description: 'Implements the Update API (task f1d4b9e6) as a static-manifest transport (A122 walk lean confirmed at fc4874f4 lock): no live server, a JSON manifest generated + uploaded by tropo-build-release.py at ship time to the existing Supabase releases bucket at a STABLE (non-expiring, non-version-namespaced) path. User-agents GET the manifest, then do the version comparison CLIENT-SIDE against their local .tropo/version.md — offline simply means the fetch is skipped, no error state. Source of truth: type:release, status:shipped entries read from their own front matter under vault/files (archived included; never the index), each carrying release_version + description (+ optional min_compatible / update_type overrides). Chain order is ascending semver; min_compatible for each release defaults to the immediately-prior release'"'"'s version unless the release entry declares its own.'
domain_tags:
- update-api
- static-manifest
- transport-lean
- gate-2
- clean-self-update
created: 2026-07-02
created_by: talos-t23
modified: 2026-07-02
modified_by: talos-t23
governed_by: d5e1b4a3
capsule_version: '2.5'
schema_version: 2
extraction_scope: ship
member_of:
- 8dd772a0
tags:
- tool
- cli
- update-api
- manifest
- gate-2
subsystem_hub:
- 8dd772a0
---
"""

import importlib.util
import json
import os
import re
import sys
from pathlib import Path


def _load_tropo_roots():
    """Load the production-owned roots module outside either ``lib`` package."""
    roots_path = Path(__file__).resolve().with_name("lib") / "tropo_roots.py"
    spec = importlib.util.spec_from_file_location("_tropo_tools_roots", roots_path)
    if spec is None or spec.loader is None:
        raise ImportError("tropo_roots helper could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tropo_roots = _load_tropo_roots()
# f01509d2252a AC10: the catalog is read from the release entries themselves, never
# from vault/00-index.jsonl. The index is a per-machine product, and the fire flips
# the entry to shipped moments before this runs; a reader of anything but the file
# answers with the prior version as current.
RELEASE_ENTRIES_DIR = tropo_roots.VAULT_DIR / 'files'
DEFAULT_OUT = str(tropo_roots.VAULT_DIR / 'updates' / 'updates-manifest.json')

# Stable (non-expiring) path in the Supabase releases bucket — NOT version-namespaced,
# so the client always fetches the same URL and always gets the latest catalog.
# Mirrors the bucket build-release.py already uploads zips to (storage/v1/object/releases/...).
MANIFEST_BUCKET_PATH = 'releases/updates-manifest.json'

# D6 per-row URL dialect (4e9ce4cc, v1.94 Stream 1). Three row classes:
#   BOX rows (>= BOX_CUTOVER_VERSION) carry the box url; LEGACY LIVE-PACKAGE
#   rows keep the old package url; DEAD rows carry NO url at all (the
#   verification gate HEADs url-BEARING rows only, so a dead row can never
#   red the gate forever).
#
# BOX_CUTOVER is a PUBLISHING horizon, not an artifact-existence horizon:
# boxes physically exist from v1.86, but advertising one to an old client
# HALTS them mid-flow (their installed playbook demands manifest.yaml — the
# A163 halt-not-skip constraint). The manifest starts speaking the box
# dialect with v1.94, by which ordering every old-client studio has already
# upgraded past it via the Po walk.
BOX_CUTOVER_VERSION = (1, 94, 0)

#: The complete set of LIVE update packages in the bucket, frozen 2026-08-30
#: by HEADing every one of the 94 union-catalog package urls — exactly these
#: two answered 200. Every other package url the old dialect emitted was a
#: dead link. If the bucket truth ever changes, this set and its pin test
#: (test_update_manifest_box_url.py) change together, in one commit.
FROZEN_LIVE_PACKAGES: frozenset[str] = frozenset({'1.85.1', '1.86.0'})


def _semver_key(v):
    """Sort key for 'X.Y.Z' strings; malformed versions sort first (defensive, never crashes)."""
    m = re.match(r'^(\d+)\.(\d+)\.(\d+)$', v.lstrip('v'))
    if not m:
        return (-1, -1, -1)
    return tuple(int(g) for g in m.groups())


_FRONT_MATTER = re.compile(r'^---\r?\n(.*?\r?\n)---\r?\n?', re.DOTALL)
_TYPE_RELEASE = re.compile(r'''^type:\s*['"]?release['"]?\s*$''', re.MULTILINE)


def _private_scopes():
    """lib/private_scope.PRIVATE_EXTRACTION_SCOPES: `private` and its synonym `argo-private`
    (f015064996f3), loaded by path like the helpers above; standard library only."""
    path = Path(__file__).resolve().with_name('lib') / 'private_scope.py'
    spec = importlib.util.spec_from_file_location('_update_manifest_private_scope', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.PRIVATE_EXTRACTION_SCOPES


def _safe_load():
    """lib/fast_yaml.safe_load: the C loader when this machine has it, pure Python otherwise."""
    path = Path(__file__).resolve().with_name('lib') / 'fast_yaml.py'
    spec = importlib.util.spec_from_file_location('_update_manifest_fast_yaml', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.safe_load


def load_release_catalog(entries_dir=None):
    """Load shipped releases from the release entries' own front matter.

    Every type:release entry under vault/files is read, archived entries included
    (state: archived is visibility, not a withdrawal: v1.72.0 to v1.84.1 are archived
    and shipped), so no index, current or archive, is consulted. Load actual
    Tropo-OS product releases — ascending by semver, deduped by version (last wins).

    Two discriminators exclude non-product release records that share the same
    capsule type: (1) extraction_scope must not be private, either spelling ('private'
    or its synonym 'argo-private', f015064996f3; excludes Mike's day-job/MindBridge
    content releases, e.g. 'kb-marketing-v14.0', which are real test cargo for the
    studio but not Tropo-OS versions); (2) release_version must be strict semver X.Y.Z
    (excludes non-OS version tags like 'mos-v13.0').
    """
    entries_dir = Path(entries_dir or RELEASE_ENTRIES_DIR)
    if not entries_dir.is_dir():
        return []
    safe_load = _safe_load()
    private_scopes = _private_scopes()
    by_version = {}
    for path in sorted(entries_dir.glob('*.md')):
        match = _FRONT_MATTER.match(path.read_text(encoding='utf-8', errors='replace'))
        if not match or not _TYPE_RELEASE.search(match.group(1)):
            continue
        try:
            row = safe_load(match.group(1))
        except Exception as exc:  # noqa: BLE001 -- name the entry, never drop it silently
            print(f'  ⚠ release entry {path} has unreadable front matter, left out '
                  f'of the catalog: {exc}', file=sys.stderr)
            continue
        if not isinstance(row, dict) or row.get('type') != 'release':
            continue
        if row.get('status') != 'shipped':
            continue
        scope = row.get('extraction_scope')
        if isinstance(scope, str) and scope in private_scopes:
            continue
        version = str(row.get('release_version') or '').lstrip('v')
        if _semver_key(version) == (-1, -1, -1):
            continue
        by_version[version] = row  # last one wins on duplicate version records
    releases = list(by_version.values())
    releases.sort(key=lambda r: _semver_key(r.get('release_version', '').lstrip('v')))
    return releases


def _resolve_package_url_base():
    """Package URLs must point where packages actually live: the same Supabase
    releases bucket that serves this manifest (public path, no auth). The prior
    default 'https://api.tropo-ai.com/updates' was fictional infrastructure —
    the host never resolved, discovered live on the FIRST customer apply attempt
    (2026-08-09). Only the public project URL is needed (no secret)."""
    supabase_url = os.environ.get('NEXT_PUBLIC_SUPABASE_URL')
    if not supabase_url:
        env_file = tropo_roots.STUDIO_ROOT / 'tropo-app' / '.env.local'
        if os.path.exists(env_file):
            with open(env_file, 'r') as f:
                for line in f:
                    if line.startswith('NEXT_PUBLIC_SUPABASE_URL='):
                        supabase_url = line.strip().split('=', 1)[1]
    if not supabase_url:
        return None
    return f"{supabase_url.rstrip('/')}/storage/v1/object/public/releases/updates"


def build_manifest(releases, package_url_base=None):
    """Build the Update API manifest per the three response shapes in task f1d4b9e6.

    The manifest itself carries the FULL catalog (static-transport lean); the client
    derives which shape applies to it by comparing its own .tropo/version.md against
    `current` / `minimum_supported` / each update's `min_compatible`. This function
    produces the catalog; it does not know any individual client's current version.
    """
    if not releases:
        return {
            'current': None,
            'minimum_supported': None,
            'updates': [],
            'note': 'No shipped releases recorded in the vault release catalog yet '
                    '(type:release, status:shipped entries under vault/files).',
        }

    updates = []
    prior_version = None
    releases_root = _public_releases_root(package_url_base)
    for r in releases:
        version = r.get('release_version', '').lstrip('v')
        # min_compatible: explicit override on the release entry wins; otherwise the
        # immediately-prior release in the chain (linear step-through by default).
        min_compatible = r.get('min_compatible') or prior_version or version
        update_type = r.get('update_type') or _infer_update_type(prior_version, version)
        row = {
            'version': version,
            'type': update_type,
            'description': (r.get('description') or r.get('title') or '')[:200],
            'min_compatible': min_compatible,
        }
        if _semver_key(version) >= BOX_CUTOVER_VERSION:
            row['url'] = f'{releases_root}/v{version}/tropo-os-v{version}.zip'
        elif version in FROZEN_LIVE_PACKAGES:
            row['url'] = f'{package_url_base}/tropo-update-v{version}.zip'
        # else: dead row — no url key at all. The old dialect emitted a package
        # url for every row, which made 92 of 94 catalog entries dead links
        # (bucket-verified 2026-08-30). Url-less is the honest shape.
        updates.append(row)
        prior_version = version

    current = releases[-1].get('release_version', '').lstrip('v')
    minimum_supported = releases[0].get('release_version', '').lstrip('v')

    return {
        'current': current,
        'minimum_supported': minimum_supported,
        'updates': updates,
    }


def _public_releases_root(package_url_base):
    """The public bucket root both URL dialects compose from.

    package_url_base ends '/.../releases/updates' (the package dir); the box
    dialect addresses '.../releases/v{X}/tropo-os-v{X}.zip' one level up.
    """
    if package_url_base and package_url_base.endswith('/updates'):
        return package_url_base[: -len('/updates')]
    return package_url_base


def _infer_update_type(prior_version, version):
    """patch/feature/release inferred from semver delta when the release entry doesn't declare one."""
    if not prior_version:
        return 'release'
    p = _semver_key(prior_version)
    v = _semver_key(version)
    if p[0] != v[0]:
        return 'release'
    if p[1] != v[1]:
        return 'feature'
    return 'patch'


def render_for_client(manifest, client_version):
    """Client-side comparison logic (documented here for the apply-update playbook +
    concierge to call/port — the static-transport lean puts this on the CLIENT, not
    a server). Returns exactly one of the three response shapes from task f1d4b9e6,
    plus a graceful non-crashing fallback for malformed/unknown version strings
    (task f1d4b9e6 acceptance criterion: never a 500/stack trace)."""
    client_key = _semver_key(client_version)
    if client_key == (-1, -1, -1):
        # Malformed/unparseable local version — cannot compare. Graceful, not an error
        # state: behave like "no update info available" (same posture as offline=skip)
        # rather than falsely claiming migration_required for a version we can't read.
        return {
            'current': manifest.get('current'),
            'updates': [],
            'note': f"Local version '{client_version}' is not a parseable semver string — "
                    f"skipping comparison. Treat as no update info available.",
        }

    if not manifest.get('current'):
        return {'current': client_version, 'updates': []}

    min_key = _semver_key(manifest['minimum_supported'])

    if client_key < min_key:
        return {
            'migration_required': True,
            'message': (
                f"Your vault is at v{client_version} but this update requires "
                f"v{manifest['minimum_supported']} or higher. Install the intermediate "
                f"updates in order before this one can apply."
            ),
        }

    pending = [u for u in manifest['updates'] if _semver_key(u['version']) > client_key]
    if not pending:
        return {'current': manifest['current'], 'updates': []}

    # A4 (4e9ce4cc): pending collapses to ONE lift entry. The A163 fleet
    # computed real image manifests for both paths: chained 1.90→…→1.93 and
    # lift 1.90→1.93 produce IDENTICAL end states (replace 1083, delete 1),
    # so advertising the chain invites N sequential applies for no different
    # an outcome. The lift keeps the NEWEST pending row; its min_compatible
    # becomes the OLDEST pending row's — a client the chain could have served
    # stepwise is exactly a client the lift can serve, and any client older
    # than that still falls through to migration_required above.
    lift = dict(pending[-1])
    lift['min_compatible'] = pending[0].get('min_compatible', lift.get('min_compatible'))
    return {
        'current': manifest['current'],
        'minimum_supported': manifest['minimum_supported'],
        'updates': [lift],
    }


def upload_to_supabase(manifest_json):
    """Upload the manifest to the stable bucket path. Mirrors build-release.py's upload
    auth pattern (apikey + Bearer header, x-upsert for overwrite-on-reship)."""
    import urllib.request

    supabase_url = os.environ.get('NEXT_PUBLIC_SUPABASE_URL')
    supabase_key = os.environ.get('SUPABASE_SECRET_KEY')

    if not supabase_url or not supabase_key:
        # tropo-app lives INSIDE the studio (third instance of the one-level-off
        # class caught at the v1.86.0 fire, 2026-08-09; siblings fixed the same night
        # in tropo-publish-release.py).
        env_file = tropo_roots.STUDIO_ROOT / 'tropo-app' / '.env.local'
        if os.path.exists(env_file):
            with open(env_file, 'r') as f:
                for line in f:
                    if line.startswith('NEXT_PUBLIC_SUPABASE_URL='):
                        supabase_url = line.strip().split('=', 1)[1]
                    elif line.startswith('SUPABASE_SECRET_KEY='):
                        supabase_key = line.strip().split('=', 1)[1]

    if not supabase_url or not supabase_key:
        print('  ⚠ Supabase credentials not found. Manifest generated locally only; upload skipped.')
        return False

    upload_url = f'{supabase_url}/storage/v1/object/{MANIFEST_BUCKET_PATH}'
    req = urllib.request.Request(upload_url, data=manifest_json.encode('utf-8'), method='POST')
    req.add_header('apikey', supabase_key)
    req.add_header('Authorization', f'Bearer {supabase_key}')
    req.add_header('Content-Type', 'application/json')
    req.add_header('x-upsert', 'true')

    try:
        response = urllib.request.urlopen(req)
        if response.status in (200, 201):
            print(f'  ✓ Update manifest uploaded to {MANIFEST_BUCKET_PATH} (stable URL)')
            return True
        print(f'  ✗ Manifest upload failed: HTTP {response.status}')
        return False
    except Exception as e:
        print(f'  ✗ Manifest upload failed: {e}')
        return False


def main():
    do_upload = '--upload' in sys.argv
    out_path = DEFAULT_OUT
    if '--out' in sys.argv:
        out_path = sys.argv[sys.argv.index('--out') + 1]

    releases = load_release_catalog()
    package_url_base = _resolve_package_url_base()
    if not package_url_base:
        print('  ⚠ NEXT_PUBLIC_SUPABASE_URL unresolvable — package URLs cannot be emitted '
              'truthfully; refusing to generate a manifest with fictional hosts.',
              file=sys.stderr)
        sys.exit(2)
    manifest = build_manifest(releases, package_url_base=package_url_base)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    manifest_json = json.dumps(manifest, indent=2, ensure_ascii=False)
    with open(out_path, 'w') as f:
        f.write(manifest_json + '\n')

    print(f'  Update manifest: {len(manifest.get("updates", []))} release(s) in catalog, '
          f'current={manifest.get("current")}, minimum_supported={manifest.get("minimum_supported")}')
    print(f'  Written to {out_path}')

    if do_upload:
        upload_to_supabase(manifest_json)

    return manifest


if __name__ == '__main__':
    # run_bare, not run: this main() returns a truthy dict and the bare guard has
    # always discarded it, so this tool exits 0 today. AC8/T10 keeps that true.
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run_bare(main, __file__)
    else:
        main()
