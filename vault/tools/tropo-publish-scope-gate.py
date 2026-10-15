#!/usr/bin/env python3
"""tropo-publish-scope-gate.py — hard scope gate for the tropo-app publish split.

STATUS: RATIFIED 2026-07-19. Mike Maziarz gave the explicit GO ("I ratify the
scope gate", 2026-07-19); signed by Argus A135, Chief Architect + owner of the
publish boundary (dev-spec f47da329; declaration ed10a8be; conformance test-spec
498e88fc, G1-G8 green). A clean result from this gate — run against the pinned
source commit and grounded in the app-ship declaration — now AUTHORIZES the
tropo-app publish split. Any violation still fails closed (DO NOT PUBLISH).

WHY THIS EXISTS
---------------
argo-os is the PRIVATE studio: crew souls, strategy, the argo-private vault, the
events plane. tropo-app/ is the PUBLIC L2 application, now living inside that
private repo so one studio and one events plane cover both layers.

That inversion makes the release path a hard security boundary. Publishing runs
`git subtree split --prefix=tropo-app` and pushes the result to the public
tropo-app repo. This gate stands between the split and that push, and it
FAILS CLOSED: any doubt is a refusal, never a warning.

GROUNDED IN A GOVERNED DECLARATION (F1 — dev-spec f47da329)
-----------------------------------------------------------
The gate no longer carries hardcoded, floating denylists (the A134 ruling: a
floating denylist is convenience, and convenience is not isolation — miss one
entry and it leaks). It derives ALL of its authorization rules from the governed
app-ship declaration `.tropo/app-ship.manifest.md` (UID ed10a8be), a top-down,
un-forgeable studio-tier declaration that lives ABOVE the shipped subtree (in
`.tropo/`, never inside `tropo-app/`). If that declaration is missing or corrupt
the gate FAILS CLOSED — no declaration means no authorization, never a fallback
allow.

The five fixes this rewire lands (f47da329 F1–F5):
  F1  ground in the declaration    — scope/holes/modes/extensions/markers all
                                      derive from ed10a8be; missing/corrupt →
                                      fail closed ("no app-ship declaration").
  F2  enforce deny_holes           — refuse any split path matching a governed
                                      deny-hole glob (playbook-runs/**, vault/**,
                                      **/.tropo-studio/**, **/agent-memory.md …).
  F3  pin the commit               — split + cross-check against an explicit
                                      --source-commit, NOT a floating HEAD; the
                                      split file set must equal tropo-app/ AT the
                                      pinned commit.
  F4  refuse gitlinks              — refuse ls-tree mode 160000 (submodule /
                                      gitlink) in addition to 120000 (symlink).
  F5  scan .jsonl / .ndjson        — the content-scan extension set is the
                                      declaration's private_content_extensions,
                                      which now includes .jsonl/.ndjson (the
                                      run-log / event-row leak the old scan
                                      missed).
  F6  secret-shaped basenames      — refuse a basename matching the
      (allowlist-exempt)             declaration's secret_filename_patterns
                                      (.env, .env.*, credentials, credentials.*)
                                      UNLESS its exact basename is in
                                      secret_allowlist. This is the ONE check
                                      that yields to the allowlist (deny_holes
                                      never do), so .env.local / credentials are
                                      refused while .env.example ships. Restores
                                      the env/credential coverage the original
                                      hardcoded SECRET_PATTERNS carried.

BOUNDARY SEPARATION (do NOT merge code paths — f47da329 §Scope boundary / G7)
-----------------------------------------------------------------------------
This is the app-subtree split authorization path. It deliberately shares NO code
with the vault-record FEDERATION boundary (44badb55 / vault/tools/lib/segment.py),
which authorizes governed markdown vault entries by extraction_scope + derived
vault-node segment. The two paths authorize different classes of thing and stay
separate (A134 ruling). This file MUST NOT import lib/segment.py's federation
two-gate filter.
"""
import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import yaml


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

# ---------------------------------------------------------------------------
# The declaration lives here — ABOVE the shipped subtree, in the private
# studio-governance layer, so it cannot be forged from inside tropo-app/.
# ---------------------------------------------------------------------------
MANIFEST_REL = Path(".tropo") / "app-ship.manifest.md"
MANIFEST_UID = "ed10a8be"

# Exit codes (all non-zero = DO NOT PUBLISH):
EXIT_CLEAN = 0        # no violation found (RATIFIED 2026-07-19 — authorizes publish)
EXIT_VIOLATION = 2    # one or more violations — fail closed
EXIT_NO_DECLARATION = 3  # missing/corrupt manifest, or a required pin absent (F1/F3)

# git tree modes, for human-readable refusal reasons (F4). The refused SET comes
# from the declaration (refused_git_modes); these labels are only presentation.
_MODE_LABEL = {
    "120000": "SYMLINK (may resolve outside the subtree)",
    "160000": "GITLINK/SUBMODULE (ancestry + leak surface)",
}

# REVIEW tier — ADVISORY ONLY, never fails the gate, so it is NOT an
# authorization rule (F1 governs what REFUSES; this only informs a reviewer).
# The app legitimately resolves vault content, so it names the vault node and
# the event types it reads; flagging those as leaks was a historical false
# positive (lib/studio-events.ts, lib/kb.ts). Reported for human eyes only.
# Advisory substrings. Both memory-surface eras are listed through the Phase-2
# rename (f0153a6df07f): this tier is a REVIEWER's net, and a net that stops
# matching the moment the file is renamed is worse than no net, because its
# silence reads as "no agent memory referenced" (talos-t65, 2026-09-08).
CONTENT_REVIEW = (
    "argo-private",
    "§Soul",
    "agent-memory.md",
    "memory.md",
)


class ScopeGateFailClosed(Exception):
    """A fail-closed refusal raised BEFORE any per-path scan can run — a missing
    or corrupt declaration, or a required pin that was not supplied. Distinct
    from per-path violations so the caller can emit the right exit code."""


# ===========================================================================
# F1 — the governed declaration
# ===========================================================================

