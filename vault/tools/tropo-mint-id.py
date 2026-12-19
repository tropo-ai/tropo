#!/usr/bin/env python3
"""
---
uid: 5187be30
name: mint-id
type: tool
title: "mint-id — canonical collision-checked identifiers and typed governed births"
status: active
owner: argus
domain: "Identifier minting plus registry-bound human artifact birth through the canonical multi-surface transaction"
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-mint-id.py"
script_path: vault/tools/tropo-mint-id.py
spawnable_by:
  - all-executives
input:
  type: object
  properties:
    count: {type: integer, description: "how many identifiers to mint (default 1)"}
    reason: {type: string, description: "advisory note for the caller's own log (not persisted here)"}
    kind: {type: string, description: "identifier kind — file|agent (12-hex composite since 3d430852; flat 8-hex before it, live) or studio (genesis manifest writer, live per 32067bea) or vault (short registered code, live per 943bb220) or event (declared in the ADR-050 contract, not yet built — raises NotImplementedError)"}
    segment: {type: string, description: "write segment (32067bea) — private (default, bare composite uid) or team (studio-prefixed, reads the studio-identity manifest; fails loud if missing/corrupt)"}
    type_name: {type: string, description: "human-mintable governed type; every system-only binding refuses through the generic CLI"}
    list_types: {type: boolean, description: "list schema-v2 mint_mode=human bindings only"}
    author: {type: string, description: "writer label; registered agent-generation labels require activation provenance"}
    activation_uid: {type: string, description: "activation provenance UID; defaults from TROPO_ACTIVATION_UID"}
    cutover_evidence: {type: string, description: "--kind studio only: <dev>,<test>,<audit> uids of this Studio's own vault/files records; one-time v2 event-ledger cutover bound to them and the exact legacy epoch (f0153aece0df). Omitted: no marker, legacy mode"}
output:
  type: object
  description: "one collision-checked identifier per line on stdout; --type also atomically creates the governed artifact and reports its path on stderr"
created: 2026-06-02
created_by: argus-a93
modified: '2026-09-13'
modified_by: talos-t78
version: "2.4"
v2_4_amendment_note: "Talos T78 2026-09-13, dev-spec f0153aece0df (task f0150510495f). --kind studio --cutover-evidence <dev>,<test>,<audit>: explicit, one-time, customer-owned v2 event-ledger cutover at genesis through event_identity.mint_cutover_marker, bound to the Studio's own evidence records and its exact legacy epoch; plain-files Studios bind a forty-zero baseline, Git Studios a real commit. Misuse refuses before any write; the identity line on stdout is unchanged and the cutover outcome is reported on stderr. No argument: no marker, legacy mode exactly as before. Argo's marker still never ships (KERNEL_EXCLUDE_PATTERNS untouched)."
v2_0_amendment_note: "Talos T25 2026-07-06, dev-spec 796d9330 (ADR-050 cb0f8e46 step 1). Renamed mint-uid -> mint-id (belt mint-uid->mint-id) — the tool now mints identifiers generally, not only file UIDs. Added --kind {file,agent,vault,studio,event} per ADR-050 Decision 3: file/agent are the live flat-8-hex shape (identical collision domain — Decision 2's identifier != identity split means 'agent' here is a handle shape, not the governed agent entity); vault/studio/event are declared in the contract but stub NotImplementedError until their consumers exist (ADR-050 Decision 4c/4d). Added extra_existing= to mint() so the 3 partial-duplicator callers (40b2f455/9e7003b1/e337f1dd) can merge their in-session accumulated set into the collision check without reimplementing the mint loop. UID 5187be30 unchanged — the stable address; no caller link breaks."
v2_1_amendment_note: "Talos T25 2026-07-06, dev-spec 32067bea (Studio-Identity Primitive — Federation Phase A). --kind studio is now real: the idempotent genesis writer for a self-sovereign studio-identity manifest at .tropo/studio-identity.md (studio_id + short mint_prefix, minted once, never regenerated). Added --segment {private,team} (default private): a team-segment file/agent mint reads the manifest and produces <mint_prefix>-<8hex>; private stays bare 8-hex (unchanged default behavior). A missing/corrupt manifest on a team-segment mint raises StudioIdentityError — fails loud, never falls back to a silent bare or fabricated identity (AC5). 'studio' moved file/agent -> _IMPLEMENTED_KINDS; vault/event remain declared-not-built per ADR-050 Decision 4d."
v2_2_amendment_note: "Talos T25 2026-07-07, dev-spec 943bb220 (vault.capsule forge, ADR-051 Fork 1 / ADR-050 Decision 4c). --kind vault is now real: mints a fresh, collision-checked SHORT REGISTERED CODE (4-6 lowercase alnum) per ADR-050 Decision 3 ('vault/studio = short registered code' — explicitly NOT the flat-8-hex file/agent shape). Shares its shape-generation helper (_generate_short_code) with the studio mint_prefix generator (judgment call, named in 943bb220's build report: same SHAPE contract reused, no shared STATE — a vault code and a studio's own mint_prefix are minted independently and a fresh vault code is also checked against this studio's own mint_prefix, if one exists, so a composed <studio_prefix>-<vault_code> identifier can never self-collide). Unlike 'studio' (idempotent genesis writer, exactly one per studio), 'vault' mints like file/agent: any count >= 1, no manifest file written here — Fork 2 (the per-vault-root manifest governed-write-gate) is a named downstream dependency, not owned by this build. 'vault' moved file/agent/studio -> _IMPLEMENTED_KINDS; 'event' remains declared-not-built per ADR-050 Decision 4d (a different, monotonic collision model)."
governed_by: d5e1b4a3
member_of:
  - "8dd772a0"
schema_version: 2
belt: true
belt_moment: create and change records
extraction_scope: ship
trigger_description: "Mint a bare collision-checked identifier, list human typed bindings, or atomically birth a registry-bound human artifact."
belt_invocation: "python3 vault/tools/tropo-mint-id.py"
belt_example: "python3 vault/tools/tropo-mint-id.py --count 5 --kind file"
---
"""


# mint-id — the canonical, collision-checked identifier minter (ADR-050 chokepoint).
#
# WHY THIS EXISTS (Argus A93 2026-06-02, per Mike-A93 directive): minting a UID was a
# DISCIPLINARY surface — every agent rolled its own `secrets.token_hex(4)` one-liner, and
# most did NOT collision-check. A survey found the pattern duplicated across ~9 tools
# (e337f1dd, 9e7003b1, 40b2f455, 4beff0d6, 1056eec5, 6342d0ca, b3f9d7e2, bf886f30,
# ce9dbcc2). This is the Disciplinary->Structural law (2bc33c0f) applied: one gesture,
# correct by construction (always collision-checked against everywhere UIDs live).
#
# CHOKEPOINT CLOSED (Talos T25, 2026-07-06, dev-spec 796d9330 / ADR-050 cb0f8e46): the 6
# real bypasses (tropo-import-walker, tropo-export, 6342d0ca, tropo-register-kernel,
# tropo-register-template, 4beff0d6) now route through mint() via a dynamic
# spec_from_file_location import (module names can't start with a digit / contain
# hyphens). The 3 partial-duplicators (40b2f455, 9e7003b1, e337f1dd) delegate their
# mint_uid(existing) helper to mint(1, extra_existing=existing)[0] instead of
# reimplementing the collision loop. `check_mint_id_chokepoint` (tropo-validate.py)
# enforces no NEW raw token_hex(4) bypass survives (WARN, ERROR-ratchet after first
# clean pass), proven by an adversarial plant in test_capability_chain_smoke.py.
#
# IDENTIFIER != IDENTITY (ADR-050 Decision 2): this service mints opaque, typed HANDLES.
# It does not assemble the governed entity behind a handle (an agent's charter/soul/
# memory/lineage; a vault's governance) — that stays with the owning governed process
# (activation playbooks, capsules, state machines). `--kind agent` returns the same
# flat-8-hex shape as `--kind file`; it exists so callers can express INTENT and so the
# vault/studio/event kinds have a coherent home when their consumers exist.
#
# FEDERATION EXTENSION POINT (brainstorm a1230aff): a
# federated, multi-Studio mint must be PREFIX-AWARE (Studio-Prefixed UIDs) so two laptops
# minting offline cannot collide. RETIRED AT THE COMPOSITE FLIP (3d430852 Stage B,
# 2026-08-31): prefix-awareness is now STRUCTURAL — every bare mint carries the issued
# 4-hex prefix inside the 12-hex composite, so offline collision-safety holds by
# construction. The old `--prefix <studio>` S8 seam (v1.80, `<prefix>-<8hex>` per
# d89b5da3) PARKS with a loud refusal: its hyphen was ruled a wasted byte, and prefixing
# a composite would double-namespace an identifier that already carries one.
#
# STUDIO-IDENTITY PRIMITIVE BUILT (Talos T25, 2026-07-06, dev-spec 32067bea / Federation
# Phase A): `--kind studio` is the idempotent GENESIS gesture — mints a self-sovereign
# studio_id + short mint_prefix locally (no HQ call) and writes the manifest at
# `.tropo/studio-identity.md`. Re-running it never regenerates; it reads + returns the
# existing identity. Since the composite flip (3d430852 Stage B, 2026-08-31) this
# manifest feeds EVERY bare mint: each is `<mint_prefix><8-hex-local>`, 12 flat hex,
# no separator — the hyphen was ruled a wasted byte, and the team/private segment
# split retired with it (segment=team parks loud). A missing/corrupt manifest on
# any mint raises `StudioIdentityError` — FAILS LOUD, never falls back to a silent
# bare or fabricated identity (that would defeat the collision-safety the
# prefix exists to guarantee). Cross-Studio N-member collision checking at team-JOIN time
# (Federation Phase B) and the `teams/<uid>/` segment-storage mount (Phase C) are explicitly
# OUT of scope here — this primitive only answers "what is MY studio's identity."

# VAULT.CAPSULE FORGE BUILT (Talos T25, 2026-07-07, dev-spec 943bb220 / ADR-051 Fork 1): --kind
# vault is the identifier side of the forge (the capsule/schema side lives in
# vault/capsules/tropo-vault.capsule.md). Per ADR-050 Decision 3 ("vault/studio = short
# registered code," a DIFFERENT collision domain from file/agent's flat 8-hex) a vault mint
# returns a fresh 4-6 lowercase-alnum code, not an 8-hex UID — do not assume the flat shape.
# Unlike `studio` (an idempotent, exactly-once genesis writer), `vault` mints like file/agent:
# every call returns `count` FRESH codes; nothing is written to disk here (a vault's own
# per-vault-root manifest write is Fork 2, a named downstream dependency, not this build's
# job — 943bb220 §"Where instances live"). The shape-generator is shared with the studio
# mint_prefix generator (a deliberate, named judgment call: same SHAPE contract, no shared
# STATE) and a fresh vault code is also checked against THIS studio's own mint_prefix (when
# a studio-identity manifest exists) so a composed `<studio_prefix>-<vault_code>` federated
# identifier can never self-collide.

from __future__ import annotations
import argparse
import contextlib
import datetime as _dt

def _utc_today() -> "_dt.date":
    """UTC today, ONE seam (argus-a186's cure, red 2026-09-19): tests freeze time by
    patching mint._dt.date with a FixedDate; inline datetime.now(timezone.utc) calls
    bypassed the freeze and turned test_typed_mint_phase1 red (4 pilots). Every
    UTC-date stamp in this tool goes through here (f015895a04b7 row 2)."""
    return _dt.datetime.now(_dt.timezone.utc).date()

import importlib.util
import io
import json
import os
import re
import secrets
import sqlite3
import stat
import sys
import tempfile
import time
from pathlib import Path

import yaml

VAULT_ROOT = Path(__file__).resolve().parents[2]
VAULT_FILES = VAULT_ROOT / "vault" / "files"
INDEX = VAULT_ROOT / "vault" / "00-index.jsonl"
ARCHIVE_INDEX = VAULT_ROOT / "vault" / "00-archive-index.jsonl"
STUDIO_IDENTITY_REL = Path(".tropo") / "studio-identity.md"

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))
from lib import template_leg  # noqa: E402 -- must follow the sys.path insert above
from lib import governed_path as gp  # noqa: E402 -- the shape authority (3d430852)
from lib import mint_fill  # noqa: E402 -- the task's required slots from caller values (L3 f015a926c54e)

_HEX8 = re.compile(r"^[0-9a-f]{8}$")
#: Extraction follows every historical shape. In-hand identity values use
#: the authority's strict lowercase admission predicate instead.
_INDEX_UID = re.compile(rf'"uid"\s*:\s*"({gp.UID_HEX_PATTERN})"')
_MINT_PREFIX_SHAPE = re.compile(r"^[a-z0-9]{4,6}$")

# ADR-050 Decision 3 — the typed-kind contract. file/agent share the flat-8-hex shape
# (identifier != identity: "agent" here is a handle shape, not the governed entity).
# `studio` (dev-spec 32067bea) and `vault` (dev-spec 943bb220) are now implemented — both
# are "short registered code" shape (4-6 lowercase alnum), a DIFFERENT collision domain
# from file/agent's flat 8-hex (ADR-050 Decision 3). `event` is still DECLARED (so the
# contract is stable + callers can name intent early) but stubs NotImplementedError until
# its consumer exists (ADR-050 Decision 4d) — it is a monotonic max+1 sequence, a different
# collision model again, and must not be built speculatively.
VALID_KINDS = ("file", "agent", "vault", "studio", "event")
_IMPLEMENTED_KINDS = frozenset({"file", "agent", "studio", "vault"})

