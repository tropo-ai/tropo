"""What is STATE and must never travel in a box or an update package.

talos-t40, 2026-08-09, velocity item 8 of the v1.86 retrospective ("state-files
exclusion rule"), grounded in cold-walk findings ae5e743c.

THE DISTINCTION THIS FILE EXISTS TO MAKE. A shipped file is one of two things:
the OS (the customer should get ours) or the studio's own state (the customer
must get theirs, or none). Nothing in the build knew the difference, so state
travelled — and state that travels does not merely leak, it OPERATES. A flag is
read by the machinery that wrote it, and it means the same thing in the
customer's studio as it did in ours.

MEASURED IN THE SHIPPED v1.86.0 PACKAGE, not hypothesised:

  - `.tropo/flags/attendant-mode-offered.flag` — the gate whose documented
    meaning (e9c2a7b3) is "the offer was made; do NOT repeat it". Shipping ours
    tells a brand-new studio that its owner has already been through onboarding,
    so Po never makes the offer. The newcomer path dies silently, which is the
    exact class ae5e743c was raised about.
  - `.tropo/flags/attendant-mode-enabled.flag` — Attendant Mode is ACTIVE.
    Shipping ours transplants a consent decision the customer never made, and
    their agents announce "Attendant Mode active" in the startup signal on the
    strength of it.
  - 22 dated `update-check-YYYY-MM-DD.flag` files — the daily update-discovery
    gate. A dated flag present for today makes the first agent of the day skip
    the remote manifest fetch. Ours are all past dates, so the live harm is
    bounded, but the mechanism is the same one and the dates are only past until
    a clock somewhere disagrees.
  - `vault/updates/updates-manifest.json` — the discovery manifest as a DEV copy
    that always names its own version current, so a box carrying it can conclude
    it is up to date without ever reaching the network. Named in ae5e743c
    finding 4 as compounding the missing update-source address.

THE RULE IS PATH-SHAPED, NOT NAME-SHAPED, and that is why it lives here rather
than in the build's existing basename exclusion list. `KERNEL_EXCLUDE_PATTERNS`
matches basenames, which cannot express "everything under .tropo/flags/" without
also matching any file anywhere that happens to contain the word.

WHAT IS DELIBERATELY NOT HERE. Derived index surfaces are already handled and
better: they are REGENERATED-class under the D9 apply rules, meaning the
post-apply rebuild is their sole writer. That is a stronger contract than
exclusion, so duplicating it here would be a second place for the same decision
to live and drift.
"""

from __future__ import annotations

import importlib.util as _importlib_util
from pathlib import Path, PurePosixPath

# The retained-copy home's one name (importer v2 AC14). Loaded by path, from the sibling file, because THIS module is loaded by path by the release tools
# (tropo-build-release.py, tropo-ship-list.py, tropo-generate-package-operations.py, the Fresh-Box matrix's production suites), in processes where `lib` is
# another package or none: `from lib import legacy_home` is an ImportError there. legacy_home is a leaf that imports nothing.
_legacy_home_spec = _importlib_util.spec_from_file_location("tropo_legacy_home_for_state", Path(__file__).resolve().with_name("legacy_home.py"))
if _legacy_home_spec is None or _legacy_home_spec.loader is None:
    raise ImportError("legacy_home helper could not be loaded")
legacy_home = _importlib_util.module_from_spec(_legacy_home_spec)
_legacy_home_spec.loader.exec_module(legacy_home)