@dataclass(frozen=True)
class Manifest:
    """The parsed, compiled app-ship declaration. Every field the gate enforces
    comes from here — there is no hardcoded authorization fallback."""
    prefix: str
    deny_holes: tuple[tuple[str, re.Pattern], ...]   # (glob, compiled) — F2
    refused_modes: frozenset[str]                    # F4
    secret_allowlist: frozenset[str]                 # declared shippable exceptions
    secret_filename_patterns: tuple[str, ...]        # F6 (allowlist-exempt)
    content_extensions: tuple[str, ...]              # F5
    content_markers_hard: tuple[str, ...]            # hard-refusal markers
    pinned_commit_required: bool                     # F3

    def deny_hole_hit(self, path: str) -> Optional[str]:
        """Return the matched deny-hole glob for `path`, or None. (F2) Deny-holes
        are UNCONDITIONAL — never yield to the allowlist."""
        for glob, pattern in self.deny_holes:
            if pattern.match(path):
                return glob
        return None

    def is_allowlisted(self, path: str) -> bool:
        """A file whose basename is a declared shippable exception
        (secret_allowlist, e.g. .env.example). Exempt from the content scan
        and, unlike deny-holes, from the F6 secret-filename check."""
        return path.rsplit("/", 1)[-1] in self.secret_allowlist

    def secret_filename_hit(self, path: str) -> Optional[str]:
        """F6: return the matched secret-filename glob for `path`'s BASENAME, or
        None. ALLOWLIST-EXEMPT — a basename whose exact string is in
        secret_allowlist is never a hit (this is the key difference from the
        unconditional deny-holes). Matched case-sensitively against the basename
        only, so `.env.local`/`credentials` are refused while `.env.example`
        ships and a legit `credentials-helper.ts` is untouched."""
        base = path.rsplit("/", 1)[-1]
        if base in self.secret_allowlist:
            return None
        for pat in self.secret_filename_patterns:
            if fnmatch.fnmatchcase(base, pat):
                return pat
        return None

    def scanned_extension(self, path: str) -> bool:
        """True when `path`'s extension is in the declaration's content-scan set
        (F5 — includes .jsonl/.ndjson)."""
        return any(path.endswith(ext) for ext in self.content_extensions)

    def mode_refused(self, mode: str) -> bool:
        return mode in self.refused_modes


def _split_frontmatter(text: str) -> Optional[str]:
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 4)
    if end < 0:
        return None
    return text[4:end]


def _glob_to_regex(glob: str) -> re.Pattern:
    """Translate a gitignore-style glob into an anchored regex.

      **/   → zero or more leading path segments  (matches in any directory)
      /**   → everything below                    (trailing)
      **    → any run of characters incl. '/'
      *     → any run within a single segment      (never crosses '/')
      ?     → one non-'/' character

    So `agents/**` is ANCHORED at the split root (it matches `agents/x`, NOT
    `app/api/agents/x` — the historical false-positive that flagged eight
    legitimate Next.js routes), while `**/.tropo-studio/**` matches at any depth.
    """
    out: list[str] = ["^"]
    i, n = 0, len(glob)
    while i < n:
        c = glob[i]
        if c == "*":
            if i + 1 < n and glob[i + 1] == "*":
                i += 2
                if i < n and glob[i] == "/":
                    out.append("(?:.*/)?")  # '**/' — zero or more segments
                    i += 1
                else:
                    out.append(".*")         # '**' — any run incl. '/'
            else:
                out.append("[^/]*")           # '*' — within one segment
                i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    out.append("$")
    return re.compile("".join(out))


def load_manifest(root: Path) -> Manifest:
    """Load + compile the app-ship declaration (F1). FAIL CLOSED on anything
    that is not a well-formed, default-deny app-ship manifest — a missing file,
    unparseable frontmatter, the wrong kind, a non-deny default, or a missing
    required field. NEVER returns a hardcoded fallback allow.
    """
    manifest_path = root / MANIFEST_REL
    if not manifest_path.is_file():
        raise ScopeGateFailClosed(
            f"no app-ship declaration: {MANIFEST_REL} is missing — the gate "
            f"refuses to authorize any split without its governing declaration "
            f"({MANIFEST_UID}). No declaration means no authorization."
        )
    try:
        text = manifest_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ScopeGateFailClosed(
            f"no app-ship declaration: cannot read {MANIFEST_REL}: {exc}"
        ) from exc

    fm_text = _split_frontmatter(text)
    if fm_text is None:
        raise ScopeGateFailClosed(
            f"no app-ship declaration: {MANIFEST_REL} has no parseable "
            f"frontmatter (corrupt manifest → fail closed)."
        )
    try:
        fm = yaml.safe_load(fm_text)
    except yaml.YAMLError as exc:
        raise ScopeGateFailClosed(
            f"no app-ship declaration: {MANIFEST_REL} frontmatter is not valid "
            f"YAML (corrupt manifest → fail closed): {exc}"
        ) from exc
    if not isinstance(fm, dict):
        raise ScopeGateFailClosed(
            f"no app-ship declaration: {MANIFEST_REL} frontmatter is not a "
            f"mapping (corrupt manifest → fail closed)."
        )

    if fm.get("kind") != "app-ship-manifest":
        raise ScopeGateFailClosed(
            f"no app-ship declaration: {MANIFEST_REL} kind is "
            f"{fm.get('kind')!r}, not 'app-ship-manifest' (fail closed)."
        )
    if str(fm.get("default", "")).lower() != "deny":
        raise ScopeGateFailClosed(
            f"no app-ship declaration: {MANIFEST_REL} is not default-deny "
            f"(default={fm.get('default')!r}) — a non-deny declaration cannot "
            f"authorize a split (fail closed)."
        )

    prefix = fm.get("app_ship_prefix")
    if not isinstance(prefix, str) or not prefix.strip():
        raise ScopeGateFailClosed(
            f"no app-ship declaration: {MANIFEST_REL} missing app_ship_prefix."
        )
    prefix = prefix.strip().rstrip("/")

    deny_globs = fm.get("deny_holes") or []
    if not isinstance(deny_globs, list):
        raise ScopeGateFailClosed(
            f"no app-ship declaration: deny_holes must be a list."
        )
    deny_holes = tuple((str(g), _glob_to_regex(str(g))) for g in deny_globs)

    refused_modes = fm.get("refused_git_modes") or []
    if not isinstance(refused_modes, list):
        raise ScopeGateFailClosed(
            f"no app-ship declaration: refused_git_modes must be a list."
        )
    # YAML may parse bare 120000 as int; normalize every mode to a string.
    refused = frozenset(str(m).strip() for m in refused_modes)

    allowlist = fm.get("secret_allowlist") or []
    secret_allowlist = frozenset(str(a) for a in allowlist) if isinstance(allowlist, list) else frozenset()

    # F6 — secret-shaped basename patterns (env/credential), allowlist-exempt.
    # Required + list-typed; an absent or malformed field is fail-closed,
    # consistent with F1 (no silent gap in secret-file coverage).
    if "secret_filename_patterns" not in fm:
        raise ScopeGateFailClosed(
            f"no app-ship declaration: {MANIFEST_REL} is missing "
            f"secret_filename_patterns (F6 — required; an absent field is "
            f"fail-closed, consistent with F1)."
        )
    sfp = fm.get("secret_filename_patterns")
    if not isinstance(sfp, list):
        raise ScopeGateFailClosed(
            f"no app-ship declaration: secret_filename_patterns must be a list "
            f"(F6, fail closed)."
        )
    secret_filename_patterns = tuple(str(x) for x in sfp)

    extensions = fm.get("private_content_extensions") or []
    if not isinstance(extensions, list) or not extensions:
        raise ScopeGateFailClosed(
            f"no app-ship declaration: private_content_extensions must be a "
            f"non-empty list (F5 content scan cannot run without it)."
        )
    content_extensions = tuple(str(e) for e in extensions)

    markers = fm.get("private_content_markers_hard") or []
    if not isinstance(markers, list):
        raise ScopeGateFailClosed(
            f"no app-ship declaration: private_content_markers_hard must be a list."
        )
    content_markers_hard = tuple(str(m) for m in markers)

    pinned_commit_required = bool(fm.get("pinned_commit_required", False))

    return Manifest(
        prefix=prefix,
        deny_holes=deny_holes,
        refused_modes=refused,
        secret_allowlist=secret_allowlist,
        secret_filename_patterns=secret_filename_patterns,
        content_extensions=content_extensions,
        content_markers_hard=content_markers_hard,
        pinned_commit_required=pinned_commit_required,
    )