# Types whose capsule carries a §Template leg but which the GENERIC door must not
# open. `activation` is the record of an identity being issued: the writer has to
# own the generation counter, the lineage read and the findings, none of which a
# type-agnostic mint can do. Two writers for one lifecycle fact is rule 7's
# divergence at its most expensive (40b13b5b) -- the shape pipelines already have,
# where e337f1dd.py hand-writes activation frontmatter as an f-string. The leg
# still exists so the record shape has one authored home; only this door is shut.
_SYSTEM_ONLY_TYPES = {
    "activation": "python3 vault/tools/tropo-activate.py --agent <slug> --authorized-by <principal>",
}
_MANIFEST_SCHEMA_VERSION = 1
_REQUIRED_MANIFEST_FIELDS = (
    "studio_id", "mint_prefix", "created", "minted_by", "hq_registered", "schema_version",
    "entity_name",
)
# d89b5da3 §"Open option": tropo- is a reserved namespace for canonical OS substrate;
# a locally-minted studio must never accidentally claim it.
_RESERVED_MINT_PREFIXES = frozenset({"tropo"})

# Tests override this (see set_studio_root) so fixtures never touch the real studio's
# manifest. Mirrors the lib.tropo_git_history.set_repo_root pattern used elsewhere.
_STUDIO_ROOT_OVERRIDE: Path | None = None


def set_studio_root(path: Path | None) -> None:
    """Test seam: point studio-identity reads/writes at an isolated fixture root."""
    global _STUDIO_ROOT_OVERRIDE
    _STUDIO_ROOT_OVERRIDE = Path(path) if path is not None else None


def _effective_studio_root() -> Path:
    if _STUDIO_ROOT_OVERRIDE is not None:
        return _STUDIO_ROOT_OVERRIDE
    env = os.environ.get("TROPO_MINT_STUDIO_ROOT")
    if env:
        return Path(env).resolve()
    return VAULT_ROOT


class StudioIdentityError(RuntimeError):
    """A team-segment mint could not find a valid studio-identity manifest.

    Dev-spec 32067bea AC5 (non-negotiable): fail LOUD on missing/corrupt — never fall
    back to a silent bare or fabricated identity for a team-segment write, which would
    defeat the collision-safety the studio prefix exists to guarantee.
    """


def _studio_identity_path(root: Path | None = None) -> Path:
    return (root if root is not None else _effective_studio_root()) / STUDIO_IDENTITY_REL


def _parse_manifest_frontmatter(path: Path) -> dict:
    """Parse the manifest's YAML frontmatter with NO field-presence
    validation -- the shape-agnostic half of read_studio_identity, split out
    so a caller that needs to BACKFILL a missing field (mint_studio_identity,
    for a pre-5854773a manifest) can see what is actually on disk instead of
    being refused by the same strictness a reader-only caller correctly
    wants. Still raises StudioIdentityError on anything that isn't a
    parseable YAML mapping -- lenient on WHICH fields are present, never on
    whether the file is well-formed."""
    if not path.exists():
        raise StudioIdentityError(
            f"studio-identity manifest not found at {path} — a team-segment mint requires "
            f"a genesis identity first; run `tropo-mint-id --kind studio`."
        )
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise StudioIdentityError(f"studio-identity manifest at {path} could not be read: {e}") from e
    if not text.startswith("---"):
        raise StudioIdentityError(
            f"studio-identity manifest at {path} is corrupt: missing YAML frontmatter delimiter"
        )
    rest = text[3:]
    end_idx = rest.find("\n---")
    if end_idx == -1:
        raise StudioIdentityError(
            f"studio-identity manifest at {path} is corrupt: unterminated frontmatter block"
        )
    raw_fm = rest[:end_idx]
    try:
        data = yaml.safe_load(raw_fm)
    except yaml.YAMLError as e:
        raise StudioIdentityError(f"studio-identity manifest at {path} is corrupt: invalid YAML ({e})") from e
    if not isinstance(data, dict):
        raise StudioIdentityError(f"studio-identity manifest at {path} is corrupt: frontmatter is not a mapping")
    return data


def _validate_manifest_fields(path: Path, data: dict) -> None:
    missing = [f for f in _REQUIRED_MANIFEST_FIELDS if f not in data]
    if missing:
        raise StudioIdentityError(
            f"studio-identity manifest at {path} is corrupt: missing field(s) {missing}"
        )
    if not gp.is_governed_uid_shape(str(data["studio_id"])):
        raise StudioIdentityError(
            f"studio-identity manifest at {path} is corrupt: studio_id "
            f"{data['studio_id']!r} is not a governed lowercase hex UID "
            f"of an accepted width {sorted(gp.UID_SHAPES)}"
        )
    if not _MINT_PREFIX_SHAPE.match(str(data["mint_prefix"])):
        raise StudioIdentityError(
            f"studio-identity manifest at {path} is corrupt: mint_prefix {data['mint_prefix']!r} "
            f"is not 4-6 lowercase alphanumeric chars (d89b5da3 bound; the exactly-4-hex "
            f"requirement for COMPOSITE minting is enforced at the mint site, where it can "
            f"name the re-issue cure rather than call the manifest corrupt)"
        )


def read_studio_identity(root: Path | None = None) -> dict:
    """Read + structurally validate the studio-identity manifest.

    Raises StudioIdentityError (never returns a partial/fabricated dict) when the
    manifest is missing, unreadable, not valid YAML frontmatter, missing a required
    field, or carries a malformed studio_id/mint_prefix shape.
    """
    path = _studio_identity_path(root)
    data = _parse_manifest_frontmatter(path)
    _validate_manifest_fields(path, data)
    return data


def _generate_mint_prefix() -> str:
    """A short (4-6 char), lowercase-alnum studio prefix. d89b5da3: "short, stable" —
    bounded so it doesn't blow up human-navigation/parse cost the way a full 8-hex would.
    Collision-checked only against the reserved namespace (`tropo-`): a studio mints its
    own prefix exactly once at genesis, so there is no local peer set to check against;
    cross-Studio uniqueness is Federation Phase B (team-join N-member check), out of
    scope here per the dev-spec.

    Delegates to `_generate_short_code` (943bb220) — same shape contract `vault` now
    also uses; kept as its own named function since callers (this module's tests
    included) reference `_generate_mint_prefix` by name.

    Composite generations use exactly 4 hex characters for the issued prefix,
    independent of the current local random width. The short-code alphanumeric
    bound remains available only for legacy flat-hex generation.
    """
    if gp.mint_is_composite():
        for _attempt in range(64):
            candidate = secrets.token_hex(gp.COMPOSITE_PREFIX_HEX_LEN // 2)
            if candidate not in _RESERVED_MINT_PREFIXES:
                return candidate
        raise RuntimeError("composite-prefix collision storm — could not generate in 64 tries")
    return _generate_short_code(set())


def _generate_short_code(existing: set[str]) -> str:
    """A short (4-6 char), lowercase-alnum registered code — the shape ADR-050 Decision 3
    names for BOTH `studio` and `vault` kinds ("vault/studio = short registered code"),
    distinct from file/agent's flat 8-hex. Shared shape-generation helper: `studio`'s
    mint_prefix and `vault`'s code are minted independently (no shared state) but must
    never collide with EACH OTHER or the reserved `tropo-` namespace, since a federated
    identifier may compose both (e.g. `<studio_prefix>-<vault_code>-<8hex>`).

    `existing` is the caller-supplied exclusion set (e.g. this studio's own mint_prefix,
    plus any extra_existing codes already minted this session) — this helper has no
    disk-scan of its own; callers assemble `existing` per their own collision domain.
    """
    for _attempt in range(64):
        candidate = secrets.token_hex(3)[:5]
        if candidate not in _RESERVED_MINT_PREFIXES and candidate not in existing:
            return candidate
    raise RuntimeError("short-code collision storm — could not generate in 64 tries")


def _default_entity_name(root: Path | None) -> str:
    """entity_name's silent default at genesis (5854773a AC3, Mike-ruled): the
    folder name. The concierge asks once, post-greeting, and amends it through
    `set_entity_name` — this default is never itself a user-facing prompt."""
    base = root if root is not None else _effective_studio_root()
    return Path(base).resolve().name


def _write_manifest(path: Path, data: dict) -> None:
    fm_text = yaml.safe_dump(data, sort_keys=False, default_flow_style=False)
    body = (
        "\n# Studio Identity\n\n"
        "Self-sovereign studio-identity manifest — mints locally at genesis, no HQ call\n"
        "(dev-spec [32067bea], Federation Phase A; composes [ADR-050](../../vault/files/cb0f8e46.md)).\n"
        "`mint_prefix` is stable once set and never silently regenerated. Since the\n"
        "composite flip (3d430852 Stage B, 2026-08-31) every new governed mint reads it\n"
        "and mints `<mint_prefix><8-hex-local>` — 12 flat hex, NO separator (the hyphen\n"
        "was ruled a wasted byte); the legacy team/private segment split retired with\n"
        "the hyphen, and a mint with no manifest refuses rather than self-assigning a\n"
        "prefix. `hq_registered: false` — HQ Studio Registration is an optional later\n"
        "overlay on top of this primitive, never a prerequisite.\n\n"
        "`entity_name` is the studio's human-readable name, beside the uid, never inside\n"
        "any identifier (5854773a, entity-reference doctrine 7191d685). Silently defaulted\n"
        "to the folder name at genesis; amend it with `tropo-mint-id --set-entity-name\n"
        "\"Name\"` — the setter never regenerates `studio_id` or `mint_prefix`.\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{fm_text}---\n{body}", encoding="utf-8")


def mint_studio_identity(
    root: Path | None = None,
    minted_by: str = "tropo-mint-id",
    entity_name: str | None = None,
    reissue_legacy_prefix: bool = False,
) -> dict:
    """The genesis gesture (dev-spec 32067bea + 5854773a): self-sovereign, mints
    locally, no HQ call.

    Idempotent on the IDENTITY fields — if a manifest already exists, studio_id
    and mint_prefix are read + returned UNCHANGED (never silently regenerated).
    Only the first call on a fresh studio actually mints those. `entity_name`
    is per-artifact idempotent on its OWN narrower rule: a manifest already
    carrying one is left alone (the setter is the sanctioned way to amend it);
    a pre-entity_name-field manifest (minted before 5854773a) is BACKFILLED
    with the silent default in place, matching this spec's per-artifact-gate
    philosophy — an existing studio gains exactly the missing artifact, never
    a second copy.

    `reissue_legacy_prefix` (f015a9264ebf) is the one exception to "never
    regenerated", and it lives HERE so prefix generation keeps a single
    writer: an existing manifest whose prefix predates the composite flip
    gets a fresh one from the same generator, `studio_id` untouched, the old
    prefix kept as `legacy_mint_prefix`. Use `reissue_legacy_mint_prefix`.
    """
    path = _studio_identity_path(root)
    data = _parse_manifest_frontmatter(path) if path.exists() else None
    legacy = (
        data is not None and reissue_legacy_prefix and gp.mint_is_composite()
        and not gp.is_composite_mint_prefix(str(data.get("mint_prefix", "")))
    )
    mint_prefix = _generate_mint_prefix() if data is None or legacy else None
    if data is not None:
        # Lenient parse, not read_studio_identity: a pre-5854773a manifest
        # legitimately lacks entity_name, and the strict reader would refuse
        # it before this function ever got the chance to backfill it.
        changed = False
        if "entity_name" not in data or not data["entity_name"]:
            data["entity_name"] = entity_name or _default_entity_name(root)
            changed = True
        if legacy:
            data["legacy_mint_prefix"] = str(data["mint_prefix"])
            data["mint_prefix"] = mint_prefix
            data["prefix_reissued"] = _utc_today().isoformat()
            changed = True
        if changed:
            _write_manifest(path, data)
        # Final shape must still be valid -- backfilling a missing name must
        # never mask an ACTUALLY corrupt manifest (bad studio_id/mint_prefix
        # shape, for instance); re-validate the full record before handing
        # it back.
        _validate_manifest_fields(path, data)
        return data
    # Genesis follows the same composite policy as file/agent minting.
    # A pre-composite generation retains its original flat-hex shape.
    if gp.mint_is_composite():
        studio_id = gp.composite_uid(mint_prefix)
    else:
        studio_id = secrets.token_hex(gp.MINT_HEX_LEN // 2)
    data = {
        "studio_id": studio_id,
        "mint_prefix": mint_prefix,
        "created": _utc_today().isoformat(),
        "minted_by": minted_by,
        "hq_registered": False,
        "schema_version": _MANIFEST_SCHEMA_VERSION,
        "entity_name": entity_name or _default_entity_name(root),
    }
    _write_manifest(path, data)
    return data


def reissue_legacy_mint_prefix(root: Path | None = None) -> tuple[dict, bool]:
    """Give a pre-composite Studio the 4-hex prefix composite minting needs.

    A Studio born before the v1.94 composite flip carries a 4-6 char alnum
    `mint_prefix` (e.g. 'fe2a8'), and every composite mint refuses it. The
    refusal used to say "re-issue per 3d430852", but nothing issued one, so
    an upgraded Studio had no path forward (v1.96, found live on MindBridge
    by Vela V82). Fresh Studios get their prefix from the genesis writer;
    this asks that same writer for an existing Studio.

    `studio_id` is never touched: existing uids stay valid and only new
    mints carry the new prefix. The old prefix is kept as
    `legacy_mint_prefix` so the change is readable from the manifest, and
    one row is appended to `vault/updates/update-history.jsonl`, the
    customer's record of what upgrades did to their Studio.
    Idempotent: a manifest already carrying a composite prefix is returned
    unchanged with False. The rebuild's genesis leg calls this on every
    Studio, so an upgraded Studio needs no step of its own (f015a9264ebf)."""
    path = _studio_identity_path(root)
    if not path.exists():
        read_studio_identity(root)  # raises the not-found error; never mints here
    before = _parse_manifest_frontmatter(path)
    # The genesis writer, not the strict reader: a pre-v1.94 manifest also
    # predates entity_name (MindBridge's does), and genesis backfills it in
    # place. The strict reader refused exactly the Studios this exists for.
    data = mint_studio_identity(root=root, reissue_legacy_prefix=True)
    if data["mint_prefix"] == before.get("mint_prefix"):
        return data, False
    assert data["studio_id"] == before["studio_id"]
    studio = root if root is not None else _effective_studio_root()
    history = Path(studio) / "vault" / "updates" / "update-history.jsonl"
    history.parent.mkdir(parents=True, exist_ok=True)
    with history.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "event": "mint-prefix-reissued",
            "studio_id": data["studio_id"],
            "legacy_mint_prefix": data["legacy_mint_prefix"],
            "mint_prefix": data["mint_prefix"],
            "utc": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }) + "\n")
    return data, True


