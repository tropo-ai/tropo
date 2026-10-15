"""Single-source parser for a capsule's §Template leg (Governed Autonomy S2, bba40cd7).

Shared by tropo-mint-id.py (stamps the scaffold) and tropo-check-one.py (verifies
placeholder consumption) so the two tools can never read the contract differently
-- per the Template-Leg Contract v1.0 (b933eafb): "the template is the single
source ... stamped verbatim, never hand-copied."

Format (contract-fixed): a "## §Template" section containing a ~~~markdown-fenced
scaffold (frontmatter + body). <<MINT:*>> tokens are the only substitutions mint
performs. <!-- REQUIRED: --> placeholders must be consumed by the authoring work;
survival is deterministic INCOMPLETE. <!-- OPTIONAL: --> placeholders may be
deleted; survival is a WARN-grade untidiness at most.

Enforcement start (`template_enforced_from`, optionally refined by
`template_enforced_from_version`): the leg is a MINT-TIME contract. An entry that
predates its type's leg or a revised body-contract version was never stamped from
that scaffold, so it cannot be judged against it -- the Mike-walked program brief
(b600698e §6) puts the pre-existing corpus on the protect list ("they gain
template/verifier legs, nothing migrates") and S2's own scope (bba40cd7) names
historical migration OUT. Grandfathering is read straight from capsule metadata,
with no derived registry and no runtime git dependency (a shipped customer
studio has no git history).

Severity (`instance_verifier_severity`): the generic instance-verifier tier's
grades are declared once, on the capsule-of-capsules, and read from there. No
tool carries a second copy -- a duplicated grade is what silently drifts.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, replace
from pathlib import Path

import yaml


def _load_beside_this_file(stem: str):
    """lib/<stem>.py from the directory this file is in, loaded by path under a name of its
    own, never through whatever `lib` resolves to in the process that loaded this file."""
    import importlib.util
    import sys

    path = Path(__file__).resolve().with_name(f"{stem}.py")
    name = f"_template_leg_{stem}_{abs(hash(str(path)))}"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path.name} could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


#: The one reader of vault/capsules/mint-registry.json (f015e126ac0f phase 2, Argus A209): the
#: strict read, the JSON decode and every shape check live in lib/mint_registry_rows, standard
#: library only, which the box harness loads too. One reader, no second parse.
try:
    # Imported as `lib.template_leg`: the sibling module of that package.
    from . import mint_registry_rows as _registry_rows
except ImportError:
    # Loaded BY PATH (the release builder and tropo-validate load it so, and in the builder
    # `lib` names .tropo/scripts/lib, a different package): its sibling is loaded by path too.
    _registry_rows = _load_beside_this_file("mint_registry_rows")

CAPSULE_DEFINITION_CAPSULE = "tropo-capsule-definition.capsule.md"
#: The registry's path, schema version and mint modes are the shared reader's; these public
#: names are kept, as aliases, because other modules and tests import them from here.
MINT_REGISTRY_REL = _registry_rows.MINT_REGISTRY_REL
MINT_TEMPLATE_HOME_REL = Path("vault/capsules/templates")
MINT_REGISTRY_SCHEMA_VERSION = _registry_rows.MINT_REGISTRY_SCHEMA_VERSION
MINT_MODES = _registry_rows.MINT_MODES
MINT_BINDING_FIELDS = (
    "mint_template",
    "mint_template_version",
    "mint_template_sha256",
    "mint_output_home",
)
MINT_TOKEN_NAMES = frozenset(
    {"uid", "date", "author", "capsule_version", "activation_uid"}
)
#: 3d430852 (template-leg row): the OPTIONAL title token. The five mandatory
#: tokens are unchanged; title is legal in a template but never required --
#: a template without it mints exactly as before (note is EXEMPT by design).
MINT_OPTIONAL_TOKENS = frozenset({"title"})

#: The absent-title default payloads: each type's own placeholder guidance,
#: restored when the template carries the optional token but the caller named
#: no title (3d430852: "absent title restores the type's own placeholder text").
_TITLE_PLACEHOLDER_TEXT = {
    "task": "<!-- REQUIRED: human-readable display title, ≤120 chars -->",
    "dev-spec": "<!-- REQUIRED: human-readable build contract title, ≤100 chars -->",
    "design-brief": "<!-- REQUIRED: problem-first title, ≤100 chars -->",
}
SYSTEM_CONTEXT_TOKEN_RE = re.compile(r"<<SYSTEM:([a-z_]+)>>")

#: Generic-tier check names the instance verifier grades. The GRADES live on the
#: capsule (§Generic Instance-Verifier Checks); only the NAMES live here, because
#: they are the code's own call sites rather than a governance decision.
INSTANCE_VERIFIER_CHECKS = (
    "sections-present",
    "placeholder-survival",
    "stray-mint-token",
    "body-unreadable",
)

SEVERITY_BLOCK_RE = re.compile(
    r"^instance_verifier_severity:[ \t]*\n(?P<body>(?:[ \t]+\S.*\n?)+)", re.MULTILINE
)
SEVERITY_ENTRY_RE = re.compile(
    r"^[ \t]+(?P<check>[a-z-]+):[ \t]*(?P<severity>WARN|FAIL|ERROR)[ \t]*$", re.MULTILINE
)
ENFORCED_FROM_RE = re.compile(
    r"^[ \t]*template_enforced_from:\s*['\"]?(\d{4}-\d{2}-\d{2})['\"]?\s*$", re.MULTILINE
)
ENFORCED_FROM_VERSION_RE = re.compile(
    r"^[ \t]*template_enforced_from_version:\s*['\"]?(\d+\.\d+(?:\.\d+)?)['\"]?\s*$",
    re.MULTILINE,
)
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?$")

MINT_TOKEN_RE = re.compile(r"<<MINT:([a-z_]+)>>")
MINT_TOKEN_OPEN = "<<MINT:"
REQUIRED_PLACEHOLDER_RE = re.compile(r"<!--\s*REQUIRED:\s*(.*?)\s*-->")
#: The conditional form (f015fb4450fa): `<!-- REQUIRED for <kind>: ... -->` is a REQUIRED
#: placeholder only in a record whose own frontmatter declares `capsule_kind: <kind>`. The
#: capsule-definition template's State Machine and §Template comments read `REQUIRED for
#: instance-type:`; a meta or convention capsule carries the same words (the template is one
#: file) and may omit both sections. Kept apart from REQUIRED_PLACEHOLDER_RE, which also
#: decides which headings are required sections (TemplateLeg.required_sections): a leg has no
#: record's kind to read, so that use stays on the unconditional form. The kind grammar is
#: CAPSULE_LEG_PLACEHOLDER_RE's.
CONDITIONAL_REQUIRED_PLACEHOLDER_RE = re.compile(
    r"<!--\s*REQUIRED for (?P<kind>[a-z-]+):\s*(?P<text>.*?)\s*-->")
OPTIONAL_PLACEHOLDER_RE = re.compile(r"<!--\s*OPTIONAL:\s*(.*?)\s*-->")
SECTION_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.*)$", re.MULTILINE)
ENUM_HINT_RE = re.compile(r"^([a-zA-Z_][\w]*):\s*.*?#\s*one of:\s*(.+)$")

TEMPLATE_HEADING_RE = re.compile(r"^##[ \t]+§Template\b.*$", re.MULTILINE)
FENCE_RE = re.compile(r"~~~markdown\s*\n(.*?)\n~~~", re.DOTALL)


class TemplateLegError(ValueError):
    """No capsule governs the type, or the capsule has no usable §Template leg.

    Both are refusal paths per the closed-registry rule (walked Q1 law) -- the
    message names the governance path a caller should follow, never just "not found".
    """


def _semver_tuple(value: object) -> tuple[int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = SEMVER_RE.fullmatch(value)
    if not match:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch or 0)


@dataclass
class TemplateLeg:
    capsule_path: Path
    capsule_type: str
    capsule_version: str
    scaffold: str            # raw fenced scaffold text (frontmatter + body), tokens intact
    frontmatter_text: str    # scaffold's frontmatter block, without the --- delimiters
    body_text: str           # scaffold's body (everything after the closing ---)
    enforced_from: str | None = None   # capsule's declared `template_enforced_from`
    template_path: Path | None = None
    template_version: str | None = None
    output_home: Path | None = None
    mint_mode: str = "disabled"
    enforced_from_version: str | None = None
    #: The capsule's `compatible_capsule_versions`: earlier versions whose stamps it still
    #: accepts (f015f273c38c). An explicit list, never inferred from version numbers, so it
    #: covers an additive minor bump and a cross-major adoption alike (person 1.0 accepts
    #: 0.1, f015e652f0dc AC10). Empty when the capsule declares none.
    compatible_versions: tuple[str, ...] = ()

    def accepts_stamp(self, capsule_version: object) -> bool:
        """True when an instance's `capsule_version` stamp is legal under this capsule:
        the capsule's own version, or one it declares compatible.

        This answers CAPSULE-VERSION only. It never grandfathers: a record stamped at a
        compatible version is still judged for its sections (see grandfathers()), because
        "this capsule still accepts that stamp" says nothing about whether the record was
        minted from a scaffold. One value gating both checks was the defect f015f273c38c
        names; keep them apart."""
        if capsule_version == self.capsule_version:
            return True
        return isinstance(capsule_version, str) and capsule_version in self.compatible_versions

    #: the capsule's declared `mint_basename` (f015219a69e7 AC5): None names a new
    #: instance `<slug>-<uid>.md` as always; MINT_BASENAME_CAPSULE names it
    #: `<prefix>-<title-slug>.capsule.md` (capsule-definition, the front door).
    basename: str | None = None

    def grandfathers(
        self,
        created: str | None,
        capsule_version: object = None,
    ) -> bool:
        """True when this instance predates the leg and so must NOT be judged
        against it -- it could not have been minted from a scaffold that did not
        exist yet.

        A capsule may declare ``template_enforced_from_version`` when a revised
        scaffold changes its body contract. A parseable older instance version
        is then grandfathered regardless of authoring date, while an instance at
        or above the floor is governed by the revised scaffold.

        Three date edge cases, each resolved toward "do not manufacture a false
        positive", because a false MISSING-SECTION is indistinguishable from a
        real one and buries the real ones:

        1. Capsule declares no `template_enforced_from` -> grandfather everything.
           We cannot date the scaffold, so we cannot date any instance against it.
           The caller reports the undeclared capsule once, loudly, so the gap is
           visible rather than silent; declaring the field turns enforcement on.
        2. Instance carries no `created` date -> grandfather. `created` is a
           core-required field, so its absence is already reported by the
           required-frontmatter check; re-reporting it as body shape would double-
           count one defect as many.
        3. Instance created exactly ON the declared date -> grandfather. The
           declaration has one-day granularity, so a same-day instance cannot be
           shown to have had the scaffold available when it was written (both
           same-day cases in this vault -- a hand-authored runbook and a Python
           script -- were false positives). Enforcement begins strictly after.
        """
        # R1 release-plan first companion: historical plans carry inherited
        # 2.5 stamps although the actual type was only at 1.8. A numeric floor
        # alone would apply today's scaffold to those pre-template records.
        # Their creation date is the existing immutable boundary; same-day
        # records still use the version floor below. Scope this compatibility
        # branch to release-plan so revised templates of other types retain
        # their existing version-first semantics.
        if (self.capsule_type == "release-plan" and self.enforced_from
                and created and str(created) < self.enforced_from):
            return True
        floor = _semver_tuple(self.enforced_from_version)
        instance_version = _semver_tuple(capsule_version)
        if floor is not None and instance_version is not None:
            return instance_version < floor
        if not self.enforced_from:
            return True
        if not created:
            return True
        return str(created) <= self.enforced_from

    def _section_spans(self, text: str) -> list[tuple[str, str]]:
        """(heading_text, chunk_through_next_heading) for every heading in text,
        skipping headings whose own text IS a placeholder (e.g. the H1 title line
        '# <!-- REQUIRED: title --> ') -- those are caught by flat placeholder
        scanning, not section-presence checking; a placeholder-titled heading has
        no fixed name to check an instance against."""
        headings = [(m.start(), m.group(2).strip()) for m in SECTION_HEADING_RE.finditer(text)]
        spans = []
        for i, (start, title) in enumerate(headings):
            if REQUIRED_PLACEHOLDER_RE.search(title) or OPTIONAL_PLACEHOLDER_RE.search(title):
                continue
            end = headings[i + 1][0] if i + 1 < len(headings) else len(text)
            spans.append((title, text[start:end]))
        return spans

    def required_sections(self) -> list[str]:
        """Fixed-title headings whose chunk (through the next heading) contains at
        least one REQUIRED placeholder -- these must survive, by exact title, in
        any instance minted from this leg (deletion = visible MISSING-SECTION).

        "Minted from this leg" is the whole scope: pair this with grandfathers()
        before reporting, or the mint-time contract gets applied retroactively to
        entries written before the scaffold existed."""
        # A heading that IS a mint token (`# <<MINT:title>>`, the document
        # template's H1) is substituted at mint, so its literal can never
        # appear in a stamped instance; requiring it made every new `document`
        # fail its own validator by construction. Found by Po on the founder's
        # test of the v1.96 box (Finding 8, 2026-09-09): the leg carried
        # `enforced_from: 2026-07-13` and every shipped document predated it,
        # so the defect was invisible until a stranger minted the first one.
        return [title for title, chunk in self._section_spans(self.body_text)
                if REQUIRED_PLACEHOLDER_RE.search(chunk)
                and not MINT_TOKEN_RE.search(title)]

    def optional_sections(self) -> list[str]:
        """Fixed-title headings marked OPTIONAL and carrying no REQUIRED placeholder
        of their own -- deletion is normal, not a defect."""
        return [title for title, chunk in self._section_spans(self.body_text)
                if OPTIONAL_PLACEHOLDER_RE.search(chunk) and not REQUIRED_PLACEHOLDER_RE.search(chunk)]

    def enum_hints(self) -> dict[str, list[str]]:
        """field -> allowed values, from inline '# one of: a | b | c' comments in
        the frontmatter template (the contract's stated enum-hint mechanism).
        Best-effort: only fields carrying the literal hint are checked; fields
        stamped with a fixed legal-birth default (no inline hint) are not."""
        hints: dict[str, list[str]] = {}
        for line in self.frontmatter_text.splitlines():
            m = ENUM_HINT_RE.match(line)
            if m:
                hints[m.group(1)] = [v.strip() for v in m.group(2).split("|")]
        return hints


# ---------------------------------------------------------------------------
# The shared capsule resolver (f015219a69e7, Studio-authored record types)
# ---------------------------------------------------------------------------
# ONE function answers "which capsule governs this type here?" for every caller:
# the registry generator, the mint, check-one, the validator and the readers
# that used to derive a type from a capsule filename. Before it, each built
# `tropo-<type>.capsule.md` by hand, so a Studio's own capsule was invisible to
# all of them at once (MindBridge found all four closures on its first try).
#
# A file named `tropo-<x>.capsule.md` is Tropo's and declares x (by `name:` or by
# its filename). Any other `<prefix>-<x>.capsule.md` is the Studio's and must
# declare `name: x`; a prefix of `tropo` in any spelling is Tropo's, never a
# Studio's, so `Tropo-x.capsule.md` governs nothing and is reported.

CAPSULES_REL = Path("vault/capsules")
CAPSULE_SUFFIX = ".capsule.md"
#: Discovery reads EVERY capsule front matter here, not only Tropo's own.
CAPSULE_DISCOVERY_GLOB = "*.capsule.md"
#: Tropo's own files: an upgrade overwrites them (Mike's upgrade rule, f015e1ba1832).
TROPO_CAPSULE_PREFIX = "tropo-"
TROPO_CAPSULE_GLOB = "tropo-*.capsule.md"
#: The registry's top-level provenance names the discovery actually performed.
REGISTRY_SOURCE = f"{CAPSULES_REL.as_posix()}/{CAPSULE_DISCOVERY_GLOB} frontmatter"
ORIGIN_TROPO = "tropo"
ORIGIN_STUDIO = "studio"


@dataclass(frozen=True)
class CapsuleDeclaration:
    """One readable capsule-definition and the type name it declares."""

    path: Path            # vault_root / vault/capsules/<file>, spelled as the caller spelled the root
    rel: str              # vault/capsules/<file>
    name: str             # the declared type (a tropo- file may take it from its filename)
    origin: str           # ORIGIN_TROPO or ORIGIN_STUDIO
    status: str           # the declared status as text ('' when absent)
    frontmatter: dict     # the parsed front matter: read it, never mutate it
    sha256: str           # of the capsule's bytes (the registry's capsule_sha256)


@dataclass(frozen=True)
class CapsuleEntry:
    """One vault/capsules/*.capsule.md file as discovery read it."""

    path: Path
    rel: str
    declaration: "CapsuleDeclaration | None"
    error: "str | None"   # why the file declares nothing usable, or None
    fatal: bool           # a broken tropo- file still stops the generator, as it always did
    claims: "str | None" = None   # the name a refused file declares, when it declares one


@dataclass(frozen=True)
class CapsuleCollision:
    """A Studio capsule and a Tropo capsule declaring one name: never a refusal."""

    name: str
    effective: CapsuleDeclaration
    inactive: tuple

    def describe(self) -> str:
        others = "; ".join(f"{d.rel} ({d.origin}, status {d.status or 'none'}) is inactive"
                           for d in self.inactive)
        return (f"type {self.name!r} is declared by a Studio and a Tropo capsule: "
                f"{self.effective.rel} ({self.effective.origin}, status "
                f"{self.effective.status or 'none'}) governs; {others} (state order, "
                "f015219a69e7 AC10; nothing flips automatically: preview with "
                "tropo-generate-mint-registry.py --adoption-preflight)")


@dataclass(frozen=True)
class CapsuleDiscovery:
    entries: tuple        # every matching file, in filename order
    effective: dict       # type name -> the CapsuleDeclaration that governs it
    refusals: dict        # type name -> why no capsule can govern it (both files named)
    missing_dir: bool = False
    collisions: tuple = ()   # CapsuleCollision, one per Studio/Tropo shared name

    @property
    def declarations(self) -> tuple:
        return tuple(e.declaration for e in self.entries if e.declaration is not None)

    @property
    def malformed(self) -> tuple:
        """(rel, reason) for each file reported and skipped rather than fatal."""
        return tuple((e.rel, e.error) for e in self.entries if e.error and not e.fatal)

    def entry_named(self, filename: str) -> "CapsuleEntry | None":
        return next((e for e in self.entries if e.path.name == filename), None)


#: Discovery keyed by the caller's root spelling and a stat signature of every
#: matching file. Reading every capsule once per process is the point; reading a
#: stale answer is not: a capsule added, removed, rewritten or touched changes the
#: signature, so the next resolve after a fixture writes one sees it.
_DISCOVERY_CACHE: dict = {}
_DISCOVERY_CACHE_LIMIT = 32


def clear_capsule_cache() -> None:
    """Forget every cached discovery (the signature makes this rarely needed)."""
    _DISCOVERY_CACHE.clear()


def _capsule_listing(capsules_dir: Path):
    """The discovery glob's matches with their lstat signature, in name order."""
    try:
        items = list(os.scandir(capsules_dir))
    except OSError:
        return None
    listing = []
    for item in items:
        if not fnmatch.fnmatchcase(item.name, CAPSULE_DISCOVERY_GLOB):
            continue
        try:
            st = item.stat(follow_symlinks=False)
            listing.append((item.name, st.st_mode, st.st_ino, st.st_size,
                            st.st_mtime_ns, st.st_ctime_ns))
        except OSError:
            listing.append((item.name, None, None, None, None, None))
    listing.sort(key=lambda row: row[0])
    return tuple(listing)


def _studio_capsule_name_problem(stem: str, declared: object) -> "str | None":
    """Why a non-tropo- capsule cannot be a Studio's, or None when it can."""
    if stem.lower() == "tropo" or stem.lower().startswith(TROPO_CAPSULE_PREFIX):
        return ("the prefix 'tropo' is Tropo's in any spelling and never a Studio's; "
                "Tropo's own capsules are named exactly tropo-<type>.capsule.md, so this "
                "file governs nothing")
    if not isinstance(declared, str) or not declared:
        return ("a Studio capsule must declare name: <type> (only a tropo-<type> capsule "
                "may take its type from its filename)")
    if not stem.endswith("-" + declared) or len(stem) <= len(declared) + 1:
        return (f"declares name {declared!r} but its filename does not end "
                f"-{declared}{CAPSULE_SUFFIX} (a Studio capsule is named "
                f"<prefix>-<type>{CAPSULE_SUFFIX})")
    return None


def _read_capsule_entry(vault_root: Path, capsule_path: Path) -> CapsuleEntry:
    capsule_rel = capsule_path.relative_to(vault_root)
    name = capsule_path.name
    tropo = name.startswith(TROPO_CAPSULE_PREFIX)

    def refused(reason: str, claims: "str | None" = None) -> CapsuleEntry:
        return CapsuleEntry(capsule_path, capsule_rel.as_posix(), None, reason, tropo, claims)

    try:
        strict = _strict_regular_file(vault_root, capsule_rel, "capsule_path")
        raw = strict.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise TemplateLegError(f"{capsule_rel} is not UTF-8") from exc
        fm = _frontmatter_mapping(text, strict)
    except TemplateLegError as exc:
        return refused(str(exc))
    except OSError as exc:
        return refused(f"{capsule_rel} cannot be read: {exc}")
    if fm.get("type") != "capsule-definition":
        return CapsuleEntry(capsule_path, capsule_rel.as_posix(), None, None, False)
    declared = fm.get("name")
    stem = name[: -len(CAPSULE_SUFFIX)]
    if tropo:
        filename_type = stem[len(TROPO_CAPSULE_PREFIX):]
        if declared not in (None, "") and declared != filename_type:
            return refused(
                f"{name} declares name {declared!r}, "
                f"which disagrees with filename type {filename_type!r}",
                declared if isinstance(declared, str) else None,
            )
        type_name = declared if isinstance(declared, str) and declared else filename_type
        origin = ORIGIN_TROPO
    else:
        problem = _studio_capsule_name_problem(stem, declared)
        if problem is not None:
            return refused(f"{name}: {problem}")
        type_name = declared
        origin = ORIGIN_STUDIO
    status = fm.get("status")
    declaration = CapsuleDeclaration(
        path=capsule_path,
        rel=capsule_rel.as_posix(),
        name=type_name,
        origin=origin,
        status="" if status is None else str(status),
        frontmatter=fm,
        sha256=_sha256(raw),
    )
    return CapsuleEntry(capsule_path, capsule_rel.as_posix(), declaration, None, False)


def resolution_rank(decl: CapsuleDeclaration) -> int:
    """AC10's state order; the lower rank governs. Never the order files sort in.

    (1) a locked Studio capsule, (2) a locked or active Tropo capsule, (3) a draft
    (Studio, then Tropo), (4) a retired one (Studio, then Tropo). `active` is
    Tropo's compatibility status only: on a Studio capsule it is not the
    principal's lock, so it ranks with any other status the order does not name,
    after retired (Studio, then Tropo). Studio ranks are even and Tropo's odd, so
    a Studio/Tropo pair never ties."""
    studio = decl.origin == ORIGIN_STUDIO
    status = decl.status
    if studio and status == "locked":
        return 0
    if not studio and status in ("locked", "active"):
        return 1
    if status == "draft":
        return 2 if studio else 3
    if status == "retired":
        return 4 if studio else 5
    return 6 if studio else 7


def _resolve_declarations(entries: tuple) -> tuple[dict, dict, tuple]:
    """(effective, refusals, collisions) by declared name.

    Two capsules of one origin declaring a name cannot be decided between, so
    the name is refused with both files named. A Studio and a Tropo capsule
    sharing a name is never a refusal: resolution_rank chooses."""
    by_name: dict = {}
    for entry in entries:
        if entry.declaration is not None:
            by_name.setdefault(entry.declaration.name, []).append(entry.declaration)
    effective: dict = {}
    refusals: dict = {}
    collisions: list = []
    for type_name, group in by_name.items():
        if len(group) == 1:
            effective[type_name] = group[0]
            continue
        studio = [d for d in group if d.origin == ORIGIN_STUDIO]
        tropo = [d for d in group if d.origin == ORIGIN_TROPO]
        same = studio if len(studio) > 1 else tropo if len(tropo) > 1 else None
        if same is not None:
            refusals[type_name] = (
                f"duplicate capsule type {type_name!r}: {same[0].path.name} and "
                f"{same[1].path.name} are both {same[0].origin} capsules, and no rule "
                "decides between two of one origin; rename or remove one (a Studio "
                "capsule and a Tropo capsule may share a name, f015219a69e7 AC2)"
            )
            continue
        winner = min(group, key=resolution_rank)
        effective[type_name] = winner
        collisions.append(CapsuleCollision(
            type_name, winner, tuple(d for d in group if d is not winner)))
    return effective, refusals, tuple(sorted(collisions, key=lambda c: c.name))


def _name_tropo_twins(entries: tuple) -> tuple:
    """A tropo- file whose declared name disagrees with its filename and matches
    another Tropo capsule's is two Tropo capsules declaring one name: say so,
    naming both files, rather than only the disagreement."""
    tropo_names = {e.declaration.name: e.declaration for e in entries
                   if e.declaration is not None and e.declaration.origin == ORIGIN_TROPO}
    named = []
    for entry in entries:
        twin = tropo_names.get(entry.claims) if entry.fatal and entry.claims else None
        if twin is not None:
            entry = replace(entry, error=(
                f"duplicate capsule type {entry.claims!r}: {twin.path.name} and "
                f"{entry.path.name} are both tropo capsules declaring it; {entry.error}"))
        named.append(entry)
    return tuple(named)


def discover_capsules(vault_root: Path) -> CapsuleDiscovery:
    """Read every vault/capsules/*.capsule.md front matter, once per change."""
    vault_root = Path(vault_root)
    capsules_dir = vault_root / CAPSULES_REL
    listing = _capsule_listing(capsules_dir) if capsules_dir.is_dir() else None
    if listing is None:
        return CapsuleDiscovery(entries=(), effective={}, refusals={}, missing_dir=True)
    key = os.fspath(vault_root)
    cached = _DISCOVERY_CACHE.get(key)
    if cached is not None and cached[0] == listing:
        return cached[1]
    entries = _name_tropo_twins(tuple(
        _read_capsule_entry(vault_root, capsules_dir / row[0]) for row in listing
    ))
    effective, refusals, collisions = _resolve_declarations(entries)
    discovery = CapsuleDiscovery(entries=entries, effective=effective, refusals=refusals,
                                 collisions=collisions)
    if key not in _DISCOVERY_CACHE and len(_DISCOVERY_CACHE) >= _DISCOVERY_CACHE_LIMIT:
        _DISCOVERY_CACHE.pop(next(iter(_DISCOVERY_CACHE)))
    _DISCOVERY_CACHE[key] = (listing, discovery)
    return discovery


def effective_capsule(vault_root: Path, type_name: str) -> "CapsuleDeclaration | None":
    """THE effective-capsule predicate: the one capsule that governs `type_name`.

    None when no capsule declares the name. Raises TemplateLegError when no
    capsule can govern it because the declarations conflict; the message names
    both files. Every caller asks this, so no caller can choose differently."""
    discovery = discover_capsules(vault_root)
    refusal = discovery.refusals.get(type_name)
    if refusal is not None:
        raise TemplateLegError(refusal)
    return discovery.effective.get(type_name)


def capsule_path_for_type(vault_root: Path, type_name: str) -> Path:
    """The capsule that governs `type_name` here (the shared resolver).

    When no readable capsule declares the name, the Tropo spelling is returned,
    exactly as before, so a caller's own existence check still reports a missing
    or unreadable capsule the way it always did."""
    governing = effective_capsule(vault_root, type_name)
    if governing is not None:
        return governing.path
    return vault_root / CAPSULES_REL / f"{TROPO_CAPSULE_PREFIX}{type_name}{CAPSULE_SUFFIX}"


def is_effective_capsule(vault_root: Path, capsule_path: Path) -> bool:
    """Whether this capsule file is the one that governs the type it declares.

    For a reader that walks capsule files (the lifecycle loaders): an inactive
    twin is not effective, and neither is any file of a name two capsules of one
    origin claim. A tropo- file the resolver cannot read declares its type by its
    filename and stays readable, as before, unless another capsule governs that
    type; the reader then reports its own parse error exactly as it always did."""
    discovery = discover_capsules(vault_root)
    filename = Path(capsule_path).name
    entry = discovery.entry_named(filename)
    decl = entry.declaration if entry is not None else None
    if decl is None:
        if not filename.startswith(TROPO_CAPSULE_PREFIX) or not filename.endswith(CAPSULE_SUFFIX):
            return False
        type_name = filename[len(TROPO_CAPSULE_PREFIX):-len(CAPSULE_SUFFIX)]
        if type_name in discovery.refusals:
            return False
        governing = discovery.effective.get(type_name)
        return governing is None or governing.path.name == filename
    if decl.name in discovery.refusals:
        return False
    governing = discovery.effective.get(decl.name)
    return governing is not None and governing.path.name == filename


# ---------------------------------------------------------------------------
# The draft gate (f015219a69e7 AC3) and the draft-only plant path (AC4)
# ---------------------------------------------------------------------------
# The locked capsule of capsules says mint refuses a capsule that is draft or
# retired; until this gate nothing read a capsule's status, so the lock gated
# nothing (latent: no shipped draft or retired capsule declares a mint mode). A
# capsule's declared mint mode holds only at its principal's lock.

#: The statuses at which a capsule's declared mint mode holds. `active` is Tropo's
#: compatibility status for its existing active capsules and only Tropo's: on a
#: Studio capsule it is not the principal's lock.
TROPO_MINTING_STATUSES = frozenset({"locked", "active"})
STUDIO_MINTING_STATUSES = frozenset({"locked"})
#: A Studio capsule's lock is also recorded: who locked it, and when.
STUDIO_LOCK_FIELDS = ("locked_by", "locked_at")
#: The one status the plant test is for: a draft (a retired capsule is offered none).
PLANT_STATUS = "draft"
#: A capsule's optional `mint_basename`, and its one value.
MINT_BASENAME_CAPSULE = "capsule"
MINT_BASENAMES = frozenset({MINT_BASENAME_CAPSULE})


def mint_blocked_reason(decl: CapsuleDeclaration) -> "str | None":
    """Why this capsule's declared mint mode does not hold here, or None when it does.

    The registry row of a blocked capsule is disabled, and carries this text as
    `mint_blocked` only where the capsule declared a non-disabled mode (AC1 (c)).
    A tropo- capsule's mode holds at status locked or active; a Studio capsule's
    only at status locked, with its lock recorded (locked_by and locked_at set).
    Whether locked_by names the principal is the validator's judgment (a WARN),
    and the fields' shape its ERROR; the gate asks only that the lock be recorded."""
    status = decl.status
    if decl.origin == ORIGIN_TROPO:
        holds = status in TROPO_MINTING_STATUSES
    else:
        holds = status in STUDIO_MINTING_STATUSES
    if not holds:
        return f"capsule status {status or 'none'}"
    if decl.origin == ORIGIN_STUDIO:
        unrecorded = [field for field in STUDIO_LOCK_FIELDS
                      if decl.frontmatter.get(field) is None or not str(decl.frontmatter.get(field)).strip()]
        if unrecorded:
            return f"capsule status {status} without {' and '.join(unrecorded)}"
    return None


COMPATIBLE_VERSIONS_FIELD = "compatible_capsule_versions"


def _compatible_versions(capsule_fm: dict, capsule_name: str) -> tuple[str, ...]:
    """The capsule's declared compatible stamps, refused loudly when malformed.

    Each entry must be a quoted version string. A bare YAML number is refused rather than
    coerced: `4.10` unquoted reads as the float 4.1, so a silent str() would accept the
    wrong stamp. Absent or empty means the capsule accepts its own version only, which is
    the behaviour every capsule had before f015f273c38c."""
    raw = capsule_fm.get(COMPATIBLE_VERSIONS_FIELD)
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(
        isinstance(v, str) and SEMVER_RE.fullmatch(v) for v in raw
    ):
        raise TemplateLegError(
            f"capsule {capsule_name} {COMPATIBLE_VERSIONS_FIELD} must be a list of quoted "
            f"version strings (for example ['0.1']); found {raw!r}"
        )
    return tuple(raw)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _frontmatter_mapping(text: str, path: Path) -> dict:
    if not text.startswith("---\n"):
        raise TemplateLegError(f"{path.name} has no leading YAML frontmatter block")
    end = text.find("\n---", 4)
    if end == -1:
        raise TemplateLegError(f"{path.name}'s YAML frontmatter block is unterminated")
    try:
        value = yaml.safe_load(text[4:end])
    except yaml.YAMLError as exc:
        raise TemplateLegError(f"{path.name} has invalid YAML frontmatter: {exc}") from exc
    if not isinstance(value, dict):
        raise TemplateLegError(f"{path.name}'s YAML frontmatter is not a mapping")
    return value


def _studio_relative_path(vault_root: Path, raw: object, field: str) -> Path:
    if not isinstance(raw, str) or not raw:
        raise TemplateLegError(f"{field} must be a non-empty Studio-relative path")
    rel = Path(raw)
    if rel.is_absolute() or ".." in rel.parts or "." in rel.parts:
        raise TemplateLegError(f"{field} {raw!r} is not a canonical Studio-relative path")
    if rel.as_posix() != raw:
        raise TemplateLegError(f"{field} {raw!r} is not canonical POSIX path syntax")
    resolved = (vault_root / rel).resolve()
    try:
        resolved.relative_to(vault_root.resolve())
    except ValueError as exc:
        raise TemplateLegError(f"{field} {raw!r} escapes the Studio root") from exc
    return rel


def _strict_regular_file(
    vault_root: Path,
    rel: Path,
    field: str,
    *,
    home: Path | None = None,
) -> Path:
    """Return a root-contained regular file without following symlink components."""
    root = vault_root.resolve(strict=True)
    if rel.is_absolute():
        raise TemplateLegError(f"{field} must be Studio-relative")
    logical = vault_root / rel
    cursor = vault_root
    try:
        for part in rel.parts:
            cursor = cursor / part
            mode = cursor.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise TemplateLegError(f"{field} {rel.as_posix()!r} contains a symlink")
    except FileNotFoundError as exc:
        raise TemplateLegError(f"{field} is missing at {rel.as_posix()}") from exc
    except OSError as exc:
        raise TemplateLegError(f"{field} cannot be inspected at {rel.as_posix()}: {exc}") from exc
    if not stat.S_ISREG(logical.lstat().st_mode):
        raise TemplateLegError(f"{field} {rel.as_posix()!r} is not a regular file")
    resolved = logical.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise TemplateLegError(f"{field} {rel.as_posix()!r} escapes the Studio root") from exc
    if home is not None:
        try:
            resolved.relative_to((vault_root / home).resolve(strict=True))
        except ValueError as exc:
            raise TemplateLegError(
                f"{field} must live under {home.as_posix()}"
            ) from exc
    return logical


def _strict_directory(
    vault_root: Path,
    rel: Path,
    field: str,
) -> Path:
    """Return a root-contained directory without following symlink components."""
    root = vault_root.resolve(strict=True)
    if rel.is_absolute():
        raise TemplateLegError(f"{field} must be Studio-relative")
    logical = vault_root / rel
    cursor = vault_root
    try:
        for part in rel.parts:
            cursor = cursor / part
            mode = cursor.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise TemplateLegError(f"{field} {rel.as_posix()!r} contains a symlink")
    except FileNotFoundError as exc:
        raise TemplateLegError(f"{field} is missing at {rel.as_posix()}") from exc
    except OSError as exc:
        raise TemplateLegError(
            f"{field} cannot be inspected at {rel.as_posix()}: {exc}"
        ) from exc
    if not stat.S_ISDIR(logical.lstat().st_mode):
        raise TemplateLegError(f"{field} {rel.as_posix()!r} is not a directory")
    resolved = logical.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise TemplateLegError(f"{field} {rel.as_posix()!r} escapes the Studio root") from exc
    return logical


def _mint_token_names(scaffold: str, source: object) -> set[str]:
    """Return token names while rejecting every malformed ``<<MINT:`` form."""
    names: set[str] = set()
    cursor = 0
    while True:
        start = scaffold.find(MINT_TOKEN_OPEN, cursor)
        if start == -1:
            break
        match = MINT_TOKEN_RE.match(scaffold, start)
        if match is None:
            end = scaffold.find("\n", start)
            if end == -1:
                end = min(len(scaffold), start + 80)
            rendered = scaffold[start:end]
            raise TemplateLegError(
                f"{source} has malformed mint token form {rendered!r}; "
                "expected <<MINT:lowercase_name>>"
            )
        names.add(match.group(1))
        cursor = match.end()
    return names


def _exact_mint_tokens(scaffold: str, source: object) -> None:
    tokens = _mint_token_names(scaffold, source)
    unknown = sorted(tokens - MINT_TOKEN_NAMES - MINT_OPTIONAL_TOKENS)
    missing = sorted(MINT_TOKEN_NAMES - tokens)
    if unknown or missing:
        details = []
        if unknown:
            details.append(f"unknown {unknown}")
        if missing:
            details.append(f"missing {missing}")
        raise TemplateLegError(
            f"{source} has an invalid mint token set ({'; '.join(details)}); "
            f"exactly {sorted(MINT_TOKEN_NAMES)} are required"
        )


#: What a capsule's row can raise: its own TemplateLegError; a companion that cannot be
#: read (a permission, a vanished file: an OSError); and a value the path calls cannot
#: take, a ValueError (an embedded null byte, a character the file system cannot encode:
#: UnicodeError is one, and so is TemplateLegError, which is named for the reader).
_ROW_PROBLEMS = (TemplateLegError, OSError, ValueError)


def _capsule_registry_rows(vault_root: Path) -> list[dict]:
    """One row per type, from the capsule the shared resolver says governs it.

    Discovery reads every vault/capsules/*.capsule.md. A broken tropo- file stops
    the run as it always did; a malformed Studio capsule is skipped here (the
    generator's CLI and the validator name it, with its reason) so every other
    type still mints. The image manifest is never an input: in a source build
    the registry is regenerated before the manifest exists (f015219a69e7 AC2).

    A row-level problem stays local to a Studio capsule too (f015219a69e7's risk
    list: only a same-origin collision stops the run): the retired boolean
    mintable, an invalid mint_mode, no version, and, for a capsule the draft gate
    lets through, its binding (a missing field, a companion absent or drifted, a
    wrong token set, a missing output home). That capsule is left out, so its type
    does not mint; `studio_registry_skips` names it by file and reason. The same
    problem in a tropo- capsule still stops the run exactly as before: a broken
    shipped capsule fails the build loudly."""
    discovery = discover_capsules(vault_root)
    if discovery.missing_dir:
        raise TemplateLegError(f"capsule directory is missing at {CAPSULES_REL}")
    # Only two capsules of ONE origin declaring a name stop the run. A Studio and
    # a Tropo capsule sharing one never does (AC10): the state order chose, and
    # the CLI reports both files.
    stop_on = discovery.refusals
    rows: list[dict] = []
    for entry in discovery.entries:
        if entry.error is not None:
            if entry.fatal:
                raise TemplateLegError(entry.error)
            continue
        decl = entry.declaration
        if decl is None:
            continue  # not a capsule-definition
        if decl.name in stop_on:
            raise TemplateLegError(stop_on[decl.name])
        governing = effective_capsule(vault_root, decl.name)
        if governing is None or governing.path != decl.path:
            continue  # another capsule governs this name
        try:
            rows.append(_capsule_registry_row(vault_root, decl))
        except _ROW_PROBLEMS:
            if decl.origin != ORIGIN_STUDIO:
                raise
            continue  # local to this Studio capsule: named by studio_registry_skips
    return sorted(rows, key=lambda row: row["type"])


def studio_registry_skips(vault_root: Path) -> tuple:
    """(rel, type, reason) for each Studio capsule the registry leaves out for a
    row-level problem of its own (see _capsule_registry_rows), in filename order.

    The same predicate as the row builder, asked per effective Studio capsule, so it
    never depends on a tropo- capsule's health: the generator's CLI and the
    validator report each one, and the mint's refusal names it."""
    discovery = discover_capsules(vault_root)
    skips = []
    for decl in discovery.declarations:
        if decl.origin != ORIGIN_STUDIO or decl.name in discovery.refusals:
            continue
        governing = discovery.effective.get(decl.name)
        if governing is None or governing.path != decl.path:
            continue
        try:
            _capsule_registry_row(vault_root, decl)
        except _ROW_PROBLEMS as exc:
            skips.append((decl.rel, decl.name, str(exc)))
    return tuple(skips)


def _studio_skip_refusal(vault_root: Path, type_name: str) -> "str | None":
    """The refusal for a type whose Studio capsule the registry leaves out: the file,
    its problem and the way back. None when the type's capsule is not so skipped."""
    for rel, name, reason in studio_registry_skips(vault_root):
        if name == type_name:
            return (f"type {type_name!r} does not mint: its capsule {rel} is left out of the mint "
                    f"registry ({reason}); fix the capsule, then regenerate the registry "
                    "(tropo-generate-mint-registry.py).")
    return None


def _capsule_registry_row(vault_root: Path, decl: CapsuleDeclaration) -> dict:
    capsule_path = decl.path
    fm = decl.frontmatter
    type_name = decl.name
    if "mintable" in fm:
        raise TemplateLegError(
            f"{capsule_path.name} uses retired boolean mintable; "
            "declare mint_mode: human | system-only | disabled"
        )
    mint_mode = fm.get("mint_mode", "disabled")
    if not isinstance(mint_mode, str) or mint_mode not in MINT_MODES:
        raise TemplateLegError(
            f"{capsule_path.name} has invalid mint_mode {mint_mode!r}"
        )
    capsule_version = str(fm.get("version", ""))
    if not capsule_version:
        raise TemplateLegError(
            f"{capsule_path.name} has no version for registry binding"
        )
    # f015219a69e7 AC3, the draft gate: the declared mode holds only at the
    # principal's lock. A blocked row is disabled and carries no binding (the plant
    # path reads a draft's binding from its capsule), and says why only where the
    # capsule declared a mode, so a draft or retired capsule that declares none
    # keeps its row byte for byte (AC1 (c)).
    gate_reason = mint_blocked_reason(decl)
    row = {
        "type": type_name,
        "mint_mode": mint_mode if gate_reason is None else "disabled",
        "capsule_path": decl.rel,
        "capsule_version": capsule_version,
        "capsule_sha256": decl.sha256,
    }
    if gate_reason is not None:
        if mint_mode != "disabled":
            row["mint_blocked"] = gate_reason
        return row
    if mint_mode != "disabled":
        row.update(_validated_binding(vault_root, decl, mint_mode))
    return row


def _validated_binding(vault_root: Path, decl: CapsuleDeclaration, mint_mode: str) -> dict:
    """The four binding fields a capsule declares, each checked: the companion is a
    contained regular file under vault/capsules/templates whose sha256 is the declared
    one and whose token set is exact, and the output home is a contained directory.
    The registry row of a capsule that mints takes these; so does a draft's plant test."""
    capsule_path = decl.path
    fm = decl.frontmatter
    missing = [
        field
        for field in MINT_BINDING_FIELDS
        if field not in fm or fm[field] in (None, "")
    ]
    if missing:
        raise TemplateLegError(
            f"{capsule_path.name} is {mint_mode} but missing binding "
            f"field(s) {missing}"
        )
    template_rel = _studio_relative_path(
        vault_root, fm["mint_template"], "mint_template"
    )
    template_path = _strict_regular_file(
        vault_root,
        template_rel,
        "mint_template",
        home=MINT_TEMPLATE_HOME_REL,
    )
    template_raw = template_path.read_bytes()
    declared_hash = str(fm["mint_template_sha256"])
    if not re.fullmatch(r"[0-9a-f]{64}", declared_hash):
        raise TemplateLegError(
            f"{capsule_path.name} mint_template_sha256 is not 64 lowercase hex"
        )
    if declared_hash != _sha256(template_raw):
        raise TemplateLegError(
            f"{capsule_path.name} companion hash drift: declared "
            f"{declared_hash}, actual {_sha256(template_raw)}"
        )
    try:
        scaffold = template_raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TemplateLegError(
            f"companion template {template_rel} is not UTF-8"
        ) from exc
    _exact_mint_tokens(scaffold, template_rel)
    _studio_relative_path(
        vault_root, fm["mint_output_home"], "mint_output_home"
    )
    _strict_directory(
        vault_root,
        Path(str(fm["mint_output_home"])),
        "mint_output_home",
    )
    return {
        field: (
            str(fm[field])
            if field
            in ("mint_template_version", "mint_template_sha256")
            else fm[field]
        )
        for field in MINT_BINDING_FIELDS
    }


def build_mint_registry_bytes(vault_root: Path) -> bytes:
    """Build the deterministic, clock-free schema-v2 registry."""
    registry = {
        "generated_by": "argus-a144",
        "schema_version": MINT_REGISTRY_SCHEMA_VERSION,
        "source": REGISTRY_SOURCE,
        "types": _capsule_registry_rows(vault_root),
    }
    return (json.dumps(registry, indent=2, sort_keys=True) + "\n").encode("utf-8")


def load_mint_registry(vault_root: Path) -> list[dict]:
    """Load and prove the ahead-of-time registry is byte-current.

    The read and every shape check are lib/mint_registry_rows.read_registry's, the one reader
    the box harness also loads (f015e126ac0f phase 2, Argus A209); its refusal is raised here as
    a TemplateLegError with the same text. The byte-current proof stays here: it re-derives the
    registry from the capsules' YAML frontmatter."""
    try:
        rows, raw = _registry_rows.read_registry(vault_root)
    except _registry_rows.MintRegistryError as exc:
        raise TemplateLegError(str(exc)) from exc
    expected = build_mint_registry_bytes(vault_root)
    if raw != expected:
        raise TemplateLegError(
            f"mint registry at {MINT_REGISTRY_REL} is stale; regenerate it before "
            "listing or minting"
        )
    return rows


def list_mintable_types(vault_root: Path) -> list[str]:
    """Backward-compatible library name; returns human-mintable types only."""
    return sorted(
        row["type"]
        for row in load_mint_registry(vault_root)
        if row["mint_mode"] == "human"
    )



#: The retry the refusal prints, with its two blanks. The CLI fills them from the
#: caller's own --author and --title (`fill_retry_command`); a library caller sees
#: the placeholders, which say what goes there.
RETRY_AUTHOR_PLACEHOLDER = "<your-agent-slug>"
RETRY_TITLE_PLACEHOLDER = '"<what it is>"'
_RETRY_COMMAND = (
    "python3 vault/tools/tropo-mint-id.py --type document --author "
    + RETRY_AUTHOR_PLACEHOLDER + " --title " + RETRY_TITLE_PLACEHOLDER
)


def _mintable_hint(rows, required_mode: str) -> str:
    """Name the valid answers, always. A refusal that withholds the set it is
    checking against forces an ephemeral agent to guess, and a guessing agent
    is how a naming convention drifts (metis-g124, 2026-09-07).

    Name the way out too (f01571620d82). A MindBridge agent asked for `--type
    playbook`, was told the list, and stopped: nothing said that a complete governed
    document, born as `<slug>-<uid>.md` with its frontmatter, is one command away.
    It then took a bare uid with `--kind file` and hand-authored a file under a bare
    name. The retry is printed ONLY when `document` really is mintable here, so the
    refusal never advertises a command that would itself refuse."""
    ok = sorted(r["type"] for r in rows if r.get("mint_mode") == required_mode)
    if not ok:
        return f"No type currently carries mint_mode {required_mode!r}."
    hint = ("Types you CAN mint this way: " + ", ".join(ok)
            + ". (Same list: tropo-mint-id.py --list-types.)")
    if required_mode == "human" and "document" in ok:
        hint += (" No template for what you need? Mint a complete governed document, "
                 "named <slug>-<uid>.md with its frontmatter, with: " + _RETRY_COMMAND)
    return hint


def fill_retry_command(message: str, author, title) -> str:
    """Put the caller's own --author and --title into the retry the refusal printed,
    so it is runnable as written. Leaves a blank as its placeholder when the caller
    gave none, and leaves any message without the retry untouched."""
    import shlex

    if RETRY_AUTHOR_PLACEHOLDER not in message:
        return message
    if isinstance(author, str) and author.strip():
        message = message.replace(RETRY_AUTHOR_PLACEHOLDER, shlex.quote(author.strip()))
    if isinstance(title, str) and title.strip():
        message = message.replace(RETRY_TITLE_PLACEHOLDER, shlex.quote(title.strip()))
    return message


_TYPE_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def studio_type_path(type_name: "str | None" = None) -> str:
    """The Studio's own way to a type, said once for every refusal that offers it
    (f015219a69e7 AC7): the front door scaffolds a draft, a plant test proves it, the
    Studio's principal locks it. A refusal that knows which name the caller wanted
    names it; otherwise the placeholder says what goes there. No `python3
    vault/tools/` here: the document retry after it is the refusal's one runnable
    command line (f01571620d82), and this sentence sits before it."""
    title = type_name if isinstance(type_name, str) and _TYPE_NAME_RE.fullmatch(type_name) else "<type-name>"
    return ("This Studio may propose a type of its own: `tropo-mint-id.py --type capsule-definition "
            f"--title {title} --author {RETRY_AUTHOR_PLACEHOLDER}` scaffolds a draft capsule under the "
            "Studio's own prefix (never tropo-); fill its three legs, plant-test it with "
            "`--output-dir agents/<slug>/.tropo-capsule/workspace/<dir>`, and the Studio's principal "
            "locks it.")


def _registry_row(rows, type_name: str) -> "dict | None":
    return next((candidate for candidate in rows if candidate["type"] == type_name), None)


def _blocked_refusal(vault_root: Path, type_name: str, row: dict, rows, required_mode: str) -> str:
    """The refusal for a type whose capsule declares a mint mode that does not hold
    here (f015219a69e7 AC3): its capsule, its status and the way forward. A draft is
    offered its plant test; a retired capsule mints no new instance and is offered no
    plant cure; a Studio capsule that is active, or locked without its lock recorded,
    is told what the principal's lock is."""
    hint = _mintable_hint(rows, required_mode)
    propose = studio_type_path() + " " if required_mode == "human" else ""
    decl = effective_capsule(vault_root, type_name)
    if decl is None or decl.rel != row.get("capsule_path"):
        return (f"type {type_name!r} does not mint ({row.get('mint_blocked')}), and its capsule no "
                "longer matches the registry; regenerate the mint registry. " + hint)
    head = f"type {type_name!r} does not mint: its capsule {decl.rel} is status {decl.status or 'none'}"
    declared = decl.frontmatter.get("mint_mode", "disabled")
    regenerate = "the registry is regenerated (tropo-generate-mint-registry.py)"
    if decl.status == PLANT_STATUS:
        plant = (f"plant-test it with `tropo-mint-id.py --type {type_name} --author "
                 f"{RETRY_AUTHOR_PLACEHOLDER} --output-dir agents/<slug>/.tropo-capsule/workspace/<dir>`, "
                 "which stamps one instance into scratch and mints nothing real; ") if declared == "human" else ""
        return (head + ", and a draft mints no instance. The way on: fill its three legs (schema, template, "
                "verifier); " + plant + "then the Studio's principal locks it (status locked, with locked_by "
                f"and locked_at) and {regenerate}. " + propose + hint)
    if decl.status == "retired":
        return (head + ": a retired capsule mints no new instance, and no plant test is offered for it; its "
                "existing records stay verifiable (tropo-check-one <uid>). " + hint)
    if decl.origin == ORIGIN_STUDIO and decl.status in STUDIO_MINTING_STATUSES:
        unrecorded = " and ".join(field for field in STUDIO_LOCK_FIELDS
                                  if decl.frontmatter.get(field) is None
                                  or not str(decl.frontmatter.get(field)).strip())
        way = (f", but records no {unrecorded}: a Studio capsule mints only once its principal's lock is "
               f"recorded. The way on: the Studio's principal sets locked_by and locked_at, then {regenerate}. ")
    elif decl.origin == ORIGIN_STUDIO and decl.status == "active":
        way = (": active is Tropo's compatibility status, accepted only for a tropo- capsule, and is not the "
               "principal's lock. The way on: the Studio's principal locks it (status locked, with locked_by "
               f"and locked_at), then {regenerate}. ")
    else:
        way = (": a capsule's declared mint mode holds only at status locked (or active, for a tropo- "
               "capsule). ")
    return head + way + propose + hint


def _load_bound_mint_template(
    vault_root: Path, type_name: str, *, required_mode: str
) -> TemplateLeg:
    """Resolve one registry-selected companion and verify only its binding.

    The generated registry is the fast type-selection surface. Once selected,
    the capsule and companion hashes plus every flat binding field are checked
    before any UID is minted or output path is touched. Embedded §Template legs
    are deliberately not consulted here.
    """
    rows = load_mint_registry(vault_root)
    row = _registry_row(rows, type_name)
    # Every refusal below already holds `rows` -- the whole registry -- and used
    # to report only the failing type's internal mode. It knew every valid
    # answer at the moment it refused and threw it away, so the caller had to
    # discover --list-types separately or guess.
    #
    # metis-g124 guessed, on 2026-09-07: dropped to bare-identifier minting and
    # hand-named 68 governed files, which the founder caught. His ruling, and it
    # is the general one: "the tool should return valid codes and values for the
    # agent... agents are ephemeral, the tools are designed to make it effortless
    # and bulletproof." This same tool already does it right one refusal later,
    # naming agents/<agent>/.tropo-capsule/workspace when the output dir is
    # wrong -- and that refusal was complied with instantly. Same tool, both
    # behaviours, and the difference in outcome was 68 files.
    if row is None:
        expected = capsule_path_for_type(vault_root, type_name)
        if expected.is_file():
            # A Studio capsule left out for a problem of its own: regenerating alone
            # would not help, so the refusal names the file and the problem.
            skipped = _studio_skip_refusal(vault_root, type_name)
            if skipped is not None:
                raise TemplateLegError(skipped + " " + _mintable_hint(rows, required_mode))
            raise TemplateLegError(
                f"type {type_name!r} is governed but absent from the generated mint registry — "
                "regenerate the registry; mint refuses stale type selection"
            )
        raise TemplateLegError(
            f"unknown type {type_name!r}: no capsule or generated mint binding exists. "
            + (studio_type_path(type_name) + " " if required_mode == "human" else "")
            + _mintable_hint(rows, required_mode)
        )
    if row["mint_mode"] != required_mode:
        if "mint_blocked" in row:
            raise TemplateLegError(_blocked_refusal(vault_root, type_name, row, rows, required_mode))
        governing = effective_capsule(vault_root, type_name)
        where = (f" (its capsule {governing.rel} is status {governing.status or 'none'})"
                 if governing is not None else "")
        raise TemplateLegError(
            f"type {type_name!r} has mint_mode {row['mint_mode']!r}, not "
            f"{required_mode!r}{where}. "
            + (studio_type_path() + " " if required_mode == "human" else "")
            + _mintable_hint(rows, required_mode)
        )
    return _leg_from_binding(vault_root, type_name, row, required_mode=required_mode)


def _leg_from_binding(vault_root: Path, type_name: str, row: dict, *, required_mode: str) -> TemplateLeg:
    """Load the companion one binding names and verify every field of it: the
    capsule's bytes against the binding's capsule_sha256, its name, version, mode
    and binding fields, the companion's containment, hash and exact token set, and
    the output home. A registry row is one binding; a draft's own declared binding,
    for its plant test, is the other (f015219a69e7 AC4). Nothing here is skipped
    for either."""
    required_registry_fields = (
        "capsule_path",
        "capsule_version",
        "capsule_sha256",
        *MINT_BINDING_FIELDS,
    )
    missing = [field for field in required_registry_fields if field not in row]
    if missing:
        raise TemplateLegError(
            f"mint registry binding for {type_name!r} is incomplete: missing {missing}"
        )

    capsule_rel = _studio_relative_path(
        vault_root, row["capsule_path"], "registry capsule_path"
    )
    capsule_path = vault_root / capsule_rel
    capsule_path = _strict_regular_file(
        vault_root, capsule_rel, f"selected capsule for {type_name!r}"
    )
    capsule_raw = capsule_path.read_bytes()
    if _sha256(capsule_raw) != row["capsule_sha256"]:
        raise TemplateLegError(
            f"stale capsule hash for {type_name!r}; regenerate "
            f"{MINT_REGISTRY_REL.as_posix()} before minting"
        )
    try:
        capsule_text = capsule_raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TemplateLegError(f"selected capsule {capsule_rel} is not UTF-8") from exc
    capsule_fm = _frontmatter_mapping(capsule_text, capsule_path)
    if capsule_fm.get("name") != type_name:
        raise TemplateLegError(
            f"selected capsule {capsule_rel} declares name {capsule_fm.get('name')!r}, "
            f"not {type_name!r}"
        )
    if str(capsule_fm.get("version")) != str(row["capsule_version"]):
        raise TemplateLegError(
            f"capsule version drift for {type_name!r}; regenerate the mint registry"
        )
    if capsule_fm.get("mint_mode", "disabled") != required_mode:
        raise TemplateLegError(
            f"capsule binding drift for {type_name!r}: mint_mode changed"
        )
    for field in MINT_BINDING_FIELDS:
        if str(capsule_fm.get(field)) != str(row[field]):
            raise TemplateLegError(
                f"capsule binding drift for {type_name!r}: {field} does not match "
                "the generated mint registry"
            )

    template_rel = _studio_relative_path(
        vault_root, row["mint_template"], "mint_template"
    )
    template_path = _strict_regular_file(
        vault_root,
        template_rel,
        f"companion template for {type_name!r}",
        home=MINT_TEMPLATE_HOME_REL,
    )
    template_raw = template_path.read_bytes()
    template_hash = _sha256(template_raw)
    if template_hash != row["mint_template_sha256"]:
        raise TemplateLegError(
            f"stale template hash for {type_name!r}; update the capsule binding and "
            "regenerate the mint registry before minting"
        )
    try:
        scaffold = template_raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TemplateLegError(f"companion template {template_rel} is not UTF-8") from exc
    _exact_mint_tokens(scaffold, template_rel)
    if not scaffold.startswith("---\n"):
        raise TemplateLegError(
            f"companion template {template_rel} does not open with YAML frontmatter"
        )
    end = scaffold.find("\n---", 4)
    if end == -1:
        raise TemplateLegError(
            f"companion template {template_rel} has unterminated YAML frontmatter"
        )
    output_home = _studio_relative_path(
        vault_root, row["mint_output_home"], "mint_output_home"
    )
    _strict_directory(vault_root, output_home, "mint_output_home")
    # f015219a69e7 AC5: the capsule may name its instances otherwise. Read from the
    # capsule whose bytes the binding's capsule_sha256 just proved.
    basename = capsule_fm.get("mint_basename")
    if basename is not None and basename not in MINT_BASENAMES:
        raise TemplateLegError(
            f"capsule {capsule_rel} declares mint_basename {basename!r}; its one value is "
            f"{MINT_BASENAME_CAPSULE!r} (<mint_output_home>/<prefix>-<title-slug>{CAPSULE_SUFFIX}); "
            "omit it and a new instance is named <slug>-<uid>.md"
        )
    capsule_frontmatter = _capsule_frontmatter(
        capsule_text, capsule_path.name
    )
    enforced = ENFORCED_FROM_RE.search(capsule_frontmatter)
    enforced_version = ENFORCED_FROM_VERSION_RE.search(capsule_frontmatter)
    return TemplateLeg(
        capsule_path=capsule_path,
        capsule_type=type_name,
        capsule_version=str(row["capsule_version"]),
        scaffold=scaffold,
        frontmatter_text=scaffold[4:end],
        body_text=scaffold[end + 4:],
        enforced_from=enforced.group(1) if enforced else None,
        template_path=template_path,
        template_version=str(row["mint_template_version"]),
        output_home=output_home,
        mint_mode=required_mode,
        enforced_from_version=(
            enforced_version.group(1) if enforced_version else None
        ),
        compatible_versions=_compatible_versions(capsule_fm, capsule_path.name),
        basename=basename,
    )


def load_mint_template(vault_root: Path, type_name: str) -> TemplateLeg:
    """Load a human-mintable template; system-only and disabled types refuse."""
    return _load_bound_mint_template(
        vault_root, type_name, required_mode="human"
    )


def load_system_mint_template(vault_root: Path, type_name: str) -> TemplateLeg:
    """Explicit lifecycle-writer seam for a system-only template."""
    return _load_bound_mint_template(
        vault_root, type_name, required_mode="system-only"
    )


def load_scratch_template(vault_root: Path, type_name: str) -> TemplateLeg:
    """The leg an explicit scratch output_dir stamps from (f015219a69e7 AC4).

    A type that mints is its own registry leg, exactly as before. The one other
    case is a DRAFT: its disabled row carries no binding, so its plant test reads the
    binding the draft capsule itself declares (template path, version, sha256, the
    declared mode human) and then runs every check an ordinary mint runs on it.
    Anything else refuses exactly as the ordinary mint refuses: an unknown or
    disabled type, a Studio capsule not yet locked, and a retired capsule, which is
    offered no plant cure. The type does not become mintable: only a scratch
    destination reaches a draft, and the caller still requires it to be scratch."""
    rows = load_mint_registry(vault_root)
    row = _registry_row(rows, type_name)
    governing = effective_capsule(vault_root, type_name)
    if (row is None or row["mint_mode"] != "disabled" or governing is None
            or governing.status != PLANT_STATUS):
        return load_mint_template(vault_root, type_name)
    declared = governing.frontmatter.get("mint_mode", "disabled")
    if declared == "system-only":
        raise TemplateLegError(
            f"type {type_name!r} is a draft that declares mint_mode system-only "
            f"({governing.rel}): a system-only type is written by its own lifecycle tool alone and is "
            "never plant-tested through the generic door"
        )
    if declared != "human":
        raise TemplateLegError(
            f"type {type_name!r} is a draft whose capsule {governing.rel} declares mint_mode "
            f"{declared!r}, so it names no template to plant-test: declare mint_mode: human and the four "
            "mint_ binding fields (a companion under vault/capsules/templates and its sha256), regenerate "
            "the registry (tropo-generate-mint-registry.py), then plant-test it with --output-dir"
        )
    # The draft's own binding, every field checked as the registry checks a row.
    plant_binding = _validated_binding(vault_root, governing, declared)
    plant_binding.update(type=type_name, capsule_path=governing.rel,
                         capsule_version=str(governing.frontmatter.get("version", "")),
                         capsule_sha256=governing.sha256)
    return _leg_from_binding(vault_root, type_name, plant_binding, required_mode=declared)


def load_verifier_template(vault_root: Path, type_name: str) -> TemplateLeg:
    """Use a bound companion for human/system types; legacy disabled types embed."""
    capsule_path = capsule_path_for_type(vault_root, type_name)
    if capsule_path.exists() or capsule_path.is_symlink():
        capsule_rel = capsule_path.relative_to(vault_root)
        capsule_path = _strict_regular_file(
            vault_root,
            capsule_rel,
            f"capsule for verifier type {type_name!r}",
        )
        capsule_fm = _frontmatter_mapping(
            capsule_path.read_text(encoding="utf-8"), capsule_path
        )
        mode = capsule_fm.get("mint_mode", "disabled")
        if mode in ("human", "system-only"):
            # f015219a69e7 AC3/AC6: a type that stopped minting (retired, a draft, a
            # Studio capsule not yet locked) keeps verifying its records against the
            # binding its capsule declares; its disabled row carries none to load.
            stopped = effective_capsule(vault_root, type_name)
            if stopped is not None and mint_blocked_reason(stopped) is not None:
                return leg_for_declaration(vault_root, stopped)
        if mode == "human":
            return load_mint_template(vault_root, type_name)
        if mode == "system-only":
            return load_system_mint_template(vault_root, type_name)
        if mode != "disabled":
            raise TemplateLegError(
                f"capsule {capsule_path.name} has invalid mint_mode {mode!r}"
            )
    return load_template_leg(vault_root, type_name)


def load_instance_verifier_severities(vault_root: Path) -> dict[str, str]:
    """Read the generic instance-verifier tier's declared grades from the
    capsule-of-capsules (38c63381) §Generic Instance-Verifier Checks.

    Same shape as the `enforced_enums` idiom (core.capsule §Governance Rule 8):
    the capsule declares, the validator reads it straight from the capsule -- no
    derived registry, no second copy in tool code to drift out of sync.

    Returns {check_name: 'WARN'|'FAIL'|'ERROR'} for whatever the capsule declares.
    A name the capsule does not declare is simply absent; callers refuse to grade
    it rather than substituting a private default, because a private default is
    the second source of truth this whole mechanism exists to prevent.
    """
    path = vault_root / "vault" / "capsules" / CAPSULE_DEFINITION_CAPSULE
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return {}
    fm_end = text.find("\n---", 3) if text.startswith("---") else -1
    if fm_end == -1:
        return {}
    block = SEVERITY_BLOCK_RE.search(text[:fm_end])
    if not block:
        return {}
    return {
        m.group("check"): m.group("severity")
        for m in SEVERITY_ENTRY_RE.finditer(block.group("body"))
    }


def _capsule_frontmatter(capsule_text: str, capsule_name: str) -> str:
    if not capsule_text.startswith("---"):
        raise TemplateLegError(f"capsule {capsule_name} has no leading frontmatter block")
    end = capsule_text.find("\n---", 3)
    if end == -1:
        raise TemplateLegError(f"capsule {capsule_name}'s frontmatter block is unterminated")
    return capsule_text[:end]


def _parse_capsule_version(capsule_text: str, capsule_name: str) -> str:
    fm = _capsule_frontmatter(capsule_text, capsule_name)
    m = re.search(r"^[ \t]*version:\s*['\"]?([\w.]+)['\"]?\s*$", fm, re.MULTILINE)
    if not m:
        raise TemplateLegError(f"capsule {capsule_name} has no version: field in its frontmatter")
    return m.group(1)


def load_template_leg(vault_root: Path, type_name: str) -> TemplateLeg:
    """Resolve type -> capsule -> §Template leg, or raise TemplateLegError naming
    the governance path: no capsule -> propose a three-legged capsule (Mike locks);
    capsule but no §Template -> the leg is missing, un-mintable until authored."""
    path = capsule_path_for_type(vault_root, type_name)
    if not path.exists() and not path.is_symlink():
        raise TemplateLegError(
            f"no capsule governs type {type_name!r} (expected "
            f"{path.relative_to(vault_root)}). The registry is closed (Governed "
            f"Autonomy S2, walked Q1 law): propose a three-legged capsule (schema + "
            f"template + verifier) -- Mike locks it."
        )
    path = _strict_regular_file(
        vault_root,
        path.relative_to(vault_root),
        f"capsule for legacy type {type_name!r}",
    )
    return _embedded_leg(path, type_name)


def _embedded_leg(path: Path, type_name: str) -> TemplateLeg:
    """The §Template leg embedded in one capsule file (already strict-checked)."""
    capsule_text = path.read_text(encoding="utf-8")
    capsule_version = _parse_capsule_version(capsule_text, path.name)

    heading = TEMPLATE_HEADING_RE.search(capsule_text)
    if not heading:
        raise TemplateLegError(
            f"capsule {path.name} governs type {type_name!r} but has no §Template "
            f"leg -- un-mintable until one is authored per the Template-Leg Contract "
            f"(b933eafb)."
        )
    # First fenced block AFTER the heading -- not "up to the next ## heading", since
    # the scaffold's own body legitimately contains "## " sub-headings inside the
    # fence (a naive heading-bounded search truncates at the first one of those).
    fence = FENCE_RE.search(capsule_text, heading.end())
    if not fence:
        raise TemplateLegError(
            f"capsule {path.name}'s §Template section has no ~~~markdown-fenced "
            f"scaffold -- malformed leg, not the contract's format."
        )
    scaffold = fence.group(1)

    if not scaffold.startswith("---\n"):
        raise TemplateLegError(
            f"capsule {path.name}'s §Template scaffold does not open with a "
            f"frontmatter block ('---') -- malformed leg."
        )
    end = scaffold.find("\n---", 4)
    if end == -1:
        raise TemplateLegError(
            f"capsule {path.name}'s §Template scaffold has an unterminated "
            f"frontmatter block."
        )
    frontmatter_text = scaffold[4:end]
    body_text = scaffold[end + 4:]

    capsule_frontmatter = _capsule_frontmatter(capsule_text, path.name)
    enforced = ENFORCED_FROM_RE.search(capsule_frontmatter)
    enforced_version = ENFORCED_FROM_VERSION_RE.search(capsule_frontmatter)
    # Legacy capsules are read by regex, not parsed, and some predate strict YAML; parse
    # the frontmatter only when it declares compatibility, so a capsule that declares
    # nothing is read exactly as before (f015f273c38c).
    compatible: tuple[str, ...] = ()
    if re.search(rf"^{COMPATIBLE_VERSIONS_FIELD}:", capsule_frontmatter, re.MULTILINE):
        compatible = _compatible_versions(
            _frontmatter_mapping(capsule_text, path), path.name
        )

    return TemplateLeg(
        capsule_path=path,
        capsule_type=type_name,
        capsule_version=capsule_version,
        scaffold=scaffold,
        frontmatter_text=frontmatter_text,
        body_text=body_text,
        enforced_from=enforced.group(1) if enforced else None,
        enforced_from_version=(
            enforced_version.group(1) if enforced_version else None
        ),
        compatible_versions=compatible,
    )


def leg_for_declaration(vault_root: Path, decl: CapsuleDeclaration) -> TemplateLeg:
    """The scaffold ONE named capsule declares, whether or not it governs.

    For a read-only comparison against a capsule that is not the effective one
    (the adoption preflight, f015219a69e7 AC10). A capsule declaring a mint mode
    is read through its own companion binding, hash-checked; a disabled one
    through its embedded §Template leg. Never a mint path."""
    capsule_path = _strict_regular_file(vault_root, Path(decl.rel), f"capsule {decl.rel}")
    fm = decl.frontmatter
    mode = fm.get("mint_mode", "disabled")
    if mode == "disabled":
        return _embedded_leg(capsule_path, decl.name)
    missing = [f for f in MINT_BINDING_FIELDS if f not in fm or fm[f] in (None, "")]
    if missing:
        raise TemplateLegError(
            f"{capsule_path.name} is {mode} but missing binding field(s) {missing}")
    template_rel = _studio_relative_path(vault_root, fm["mint_template"], "mint_template")
    template_path = _strict_regular_file(
        vault_root, template_rel, f"companion template of {decl.rel}",
        home=MINT_TEMPLATE_HOME_REL)
    template_raw = template_path.read_bytes()
    if str(fm["mint_template_sha256"]) != _sha256(template_raw):
        raise TemplateLegError(
            f"{capsule_path.name} companion hash drift: declared "
            f"{fm['mint_template_sha256']}, actual {_sha256(template_raw)}")
    try:
        scaffold = template_raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TemplateLegError(f"companion template {template_rel} is not UTF-8") from exc
    if not scaffold.startswith("---\n") or scaffold.find("\n---", 4) == -1:
        raise TemplateLegError(
            f"companion template {template_rel} has no complete YAML frontmatter")
    end = scaffold.find("\n---", 4)
    capsule_frontmatter = _capsule_frontmatter(
        capsule_path.read_text(encoding="utf-8"), capsule_path.name)
    enforced = ENFORCED_FROM_RE.search(capsule_frontmatter)
    enforced_version = ENFORCED_FROM_VERSION_RE.search(capsule_frontmatter)
    return TemplateLeg(
        capsule_path=capsule_path,
        capsule_type=decl.name,
        capsule_version=str(fm.get("version", "")),
        scaffold=scaffold,
        frontmatter_text=scaffold[4:end],
        body_text=scaffold[end + 4:],
        enforced_from=enforced.group(1) if enforced else None,
        template_path=template_path,
        template_version=str(fm["mint_template_version"]),
        mint_mode=mode,
        enforced_from_version=enforced_version.group(1) if enforced_version else None,
    )


def generic_instance_findings(leg: TemplateLeg, instance_text: str, *, entry_type: str) -> list[str]:
    """The generic leg's verdict on one instance against ONE given leg.

    The checks check-one's generic tier runs (section presence under the leg's own
    grandfathering, a surviving REQUIRED placeholder, a stray mint token, the
    scaffold's enum hints), for a caller that must name the capsule rather than
    ask which one governs (the adoption preflight). Returns short reasons."""
    try:
        fm = _frontmatter_mapping(instance_text, Path("record"))
    except TemplateLegError as exc:
        return [f"STAMPED-YAML ({exc})"]
    findings: list[str] = []
    if not leg.grandfathers(fm.get("created"), fm.get("capsule_version")):
        found = find_sections(instance_text)
        findings += [f"MISSING-SECTION {title!r}" for title in leg.required_sections()
                     if title not in found]
    findings += [f"INCOMPLETE {text!r}"
                 for text in find_required_placeholders(instance_text, entry_type)]
    findings += [f"MALFORMED-MINT {stray}"
                 for stray in find_stray_mint_tokens(instance_text, entry_type)]
    for field, allowed in leg.enum_hints().items():
        actual = fm.get(field)
        if actual is not None and actual not in allowed:
            findings.append(f"INVALID-ENUM {field}={actual!r} not one of {allowed}")
    return findings


#: The latest date an instance can carry. A leg that grandfathers even an instance
#: created then grandfathers every instance stamped from it (f015219a69e7 AC8).
_LATEST_CREATED = "9999-12-31"


@dataclass(frozen=True)
class GenericContentChecks:
    """The content checks the generic tier applies to an instance stamped from one leg
    (f015219a69e7 AC8; Talos T110, builder S2). The stamp checks it applies to every
    instance of every leg alike (STAMPED-YAML, STAMPED-IDENTITY, CAPSULE-VERSION,
    MALFORMED-MINT, a REQUIRED comment an author typed) are not content checks."""

    placeholders: tuple    # the REQUIRED placeholders find_required_placeholders sees in the scaffold
    unseen_markers: int    # REQUIRED markers binding the scaffold it does not see (a code span, a
                           # fence, or a capsule's own §Template section), counted by the same rule
    sections: tuple        # required_sections(): each must be present in an instance
    sections_judged: bool  # False when grandfathers() exempts every instance stamped from the leg
    enum_hints: dict       # enum_hints(): field -> the values an instance's field must be one of


def generic_content_checks(leg: TemplateLeg) -> GenericContentChecks:
    """Read-only: what check-one's generic tier and generic_instance_findings can reject
    an instance stamped from `leg` for, on its content, read through the calls they make.

    Placeholder survival and enum hints are applied to every instance; required sections
    only to an instance the leg does not grandfather. `sections_judged` asks the leg's
    own grandfathers() about an instance stamped at the leg's capsule_version on the
    latest date an instance can carry: if even that instance is grandfathered, every
    instance stamped from the leg is."""
    seen = tuple(find_required_placeholders(leg.scaffold, leg.capsule_type))
    return GenericContentChecks(
        placeholders=seen,
        unseen_markers=len(_required_placeholder_texts(leg.scaffold, leg.scaffold)) - len(seen),
        sections=tuple(leg.required_sections()),
        sections_judged=not leg.grandfathers(_LATEST_CREATED, leg.capsule_version),
        enum_hints=leg.enum_hints(),
    )


def discovery_report_lines(vault_root: Path) -> list[str]:
    """What the generator says beside a successful run: each Studio/Tropo collision
    (both files, the one that governs, the inactive one), each malformed file
    skipped (by file and reason), and each Studio capsule left out of the registry
    for a row-level problem of its own (by file and reason)."""
    discovery = discover_capsules(vault_root)
    lines = [f"WARN: {collision.describe()}" for collision in discovery.collisions]
    # Each reason already names its file (the reader's own message, or <file>: why).
    lines += [f"WARN: {reason} (skipped; every other type still mints)"
              for _rel, reason in discovery.malformed]
    lines += [f"WARN: {rel}: {reason} (left out of the mint registry: type {name!r} does not mint until "
              "the capsule is fixed and the registry regenerated; every other type still mints)"
              for rel, name, reason in studio_registry_skips(vault_root)]
    return lines


def declares_title(leg: TemplateLeg) -> bool:
    """Whether this leg's scaffold carries the optional <<MINT:title>> token.

    The single authority callers check before accepting a caller-supplied
    title -- mirrors mint_basename being the one place the readable-filenames
    flag and the filename rule meet, so no caller re-derives "does this type
    have a title" by hand."""
    return "title" in MINT_TOKEN_RE.findall(leg.scaffold)


def _governed_path():
    """lib/governed_path.py, this file's sibling and the one filename rule. By package
    when this module is lib.template_leg; by path when it was loaded standalone
    (tropo-build-release.py loads it by file, where `lib` is a different package)."""
    try:
        from . import governed_path  # noqa: PLC0415 -- lazy: the build loads this file standalone
        return governed_path
    except ImportError:
        import importlib.util
        import sys
        name = "_template_leg_sibling_governed_path"
        module = sys.modules.get(name)
        if module is None:
            spec = importlib.util.spec_from_file_location(
                name, Path(__file__).resolve().with_name("governed_path.py"))
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        return module


def capsule_basename(prefix: str, title: str) -> str:
    """`<prefix>-<title-slug>.capsule.md`, the name a Studio's own capsule takes
    (f015219a69e7 AC5). The front door has already refused a title that is not its
    own slug, a prefix that is not a filename prefix, and the prefix tropo."""
    slug = _governed_path().slug_from_title(title)
    if not slug or not prefix:
        raise TemplateLegError(
            f"a capsule's basename needs a prefix and a type name (got prefix {prefix!r}, "
            f"title {title!r})"
        )
    return f"{prefix}-{slug}{CAPSULE_SUFFIX}"


def output_basename(
    leg: TemplateLeg,
    *,
    uid: str,
    title: str | None,
    studio_root: Path,
    prefix: str | None = None,
) -> str:
    """The basename a new instance of this leg's type takes (f015219a69e7 AC5).

    Every type names a new instance by the one writer rule, `mint_basename` in
    lib/governed_path.py (`<slug>-<uid>.md`, or `<uid>.md` while readable minting
    is off), unchanged. The one exception is a capsule that declares
    `mint_basename: capsule`: capsule-definition, whose instance is a Studio's own
    capsule, `<prefix>-<title-slug>.capsule.md` in its mint_output_home."""
    if leg.basename is None:
        return _governed_path().mint_basename(uid, title, studio_root)
    return capsule_basename(prefix or "", title or "")


#: A capsule's three legs as its draft scaffold names them, one placeholder each
#: (builder D's template: `<!-- REQUIRED: LEG schema (1 of 3): ... -->`). The
#: conditional form (`REQUIRED for instance-type:`) binds a capsule of that kind only.
CAPSULE_LEG_PLACEHOLDER_RE = re.compile(
    r"<!--\s*REQUIRED(?: for (?P<kind>[a-z-]+))?:\s*LEG (?P<leg>schema|template|verifier) "
    r"\((?P<number>\d) of 3\)[^\n]*?-->"
)


def unfilled_capsule_legs(capsule_text: str) -> list:
    """(leg, 'n of 3', section) for each leg of a capsule-definition record whose
    named placeholder survives (f015219a69e7 AC5: a structurally valid draft is not a
    completed capsule).

    Read outside inline code and closed fences only, and NOT with the §Template
    section blanked as the generic scan blanks it: the template leg's placeholder
    lives there in a draft, while a capsule that QUOTES the scaffold in a fence (the
    capsule of capsules does) fills nothing and owes nothing."""
    try:
        kind = _frontmatter_mapping(capsule_text, Path("capsule")).get("capsule_kind")
    except TemplateLegError:
        kind = None
    scannable = scannable_instance_text(capsule_text, None)
    unfilled = []
    for match in CAPSULE_LEG_PLACEHOLDER_RE.finditer(scannable):
        if match.group("kind") and match.group("kind") != kind:
            continue
        heading = None
        for candidate in SECTION_HEADING_RE.finditer(scannable, 0, match.start()):
            heading = candidate.group(2).strip()
        unfilled.append((match.group("leg"), f"{match.group('number')} of 3", heading or "(no section)"))
    return unfilled


def stamp(
    leg: TemplateLeg,
    *,
    uid: str,
    date: str,
    author: str,
    activation_uid: str | None,
    title: str | None = None,
) -> str:
    """Substitute the exact universal token set -- the ONLY substitutions mint
    performs per the contract -- and return the finished instance text. An
    unknown token name is a malformed leg (ERROR), never silently skipped."""
    _exact_mint_tokens(leg.scaffold, leg.template_path or leg.capsule_path.name)
    tokens = {
        "uid": uid,
        "date": date,
        "author": json.dumps(author, ensure_ascii=False),
        "capsule_version": leg.capsule_version,
        "activation_uid": (
            json.dumps(activation_uid, ensure_ascii=False)
            if activation_uid
            else "null"
        ),
    }

    if title is not None:
        # the optional token: provided ONLY when the caller named a title; a
        # template without the token never asks and never sees it. Absent
        # title on a template WITH the token falls through to the template's
        # own placeholder text (the type's default guidance).
        tokens["title"] = title

    def _sub(m: re.Match) -> str:
        key = m.group(1)
        if key == "title" and "title" not in tokens:
            # the optional token with NO caller title: restore the type's own
            # placeholder guidance rather than refusing -- the token is
            # optional precisely so a template may carry it at rest. The type is
            # the leg's own, never re-derived from the capsule's filename (a
            # Studio capsule is <prefix>-<type>.capsule.md, f015219a69e7).
            return _TITLE_PLACEHOLDER_TEXT.get(leg.capsule_type, "<!-- title -->")
        if key not in tokens:
            raise TemplateLegError(
                f"unknown mint token <<MINT:{key}>> in {leg.capsule_path.name} -- "
                f"the token set is fixed ({sorted(MINT_TOKEN_NAMES)}); a leg "
                f"using anything else is malformed."
            )
        return tokens[key]

    return MINT_TOKEN_RE.sub(_sub, leg.scaffold)


def stamp_system_template(
    leg: TemplateLeg,
    *,
    uid: str,
    date: str,
    author: str,
    context: dict[str, str],
    activation_uid: str | None = None,
) -> str:
    """Stamp a loaded system-only scaffold with lifecycle-owned context."""
    if leg.mint_mode != "system-only":
        raise TemplateLegError("stamp_system_template requires a system-only leg")
    names = set(SYSTEM_CONTEXT_TOKEN_RE.findall(leg.scaffold))
    missing = sorted(names - set(context))
    extra = sorted(set(context) - names)
    if missing or extra:
        raise TemplateLegError(
            f"system context mismatch: missing {missing}, extra {extra}"
        )
    stamped = stamp(
        leg,
        uid=uid,
        date=date,
        author=author,
        activation_uid=activation_uid,
    )
    return SYSTEM_CONTEXT_TOKEN_RE.sub(
        lambda match: json.dumps(context[match.group(1)], ensure_ascii=False),
        stamped,
    )


#: A closed fence of either flavour, with its info string. Unclosed fences are
#: deliberately NOT matched: a fence that never closes is malformed markdown, and
#: granting it an exemption would let one stray backtick hide the rest of a file.
ANY_FENCE_RE = re.compile(
    r"^(?P<fence>```|~~~)[^\n]*\n.*?^(?P=fence)[^\n]*$",
    re.MULTILINE | re.DOTALL,
)

#: A single-backtick inline code span. Deliberately single-line (`[^`\n]*`
#: excludes newlines) -- CommonMark permits a span to break across lines, but
#: every known false positive this pattern exists for (b933eafb's table cells,
#: e97154c5's and 30e22148's prose citations) is one line, and a multi-line
#: span is indistinguishable from two unpaired backticks bracketing an
#: unrelated stretch of prose without a real markdown parser. Narrower than
#: correct, on purpose, same restraint as ANY_FENCE_RE's unclosed-fence rule
#: below.
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")

#: Types whose own body carries template tokens BY DESIGN. A capsule-definition
#: MUST show the scaffold it governs, tokens intact, or it cannot declare a
#: contract at all.
_TEMPLATE_BEARING_TYPES = frozenset({"capsule-definition"})


def _blank(text: str, start: int, end: int) -> str:
    """Replace a span with same-length whitespace, preserving newlines.

    Blanked rather than deleted on purpose. Deleting a span joins the text on
    either side of it, which can splice two harmless fragments into something
    that scans as a token; and every offset after the cut moves, so a finding's
    reported position stops describing the file on disk.
    """
    span = text[start:end]
    return text[:start] + "".join(c if c == "\n" else " " for c in span) + text[end:]


def scannable_instance_text(
    instance_text: str, entry_type: "str | None" = None
) -> str:
    """The regions of an instance where a surviving token is a real defect.

    Inline code spans are blanked in EVERY type, template-bearing or not: a
    token cited inside single backticks is documentation of the syntax, not an
    unfilled slot, regardless of what kind of entry it lives in (Argus A155,
    v1.91 blocker diagnosis, 2026-08-23 -- b933eafb's token-vocabulary table,
    e97154c5's and 30e22148's prose citations, all `document`/`note`/`dev-spec`,
    none `capsule-definition`, all false-refused the build). This is the sixth
    instance of this cycle's family: an instrument answering confidently about
    a subject -- markdown code spans -- it cannot see.

    Closed fenced blocks are blanked in EVERY type too, since task
    f0153f767778 (v1.97, board row C4). Until then fences were blanked only for
    the template-bearing types: Argus A155 ruled on 2026-08-23 "Inline is prose,
    a fence is a scaffold", because every known false positive then sat in an
    inline span and none in a fence. The founder's v1.96 acceptance round
    produced the first two that sit in fences, in an ordinary `document` and a
    `project` (Po's Finding 8b, Darin's Finding 14): a token or REQUIRED
    placeholder quoted inside a code sample drew MISSING/INCOMPLETE, and the
    substrate could not document its own token grammar. A fence is code, and
    code is quoted, never filled. What that costs: an unfilled token that sits
    inside a fence of a non-template file no longer reds. What it does not
    cost: a token in ordinary uncoded prose still reds in every type, and an
    unclosed fence still grants nothing (ANY_FENCE_RE matches closed fences
    only).

    The §Template leg stays scoped to the template-bearing types. For a
    `capsule-definition` the entry's own §Template leg is excluded as well as
    its fenced blocks. Those tokens are the CONTRACT, not an unfilled
    instance: scanning them reported every capsule as incompletely minted,
    which was 228 of the shipped box's 235 health-check failures and 238
    identical findings studio-side across the same 14 UIDs (metis-g105
    diagnosis, punch-list 51dc85ef item 1, 2026-08-08).

    What still reds, and must: a token or REQUIRED placeholder in ordinary prose
    outside every inline span and closed fence (any type), or in a
    capsule-definition's own prose outside the template leg as well. The
    exclusion is by REGION,
    never by type alone — a type-wide skip would have been shorter and would
    have made the check unable to fail for the exact files it exists to check.
    """
    text = instance_text

    # Inline code spans, in every type, unconditionally. Order relative to the
    # template-bearing branch below doesn't matter for correctness -- a span
    # blanked here can't also be a fence character the branch below matches --
    # but doing it first means a token cited inline INSIDE a capsule's ordinary
    # prose (not a fence, not the template leg) also correctly blanks, which is
    # the same "citation, not an instance" logic applied consistently.
    for span in list(INLINE_CODE_RE.finditer(text)):
        text = _blank(text, span.start(), span.end())

    # Closed fences next, in every type, unconditionally (f0153f767778). For a
    # capsule-definition the order relative to the §Template heading search
    # below is load-bearing. A scaffold is markdown inside a fence, so it
    # contains its own headings -- `# <!-- REQUIRED: title -->` is the first
    # line of most of them. Looking for the end of the §Template section before
    # blanking fences finds one of THOSE headings and ends the section on its
    # opening line, leaving the whole scaffold in scope. Measured while building
    # this: fences-second dropped 169 of 238 studio findings and left 69 across
    # 13 capsules; fences-first drops all 238.
    for fence in list(ANY_FENCE_RE.finditer(text)):
        text = _blank(text, fence.start(), fence.end())

    if entry_type not in _TEMPLATE_BEARING_TYPES:
        return text

    # Then the §Template leg itself: from its heading to the next heading at the
    # same level or higher, or end of file. Read against the fence-blanked text,
    # so only real section headings can close it. This catches what the fences
    # do not -- unfenced scaffold prose and changelog rows that carry tokens.
    heading = TEMPLATE_HEADING_RE.search(text)
    if heading is not None:
        end = len(text)
        for candidate in SECTION_HEADING_RE.finditer(text, heading.end()):
            if len(candidate.group(1)) <= 2:
                end = candidate.start()
                break
        text = _blank(text, heading.start(), end)

    return text


def _record_capsule_kind(text: str) -> "str | None":
    """The `capsule_kind` a record's own frontmatter declares, or None: no frontmatter, one
    that does not parse, no such field, or a value that is not text. Only a capsule declares
    one, so in every other record the conditional form binds nothing."""
    try:
        kind = _frontmatter_mapping(text, Path("record")).get("capsule_kind")
    except TemplateLegError:
        return None
    return kind if isinstance(kind, str) else None


def _required_placeholder_texts(scannable: str, record_text: str) -> list[str]:
    """The words of each REQUIRED placeholder in `scannable`, in document order: every
    `<!-- REQUIRED: -->`, and every `<!-- REQUIRED for <kind>: -->` whose kind is the
    capsule_kind `record_text` declares (f015fb4450fa). The frontmatter is read only when a
    conditional form is present, so a record without one is scanned exactly as before."""
    found = [(m.start(), m.group(1)) for m in REQUIRED_PLACEHOLDER_RE.finditer(scannable)]
    conditional = list(CONDITIONAL_REQUIRED_PLACEHOLDER_RE.finditer(scannable))
    if conditional:
        kind = _record_capsule_kind(record_text)
        found += [(m.start(), m.group("text")) for m in conditional if m.group("kind") == kind]
    return [words for _start, words in sorted(found)]


def find_required_placeholders(
    instance_text: str, entry_type: "str | None" = None
) -> list[str]:
    """Each surviving REQUIRED placeholder's words, read outside code (see
    scannable_instance_text). A conditional one counts when the record's own capsule_kind is
    its kind, read from the record itself, never from the blanked scan."""
    scannable = scannable_instance_text(instance_text, entry_type)
    return _required_placeholder_texts(scannable, instance_text)


def find_stray_mint_tokens(
    instance_text: str, entry_type: "str | None" = None
) -> list[str]:
    # Blanking preserves length and offsets, so the scan below is byte-for-byte
    # the scan that ran before this argument existed.
    scannable = scannable_instance_text(instance_text, entry_type)
    forms: list[str] = []
    cursor = 0
    while True:
        start = scannable.find(MINT_TOKEN_OPEN, cursor)
        if start == -1:
            break
        match = MINT_TOKEN_RE.match(scannable, start)
        if match is not None:
            forms.append(match.group(0))
            cursor = match.end()
            continue
        end = scannable.find(">>", start)
        if end == -1:
            end = scannable.find("\n", start)
            if end == -1:
                end = min(len(scannable), start + 80)
        else:
            end += 2
        form = scannable[start:end]
        # The star wildcard is documentation convention for "any mint token" and can
        # never be a real token: the grammar (MINT_TOKEN_RE) admits only [a-z_]+, so
        # `<<MINT:*>>` in prose is always vocabulary talk, never an unfilled instance.
        # Proven by talos-t40 (evt 9552, 2026-08-08); suppression ruled by metis-g105
        # after the in-box binary gate made the two wildcard mentions the sole reds.
        # Exact form only — every other malformed `<<MINT:` shape still reports.
        if form != "<<MINT:*>>":
            forms.append(form)
        cursor = max(end, start + len(MINT_TOKEN_OPEN))
    return forms


def find_sections(instance_text: str) -> set[str]:
    return {m.group(2).strip() for m in SECTION_HEADING_RE.finditer(instance_text)}