# ===========================================================================
# git plumbing
# ===========================================================================

def run(args: list[str], cwd: Path) -> str:
    out = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(
            f"FAIL: command errored: {' '.join(args)}\n{out.stderr.strip()}"
        )
    return out.stdout


@dataclass
class TreeEntry:
    mode: str
    path: str


def enumerate_tree(root: Path, ref: str) -> list[TreeEntry]:
    """Every (mode, path) in a tree ref, recursively."""
    entries: list[TreeEntry] = []
    for line in run(["git", "ls-tree", "-r", ref], root).splitlines():
        if not line.strip():
            continue
        meta, _, path = line.partition("\t")
        mode = meta.split()[0]
        entries.append(TreeEntry(mode=mode, path=path))
    return entries


def prefix_pathset_at_commit(root: Path, commit: str, prefix: str) -> set[str]:
    """The prefix-relative file set of `prefix/` AT a specific commit (F3 — the
    PINNED commit, never a floating HEAD)."""
    listing = run(
        ["git", "ls-tree", "-r", "--name-only", commit, f"{prefix}/"], root
    )
    head = f"{prefix}/"
    return {p[len(head):] for p in listing.splitlines() if p.startswith(head)}


# ===========================================================================
# The scan — all rules derive from the Manifest (F1)
# ===========================================================================

@dataclass
class GateResult:
    exit_code: int
    violations: list[str] = field(default_factory=list)
    review: list[str] = field(default_factory=list)
    split_ref: Optional[str] = None
    file_count: int = 0
    source_commit: Optional[str] = None
    banner: bool = False
    #: What the docs freshness rule checked, in words (f015da656468): printed whether or not it
    #: found anything, so a run that had no snapshot to check says so.
    docs_checked: Optional[str] = None
    #: Quality warnings that do not change the verdict (f0154be3ef86: voice), one line per page.
    warnings: list[str] = field(default_factory=list)
    #: What the page scans did, in words: printed whether or not they found anything, so a run that
    #: skipped them (the split was already refused) says so.
    site_checked: Optional[str] = None


# ===========================================================================
# Docs freshness (dev-spec f015da656468 AC11 part 2)
# ===========================================================================

#: The docs snapshot's manifest, under the app prefix. It records, per page, the path and sha256 of
#: every source the page was built from (tropo-app/scripts/build-docs-content.ts).
DOCS_MANIFEST_REL = "app/(web)/docs-content/docs-manifest.json"


def _git_blob(root: Path, commit: str, path: str) -> Optional[bytes]:
    """A file's bytes at a commit, or None when the commit has no such file. Bytes, not text: a text
    read normalises line endings, and the sha256 would then describe other bytes."""
    out = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=str(root), capture_output=True)
    return out.stdout if out.returncode == 0 else None


def docs_navigation_at(root: Path, commit: str) -> tuple[Optional[str], list[tuple[str, str]], list[str]]:
    """The navigation document at the pin and the pages it lists, as (kind, id) keys: ("uid", uid)
    for the home and each article, ("generated", kind) for a generated page.

    The document is found by what it declares, not by a copy of its uid: the one vault/files record
    whose frontmatter has a docs_nav key (git grep at the commit). None when no record declares one;
    two are refused, because the gate could not say which list the site was built from.
    """
    r = subprocess.run(["git", "grep", "-l", "-E", "^docs_nav:", commit, "--", "vault/files"],
                       cwd=str(root), capture_output=True, text=True)
    if r.returncode not in (0, 1):
        return None, [], [f"DOCS NAVIGATION UNREADABLE at pinned commit {commit[:12]}: git grep failed ({r.stderr.strip()})"]
    candidates = sorted({line.split(":", 1)[1] for line in r.stdout.splitlines() if ":" in line})
    # A body line may start with docs_nav: (a spec quoting the shape); only a frontmatter key counts.
    paths = [p for p in candidates
             if re.search(r"^docs_nav:", _split_frontmatter((_git_blob(root, commit, p) or b"").decode("utf-8", errors="replace")) or "", re.M)]
    if not paths:
        return None, [], []
    if len(paths) > 1:
        return None, [], [f"DOCS NAVIGATION AMBIGUOUS at pinned commit {commit[:12]}: {len(paths)} records declare docs_nav ({', '.join(paths)})"]
    path = paths[0]
    text = (_git_blob(root, commit, path) or b"").decode("utf-8", errors="replace")
    fm_text = _split_frontmatter(text)
    try:
        fm = yaml.safe_load(fm_text) if fm_text is not None else None
        if not isinstance(fm, dict):
            raise TypeError("the frontmatter is not a mapping")
        keys: list[tuple[str, str]] = []
        if fm.get("docs_home"):
            keys.append(("uid", str(fm["docs_home"])))
        for section in fm.get("docs_nav") or []:
            for page in section.get("pages") or []:
                if "generated" in page:
                    keys.append(("generated", str(page["generated"])))
                elif "uid" in page:
                    keys.append(("uid", str(page["uid"])))
    except (yaml.YAMLError, TypeError, AttributeError) as exc:
        return path, [], [f"DOCS NAVIGATION UNREADABLE at pinned commit {commit[:12]}: {path} ({exc})"]
    return path, keys, []


def docs_coverage(pages: list, nav_path: Optional[str], nav_keys: list[tuple[str, str]], manifest_path: str,
                  commit: str) -> list[str]:
    """The manifest's pages must be exactly the navigation's pages at the pin, once each, and each
    must record the navigation document as a source (f015da656468 AC11; metis-g149 and reader 241,
    evt 1945: an emptied page list once passed as "0 pages checked" beside a populated snapshot).
    Every disagreement names the page."""
    out: list[str] = []
    if nav_path is None:
        return [f"DOCS WITHOUT NAVIGATION at pinned commit {commit[:12]}: {manifest_path} exists but no vault/files "
                f"record declares docs_nav"]
    seen: dict[tuple[str, str], int] = {}
    for page in pages:
        if not isinstance(page, dict):
            out.append(f"DOCS COVERAGE: {manifest_path} holds a page record that is not a mapping")
            continue
        key = ("uid", str(page["uid"])) if page.get("uid") else ("generated", str(page.get("generated")))
        seen[key] = seen.get(key, 0) + 1
        url = page.get("url", "?")
        if key not in nav_keys:
            out.append(f"DOCS COVERAGE: page {url} ({key[0]} {key[1]}) is in {manifest_path} but not in the navigation {nav_path}")
        sources = page.get("sources") if isinstance(page.get("sources"), list) else []
        if not any(isinstance(s, dict) and s.get("path") == nav_path for s in sources):
            out.append(f"DOCS COVERAGE: page {url} does not record the navigation {nav_path} as a source")
    for key, n in seen.items():
        if n > 1:
            out.append(f"DOCS COVERAGE: page {key[0]} {key[1]} is recorded {n} times in {manifest_path}")
    for key in nav_keys:
        if key not in seen:
            out.append(f"DOCS COVERAGE: page {key[0]} {key[1]} is in the navigation {nav_path} at pinned commit "
                       f"{commit[:12]} but not in {manifest_path}; run npm run publish:docs and commit")
    return out