def set_entity_name(name: str, root: Path | None = None) -> dict:
    """The sanctioned setter (5854773a AC3): amend `entity_name` ONLY.
    `studio_id` and `mint_prefix` are untouched — idempotency here means
    "never regenerate the entity record uid," not "never write again."

    Raises StudioIdentityError if no manifest exists yet (a name cannot be
    set before genesis) and ValueError if `name` embeds what looks like a
    uid (7191d685: no identifier ever embeds the name).
    """
    if not name or not name.strip():
        raise ValueError("entity_name must be a non-empty string")
    if gp.is_governed_uid_shape(name.strip()):
        raise ValueError(
            f"entity_name {name!r} looks like a bare hex uid, not a human name — "
            f"7191d685: names and uids never substitute for one another"
        )
    path = _studio_identity_path(root)
    data = read_studio_identity(root)  # raises StudioIdentityError if absent/corrupt
    before_id, before_prefix = data["studio_id"], data["mint_prefix"]
    data["entity_name"] = name.strip()
    _write_manifest(path, data)
    assert data["studio_id"] == before_id and data["mint_prefix"] == before_prefix
    return data


def load_existing_uids(studio_root: Path | None = None) -> set[str]:
    """Every UID currently in use — the index + the governed-file filenames.

    These are the two places a governed UID lives; the registries derive from the index.

    `studio_root` is the ROOT-PARAMETERIZATION SEAM named by dev-spec 3d430852 AC6.
    Omitted, it reads this module's import-time constants, which is what every existing
    caller does and what the production path wants. Supplied, every surface resolves
    under that root instead -- which is the only way to unit-test collision safety
    against planted, UNINDEXED fixtures. Without it the sole way to exercise this
    function was to patch it out entirely, and a function nobody can run against a
    fixture is a function whose collision safety is asserted rather than proven.

    SLUG-NAMED FILES COUNT, and before v1.94 they did not. The filename scan matched
    only a bare `<uid>.md` stem, so `operating-agreement-public-edition-f0155ddd04f7.md`
    claimed `f0155ddd04f7` and this function could not see it. An unindexed slug-named
    file was therefore invisible to collision checking, and the mint could re-issue a
    uid that file already held -- two bodies, one identity, discovered later by whoever
    read the wrong one. Resolution goes through `parse_anchored_uid`, the same resolver
    the writer and the rebuild use, rather than a second filename parser here: one fact,
    one home. THE NAME PROPOSES, THE FRONTMATTER DECIDES -- for collision purposes the
    proposal is enough, because a uid a filename merely CLAIMS is still a uid this mint
    must not hand out.
    """
    if studio_root is None:
        index, archive_index, files_dir = INDEX, ARCHIVE_INDEX, VAULT_FILES
    else:
        root = Path(studio_root)
        index = root / "vault" / "00-index.jsonl"
        archive_index = root / "vault" / "00-archive-index.jsonl"
        files_dir = root / "vault" / "files"

    uids: set[str] = set()
    # ADR-047 Layer 1: archived/superseded UIDs remain permanently in use.
    # Mint collision checks therefore opt into both disposable surfaces.
    for index_path in (index, archive_index):
        if not index_path.exists():
            continue
        for line in index_path.read_text(encoding="utf-8").splitlines():
            m = _INDEX_UID.search(line)
            if m:
                uids.add(m.group(1).lower())
    if files_dir.is_dir():
        for f in files_dir.glob("*.md"):
            parsed = gp.parse_anchored_uid(f.name)
            if parsed is not None:
                uids.add(parsed[1])
    return uids


def mint(count: int = 1, prefix: str = "", kind: str = "file",
          extra_existing: set[str] | None = None, segment: str = "private",
          studio_root: Path | None = None, minted_by: str = "tropo-mint-id") -> list[str]:
    """Return `count` fresh identifiers, each guaranteed not to collide with any in use.

    S8 (v1.80): optional `prefix` seam. When prefix is non-empty the returned token is
    ``{prefix}-{8hex}`` — a namespaced identifier for federation / vault-identity use. The
    8-hex portion still collides-checks against the in-use set (prefix is not part of
    the index scan, so the check is conservative and always safe). Grain-neutral by
    design: the seam does not care whether the prefix names a studio or a vault.

    v2.0 (796d9330 / ADR-050): `kind` types the identifier per Decision 3. `file`/`agent`
    mint the same flat-8-hex shape (identifier != identity — "agent" is a handle, not the
    governed entity). `vault`/`event` are declared in the contract but raise
    NotImplementedError — built when their consumers exist (Decision 4c/4d), never
    speculatively.

    v2.1 (32067bea, Federation Phase A): `kind="studio"` is the idempotent GENESIS
    writer — mints (or, on re-run, simply reads) the self-sovereign studio-identity
    manifest and returns `[studio_id]`. It ignores `segment`/`extra_existing` (there is
    exactly one studio identity) and rejects an explicit `prefix` (the mint_prefix is
    generated at genesis, not caller-supplied).

    v2.2 (943bb220, vault.capsule forge): `kind="vault"` mints `count` FRESH short
    registered codes (4-6 lowercase alnum — ADR-050 Decision 3's "vault/studio" shape,
    NOT the flat-8-hex file/agent shape). Unlike `studio`, this is not a once-per-studio
    genesis writer: every call mints anew (no manifest file is read or written here —
    the per-vault-root manifest write is Fork 2, a named downstream dependency). Each
    code is checked against `extra_existing` AND, if this studio already has a
    studio-identity manifest, against that studio's own `mint_prefix` (so a composed
    `<studio_prefix>-<vault_code>` federated identifier can never self-collide).
    Rejects an explicit `prefix` (a vault code is generated fresh, not caller-supplied)
    and ignores `segment` (vault codes have their own collision domain, not
    private/team-segment file/agent namespacing).

    `segment` is now segment-aware for `file`/`agent` mints: `"team"` reads the
    studio-identity manifest and mints `<mint_prefix>-<8hex>` (fails LOUD via
    StudioIdentityError if the manifest is missing/corrupt — AC5 of 32067bea); the
    default `"private"` stays bare 8-hex, identical to pre-32067bea behavior. An
    explicit `prefix` and `segment="team"` together is rejected — the manifest is the
    only source of a team-segment prefix, not a caller-supplied override.

    `extra_existing`: an optional caller-supplied set of already-minted-but-not-yet-
    written-to-disk UIDs to also treat as taken (for the 3 partial-duplicator callers'
    session-accumulated sets — 40b2f455/9e7003b1/e337f1dd) — merged with the disk scan,
    never replacing it.

    `studio_root`: test seam — overrides where the studio-identity manifest is read
    from/written to for this call only (production callers never pass this; it defaults
    to the real studio root / the `set_studio_root` override).
    """
    if kind not in VALID_KINDS:
        raise ValueError(f"unknown kind {kind!r}; must be one of {VALID_KINDS}")
    if kind not in _IMPLEMENTED_KINDS:
        raise NotImplementedError(
            f"kind={kind!r} is declared in the ADR-050 contract but not yet built — "
            f"built when its consumer exists (ADR-050 cb0f8e46 Decision 4c/4d), never speculatively."
        )
    if kind == "studio":
        if count != 1:
            raise ValueError("kind='studio' mints exactly one identity per call (count must be 1)")
        if prefix:
            raise ValueError(
                "kind='studio' does not accept an explicit prefix — mint_prefix is generated "
                "at genesis and stable thereafter; pass nothing and re-run to read it back."
            )
        identity = mint_studio_identity(root=studio_root, minted_by=minted_by)
        return [identity["studio_id"]]
    if kind == "vault":
        if prefix:
            raise ValueError(
                "kind='vault' does not accept an explicit prefix — the vault code is "
                "generated fresh each mint, like kind='studio''s mint_prefix."
            )
        if count < 1:
            raise ValueError("count must be >= 1")
        existing_codes: set[str] = set(extra_existing) if extra_existing else set()
        try:
            existing_codes.add(read_studio_identity(root=studio_root)["mint_prefix"])
        except StudioIdentityError:
            pass  # no studio-identity manifest yet — nothing to disjoint-check against
        out_codes: list[str] = []
        for _ in range(count):
            code = _generate_short_code(existing_codes)
            existing_codes.add(code)
            out_codes.append(code)
        return out_codes
    if segment not in ("private", "team"):
        raise ValueError(f"unknown segment {segment!r}; must be 'private' or 'team'")
    # Every composite generation reads its issued namespace from the manifest.
    # A width change must never bypass that read or revive the retired prefix
    # and team seams; those would assign identity in an unissued namespace.
    composite_prefix = None
    if gp.mint_is_composite():
        if segment == "team":
            raise ValueError(
                "segment='team' is PARKED at the Stage B flip (3d430852): the "
                "hyphenated <mint_prefix>-<hex> identifier retired — every new "
                "bare mint is composite and carries the studio prefix already.")
        if prefix:
            raise ValueError(
                "--prefix is PARKED at the Stage B flip (3d430852): the S8 "
                "[studio]-[random] seam (d89b5da3) retired with the hyphen, and "
                "every bare mint already carries this studio's issued namespace. "
                "An explicit foreign prefix would mint identity in a space this "
                "studio cannot assign — the issued-prefix ruling forbids "
                "self-assigned prefixes, including other studios'.")
        identity = read_studio_identity(root=studio_root)  # LOUD on missing/corrupt
        composite_prefix = str(identity["mint_prefix"])
        if not gp.is_composite_mint_prefix(composite_prefix):
            raise StudioIdentityError(
                f"studio-identity manifest at {STUDIO_IDENTITY_REL} carries "
                f"mint_prefix {composite_prefix!r} — not the 4-hex composite "
                "prefix shape (issued prefix + local hex, no separator). The manifest "
                "predates the flip; re-issue it with `python3 vault/tools/tropo-mint-id.py "
                "--reissue-legacy-prefix` (studio_id and existing uids are unchanged)."
            )
    effective_prefix = prefix
    if segment == "team":
        if prefix:
            raise ValueError(
                "segment='team' derives its prefix from the studio-identity manifest — "
                "do not also pass an explicit prefix."
            )
        identity = read_studio_identity(root=studio_root)  # fails LOUD on missing/corrupt (AC5)
        effective_prefix = identity["mint_prefix"]
    if count < 1:
        raise ValueError("count must be >= 1")
    existing = load_existing_uids(studio_root=studio_root)
    if extra_existing:
        existing = existing | set(extra_existing)
    out: list[str] = []
    for _ in range(count):
        for _attempt in range(64):
            if composite_prefix is not None:
                candidate = gp.composite_uid(composite_prefix)
            else:
                # Stage A: bare generation length from the AUTHORITY constant —
                # never a local literal (AC2's chokepoint checker scopes this,
                # the canonical minter's own site).
                candidate = secrets.token_hex(gp.MINT_HEX_LEN // 2)
            if candidate not in existing and not gp.loads_as_number(candidate):
                existing.add(candidate)
                out.append(f"{effective_prefix}-{candidate}" if effective_prefix else candidate)
                break
        else:
            raise RuntimeError("UID collision storm — could not mint a free uid in 64 tries")
    return out


def _derived_uid_present(root: Path, uid: str) -> bool:
    for path in (
        root / "vault" / "00-index.jsonl",
        root / "vault" / "00-archive-index.jsonl",
    ):
        if not path.is_file():
            continue
        try:
            for raw in path.read_text(encoding="utf-8").splitlines():
                if not raw.strip():
                    continue
                row = json.loads(raw)
                if isinstance(row, dict) and row.get("uid") == uid:
                    return True
        except (OSError, UnicodeError, json.JSONDecodeError):
            return True
    sqlite_path = root / "vault" / "00-index.sqlite"
    if sqlite_path.is_file():
        try:
            with sqlite3.connect(str(sqlite_path)) as conn:
                if conn.execute(
                    "SELECT 1 FROM entries WHERE uid = ? LIMIT 1", (uid,)
                ).fetchone():
                    return True
        except sqlite3.Error:
            return True
    return False


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        tmp_path.unlink(missing_ok=True)


def _verify_minted_index_row(
    root: Path,
    uid: str,
    out_path: Path,
    type_name: str,
) -> None:
    """Require the minted identity on both current index surfaces.

    A zero freshen exit is necessary but not sufficient: the birth gesture may
    report success only when the exact UID/path/type identity is visible in the
    current JSONL projection and SQLite row.
    """
    try:
        expected_path = out_path.relative_to(root).as_posix()
    except ValueError as exc:
        raise RuntimeError(f"minted path {out_path} escapes studio root {root}") from exc

    current_path = root / "vault" / "00-index.jsonl"
    if not current_path.is_file():
        raise RuntimeError(f"current JSONL index is missing at {current_path}")
    jsonl_matches: list[dict] = []
    try:
        for line_number, raw in enumerate(
            current_path.read_text(encoding="utf-8").splitlines(), 1
        ):
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    f"current JSONL index has invalid JSON on line {line_number}"
                ) from exc
            if isinstance(row, dict) and row.get("uid") == uid:
                jsonl_matches.append(row)
    except OSError as exc:
        raise RuntimeError(f"current JSONL index cannot be read: {exc}") from exc

    if len(jsonl_matches) != 1:
        raise RuntimeError(
            f"current JSONL index has {len(jsonl_matches)} rows for minted UID {uid}; "
            "expected exactly one"
        )
    expected_identity = {
        "uid": uid,
        "path": expected_path,
        "type": type_name,
    }
    jsonl_identity = {
        field: jsonl_matches[0].get(field) for field in expected_identity
    }
    if jsonl_identity != expected_identity:
        raise RuntimeError(
            f"current JSONL identity {jsonl_identity!r} does not match "
            f"{expected_identity!r}"
        )

    sqlite_path = root / "vault" / "00-index.sqlite"
    if not sqlite_path.is_file():
        raise RuntimeError(f"SQLite index is missing at {sqlite_path}")
    try:
        with sqlite3.connect(str(sqlite_path)) as conn:
            sqlite_row = conn.execute(
                "SELECT fm_json FROM entries WHERE uid = ?",
                (uid,),
            ).fetchone()
    except sqlite3.Error as exc:
        raise RuntimeError(f"SQLite index lookup failed: {exc}") from exc
    if sqlite_row is None:
        raise RuntimeError(f"SQLite index has no row for minted UID {uid}")
    try:
        sqlite_record = json.loads(sqlite_row[0])
    except (TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"SQLite fm_json for minted UID {uid} is invalid") from exc
    sqlite_identity = {
        field: sqlite_record.get(field) for field in expected_identity
    }
    if sqlite_identity != expected_identity:
        raise RuntimeError(
            f"SQLite identity {sqlite_identity!r} does not match "
            f"{expected_identity!r}"
        )


