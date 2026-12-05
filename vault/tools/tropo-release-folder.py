#!/usr/bin/env python3
"""
---
uid: f0154b2e8d71
name: tropo-release-folder
type: tool
status: draft
owner: talos
extraction_scope: ship
domain: "One command from a locked commit to a self-proving release folder: a zip, the list of what is in it, and the proof that it was checked."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-release-folder.py --plan <uid> [--repo <path>] [--releases <path>]"
script_path: vault/tools/tropo-release-folder.py
created: 2026-09-16
created_by: talos-t81
governs: f01509d2252a
---

A release is a folder on disk.

Dev-spec f01509d2252a. Built by talos-t81 and talos-t82 under Argus A182's
direction. Mike names a commit; one command produces the folder; a separate command
publishes it on his word. Nothing in between asks a person anything, reads a per-machine
studio index, or consults a record of which agent did what.

SEVEN STEPS AND NOTHING ELSE:

  1. Read the plan from the repo's object store at HEAD, or at --plan-ref. A plan without
     `release_commit` refuses, naming the field.
  2. Export `release_commit`, run the ship list, run the box assembly on the export.
  3. CHECK the version — never stamp it. `release_commit` IS the release: version.md, the
     CHANGELOG section and the briefing notes are stamped in the repo before the commit is
     named. A program that stamps during assembly would write the old version into the
     manifests it generates in step 2 and the new one into version.md, and AC8 could never
     see it because a zero-change rebuild has old equal to new. (Ruled by Argus A182 on
     the builder's hole 2, 2026-09-16.)
  4. Write the manifests without a build time, zip in packing-list order, digest.
  5. Unzip into a SECOND scratch directory and run every check there and only there.
  6. Write release-proof.json, or release-stop.json and exit 1.
  7. Stop.

WHAT IT MAY READ: the plan from the object store named by --repo, the object store for
`release_commit`, the packing list it just produced, and the checks' own code. Never a
working tree, never the studio's index, never a run journal, a lifecycle record or the
event ledger. The index it derives INSIDE the box from shipped files is allowed and is
purged before the zip, exactly as the build does today; so is the one it derives inside
the scratch export (amendment row 6). This docstring avoids the literal names AC5's grep
looks for, so that grep stays a tripwire for code rather than prose.

STATUS, stated exactly rather than roundly. Steps 1 to 3 are built (talos-t81): the plan
resolves from the object store, the box is assembled from the export, the version is
checked. Steps 4 to 7 and --verify are built (talos-t82): the packing list is written from
the box with provenance read from the copy ledger, digested and zipped to the ruled
metadata; every check runs on a second, unzipped copy; the folder ends with a proof or a
stop file. The spec's AC5 to AC7 selectors are the open work.

The tool REFUSES rather than exiting 0 when asked for what is missing. A stub that returns
success is the false-green this whole spec exists to end, and it would be a particularly
stupid one to ship inside the program that is supposed to prove a release.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
_LIB = _TOOLS / "lib"
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))
from lib import suite_capture  # noqa: E402  (f015188cef9c: suite evidence beside the proof)

#: studio-relative path -> sha256 of the bytes each tool file had when this run loaded it.
#: The proof's tool_version carries it, so a reader can tell which code produced a box
#: without trusting the checkout (Argus A182, bus evt_b51c083be28ac6fe_00000920).
LOADED = {"vault/tools/tropo-release-folder.py":
          hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def _checkout_commit():
    try:
        return subprocess.run(["git", "-C", str(_TOOLS.parent.parent), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


#: Read when the program starts, not when the proof is written: measured, a commit made in
#: the checkout while a build ran was recorded as the code that built it.
CHECKOUT_COMMIT = _checkout_commit()


def _note_loaded(path: Path) -> None:
    rel = Path(path).resolve().relative_to(_TOOLS.parent.parent).as_posix()
    LOADED.setdefault(rel, hashlib.sha256(Path(path).read_bytes()).hexdigest())


def _load(module_name: str, path: Path):
    if str(_TOOLS) not in sys.path:
        sys.path.insert(0, str(_TOOLS))
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    _note_loaded(path)
    spec.loader.exec_module(module)
    return module


class Stop(SystemExit):
    """A refusal in the shape the spec fixes: check, file, cure, exit 1."""

    def __init__(self, check: str, file: str, cure: str):
        self.check, self.file, self.cure = check, file, cure
        print(f"check: {check}", file=sys.stderr)
        print(f"file: {file}", file=sys.stderr)
        print(f"cure: {cure}", file=sys.stderr)
        super().__init__(1)


def git(repo: str | Path, *args: str, binary: bool = False):
    proc = subprocess.run(["git", "--git-dir", str(repo), *args],
                          capture_output=True, check=True)
    return proc.stdout if binary else proc.stdout.decode("utf-8", "replace")


def resolve_plan(repo: str | Path, plan_uid: str, ref: str = "HEAD") -> dict:
    """The plan's `release_version` and `release_commit`, read from the object store.

    Resolved by uid through `git ls-tree` plus a front-matter check, never by opening a
    file on disk: `--repo` may name a bare clone, where there is no file to open. That is
    not a convenience — it is how AC5's claim that nothing reads a working tree is made
    true by construction rather than by inspection.
    """
    commit_rows = _load("_rf_commit_rows", _LIB / "commit_rows.py")
    listing = git(repo, "ls-tree", "-r", ref, "--name-only")
    candidates = [p for p in listing.splitlines()
                  if p.startswith("vault/files/") and plan_uid in p and p.endswith(".md")]
    if not candidates:
        raise Stop("plan-resolves",
                   f"vault/files/*{plan_uid}*.md at {ref}",
                   f"no governed file at {ref} carries uid {plan_uid}; check the uid, or "
                   f"pass --plan-ref naming a ref where the plan exists")
    if len(candidates) > 1:
        raise Stop("plan-resolves", ", ".join(sorted(candidates)),
                   "more than one file matches that uid; re-mint one side with "
                   "vault/tools/tropo-mint-id.py and re-run")

    path = candidates[0]
    body = git(repo, "show", f"{ref}:{path}")
    # The index tool's own front-matter reader, not a new one: `split_frontmatter` and
    # `get_scalar` are what every collector uses, so a plan parses here exactly as it
    # parses everywhere else in the Studio — including the duplicate-key behaviour.
    index_tool = commit_rows.index_tool()
    block = index_tool.split_frontmatter(body)
    if block is None:
        raise Stop("plan-resolves", path,
                   "the file carries no front matter; a release plan is a governed record "
                   "and must declare uid, release_version and release_commit")
    front_matter = {
        "uid": index_tool.get_scalar(block, "uid"),
        "release_version": index_tool.get_scalar(block, "release_version"),
        "release_commit": index_tool.get_scalar(block, "release_commit"),
    }
    if str(front_matter.get("uid") or "") != plan_uid:
        raise Stop("plan-resolves", path,
                   f"the file matched by name declares uid "
                   f"{front_matter.get('uid')!r}, not {plan_uid!r}")

    version = str(front_matter.get("release_version") or "").lstrip("v")
    commit = str(front_matter.get("release_commit") or "")
    if not version:
        raise Stop("plan-declares-version", path,
                   "the plan declares no release_version; add it to the plan's front "
                   "matter and re-run")
    if not commit:
        # NAMING THE FIELD IS THE WHOLE REFUSAL. A plan without release_commit does not
        # identify a release: the content would come from whatever the tool happened to
        # be pointed at, which is the ambiguity the proof exists to remove.
        raise Stop("plan-declares-commit", path,
                   "the plan declares no release_commit; add release_commit: <40-hex sha> "
                   "to the plan's front matter naming the commit the release is built "
                   "from, then re-run")
    if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit.lower()):
        raise Stop("plan-declares-commit", path,
                   f"release_commit {commit!r} is not a full 40-hex sha; a short sha or a "
                   f"ref is not an identity, name the full commit")
    return {"uid": plan_uid, "path": path, "release_version": version,
            "release_commit": commit.lower(), "plan_ref": ref}


def built_by_label(declared: str | None) -> str:
    """Who to record as the builder — a declared agent or principal label, never the OS
    account (Argus A183, 2026-09-17).

    The proof is copied onto a release entry that ships, so `getpass.getuser()` here put
    the founder's machine account into a governed record other studios read. An absent
    label records `unrecorded`, which is the honest answer and cannot be mistaken for one.
    """
    label = (declared or "").strip()
    return label or "unrecorded"


def resolve_last_shipped_plan(repo: str | Path, ref: str = "HEAD") -> dict:
    """The last shipped plan, read from release-plan front matter at `ref` (AC11).

    Shipped means `status: done` with a `release_commit`: the highest strict-semver
    `release_version` among those wins. The chosen uid then goes through `resolve_plan`,
    so the lane's plan passes exactly the checks a named plan does. Read with `git grep`
    against the tree, so a bare clone answers the same as a checkout.
    """
    index_tool = _load("_rf_commit_rows", _LIB / "commit_rows.py").index_tool()
    listing = subprocess.run(
        ["git", "--git-dir", str(repo), "grep", "-l", "-E", "^release_commit:", ref,
         "--", "vault/files/"], capture_output=True, text=True)
    if listing.returncode not in (0, 1):
        raise Stop("plan-resolves", f"vault/files at {ref}",
                   f"git grep could not read {ref}: {listing.stderr.strip()}")
    best = None
    for path in (line.split(":", 1)[1] for line in listing.stdout.splitlines()):
        block = index_tool.split_frontmatter(git(repo, "show", f"{ref}:{path}")) or ""
        fields = {k: str(index_tool.get_scalar(block, k) or "")
                  for k in ("uid", "type", "status", "release_version")}
        version = fields["release_version"].lstrip("v")
        if (fields["type"] != "release-plan" or fields["status"] != "done"
                or not re.fullmatch(r"\d+\.\d+\.\d+", version)):
            continue
        key = tuple(int(part) for part in version.split("."))
        if best is None or key > best[0]:
            best = (key, fields["uid"])
    if best is None:
        raise Stop("plan-resolves", f"vault/files at {ref}",
                   "no release-plan with status: done carries release_commit; name a plan "
                   "with --plan, or add release_commit to the last shipped plan")
    return resolve_plan(repo, best[1], ref)


#: THE ONE NAMED ALLOWANCE (argus-a203's round 2 on f0156dcd2699, R2-1). v1.101.0 shipped two
#: argo-private test fixtures, and Mike ruled "not a huge issue. just stop forward shipping": no
#: history rewrite. So a zero-change rebuild of v1.101.0, which runs today's builder on that
#: commit, must still reproduce what shipped, while Step 10.0 refuses the same records in any
#: other build. Exactly these two paths, at exactly this commit, only while it is still the
#: last shipped release: the allowance expires by itself when a newer release ships, and
#: every run that meets it says so.
#: The third path is not private content: tropo-build-candidate-box.py shipped in v1.101.0
#: labelled argo-private in its docstring frontmatter, a mislabel corrected since (R2-2). Once
#: Step 10.0 read tools' frontmatter, the zero-change rebuild of that commit refused on it
#: (measured by talos-t99 at 9db9c8099: stops 1, check no-private-record-packed, that file).
SHIPPED_PRIVATE_ALLOWANCE = {
    "release_commit": "ac488d4f16cac5f9d00a400860c47a03ecbc6be0",
    "version": "1.101.0",
    "paths": ("vault/tools/tests/fixtures/d445af8b_verify/7b921d17.md",
              "vault/tools/tests/fixtures/d445af8b_verify/a0521adf.md",
              "vault/tools/tropo-build-candidate-box.py"),
    "why": ("v1.101.0 shipped these labelled argo-private: two test fixtures that were private, "
            "and one tool that was mislabelled (f0156dcd2699); the zero-change rebuild "
            "reproduces what shipped, and history is not rewritten"),
}


def shipped_private_allowance(repo: str | Path, commit: str,
                              allowance: dict = SHIPPED_PRIVATE_ALLOWANCE) -> tuple:
    """`(paths, reason)` Step 10.0 may let through for a build of `commit`: the allowance's
    paths when `commit` is exactly its release commit AND that commit is still the last
    shipped release; otherwise no paths. A build of that commit prints which, every run."""
    if commit != allowance["release_commit"]:
        return frozenset(), ""
    try:
        last = resolve_last_shipped_plan(repo)
    except SystemExit as exc:   # a Stop: nothing shipped can be resolved at HEAD
        print(f"named allowance NOT APPLIED: the last shipped release could not be resolved "
              f"({getattr(exc, 'cure', exc)})")
        return frozenset(), ""
    if last.get("release_commit") != allowance["release_commit"]:
        print(f"named allowance EXPIRED: v{last.get('release_version')} "
              f"({str(last.get('release_commit'))[:9]}) is the last shipped release, so "
              f"v{allowance['version']}'s {len(allowance['paths'])} private paths are refused "
              f"like any other")
        return frozenset(), ""
    print(f"named allowance APPLIED to this rebuild of v{allowance['version']} at "
          f"{allowance['release_commit'][:9]}, the last shipped release: "
          + ", ".join(allowance["paths"]))
    return frozenset(allowance["paths"]), (
        f"allowed by name for v{allowance['version']} at {allowance['release_commit'][:9]} "
        f"while it is the last shipped release: {allowance['why']}")


def load_builder_for_export(export: Path, resolver=None):
    """The RUNNING tool's build functions, pointed at the export.

    THIS IS THE SPEC'S OWN SENTENCE MADE TRUE: content comes from `release_commit`,
    assembly code comes from the running tool, whose version the proof records. The
    candidate builder's `load_builder` does the opposite — it loads
    `tropo-build-release.py` from inside the export — which is right for a candidate box,
    where the point is to run the commit's own build code, and wrong here.

    MEASURED, not reasoned: pointing `load_builder` at an export of the v1.98.0 release
    commit raised `AttributeError: module has no attribute
    'assembly_ship_artifact_capsule_path'`. Of course it did — that function was written
    tonight and ff7267cd is from the 14th. Every release built this way would run whatever
    build code its own commit happened to carry, so a fix made today could never reach a
    rebuild of last week's release, and two releases built by "the same program" would not
    be built by the same program at all.

    This is also what the source-tree threading was for. Loading today's builder against
    an old export only works because every assembly step now takes the tree explicitly
    instead of resolving it from where the module was loaded.
    """
    spec = importlib.util.spec_from_file_location(
        "tropo_release_folder_builder", _TOOLS / "tropo-build-release.py")
    builder = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = builder
    _note_loaded(_TOOLS / "tropo-build-release.py")
    spec.loader.exec_module(builder)
    # The builder imports the verdict algebra as a package module, not through _load.
    _note_loaded(Path(sys.modules["lib.ship_verdict"].__file__))
    builder.tropo_roots.STUDIO_ROOT = export
    builder.tropo_roots.VAULT_DIR = export / "vault"
    # The builder's own index file name, re-rooted at the export: one reader of the name.
    builder.INDEX_PATH = str(export / "vault" / Path(builder.INDEX_PATH).name)
    builder.SHIP_ARTIFACT_CAPSULE_PATH = str(
        export / "vault" / "capsules" / "tropo-ship-artifact.capsule.md")
    builder.DRY_RUN = False
    # Arm the ship-verdict resolver, as the release build does first thing in main().
    # Unarmed, copy_file ships everything: no ROOT MANIFEST row and no ship-artifact DENY
    # would apply to anything this program assembles. The resolver comes from the COMMIT's
    # rows (task f015063bf33c) — this was the third reader of the export's derived index,
    # and with that index gone an index-built resolver came back empty: measured, the box
    # then lost docs/tropo-studio-map.md and step 9b2 refused.
    armed, _census = builder.init_ship_verdicts(export, builder.INDEX_PATH, resolver=resolver)
    # AND THEN IT SAYS SO, HERE, BY NAME.
    #
    # An empty resolver is not a gate that lets things through — measured, it is worse.
    # `_build_verdict_resolver` over a tree with no index returns a ShipVerdictResolver
    # carrying 0 file rules and 0 folder rules, and that object resolves EVERY path to
    # `DENY / ships=False / is_unruled=True`. So the build does not fail where the gate
    # is; it assembles a short box and fails much later, at step 9b2, complaining that
    # `docs/tropo-studio-map.md` is missing. That is exactly what happened to talos-t83:
    # unit tests green, walker equivalence exact, and only the whole-program build said
    # anything — and what it said named the wrong thing.
    #
    # The defect was a gate that went QUIET, not one that refused (Argus A183,
    # evt_b51c083be28ac6fe_00000981 item 4). A build whose ship gate carries no rules has
    # not made a single ship decision it can defend, so it stops here, at the seam where
    # the fact exists, rather than shipping a box and letting a downstream step guess.
    # [talos-t84, 2026-09-18, task f015063bf33c]
    if not (armed.file_rule_count or armed.folder_rule_count):
        raise Stop(
            "ship-verdict-resolver-armed",
            "the ROOT MANIFEST rows at this commit",
            "the ship-verdict resolver carries no rules, so every path would resolve "
            "DENY/unruled and this build would assemble a short box that only fails "
            "later and under another check's name; build the resolver from the commit's "
            "own rows (CommitRowSource.build_resolver) and pass it in")
    return builder


def check_version_is_stamped(export: Path, version: str) -> None:
    """Step 3: the COMMIT must already name this version. A check, never a stamp.

    `release_commit` IS the release. version.md, the CHANGELOG section and the briefing
    notes are stamped in the repo before the commit is named, as v1.98 already did. This
    program writes a version nowhere.

    WHY THAT IS A RULING AND NOT A PREFERENCE. The first draft of the spec had this step
    STAMP the version, ordered after the assembly. But the assembly generates MANIFEST.md
    and tropo-image-manifest.json from the box's own declared version, so on a forward
    release both manifests would ship the OLD version while version.md shipped the new one
    — and AC8 could never catch it, because a zero-change rebuild of v1.98.0 has old equal
    to new. Argus A182 ruled the commit carries its stamp and this step became a check,
    which kills the whole class rather than ordering around it.

    Three readers, none of them new: the version file, the changelog heading, and
    `lib/briefing_notes.briefing_stamp_problem` — the one shared briefing reader, so a
    briefing that satisfies the publisher satisfies this too.
    """
    briefing_notes = _load("_rf_briefing", _LIB / "briefing_notes.py")

    version_file = export / ".tropo" / "version.md"
    if not version_file.is_file():
        raise Stop("version-file-present", ".tropo/version.md",
                   f"the commit carries no .tropo/version.md; stamp the release in the "
                   f"repo before naming its commit: "
                   f"python3 vault/tools/tropo-build-release.py --stamp-version {version}")
    declared = version_file.read_text(encoding="utf-8").strip().lstrip("v")
    if declared != version:
        raise Stop("version-file-matches-plan", ".tropo/version.md",
                   f"the commit declares {declared!r} and the plan declares {version!r}; "
                   f"name the commit that carries this release's stamp, or stamp it "
                   f"(python3 vault/tools/tropo-build-release.py --stamp-version {version}), "
                   f"commit, and re-point release_commit")

    changelog = export / "CHANGELOG.md"
    if not changelog.is_file():
        raise Stop("changelog-present", "CHANGELOG.md",
                   "the commit carries no CHANGELOG.md")
    if f"## [{version}]" not in changelog.read_text(encoding="utf-8", errors="replace"):
        raise Stop("changelog-names-version", "CHANGELOG.md",
                   f"no '## [{version}]' section at this commit; write the changelog "
                   f"section before naming the release commit")

    problem = briefing_notes.briefing_stamp_problem(version, root=str(export))
    if problem:
        raise Stop("briefing-names-version", briefing_notes.BRIEFING_NOTES_REL,
                   f"{problem}; stamp the briefing notes in the repo before naming the "
                   f"release commit — this program never stamps")
    print(f"version check: {version} named in .tropo/version.md, CHANGELOG.md "
          f"and {briefing_notes.BRIEFING_NOTES_REL}")


def run_shipped_harness(box: Path, commit_date: str) -> Path:
    """Run the box's OWN mechanical harness against the assembled tree, as step 2's last act.

    IT SHIPS, AND THE REASON IS THE STRANGER. `test-report.md` is not a build artefact
    that leaked: START-TROPO.md — the first thing a stranger opening the zip reads — names
    it as the result of the mechanical checks that ran against this package, and
    test-harness-l2.py says "see test-report.md". A box without it points a newcomer at a
    file that is not there, which is a first-minute blocker of exactly the class v1.98
    shipped fixes for. The release gate used to write it by hand after assembly; this runs
    the same code the box carries, at the same point, so the file is produced by the
    program rather than by a person remembering.

    The SHIPPED harness, not this studio's: `.tropo/scripts/test-harness-check.py` inside
    the box. The report then describes the artefact using the artefact's own checks, which
    is what it claims to be.

    Its verdicts are NOT the evidence — release-proof.json is, written from a re-run on the
    UNZIPPED copy in step 5, outside the bytes it judges. A report written into the thing
    it reports on can only ever be a courtesy copy; step 5 stops on any disagreement
    between the two. (Ruled by Argus A182, 2026-09-16, after measuring the stranger path.)
    """
    harness = box / ".tropo" / "scripts" / "test-harness-check.py"
    if not harness.is_file():
        raise Stop("shipped-harness-present", ".tropo/scripts/test-harness-check.py",
                   "the assembled box carries no mechanical harness, so the report "
                   "START-TROPO.md points a stranger at cannot be produced")
    result = subprocess.run(
        [sys.executable, str(harness), "--release-dir", str(box)],
        capture_output=True, text=True,
    )
    report = box / "test-report.md"
    if not report.is_file():
        tail = (result.stderr or result.stdout or "").strip().splitlines()[-4:]
        raise Stop("shipped-harness-writes-its-report", "test-report.md",
                   "the harness ran and wrote no report: " + " | ".join(tail))
    pin_report_clock(report, commit_date)
    verdict = "PASS" if result.returncode == 0 else f"exit {result.returncode}"
    print(f"  shipped harness: test-report.md written ({verdict})")
    return report


def pin_report_clock(report: Path, commit_date: str) -> int:
    """Any build date in the report becomes the commit's date, as the catalogs do.

    Same rule and same reason as `step_9b4_pin_catalog_clocks`: a member whose bytes
    depend on when the build ran makes two builds of one commit differ. Reported when it
    finds nothing, never silent — a pin that quietly does nothing looks identical to one
    that had nothing to do, and those are opposite facts.
    """
    from datetime import datetime
    build_date = datetime.now().strftime("%Y-%m-%d")
    if build_date == commit_date:
        return 0
    text = report.read_text(encoding="utf-8")
    hits = text.count(build_date)
    if not hits:
        print(f"  test-report.md carries no build date {build_date}; nothing pinned")
        return 0
    report.write_text(text.replace(build_date, commit_date), encoding="utf-8")
    print(f"  test-report.md: pinned {hits} clock(s) to the commit date {commit_date}")
    return hits


#: Every zip entry's timestamp: the earliest a zip can express. A real mtime is a clock.
ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


def blob_modes(repo: str | Path, commit: str) -> dict:
    """Every path at the commit -> its git mode ("100644", "100755", "120000")."""
    modes = {}
    for line in git(repo, "ls-tree", "-r", commit).splitlines():
        meta, _, path = line.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[1] == "blob":
            modes[path] = parts[0]
    return modes


def digest_rows(box: Path, rows: list) -> str:
    """Step 4's digests: `sha256` onto every row, then `content_sha256` over them.

    `content_sha256` is the promise — one commit yields one packing list — so it is taken
    over the per-file digests IN LIST ORDER, one lowercase hex digest per line, and over
    nothing else: not the zip, whose DEFLATE bytes are not promised across zlib builds.
    """
    for row in rows:
        member = box / row["to"]
        if not member.is_file():
            raise Stop("packing-list-matches-box", row["to"],
                       "the packing list names a file the assembled box does not hold; "
                       "the list must be written from the box, never ahead of it")
        row["sha256"] = hashlib.sha256(member.read_bytes()).hexdigest()
    return hashlib.sha256(
        "".join(row["sha256"] + "\n" for row in rows).encode("ascii")).hexdigest()


def write_zip(box: Path, rows: list, zip_path: Path, modes: dict) -> str:
    """Zip the box in packing-list order with fixed entry metadata; return zip_sha256.

    Every parameter is Argus A182's ruling (bus evt_b51c083be28ac6fe_00000909): one
    ZipInfo per member, date_time 1980-01-01, create_system 3, external_attr from the git
    blob mode of the member's source (100755 -> 0o100755, anything else and every
    GENERATED member -> 0o100644), DEFLATED at level 6, Zip64 allowed, and NO directory
    entries — the recipient's unzip creates directories. Not shutil.make_archive: it
    writes each file's mtime, which is a clock in the zip.

    `zip_sha256` is recorded, not promised: the same members through another zlib build
    may deflate to different bytes. `content_sha256` is the promise.
    """
    seen = set()
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", allowZip64=True) as archive:
        for row in rows:
            name = row["to"]
            if name in seen:
                raise Stop("packing-list-destinations-unique", name,
                           "two rows name one destination; the box holds one file there, "
                           "so one of the rows describes bytes that did not ship")
            seen.add(name)
            info = zipfile.ZipInfo(name, date_time=ZIP_EPOCH)
            info.create_system = 3
            # Keyed on `from`, which a GENERATED row does not carry, so it takes 644.
            source_mode = modes.get(row.get("from") or "")
            info.external_attr = (0o100755 if source_mode == "100755" else 0o100644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, (box / name).read_bytes(), compresslevel=6)
    return hashlib.sha256(zip_path.read_bytes()).hexdigest()


def assemble(repo: str | Path, commit: str, work: Path, box_name: str = "box") -> dict:
    """Step 2: export the commit, derive its index in the export, assemble the box.

    THE EXPORT-LOCAL INDEX IS ALLOWED, AND THE DISTINCTION IS THE POINT. AC5's rule is that
    the program never reads the STUDIO's index or any per-machine derived state. An index
    derived from the commit's own files, inside the scratch export, by the same
    rebuild-index code the in-box rebuild already runs, is the commit read twice through
    two views — derived in scratch, read only by this build, discarded with the scratch,
    never written to the studio. Argus A182 ruled it on that footing rather than on the
    literal reading, and it is amendment row 6 for AC5 and Inputs-closed. The alternative,
    a commit-backed row source feeding the manifest walker with no index anywhere, is the
    truer answer and is filed as its own task after AC8; it is not tonight's.

    The ship list is passed in directly, so `step_4_copy_ship_entries` never consults an
    index at all — only the ship-artifact manifest walk does.
    """
    candidate = _load("_rf_candidate", _TOOLS / "tropo-build-candidate-box.py")
    ship_list = _load("_rf_ship_list", _TOOLS / "tropo-ship-list.py")
    commit_rows = _load("_rf_commit_rows2", _LIB / "commit_rows.py")

    export = work / "export"
    # Named as a recipient's unzip names it: the shipped harness records its folder's
    # basename in test-report.md, which ships, and step 5 re-runs it in a folder of the
    # same name so the two reports can be compared byte for byte.
    box = work / box_name
    box.mkdir(parents=True, exist_ok=True)
    commit_rows.export_commit(repo, commit, export)

    # The packing list, the ship entries the assembly copies, the manifest channel's
    # entries and the doc-currency gate's governed uids: every one from the commit through
    # the collectors. Nothing here derives an index (task f015063bf33c).
    with commit_rows.CommitRowSource(repo, commit, export_root=export) as source:
        rows, counts, folders = ship_list.build_rows(source)
        # THE ASSEMBLY COPIES EXACTLY WHAT THE LIST SAYS SHIPS, and the filter is why.
        # `selection_rows()` is the scope-level selection; the ship list then applies the
        # rules that are the LIST's own — the unwired-migration strip and the verdict gate
        # — so handing the assembly `selection_rows()` raw hands it rows the list already
        # refused. Measured on the first end-to-end run: 504 entries passed against a 503-row
        # packing list, the extra being 3ca544f2, the migration playbook whose undeclared
        # ride broke bootstrap on every v1.90-v1.93 box. It did not reach this box only
        # because step_4_copy_ship_entries carries its own copy of the same strip — which is
        # the one-fact-two-readers shape, and I would rather the list be the single reader
        # than rely on a second guard agreeing with it.
        shipped_uids = {row.get("uid") for row in rows if row.get("uid")}
        ship_entries = [r for r in source.selection_rows()
                        if str(r.get("uid") or "") in shipped_uids]
        blobs = source.blobs()
        manifest_entries = source.manifest_entries()
        governed_uids = source.governed_uids()
        verdict_resolver = source.build_resolver()
    # The governed selection, not the packing list: that is written from the box in step 4.
    ship_list_path = work / "ship-list.jsonl"
    ship_list.write_rows(rows, ship_list_path)
    ship_list.print_counts(counts, folders)

    commit_date = git(repo, "show", "-s", "--format=%cI", commit).strip()[:10]
    builder = load_builder_for_export(export, resolver=verdict_resolver)
    # The one named allowance Step 10.0 may honour, for this commit only (R2-1).
    builder.PACKED_PRIVATE_ALLOWED, builder.PACKED_PRIVATE_ALLOWANCE = shipped_private_allowance(
        repo, commit)
    # The version the box's derived strings are stamped with comes from the commit's own
    # version.md, never the plan: one source of truth, which step 3 then checks against
    # the plan. Stamping from it is a transform of that source, not a version this program
    # chose (Argus A182, amendment row 13).
    commit_version = (export / ".tropo" / "version.md").read_text(
        encoding="utf-8").strip().lstrip("v")
    stats = candidate.emit_box(
        builder, box,
        source_tree=str(export),
        ship_entries=ship_entries,
        manifest_entries=manifest_entries,
        commit_date=commit_date,
        release_version=commit_version,
    )
    report = run_shipped_harness(box, commit_date)
    # THE HARNESS IS THE LATE TOOL RUN. It executes the box's own wrapped tools, so it
    # re-mints the writer seed and re-writes the tool-call log inside the box after emit_box
    # purged them (first-use 007, f01586e8cc5b). The SAME purge runs again here, one list,
    # before the manifests are re-stamped, so they describe the tree that ships. A caller's
    # own log is never under the box; only the box is touched.
    builder.step_10_2_purge_run_local_artifacts(str(box))
    # The manifests must describe every shipped file, and the report is written after
    # emit_box stamped them: measured on a v1.98.0 rebuild, test-report.md was absent from
    # both while the shipped release's manifests list it, so an update would neither
    # deliver nor verify it. Re-stamped through the same functions, in emit_box's order:
    # MANIFEST.md, then the image manifest, which is last because it describes the rest
    # (Argus A182 ruling, bus evt_b51c083be28ac6fe_00000929).
    # The previous image manifest leaves first, as it did not exist when emit_box stamped
    # MANIFEST.md: measured, re-stamping with it present gave MANIFEST.md a row for it
    # whose hash went stale the moment step 9d rewrote it, the one row of 1,592 that did not
    # match the zip. The shipped v1.98.0 release has no such row.
    (box / "tropo-image-manifest.json").unlink(missing_ok=True)
    builder.step_9_generate_manifest(str(box), stats["box_version"])
    builder.step_9d_emit_image_manifest(str(box), stats["box_version"])

    print(f"assembled: {sum(1 for _ in box.rglob('*') if _.is_file())} members "
          f"from {len(ship_entries)} ship entries at {commit[:12]}")
    return {"export": export, "box": box, "ship_list": ship_list_path,
            "rows": rows, "counts": counts, "stats": stats, "blobs": blobs,
            "governed_uids": governed_uids,
            "ledger": dict(builder.SHIP_CENSUS.copies), "commit_date": commit_date}


def packing_list_from_box(box: Path, export: Path, ship_rows: list, ledger: dict,
                          blobs: dict) -> list:
    """Step 4: one row per file the box holds, provenance READ from the copy ledger.

    Ruled by Argus A182 (bus evt_b51c083be28ac6fe_00000916) on a measured stop: inferring
    provenance from path and bytes named Argo's studio memory as the source of skeleton
    files and called 41 copies GENERATED. So nothing here infers a source. A member on the
    ship list carries its ship row. A member `copy_file` recorded carries the recorded
    source and that blob, channel `copy` when its bytes equal the source's and
    `transformed` when a later step rewrote them. A member with no record is GENERATED;
    if its bytes equal a shipped member it says so with `duplicate_of`, and if they equal
    only an export file that did not ship, the ledger missed a copy and the run stops
    naming both, because the ledger is only worth anything if nothing gets past it.
    """
    ship_by_to = {row["to"]: row for row in ship_rows}
    export_digests = {}
    for path in sorted(p for p in export.rglob("*") if p.is_file()):
        export_digests.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(),
                                  path.relative_to(export).as_posix())
    rows, counts = [], {"ship": 0, "copy": 0, "transformed": 0, "generated": 0,
                        "duplicate_of": 0}
    shipped_digests, unrecorded = {}, []
    for member in sorted((p for p in box.rglob("*") if p.is_file()),
                         key=lambda p: p.relative_to(box).as_posix()):
        rel = member.relative_to(box).as_posix()
        record = ledger.get(str(member))
        if rel in ship_by_to or record:
            shipped_digests.setdefault(hashlib.sha256(member.read_bytes()).hexdigest(), rel)
        if rel in ship_by_to:
            rows.append(dict(ship_by_to[rel]))
            counts["ship"] += 1
        elif record:
            source, verdict, _exempt = record
            if not blobs.get(source):
                # A copy whose recorded source is not a file at the commit names nothing a
                # reader can check. Measured once already: a normalized verdict key
                # recorded in place of the real path made 115 sources name no file.
                raise Stop("every-copy-names-a-commit-file", rel,
                           f"the copy ledger records source {source!r}, which is not a "
                           f"file at the commit; record the real source path in copy_file")
            same = (export / source).read_bytes() == member.read_bytes()
            channel = "copy" if same else "transformed"
            row = {"from": source, "to": rel, "verdict": verdict, "channel": channel,
                   "git": blobs[source]}
            rows.append(row)
            counts[channel] += 1
        else:
            unrecorded.append((rel, member))
    # Judged after every shipped member's digest is known, so the order of the walk cannot
    # decide whether a duplicate is seen as one. Ruled A by Argus A182 (bus
    # evt_b51c083be28ac6fe_00000917) on the v1.98.0 box, where exactly 26 members hit
    # this: the nav tree, written by the box's own rehydrate over files that already
    # shipped. Bytes equal to a SHIPPED member leak nothing and say so with duplicate_of;
    # bytes found only in the export entered without a verdict, and that stops. No path
    # is exempt, so a leak inside the nav tree still stops.
    for rel, member in unrecorded:
        digest = hashlib.sha256(member.read_bytes()).hexdigest()
        row = {"to": rel, "verdict": "GENERATED"}
        if digest in shipped_digests:
            row["duplicate_of"] = shipped_digests[digest]
            counts["duplicate_of"] += 1
        elif digest in export_digests:
            raise Stop("every-copy-is-recorded", rel,
                       f"its bytes equal {export_digests[digest]} in the export, which did "
                       f"not ship, and no copy was recorded; route the step that wrote it "
                       f"through copy_file so a verdict decides whether it ships")
        rows.append(row)
        counts["generated"] += 1
    rows.sort(key=lambda row: row["to"])
    print("packing list: " + " | ".join(f"{k} {v}" for k, v in counts.items())
          + f" | total {len(rows)} | ledger {len(ledger)}")
    return rows


#: Everything this program writes into <releases>/v<version>/, besides the zip itself. The
#: two suite-evidence files come last, in that order (f015188cef9c).
FOLDER_OUTPUTS = ("packing-list.jsonl", "release-proof.json", "release-stop.json",
                  "suite-evidence.json", "suite-evidence.tar")


def release_folder(releases: Path, version: str) -> Path:
    """`<releases>/v<version>/`, refused if it holds anything this program did not write.

    THE ONE REFUSAL IN STEP 7, AND ITS HARM IN ONE SENTENCE: the default releases root
    is the studio's real `tropo-releases/`, whose `v1.98.0/` holds the shipped `dist/`,
    the saga journal and the publish state, so "recreate the folder from scratch" on a
    zero-change rebuild would delete the release it is rebuilding. Measured before
    writing this (talos-t82). A folder that is absent or holds only our own outputs is
    replaced freely; anything else stops before any work is done.
    """
    folder = Path(releases).resolve() / f"v{version}"
    ours = set(FOLDER_OUTPUTS) | {f"tropo-os-v{version}.zip"}
    if folder.exists():
        foreign = sorted(p.name for p in folder.iterdir() if p.name not in ours)
        if foreign:
            raise Stop("release-folder-is-ours", str(folder),
                       f"it holds {', '.join(foreign[:6])}, which this program did not "
                       f"write; pass --releases <an empty directory>, or move the folder "
                       f"aside yourself. This program never deletes a folder it did not "
                       f"make")
    return folder


def prepare_folder(folder: Path) -> None:
    """Recreate the folder from scratch: our outputs removed, nothing else ever touched."""
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.iterdir():
        path.unlink()   # release_folder() has already proved every entry is ours


#: The assembly code the proof must name, by the director's list. A run that did not load
#: one of these did not build a box, and the proof says which is missing.
ASSEMBLY_TOOLS = ("vault/tools/tropo-release-folder.py", "vault/tools/tropo-ship-list.py",
                  "vault/tools/lib/commit_rows.py", "vault/tools/tropo-build-release.py",
                  "vault/tools/lib/ship_verdict.py", "vault/tools/tropo-build-candidate-box.py")


def tool_version() -> dict:
    """WHAT ran, not where: the sha256 of every tool file as this run loaded it, plus the
    checkout commit for orientation. Ruled by Argus A182 over a checkout commit with
    `+dirty`, which says where the build ran and cannot say which code built the box.

    Files loaded through `_load` are hashed as they load. Modules the tools import as
    packages (lib.*, and .tropo/scripts/lib/ship_extract, which the build needs and which
    is not under vault/tools — measured when the program first ran from a code-only
    studio) are hashed here, at proof time, from the file each module was loaded from.
    """
    root = _TOOLS.parent.parent
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if path and Path(path).suffix == ".py" and Path(path).resolve().is_relative_to(root):
            _note_loaded(Path(path))
    missing = [rel for rel in ASSEMBLY_TOOLS if rel not in LOADED]
    return {"checkout_commit": CHECKOUT_COMMIT, "files": dict(sorted(LOADED.items())),
            "assembly_tools_not_loaded": missing}


# derive_export_index is GONE (task f015063bf33c). It derived an index inside the export
# for two readers — the manifest walker and build-doc-currency's uid arm — and Argus A182
# allowed it as amendment row 6 while ruling the truer answer its own task. Both readers
# now take commit-backed rows from lib/commit_rows.CommitRowSource, so "reads the commit
# and nothing else" is true by construction rather than by a ruling.


def check_packing_list_matches_bytes(unzipped: Path, rows: list, content_sha256: str) -> str:
    names = {p.relative_to(unzipped).as_posix() for p in unzipped.rglob("*") if p.is_file()}
    listed = {row["to"] for row in rows}
    if names - listed:
        raise Stop("packing-list-matches-bytes", sorted(names - listed)[0],
                   "the zip holds a member the packing list does not name; the list and "
                   "the zip were written from different boxes")
    if listed - names:
        raise Stop("packing-list-matches-bytes", sorted(listed - names)[0],
                   "the packing list names a member the zip does not hold")
    for row in rows:
        if hashlib.sha256((unzipped / row["to"]).read_bytes()).hexdigest() != row["sha256"]:
            raise Stop("packing-list-matches-bytes", row["to"],
                       "the unzipped bytes differ from the packing list's sha256; the zip "
                       "does not carry what the list says it does")
    recomputed = hashlib.sha256(
        "".join(row["sha256"] + "\n" for row in rows).encode("ascii")).hexdigest()
    if recomputed != content_sha256:
        raise Stop("packing-list-matches-bytes", "packing-list.jsonl",
                   "content_sha256 recomputed from the list differs from the one recorded")
    return f"{len(rows)} members; every sha256 and content_sha256 equal"


def check_no_absolute_paths(unzipped: Path) -> str:
    """Whole-zip private data, through the one scanner, on the unzipped copy.

    THE SCANNER'S ALLOWLIST IS MATCHED AGAINST THE ABSOLUTE PATH, so a scratch directory
    under a folder named `releases` or `workspace` would allowlist every member and the
    check would pass having read nothing. Rather than grow a second reader of the
    patterns, this asks the scanner's own `is_allowlisted` what it WOULD exempt by
    box-relative path and stops when the run exempted anything else.
    """
    scanner_path = _TOOLS / "tropo-validate-no-absolute-paths.py"
    try:
        scanner = _load("_rf_scanner", scanner_path)
        proc = subprocess.run([sys.executable, str(scanner_path), str(unzipped)],
                              capture_output=True, text=True, cwd=str(unzipped))
    except (ImportError, OSError) as exc:
        raise Stop("no-absolute-paths", str(scanner_path),
                   f"could-not-run: {exc}; the scanner must load for the release to be "
                   f"checked")
    seen = re.search(r"Files scanned: (\d+) \((\d+) allowlisted", proc.stdout)
    if proc.returncode not in (0, 1) or not seen:
        raise Stop("no-absolute-paths", str(scanner_path),
                   f"could-not-run: exit {proc.returncode}; "
                   + (proc.stderr or proc.stdout).strip()[-200:])
    scanned, exempt = int(seen.group(1)), int(seen.group(2))
    expected = sum(1 for f in scanner.walk_files(unzipped) if scanner.is_allowlisted(
        Path("/" + f.relative_to(unzipped).as_posix()), False))
    if exempt != expected:
        raise Stop("no-absolute-paths", str(unzipped),
                   f"the scanner allowlisted {exempt} members where their paths inside the "
                   f"zip allowlist {expected}: the scratch path matched an allowlisted "
                   f"segment, so it skipped files by where this build ran; build with a "
                   f"temporary directory whose path has no /releases/ or /workspace/")
    if proc.returncode == 1:
        report = proc.stdout.split("found in active vault content:", 1)[-1]
        first = next(line.strip() for line in report.splitlines() if line.strip())
        raise Stop("no-absolute-paths", first,
                   "a shipped file carries a machine path; replace it with a root-relative "
                   "path, or mark a deliberate example with portability:exempt on its line")
    return (f"{scanned} files scanned, {exempt} allowlisted; the scanner does not read "
            f"00-tropo-nav/ or extensions outside {sorted(scanner.SCAN_EXTENSIONS)}")


def check_version_everywhere(unzipped: Path, version: str) -> str:
    """version.md, the changelog section and the sealed briefing notes (step 3's own
    readers, now on the bytes that ship), every site the build's version stamp writes, and
    the two manifests the assembly stamps.

    THE STAMP SITES ARE READ FROM THE BUILD'S OWN CONSTANT, not a second list. This check
    once said "version stamped everywhere it must be" while reading none of them, and a
    v1.98.0 rebuild shipped three stale strings past it (Metis G135 at AC8). A site whose
    file ships but whose pattern matches nothing is named in the detail rather than
    passed silently.
    """
    check_version_is_stamped(unzipped, version)
    builder = sys.modules.get("tropo_release_folder_builder") or _load(
        "_rf_stamp_sites", _TOOLS / "tropo-build-release.py")
    stamped, unmatched = [], []
    for rel, pattern, _template in builder.VERSION_STAMP_SITES:
        path = unzipped / rel
        if not path.is_file():
            continue
        found = [m.group(0) for m in re.finditer(pattern, path.read_text(encoding="utf-8"))]
        if not found:
            unmatched.append(rel)
        for claim in found:
            if not re.search(rf"(?<![\d.]){re.escape(version)}(?![\d.])", claim):
                raise Stop("version-stamped", rel,
                           f"it claims {claim!r} where the release is {version}; the "
                           f"assembly's version stamp did not reach this site")
        if found:
            stamped.append(rel)
    manifest = json.loads((unzipped / "tropo-image-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != version:
        raise Stop("version-stamped", "tropo-image-manifest.json",
                   f"it declares version {manifest.get('version')!r}, not {version!r}")
    heading = (unzipped / "MANIFEST.md").read_text(encoding="utf-8").splitlines()[0]
    if f"v{version} " not in heading + " ":
        raise Stop("version-stamped", "MANIFEST.md",
                   f"its heading {heading!r} does not name v{version}")
    return (f"{version} in .tropo/version.md, CHANGELOG.md, the briefing notes, "
            f"tropo-image-manifest.json, MANIFEST.md and the stamp sites "
            f"{sorted(set(stamped))}; sites whose pattern matched nothing: "
            f"{sorted(set(unmatched)) or 'none'}")


def check_python_floor(unzipped: Path) -> str:
    try:
        validator = _load("_rf_validate", _TOOLS / "tropo-validate.py")
        findings, checked, defects = validator.check_ship_python_interpreter_floor(unzipped)
    except Exception as exc:  # noqa: BLE001 — a check that cannot run must say so
        raise Stop("python-floor", "vault/tools/tropo-validate.py",
                   f"could-not-run: {type(exc).__name__}: {exc}")
    if defects:
        raise Stop("python-floor", str(findings[0])[:200],
                   "a shipped tool uses syntax the oldest supported interpreter rejects; "
                   "add `from __future__ import annotations` or declare its python_floor")
    return f"{checked} shipped tools checked against the interpreter floor, 0 defects"


def check_forward_targets(unzipped: Path) -> str:
    """Every `.tropo/scripts/` shim's `vault/tools/<uid>.py` target ships in the box.

    PORTED from `step_3c_assert_forward_targets`, a RELEASE_ONLY_STEP this program never
    ran (Argus A183, amendment row 18). Ported on measurement, not on principle: the defect
    was planted in a real v1.98.0 box, the old step refused it, and step 5 read green on
    every check but the byte digest — which only moved because planting bytes moves it, and
    in a real release the defect would be in the source and the digest would agree.

    IT IS PORTED WITH A RECURSIVE WALK, AND THAT IS A DELIBERATE WIDENING. The original
    used `os.listdir` on `.tropo/scripts/`, so it saw only top-level files. Measured on the
    shipped v1.98.0 box: 12 top-level `.py` files reference ZERO tool uids, while 4 files
    under `.tropo/scripts/lib/` reference 6 — every real forwarder lives exactly where the
    guard was not looking. So on every correctly-built box it printed
    `0 shim→target pair(s) checked — all present`: a guard reporting success over an empty
    set, in the release path, for as long as the shims have lived under `lib/`. Porting it
    verbatim would have ported the blindness.

    The widening is safe and was measured before it was written: the recursive walk over
    that same shipped box checks 6 pairs and finds 0 dead, so it gains a subject without
    refusing a box that is fine. A planted dead forwarder in `lib/` — which the original
    passes — is what the paired test pins. [talos-t84, 2026-09-18]
    """
    # The governed-uid shape authority, one definition — the same module the builder's own
    # UID_HEX_PATTERN comes from, so this check and the step it ports accept exactly the
    # same uid forms (8-hex and the 12-hex Stage B mints).
    governed_path = _load("_rf_governed_path", _LIB / "governed_path.py")
    uid_pattern = re.compile(r"vault/tools/(%s)\.py" % governed_path.UID_HEX_PATTERN)
    scripts, tools = unzipped / ".tropo" / "scripts", unzipped / "vault" / "tools"
    if not scripts.is_dir():
        return "no .tropo/scripts/ in the box — no forwarders to check"
    checked, dead = 0, []
    for path in sorted(scripts.rglob("*.py")):
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for uid in uid_pattern.findall(content):
            checked += 1
            if not (tools / f"{uid}.py").is_file():
                dead.append((path.relative_to(unzipped).as_posix(), uid))
    if dead:
        rel, uid = dead[0]
        raise Stop("forward-targets-ship", rel,
                   f"it names vault/tools/{uid}.py, which the box does not carry"
                   f"{'' if len(dead) == 1 else f' (and {len(dead) - 1} more)'}; ship every "
                   "target a shipped shim forwards to, or unship the shim — a named, "
                   "apparently-working shim with a dead target fails only for a stranger")
    # The count is in the detail on purpose: a zero here is the blindness this check was
    # ported to end, and it should be visible in the proof rather than read as "all clear".
    return f"{checked} shim→target pair(s) checked across .tropo/scripts/, 0 dead"


def check_shipped_tests_collect(unzipped: Path) -> str:
    """Every shipped test module can be COLLECTED in the box.

    PORTED from `step_10b_assert_shipped_tests_collect`, the other RELEASE_ONLY_STEP this
    program never ran (Argus A183, amendment row 18), and ported on the same measurement:
    the defect planted in a real v1.98.0 box — a shipped module importing something that
    does not ship — was refused by the old step and read GREEN through every step-5 check
    but the byte digest.

    THE CLASS IS THE SILENT ONE. An import-time dependency that ships missing does not
    announce itself; it turns a suite off in a customer studio where nobody is watching.
    Measured twice on v1.90.0, where the adapters suite could not be collected at all.

    THE COST, STATED RATHER THAN DISCOVERED LATER: measured on the shipped v1.98.0 box,
    383 modules, 59.8 seconds, all clean. This runs in `run_checks`, so it is paid by the
    build AND by `--verify`, which was about 80 seconds — so `--verify` roughly doubles.
    That is the honest price of the claim and it belongs in front of the director rather
    than inside a commit; if it should be build-only, moving it is one line.

    ONE DEFINITION, AND IT LIVES HERE NOW. talos-t84 (2026-09-18) had this delegate to the
    builder's own step for exactly that reason. The deletion spec f015578a82ba removes the
    builder's share that held it, so the definition moved to
    `shipped_test_collection_failures` below rather than being lost with it (argus-a189,
    2026-09-20). Until that share is deleted the builder still carries its copy; that
    interval is the only time there are two, and the spec that made it ends it.
    """
    # THE PROBE NEEDS PYTEST, AND SAYING SO IS NOT OPTIONAL. The underlying step shells
    # out to `python -m pytest --collect-only` per module and treats any exit code outside
    # (0, 5) as a collection failure. With pytest absent that is EVERY module: the check
    # refuses the box, names 383 files, and blames the box for a fact about the machine.
    #
    # Measured in CI on branch run 35350453975 (metis-g136, as non-author): the zero-change
    # rebuild reached the right content digest and then stopped here, because
    # requirements.txt declares PyYAML and cryptography and not pytest. That refusal was
    # mine — porting this check into run_checks gave the release program a dependency the
    # studio never declared, in an environment nobody had run it in.
    #
    # A check that cannot run has NOT passed, and it has also not found anything. Both
    # halves are said out loud: the verdict is `could-not-run`, it is recorded in the
    # proof's `checks` beside the passes, and it is not a stop — the same shape
    # `check_generated_carries_no_build_date` uses for `blind`. Silent-passing here would
    # be the blindness this release exists to close; refusing here would blame the box for
    # the machine. [talos-t84, 2026-09-18]
    probe = subprocess.run([sys.executable, "-m", "pytest", "--version"],
                           capture_output=True, text=True)
    if probe.returncode != 0:
        return ("could-not-run",
                "pytest is not importable on this machine, so the shipped modules were "
                "NOT probed and this check found nothing either way; install it "
                "(python3 -m pip install pytest) and re-run, or read this verdict in the "
                "proof as the check not having run")
    failures, count = shipped_test_collection_failures(unzipped)
    if failures:
        names = ", ".join(name for name, _ in failures)
        first_name, first_reason = failures[0]
        raise Stop("shipped-tests-collect", f"vault/tools/tests/{first_name}",
                   f"shipped test module(s) cannot collect in-box: {names} — {first_reason}. "
                   "An import-time dependency that ships missing must refuse the build, not "
                   "fall through silently in a customer studio (F1). Cure: ship the missing "
                   "file or unship the module")
    return f"{count} shipped test module(s) collect in-box"


def shipped_test_collection_failures(unzipped: Path) -> tuple:
    """([(module, reason)], modules probed) — every shipped test module, collected in-box.

    MOVED HERE BY COPY from `tropo-build-release.step_10b_assert_shipped_tests_collect`
    under dev-spec f015578a82ba AC3 (argus-a189, 2026-09-20). Until this commit the check
    above DELEGATED to that function by loading the builder by path — "one definition", and
    right at the time. But the deletion inventory counts that function, with
    `_box_probe_env`, inside the builder's Tier A share: deleting the share would have taken
    this program's own check with it, SILENTLY, in the one check where `could-not-run`
    already reads as a normal verdict (argus-a185's finding, recorded with that spec).
    The builder's copy goes with the share; after that there is again one definition, here.

    Three measured decisions travel with it, and each was paid for:
      * pytest's own collector, never a hand-rolled importlib probe — the homemade one
        reported 3 modules uncollectable that pytest collects (metis-g110, 2026-08-22);
      * cwd is the BOX ROOT, where a customer stands: shipped modules import
        `vault.tools.tests.X`, which resolves from there and nowhere else (same);
      * exit 0 and exit 5 both pass. 5 is "collected nothing", which is not a collection
        failure — 11 shipped modules exit 5 legitimately. 2, 3 and 4 are the signal;
      * THE PROBE MUST NOT SEE THE BUILDER'S IMPORT PATH. The builder's PYTHONPATH points
        at this studio's tree, so a probe that inherits it satisfies a box's missing
        dependency from OUTSIDE the box — the one thing this check exists to catch.
        Measured by argus-a166 (2026-09-01): the negative passed on a bare shell and failed
        under the suite harness, i.e. blind in exactly the run that gates a release. The
        builder cured it by scrubbing a copy of the process environment. This program may
        not read the process environment at all (the built_by guard: the OS account must
        never be reachable from a release record), so it uses the interpreter's own `-E`,
        which ignores every PYTHON* variable. Same cure, no environment read.
    """
    tests_dir = unzipped / "vault" / "tools" / "tests"
    if not tests_dir.is_dir():
        return [], 0
    failures, probed = [], 0
    for path in sorted(tests_dir.glob("test_*.py")):
        probed += 1
        proc = subprocess.run(
            [sys.executable, "-E", "-m", "pytest", "--collect-only", "-q",
             str(Path("vault") / "tools" / "tests" / path.name)],
            cwd=str(unzipped), capture_output=True, text=True, timeout=120)
        if proc.returncode not in (0, 5):
            # pytest -q prints its collection errors on STDOUT; stderr is usually empty. The
            # last non-empty line of either stream is the reason, never "no stderr".
            said = [line for line in ((proc.stderr or "") + "\n" + (proc.stdout or "")).splitlines()
                    if line.strip()]
            failures.append((path.name, said[-1].strip() if said
                             else f"exit {proc.returncode}, no output"))
    return failures, probed


#: The two inventories the assembly writes from the box it ships, each read only in its
#: generator's one form (tropo-build-release step_9_generate_manifest and
#: step_9d_emit_image_manifest). Each lists every member by path, so a member whose
#: COMMITTED path carries a date puts that date into a GENERATED file without any clock
#: writing it (f015a0339345).
INVENTORY_MANIFESTS = ("MANIFEST.md", "tropo-image-manifest.json")
_MANIFEST_ROW = re.compile(
    r"\| (?P<path>.+) \| (?P<size>\d{1,3}(?:,\d{3})*) \| `(?P<sha256>[0-9a-f]{64})` \|")


def _row_is_backed(path: str, size: int, sha256: str, shipped: dict, unzipped: Path,
                   commit_tree: Path) -> bool:
    """True only when the commit holds `path` itself with exactly the bytes the zip carries
    and the inventory row states.

    Every leg is required: the packing list has a row for the path; the unzipped member at
    the path has the row's size and sha256; the commit's export holds the same path with
    the same bytes; and the packing list's `git` for the path is those bytes' blob id, so
    the shipped inventory and the commit agree about what this file is.
    """
    row = shipped.get(path)   # first: a path the packing list does not name is never joined
    if row is None:
        return False
    member, committed = unzipped / path, commit_tree / path
    if not member.is_file() or not committed.is_file():
        return False
    data = member.read_bytes()
    if len(data) != size or hashlib.sha256(data).hexdigest() != sha256:
        return False
    source = committed.read_bytes()
    if source != data:
        return False
    recorded = str(row.get("git") or "")
    framed = b"blob %d\0" % len(source) + source
    return recorded == (hashlib.sha256 if len(recorded) == 64 else hashlib.sha1)(
        framed).hexdigest()


def _inventory_without_backed_rows(rel: str, data: bytes, day: str, shipped: dict,
                                   unzipped: Path, commit_tree: Path) -> tuple:
    """(bytes, excused paths): the inventory `rel` with each row removed whose path carries
    `day` and is backed (`_row_is_backed`); every other byte is kept, so a day anywhere
    else in it still stops.

    Only the generator's exact form is read. A MANIFEST.md line is a row only when the
    whole line is one, and a path is excused once, as the generator lists a member once.
    tropo-image-manifest.json is read only when its bytes are exactly what the generator
    writes for the payload they parse to, so nothing the parse drops (a repeated key) can
    carry a day past this; an entry, only when it has exactly the generator's two fields.
    Anything else comes back unchanged.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data, []
    excused = []
    if not rel.endswith(".json"):
        kept = []
        for line in text.split("\n"):
            row = _MANIFEST_ROW.fullmatch(line) if day in line else None
            if (row and day in row["path"] and row["path"] not in excused
                    and _row_is_backed(row["path"], int(row["size"].replace(",", "")),
                                       row["sha256"], shipped, unzipped, commit_tree)):
                excused.append(row["path"])
            else:
                kept.append(line)
        return "\n".join(kept).encode("utf-8"), excused
    try:
        payload = json.loads(text)
    except ValueError:
        return data, []
    if (not isinstance(payload, dict) or not isinstance(payload.get("files"), dict)
            or json.dumps(payload, indent=1, sort_keys=True) + "\n" != text):
        return data, []
    files = dict(payload["files"])
    for path, entry in payload["files"].items():
        if (day in path and isinstance(entry, dict) and sorted(entry) == ["bytes", "sha256"]
                and type(entry["bytes"]) is int and isinstance(entry["sha256"], str)
                and _row_is_backed(path, entry["bytes"], entry["sha256"], shipped, unzipped,
                                   commit_tree)):
            del files[path]
            excused.append(path)
    rest = json.dumps(dict(payload, files=files), indent=1, sort_keys=True) + "\n"
    return rest.encode("utf-8"), excused


def check_generated_carries_no_build_date(unzipped: Path, rows: list, commit_date: str,
                                          export: Path | None = None):
    """Argus A182's class check: no GENERATED member carries the day it was built.

    BLIND WHEN THE BUILD DAY IS THE COMMIT DAY, and it says so rather than passing: a
    build on the commit's own date cannot tell a day clock from a pinned date. Run under
    another TZ or on another day to see one (T81's eleven clocks were found that way).

    A COMMITTED PATH IS NOT A CLOCK, AND ONLY THAT IS EXCUSED (f015a0339345). The build
    of 858262494 at local 2 December, UTC 3 December, stopped here on MANIFEST.md, whose
    only 3 December was the row listing a committed 809-byte test fixture named
    `2026-12-03-meeting-set-...-fe0900000014.md`; tropo-image-manifest.json lists the same
    path and was next. Given `export`, the commit as this program exported it, a row of
    those two inventories is excused when its path carries the day and the commit holds
    that path with the bytes the zip carries and the row states, and the pass names each
    row it excused. Nothing else is: a header, an unbacked path, a changed row and every
    other GENERATED member are read as before, and without `export` nothing is excused.
    """
    build_days = {datetime.now().strftime("%Y-%m-%d"),
                  datetime.now(timezone.utc).strftime("%Y-%m-%d")} - {commit_date}
    if not build_days:
        return "blind", (f"the build day is the commit day {commit_date}, so a day clock "
                         f"is indistinguishable from the pinned date")
    commit_tree = None if export is None else Path(export)
    shipped = {row["to"]: row for row in rows}
    generated = [row["to"] for row in rows if row["verdict"] == "GENERATED"]
    excused = []
    for rel in generated:
        data = (unzipped / rel).read_bytes()
        for day in sorted(build_days):
            scanned = data
            if commit_tree is not None and rel in INVENTORY_MANIFESTS and day.encode() in data:
                scanned, paths = _inventory_without_backed_rows(rel, data, day, shipped,
                                                                unzipped, commit_tree)
                excused.extend(f"{rel}: {path}" for path in paths)
            if day.encode() in scanned:
                raise Stop("generated-carries-no-build-date", rel,
                           f"it carries the build day {day}; derive the date from the commit "
                           f"({commit_date}) the way the catalogs and test-report.md do")
    if not excused:
        return "pass", (f"{len(generated)} GENERATED members carry none of "
                        f"{sorted(build_days)}")
    return "pass", (f"{len(generated)} GENERATED members carry none of {sorted(build_days)} "
                    f"except inside {len(excused)} inventory row(s) whose path the commit "
                    f"holds with the bytes the zip carries: {excused}")


def check_candidate_gates(unzipped: Path, export: Path, commit: str, version: str,
                          governed_uids=None) -> list:
    preflight = _load("_rf_preflight", _TOOLS / "tropo-release-preflight.py")
    registry = preflight.build_registry()
    context = {"source_tree": str(export), "extracted_tree": str(unzipped),
               "tree_commit": commit, "version_string": version,
               # build-doc-currency's uid arm, read from the commit's rows rather than from
               # an index derived into the export (task f015063bf33c).
               "governed_uids": governed_uids}
    outcomes = registry.run_phase("candidate", context)
    checks = []
    for outcome in outcomes:
        checks.append({"id": f"gate:{outcome.gate_id}", "verdict": outcome.verdict,
                       "detail": outcome.detail})
        # SKIPPED fails here too, as it does in the build's own candidate step: a gate
        # that did not read the box has not judged it.
        if outcome.verdict != "pass":
            raise Stop(outcome.gate_id, outcome.detail[:300] or str(unzipped),
                       registry.get(outcome.gate_id).cure)
    print(f"  candidate gates: {len(outcomes)} of {len(outcomes)} pass")
    return checks


def check_harness_agrees(unzipped: Path, zip_path: Path, commit_date: str) -> str:
    """The shipped harness re-run on the unzipped copy must write the report that shipped.

    The harness writes test-report.md into the tree it checks, and so does a candidate
    gate that runs earlier, so the shipped bytes come from the zip. The check folder has
    the box's name, because the report records its folder's basename.
    """
    # READ FROM THE ZIP, never from the unzipped tree. Measured: the candidate gate
    # build-release-harness runs the same harness on the same tree first and rewrites
    # this file, so reading it back from the tree compared the harness with itself and
    # could not disagree (talos-t82, found by a byte diff against the shipped zip).
    with zipfile.ZipFile(zip_path) as archive:
        shipped = archive.read("test-report.md")
    run_shipped_harness(unzipped, commit_date)
    if (unzipped / "test-report.md").read_bytes() != shipped:
        raise Stop("harness-report-agrees", "test-report.md",
                   "the shipped harness judges the unzipped copy differently from the box it "
                   "was written in; diff the two reports before trusting either")
    return "the shipped harness re-run on the unzipped copy wrote the shipped report"


#: What the build's own tool runs write into a box and the purge removes (first-use 007,
#: f01586e8cc5b). Checked on the BOX right after assembly, which is the last step that
#: writes into it, and before the packing list and zip are derived from it. It is not a
#: step-5 check on purpose: --verify compares a proof's check ids exactly, so a new check
#: there would fail every folder built before it, and the unzipped copy step 5 reads
#: legitimately picks up the re-run harness's own traces.
BUILD_TELEMETRY_MEMBERS = (".tropo-studio/event-writer-instance.json",)
BUILD_TELEMETRY_PREFIXES = (".tropo-studio/tool-log/",)


def check_box_carries_no_build_telemetry(box: Path) -> int:
    """Refuse to seal a box that carries a writer seed or tool-call log building wrote.

    Fail-closed, and the irreversible harm is named: a published box that carries the
    builder's writer seed makes every recipient mint event ids under one shared writer
    instance, colliding across Studios and with the builder's own machine, and a box in
    the wild cannot be recalled. It would also ship the builder's tool-call log."""
    members = [p.relative_to(box).as_posix() for p in box.rglob("*") if p.is_file()]
    leaked = sorted(m for m in members
                    if m in BUILD_TELEMETRY_MEMBERS or m.startswith(BUILD_TELEMETRY_PREFIXES))
    if leaked:
        raise Stop("no-build-telemetry", leaked[0],
                   f"{len(leaked)} build-telemetry member(s) in the box "
                   f"({', '.join(leaked[:3])}); a tool run inside the box wrote them after "
                   f"the purge. Run step_10_2_purge_run_local_artifacts after the LAST tool "
                   f"run in the box, before the manifests are stamped.")
    print(f"  box carries no build telemetry: {len(members)} member(s) scanned")
    return len(members)


def run_checks(zip_path: Path, unzipped: Path, export: Path, rows: list,
               content_sha256: str, version: str, commit: str, commit_date: str,
               governed_uids=None) -> list:
    """Step 5: unzip into a second scratch directory and run every check there only."""
    if unzipped.exists():
        shutil.rmtree(unzipped)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(unzipped)
    checks = []

    def record(check_id, result):
        verdict, detail = result if isinstance(result, tuple) else ("pass", result)
        checks.append({"id": check_id, "verdict": verdict, "detail": detail})
        print(f"  check {check_id}: {verdict}")

    record("packing-list-matches-bytes",
           check_packing_list_matches_bytes(unzipped, rows, content_sha256))
    record("no-absolute-paths", check_no_absolute_paths(unzipped))
    record("version-stamped", check_version_everywhere(unzipped, version))
    record("python-floor", check_python_floor(unzipped))
    record("forward-targets-ship", check_forward_targets(unzipped))
    record("shipped-tests-collect", check_shipped_tests_collect(unzipped))
    record("generated-carries-no-build-date",
           check_generated_carries_no_build_date(unzipped, rows, commit_date, export=export))
    checks.extend(check_candidate_gates(unzipped, export, commit, version, governed_uids))
    record("harness-report-agrees", check_harness_agrees(unzipped, zip_path, commit_date))
    return checks


def verify(folder: Path, repo: str) -> int:
    """--verify: re-export release_commit from the proof, re-run step 5, match the proof.

    The suites line prints first, from the one classifier (hashing and re-derivation,
    seconds). It never changes this command's exit code, which stays the byte proof's."""
    proof = json.loads((folder / "release-proof.json").read_text(encoding="utf-8"))
    print(suite_capture.render_line(suite_capture.classify(folder, proof)))
    version, commit = proof["version"], proof["release_commit"]
    zip_path = folder / f"tropo-os-v{version}.zip"
    packing_list = folder / "packing-list.jsonl"
    if hashlib.sha256(zip_path.read_bytes()).hexdigest() != proof["zip_sha256"]:
        raise Stop("verify-zip-matches-proof", zip_path.name,
                   "the zip is not the one the proof was written for; rebuild the folder")
    if hashlib.sha256(packing_list.read_bytes()).hexdigest() != proof["packing_list_sha256"]:
        raise Stop("verify-packing-list-matches-proof", packing_list.name,
                   "the packing list is not the one the proof was written for; rebuild")
    rows = [json.loads(line) for line in packing_list.read_text(encoding="utf-8").splitlines()]
    commit_rows = _load("_rf_commit_rows_verify", _LIB / "commit_rows.py")
    work = Path(tempfile.mkdtemp(prefix=f"tropo-verify-{version}-")).resolve()
    try:
        # The same provider the build used, over the same commit: the uid arm's set comes
        # from the commit's rows, so --verify derives no index either (task f015063bf33c).
        with commit_rows.CommitRowSource(repo, commit, export_root=work / "export") as source:
            export = source.export
            governed_uids = source.governed_uids()
        commit_date = git(repo, "show", "-s", "--format=%cI", commit).strip()[:10]
        checks = run_checks(zip_path, work / "check" / f"tropo-os-v{version}", export, rows,
                            proof["content_sha256"], version, commit, commit_date,
                            governed_uids=governed_uids)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    # Verdicts are compared, not details: a detail may carry a count that is the same
    # fact worded by a later tool, and a blind day check may see on another day.
    ran = [(c["id"], c["verdict"]) for c in checks]
    recorded = [(c["id"], c["verdict"]) for c in proof["checks"]]
    same_ids = [c[0] for c in ran] == [c[0] for c in recorded]
    if not same_ids or any(a != b and "blind" not in (a, b)
                           for (_, a), (_, b) in zip(ran, recorded)):
        raise Stop("verify-checks-match-proof", "release-proof.json",
                   f"re-run checks {ran} differ from the proof's {recorded}")
    print(f"verified: {folder} — {len(checks)} checks re-run on the zip match the proof")
    print("stops: 0")
    return 0


def suite_evidence(folder: Path, proof: dict, repo: str, skip_reason=None) -> None:
    """Step 6b (f015188cef9c): suite evidence beside a written proof. It is reached only
    after the proof exists and outside the build's Stop handling, and nothing here can
    unlink the proof or change the build's exit code: a capture that raises is recorded
    as complete false with the reason, which reads INCOMPLETE. The capture archives the
    release commit's accepted-failures list itself (f0153453e447): it needs no flag."""
    try:
        if skip_reason is not None:
            suite_capture.write_marker(folder, proof, state=suite_capture.SKIPPED, reason=skip_reason)
        else:
            try:
                suite_capture.capture(folder, proof, repo=repo)
            except Exception as exc:
                suite_capture.write_marker(folder, proof, state=suite_capture.INCOMPLETE,
                                           reason=f"capture raised: {type(exc).__name__}: {exc}")
        print(suite_capture.render_line(suite_capture.classify(folder, proof)))
    except Exception as exc:   # evidence must never cost the build its result
        print(f"WARN: suite evidence could not be recorded: {type(exc).__name__}: {exc}",
              file=sys.stderr)


def recapture(parser, args, folder: Path, repo: str) -> int:
    """--suite-evidence <folder>: re-capture into a folder whose proof still matches its
    bytes, without a rebuild. The retry for an interrupted capture."""
    proof_path = folder / "release-proof.json"
    try:
        proof = json.loads(proof_path.read_text(encoding="utf-8"))
        zip_path = folder / f"tropo-os-v{proof['version']}.zip"
        valid = (hashlib.sha256(zip_path.read_bytes()).hexdigest() == proof["zip_sha256"]
                 and hashlib.sha256((folder / "packing-list.jsonl").read_bytes()).hexdigest()
                 == proof["packing_list_sha256"])
    except (OSError, ValueError, KeyError) as exc:
        parser.error(f"--suite-evidence {folder}: no valid release-proof.json ({type(exc).__name__})")
    if not valid:
        parser.error(f"--suite-evidence {folder}: the zip or packing list no longer matches the proof")
    suite_evidence(folder, proof, repo)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="One command from a locked commit to a self-proving release folder.")
    parser.add_argument("--plan", help="release-plan uid to read from the object store")
    parser.add_argument("--last-shipped", action="store_true",
                        help="use the last shipped plan (status: done, with release_commit) "
                             "read from release-plan front matter at --plan-ref")
    parser.add_argument("--plan-ref", default="HEAD",
                        help="ref to read the plan at (default HEAD)")
    parser.add_argument("--commit", help="build this commit directly (HEAD candidate path)")
    parser.add_argument("--version", help="version for --commit builds")
    parser.add_argument("--repo", default=None,
                        help="git directory to read; may be a bare clone")
    parser.add_argument("--releases", default=None, help="releases root")
    parser.add_argument("--built-by", default=None,
                        help="agent or principal label recorded in the proof (e.g. talos-t83); "
                             "never an OS account, because the proof is copied onto a release "
                             "entry that ships. Default: unrecorded")
    parser.add_argument("--verify", help="verify an existing release folder")
    parser.add_argument("--resolve-only", action="store_true",
                        help="resolve the plan, print it, and stop (steps 1 only)")
    parser.add_argument("--no-suite-evidence", action="store_true",
                        help="write suite-evidence.json as SKIPPED instead of capturing the "
                             "full suite; requires --reason, which the publication decision shows")
    parser.add_argument("--reason", help="why suite evidence is skipped (with --no-suite-evidence)")
    parser.add_argument("--suite-evidence", metavar="FOLDER",
                        help="re-capture suite evidence into an existing release folder whose "
                             "proof still matches its bytes, without a rebuild")
    parser.add_argument("--baseline-release", metavar="X.Y.Z",
                        help="no longer does anything (f0153453e447): suite evidence compares against "
                             "the accepted-failures list, which the capture archives. Accepted for one "
                             "release so an existing command keeps working; it warns once and is ignored")
    args = parser.parse_args(argv)
    if args.no_suite_evidence and not args.reason:
        parser.error("--no-suite-evidence requires --reason <text>")
    if args.baseline_release:
        print("--baseline-release no longer does anything: suite evidence compares against "
              "vault/tools/tests/accepted-failures.json", file=sys.stderr)

    repo = args.repo or str(_TOOLS.parent.parent / ".git")

    if args.verify:
        return verify(Path(args.verify), repo)
    if args.suite_evidence:
        return recapture(parser, args, Path(args.suite_evidence), repo)

    if args.plan or args.last_shipped:
        plan = (resolve_plan(repo, args.plan, args.plan_ref) if args.plan
                else resolve_last_shipped_plan(repo, args.plan_ref))
        print(f"plan: {plan['path']}")
        print(f"release_version: {plan['release_version']}")
        print(f"release_commit: {plan['release_commit']}")
        commit, version = plan["release_commit"], plan["release_version"]
    elif args.commit:
        if not args.version:
            raise Stop("version-given", "--commit", "--commit requires --version")
        commit, version = args.commit, args.version.lstrip("v")
    else:
        parser.error("one of --plan, --commit or --verify is required")

    if args.resolve_only:
        return 0

    tropo_roots = _load("_rf_roots", _LIB / "tropo_roots.py")
    releases = Path(args.releases) if args.releases else Path(tropo_roots.RELEASES_DIR)
    folder = release_folder(releases, version)   # before any work: never clobber a release

    # RESOLVED, and the resolve is load-bearing on macOS. `mkdtemp` returns
    # /var/folders/..., while /var is a symlink to /private/var, so anything that
    # resolves the path sees a different prefix for the same directory. The board
    # renderer computes its hrefs with os.path.relpath; given one side /var and the
    # other /private/var it cannot see them as related, walks up to the filesystem
    # root and re-descends, and emits an href with the machine's absolute path in it.
    # The build then refuses — correctly — for a leak that is really a symlink
    # mismatch in this program's own scratch path. Cured here rather than in the
    # renderer: the fixture is what was wrong.
    work = Path(tempfile.mkdtemp(prefix=f"tropo-release-{version}-")).resolve()
    prepared = False   # step 4 prepares the folder; a stop before it prepares it instead
    try:
        built = assemble(repo, commit, work, box_name=f"tropo-os-v{version}")
        check_box_carries_no_build_telemetry(built["box"])   # before anything is sealed
        check_version_is_stamped(built["export"], version)   # step 3

        # Step 4, written straight into the release folder.
        rows = packing_list_from_box(built["box"], built["export"], built["rows"],
                                     built["ledger"], built["blobs"])
        content_sha256 = digest_rows(built["box"], rows)
        prepare_folder(folder)
        prepared = True
        zip_path = folder / f"tropo-os-v{version}.zip"
        zip_sha256 = write_zip(built["box"], rows, zip_path, blob_modes(repo, commit))
        packing_list = folder / "packing-list.jsonl"
        packing_list.write_text(
            "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")
        print(f"content_sha256: {content_sha256}")
        print(f"zip_sha256: {zip_sha256} (recorded, not promised across zlib builds)")

        # Step 5: every check on a SECOND copy, unzipped from the bytes that ship.
        checks = run_checks(zip_path, work / "check" / f"tropo-os-v{version}", built["export"], rows,
                            content_sha256, version, commit, built["commit_date"],
                            governed_uids=built["governed_uids"])

        # Step 6.
        proof = {
            "version": version, "release_commit": commit, "zip_sha256": zip_sha256,
            "content_sha256": content_sha256,
            "packing_list_sha256": hashlib.sha256(packing_list.read_bytes()).hexdigest(),
            "checks": checks, "built_at": datetime.now(timezone.utc).isoformat(
                timespec="seconds"),
            "built_by": built_by_label(args.built_by), "tool_version": tool_version(),
        }
        (folder / "release-proof.json").write_text(
            json.dumps(proof, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except SystemExit as stop:
        # A stop in this program's shape (check, file, cure), its own or the builder's
        # BuildStop, is recorded, whichever step raised it: Step 10.0 refuses inside the
        # assembly, before step 4 makes the folder, and a stop printed but never written left
        # the zero-change leg saying "the run died before step 6" (argus-a203's round 2,
        # R2-3). Before step 4 the folder is prepared here as step 4 would prepare it
        # (release_folder() has already proved it absent or ours, and preparing removes only
        # this program's earlier outputs), so it holds this run's one outcome; after step 4,
        # this run's zip and packing list stay beside the stop, as they always have. Any
        # other exit passes through untouched.
        if not all(hasattr(stop, key) for key in ("check", "file", "cure")):
            raise
        if not prepared:
            prepare_folder(folder)
        (folder / "release-proof.json").unlink(missing_ok=True)
        (folder / "release-stop.json").write_text(json.dumps(
            {"check": stop.check, "file": stop.file, "cure": stop.cure},
            indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print("stops: 1")
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)

    # Step 6b: suite evidence, after the proof and outside the Stop handling above.
    suite_evidence(folder, proof, repo,
                   skip_reason=args.reason if args.no_suite_evidence else None)

    # Step 7.
    print(f"release folder: {folder}")
    for name in sorted(p.name for p in folder.iterdir()):
        print(f"  {name}")
    print("stops: 0")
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