def docs_freshness(root: Path, commit: str, prefix: str) -> tuple[list[str], str]:
    """Refuse a publish whose docs snapshot was built from other sources than the pinned commit's.

    The manifest's page list must be exactly the navigation document's at the pin (docs_coverage),
    and for every page each recorded source (the page file, the navigation document, CHANGELOG.md for
    the changelog) must exist at the commit with the recorded sha256; otherwise the page is refused by
    name. Git and Python only: a change to the build code alone is caught by the test:qa case that
    runs check:docs-content (AC11 part 1). Returns the violations and a line saying what was checked.
    No navigation listing a page and no snapshot means no docs, said in words.
    """
    manifest_path = f"{prefix}/{DOCS_MANIFEST_REL}"
    nav_path, nav_keys, nav_problems = docs_navigation_at(root, commit)
    raw = _git_blob(root, commit, manifest_path)
    if raw is None:
        if nav_problems:
            return nav_problems, "docs navigation unreadable"
        if nav_keys:
            return [f"DOCS NOT BUILT at pinned commit {commit[:12]}: the navigation {nav_path} lists "
                    f"{len(nav_keys)} page(s) but {manifest_path} does not exist; run npm run publish:docs and commit"], \
                "docs not built"
        return [], f"no docs at pinned commit {commit[:12]}: no navigation lists a page and no snapshot is built"
    try:
        pages = json.loads(raw.decode("utf-8"))["pages"]
        if not isinstance(pages, list):
            raise TypeError("pages is not a list")
    except (ValueError, KeyError, TypeError) as exc:
        return [f"DOCS MANIFEST UNREADABLE at pinned commit {commit[:12]}: {manifest_path} ({exc})"], "docs manifest unreadable"
    violations: list[str] = list(nav_problems)
    violations.extend(docs_coverage(pages, nav_path, nav_keys, manifest_path, commit))
    checked = 0
    for page in pages:
        url = page.get("url", "?") if isinstance(page, dict) else "?"
        sources = page.get("sources") if isinstance(page, dict) else None
        if not isinstance(sources, list) or not sources:
            violations.append(f"DOCS PAGE {url} records no sources in {manifest_path}")
            continue
        for src in sources:
            path = src.get("path") if isinstance(src, dict) else None
            want = src.get("sha256") if isinstance(src, dict) else None
            if not path or not want:
                violations.append(f"DOCS PAGE {url}: a source record lacks its path or sha256")
                continue
            checked += 1
            blob = _git_blob(root, commit, path)
            if blob is None:
                violations.append(
                    f"STALE DOCS PAGE {url}: its source {path} is missing at pinned commit "
                    f"{commit[:12]}; run npm run publish:docs and commit"
                )
            elif hashlib.sha256(blob).hexdigest() != want:
                violations.append(
                    f"STALE DOCS PAGE {url}: its source {path} changed since the snapshot was built "
                    f"(sha256 differs at pinned commit {commit[:12]}); run npm run publish:docs and commit"
                )
    return violations, (f"docs freshness: {len(pages)} page(s) against the navigation's {len(nav_keys)}, "
                        f"{checked} recorded source(s) checked at {commit[:12]}")


def scan_split(
    root: Path,
    manifest: Manifest,
    split_ref: str,
    source_commit: str,
) -> GateResult:
    """Run F2/F4/F5 over the split tree + F3 cross-check against the pinned
    commit. Pure w.r.t. the manifest — every refusal traces to a declared rule.
    """
    entries = enumerate_tree(root, split_ref)
    paths = [e.path for e in entries]
    violations: list[str] = []
    review: list[str] = []

    # F4 — refused git modes (symlinks 120000, gitlinks 160000, …).
    for e in entries:
        if manifest.mode_refused(e.mode):
            label = _MODE_LABEL.get(e.mode, f"mode {e.mode}")
            violations.append(f"REFUSED GIT MODE {e.mode} — {label} in split: {e.path}")

    # F2 — governed deny-holes (unconditional; never yield to the allowlist).
    for p in paths:
        glob = manifest.deny_hole_hit(p)
        if glob is not None:
            violations.append(f"DENY-HOLE '{glob}' matched in split: {p}")

    # F6 — secret-shaped basenames (env/credential), ALLOWLIST-EXEMPT: refused
    # unless the exact basename is a declared shippable exception. So
    # .env.local / .env.production / credentials are refused while
    # .env.example / .env.sample / .env.template ship.
    for p in paths:
        pat = manifest.secret_filename_hit(p)
        if pat is not None:
            violations.append(
                f"SECRET-SHAPED FILENAME '{pat}' in split (not in secret_allowlist): {p}"
            )

    # F3 — cross-check the split file set against the PINNED source commit
    # (never a floating HEAD). The split of `prefix/` at `source_commit` must
    # equal that commit's `prefix/` file set exactly.
    pinned_set = prefix_pathset_at_commit(root, source_commit, manifest.prefix)
    split_set = set(paths)
    injected = split_set - pinned_set
    for p in sorted(injected)[:20]:
        violations.append(
            f"INJECTED PATH (in split, not under {manifest.prefix}/ at pinned "
            f"commit {source_commit[:12]}): {p}"
        )
    dropped = pinned_set - split_set
    for p in sorted(dropped)[:20]:
        violations.append(
            f"SPLIT/PIN MISMATCH (under {manifest.prefix}/ at pinned commit "
            f"{source_commit[:12]} but absent from split): {p}"
        )

    # F5 — content scan over declared extensions (now incl. .jsonl/.ndjson).
    for p in paths:
        if not manifest.scanned_extension(p):
            continue
        if manifest.is_allowlisted(p):
            continue  # declared shippable exception (e.g. .env.example)
        try:
            blob = run(["git", "show", f"{split_ref}:{p}"], root)
        except SystemExit:
            continue
        for marker in manifest.content_markers_hard:
            if marker in blob:
                violations.append(f"PRIVATE CREW DATA '{marker}' in split file: {p}")
                break
        else:
            for marker in CONTENT_REVIEW:
                if marker in blob:
                    review.append(f"{p} (mentions '{marker}')")
                    break

    # Docs freshness (f015da656468 AC11 part 2) — the snapshot's recorded sources, at the pin.
    docs_violations, docs_checked = docs_freshness(root, source_commit, manifest.prefix)
    violations.extend(docs_violations)

    exit_code = EXIT_VIOLATION if violations else EXIT_CLEAN
    return GateResult(
        exit_code=exit_code,
        violations=violations,
        review=review,
        split_ref=split_ref,
        file_count=len(paths),
        source_commit=source_commit,
        banner=(exit_code == EXIT_CLEAN),
        docs_checked=docs_checked,
    )