#: Per-studio state directories that carry their OWN reason, prefix -> why.
#: why_excluded reads these first; STATE_DIR_PREFIXES includes them below.
STATE_DIR_REASONS: dict[str, str] = {
    ".tropo-studio/tool-log/": "tool-call log (dev-spec f0159d2e3913): this studio's own record of which tools its agents called on which machines; tracked in git so its machines share it, and never shipped, because another studio's calls are not the customer's",
    ".tropo-studio/import-runs/": "import run receipts (importer v2, dev-spec f0150d693472, AC7): one directory per batch run this studio applied (entries.jsonl, baseline.json, attempts.jsonl, amendments.jsonl), the evidence its own verify reads; generated run state, never shipped, because another studio's runs name files the customer does not have",
    ".tropo-studio/conversion-runs/": "B4 conversion run folders (dev-spec f0151e47e6f6, AC10 and AC11): one directory per run this studio applied, holding its lock, its journal (the pre-image bytes of every file the run touched, so a rollback can put them back) and its receipt, the evidence its own verify and rollback read; generated per run in this studio, so shipping ours would hand a customer our pre-images and our receipts, and the tools that read them would read ours as their own",
    ".tropo-studio/extraction-runs/": "B4 extraction run receipts (dev-spec f0151e47e6f6, AC4 and AC15): the run lock and one receipt per run this studio applied, each holding the approved snapshot of the drafted records (names and facts about people and companies), the key-to-uid map and each record's finished line, the evidence its own verify reads; generated per run in this studio, so ours are never the customer's",
}

#: Directory prefixes, relative to the studio root, that are wholly per-studio
#: runtime state.
STATE_DIR_PREFIXES: tuple[str, ...] = tuple(STATE_DIR_REASONS) + (
    ".tropo/flags/",
    # F7 (5f75c7f3), vela-v73's classification 2026-08-24: 198 DERIVED
    # navigation files. Regenerable by nature and already gitignored as such in
    # this very repo. Excluded rather than replaced because tropo-apply-image.py
    # has no REGENERATED class today (confirmed in e843dedf) — when one exists,
    # these move to it. A prefix, not 198 entries: the nature is uniform.
    "00-tropo-nav/",
    # a6d2accf Stream 1 step 1 (D6 delivery channel, Mike-locked 2026-08-29):
    # vendor QA residue, real vector — the in-box self-test plants this
    # directory under the studio root; a customer's apply must not treat the
    # vendor's test scratch as state to preserve or as content to merge.
    ".tmp-studio-identity-tests/",
    # a6d2accf, prophylactic (labeled per the spec's census): no shipping
    # vector for these exists at HEAD — they enter so a future build-side
    # change that starts writing them cannot silently carry vendor run
    # journals or rendered boards into a customer's apply surface.
    "playbook-runs/",
    "boards/suite-health/",
)

#: Path SEGMENTS that are machine-local build artifacts wherever they appear.
#: `__pycache__` is here on evidence: the shipped v1.86.0 manifest carries 26
#: operations adding `.tropo/scripts/**/__pycache__/*.cpython-313.pyc`, whose
#: source files are not in the package at all — so those operations could only
#: fail or no-op. They should never have been listed, and if a future package
#: were built from a tree that DID contain them, a customer would receive
#: bytecode compiled for someone else's interpreter version.
ARTIFACT_SEGMENTS: frozenset[str] = frozenset({"__pycache__", ".pytest_cache"})

#: Path SEGMENTS that are per-studio state wherever they appear, segment -> why. The retained-copy home's name is read
#: from its one declaration (lib/legacy_home, Argus A212's ruling on AC14's home), never spelled here.
STATE_SEGMENT_REASONS: dict[str, str] = {
    legacy_home.LEGACY_SIDECARS: "retained legacy sidecars (importer v2, dev-spec f0150d693472, AC14): the unchanged bytes of an identity a source carried before this studio's batch import replaced it, kept beside its folder as that studio's evidence and never deleted; never shipped, because another studio's history names files and uids the customer does not have",
}