def _registered_agent_generation(
    root: Path, author: str
) -> tuple[str, str] | None:
    """Resolve a registered agent-generation author to (agent slug, generation)."""
    registry_rel = Path(".tropo-studio/registries/agent-registry.yaml")
    registry = root / registry_rel
    if not registry.exists() and not registry.is_symlink():
        return None
    try:
        registry = template_leg._strict_regular_file(
            root, registry_rel, "agent registry"
        )
        value = yaml.safe_load(registry.read_text(encoding="utf-8"))
    except (
        OSError,
        UnicodeError,
        yaml.YAMLError,
        template_leg.TemplateLegError,
    ) as exc:
        raise RuntimeError(f"agent registry cannot be read for mint provenance: {exc}") from exc
    # f0153318824f: an upgrade leaves the registry as the owner has it, so the older sections may still hold the rows.
    sections = [value.get(name) for name in ("agents", "user_agents", "system_agents")] if isinstance(value, dict) else []
    sections = [section for section in sections if isinstance(section, dict)]
    if not sections:
        raise RuntimeError("agent registry has no agents mapping for mint provenance")
    lowered = author.casefold()
    for row in (row for section in sections for row in section.values()):
        if not isinstance(row, dict) or row.get("type") != "agent":
            continue
        name = str(row.get("name") or "").strip()
        prefix = str(
            row.get("generation-prefix") or row.get("generation_prefix") or ""
        ).strip()
        if not name or not prefix:
            continue
        slug = re.sub(r"[^a-z0-9.]+", "-", name.casefold()).strip("-")
        match = re.fullmatch(
            rf"{re.escape(slug)}-{re.escape(prefix.casefold())}(\d+)",
            lowered,
        )
        if match:
            return slug, f"{prefix}{match.group(1)}"

        # THE LINEAGE IS THE SECOND AND AUTHORITATIVE ATTEMPT. The registry
        # prefix above is a hint; when it disagrees with what `born` actually
        # wrote, the birth record wins. Without this, an agent registered with
        # any prefix `born` does not issue could never mint -- and `born`
        # defaults to 'G' without ever consulting the registry.
        for gen in _lineage_generations(root, slug):
            if lowered == f"{slug}-{gen}".casefold():
                return slug, gen
    return None


def _current_index_rows(root: Path) -> list[dict]:
    """Every row of the CURRENT index. Archive is deliberately excluded: an
    archived record must never become a live grounding target."""
    rel = Path("vault/00-index.jsonl")
    path = root / rel
    if not path.exists() and not path.is_symlink():
        return []
    try:
        path = template_leg._strict_regular_file(root, rel, "vault index")
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError, template_leg.TemplateLegError):
        return []
    rows: list[dict] = []
    for raw in lines:
        if not raw.strip():
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


_TERMINAL_GROUNDING_STATES = {"archived", "retired", "deprecated", "cancelled"}


def _resolve_inbox_project(root: Path) -> tuple[str | None, str | None]:
    """Resolve the default `member_of` grounding from the live vault-entity's
    declared `inbox_project`. Returns (uid, refusal_reason); exactly one is set.

    WHY THIS EXISTS (v1.93, argus-a161, metis-ruled). The four mintable
    templates each hardcoded a grounding UID. A hardcoded UID is derived data
    stored in a file: correct in the studio it was written for and wrong
    everywhere else. In a customer's box it named a project in a vault-node
    their records can never belong to, so the box's own mint emitted work its
    own validator rejected. The vault-entity already DECLARES its inbox project
    -- `inbox_project:` -- and until this function nothing read that field.
    This is its first reader.

    EVERY REFUSAL BELOW MUST NAME A REMEDY THAT ACTUALLY CLEARS. That is a
    release-owner acceptance criterion, not a style note: the walk's first
    cycle-blocker was a refusal whose prescribed remedy could not clear it, and
    it was ruled that it "does not get a sibling"."""
    rows = _current_index_rows(root)
    if not rows:
        return None, (
            "the current index is missing or empty, so no vault-entity can be "
            "resolved -- run a read-only `python3 vault/tools/tropo-rebuild-index.py` preview, "
            "adjudicate any purge candidates, then run the reviewed rebuild with --apply, "
            "which builds the index and, in a fresh Studio, mints your vault-entity "
            "and its inbox project."
        )

    entities = [
        r for r in rows
        if r.get("type") == "entity"
        and r.get("subtype") == "vault-entity"
        and str(r.get("state") or "active").lower() not in _TERMINAL_GROUNDING_STATES
    ]
    if not entities:
        return None, (
            "no live vault-entity exists in this Studio, so there is nothing to "
            "ground new work in -- run a read-only `python3 vault/tools/tropo-rebuild-index.py` "
            "preview and adjudicate any purge candidates before --apply, which mints "
            "one in a fresh Studio."
        )

    # DETERMINISTIC PICK (metis-g114-endorsed). A Studio may carry the SHIPPED
    # template vault-entity (extraction_scope: ship) alongside its own. The
    # Studio's own entity is the grounding authority; the shipped one is a
    # sample. Prefer non-ship; fall back to the whole set; tie-break by uid so
    # the answer never depends on index ordering. If still ambiguous, REFUSE --
    # guessing which vault a record belongs to is exactly the class of silent
    # wrongness this cure exists to remove.
    own = [r for r in entities if str(r.get("extraction_scope") or "") != "ship"]
    candidates = own or entities
    candidates = sorted(candidates, key=lambda r: str(r.get("uid") or ""))
    if len(candidates) > 1:
        names = ", ".join(str(r.get("uid")) for r in candidates)
        return None, (
            f"this Studio has {len(candidates)} live vault-entities ({names}) and "
            f"no single grounding authority, so the owning vault is ambiguous -- "
            f"pass the project explicitly by editing `member_of` in the minted "
            f"file, or retire the vault-entities you no longer use so exactly one "
            f"remains."
        )

    entity = candidates[0]
    inbox = entity.get("inbox_project")
    if not inbox:
        return None, (
            f"vault-entity {entity.get('uid')} declares no `inbox_project:`, so "
            f"there is no default grounding to fall back to -- add "
            f"`inbox_project: <project-uid>` to vault/files/{entity.get('uid')}.md "
            f"naming a live `type: project` in this Studio, then re-run."
        )

    inbox = str(inbox)
    by_uid = {str(r.get("uid")): r for r in rows if r.get("uid")}
    target = by_uid.get(inbox)
    if target is None:
        return None, (
            f"vault-entity {entity.get('uid')} declares `inbox_project: {inbox}`, "
            f"but that UID is not in the current index -- it was archived or "
            f"removed. Repoint `inbox_project:` in "
            f"vault/files/{entity.get('uid')}.md at a live `type: project`, then "
            f"re-run. (This exact defect was live in the Studio itself and "
            f"was found by the first reader of the field.)"
        )
    if target.get("type") != "project":
        return None, (
            f"vault-entity {entity.get('uid')} declares `inbox_project: {inbox}`, "
            f"but that record is `type: {target.get('type')}`, not a project -- "
            f"repoint `inbox_project:` at a live `type: project`, then re-run."
        )
    if str(target.get("state") or "active").lower() in _TERMINAL_GROUNDING_STATES:
        return None, (
            f"vault-entity {entity.get('uid')} declares `inbox_project: {inbox}`, "
            f"but that project is `state: {target.get('state')}` -- terminal "
            f"records cannot ground live work. Repoint `inbox_project:` in "
            f"vault/files/{entity.get('uid')}.md at a live project, then re-run."
        )
    return inbox, None


_MEMBER_OF_LINE = re.compile(
    r'^(?P<indent>\s*-\s*)(?P<quote>["\']?)(?P<uid>[0-9a-f]{8}(?:[0-9a-f]{4})?)(?P=quote)(?P<rest>.*)$'
)  # accepts-both (step 6): member_of lines may cite composite uids


def _ground_member_of(root: Path, instance_text: str) -> str:
    """Replace a stamped instance's PRIMARY `member_of` grounding when the
    template's declared default does not resolve live in THIS Studio.

    THE RULE, one sentence, applied identically to all four mintable templates:
    KEEP the template's declared default if it resolves to a live project HERE;
    otherwise fall back to the vault-entity's own `inbox_project`.

    Why not simply force every type to the inbox: the defaults do not all mean
    the same thing. task / note / design-brief default to the Studio inbox --
    an explicit D7 fallback. dev-spec defaults to the dev-pipeline root, which
    is a real semantic home, not a fallback. Flattening dev-specs into the
    inbox would fix a customer's grounding by corrupting our own taxonomy. The
    keep-if-live rule preserves every template's meaning in the Studio it was
    written for and still cures the box a stranger downloads, where none of
    those vendor UIDs exist.

    Refusal, not silent success: if the default is dead AND no inbox can be
    resolved, RAISE. A mint that quietly grounds work somewhere unverified is
    the silent-wrong-success class this release exists to close."""
    rows = _current_index_rows(root)
    if not rows:
        # NO INDEX, SO NOTHING IS KNOWN. This function's job is to correct a
        # grounding it can prove wrong; with no index it can prove nothing, and
        # a refusal here would be an assertion about a Studio it cannot see.
        # Pass through untouched and let the pre-existing union-surface refusal
        # (which names `rebuild-index --apply`) own the uninitialised case.
        # Found by running the shipped suites: refusing here broke 6 tests whose
        # fixtures legitimately mint before an index exists.
        return instance_text

    lines = instance_text.splitlines(keepends=True)
    try:
        start = next(
            i for i, ln in enumerate(lines) if ln.rstrip("\n") == "member_of:"
        )
    except StopIteration:
        return instance_text  # type carries no member_of; nothing to ground

    for offset in range(start + 1, len(lines)):
        match = _MEMBER_OF_LINE.match(lines[offset].rstrip("\n"))
        if not match:
            break  # first non-entry line ends the sequence
        declared = match.group("uid")

        by_uid = {str(r.get("uid")): r for r in rows if r.get("uid")}
        target = by_uid.get(declared)
        live_here = (
            target is not None
            and target.get("type") == "project"
            and str(target.get("state") or "active").lower()
            not in _TERMINAL_GROUNDING_STATES
        )
        if live_here:
            return instance_text  # the declared default is correct HERE

        resolved, refusal = _resolve_inbox_project(root)
        if resolved is None:
            # WARN, NEVER BLOCK. This function's contract is to IMPROVE a
            # grounding it can prove wrong; it is not a gate. With no
            # resolvable replacement the honest act is to leave the template's
            # own declared default exactly as shipped -- which is today's
            # behaviour, so this can never be a regression -- and say loudly
            # why. Nothing is blinded: the D7 check still evaluates the result
            # on its own terms once federation re-arms it.
            # Learned by running the shipped suites rather than reasoning: a
            # hard refusal here blocked minting in every Studio that has an
            # index but no vault-entity yet, which is a legitimate early state.
            print(
                f"WARNING: this record keeps its template's default member_of "
                f"{declared}, which is NOT a live project in this Studio, "
                f"because no fallback could be resolved -- {refusal}",
                file=sys.stderr,
            )
            return instance_text
        lines[offset] = (
            f'{match.group("indent")}"{resolved}"'
            f'  # grounded at mint from the vault-entity\'s inbox_project'
            f' (template default {declared} is not live in this Studio)\n'
        )
        return "".join(lines)

    return instance_text


def _project_is_live_here(root: Path):
    """A predicate for `mint_fill`'s --member-of check: is this uid a live project in THIS Studio's index?

    The same test `_ground_member_of` applies to a template default, so the two cannot disagree about what live
    means. With no index nothing is known and nothing can be refused: None, and the shape check alone applies."""
    rows = _current_index_rows(root)
    if not rows:
        return None
    by_uid = {str(r.get("uid")): r for r in rows if r.get("uid")}

    def live(uid: str) -> bool:
        target = by_uid.get(uid)
        return (
            target is not None
            and target.get("type") == "project"
            and str(target.get("state") or "active").lower() not in _TERMINAL_GROUNDING_STATES
        )
    return live


def _indexed_activation_row(root: Path, activation_uid: str) -> dict:
    """Resolve one activation from exactly one current/archive index row."""
    matches: list[dict] = []
    for rel in (
        Path("vault/00-index.jsonl"),
        Path("vault/00-archive-index.jsonl"),
    ):
        path = root / rel
        if not path.exists() and not path.is_symlink():
            continue
        try:
            path = template_leg._strict_regular_file(root, rel, "vault index")
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError, template_leg.TemplateLegError) as exc:
            raise ValueError(
                f"cannot verify activation provenance against {rel}: {exc}"
            ) from exc
        for line_number, raw in enumerate(lines, 1):
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"cannot verify activation provenance: {rel} line "
                    f"{line_number} is invalid JSON"
                ) from exc
            if isinstance(row, dict) and row.get("uid") == activation_uid:
                matches.append(row)
    if len(matches) != 1:
        raise ValueError(
            f"activation provenance {activation_uid} must resolve to exactly one "
            f"current/archive index row; found {len(matches)}"
        )
    return matches[0]