# ===========================================================================
# Page scans (task f0154be3ef86): the public pages of a PRODUCTION build of the pinned commit
# ===========================================================================
#
# Two scans judge what a stranger reads on the site: PR1 privacy (no private content on a public
# page) and PR2 voice quality (no banned vocabulary). They live in the app's test cases and print
# structured findings with --json. The gate builds the pinned commit's tropo-app/ the way a
# stranger would (npm ci, next build), serves it (next start), runs both scans against that server
# and stops it. Privacy is fail-closed: a private reference on a public page is an irreversible
# disclosure once pushed, the harm this gate already refuses for the split's paths. Voice warns:
# banned vocabulary is a quality defect, not a disclosure (deb77758), so the publish decision
# proceeds with the warning in front of the person deciding.
#
# One home for what each scan judges: the privacy rules and the banned words live in the scans'
# case files, and the voice scan's declared exemptions come back in its own output (exempt_routes,
# exported from PR2-voice-quality.ts). This gate never retypes any of them.

#: The app's scans and how to serve it, as argv lists run inside the exported tropo-app/ tree.
#: {port} in `serve` is replaced with a free port. A test substitutes a small fixture app here; the
#: gate has no command-line way to change or skip them.
@dataclass
class SiteCommands:
    prepare: list = field(default_factory=lambda: [
        ("install", ("npm", "ci", "--include=dev", "--no-audit", "--no-fund")),
        ("build", ("npm", "run", "build")),
    ])
    serve: tuple = ("npx", "--no-install", "next", "start", "-p", "{port}")
    privacy: tuple = ("npx", "--no-install", "tsx", "scripts/check-privacy.ts", "--json")
    voice: tuple = ("npx", "--no-install", "tsx", "scripts/check-voice-quality.ts", "--json")
    prepare_timeout: int = 1800
    scan_timeout: int = 900
    health_timeout: int = 120
    #: Added to the environment of every step. The app depends on puppeteer, whose install downloads a
    #: Chrome; only the /api/pdf route uses it, at request time, and neither scan requests that route.
    #: A publish gate must not fail because a browser could not be downloaded (a half-downloaded
    #: ~/.cache/puppeteer folder did exactly that on 2026-09-30).
    env: dict = field(default_factory=lambda: {"PUPPETEER_SKIP_DOWNLOAD": "1"})
    #: (base url, exported app folder) -> (routes, problem). None means discover_public_routes; a test
    #: substitutes its own. The command line has no way to change it.
    discover: Optional[Callable] = None


@dataclass
class SitePayloads:
    """What the page scans returned. A payload is None when its scan could not be run or read; the
    matching *_problem then says why. `checked` says, in words, what was built and scanned. `routes` is
    every public route the gate discovered and fed to both scans (empty when discovery did not run)."""
    privacy: Optional[dict] = None
    voice: Optional[dict] = None
    privacy_problem: Optional[str] = None
    voice_problem: Optional[str] = None
    checked: str = ""
    routes: list = field(default_factory=list)


#: (root, pinned commit sha, app prefix) -> SitePayloads. The default builds and serves the site.
SiteScanner = Callable[[Path, str, str], SitePayloads]