#: Individual files that are per-studio state despite living beside OS content.
#: F7 (5f75c7f3) — the customer-state boundary, path -> why.
#:
#: The F1 fix made tropo-image-manifest.json COMPLETE, and apply derives its
#: replace-set from that manifest minus is_studio_state(). Before F1 the
#: incomplete manifest was an accidental shield; after it, a lift-and-replace
#: update would overwrite a recipient's own event log, memory surfaces and
#: registries with our bytes.
#:
#: CLASSIFIED BY vela-v73, 2026-08-24, VERIFIED NOT PATTERN-MATCHED: every path
#: below was diffed against the actual shipped genesis bytes of v1.91.0, never
#: judged by filename. That method is why the list is right. Her first pass read
#: mission-brief.md, operating-principles.md and the top-level CAPSULE.md as
#: generic doctrine — because what she had read earlier was THIS studio's
#: filled-in copy. The shipped ones open `<FILL: Your Studio Name>`, carry
#: `owner: vault-admin`, and carry a different uid entirely. She caught her own
#: reversal by reading the bytes.
#:
#: SIX SIBLINGS ARE DELIBERATELY ABSENT and stay in the replace set as genuine
#: OS doctrine: .tropo-studio/README.md, memory/three-instrument-verification.md,
#: and the directives/ memory/ registries/ runs/ CAPSULE.md files.
#:
#: The dict IS the membership list — STATE_FILES derives from it below. A second
#: list of the same paths is the defect this cycle exists to remove, and the
#: suite requires every excluded path to explain itself anyway.
F7_STATE_REASONS: dict[str, str] = {
    "test-report.md":
        "a6d2accf Stream 1 step 1: vendor QA residue, REAL vector — the release "
        "harness writes this into build_dir before the image-manifest freeze, "
        "so it can ride the box; it is the vendor's test output, never "
        "customer state, and apply must not treat it as content to merge "
        "(Mike-locked 2026-08-29)",
    "vault/updates/update-history.jsonl":
        "the customer's record of what they have already applied; its sibling "
        "updates-manifest.json is protected and this is the mutable half of "
        "the same pair — letting image-apply carry ours over it destroys "
        "their applied-update history on every apply and re-offers updates "
        "they have already taken (original gap, found by argus-a163, "
        "Mike-ruled fix-now 2026-08-29)",
    ".tropo-studio/CAPSULE.md":
        "per-studio governance: the customer's real owner, real write-access "
        "list and own uid — ours would overwrite who is allowed to write",
    ".tropo-studio/agent-boot.extension.md":
        "Tier-2 boot configuration, filled in per studio over time; replacing "
        "it silently changes how every one of their agents boots",
    ".tropo-studio/bindings/CAPSULE.md":
        "ships `status: reserved` and 'empty in the skeleton' — the customer "
        "populates it INSIDE the file, so this looks generic and is not (one "
        "of the two capsules that break the */CAPSULE.md pattern)",
    ".tropo-studio/directives/example.directive.md":
        "ships as a reference example whose own text invites 'keep it, amend "
        "it, or replace it' — an amended copy is the customer's content",
    ".tropo-studio/dirty-counter.json":
        "runtime counter of uncommitted files: stateful by nature even on the "
        "days its value happens to match ours",
    ".tropo-studio/gardener-wall-clock.json":
        "ships Argo's own private_ages keyed by Argo UIDs — F7's own finding, "
        "and decay signals about entries the customer does not have",
    ".tropo-studio/import-vocabulary.yaml":
        "the Studio's own folder vocabulary for the batch importer (importer "
        "v2, dev-spec f0150d693472, AC10): the box ships it empty and "
        "commented, and the Studio declares its own folder fields in it; "
        "replacing it on an update would put the shipped empty one over the "
        "fields a Studio requires, and every import would then pass folders "
        "the Studio meant to refuse",
    ".tropo-studio/memory/MEMORY.md":
        "ships as a one-entry index saying 'add your own memories below'; "
        "replacing it deletes the crew memory index they built on it. "
        "KEPT DELIBERATELY after 2026-09-07, when the skeleton stopped "
        "shipping this file: every studio built before then HAS one and may "
        "have written to it, so an update must still never touch it. The "
        "entry protects history, not a current deliverable",
    ".tropo-studio/memory/entries/839a65f9.md":
        "an actual memory entry, not a template — a real pin the customer's "
        "agents read at boot",
    ".tropo-studio/memory/memory-current.md":
        "the customer's accumulated crew memory; overwriting it is the "
        "headline harm this boundary exists to prevent",
    ".tropo-studio/memory/memory.md":
        "the same crew memory under the Phase-2 name (f0153a6df07f). Added "
        "BEFORE the file moves, deliberately: this list is the whole "
        "protection for this path — no STATE_DIR_PREFIXES entry covers "
        "`.tropo-studio/memory/` — so a rename that landed first would leave "
        "the live file unprotected for exactly as long as the gap. Both names "
        "are listed through the transition and memory-current.md stays "
        "forever, like MEMORY.md above, for studios built before the cutover",
    ".tropo-studio/memory/agent-memories.jsonl":
        "the customer's append-only crew episodic log. NOT part of the rename "
        "and not a new file: it is the name shipping TODAY, in the skeleton "
        "and in every box, and it had no entry here at all — found by the "
        "adversarial hunt in the Phase-2 survey by asking what is ABSENT from "
        "this dict rather than what is in it. The box ships it as 0 bytes, so "
        "an apply would replace a customer's whole appended log with an empty "
        "file: the append-only harm short-term-memory.jsonl names, live, "
        "under the current name",
    ".tropo-studio/memory/memories.jsonl":
        "the same episodic log under the Phase-2 name (f0153a6df07f); listed "
        "ahead of the move for the reason memory.md above gives",
    ".tropo-studio/memory/short-term-memory.jsonl":
        "per-studio append-only memory log by nature; an append-only log that "
        "gets replaced has lost history no rebuild can restore. Same as "
        "MEMORY.md above: no longer shipped from 2026-09-07, kept here because "
        "pre-existing studios have one",
    ".tropo-studio/mission-brief.md":
        "ships as `# Mission Brief — <FILL: Your Studio Name>`; a filled-in "
        "brief is the customer's own statement of what they are doing",
    ".tropo-studio/operating-principles.md":
        "ships with `owner: vault-admin` and placeholder dates; a studio's "
        "amended principles are governance they authored",
    ".tropo-studio/registries/agent-registry.yaml":
        "the customer's actual agent registry — replacing it unregisters "
        "every agent they commissioned",
    ".tropo-studio/registries/registry.jsonl":
        "the customer's actual registry data",
    ".tropo-studio/scripts/CAPSULE.md":
        "ships generic but the registry grows INLINE, so a studio's real owned "
        "tooling is declared in this file (the second of the two capsules that "
        "break the */CAPSULE.md pattern)",
    ".tropo-studio/shards/index-rebuild-run.json":
        "runtime rebuild state describing a rebuild that happened here",
    "vault/capsules/mint-registry.json":
        "the customer's own mint registry: overwriting it is a UID-COLLISION "
        "surface, which is worse than losing the file",
    "vault/events/00-events.jsonl":
        "the customer's actual event history — the concern F7 is named for, "
        "and append-only by contract",
}