def _lineage_records_birth(root: Path, agent: str, generation: str) -> bool:
    """True when ``agents/<agent>/lineage.jsonl`` records a birth for this generation.

    THE GATE'S QUESTION IS "IS THIS A REAL GENERATION OF A REAL AGENT", AND THE
    LINEAGE FILE IS NOW THE ONLY THING THAT ANSWERS IT.

    Until 2026-08-06 the only accepted proof was a ``type: activation`` entry.
    ``tropo-lineage.py`` then became the lifecycle and deliberately stopped
    creating those entries -- it touches no index, no mint, no card and no
    registry, because every birth this studio ever refused was refused by one
    of them. The proof this gate demanded became a record nothing produces, so
    the gate refused *every agent the lifecycle makes*: metis-g103, vela-v72,
    talos-t39 and orpheus-o35 all verified refused, and the predecessor's card
    is not a workaround because the generations do not match. Agents were
    hand-authoring governed artifacts around the tool, which is how a typed
    artifact drifts from its capsule (metis-g103, finding ea38581b -- itself
    hand-authored around this very refusal).

    Lineage cannot go stale against the lifecycle the way an activation entry
    did: the lifecycle is the only writer of this file. A malformed line
    elsewhere is skipped rather than fatal -- unlike ``tropo-lineage.py born``
    we are only asking whether a birth is recorded, never inventing a number
    from a file we cannot read, so a damaged unrelated line must not block a
    generation whose own birth line is perfectly readable.
    """
    rel = Path("agents") / agent / "lineage.jsonl"
    try:
        path = template_leg._strict_regular_file(root, rel, "agent lineage")
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError, template_leg.TemplateLegError):
        return False
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if (
            isinstance(row, dict)
            and row.get("t") == "born"
            and str(row.get("gen") or "").casefold() == generation.casefold()
        ):
            return True
    return False


def _lineage_generations(root: Path, agent: str) -> list[str]:
    """Every generation label this agent's lineage actually records a birth for.

    THE BIRTH RECORD IS THE TRUTH. `tropo-lineage.py born` writes this file and
    NEVER READS THE REGISTRY -- it defaults to prefix 'G' (its own --prefix
    default) regardless of what the registry says. So the registry's
    `generation-prefix` is display metadata, not the source of a generation
    label, and deriving the expected label from it produced two unreconciled
    writers feeding one exact-equality reader.

    Failure shape that ruling killed (v1.93 cold-boot walk, Alex Chen persona):
    the mint refuses with "no birth recorded ... be born with tropo-lineage.py
    born"; `born` exits 0 and writes G1; the mint throws the IDENTICAL error.
    The remedy the error prescribes does not clear the error. Scope was every
    agent whose registry row carries a non-G prefix -- this studio ships S, J
    and V today. The walker escaped only by reading this file's source.

    Metis-g113 ruled the cure at the READER rather than at either writer:
    resolve the label from the lineage, and let the registry describe rather
    than decide.
    """
    rel = Path("agents") / agent / "lineage.jsonl"
    try:
        path = template_leg._strict_regular_file(root, rel, "agent lineage")
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError, template_leg.TemplateLegError):
        return []
    out: list[str] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("t") == "born":
            gen = str(row.get("gen") or "").strip()
            if gen:
                out.append(gen)
    return out


def _lineage_retired_generations(root: Path, agent: str) -> set[str]:
    """Casefolded generation labels this agent's lineage records a RETIREMENT for.

    NEVER POINT A USER AT A DEAD AGENT. The cure hint added alongside
    `_lineage_generations` read only `born` rows, so on a drifted agent whose
    newest generation had already been retired the refusal said "author as
    cosmo-C11" -- and following the tool's own advice minted a governed file
    attributed to a retired agent at exit 0. `tropo-lineage.py retire` writes
    `{"t": "retired", "gen": ...}`; a generation is dead once such a row
    exists, so the hint must consult these rows before it names anything.
    """
    rel = Path("agents") / agent / "lineage.jsonl"
    try:
        path = template_leg._strict_regular_file(root, rel, "agent lineage")
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError, template_leg.TemplateLegError):
        return set()
    out: set[str] = set()
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("t") == "retired":
            gen = str(row.get("gen") or "").strip()
            if gen:
                out.add(gen.casefold())
    return out


_GENERATION_LABEL = re.compile(r"([A-Za-z]+)(\d+)")


def _generation_sort_key(generation: str) -> tuple[int, str, int, str]:
    """Order generation labels by their NUMBER, not by their spelling.

    Plain `sorted()` put C10 and C11 ahead of C2, so the hint enumerated
    "C10, C11, C2 ... C9" and named C9 as the newest. Generation labels are an
    alpha prefix (A/G/V/T/O/C/S/J today) plus an integer, so split them and
    compare the integer as an integer. Labels that do not parse -- hand-edited
    or pre-lineage rows; `born` itself only ever writes prefix+integer -- sort
    FIRST, stably, rather than crashing the refusal that is trying to help. They
    sort first and not last so that the hint's "newest" pick (the last element)
    is always a well-formed generation when the lineage records any.
    """
    match = _GENERATION_LABEL.fullmatch(generation.strip())
    if match is None:
        return (0, "", 0, generation.casefold())
    return (1, match.group(1).casefold(), int(match.group(2)), generation.casefold())


def _resolve_activation_provenance(
    root: Path, author: str, activation_uid: str | None
) -> str | None:
    registered = _registered_agent_generation(root, author)
    if registered is None:
        return None
    agent, generation = registered
    if not activation_uid:
        # Lineage is the current proof. An explicit --activation-uid is still
        # honoured below, unchanged, so the 516 frozen activation entries and
        # any legacy caller keep working exactly as before.
        if _lineage_records_birth(root, agent, generation):
            return None
        # NAME THE TRUTH, NOT A REMEDY THAT DOES NOT CLEAR THE ERROR. This
        # refusal used to say only "be born with tropo-lineage.py born" -- and
        # `born` exits 0, writes its own generation, and the mint then throws
        # the IDENTICAL error, because the label was built from the registry's
        # generation-prefix while `born` never reads the registry. A cold-boot
        # walker burned twenty minutes in that loop and escaped only by reading
        # this file's source. The lineage knows the answer; say it.
        # A RETIRED GENERATION IS NOT A REMEDY. Name only generations that are
        # both recorded born and not since retired, ordered by their number
        # (C2 < C9 < C10), so the hint can never send a user to author as a
        # dead agent and can never call C9 the newest of eleven.
        _recorded = _lineage_generations(root, agent)
        _retired = _lineage_retired_generations(root, agent)
        _live = sorted(
            {g for g in _recorded if g.casefold() not in _retired},
            key=_generation_sort_key,
        )
        _born_command = (
            f"`python3 vault/tools/tropo-lineage.py born --agent {agent} "
            f"--by <principal> --model <sleeve>`"
        )
        if _live:
            _hint = (
                f"this agent's lineage records live generation(s) "
                f"{', '.join(_live)} -- author as {agent}-{_live[-1]}. The "
                f"registry's generation-prefix is display metadata; "
                f"`tropo-lineage.py born` never reads it, so the lineage is "
                f"the truth."
            )
        elif _recorded:
            _hint = (
                f"every generation in agents/{agent}/lineage.jsonl has been "
                f"retired, so there is no live generation to author as -- run "
                f"{_born_command}, then author with the generation it prints."
            )
        else:
            _hint = (
                f"agents/{agent}/lineage.jsonl records no birth at all -- run "
                f"{_born_command}, then author with the "
                f"generation it prints."
            )
        raise ValueError(
            f"author {author!r} is a registered agent-generation label with "
            f"no birth recorded in agents/{agent}/lineage.jsonl. {_hint} "
            "(Or provide --activation-uid / TROPO_ACTIVATION_UID for a "
            "pre-lineage generation.)"
        )
    if not gp.is_governed_uid_shape(activation_uid):
        raise ValueError(
            "activation provenance UID must be governed lowercase hex "
            f"of an accepted width {sorted(gp.UID_SHAPES)}")
    index_row = _indexed_activation_row(root, activation_uid)
    # The activation is found by uid, whatever it is called today (v1.106 item 7, task
    # f01566e2bc2a); the bare name stays the answer when the resolver finds nothing. Two
    # files claiming the uid refuse by name: a record is never stamped with provenance
    # read from a guessed file.
    rel = Path("vault/files") / f"{activation_uid}.md"
    try:
        found = gp.resolve_governed_path(activation_uid, root, home="vault/files")
    except gp.AmbiguousGovernedPath as exc:
        raise ValueError(f"activation provenance {activation_uid} not chosen: {exc}") from None
    except (gp.UnsafeGovernedPath, gp.FrontmatterTooLong):
        found = None
    if found is not None:
        rel = found.relative_to(Path(root).resolve())
    path = template_leg._strict_regular_file(
        root, rel, "activation provenance"
    )
    try:
        fm = template_leg._frontmatter_mapping(
            path.read_text(encoding="utf-8"), path
        )
    except (OSError, UnicodeError, template_leg.TemplateLegError) as exc:
        raise ValueError(f"activation provenance {activation_uid} is unreadable: {exc}") from exc
    expected = {
        "uid": activation_uid,
        "type": "activation",
        "agent": agent,
        "generation": generation,
    }
    source_actual = {field: str(fm.get(field) or "") for field in expected}
    indexed_actual = {
        field: str(index_row.get(field) or "") for field in expected
    }
    if source_actual != expected or indexed_actual != expected:
        raise ValueError(
            f"activation provenance {activation_uid} does not match author "
            f"{author!r}: expected {expected!r}, source {source_actual!r}, "
            f"index {indexed_actual!r}"
        )
    expected_path = rel.as_posix()
    if index_row.get("path") != expected_path:
        raise ValueError(
            f"activation provenance {activation_uid} is not indexed at its "
            f"canonical source {expected_path}"
        )
    source_status = str(fm.get("status") or "")
    index_status = str(index_row.get("status") or "")
    if source_status not in {"active", "retired"} or index_status != source_status:
        raise ValueError(
            f"activation provenance {activation_uid} must be active or retired "
            f"with matching source/index status; source={source_status!r}, "
            f"index={index_status!r}"
        )
    return activation_uid


def _validate_stamped_instance(
    text: str, *, uid: str, type_name: str, capsule_version: str
) -> None:
    try:
        fm = template_leg._frontmatter_mapping(text, Path(f"{uid}.md"))
    except template_leg.TemplateLegError as exc:
        raise ValueError(f"stamped instance is not valid YAML: {exc}") from exc
    expected = {
        "uid": uid,
        "type": type_name,
        "capsule_version": capsule_version,
    }
    actual = {field: fm.get(field) for field in expected}
    if actual != expected:
        raise ValueError(
            f"stamped instance identity mismatch: expected {expected!r}, "
            f"found {actual!r}"
        )
    stray = template_leg.find_stray_mint_tokens(text)
    if stray:
        raise ValueError(f"stamped instance retains mint token(s): {stray}")


def _scratch_output_dir(root: Path, requested: Path) -> Path:
    """Resolve a direct-write destination under an agent's approved workspace."""
    root = root.resolve(strict=True)
    candidate = requested if requested.is_absolute() else root / requested
    try:
        logical_rel = candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError("scratch output must stay inside the Studio root") from exc
    if ".." in logical_rel.parts:
        raise ValueError("scratch output path may not contain '..'")
    cursor = root
    for part in logical_rel.parts:
        cursor = cursor / part
        try:
            mode = cursor.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode):
            raise ValueError(f"scratch output path contains symlink {cursor}")
    resolved = candidate.resolve(strict=False)
    try:
        rel = resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("scratch output must stay inside the Studio root") from exc
    parts = rel.parts
    if (
        len(parts) < 4
        or parts[0] != "agents"
        or not parts[1]
        or parts[2:4] != (".tropo-capsule", "workspace")
    ):
        raise ValueError(
            "output_dir must be inside the explicit approved Studio scratch root "
            "agents/<agent>/.tropo-capsule/workspace"
        )
    return resolved


def _load_rebuild_index(root: Path):
    rel = Path("vault/tools/tropo-rebuild-index.py")
    try:
        script = template_leg._strict_regular_file(
            root, rel, "canonical multi-surface freshener"
        )
    except template_leg.TemplateLegError as exc:
        raise RuntimeError(
            f"canonical multi-surface freshener is missing or unsafe at "
            f"{root / rel}: {exc}"
        ) from exc
    module_name = f"_typed_mint_rebuild_{abs(hash(str(script.resolve())))}"
    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(module_name, script)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load canonical freshener from {script}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# The front door (f015219a69e7 AC5): --type capsule-definition scaffolds a draft
# capsule under the Studio's own prefix, never tropo-.
# ---------------------------------------------------------------------------

#: A Studio's capsule prefix: letters, digits and single hyphens, the start of a
#: filename <prefix>-<type>.capsule.md (and never a path).
_TYPE_PREFIX_SHAPE = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")


def _reserved_type_prefix(prefix: str) -> bool:
    """`tropo`, in any case, is Tropo's own prefix (Mike's upgrade rule, f015e1ba1832):
    a tropo-<type>.capsule.md is Tropo's file, and an upgrade overwrites it."""
    folded = prefix.casefold()
    return folded == "tropo" or folded.startswith("tropo-")