def _tail(path: Path, limit: int = 600) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    return data[-limit:].decode("utf-8", errors="replace").strip()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_healthy(url: str, proc: "subprocess.Popen", timeout: int) -> Optional[str]:
    """None once the server answers 200 at `url`; otherwise why it never did."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        code = proc.poll()
        if code is not None:
            return f"the server exited (code {code}) before it answered {url}"
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                if resp.status == 200:
                    return None
        except OSError:
            pass
        time.sleep(0.5)
    return f"the server did not answer 200 at {url} within {timeout} s"


def _stop_server(proc: Optional["subprocess.Popen"]) -> None:
    """Stop the server this gate started (its own session, so its children go with it)."""
    if proc is None or proc.poll() is not None:
        return
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 10)):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=wait)
            return
        except subprocess.TimeoutExpired:
            continue


# ---------------------------------------------------------------------------
# Public routes: every one, not a sample (task f0154be3ef86, ruled by the publish-boundary owner)
# ---------------------------------------------------------------------------
# The privacy scan once covered eight hand-listed routes of a site with ~200, most rendered from vault
# content. A leak on any unlisted page would have passed a gate whose job is to refuse, and a disclosure
# cannot be taken back. So the gate discovers the routes itself, from the sources the site renders from
# (the knowledge-base manifest and files, every published article slug, the docs manifest) and from the
# served site (its sitemap and a crawl of its own links), and feeds the union to both scans. The scans
# report the routes they fetched, and judge_site refuses when a discovered route is missing from any
# privacy case: that is what makes a scan that fell back to its fixed list a refusal.

KB_MANIFEST_REL = "app/(web)/kb-content/manifest.json"
KB_CONTENT_REL = "app/(web)/kb-content"
ROUTES_FILE_ENV = "PUBLISH_ROUTES_FILE"
CRAWL_CAP = 2000
_NON_PAGE_EXT = re.compile(r"\.(svg|png|jpe?g|gif|webp|ico|txt|xml|json|zip|pdf|css|js|map|woff2?|ttf|md|mp4|webm)$", re.I)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Report a redirect as itself: a route is what the site serves, and the target is found by its own link."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get_page(opener, url: str) -> tuple[Optional[int], str, str]:
    """(status, content type, body text); status None when the server could not be reached."""
    try:
        with opener.open(url, timeout=30) as resp:
            return resp.status, resp.headers.get("content-type", ""), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, (exc.headers.get("content-type", "") if exc.headers else ""), ""
    except OSError:
        return None, "", ""


def _route_of(href: str) -> Optional[str]:
    """A same-site page route from a link, or None (external, an API or asset path, a file)."""
    path = href.split("#", 1)[0].split("?", 1)[0]
    if not path.startswith("/") or path.startswith("//"):
        return None
    path = path.rstrip("/") or "/"
    if path.startswith("/api") or path.startswith("/_next") or _NON_PAGE_EXT.search(path):
        return None
    return path


def routes_from_tree(app: Path) -> tuple[set, Optional[str]]:
    """The routes the exported tree's own sources render: every knowledge-base entry (/kb/<uid>), every
    published article (/agentic-builders/<slug>) and every docs page. (routes, problem): a source that
    exists and cannot be read is a problem; a source the tree does not have is not (a fixture app)."""
    routes: set = set()
    kb = app / KB_MANIFEST_REL
    if kb.is_file():
        try:
            data = json.loads(kb.read_text(encoding="utf-8"))
            entries = data.get("entries") if isinstance(data, dict) else data
            if not isinstance(entries, list):
                raise TypeError("no list of entries")
            for entry in entries:
                if entry.get("uid"):
                    routes.add(f"/kb/{entry['uid']}")
                if entry.get("subtype") == "article" and entry.get("slug"):
                    routes.add(f"/agentic-builders/{entry['slug']}")
        except (ValueError, TypeError, AttributeError) as exc:
            return set(), f"the knowledge-base manifest {KB_MANIFEST_REL} could not be read ({exc})"
    kb_dir = app / KB_CONTENT_REL
    if kb_dir.is_dir():
        for md in kb_dir.glob("*.md"):
            if re.fullmatch(r"[0-9a-f]{8}", md.stem):
                routes.add(f"/kb/{md.stem}")
    docs = app / DOCS_MANIFEST_REL
    if docs.is_file():
        try:
            for page in json.loads(docs.read_text(encoding="utf-8"))["pages"]:
                if page.get("url"):
                    routes.add(page["url"])
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return set(), f"the docs manifest {DOCS_MANIFEST_REL} could not be read ({exc})"
    return routes, None


def discover_public_routes(base: str, app: Path) -> tuple[list, Optional[str]]:
    """Every public route of the served pinned build, sorted; (routes, problem). A problem is a refusal:
    a source that cannot be read, a site whose root does not answer with a page (nothing to crawl from, so
    nothing discovered), or a crawl that hit its cap and so cannot say it saw everything."""
    routes, problem = routes_from_tree(app)
    if problem:
        return [], problem
    opener = urllib.request.build_opener(_NoRedirect)
    status, ctype, _ = _get_page(opener, base + "/")
    if status != 200 or "text/html" not in ctype:
        return [], f"the site's root did not answer with a page (status {status}): nothing to crawl, no route discovered"
    routes.add("/")
    status, _, sitemap = _get_page(opener, base + "/sitemap.xml")
    if status == 200:
        for loc in re.findall(r"<loc>([^<]+)</loc>", sitemap):
            route = _route_of(urllib.parse.urlparse(loc.strip()).path)
            if route:
                routes.add(route)
    queue = sorted(routes)
    crawled: set = set()
    while queue:
        route = queue.pop(0)
        if route in crawled:
            continue
        crawled.add(route)
        status, ctype, html = _get_page(opener, base + route)
        if status != 200 or "text/html" not in ctype:
            continue
        for href in re.findall(r'href="(/[^"]*)"', html):
            found = _route_of(href)
            if found and found not in routes:
                routes.add(found)
                queue.append(found)
        if len(routes) > CRAWL_CAP:
            return [], f"route discovery found more than {CRAWL_CAP} routes: it cannot say it saw them all"
    return sorted(routes), None


def parse_scan_output(stdout: str, scan: str) -> tuple[Optional[dict], Optional[str]]:
    """The scan's one JSON object from its stdout, or (None, why). The exit code is not read: the
    scans exit 1 both for a leak and for a crash, and only the JSON tells them apart."""
    text = stdout.strip()
    candidates = [text] + [ln for ln in reversed(text.splitlines()) if ln.lstrip().startswith("{")]
    for cand in candidates:
        try:
            payload = json.loads(cand)
        except ValueError:
            continue
        if not isinstance(payload, dict):
            continue
        if payload.get("scan") != scan:
            return None, f"the {scan} scan printed a result for {payload.get('scan')!r}"
        return payload, None
    return None, f"the {scan} scan printed no JSON result (it printed: {text[:200]!r})"


def scan_production_site(root: Path, commit: str, prefix: str,
                         commands: Optional[SiteCommands] = None) -> SitePayloads:
    """Build the pinned commit's `prefix/` as production, serve it, run both scans, stop it.

    The tree built is `git archive <commit>:<prefix>`, exported to a scratch folder and checked file
    for file against the pin, so it is exactly what the split ships: a public checkout of it is what a
    stranger runs. Never a dev server, never a floating HEAD, never the working tree. Every problem
    (export, install, build, server, scan output) comes back as a problem on the payload it blocks;
    nothing here raises past the gate.
    """
    cmds = commands or SiteCommands()
    scratch = Path(tempfile.mkdtemp(prefix="publish-site-"))
    proc: Optional[subprocess.Popen] = None

    def blocked(why: str) -> SitePayloads:
        return SitePayloads(privacy_problem=why, voice_problem=why)

    try:
        app = scratch / "app"
        app.mkdir()
        tar = scratch / "tree.tar"
        r = subprocess.run(["git", "archive", "--format=tar", "-o", str(tar), f"{commit}:{prefix}"],
                           cwd=str(root), capture_output=True, text=True)
        if r.returncode != 0:
            return blocked(f"could not export {prefix}/ at pinned commit {commit[:12]}: {r.stderr.strip()}")
        r = subprocess.run(["tar", "-xf", str(tar), "-C", str(app)], capture_output=True, text=True)
        if r.returncode != 0:
            return blocked(f"could not unpack the exported {prefix}/ tree: {r.stderr.strip()}")
        listing = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", f"{commit}:{prefix}"],
                                 cwd=str(root), capture_output=True)
        if listing.returncode != 0:
            return blocked(f"could not list {prefix}/ at pinned commit {commit[:12]}")
        want = {p for p in listing.stdout.decode("utf-8", errors="replace").split("\0") if p}
        have = {str(p.relative_to(app)) for p in app.rglob("*") if p.is_file() or p.is_symlink()}
        if have != want:
            return blocked(
                f"the exported tree is not {prefix}/ at pinned commit {commit[:12]}: "
                f"{len(want - have)} file(s) missing, {len(have - want)} extra"
            )
        tree = subprocess.run(["git", "rev-parse", f"{commit}:{prefix}"], cwd=str(root),
                              capture_output=True, text=True).stdout.strip()

        env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1", **cmds.env}
        env.pop("BASE_URL", None)
        env.pop("PORT", None)
        for label, argv in cmds.prepare:
            log = scratch / f"{label}.log"
            try:
                with open(log, "wb") as fh:
                    step = subprocess.run(list(argv), cwd=str(app), env=env, stdout=fh,
                                          stderr=subprocess.STDOUT, timeout=cmds.prepare_timeout)
            except (OSError, subprocess.TimeoutExpired) as exc:
                return blocked(f"the production {label} could not run: {exc}")
            if step.returncode != 0:
                return blocked(f"the production {label} failed (exit {step.returncode}): {_tail(log)}")

        port = _free_port()
        base = f"http://127.0.0.1:{port}"
        serve_log = scratch / "serve.log"
        try:
            with open(serve_log, "wb") as fh:
                proc = subprocess.Popen([a.replace("{port}", str(port)) for a in cmds.serve], cwd=str(app),
                                        env=env, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as exc:
            return blocked(f"the production server could not start: {exc}")
        unhealthy = _wait_healthy(f"{base}/api/health", proc, cmds.health_timeout)
        if unhealthy:
            return blocked(f"{unhealthy}: {_tail(serve_log)}")

        # Every public route of this build, discovered here and fed to both scans (see above).
        try:
            routes, route_problem = (cmds.discover or discover_public_routes)(base, app)
        except Exception as exc:  # a discovery that dies has discovered nothing
            routes, route_problem = [], f"route discovery failed: {exc}"
        if route_problem or not routes:
            return blocked(route_problem or "route discovery found no public route")
        routes_file = scratch / "public-routes.json"
        routes_file.write_text(json.dumps(routes), encoding="utf-8")

        scan_env = {**env, "BASE_URL": base, "PORT": str(port), ROUTES_FILE_ENV: str(routes_file)}
        results: dict = {}
        for name, argv in (("privacy", cmds.privacy), ("voice", cmds.voice)):
            try:
                out = subprocess.run(list(argv), cwd=str(app), env=scan_env, capture_output=True,
                                     text=True, timeout=cmds.scan_timeout)
            except (OSError, subprocess.TimeoutExpired) as exc:
                results[name] = (None, f"the {name} scan could not run: {exc}")
                continue
            results[name] = parse_scan_output(out.stdout, name)
        return SitePayloads(
            privacy=results["privacy"][0], privacy_problem=results["privacy"][1],
            voice=results["voice"][0], voice_problem=results["voice"][1],
            checked=f"page scans: production build of {prefix}/ at {commit[:12]} (tree {tree[:12]}), served on {base}; "
                    f"{len(routes)} public routes discovered and fed to both scans",
            routes=routes,
        )
    finally:
        _stop_server(proc)
        shutil.rmtree(scratch, ignore_errors=True)


#: Privacy findings that mean a page was NOT scanned, as against content that leaked. Both refuse.
_NOT_SCANNED_RULES = ("unreachable", "no-docs-snapshot")


def privacy_violations(payload: Optional[dict], problem: Optional[str]) -> list[str]:
    """Privacy fails closed: every leak is a refusal that names the page and the match, and so is a
    scan that did not run, reported no cases, or returned a case that did not pass by name."""
    if payload is None:
        return [f"PRIVACY SCAN DID NOT RUN: {problem or 'no result'}. A publish with no privacy scan is refused."]
    cases = payload.get("cases")
    if "error" in payload or not isinstance(cases, list) or not cases:
        return [f"PRIVACY SCAN DID NOT RUN: {payload.get('error') or 'it reported no cases'}. "
                f"A publish with no privacy scan is refused."]
    out: list[str] = []
    seen: set = set()
    for case in cases:
        if not isinstance(case, dict):
            out.append("PRIVACY SCAN RESULT MALFORMED: a case record is not a mapping")
            continue
        if case.get("passed") is True:
            continue
        named = False
        findings = case.get("findings") if isinstance(case.get("findings"), list) else []
        for f in findings:
            if not isinstance(f, dict):
                continue
            key = (f.get("route"), f.get("variant"), f.get("rule"))
            if key in seen:
                continue
            seen.add(key)
            named = True
            route, rule, snip = f.get("route", "?"), f.get("rule", "?"), f.get("snippet", "")
            if rule in _NOT_SCANNED_RULES:
                out.append(f"PAGE NOT SCANNED FOR PRIVACY {route}: {snip}")
            else:
                out.append(f"PRIVATE CONTENT ON PUBLIC PAGE {route} [{f.get('variant', '?')}]: {rule} …{snip}…")
        if not named:
            out.append(f"PRIVACY CASE {case.get('id', '?')} FAILED without naming a page: {case.get('detail', '')}")
    return out


def voice_warnings(payload: Optional[dict], problem: Optional[str]) -> tuple[list[str], list[str]]:
    """Voice warns, one line per failing page with its matches. Returns (warnings, exempt routes).

    The exempt routes are the scan's own declared list (exempt_routes in its output), read here and
    never retyped: a finding on one is not reported. A voice scan that did not run is itself a
    warning, not a refusal: no disclosure follows from an unchecked word.
    """
    if payload is None:
        return [f"VOICE SCAN DID NOT RUN: {problem or 'no result'}. Banned vocabulary is unchecked for this publish."], []
    cases = payload.get("cases")
    if "error" in payload or not isinstance(cases, list) or not cases:
        return [f"VOICE SCAN DID NOT RUN: {payload.get('error') or 'it reported no cases'}. "
                f"Banned vocabulary is unchecked for this publish."], []
    warnings: list[str] = []
    exempt = payload.get("exempt_routes")
    if not isinstance(exempt, list) or not all(isinstance(r, str) for r in exempt):
        warnings.append("VOICE SCAN RESULT LACKS ITS EXEMPTION LIST: no route is treated as exempt in this report")
        exempt = []
    by_route: dict = {}
    for case in cases:
        if not isinstance(case, dict) or case.get("passed") is True:
            continue
        named = False
        findings = case.get("findings") if isinstance(case.get("findings"), list) else []
        for f in findings:
            if not isinstance(f, dict):
                continue
            named = True
            route = f.get("route", "?")
            if route in exempt:
                continue
            what = ("could not be read" if f.get("rule") == "unreachable" else f'"{f.get("rule", "?")}"')
            by_route.setdefault(route, []).append(f"{what} …{f.get('snippet', '')}…")
        if not named:
            warnings.append(f"VOICE CASE {case.get('id', '?')} FAILED without naming a page: {case.get('detail', '')}")
    for route, matches in by_route.items():
        warnings.append(f"VOICE WARNING {route}: " + "; ".join(matches))
    return warnings, list(exempt)


def _case_gaps(payload: dict, routes: list) -> list[tuple[str, list[str]]]:
    """(case id, discovered routes the case did not report fetching), for every case with a gap. A case
    that reports no routes at all has fetched none as far as the gate can tell."""
    out = []
    for case in payload.get("cases") or []:
        if not isinstance(case, dict):
            continue
        reported = case.get("routes")
        have = set(reported) if isinstance(reported, list) else set()
        missing = [r for r in routes if r not in have]
        if missing:
            out.append((str(case.get("id", "?")), missing))
    return out


def _named(missing: list[str], limit: int = 8) -> str:
    more = f" … and {len(missing) - limit} more" if len(missing) > limit else ""
    return ", ".join(missing[:limit]) + more


def _scan_ran(payload: Optional[dict]) -> bool:
    return isinstance(payload, dict) and "error" not in payload and isinstance(payload.get("cases"), list) and bool(payload["cases"])


def privacy_coverage(payload: Optional[dict], routes: list) -> list[str]:
    """The privacy scan covers every discovered public route or the publish is refused. A scan that fell
    back to its own fixed list reports fewer routes than the gate fed it, and is refused here by name. A
    scan that did not run at all is refused by privacy_violations, not twice."""
    if not _scan_ran(payload):
        return []
    if not routes:
        return ["NO PUBLIC ROUTES WERE DISCOVERED: the privacy scan has no list to prove clean. "
                "A publish with an unknown surface is refused."]
    return [f"PRIVACY SCAN SKIPPED {len(missing)} OF {len(routes)} PUBLIC ROUTE(S) in case {case_id}: "
            f"{_named(missing)}. A page the scan did not read cannot be called clean."
            for case_id, missing in _case_gaps(payload, routes)]


def voice_coverage(payload: Optional[dict], routes: list) -> list[str]:
    """The same check for the voice scan, as a warning: an unchecked word is not a disclosure."""
    if not _scan_ran(payload) or not routes:
        return []
    return [f"VOICE SCAN DID NOT COVER {len(missing)} OF {len(routes)} PUBLIC ROUTE(S) in case {case_id}: {_named(missing)}"
            for case_id, missing in _case_gaps(payload, routes)]


def judge_site(payloads: SitePayloads) -> tuple[list[str], list[str], str]:
    """(violations, warnings, what was checked) from the page scans' results."""
    violations: list[str] = []
    violations.extend(privacy_violations(payloads.privacy, payloads.privacy_problem))
    violations.extend(privacy_coverage(payloads.privacy, payloads.routes))
    warnings, exempt = voice_warnings(payloads.voice, payloads.voice_problem)
    warnings.extend(voice_coverage(payloads.voice, payloads.routes))
    checked = payloads.checked or "page scans: did not run"
    if exempt:
        checked += f"; banned-term check skipped on {', '.join(exempt)} (the scan's declared exemption)"
    return violations, warnings, checked