#: The customer's four root identity files, in two classes (4e9ce4cc step 1,
#: the A1 cure). The dict is the membership list, same as F7_STATE_REASONS.
#:
#: PROVEN, not hypothesised: the A163 fleet built a v1.86 studio from the live
#: box and ran the real apply — `grep -c "CUSTOM ORG DEFAULTS" STUDIO.md → 0`.
#: The customer's edit to their own identity file was destroyed, against the
#: shipped template's own promise ("Tropo never modifies this file through the
#: update pipeline"). Box-as-update replaces all four; the exclusion is what
#: makes that safe.
#:
#: TWO CLASSES, because the two halves are protected by different contracts:
#:   - STUDIO.md and operating-agreement.md are excluded per their OWN
#:     documented text (quoted in the reasons below) — the vendor promise and
#:     the customer's authorship meet in the same file.
#:   - CLAUDE.md and AGENTS.md are excluded as a DECLARED root-level freeze:
#:     they carry vendor protocol a customer also customizes, so neither the
#:     vendor's bytes nor the customer's can win a replace. The vendor-
#:     evolution channel is the shipped templates under
#:     vault/templates/root-docs/ (which keep updating in every box),
#:     surfaced by the steward for owner-merge.
#:
#: THE FREEZE IS ROOT-EXACT. Every folder-tier `*/AGENTS.md` mirror (and any
#: nested CLAUDE.md, e.g. tropo-app/CLAUDE.md) is genuine vendor OS content
#: and KEEPS receiving updates. STATE_FILES matches whole normalised paths,
#: which is what makes root-exactness hold; do not widen these to basenames.
A163_IDENTITY_REASONS: dict[str, str] = {
    "STUDIO.md":
        "the customer's organization-level configuration, protected by the "
        "shipped template's own promise: 'Tropo never modifies this file "
        "through the update pipeline' — a real apply destroyed a customer "
        "edit here (A163 fleet, v1.86 box, Mike-ruled cure 2026-08-30)",
    "operating-agreement.md":
        "the customer's team agreement; the shipped template's own line 63 "
        "says 'The structure is the framework. The content is yours.' — the "
        "content half makes it customer state, not OS (A163 fleet, "
        "Mike-ruled cure 2026-08-30)",
    "CLAUDE.md":
        "root-level DECLARED FREEZE: carries vendor protocol a customer also "
        "customizes, so replace can never be safe in either direction; the "
        "vendor-evolution channel is vault/templates/root-docs/CLAUDE.md, "
        "surfaced by the steward for owner-merge. Root-exact: nested "
        "CLAUDE.md files are vendor OS and keep updating (A163 fleet, "
        "Mike-ruled cure 2026-08-30)",
    "AGENTS.md":
        "root-level DECLARED FREEZE, same contract as CLAUDE.md: vendor "
        "protocol, customer customization, no safe winner in a replace; "
        "vendor evolution flows from vault/templates/root-docs/AGENTS.md. "
        "ROOT-EXACT — every folder-tier */AGENTS.md mirror is vendor OS "
        "content and KEEPS receiving updates (A163 fleet, Mike-ruled cure "
        "2026-08-30)",
}