def studio_type_prefix(studio_root: Path | None = None, override: str | None = None) -> str:
    """The prefix a Studio's own capsule takes: --prefix when given, else the slug of
    the studio-identity manifest's entity_name. Refuses, asking for --prefix, when no
    entity name gives one; refuses tropo in any case, whichever way it arrived."""
    if isinstance(override, str) and override.strip():
        prefix = override.strip()
        source = f"--prefix {prefix!r}"
        if not _TYPE_PREFIX_SHAPE.fullmatch(prefix):
            raise ValueError(
                f"{source} is not a capsule prefix: use letters, digits and single hyphens, the start "
                "of a filename <prefix>-<type>.capsule.md (for example --prefix acme); no capsule was written"
            )
    else:
        try:
            entity = _parse_manifest_frontmatter(_studio_identity_path(studio_root)).get("entity_name")
        except StudioIdentityError as exc:
            raise ValueError(
                f"a Studio's own prefix is the slug of its entity name, and none can be read ({exc}); "
                "pass --prefix <your-studio-prefix>; no capsule was written"
            ) from exc
        prefix = gp.slug_from_title(entity) if isinstance(entity, str) else None
        source = f"the slug of this Studio's entity_name {entity!r} in {STUDIO_IDENTITY_REL.as_posix()}"
        if prefix is None:
            raise ValueError(
                f"this Studio's identity manifest ({STUDIO_IDENTITY_REL.as_posix()}) carries no entity_name "
                f"that gives a prefix (entity_name {entity!r}); pass --prefix <your-studio-prefix>, the name "
                "your Studio's own types are filed under; no capsule was written"
            )
    if _reserved_type_prefix(prefix):
        raise ValueError(
            f"the prefix {prefix!r} ({source}) is Tropo's: a capsule named tropo-<type>.capsule.md is "
            "Tropo's own file, and an upgrade overwrites it. A Studio's own type takes the Studio's own "
            "prefix: pass --prefix <your-studio-prefix> (never tropo, in any case); no capsule was written"
        )
    return prefix


def _front_door_checks(root: Path, studio_root: Path | None, title, prefix, target_dir: Path) -> str:
    """Every refusal of the front door, before an identity is minted: the type name,
    the prefix, a name a Tropo capsule (or any capsule) already declares, and a file
    already at the destination. Returns the prefix the capsule takes."""
    if not isinstance(title, str) or not title.strip():
        raise ValueError(
            "--type capsule-definition requires --title <type-name>: the name of the type the draft "
            "capsule defines, as its records will carry it in type: (for example --title widget); no "
            "capsule was written"
        )
    name = title.strip()
    if gp.slug_from_title(name) != name:
        raise ValueError(
            f"--title {name!r} is not a type name: a type name is lowercase letters, digits and single "
            "hyphens, as its records carry it in type: (for example --title "
            f"{gp.slug_from_title(name) or 'widget'}); no capsule was written"
        )
    prefix = studio_type_prefix(studio_root, prefix)
    discovery = template_leg.discover_capsules(root)
    declaring = [decl for decl in discovery.declarations if decl.name == name]
    tropo = [decl.rel for decl in declaring if decl.origin == template_leg.ORIGIN_TROPO]
    if tropo:
        raise ValueError(
            f"type {name!r} is Tropo's: {tropo[0]} declares it. A Studio's own type takes a name no "
            "Tropo type uses; choose another --title; no capsule was written"
        )
    if declaring:
        raise ValueError(
            f"type {name!r} is already declared by {', '.join(decl.rel for decl in declaring)}; a second "
            "Studio capsule declaring it would stop registry generation for every type (two capsules of "
            "one origin, f015219a69e7 AC2). Amend that capsule, or choose another --title; no capsule was "
            "written"
        )
    destination = target_dir / template_leg.capsule_basename(prefix, name)
    if destination.exists() or destination.is_symlink():
        try:
            shown = destination.relative_to(root).as_posix()
        except ValueError:
            shown = str(destination)
        raise ValueError(
            f"{shown} already exists; the front door never overwrites a capsule. Choose another --title "
            "or --prefix; no capsule was written"
        )
    return prefix


def _create_only_write(path: Path, text: str) -> None:
    """Write a NEW file, atomically and never over an existing one: the bytes go to a
    temporary file beside it, which is hard-linked into place (the link refuses a
    name already taken) and then removed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(tmp_path, path)
        except FileExistsError as exc:
            raise RuntimeError(f"mint collision: {path} already exists; refusing overwrite") from exc
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        tmp_path.unlink(missing_ok=True)


def _birth_capsule(root: Path, out_path: Path, text: str) -> None:
    """The front door's canonical write. A Studio capsule lives in vault/capsules,
    where the index freshener stages no births (it stages them in vault/files only),
    so the draft is written create-only and the mint registry regenerated from it
    (the mint refuses a stale registry for every type). Should the regeneration fail,
    the capsule is removed and the committed registry is untouched.

    Then the capsule's own index row is written through the one incremental door,
    `tropo-rebuild-index.py --only <uid>`, called as a function (freshen_one), so
    check-one and the uid collision check see the fresh scaffold at once, with no full
    rebuild (f015a39b7c1d, absorbed into f015219a69e7 by argus-a211, 2026-10-07). The uid
    is read from the capsule's own frontmatter with the index's own reader: it is the
    identity the row is keyed by. Should the refresh fail, the capsule and the registry are
    left as a failed regeneration leaves them: the capsule removed, and the registry put
    back byte for byte (and its mode) as it was before this birth, or removed if there was
    none. Each of freshen_one's refusals precedes its one journaled write, so a failed
    refresh leaves no index row; the refusal says the capsule could not be indexed and
    carries the refresh's own diagnostic."""
    freshener = _load_rebuild_index(root)
    registry_path = root / template_leg.MINT_REGISTRY_REL
    try:
        prior = registry_path.read_bytes()
        prior_mode = stat.S_IMODE(registry_path.stat().st_mode)
    except FileNotFoundError:
        prior, prior_mode = None, None
    _create_only_write(out_path, text)
    try:
        registry = template_leg.build_mint_registry_bytes(root)
        _atomic_write_text(registry_path, registry.decode("utf-8"))
    except BaseException:
        out_path.unlink(missing_ok=True)
        raise

    def put_back() -> None:
        out_path.unlink(missing_ok=True)
        if prior is None:
            registry_path.unlink(missing_ok=True)
            return
        fd, tmp_name = tempfile.mkstemp(prefix=f".{registry_path.name}.", dir=registry_path.parent)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(prior)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_name, prior_mode)
            os.replace(tmp_name, registry_path)
        finally:
            Path(tmp_name).unlink(missing_ok=True)

    uid = str(freshener.get_scalar(freshener.split_frontmatter(text) or "", "uid"))
    said_out, said_err = io.StringIO(), io.StringIO()
    raised = None
    try:
        with contextlib.redirect_stdout(said_out), contextlib.redirect_stderr(said_err):
            code = freshener.freshen_one(uid, root)
    except Exception as exc:  # noqa: BLE001 -- put back, then named in the refusal below
        code, raised = None, exc
    except BaseException:
        put_back()
        raise
    if code != 0:
        put_back()
        try:
            shown = out_path.relative_to(root).as_posix()
        except ValueError:
            shown = str(out_path)
        said = (said_err.getvalue() or said_out.getvalue()).strip()
        if raised is not None:
            said = "\n".join(part for part in (said, f"{type(raised).__name__}: {raised}") if part)
        raise RuntimeError(
            f"the draft capsule {shown} could not be indexed, so the front door removed it and put "
            "the mint registry back as it was: nothing was written. The index refresh "
            f"(tropo-rebuild-index.py --only {uid}) said: {said or f'exit {code}, and nothing else'}"
        ) from raised
    if said_err.getvalue().strip():
        # The uid stays the only line on stdout; a warning from a refresh that still
        # succeeded is passed on, never swallowed.
        print(said_err.getvalue().strip(), file=sys.stderr)


def front_door_next_steps(name: str, capsule_rel: str, uid: str, author: str) -> list:
    """What the front door prints after it scaffolds a draft: the sequence the capsule
    of capsules advertises, as commands (f015219a69e7 AC5, AC9)."""
    import shlex

    author = shlex.quote(author) if author else "<your-agent-slug>"
    return [
        f"draft capsule for type {name!r} written at {capsule_rel} (status draft, mint_mode disabled), "
        "the mint registry regenerated and the capsule indexed; it mints nothing until the Studio's "
        "principal locks it.",
        "next:",
        f"  1. fill its three legs (schema, template, verifier) in {capsule_rel}; to plant-test it, declare "
        "mint_mode: human and the four mint_ binding fields, with its companion under vault/capsules/templates/",
        "  2. python3 vault/tools/tropo-generate-mint-registry.py   (after every edit of the capsule or its "
        "companion: the mint refuses a stale registry for every type until it is regenerated)",
        f"  3. python3 vault/tools/tropo-mint-id.py --type {name} --author {author} --output-dir "
        "agents/<slug>/.tropo-capsule/workspace/<dir>   (the plant test: one instance into scratch, "
        "nothing real minted)",
        "  4. the Studio's principal locks it (status: locked, locked_by: <principal>, locked_at: <date>); "
        "locked_by takes the slug or the uid from a human principal's record in vault/files (the founder's "
        "record is the one tropo-mint-id.py --founder wrote), never its title; "
        f"then steps 5 and 2 again, and --type {name} mints real records",
        f"  5. python3 vault/tools/tropo-rebuild-index.py --only {uid}   (the lock is a hand edit, so the "
        "capsule's index row still says draft until this refreshes it)",
        f"  at any point: python3 vault/tools/tropo-check-one.py {uid} names each leg still unfilled",
    ]


class PreparedBirth:
    """A birth that has passed every check but has written nothing.

    ``uid`` is allocated, ``text`` is stamped and validated, and ``path`` is
    the exact canonical destination -- but no canonical source and no derived
    index row exists yet. The caller composes this with ONE transaction.

    Deliberately a plain class rather than a dataclass or NamedTuple. This
    module is loaded by several suites through ``importlib`` WITHOUT being
    registered in ``sys.modules`` first, and ``dataclasses.dataclass`` resolves
    its annotations through ``sys.modules[cls.__module__]`` -- which is None on
    that path, so a dataclass here fails at import with a bare
    ``AttributeError: 'NoneType' object has no attribute '__dict__'`` and takes
    every such suite down with it. Measured, not guessed: it broke
    test_roadmap_contract and test_activation_mint on first attempt.
    """

    __slots__ = ("uid", "path", "text", "type_name", "studio_root", "is_scratch", "is_capsule")

    def __init__(self, uid, path, text, type_name, studio_root, is_scratch, is_capsule=False):
        object.__setattr__(self, "uid", uid)
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "text", text)
        object.__setattr__(self, "type_name", type_name)
        object.__setattr__(self, "studio_root", studio_root)
        object.__setattr__(self, "is_scratch", is_scratch)
        # f015219a69e7 AC5: the front door's birth is a Studio capsule in
        # vault/capsules, which the index freshener cannot create (it stages
        # births in vault/files only); mint_file writes it create-only instead and
        # regenerates the mint registry from it.
        object.__setattr__(self, "is_capsule", is_capsule)

    def __setattr__(self, name, value):
        raise AttributeError(
            "PreparedBirth is immutable: rebuild it through prepare_birth() "
            "rather than editing a prepared birth in place"
        )

    def __repr__(self):
        return (
            f"PreparedBirth(uid={self.uid!r}, path={self.path!r}, "
            f"type_name={self.type_name!r}, is_scratch={self.is_scratch!r})"
        )