def run_gate(root: Path, source_commit: Optional[str], site_scan: Optional[SiteScanner] = None) -> GateResult:
    """Full gate: load the declaration (F1), resolve the pinned commit (F3),
    split from it, scan the split, then scan the pages of a production build of the pin.
    Fail-closed refusals surface as GateResult with a non-zero exit_code — never an
    exception past this boundary. `site_scan` replaces the production build for a test;
    the command line has no way to pass one."""
    try:
        manifest = load_manifest(root)
    except ScopeGateFailClosed as exc:
        return GateResult(exit_code=EXIT_NO_DECLARATION, violations=[str(exc)])

    # F3 — a floating HEAD is never authorized when the declaration requires a pin.
    if manifest.pinned_commit_required and not source_commit:
        return GateResult(
            exit_code=EXIT_NO_DECLARATION,
            violations=[
                "pinned source commit required by the declaration "
                "(pinned_commit_required: true) but none supplied — pass "
                "--source-commit <sha>. A floating HEAD is not the pinned "
                "changeset commit (F3, fail closed)."
            ],
        )

    ref = source_commit or "HEAD"
    # Resolve to a concrete sha so the split + the cross-check pin to the SAME
    # commit even if the ref is symbolic.
    resolved = run(["git", "rev-parse", ref], root).strip()

    split_ref = run(
        ["git", "subtree", "split", f"--prefix={manifest.prefix}", resolved], root
    ).strip()
    if not split_ref:
        return GateResult(
            exit_code=EXIT_VIOLATION,
            violations=[f"subtree split of {manifest.prefix}/ at {resolved[:12]} produced no ref"],
        )

    result = scan_split(root, manifest, split_ref, resolved)
    if result.exit_code != EXIT_CLEAN:
        # No build for a split that is already refused: the verdict cannot improve, and a build is minutes.
        result.site_checked = "page scans not run: the split was already refused, so no site was built"
        return result

    scanner = site_scan or scan_production_site
    try:
        payloads = scanner(root, resolved, manifest.prefix)
    except (Exception, SystemExit) as exc:  # a scanner that dies is a scan that did not run
        payloads = SitePayloads(privacy_problem=f"the page scanner failed: {exc}",
                                voice_problem=f"the page scanner failed: {exc}")
    violations, warnings, checked = judge_site(payloads)
    result.warnings = warnings
    result.site_checked = checked
    if violations:
        result.violations.extend(violations)
        result.exit_code = EXIT_VIOLATION
        result.banner = False
    return result