#: Root files the box SHIPS to a fresh Studio and an update never writes, for a
#: reason of their own. A sibling of A163_IDENTITY_REASONS, not a member: why_excluded
#: prefixes that dict with "customer identity (A163 fleet, run-proven on a real
#: apply)", which is true of those four files and false of these. Same membership
#: rule (the dict IS the list) and the same root-exactness: STATE_FILES matches whole
#: normalised paths, so a nested `.gitignore` (boards/local/, tropo-app/) stays OS
#: content and keeps updating.
ROOT_FREEZE_REASONS: dict[str, str] = {
    ".gitignore":
        "the customer's own Git ignore rules: the box ships Tropo's machine-scope "
        "defaults as the starting file, and from then on the customer edits it, so "
        "a replace would delete their lines and a delete would expose every "
        "per-machine index and flag to their next commit. New default lines reach "
        "an existing Studio only through vault/tools/tropo-git-defaults.py, which "
        "appends what is missing and never edits a line (task f01576beb22e)",
    ".tropo-studio/readable-filenames.json":
        "the owner's own readable-filenames switch: the box ships the default (on, schema_version 1) as the "
        "starting file of a NEW Studio, and from then on the owner or their agent sets it with "
        "tropo-readable-filenames.py. A replace would undo their choice (an opt-out flips back on; an opt-in "
        "written before schema_version existed is replaced by a file that reads off) and a delete would turn it "
        "off. An existing Studio with the old unversioned file keeps it, is warned at every boot, and its agent "
        "asks the owner (task f01566e2bc2a, Argus 4192 and 4216: no upgrade rewrite)",
}