def prepare_birth(
    type_name: str,
    *,
    author: str,
    title: str | None = None,
    activation_uid: str | None = None,
    output_dir: Path | None = None,
    studio_root: Path | None = None,
    fill: dict | None = None,
    prefix: str | None = None,
) -> PreparedBirth:
    """Run every birth check and stamp the bytes, WITHOUT persisting anything.

    R1 development contract `f015bc9a82a5` §3: "Factor a prepared-birth seam
    from mint_file, retaining the single existing registry/provenance/title/
    UID/stamp/output-containment checks. It returns prepared UID, canonical
    path and text without persisting canonical source or derived indexes."

    It exists so one gesture can create a task, create-or-update a roadmap and
    write a planning label inside a SINGLE freshen_many transaction. Without
    it, a placement is several independent writes and a failure half way
    through leaves an orphan record with no row -- which is precisely the
    reversibility the roadmap type promises.

    What this is NOT, in the contract's own words: "not canonical
    freshen=False and not permission to hand-mint or duplicate guards in the
    groomer." Every check below is the SAME check `mint_file` has always run,
    executed here once. A caller that wants a governed file on disk still
    calls ``mint_file``; this seam is for composing a birth into a larger
    transaction, never for bypassing one.

    Allocating the UID is not persistence: ``mint(kind="file")`` returns
    collision-checked identifiers and writes nothing (only ``kind="studio"``
    writes a manifest). The contract's bar is canonical source and derived
    indexes, and neither is touched here.
    """

    if type_name in _SYSTEM_ONLY_TYPES:
        raise ValueError(
            f"type {type_name!r} is system-only and is not mintable through the "
            f"generic door -- it is written by its own lifecycle tool alone: "
            f"{_SYSTEM_ONLY_TYPES[type_name]}"
        )
    # Mike, 2026-09-07: naming belongs to creation, not later cleanup.
    # Keep this at the shared entry point so CLI and library callers refuse
    # before minting an identity or touching a file/index transaction.
    if type_name in {"design-brief", "roadmap"} and (
        not isinstance(title, str) or not title.strip()
    ):
        artifact = "brief" if type_name == "design-brief" else "roadmap"
        example = "Describe the problem" if type_name == "design-brief" else "Name the roadmap"
        raise ValueError(
            f'{type_name} requires a non-empty --title. '
            f'Supply --title "{example}" and retry; no {artifact} was created.'
        )

    logical_root = Path(studio_root if studio_root is not None else VAULT_ROOT)
    try:
        root_mode = logical_root.lstat().st_mode
    except OSError as exc:
        raise ValueError(f"Studio root cannot be inspected: {exc}") from exc
    if stat.S_ISLNK(root_mode) or not stat.S_ISDIR(root_mode):
        raise ValueError("Studio root must be a real directory, not a symlink")
    root = logical_root.resolve(strict=True)
    # f015219a69e7 AC4: an explicit scratch destination may plant-test a DRAFT, its
    # binding read from the draft capsule itself; every other birth mints only a
    # type whose capsule's declared mode holds (AC3), exactly as before.
    if output_dir is not None:
        leg = template_leg.load_scratch_template(root, type_name)
    else:
        leg = template_leg.load_mint_template(root, type_name)
    if leg.output_home is None:
        raise template_leg.TemplateLegError(
            f"mint binding for {type_name!r} has no output home"
        )
    if title is not None and not template_leg.declares_title(leg):
        raise ValueError(
            f"type {type_name!r} has no <<MINT:title>> token in its template "
            f"-- --title is not accepted for this type"
        )
    canonical_target_dir = template_leg._strict_directory(
        root, leg.output_home, "mint_output_home"
    )
    resolved_output_dir: Path | None = None
    if output_dir is not None:
        resolved_output_dir = _scratch_output_dir(root, Path(output_dir))
    if output_dir is not None:
        assert resolved_output_dir is not None
        target_dir = resolved_output_dir
    else:
        target_dir = canonical_target_dir
    # f015219a69e7 AC5, the front door: a type whose capsule declares
    # mint_basename: capsule (capsule-definition) is a Studio's own capsule, and
    # every refusal of the front door runs here, before an identity is minted.
    is_capsule = leg.basename == template_leg.MINT_BASENAME_CAPSULE
    capsule_prefix = (_front_door_checks(root, studio_root, title, prefix, target_dir)
                      if is_capsule else None)

    provenance_uid = _resolve_activation_provenance(
        root, author, activation_uid
    )
    uid = mint(1, kind="file", studio_root=studio_root)[0]
    today = _utc_today().isoformat()  # UTC clock through the seam (f015895a04b7 row 2)
    instance_text = template_leg.stamp(
        leg,
        uid=uid,
        date=today,
        author=author,
        activation_uid=provenance_uid,
        title=title,
    )
    if fill:
        # L3 f015a926c54e: the caller's own values go into the slots the stamp leaves. A refusal here is raised
        # before anything is written. A member_of the caller named is checked live by the rule grounding uses, so the
        # grounding below finds it live and leaves it alone.
        instance_text = mint_fill.apply(
            type_name, instance_text, fill, member_of_is_live=_project_is_live_here(root)
        )
    instance_text = _ground_member_of(root, instance_text)
    _validate_stamped_instance(
        instance_text,
        uid=uid,
        type_name=type_name,
        capsule_version=leg.capsule_version,
    )

    # 612dcfea: THE writer entry point for the flag/filename rule, not a
    # hand-rolled f"{uid}.md" -- this writer never routed through here, so
    # readable minting never took effect for it regardless of the flag. The leg
    # applies it (lib/governed_path.mint_basename) for every type but one: a
    # capsule declaring mint_basename: capsule (f015219a69e7 AC5).
    out_path = target_dir / template_leg.output_basename(
        leg, uid=uid, title=title, studio_root=root, prefix=capsule_prefix)

    return PreparedBirth(
        uid=uid,
        path=out_path,
        text=instance_text,
        type_name=type_name,
        studio_root=root,
        is_scratch=output_dir is not None,
        is_capsule=is_capsule,
    )


def mint_file(
    type_name: str,
    *,
    author: str,
    title: str | None = None,
    activation_uid: str | None = None,
    output_dir: Path | None = None,
    studio_root: Path | None = None,
    freshen: bool = True,
    fill: dict | None = None,
    prefix: str | None = None,
) -> tuple[str, Path]:
    """Governed-cp birth from a registry-selected visible companion template.

    Resolve and byte-check the generated registry, select a human companion,
    validate provenance + exact tokens + stamped YAML, then stage canonical
    source bytes through freshen_many's existing multi-surface transaction.
    Embedded capsule §Template sections are never a mint fallback.

    `output_dir` is an explicit scratch-only override and therefore skips index
    freshening; it may not name the canonical One-Home directory.
    ``freshen=False`` is rejected unless this explicit scratch override is
    present. Without it, the selected capsule's ``mint_output_home`` binding
    wins. Every canonical route is freshened in-gesture.

    Raises template_leg.TemplateLegError (registry/type/binding refusal),
    lets mint()'s own exceptions propagate (collision storm, bad kind, etc),
    and raises RuntimeError only after rolling canonical source + derived rows
    back when freshening or exact index-row verification fails.
    """
    # Persistence policy, not a birth check, so it stays with the writer:
    # prepare_birth() has no opinion about freshening because it never writes.
    if not freshen and output_dir is None:
        raise ValueError(
            "freshen=False is legal only with an explicit scratch output_dir; "
            "canonical governed birth must freshen and verify its exact index row"
        )

    # Every registry/provenance/title/UID/stamp/containment check lives in the
    # seam and runs exactly once. mint_file adds the transaction, nothing else.
    prepared = prepare_birth(
        type_name,
        author=author,
        title=title,
        activation_uid=activation_uid,
        output_dir=output_dir,
        studio_root=studio_root,
        fill=fill,
        prefix=prefix,
    )
    uid = prepared.uid
    out_path = prepared.path
    instance_text = prepared.text
    root = prepared.studio_root

    if output_dir is not None:
        if out_path.exists() or out_path.is_symlink():
            raise RuntimeError(
                f"mint collision: {out_path} already exists; refusing overwrite"
            )
        _atomic_write_text(out_path, instance_text)
    elif prepared.is_capsule:
        _birth_capsule(root, out_path, instance_text)
    else:
        if not freshen:
            raise AssertionError("canonical no-freshen guard should have refused")
        freshener = _load_rebuild_index(root)
        diagnostic = ""
        transaction_verified = False

        def verify_birth() -> None:
            nonlocal transaction_verified
            _verify_minted_index_row(root, uid, out_path, type_name)
            transaction_verified = True

        for attempt in range(4):
            stdout = io.StringIO()
            stderr = io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = freshener.freshen_many(
                    (uid,),
                    root,
                    source_replacements={out_path: instance_text.encode("utf-8")},
                    require_absent_sources=(out_path,),
                    reconcile_unrelated_mounts=True,
                    post_write_verify=verify_birth,
                )
            diagnostic = (stderr.getvalue() or stdout.getvalue()).strip()
            transient_contention = (
                "changed outside the owned projections" in diagnostic
                or "source inventory incomplete" in diagnostic
            )
            if code == 0 or not transient_contention or attempt == 3:
                break
            time.sleep(0.05 * (attempt + 1))
        if code != 0:
            current_index = root / "vault/00-index.jsonl"
            missing_current = (
                "REFUSAL: required current + archive union surface "
                f"{current_index} is missing"
            )
            if missing_current in diagnostic and not os.path.lexists(current_index):
                diagnostic += (
                    "\nThis Studio has no index yet. Run: "
                    "python3 vault/tools/tropo-rebuild-index.py --apply --vault-path ."
                    "\nThen re-run your mint."
                )
            raise RuntimeError(
                "mint transaction refused; canonical source and all derived "
                f"surfaces remain unchanged"
                + (f": {diagnostic}" if diagnostic else "")
            )
        if not transaction_verified:
            raise RuntimeError(
                "freshener returned success without transactional identity verification"
            )
        if stderr.getvalue().strip():
            # Preserve the machine-readable UID on stdout. Report reconciliation
            # only after the canonical source and exact index row are verified.
            print(stderr.getvalue().strip(), file=sys.stderr)
        if type_name == "release-plan":
            _create_release_page(root, uid)
    return uid, out_path


def _create_release_page(studio_root: Path, uid: str) -> None:
    """A release plan is born with its page (dev-spec f015075f4be2, B4).

    Only after a successful canonical birth (the freshen transaction verified the plan's
    index row), never for the scratch `output_dir` route. Advisory: it never raises into
    the mint and prints nothing on stdout, which carries the machine-readable uid."""
    try:
        from lib import release_board_refresh
        release_board_refresh.refresh_after_write(studio_root, [uid], gesture="mint release-plan")
    except Exception as exc:  # noqa: BLE001 - a release page is never the gate
        print(f"release pages: not refreshed ({type(exc).__name__}); repair: "
              f"python3 vault/tools/tropo-render-roadmap.py --refresh-releases --plan {uid}", file=sys.stderr)


def _human_principal_uid(studio_root: Path, output_dir: Path | None = None) -> str | None:
    """The founder's principal, if this Studio already has one. Presence-first.

    Reads the ENTRIES, not the index: a fresh customer Studio's index may not
    have been built yet at §1.5, and a projection that lags would let the
    concierge mint a second founder for a Studio that already has one.
    """
    files_dir = Path(output_dir) if output_dir else Path(studio_root) / "vault" / "files"
    if not files_dir.is_dir():
        return None
    for entry in sorted(files_dir.glob("*.md")):
        try:
            text = entry.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not text.startswith("---"):
            continue
        head = text.split("---", 2)
        if len(head) < 3:
            continue
        fm = head[1]
        if re.search(r"^type:\s*principal\s*$", fm, re.MULTILINE) and \
           re.search(r"^principal_class:\s*human\b", fm, re.MULTILINE):
            m = re.search(r"^uid:\s*['\"]?([A-Za-z0-9]+)['\"]?", fm, re.MULTILINE)
            if m:
                return m.group(1)
    return None


def founder_slug(name: str) -> str:
    """kebab-case resolution key. Immutable once minted (principal.capsule Rule 2)."""
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return slug or "founder"


def mint_founder_principal(
    name: str, studio_root: Path, *, author: str = "po",
    activation_uid: str | None = None,
    output_dir: Path | None = None, freshen: bool = True,
) -> tuple[str, Path | None, bool]:
    """The founder enters the accountability graph, through the governed door.

    v1.95 Spine A AC4 (f015de6b3a18), on Mike's 2026-09-05 ruling that amended
    the principal capsule to `mint_mode: human` (8c19ed59 v1.1, argus-a171).
    Called from the concierge's §1.5 arrival beat after the Studio is named:
    the founder is asked their name, answers, and THAT is the deliberate
    registration the capsule's Rule 1 requires — not a side effect of another
    act, which Rule 1 forbids.

    Returns `(uid, path, minted)`. `minted` is False when this Studio already
    had a human principal: the beat is idempotent by presence, so a second run
    asks nothing and mints nothing (ruled-shape point 4). The manifest is never
    touched (point 3) — `mint_file` composes the uid from the Studio's own
    mint_prefix, so the founder's uid carries this Studio's identity rather
    than a constant shared with every other box.
    """
    root = Path(studio_root)
    existing = _human_principal_uid(root, output_dir)
    if existing:
        return existing, None, False

    title = "%s — Founder" % (name or "").strip()
    # `output_dir`/`freshen` are the scratch-only override mint_file already
    # declares, and they exist here for the same reason the studio's own
    # MintFixture uses them: a fixture Studio has no toolchain, so the
    # canonical freshen has no freshener to load. Production passes neither
    # and takes the canonical path with its multi-surface transaction.
    extra = {}
    if output_dir is not None:
        extra = {"output_dir": Path(output_dir), "freshen": freshen}
    uid, path = mint_file(
        "principal", author=author, title=title,
        activation_uid=activation_uid, studio_root=root, **extra,
    )
    text = path.read_text(encoding="utf-8")
    text = re.sub(
        r'^slug:.*$', 'slug: "%s"' % founder_slug(name), text, count=1, flags=re.MULTILINE)
    text = text.replace(
        "<!-- REQUIRED: one paragraph — who this actor is and why they enter the accountability graph -->",
        "%s is the founder of this Studio: the human who owns it, and the identity "
        "behind every `locked_by:` and human signoff recorded here. Registered at "
        "the arrival conversation, by name, in answer to being asked." % (name or "").strip(),
        1)
    # v1.96 first-minute fix 4 (Mike-ruled 2026-09-09): the template's second
    # REQUIRED slot was left as a placeholder, so a stranger's first `npm test`
    # read RED with their own founder record as the failure. The default scope
    # is the founder's actual authority in a fresh Studio; they may edit it.
    text = text.replace(
        "<!-- REQUIRED: what this principal can attest/lock/sign (e.g. human signoff, "
        "independent attestation, cycle verification) -->",
        "Founder authority for this Studio: human signoff on every lock and "
        "ratification, the retirement signal for every agent, approval of agent "
        "scope changes and new agents, and acceptance of any change to this "
        "Studio's governance.",
        1)
    path.write_text(text, encoding="utf-8")
    return uid, path, True


#: (value name, inline flag, file flag) for the slots whose text may come from a file.
_FILL_TEXT_FLAGS = (
    ("intent", "--intent", "--intent-file"),
    ("what_to_do", "--what-to-do", "--what-to-do-file"),
    ("verification", "--verification", "--verification-file"),
)


def _fill_from_args(args) -> dict:
    """The fill values the caller supplied, by slot name; {} when none. Refuses (MintFillRefusal) an inline value
    together with its file, an unreadable file, and an empty one. What a value must look like is `mint_fill`'s."""
    fill: dict = {}
    for name in ("requested_by", "requested_of", "verification_method", "priority"):
        value = getattr(args, name)
        if value is not None:
            fill[name] = value
    if args.member_of:
        fill["member_of"] = list(args.member_of)
    for name, inline, from_file in _FILL_TEXT_FLAGS:
        text, path = getattr(args, name), getattr(args, name + "_file")
        if text is not None and path is not None:
            raise mint_fill.MintFillRefusal(f"{inline} and {from_file} both given; use one")
        if path is not None:
            try:
                raw = Path(path).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise mint_fill.MintFillRefusal(f"{from_file}: cannot read {path}: {exc}") from exc
            if not raw.strip():
                raise mint_fill.MintFillRefusal(f"{from_file} {path} is empty")
            fill[name] = raw
        elif text is not None:
            fill[name] = text
    return fill


