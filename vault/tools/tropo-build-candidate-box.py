#!/usr/bin/env python3
"""
---
uid: 40b6cfd6
title: build-candidate-box — Tool
name: build-candidate-box
type: tool
status: active
owner: talos
domain: "Reproducible NON-RELEASE candidate box for an independent cold walk: same production package functions as the release builder, bound to an exact source commit, with a recorded package SHA. Never publishes, locks, or produces a release."
spawnable_by:
  - all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-build-candidate-box.py --out <dir> [--commit <sha>]"
script_path: vault/tools/tropo-build-candidate-box.py
destructive: false
audit_required: false
writes_scope:
  - "<explicit --out directory only>"
governance_category: query
description: "Builds a candidate box for cold-walk verification (gate 2a7ab1cf / AC8). Materializes tracked sources at an exact commit into an isolated tree, freshens that tree's own index, then runs the SAME production package functions the release builder uses. Emits CANDIDATE-BOX-MANIFEST.json with the source commit, per-file digests, a package SHA, and the Fresh-Box contract checks. Refuses to write into releases/ and creates no release receipt, version bump, or publish state."
domain_tags:
  - release
  - cold-walk
  - candidate-box
  - verification
trigger_description: "Reach for this when someone who did not build the code needs to walk a real box — a cold walk, a gate verification, or reproducing a customer-path defect. It is NOT the release builder: it cannot publish and produces no receipt. For an actual release, drive pipeline-runtime.py, which mints the activation key build-release requires."
created: 2026-08-13
created_by: talos-t41
modified: 2026-09-28
modified_by: talos-t99
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
schema_version: 2
# ship, the truth: vault/tools ships wholesale, and the box's own release folder and shipped
# tests load this file (f0156dcd2699, argus-a203's round 2, R2-2). It said argo-private from
# its creation (talos-t41, 9856e05a0) and shipped in v1.101.0; there was nothing private in it.
extraction_scope: ship
refs:
  - e52826c5
  - 2a7ab1cf
tags:
  - tool
  - cli
  - cold-walk
subsystem_hub:
  - 8dd772a0
---
"""

from __future__ import annotations