#: Files an earlier box shipped that no box carries now, path -> why (v1.106, task
#: f015dc3a3e55, ruled by Argus A228). THIS LIST IS HALF OF A PAIR. The ship manifest's
#: DENY rows keep them out of new boxes; on their own those rows would make every
#: upgrade delete them, because an update removes what the new image stops listing, and
#: an owner's edits would go with them. Listed here, a Studio that already has one keeps
#: it. Take a path off this list only with a migration that looks after the copies out there.
WITHDRAWN_REASONS: dict[str, str] = {
    "vault/capsules/argo-os-release-board.capsule.md":
        "the release-board record type: no longer in the download",
    "vault/capsules/templates/release-board.template.md":
        "the release-board record's template: no longer in the download",
    "vault/templates/release-board.page.html":
        "the release-board page skeleton: no longer in the download",
}


STATE_FILES: frozenset[str] = frozenset(
    {
        # Discovery manifest: a dev copy that names its own version current, so
        # a box carrying it can decide it is up to date offline (ae5e743c §4).
        "vault/updates/updates-manifest.json",
        # Argo's v2 event-cutover marker. Excluded from the kernel copy by
        # basename too (punch-list item 6); named here as well because the two
        # paths into a package are different code and only one of them had it.
        ".tropo/event-streams-v2.enabled",
        # Genesis identity: a box shipping ours makes customer genesis a silent
        # no-op, because mint is idempotent by design.
        ".tropo/studio-identity.md",
        # Build/publish handoff state, meaningless and misleading elsewhere.
        ".tropo/publish-pending.json",
        # NEVER-TOUCH (ea09fc6e AC5): harness configs are enumerated, never
        # predicate-derived. A silently reverting harness config is an
        # invisible failure that surfaces days later as unexplained agent
        # behavior — and a predicate ("harness config") would reintroduce
        # exactly the naming-predicate defect this enumeration exists to kill.
        ".claude/settings.json",
        ".gemini/settings.json",
        ".cursorrules",
    }
) | frozenset(F7_STATE_REASONS) | frozenset(A163_IDENTITY_REASONS) | frozenset(ROOT_FREEZE_REASONS) | frozenset(WITHDRAWN_REASONS)


def _normalise(relative_path: str) -> str:
    """Drop a leading `./` and nothing else.

    Written as an explicit prefix strip because `lstrip("./")` strips CHARACTERS,
    not a prefix — it turns `.tropo/flags/x.flag` into `tropo/flags/x.flag`, and
    every rule below then misses. That was the first version of this function and
    the classification table caught it on the first run.
    """
    parts = [
        part
        for part in PurePosixPath(str(relative_path)).as_posix().split("/")
        if part not in ("", ".")
    ]
    return "/".join(parts)


#: What an apply writes about itself (vault/updates/AGENTS.md). The folder's
#: .gitkeep ships; a receipt is the Studio's own record and never does.
RECEIPTS_PREFIX = "vault/updates/receipts/"
RECEIPTS_REASON = (
    "per-studio state: a record of this Studio's own upgrade; ours would tell "
    "another Studio it applied what it never did, and an apply must not "
    "replace or delete theirs")


def _is_receipt(normalised: str) -> bool:
    return normalised.startswith(RECEIPTS_PREFIX) and not normalised.endswith("/.gitkeep")


def is_studio_state(relative_path: str) -> bool:
    """True when `relative_path` is this studio's state rather than the OS.

    `relative_path` is POSIX-style and relative to the studio root, matching how
    both the box builder and the update packager address files.
    """
    normalised = _normalise(relative_path)
    if normalised in STATE_FILES or _is_receipt(normalised):
        return True
    if any(normalised.startswith(prefix) for prefix in STATE_DIR_PREFIXES):
        return True
    if set(STATE_SEGMENT_REASONS).intersection(normalised.split("/")):
        return True
    if ARTIFACT_SEGMENTS.intersection(normalised.split("/")):
        return True
    return normalised.endswith(".pyc")