# ===========================================================================
# CLI
# ===========================================================================

def _print_report(root: Path, result: GateResult) -> None:
    if result.split_ref:
        print(f"[scope-gate] split ref: {result.split_ref}")
        print(f"[scope-gate] split contains {result.file_count} files "
              f"(pinned commit {(result.source_commit or '')[:12]})")
    if result.docs_checked:
        print(f"[scope-gate] {result.docs_checked}")
    if result.site_checked:
        print(f"[scope-gate] {result.site_checked}")

    if result.warnings:
        print(f"\n[scope-gate] ⚠ WARNING — {len(result.warnings)} page-quality warning(s). They do not "
              f"block the publish; read them before you decide:")
        for w in result.warnings[:50]:
            print(f"  ! {w}")
        if len(result.warnings) > 50:
            print(f"  … and {len(result.warnings) - 50} more")

    if result.review:
        print(f"\n[scope-gate] REVIEW ({len(result.review)}) — legitimate identifier "
              f"mentions, not failures:")
        for r in result.review[:15]:
            print(f"  · {r}")
        if len(result.review) > 15:
            print(f"  … and {len(result.review) - 15} more")

    print()
    if result.exit_code == EXIT_NO_DECLARATION:
        print("[scope-gate] ✗ FAIL-CLOSED — no usable app-ship declaration.")
        for v in result.violations:
            print(f"  - {v}")
        return
    if result.violations:
        print(f"[scope-gate] ✗ REFUSED — {len(result.violations)} violation(s). DO NOT PUBLISH.")
        for v in result.violations[:50]:
            print(f"  - {v}")
        if len(result.violations) > 50:
            print(f"  … and {len(result.violations) - 50} more")
        return

    print(f"[scope-gate] ✓ no violation found in the split or on the pages (grounded in {MANIFEST_UID}).")
    if result.warnings:
        print(f"[scope-gate] note: the {len(result.warnings)} warning(s) above did not block this result; "
              f"the publish decision stays with the person making it.")
    _print_ratified_banner()


def _print_ratified_banner() -> None:
    """The RATIFIED banner — Mike gave the explicit GO 2026-07-19; signed by
    Argus A135 against declaration ed10a8be + dev-spec f47da329 (conformance
    498e88fc, G1-G8 green). A clean result AUTHORIZES the tropo-app publish
    split. Fail-closed on any violation is unchanged."""
    print("[scope-gate] ─────────────────────────────────────────────────────────")
    print("[scope-gate] RATIFIED 2026-07-19 (Mike GO; signed Argus A135). A clean")
    print("[scope-gate] result against the pinned commit + app-ship declaration")
    print("[scope-gate] AUTHORIZES the tropo-app publish split. Any violation still")
    print("[scope-gate] fails closed.")


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Hard, declaration-grounded scope gate for the tropo-app publish split."
    )
    parser.add_argument(
        "--source-commit",
        help="The PINNED source commit (sha or ref) to split + cross-check "
             "against (F3). Required when the declaration sets "
             "pinned_commit_required.",
    )
    parser.add_argument(
        "--root",
        help="Repo root to operate on (defaults to the argo-os studio root "
             "containing this tool). The declaration is read from "
             "<root>/.tropo/app-ship.manifest.md.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None, site_scan: Optional[SiteScanner] = None) -> int:
    args = parse_args(argv)
    root = Path(args.root).resolve() if args.root else tropo_roots.STUDIO_ROOT

    print(f"[scope-gate] grounding in declaration {MANIFEST_REL} ({MANIFEST_UID})…")
    result = run_gate(root, args.source_commit, site_scan)
    _print_report(root, result)
    return result.exit_code


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