def _warn_bare_name_from_switch(title, uid: str, out_path: Path) -> None:
    """Task f01566e2bc2a slice 5: one stderr line, once per run, when a titled mint was named by
    number only because the readable-filenames switch file is in a problem state (legacy-on,
    future-schema, malformed, unreadable). A warning, never a refusal: the record is already
    written and keeps its name. Silent for a title that yields no slug, for a name that carries
    the title, and for absent, on, off and legacy-off (an owner's opt-out)."""
    if not title or not title.strip() or out_path.name != f"{uid}.md":
        return
    try:
        if gp.slug_from_title(title.strip()) is None:
            return
        warning = gp.readable_flag_warning(gp.read_readable_flag(VAULT_ROOT))
    except Exception:  # noqa: BLE001 -- the mint succeeded; a warning must not turn it into a failure
        return
    if warning:
        print(f"WARNING: named {out_path.name}, not after its title. {warning}", file=sys.stderr)


def main() -> int:
    p = argparse.ArgumentParser(
        description=(
            "Mint bare collision-checked identifiers or complete human-mintable "
            "governed artifacts from schema-v2 companion bindings."
        ),
        epilog=(
            "examples:\n"
            "  tropo-mint-id --kind file\n"
            "  tropo-mint-id --list-types\n"
            "  tropo-mint-id --type note --author mike\n"
            "  tropo-mint-id --type task --author argus-a144 "
            "--activation-uid <uid>\n"
            "mint_mode=system-only bindings are reserved for explicit "
            "lifecycle-writer library APIs."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--count", type=int, default=1, help="how many identifiers to mint (default 1)")
    p.add_argument("--reason", default="", help="advisory; for the caller's own log (not persisted)")
    p.add_argument("--prefix", default="",
                   help="with --type capsule-definition: the Studio's own capsule prefix, so the draft "
                        "is vault/capsules/<prefix>-<type-name>.capsule.md (default: the slug of the "
                        "studio-identity manifest's entity_name; tropo, in any case, is refused). "
                        "Without --type it is the parked S8 namespace seam, which refuses; any other "
                        "--type does not read it")
    p.add_argument("--kind", default="file", choices=VALID_KINDS,
                   help="identifier kind (ADR-050 Decision 3); file/agent/studio/vault live, event declared-not-built")
    p.add_argument("--segment", default="private", choices=("private", "team"),
                   help="write segment (32067bea): team reads the studio-identity manifest and "
                        "prefixes; private (default) stays the bare composite uid")
    p.add_argument("--minted-by", default="tropo-mint-id",
                   help="advisory provenance tag written into the studio-identity manifest "
                        "for --kind studio (ignored otherwise)")
    p.add_argument("--set-entity-name", default=None, metavar="NAME",
                   help="5854773a AC3: amend the studio-identity manifest's entity_name "
                        "ONLY (studio_id/mint_prefix untouched). Requires a manifest to "
                        "already exist (run --kind studio first). Standalone action, "
                        "mutually exclusive with --kind/--type.")
    p.add_argument("--type", default="", metavar="TYPE",
                   help="Governed Autonomy S2 (bba40cd7): mint a FULL governed file of this "
                        "type from its registry-selected visible companion, stamp it, write it, "
                        "and freshen its index row instead of a bare identifier. Requires --author.")
    p.add_argument("--list-types", action="store_true",
                   help="list mint_mode=human types from a verified current registry")
    p.add_argument("--author", default="",
                   help="author label (required with --type); registered agent-generation "
                        "labels also require activation provenance")
    p.add_argument("--title", default=None, metavar="TITLE",
                   help="human-readable title; required and non-blank for design-brief and roadmap "
                        "(fills the template's "
                        "title token where the type carries one; a type whose template has "
                        "no such token (note, and any other of that shape) refuses "
                        "--title with a clear error -- "
                        "3d430852 step 6 plumbing, the leg's optional token)")
    p.add_argument("--activation-uid", default="",
                   help="artifact provenance activation UID; defaults to "
                        "TROPO_ACTIVATION_UID for registered agent-generation authors")
    p.add_argument("--output-dir", default="", metavar="DIR",
                   help="scratch-only direct write under "
                        "agents/<agent>/.tropo-capsule/workspace; canonical homes, "
                        "outside paths, and symlinks refuse")
    p.add_argument("--founder", default=None, metavar="NAME",
                   help="v1.95 Spine A AC4: mint THIS Studio's founder principal through the "
                        "governed door, idempotent on presence. Prints the uid.")
    p.add_argument("--no-freshen", action="store_true",
                   help="scratch-only: skip index freshening when --output-dir is also supplied; "
                        "canonical --type birth always freshens and verifies or fails")
    p.add_argument("--reissue-legacy-prefix", action="store_true",
                   help="give a Studio born before the v1.94 composite flip a 4-hex "
                        "mint_prefix; studio_id and existing uids unchanged, the old "
                        "prefix kept as legacy_mint_prefix. Idempotent. Standalone action.")
    p.add_argument("--cutover-evidence", default=None, metavar="DEV,TEST,AUDIT",
                   help="f0153aece0df: with --kind studio only, ALSO enable the v2 event "
                        "ledger for this Studio, one time, bound to three of its own "
                        "vault/files records (dev-spec, test-spec, audit uids, comma-"
                        "separated) and its exact legacy epoch. Omitted: no marker, "
                        "legacy mode exactly as before.")
    fill_group = p.add_argument_group(
        "fill (with --type; L3 f015a926c54e)",
        "fill the type's required slots instead of leaving <!-- REQUIRED --> placeholders to rewrite. "
        "Each is optional; with none the file is byte for byte what it was. An argument for a slot the "
        "type's template does not carry is refused by name. Long text may come from a file instead "
        "(--intent-file, --what-to-do-file, --verification-file), never both. Today only task has slots.")
    fill_group.add_argument("--requested-by", default=None, metavar="UID", help="task: the entity uid requesting it")
    fill_group.add_argument("--requested-of", default=None, metavar="UID", help="task: the entity uid asked to accept it")
    fill_group.add_argument("--member-of", action="append", default=None, metavar="UID",
                            help="task: the owning project (must be a live project here; repeat for more). "
                                 "Replaces the grounded default")
    fill_group.add_argument("--intent", default=None, metavar="TEXT", help="task: why it exists")
    fill_group.add_argument("--intent-file", default=None, metavar="PATH", help="task: --intent read from a file")
    fill_group.add_argument("--what-to-do", default=None, metavar="TEXT", help="task: the scope and steps")
    fill_group.add_argument("--what-to-do-file", default=None, metavar="PATH", help="task: --what-to-do read from a file")
    fill_group.add_argument("--verification", default=None, metavar="TEXT", help="task: the observable acceptance criteria")
    fill_group.add_argument("--verification-file", default=None, metavar="PATH", help="task: --verification read from a file")
    fill_group.add_argument("--verification-method", default=None, metavar="METHOD",
                            help="task: " + ", ".join(mint_fill.VERIFICATION_METHODS))
    fill_group.add_argument("--priority", default=None, metavar="P",
                            help="accepted so it can be refused by name where the template has no priority slot "
                                 "(the task template has none)")
    args = p.parse_args()

    try:
        fill = _fill_from_args(args)
    except mint_fill.MintFillRefusal as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if fill and not args.type:
        flags = ", ".join(mint_fill.flag_for(name) for name in sorted(fill))
        print(f"ERROR: {flags} needs --type (a fill argument fills the slots of a minted artifact)", file=sys.stderr)
        return 1

    if args.reissue_legacy_prefix:
        try:
            data, changed = reissue_legacy_mint_prefix()
        except StudioIdentityError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        if changed:
            print(f"mint_prefix re-issued: {data['legacy_mint_prefix']!r} -> "
                  f"{data['mint_prefix']!r} (studio_id {data['studio_id']} unchanged)")
        else:
            print(f"mint_prefix {data['mint_prefix']!r} already composite — nothing changed")
        return 0

    cutover_uids = None
    if args.cutover_evidence is not None:
        # Misuse refuses here, before genesis or any marker write.
        if (args.kind != "studio" or args.type or args.list_types
                or args.founder is not None or args.set_entity_name is not None):
            print("ERROR: --cutover-evidence is only valid with --kind studio "
                  "(the genesis path), and with no --type/--list-types/--founder/"
                  "--set-entity-name", file=sys.stderr)
            return 1
        cutover_uids = [part.strip() for part in args.cutover_evidence.split(",")]
        if (len(cutover_uids) != 3
                or any(not gp.is_governed_uid_shape(uid) for uid in cutover_uids)
                or len(set(cutover_uids)) != 3):
            print("ERROR: --cutover-evidence takes exactly three distinct governed "
                  "uids, comma-separated: <dev-spec>,<test-spec>,<audit>; "
                  f"got {args.cutover_evidence!r}", file=sys.stderr)
            return 1

    if args.founder is not None:
        if args.type or args.list_types:
            print("ERROR: --founder cannot be combined with --type/--list-types",
                  file=sys.stderr)
            return 1
        root = Path(args.output_dir) if args.output_dir else Path.cwd()
        try:
            uid, path, minted = mint_founder_principal(
                args.founder, root, author=args.author or "po",
                activation_uid=args.activation_uid or None)
        except Exception as exc:  # noqa: BLE001 — the concierge needs the reason, not a stack
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        if minted:
            print(f"founder principal minted: {uid} ({path})")
        else:
            # Presence is the answer. Saying so is the point: the concierge must
            # not ask a founder for their name twice, and a silent success would
            # read as a fresh mint to whoever runs this next.
            print(f"founder principal already present: {uid} — nothing minted, nothing asked")
        return 0

    if args.set_entity_name is not None:
        if args.type or args.list_types:
            print("ERROR: --set-entity-name cannot be combined with --type/--list-types",
                  file=sys.stderr)
            return 1
        try:
            data = set_entity_name(args.set_entity_name)
        except (StudioIdentityError, ValueError) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(f"entity_name set: {data['entity_name']!r} (studio_id {data['studio_id']} unchanged)")
        return 0

    if args.list_types:
        if args.type:
            print("ERROR: --list-types cannot be combined with --type", file=sys.stderr)
            return 1
        try:
            for type_name in template_leg.list_mintable_types(VAULT_ROOT):
                print(type_name)
            return 0
        except Exception as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1

    if args.type:
        if args.kind != "file":
            print("ERROR: --type is only meaningful with --kind file (the default)", file=sys.stderr)
            return 1
        if not args.author:
            print("ERROR: --type requires --author <minting agent-generation slug>", file=sys.stderr)
            return 1
        if args.no_freshen and not args.output_dir:
            print(
                "ERROR: canonical --type birth cannot use --no-freshen; "
                "--no-freshen is legal only with an explicit scratch --output-dir",
                file=sys.stderr,
            )
            return 1
        try:
            uid, out_path = mint_file(
                args.type, author=args.author,
                title=(args.title.strip() or None) if args.title else None,
                activation_uid=(
                    args.activation_uid
                    or os.environ.get("TROPO_ACTIVATION_UID")
                    or None
                ),
                output_dir=Path(args.output_dir) if args.output_dir else None,
                freshen=not args.no_freshen,
                fill=fill or None,
                prefix=args.prefix or None,
            )
            print(uid)
            print(f"path: {out_path}", file=sys.stderr)
            _warn_bare_name_from_switch(args.title, uid, out_path)
            if not args.output_dir and out_path.name.endswith(template_leg.CAPSULE_SUFFIX):
                # f015219a69e7 AC5: the front door says what comes next.
                try:
                    shown = out_path.relative_to(VAULT_ROOT.resolve()).as_posix()
                except ValueError:
                    shown = str(out_path)
                for line in front_door_next_steps(args.title.strip(), shown, uid, args.author):
                    print(line, file=sys.stderr)
            if args.type in ('task', 'design-brief', 'dev-spec'):
                print('SCOPING UNOBSERVED: native mint does not retrieve authoring context. '
                      'Use python3 vault/tools/tropo-scope.py --existing ' + uid +
                      ' --as <agent-or-principal> --json before substantive authoring; '
                      'conversation-only scoping is not observable here.', file=sys.stderr)
            return 0
        except Exception as e:
            # f01571620d82: a refusal that names the retry prints it ready to run,
            # with this caller's own --author and --title put in.
            message = str(e)
            if isinstance(e, template_leg.TemplateLegError):
                message = template_leg.fill_retry_command(message, args.author, args.title)
            print(f"ERROR: {message}", file=sys.stderr)
            return 1

    try:
        minted_ids = mint(args.count, prefix=args.prefix, kind=args.kind,
                          segment=args.segment, minted_by=args.minted_by)
        for u in minted_ids:
            print(u)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if cutover_uids is None:
        return 0
    return _explicit_cutover(minted_ids[0], cutover_uids, args.minted_by)


def _explicit_cutover(studio_id: str, evidence_uids: list[str], enabled_by: str) -> int:
    """The operator-selected, one-time v2 cutover at genesis (f0153aece0df).

    Genesis identity has already been minted or re-read (idempotent), so the
    report names both facts: the identity line on stdout is unchanged, and the
    cutover outcome is said on stderr either way. This is the Studio binding
    its OWN local evidence, not a permission ceremony, and fixture evidence is
    not a claim that real work qualified.
    """
    from lib import event_identity  # noqa: E402 -- genesis-only dependency

    root = _effective_studio_root()
    try:
        marker = event_identity.mint_cutover_marker(
            root, evidence_uids=evidence_uids, enabled_by=enabled_by)
    except Exception as e:  # noqa: BLE001 -- the operator needs the reason
        print(f"ERROR: event-ledger cutover request failed: {e}", file=sys.stderr)
        print(f"  studio identity {studio_id} is in place; no new cutover was "
              "established by this request.", file=sys.stderr)
        return 1
    print(
        "event-ledger cutover enabled: "
        f"{event_identity.CUTOVER_MARKER_REL.as_posix()} bound to "
        f"dev={marker['dev_spec_uid']} test={marker['test_spec_uid']} "
        f"audit={marker['audit_uid']}; legacy epoch frozen at "
        f"{marker['legacy_unique_events']} event(s) / "
        f"{marker['legacy_physical_rows']} row(s); baseline "
        f"{marker['baseline_main_commit']}",
        file=sys.stderr,
    )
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