def why_excluded(relative_path: str) -> str:
    """A reason a human can act on, for the manifest and for build output."""
    normalised = _normalise(relative_path)
    identity = A163_IDENTITY_REASONS.get(normalised)
    if identity:
        return "customer identity (A163 fleet, run-proven on a real apply): %s" % identity
    withdrawn = WITHDRAWN_REASONS.get(normalised)
    if withdrawn:
        return ("%s. A Studio that already has it keeps it: an upgrade never replaces or deletes it, "
                "so its edits and records stay as they are" % withdrawn)
    frozen = ROOT_FREEZE_REASONS.get(normalised)
    if frozen:
        return "customer-owned root file (shipped once, never replaced or deleted): %s" % frozen
    f7 = F7_STATE_REASONS.get(normalised)
    if f7:
        return "customer state (F7, vela-v73 verified against shipped bytes): %s" % f7
    if _is_receipt(normalised):
        return RECEIPTS_REASON
    for prefix, reason in STATE_DIR_REASONS.items():
        if normalised.startswith(prefix):
            return "per-studio state: %s" % reason
    for segment, reason in STATE_SEGMENT_REASONS.items():
        if segment in normalised.split("/"):
            return "per-studio state: %s" % reason
    if normalised.startswith("00-tropo-nav/"):
        return (
            "derived navigation, regenerable by nature and gitignored as such "
            "in this very repo; excluded rather than replaced because apply has "
            "no REGENERATED class yet — when one exists these move to it"
        )
    if normalised.startswith(".tropo/flags/"):
        return (
            "per-studio runtime flag: these are READ by the machinery that wrote "
            "them, so ours would operate in the customer's studio (the "
            "attendant-mode offer gate suppresses onboarding; a dated "
            "update-check flag suppresses discovery)"
        )
    if normalised == "vault/updates/updates-manifest.json":
        return (
            "dev copy of the discovery manifest that always names its own version "
            "current — a box carrying it can conclude it is up to date offline"
        )
    if normalised == ".tropo/event-streams-v2.enabled":
        return (
            "Argo's v2 cutover marker; its presence is an authenticated local "
            "contract pinned to entries that do not ship, so it BLOCKS customer "
            "emits rather than enabling them"
        )
    if normalised == ".tropo/studio-identity.md":
        return "genesis identity — shipping ours makes customer genesis a silent no-op"
    if normalised in {".claude/settings.json", ".gemini/settings.json", ".cursorrules"}:
        return (
            "harness configuration owned by the operator, never by the OS: it is "
            "never shipped, never replaced and never deleted, because a silently "
            "reverting harness config is an invisible failure that surfaces days "
            "later as unexplained agent behavior with no event to trace it to "
            "(ea09fc6e never-touch class, Mike-ruled 2026-08-21)"
        )
    if normalised == ".tropo/publish-pending.json":
        return "build/publish handoff state, meaningless outside the studio that wrote it"
    if ARTIFACT_SEGMENTS.intersection(normalised.split("/")) or normalised.endswith(".pyc"):
        return (
            "machine-local build artifact: bytecode is compiled for one "
            "interpreter version, and the shipped v1.86.0 manifest already "
            "carried 26 operations pointing at .pyc sources the package did not "
            "contain"
        )
    return "per-studio state"


#: The two boot derivations a studio renders for ITSELF and a box therefore
#: never carries (v1.74: "per-studio derivation only"). ONE home, read by the
#: release build (which excludes them) AND by tropo-check-doc-currency (which
#: must not call a shipped instruction's link to them dead): until 2026-09-06
#: the build declared this tuple privately and the tool's own skip list never
#: learned it, so v1.95 candidate #1 was refused on vault/playbooks/99341618.md:58
#: while every rehearsal box, built without the exclusion, read green
#: (talos-t63, G122 ruling for candidate #2).
PER_STUDIO_BOOT_DERIVATIONS = (
    ".tropo/boot-digest.md",
    ".tropo/boot-fast-path.md",
)