"""Candidate box for an independent cold walk (gate 2a7ab1cf AC8).

The builder cannot certify their own box, so someone else has to walk one — and
what they walk has to be reproducible, bound to a known commit, and built by the
SAME functions that build a real release. Otherwise the walk verifies an
artifact no customer will ever receive.

WHY THIS IS NOT `tropo-build-release.py`. That tool refuses without a Pipeline
Activation Key, minted at the produce-release-folder gate by the pipeline
runtime, and producing one means driving a release cycle. A cold walk is not a
release: nothing is published, no receipt is written, no version is bumped, and
the release plan stays untouched. So this entry point is FENCED — it invokes the
package functions and nothing downstream of them.

What it does not do, by construction:
  * never writes into ``releases/``;
  * never mints a receipt, bumps ``.tropo/version.md``, or sets publish state;
  * never mutates the source Studio's index or any other derived surface;
  * never claims a verdict. It reports contract checks; a human walks the box.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL_UID = "40b6cfd6"
ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "vault" / "tools"
MANIFEST_NAME = "CANDIDATE-BOX-MANIFEST.json"
#: F1 step 14a: the exact sealed archive a release build may reuse UNCHANGED,
#: beside the tree manifest. Its identity is the hash of its ZIP bytes — the
#: same digest domain `stage6_freeze_package` reads (`hash_final_zip`) — never
#: the per-file tree fold above it, which cannot be equated with a ZIP hash
#: (Argus, steps 13/14 decisions).
ARCHIVE_NAME = "candidate-box.zip"


def run(args: list, cwd: Path, timeout: int = 1800) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(a) for a in args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def source_commit(explicit: str | None) -> str:
    """The exact commit the box is built from — always a resolved SHA, never a ref name.

    `--commit HEAD` used to be recorded literally as `source_commit: HEAD`, which binds
    the box to no tree at all: the first real run of the step 14a reuse integration was
    refused by the tree predicate as "box was built at HEAD, the tree is at 6fb4991b8".
    Provenance a later reader can compare is a SHA, so an explicit ref is resolved the
    same way the default is, and a ref that does not name a commit refuses.
    """
    ref = (explicit or "HEAD").strip()
    proc = run(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], ROOT)
    sha = proc.stdout.strip()
    if proc.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SystemExit(
            f"cannot resolve {ref!r} to a commit in {ROOT}: {(proc.stderr or '').strip()[:200]}")
    return sha


def materialize(commit: str, into: Path) -> None:
    """Tracked sources at an exact commit — no derived state, no local dirt."""
    archive = subprocess.run(
        ["git", "archive", commit], cwd=str(ROOT), capture_output=True, timeout=600
    )
    if archive.returncode != 0:
        raise SystemExit(
            f"git archive {commit} failed: {archive.stderr.decode()[:300]}"
        )
    extract = subprocess.run(
        ["tar", "-x", "-C", str(into)], input=archive.stdout, capture_output=True
    )
    if extract.returncode != 0:
        raise SystemExit(f"tar extract failed: {extract.stderr.decode()[:300]}")


def freshen_index(studio: Path) -> None:
    """The candidate's OWN index, derived from its own sources.

    Index surfaces are gitignored, so a tracked-source tree has none. Building
    the package against the operator's live index is what made the first
    Fresh-Box fixture pass on one machine and fail on another.
    """
    proc = run(
        [
            sys.executable,
            studio / "vault" / "tools" / "tropo-rebuild-index.py",
            "--apply",
            "--skip-rehydrate",
            "--vault-path",
            studio,
        ],
        studio,
    )
    if proc.returncode != 0:
        raise SystemExit(
            "candidate index rebuild failed:\n" + (proc.stderr or proc.stdout)[-800:]
        )


def load_builder(studio: Path):
    """The production package functions, rooted at the candidate source tree."""
    spec = importlib.util.spec_from_file_location(
        "tropo_build_release_candidate", studio / "vault" / "tools" / "tropo-build-release.py"
    )
    builder = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = builder
    spec.loader.exec_module(builder)
    builder.tropo_roots.STUDIO_ROOT = studio
    builder.tropo_roots.VAULT_DIR = studio / "vault"
    builder.INDEX_PATH = str(studio / "vault" / "00-index.jsonl")
    builder.SHIP_ARTIFACT_CAPSULE_PATH = str(
        studio / "vault" / "capsules" / "tropo-ship-artifact.capsule.md"
    )
    builder.DRY_RUN = False
    # ARM THE SHIP-VERDICT RESOLVER, as the release build does first thing in
    # main() (init_ship_verdicts, :4280). Unarmed, copy_file ships everything:
    # no ROOT MANIFEST row or ship-artifact DENY applied to any candidate ever
    # built here, so a walker could be handed content the release box denies
    # (measured 2026-09-06 by argus-a172: four DENY'd kernel history companions
    # still in the candidate). The census the gate prints is the loud half.
    builder.init_ship_verdicts(studio, builder.INDEX_PATH)
    return builder


def box_declared_version(box: Path) -> str:
    """The version the BOX itself declares, from its own .tropo/version.md.

    A candidate never bumps, so this is the tracked value at the source commit.
    Reading it from the box rather than accepting a flag is deliberate: it is the
    only value that cannot disagree with what a stranger opening the box reads.
    """
    version_file = box / ".tropo" / "version.md"
    if not version_file.is_file():
        # LOUD. Three generated artifacts stamp this string, and a box with no
        # declared version would stamp them "unknown" and look like a real
        # release with a broken version — worse than refusing to build one.
        raise SystemExit(
            f"REFUSED: {version_file} is absent, so the box declares no version and "
            "MANIFEST.md / tropo-image-manifest.json cannot be stamped truthfully."
        )
    return version_file.read_text(encoding="utf-8").strip().lstrip("v")


#: S9-7 — THE DELTA, DECLARED ONCE, because the seam's docstrings asserted an
#: equality no code establishes. The build sequence lives in two hand-maintained
#: places (tropo-build-release.main and emit_box below). The preflight was
#: correctly wired to reuse the second rather than grow a third, but nothing
#: said by HOW MUCH the second differs from the first, so a future emitter added
#: to main() alone would enlarge the divergence silently.
#:
#: Grouped by why each is absent:
#:   GATES the preflight runs itself, through the registry rather than inline —
#:     step_0_4, step_0_5, step_3c, step_10b, step_10_6, step_10_9
#:   NEVER IN THIS LANE — the version bump, the release output directory, and
#:     the seal/upload: step_1, step_2, step_11
#:   CONTENT DELTA, i.e. the preflight's box is genuinely STALER than the
#:     release box here, and a driver reading a PASS should know it:
#:     step_3a (catalogs unregenerated), step_3h (briefing notes unstamped —
#:       this lane does not stamp, and since v1.98 it REFUSES to seal a
#:       briefing naming another release rather than tolerating the delta,
#:       f015b703271b/f015be3da939),
#:     step_8 and step_8b (the box carries the SOURCE version)
#:
#: NOT a delta: phase0, which emit_box performs inline below.
RELEASE_ONLY_STEPS = (
    "step_0_4", "step_0_5", "step_3c", "step_10b", "step_10_6", "step_10_9",
    "step_1", "step_2", "step_11",
    "step_3a", "step_3h", "step_8", "step_8b",
)

#: The four above that change what the box CONTAINS, as opposed to gates the
#: preflight runs elsewhere or steps that cannot apply in this lane.
CONTENT_AFFECTING_RELEASE_ONLY_STEPS = ("step_3a", "step_3h", "step_8", "step_8b")


def emit_box(builder, box: Path, *, source_tree=None,
             ship_entries=None, manifest_entries=None,
             commit_date=None, release_version=None) -> dict:
    """Every emitter the release build runs, in the same order, MINUS
    `RELEASE_ONLY_STEPS`.

    It used to say "the same emitters, in the same order, as a real build",
    unqualified, which is not true and was never checked.
    """
    # THE FILE LIST AND THE SOURCE TREE ARE NOW INPUTS, with today's reads as their
    # defaults (dev-spec f01509d2252a, activation f01593a569d5). A caller that passes
    # nothing gets exactly what this function did before: the manifest root and the ship
    # entries read from THIS studio's index, against THIS studio's tree. The release
    # folder program passes the export and the packing list instead, so one assembly path
    # serves the HEAD candidate build and the release build — which is the whole point:
    # two assembly paths is two readers of one order, and the order is what a box IS.
    # PASS THE TREE ONLY WHEN THERE IS ONE. The ruling was "defaults equal to today's
    # behaviour", and today's behaviour includes the CALL SHAPE: several suites drive
    # emit_box with a stub builder implementing the old signatures, and an unconditional
    # keyword broke four of them with TypeError before this line existed. A default that
    # changes how the function is CALLED is not a default. With the splat, a caller that
    # passes no tree produces byte-identical calls to the ones this function made before.
    _st = {"source_tree": source_tree} if source_tree else {}
    root_uid = builder.read_manifest_root_uid(
        builder.assembly_ship_artifact_capsule_path(source_tree)
        if source_tree else builder.SHIP_ARTIFACT_CAPSULE_PATH)
    entries = (manifest_entries if manifest_entries is not None
               else builder.load_manifest_entries(builder.INDEX_PATH, root_uid))
    builder.build_from_manifest(str(box), entries, **_st)
    # The kernel copy, which the official build runs and this tool did not. It
    # carries `.tropo/` including the concierge and its outcome playbooks —
    # the "make your first agent in 5 minutes" path START-TROPO advertises.
    # Without it a candidate box was missing content the real package ships, so
    # every walk of one under-represented the artifact and could report a
    # missing-file finding that exists only in the candidate. A walk is only
    # worth the paper it prints if the thing walked is the thing shipped.
    builder.step_3_copy_kernel(str(box), **_st)
    # The real build's wholesale playbook channel (step_3d), so a candidate box
    # carries what a release box carries -- the AC7 doc-currency exit instrument
    # (scripts/doc-currency-candidate-gate.py) reads this box as the build's
    # stand-in. Before this line the candidate shipped only the manifest-channel
    # playbooks (25 of 28 at HEAD 2026-09-05) and under-counted the gate by the
    # three superseded files the release build still copied (argus-a172).
    builder.step_3d_copy_vault_playbooks(str(box), **_st)
    # The release build's other wholesale channels (the ship-manifest suite's
    # "every emitter a real build runs" list): vault/tools/ recursively by the A92
    # ruling fdef56ea (the scripting layer is atomic; per-tool tagging re-opens
    # the omission bug), vault/updates/, vault/schema/. Without 3b this candidate
    # carried 83 of 114 tools and the doc-currency exit instrument reported the
    # join ceremony's four group tools "absent" when every release box has
    # shipped them (argus-a172, 2026-09-06, second under-count found).
    builder.step_3b_copy_vault_tools(str(box), **_st)
    builder.step_3e_copy_vault_updates(str(box), **_st)
    builder.step_3j_copy_vault_schema(str(box), **_st)
    builder.step_4_copy_ship_entries(
        str(box),
        (ship_entries if ship_entries is not None
         else builder.load_ship_entries(builder.INDEX_PATH)),
        **_st,
    )
    # The tree-resident files the manifest channel does not carry: CHANGELOG.md,
    # package.json, the four folder-level AGENTS.md contracts, and the
    # mission-brief boot slot. Until 2026-09-08 these lived inline in the release
    # build's main() and no other caller could reach them, so every candidate box
    # ever built was missing all seven — and three of the twelve box gates refused
    # on that gap rather than on the product (task f0158df832b1, the keystone;
    # measured on a HEAD box the same morning: build-mission-brief-slot,
    # build-box-self-test and build-release-harness all RED, none a product
    # defect). They are now named steps in tropo-build-release.py and these are
    # calls to the SAME functions, in the release build's own order — one
    # producer, so the two boxes cannot drift on this content again. Copying the
    # seven filenames into this file instead would have recreated the
    # two-producers-of-one-fact defect that has cost this studio most of the last
    # six releases. [talos-t65]
    builder.step_5c_copy_changelog(str(box), **_st)
    builder.step_5d_copy_folder_mirror_files(str(box), **_st)
    try:
        builder.step_7_create_vault_skeleton(str(box), **_st)
    except SystemExit as exc:
        print(f"  · skeleton step declined: {exc}")
    # AFTER the skeleton, exactly as the release build orders it: step_7 rmtree's
    # and recreates .tropo-studio/, so a slot seeded before it is clobbered.
    builder.step_7_1_seed_mission_brief_slot(str(box), **_st)
    # Step 7.2 — the score-formula doctrine, same post-skeleton rule. Added
    # 2026-09-08 by talos-t66: the candidate lane is where beat 4 is scored, so a
    # candidate box missing this file is precisely the case that has been failing.
    builder.step_7_2_seed_score_formula_doctrine(str(box), **_st)
    # The address is DERIVED — from the publish environment, else from tracked
    # publication evidence. A candidate box that invented a URL would have
    # someone walk a lie, and a candidate that merely REPORTED the gap and
    # exited 0 sent Metis a box whose update leg could not be walked (AC8
    # verdict 62a22664, Argus ruling 3). So an unresolved address is now fatal
    # here: a walkable candidate cannot be missing a required leg.
    # The release build's Step 3f: the two per-studio boot derivations
    # (.tropo/boot-digest.md, .tropo/boot-fast-path.md) leave the box and their
    # index rows are pruned. This tool never ran it, so every candidate carried
    # both files and the doc-currency exit instrument read 0 where the release
    # build read 2 (v1.95 candidate #1, 2026-09-06 -- the canonical playbook's
    # line 58 links both). Third channel the candidate under-represented; the
    # instrument must predict the build (argus-a172, driver evt _00000159).
    # Placed where the release build places it: AFTER every copy channel (the
    # derivations are governed entries and arrive through step_4's ship entries,
    # so a 3f before step_4 removed nothing -- measured on the first rebuild).
    builder.step_3f_remove_per_studio_boot_derivations(str(box))
    builder.step_3g_write_update_source(str(box))
    # Step 8b, the release build's version stamp, at the release build's position: after
    # every copy channel and before the manifest and the nav regeneration. Only when a
    # release version is given, which the HEAD candidate lane never passes, so its boxes
    # are unchanged. The release folder program passes the version read from the commit's
    # own .tropo/version.md: without this, three shipped files stated 1.2.1, v1.7.0 and
    # 1.33.0 on a v1.98.0 rebuild (Metis G135 at AC8; Argus A182 ruling, amendment row 13).
    if release_version:
        builder.step_8b_stamp_versions(str(box), release_version)
    # Step 9b (the box's own index, --no-genesis) then 9b2 (the Studio Map rendered
    # inside the box, AC8's build-step half): the release build runs both before
    # sanitize; without them a candidate has no boards/po/studio-map.html and AC8's
    # zip-listing check can never pass on it (argus-a172, 2026-09-06, rehearsing
    # the box-dependent rows on a HEAD candidate). 9b's index is purged by 10.2
    # below exactly as in a release box.
    builder.step_9b_regenerate_tropo_nav(str(box))
    builder.step_9b2_render_studio_map(str(box))
    # 9b3 (the release board rendered inside the box, R1 §6) belongs here for the
    # same reason 9b2 does: the release build runs it before sanitize and before
    # the final manifest, so a candidate without it is not the box a walker is
    # being asked to walk. Added 2026-09-11 [talos-t68] in the same change that
    # added the step to tropo-build-release.py -- the build sequence lives in two
    # places, this hand-maintained mirror and the release builder's main(), and
    # updating only one is this studio's named costliest defect family (one fact,
    # two readers, one updated). It would also have invalidated its own
    # verification silently: §6 says "verify it on a newly built pristine box",
    # and the pristine box is built HERE, so the board would simply have been
    # absent and the absence read as a product defect rather than a builder one.
    builder.step_9b3_render_release_board(str(box), **_st)
    # Step 9b.4 — the regenerated catalogs keep their content and lose their clock. The
    # rebuild above writes today's date into four capability catalogs; pinned to the
    # source commit's committer date they become a function of the commit, which is what
    # "one commit yields one box" requires (AC6, ruled by Argus A182 2026-09-16).
    if commit_date:
        builder.step_9b4_pin_catalog_clocks(str(box), commit_date)
    # The three artifacts the release build GENERATES rather than copies:
    # vault/vendor-refs-manifest.json (9c, before sanitize), MANIFEST.md (9,
    # after the purge so it cannot list files the freeze removed) and
    # tropo-image-manifest.json (9d, last, because it is the only record a
    # recipient can integrity-check the box against). Bucket two of task
    # f0158df832b1: generate them, or make the gates that read them skip with a
    # named reason. GENERATE, for the reason this tool's own contract already
    # states -- "a candidate that represents the FINAL box must end where the
    # official build ends." Measured 2026-09-08: without MANIFEST.md the box
    # fails its own shipped harness 11/12 and `build-release-harness` refuses,
    # while the SHIPPED v1.95.0 box passes that same gate -- a difference that
    # is the builder's, not the product's, which is precisely what the twelve
    # gates must stop reporting before they can be wired into the nightly.
    #
    # THE VERSION IS THE BOX'S OWN. A candidate does not bump, so the box carries
    # the tracked .tropo/version.md, and all three artifacts are stamped from it:
    # the version.md, the MANIFEST header and the image manifest then agree with
    # each other. Inventing a candidate-only string here would put one fact in
    # three places with two of them disagreeing -- the defect family this whole
    # task exists to close. Candidate identity is the source commit, and it lives
    # where a walker looks for it: CANDIDATE-BOX-MANIFEST.json, next to
    # not_a_release: true. [talos-t65]
    version = box_declared_version(box)
    # REFUSE AN UNSTAMPED BRIEFING (f015b703271b, Metis G133 shape 2, at Mike's
    # v1.98 word). step_3h is release-only by design — see RELEASE_ONLY_STEPS —
    # so this lane never stamps. Until now it also never LOOKED, and exact-archive
    # reuse sealed v1.96.0's notes into the v1.97.0 package. The check reads the
    # box's own copy, the bytes that would ship, and refuses before anything is
    # sealed: five seconds here instead of 43m 20s after staging began.
    problem = builder.briefing_stamp_problem(version, root=str(box))
    if problem:
        raise SystemExit(
            f"REFUSED: this box declares {version} and its briefing does not match.\n"
            f"  {problem}\n"
            f"  This lane does not stamp (step_3h is release-only); it refuses rather "
            f"than seal the previous release's notes."
        )
    builder.step_9c_generate_vendor_ref_manifest(str(box), version, **_st)

    # A candidate that represents the FINAL box must end where the official
    # build ends. Stopping earlier shipped an intermediate shape: an unsanitized
    # box still carrying Argo identity, and an index nobody had sealed — so the
    # recipient's first documented rebuild refused with "no trusted
    # index-surface metadata" and the cure the message named did not work
    # (Argus ruling, evt 107). The digest is taken after these, so the SHA names
    # the artifact a walker actually receives.
    builder.step_10_sanitize_argo_identity(str(box))
    # PURGE BEFORE SEAL. The seal records which evidence copies exist, so
    # sealing first and deleting the database afterwards left a ratchet that
    # expects a file the package does not carry — the recipient's first rebuild
    # then refused with "shrink-floor evidence is incomplete". Removing it first
    # makes `sqlite_state: missing` the truth the seal records.
    # No seal: sealing writes evidence ABOUT surfaces this package does not
    # ship, and evidence for absent files is the self-contradiction evt 114
    # rules out. The recipient's first rebuild seals its own generation.
    builder.step_10_2_purge_run_local_artifacts(str(box))
    # After the purge, exactly as the release build orders it: the manifest must
    # not list files the freeze removed, and must be stamped AFTER sanitize
    # rewrote its subjects (a hash taken before the rewrite makes every untouched
    # shipped file read USER_MODIFIED_SHIPPED on a customer's disk).
    builder.step_9_generate_manifest(str(box), version)
    # Last thing written, as in the release build: it is the only record a
    # recipient can integrity-check the box against, and it excludes itself.
    builder.step_9d_emit_image_manifest(str(box), version)
    return {
        "manifest_root": root_uid,
        "entries": len(entries),
        "update_source": "written",
        "box_version": version,
    }


def assemble_for_preflight(builder, box: Path) -> dict:
    """THE assembler, named as a seam so a second caller cannot grow a copy.

    F1 §4 gives `tropo-build-release.py --preflight` a scratch assembly, and
    the honest way to assemble a candidate is the way this tool already does
    it. The alternative — a third hand-written enumeration of
    `step_3_copy_kernel` / `step_3b` / `step_4` / `step_7*` / `step_9*` /
    `step_10*` inside the preflight branch — is the defect family the comment
    at the top of :func:`emit_box` names as this studio's costliest, and it has
    already happened twice (the release builder's ``main()`` and this mirror).
    Two copies cost this studio most of six releases; three would be worse in
    the specific way that matters here, because the preflight's whole promise
    is that what it judges is what the build will produce.

    So the preflight calls THIS, and a structural test asserts it calls nothing
    else. `builder` is a loaded tropo-build-release module rooted at the source
    tree being judged — for the scratch preflight that is the build tool
    itself, which is why the box reflects the WORKING TREE (dirt included) and
    the summary row must state the dirty paths rather than imply a clean one.

    WHAT THIS IS NOT: the box the release build produces. It differs by exactly
    `RELEASE_ONLY_STEPS`, and four of those change box CONTENT
    (`CONTENT_AFFECTING_RELEASE_ONLY_STEPS`), so a PASS here is a pass on a box
    that is genuinely staler than the release box. That delta is declared in
    one place above rather than implied by silence; most of it must stay open,
    and the point is that it is stated.
    """
    return emit_box(builder, box)


# Every shipped file that stamps its own build time. They are real shipped bytes
# and belong in the package identity; they also make that identity differ between
# two builds of the SAME commit, which would silently retire this tool's
# reproducibility claim. So both numbers are reported, each saying what it is.
#
# MEASURED, not assumed (talos-t65, 2026-09-08): two builds of commit 51803f445
# were compared file by file. Exactly these five differ, each by a timestamp
# alone; with them set aside the remaining 1,436 files are byte-identical. The
# first draft of this list named only the first two — the ones I had just added —
# and asserted reproducibility on that basis; the double build said otherwise.
# If a future emitter stamps a time, this list goes stale silently: the way to
# find out is the same double build, not a re-reading of this comment.
SELF_TIMESTAMPED_ARTIFACTS = ()
#: EMPTY, AND THAT IS THE POINT. This tuple used to name five members that stamped their
#: own build time, and `content_sha256` excluded them so two builds of one commit could be
#: compared at all. As of dev-spec f01509d2252a (AC6, activation f01593a569d5) none of the
#: five carries a clock: three writers stopped writing one, and two files are purged with
#: the in-box index that recreates them. Measured under two calendar dates: 1,596 members,
#: zero differing.
#:
#: So the exclusions became a five-file BLIND SPOT rather than a concession — content_sha256
#: would have kept promising equality over a set that skipped the five members most likely
#: to drift, and the box comparator that imports this list filed a deliberately restored
#: clock under "expected" instead of naming it. The control found that, not reasoning.
#:
#: `content_sha256` now means every shipped byte, the same as `package_sha256`. The manifest
#: keys are unchanged, so its readers keep working, and verify-sealed recomputes with this
#: same code. Ruled by Argus A182, 2026-09-16.


def _fold(files: dict) -> str:
    return hashlib.sha256(
        "\n".join(f"{rel}\0{digest}" for rel, digest in sorted(files.items())).encode()
    ).hexdigest()


def digest_tree(box: Path) -> tuple:
    """Per-file digests, the package SHA, and the commit-reproducible SHA.

    `package` covers every shipped byte — Argus's ruling (evt 113) that a package
    SHA excluding a shipped file is not an identity for that package. `content`
    drops the five artifacts that stamp their own build time, so two builds of one
    commit can be compared for real. Neither replaces the other: `package`
    identifies THIS box, `content` answers "is this the same box as that one".

    `content` is NOT a reproducibility guarantee — it is the question asked
    honestly. Equal content SHAs across two builds of one commit mean the 1,436
    other files matched; unequal means something outside the named five moved,
    and that is the finding.
    """
    files = {}
    for path in sorted(box.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(box).as_posix()
        if rel == MANIFEST_NAME:
            continue
        files[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    content = _fold({k: v for k, v in files.items()
                     if k not in SELF_TIMESTAMPED_ARTIFACTS})
    return files, _fold(files), content


def digest_archive(archive: Path) -> tuple:
    """`digest_tree`, read from a sealed archive's members instead of a directory.

    F1 step 14a (Argus's pre-handoff review, finding 1): an archive whose bytes hash
    to the recorded `archive_sha256` proves only that the archive is unchanged — not
    that it CONTAINS the box its manifest describes. This is the same per-file
    digest, the same fold and the same exclusions as `digest_tree`, computed from the
    bytes the archive actually carries, so "the archive is the tree" is one
    definition asked twice (at the seal, and again at reuse) rather than two.
    Directory entries are not files and are skipped, as rglob's directories are. A
    member whose name is absolute, empty-segmented or steps outside the box (`.`,
    `..`) is refused rather than folded: a tree cannot contain it, and an archive that
    does is not a box.

    THE INVENTORY IS THE COMPLETE MEMBER SET (Argus's follow-up, review 161). A ZIP
    may carry two members with one name; a dictionary keeps the last, and the first —
    bytes a reader could unpack — would go unseen, so a duplicate name refuses before
    any mapping is built. And nothing is skipped by name: `digest_tree` leaves the
    manifest out of a BOX because the manifest lives beside the box, not in it, so a
    manifest inside an ARCHIVE is an extra member, counted and then refused against
    the manifest's inventory like any other file that should not be there.
    """
    import zipfile  # noqa: PLC0415

    files = {}
    members = 0
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            parts = name.split("/")
            if name.startswith("/") or "" in parts or "." in parts or ".." in parts:
                raise ValueError(f"archive member {name!r} is not a path inside the box")
            if name in files:
                raise ValueError(f"archive member {name!r} appears more than once; two members with one "
                                 f"name are two files a reader could unpack and one the inventory would show")
            files[name] = hashlib.sha256(zf.read(info)).hexdigest()
            members += 1
    if members != len(files):  # unreachable by construction; kept as the stated invariant
        raise ValueError(f"the archive holds {members} file members but {len(files)} distinct names")
    content = _fold({k: v for k, v in files.items()
                     if k not in SELF_TIMESTAMPED_ARTIFACTS})
    return files, _fold(files), content


def describe_tree_difference(expected: dict, actual: dict, limit: int = 3) -> str:
    """One line naming how two per-file digest maps differ: missing, extra, changed."""
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    changed = sorted(k for k in set(expected) & set(actual) if expected[k] != actual[k])

    def part(label: str, names: list) -> str:
        shown = ", ".join(names[:limit]) + ("…" if len(names) > limit else "")
        return f"{len(names)} {label}: {shown}"

    parts = [part(label, names) for label, names in
             (("missing", missing), ("extra", extra), ("changed", changed)) if names]
    return "; ".join(parts) or "no member differs"


def verify_portable_surfaces(box: Path) -> dict:
    """The portable truth the package ships, and the machine-local state it does not.

    Ruled by Argus (evt 113): a package SHA that excludes a shipped file is not
    an identity for that package, so the database does not ship at all. What
    ships is the sealed current/archive JSONL pair plus index-surfaces.meta.json
    — text, byte-identical on any machine — and the seal already declares
    `sqlite_state: missing`, so shipping no database is what the metadata says.
    """
    vault = box / "vault"
    current, archive = vault / "00-index.jsonl", vault / "00-archive-index.jsonl"
    machine_local = sorted(
        str(p.relative_to(box)) for p in box.rglob("*")
        if p.is_file() and (p.name.endswith((".sqlite", "-shm", "-wal", ".tmp-shm",
                                             ".tmp-wal", ".pyc", ".pyo"))
                            or p.name == "index-write.lock")
    )
    def rows(path: Path) -> int:
        return sum(1 for line in path.read_text(encoding="utf-8").splitlines()
                   if line.strip()) if path.is_file() else 0

    return {
        "sealed_pair_present": current.is_file() and archive.is_file(),
        "current_rows": rows(current),
        "archive_rows": rows(archive),
        "seal_present": (box / ".tropo-studio" / "locks"
                         / "index-surfaces.meta.json").is_file(),
        "machine_local_files": machine_local,
    }


def contract_checks(box: Path, studio: Path) -> dict:
    """The Fresh-Box contract, restated against the emitted box.

    Same properties the accepted fixture asserts, so the walked box and the
    tested box are demonstrably the same shape. This reports; it does not judge.
    """
    templates_expected = sorted(
        p.name for p in (studio / "vault" / "templates").glob("tropo-*.template.md")
    )
    templates_present = sorted(
        p.name for p in (box / "vault" / "templates").glob("tropo-*.template.md")
    )
    orientation = box / "AGENT-ORIENTATION.md"
    smoke = box / "vault" / "tools" / "tropo-smoke.py"
    trust_leaks = [
        p.relative_to(box).as_posix()
        for p in box.rglob("*")
        if p.is_file() and "trust/" in p.relative_to(box).as_posix()
    ]
    return {
        "AC1_templates_expected": len(templates_expected),
        "AC1_templates_present": len(templates_present),
        "AC1_missing": [t for t in templates_expected if t not in templates_present],
        "AC5_trust_state_files": trust_leaks,
        "AC6_smoke_present": smoke.is_file(),
        "AC7_orientation_present": orientation.is_file(),
        "AC7_orientation_bytes": orientation.stat().st_size if orientation.is_file() else 0,
        "portable_surfaces": verify_portable_surfaces(box),
    }


def seal_archive(out: Path) -> dict:
    """Seal `out/box` into `out/candidate-box.zip` and bind its identity into the manifest.

    F1 step 14a (Argus, steps 13/14 decisions: "retain the exact sealed archive
    plus its exact tree manifest, and reuse that archive unchanged when
    eligible"). Sealed ONCE, by the builder, straight after the manifest is
    written — nothing touches the box between the two — and refused if the
    box on disk no longer folds to the manifest's own tree digest, so an
    archive can never be sealed over a tree its manifest does not describe.
    Records `archive_name`, `archive_sha256` (ZIP bytes, `hash_final_zip`) and
    `archive_sealed_at` in the manifest; the tree digest is left as the tool
    computed it.

    NOTHING SEALS A SECOND TIME (Argus A180, defect f01550956a98). Sealing again
    would re-zip and re-bind a NEW archive identity, so a later reader could not
    tell the build's archive from a re-seal. The candidate lane therefore runs its
    report-only gates on a scratch copy and calls `verify_sealed` — read-only —
    rather than this. The lane used to re-seal after gates had written
    test-report.md into the canonical box, and this function's refusal ("the box
    changed after its manifest was written") was correct every time.

    THE SEAL IS VALIDATED BEFORE IT IS RECORDED (Argus's pre-handoff review,
    finding 1). Checking the box before archiving leaves a window — a file that
    changes while make_archive walks the tree is archived changed and restored
    afterwards, and the box still folds to its manifest. So after archiving, the
    archive's own members are digested (`digest_archive`) and must equal the
    manifest's per-file inventory exactly: every file, no extra member, every
    digest. Anything else removes the archive and refuses; nothing is bound.
    """
    import shutil  # noqa: PLC0415
    from datetime import datetime, timezone  # noqa: PLC0415

    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    from lib import release_package  # noqa: PLC0415

    out = Path(out).resolve()
    manifest_path = out / MANIFEST_NAME
    box = out / "box"
    if not manifest_path.is_file():
        raise SystemExit(f"REFUSED: no {MANIFEST_NAME} at {out}; nothing to seal")
    if not box.is_dir():
        raise SystemExit(f"REFUSED: no box/ at {out}; nothing to seal")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    _files, package_sha, _content = digest_tree(box)
    recorded = str(manifest.get("package_sha256") or "")
    if package_sha != recorded:
        raise SystemExit(
            f"REFUSED: the box at {box} folds to {package_sha[:12]} but its manifest records "
            f"{recorded[:12] or '(none)'}; the box changed after its manifest was written. "
            f"Rebuild the candidate rather than sealing an archive the manifest does not describe.")
    archive = out / ARCHIVE_NAME
    if archive.exists():
        archive.unlink()
    made = shutil.make_archive(str(out / ARCHIVE_NAME[:-4]), "zip", str(box))
    if Path(made) != archive:
        Path(made).replace(archive)
    members, _archive_fold, _archive_content = digest_archive(archive)
    if members != _files:
        difference = describe_tree_difference(_files, members)
        archive.unlink()
        raise SystemExit(
            f"REFUSED: the archive sealed from {box} does not contain the tree its manifest describes "
            f"({difference}); the box changed while it was being archived. Nothing was sealed and "
            f"nothing was bound; rebuild the candidate.")
    archive_sha = release_package.hash_final_zip(archive)
    manifest["archive_name"] = ARCHIVE_NAME
    manifest["archive_sha256"] = archive_sha
    manifest["archive_sealed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"archive": str(archive), "archive_sha256": archive_sha, "package_sha256": package_sha,
            "members": len(members)}


def verify_sealed(out: Path) -> dict:
    """READ-ONLY: prove `out` is still exactly the candidate its builder sealed.

    Argus A180 (defect f01550956a98): the reusable identity is the archive the
    builder produced and sealed, with its exact manifest, never modified after
    sealing. This is the lane's replacement for its second seal. It writes
    nothing — no archive, no manifest field, no timestamp — and it never blesses
    a change by re-recording a digest. Every check is against what the manifest
    ALREADY records:

      * the manifest binds an archive identity (`archive_name`, `archive_sha256`);
      * the archive is there and its ZIP bytes hash to `archive_sha256`;
      * the archive's members are exactly the manifest's per-file inventory
        (every file, no extra member, every digest) and fold to `package_sha256`;
      * the box directory beside it is exactly that same inventory and fold, so a
        report, bytecode or edit that landed in the canonical box after the
        manifest is named.

    Any failure raises SystemExit("REFUSED: …") naming the difference.
    """
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    from lib import release_package  # noqa: PLC0415

    out = Path(out).resolve()
    manifest_path = out / MANIFEST_NAME
    box = out / "box"
    if not manifest_path.is_file():
        raise SystemExit(f"REFUSED: no {MANIFEST_NAME} at {out}; nothing to verify")
    if not box.is_dir():
        raise SystemExit(f"REFUSED: no box/ at {out}; nothing to verify")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = manifest.get("files") if isinstance(manifest.get("files"), dict) else None
    recorded_tree = str(manifest.get("package_sha256") or "")
    archive_name = str(manifest.get("archive_name") or "").strip()
    recorded_archive = str(manifest.get("archive_sha256") or "").strip()
    if expected is None or not recorded_tree:
        raise SystemExit(f"REFUSED: the manifest at {manifest_path} records no per-file inventory "
                         f"or tree digest; there is nothing to verify the candidate against")
    if not archive_name or not recorded_archive:
        raise SystemExit(f"REFUSED: the manifest at {manifest_path} binds no sealed archive identity "
                         f"(archive_name/archive_sha256); the builder did not seal this candidate")
    archive = out / archive_name
    if not archive.is_file():
        raise SystemExit(f"REFUSED: the sealed archive {archive} named by the manifest is not there")
    actual_archive = release_package.hash_final_zip(archive)
    if actual_archive != recorded_archive:
        raise SystemExit(
            f"REFUSED: the sealed archive hashes to {actual_archive[:12]} but the manifest records "
            f"{recorded_archive[:12]}; the archive changed after it was sealed")
    try:
        members, archive_fold, _archive_content = digest_archive(archive)
    except Exception as exc:  # noqa: BLE001 — unreadable is a refusal, never a pass
        raise SystemExit(f"REFUSED: the sealed archive {archive.name} cannot be read as a box "
                         f"({type(exc).__name__}: {exc})")
    if members != expected or archive_fold != recorded_tree:
        raise SystemExit(
            f"REFUSED: the sealed archive {archive.name} does not contain the tree its manifest "
            f"describes ({describe_tree_difference(expected, members)})")
    files, tree_fold, _content = digest_tree(box)
    if files != expected or tree_fold != recorded_tree:
        raise SystemExit(
            f"REFUSED: the box at {box} is not the tree its manifest describes "
            f"({describe_tree_difference(expected, files)}); the box changed after its manifest "
            f"was written. The sealed candidate is not re-sealed to match it.")
    return {"archive": str(archive), "archive_sha256": recorded_archive,
            "package_sha256": recorded_tree, "members": len(members)}


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Build a NON-RELEASE candidate box for an independent cold walk. "
            "Never publishes, locks, or produces a release."
        )
    )
    parser.add_argument("--seal-archive", default=None, metavar="OUT_DIR",
                        help="F1 step 14a: seal OUT_DIR/box into OUT_DIR/candidate-box.zip and bind "
                             "its ZIP hash into the manifest as archive_sha256. --out already seals; "
                             "never use this on a candidate that was sealed (it re-binds a new identity). "
                             "Nothing else is done.")
    parser.add_argument("--verify-sealed", default=None, metavar="OUT_DIR",
                        help="READ-ONLY: refuse unless OUT_DIR's archive, archive members and box/ are "
                             "exactly what its manifest records. Writes nothing.")
    parser.add_argument("--out", required=False, default=None, help="output directory (must not exist)")
    parser.add_argument("--commit", default=None, help="source commit (default: HEAD)")
    parser.add_argument("--keep-source", action="store_true",
                        help="retain the extracted source tree beside the box")
    args = parser.parse_args(argv)

    if args.seal_archive:
        sealed = seal_archive(Path(args.seal_archive))
        print(f"  archive:      {sealed['archive']}")
        print(f"  archive_sha:  {sealed['archive_sha256']}  (ZIP bytes — the identity a release may reuse unchanged)")
        print(f"  tree_sha:     {sealed['package_sha256']}  (per-file fold; not the same domain)")
        print(f"  members:      {sealed['members']}  (every archive member digested; the inventory is the manifest's)")
        return 0
    if args.verify_sealed:
        verified = verify_sealed(Path(args.verify_sealed))
        print("  VERIFIED (read-only; nothing was written): the candidate is exactly what its builder sealed")
        print(f"  archive:      {verified['archive']}")
        print(f"  archive_sha:  {verified['archive_sha256']}  (ZIP bytes, as the manifest recorded at the seal)")
        print(f"  tree_sha:     {verified['package_sha256']}  (archive members and box/ both fold to it)")
        print(f"  members:      {verified['members']}  (the manifest's inventory exactly)")
        return 0
    if not args.out:
        parser.error("--out is required to build a candidate box (or use --seal-archive OUT_DIR)")

    out = Path(args.out).resolve()
    if "releases" in out.parts:
        raise SystemExit(
            f"REFUSED: {out} is inside releases/. A candidate box is not a release; "
            "point --out somewhere else."
        )
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"REFUSED: {out} exists and is not empty")

    commit = source_commit(args.commit)
    out.mkdir(parents=True, exist_ok=True)
    # .resolve(): the verdict resolver compares Studio-relative paths, and on macOS
    # tempfile hands back /var/... while the loaded builder sees /private/var/...
    # through the symlink -- every kernel file then reads as "outside the root"
    # and the armed build refuses (argus-a172, 2026-09-06).
    workspace = (out / "_source" if args.keep_source else Path(tempfile.mkdtemp(prefix="candidate-src-"))).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    box = out / "box"
    box.mkdir()

    print("=" * 72)
    print(f"Candidate box (NOT a release) — source commit {commit[:12]}")
    print("=" * 72)
    print("[1/4] materializing tracked sources at the exact commit…")
    materialize(commit, workspace)
    print("[2/4] building the candidate's own index from those sources…")
    freshen_index(workspace)
    print("[3/4] emitting through production package functions…")
    # The commit's own committer date, so every clock the assembly writes is a
    # function of the commit rather than of the moment someone ran the build.
    commit_date = subprocess.run(
        ['git', 'show', '-s', '--format=%cI', commit],
        capture_output=True, text=True).stdout.strip()[:10]
    stats = emit_box(load_builder(workspace), box, commit_date=commit_date)
    print("[4/4] digesting and checking the Fresh-Box contract…")
    files, package_sha, content_sha = digest_tree(box)
    checks = contract_checks(box, workspace)

    manifest = {
        "schema_id": "tropo.candidate-box/v1",
        "not_a_release": True,
        "built_by": f"{TOOL_UID} tropo-build-candidate-box.py",
        "source_commit": commit,
        # The version the box declares, stamped into MANIFEST.md and
        # tropo-image-manifest.json. It is the tracked value at source_commit, NOT
        # a release: a candidate does not bump, and `not_a_release` above plus
        # `source_commit` are this box's identity.
        "box_declared_version": stats["box_version"],
        "manifest_root": stats["manifest_root"],
        "ship_artifact_entries": stats["entries"],
        "update_source": stats["update_source"],
        "file_count": len(files),
        "package_sha256": package_sha,
        # Same bytes minus the five artifacts that stamp their own build time
        # (SELF_TIMESTAMPED_ARTIFACTS, listed here so a reader of this manifest
        # alone knows what the number covers). Compare THIS across two builds to
        # ask whether one commit produced one box.
        "content_sha256": content_sha,
        "content_sha256_excludes": list(SELF_TIMESTAMPED_ARTIFACTS),
        "contract_checks": checks,
        "files": files,
    }
    (box.parent / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    # F1 step 14a: every candidate is sealed here, at once, and only here —
    # locally and in the lane alike. Nothing may touch box/, the archive or the
    # manifest afterwards: the lane runs its report-only gates on a scratch copy
    # and checks this seal with --verify-sealed, which is read-only (Argus A180,
    # defect f01550956a98). A report a release must ship is not added after this.
    sealed = seal_archive(out)

    print()
    print(f"  box:          {box}")
    print(f"  archive:      {sealed['archive']}  archive_sha {sealed['archive_sha256'][:12]}… (ZIP bytes)")
    print(f"  files:        {len(files)}")
    print(f"  package_sha:  {package_sha}  (every shipped byte)")
    print(f"  content_sha:  {content_sha}  (minus {len(SELF_TIMESTAMPED_ARTIFACTS)} self-timestamped artifacts)")
    print(f"  manifest:     {box.parent / MANIFEST_NAME}")
    print(f"  update-source: {stats['update_source']}")
    print()
    print("  contract checks (reported, not judged):")
    for key, value in checks.items():
        print(f"    {key}: {value}")
    print()
    print("  This box is NOT a release: no receipt, no version bump, no publish")
    print("  state, and nothing written outside --out. A human walks it; this")
    print("  tool does not record a verdict.")
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
