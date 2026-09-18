"""AC1-AC4 for `tropo-ship-list` — dev-spec f01509d2252a, activation f01593a569d5.

Written by talos-t81, 2026-09-16, under Argus A182's direction.

THE TEST NAMES ARE THE CONTRACT. Each locked criterion names the `-k` selector its
verify command runs, so the names below are not free: `determinism_and_speed`,
`reads_object_store_only`, `selection_surface_and_counts`, `placement_and_verdicts`.
Renaming one silently unhooks a criterion from its evidence.

EVERY FIXTURE REPO GOES THROUGH `git_env`. A fixture that runs bare `git init` with an
inherited environment re-initialised this studio's real repository as bare on 2026-09-02
and three agents lost their working tree at once. `init_repo` and `git_run` scrub every
redirecting GIT_* variable and pin the repository on the command line; nothing here
touches the shared `.git/config`.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_env import git_run, init_repo, scrubbed_env  # noqa: E402

TOOLS = Path(__file__).resolve().parent.parent
SHIP_LIST = TOOLS / "tropo-ship-list.py"
STUDIO = TOOLS.parent.parent

#: AC1's wall-clock budget, in seconds.
#:
#: The locked criterion says ten. Measured against the ruled mechanism — the index's own
#: fourteen collectors run over a `git archive` export — a HEAD run is 18.36s: 7.54s to
#: export and 10.76s in the collectors. Ten seconds is not reachable without replacing the
#: rule with a second, faster reader of the same fact, which is the defect this spec
#: exists to end. Argus A182 ruled the number moves and not the rule, set it at
#: twenty-five, and carries the lock amendment. One line to change if Mike rules otherwise.
AC1_SECONDS_BUDGET = 25.0

#: What a HEAD run measured when this was written, recorded so a future regression is
#: visible as a number rather than as a pass that quietly crept toward the ceiling.
AC1_MEASURED_AT_WRITING = 18.36


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def entry(uid: str, *, scope: str | None = None, type_: str = "note",
          title: str = "Fixture", extra: str = "", body: str = "body") -> str:
    lines = ["---", f"uid: {uid}", f"type: {type_}", f"title: {title}"]
    if scope is not None:
        lines.append(f"extraction_scope: {scope}")
    if extra:
        lines.append(extra.rstrip("\n"))
    lines += ["---", "", body, ""]
    return "\n".join(lines)


def commit_all(root: Path, message: str = "fixture") -> str:
    git_run("add", "-A", cwd=root)
    git_run("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "commit", "-m", message, cwd=root)
    return git_run("rev-parse", "HEAD", cwd=root).stdout.strip()


def make_studio(tmp_path: Path, name: str = "studio") -> Path:
    """A minimal governed tree: enough shape for the collectors, nothing more."""
    root = tmp_path / name
    for d in ("vault/files", "vault/capsules", ".tropo", "docs"):
        (root / d).mkdir(parents=True, exist_ok=True)
    write(root, "vault/files/aaaa0001.md", entry("aaaa0001", scope="ship", title="Ships"))
    write(root, "vault/files/aaaa0002.md", entry("aaaa0002", scope="argo-private", title="Private"))
    init_repo(root)
    commit_all(root)
    return root


def run_ship_list(repo: Path, out: Path, commit: str = "HEAD", extra_args=()):
    """Invoke the CLI exactly as the verify commands do, and return (rc, stdout, rows)."""
    proc = subprocess.run(
        [sys.executable, str(SHIP_LIST), commit, "--repo", str(repo), "--out", str(out),
         *extra_args],
        capture_output=True, text=True, env=scrubbed_env(), timeout=300,
    )
    rows = []
    if out.exists():
        rows = [json.loads(line) for line in out.read_text().splitlines() if line.strip()]
    return proc.returncode, proc.stdout + proc.stderr, rows


def counts_from(stdout: str) -> dict:
    """The printed census, parsed back. The counts ARE output, so the test reads them as
    a caller would rather than reaching into the module."""
    out = {}
    for line in stdout.splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            continue
        value = value.strip()
        head = value.split(" ")[0].rstrip(",")
        if head.isdigit():
            out[key.strip()] = int(head)
    return out


# ── AC1 ─────────────────────────────────────────────────────────────────────

@pytest.mark.skipif(not (STUDIO / ".git").exists(),
                    reason="AC1 measures a HEAD run of this studio; no repository here")
def test_determinism_and_speed(tmp_path):
    """AC1: two runs on one commit write byte-identical lists, inside the budget.

    Run against this studio's own object store, because the criterion is about HEAD and
    about real corpus size — a four-file fixture would pass a budget that means nothing.
    """
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    started = time.time()
    rc_a, out_a, rows_a = run_ship_list(STUDIO / ".git", a)
    elapsed = time.time() - started
    rc_b, out_b, rows_b = run_ship_list(STUDIO / ".git", b)

    assert rc_a == 0, out_a
    assert rc_b == 0, out_b
    assert a.read_bytes() == b.read_bytes(), "two runs of one commit differ"
    assert rows_a, "the list is empty; a determinism check over nothing proves nothing"
    print(f"\nAC1: {len(rows_a)} rows, {elapsed:.2f}s "
          f"(budget {AC1_SECONDS_BUDGET}s; {AC1_MEASURED_AT_WRITING}s when written)")
    assert elapsed < AC1_SECONDS_BUDGET, (
        f"ship list took {elapsed:.2f}s against a budget of {AC1_SECONDS_BUDGET}s")


# ── AC2 ─────────────────────────────────────────────────────────────────────

def test_reads_object_store_only(tmp_path):
    """AC2: an uncommitted edit changes nothing, and a bare clone produces the same bytes."""
    root = make_studio(tmp_path)
    committed, working = tmp_path / "committed.jsonl", tmp_path / "working.jsonl"

    rc, out, rows = run_ship_list(root / ".git", committed)
    assert rc == 0, out
    assert [r["uid"] for r in rows] == ["aaaa0001"], rows

    # The working tree now says the shipping file is private, and the private file ships.
    # Both are uncommitted, so both are invisible to a reader of the object store.
    write(root, "vault/files/aaaa0001.md", entry("aaaa0001", scope="argo-private", title="Ships"))
    write(root, "vault/files/aaaa0002.md", entry("aaaa0002", scope="ship", title="Private"))
    rc, out, _ = run_ship_list(root / ".git", working)
    assert rc == 0, out
    assert working.read_bytes() == committed.read_bytes(), (
        "an uncommitted edit changed the list; something read the working tree")

    # And from a bare clone, where there is no working tree to read even by accident.
    bare = tmp_path / "bare.git"
    subprocess.run(["git", "clone", "--bare", "--quiet", str(root), str(bare)],
                   check=True, env=scrubbed_env(), capture_output=True)
    assert not (bare / "vault").exists(), "the bare clone has a working tree; fixture is wrong"
    from_bare = tmp_path / "bare.jsonl"
    rc, out, _ = run_ship_list(bare, from_bare)
    assert rc == 0, out
    assert from_bare.read_bytes() == committed.read_bytes(), (
        "the bare-clone run differs from the checkout run")


# ── AC3 ─────────────────────────────────────────────────────────────────────

def test_selection_surface_and_counts(tmp_path):
    """AC3: selection is ship-declared AND on the indexed surface; every denial is counted.

    Three fixtures, one per denial class, each added on its own so the count delta is
    attributable: a file with no effective scope at all, a ship-declared file off the
    surface the collectors walk, and an archived ship-declared record.
    """
    root = make_studio(tmp_path)
    base_out = tmp_path / "base.jsonl"
    rc, stdout, base_rows = run_ship_list(root / ".git", base_out)
    assert rc == 0, stdout
    base = counts_from(stdout)
    assert base["ship"] == 1, stdout

    # (a) No effective scope anywhere: docs/ is on the surface and is not in the
    # Gardener's path-backfill table, so nothing derives a scope for it.
    write(root, "docs/aaaa0003.md", entry("aaaa0003", type_="kb-article", title="NoScope"))
    commit_all(root, "undeclared")
    rc, stdout, rows = run_ship_list(root / ".git", tmp_path / "undeclared.jsonl")
    assert rc == 0, stdout
    after = counts_from(stdout)
    assert after["denied-no-effective-scope"] == base["denied-no-effective-scope"] + 1, stdout
    assert after["ship"] == base["ship"], "an undeclared file changed the ship count"
    assert "aaaa0003" not in [r.get("uid") for r in rows]

    # (b) Ship-declared but off the surface: the collectors never walk vault/updates/.
    write(root, "vault/updates/tropo-update-v1.0.0/files/aaaa0005.md",
          entry("aaaa0005", scope="ship", title="OldBundle"))
    commit_all(root, "off-surface")
    rc, stdout, rows = run_ship_list(root / ".git", tmp_path / "offsurface.jsonl")
    assert rc == 0, stdout
    off = counts_from(stdout)
    assert off["denied-off-surface"] == after["denied-off-surface"] + 1, stdout
    assert off["ship"] == base["ship"], "an off-surface ship-declared file entered the list"
    assert "aaaa0005" not in [r.get("uid") for r in rows]

    # (c) Archived: excluded from selection, and counted as excluded rather than denied.
    write(root, "vault/files/aaaa0006.md",
          entry("aaaa0006", scope="ship", title="Archived", extra="state: archived"))
    commit_all(root, "archived")
    rc, stdout, rows = run_ship_list(root / ".git", tmp_path / "archived.jsonl")
    assert rc == 0, stdout
    arch = counts_from(stdout)
    assert arch["excluded-archived"] == off["excluded-archived"] + 1, stdout
    assert arch["ship"] == base["ship"], "an archived record entered the list"
    assert "aaaa0006" not in [r.get("uid") for r in rows]


# ── AC4 ─────────────────────────────────────────────────────────────────────

def test_placement_and_verdicts(tmp_path):
    """AC4: destination and verdict come from the files at the commit, with no index.

    Placement on this channel is the record's own path, verbatim — `canonical_source`
    describes the record's subject and never routes the file, which is the correction
    ruled on 2026-09-16 after thirteen live entries were found carrying one that points
    somewhere else entirely.
    """
    root = make_studio(tmp_path)

    # A record whose canonical_source names something else entirely. It must still land
    # at its own path: this is the hole-6 regression, pinned.
    write(root, "vault/files/aaaa0010.md",
          entry("aaaa0010", scope="ship", title="Describes",
                extra="canonical_source: app/(web)/build-with-tropo/copy.ts"))
    # The two minted-locally uids: ship-declared by a terminal ruling, never shipped.
    write(root, "vault/files/7c3a8e91.md", entry("7c3a8e91", scope="ship", type_="entity",
                                                 title="Your Tropo Vault"))
    write(root, "vault/files/2d5f9b04.md", entry("2d5f9b04", scope="ship", type_="project",
                                                 title="01-studio-inbox"))
    # A SHADOW rule, path-designated in the root manifest, plus a folder ruled SHIP-AS-IS
    # over a record that withholds itself — the asymmetry that stops a folder rule
    # overriding an explicit argo-private.
    write(root, "vault/files/b2e7d4a9.md",
          entry("b2e7d4a9", type_="ship-manifest-root", title="Root manifest", body=(
              "ROOT MANIFEST\n\n"
              "```yaml ship-manifest\n"
              "vault/files/aaaa0011.md: {verdict: SHADOW, ships_as: aaaa0012}\n"
              "vault/files/aaaa0013.md: DENY\n"
              "```\n")))
    write(root, "vault/files/aaaa0011.md", entry("aaaa0011", scope="ship", title="ShadowSource"))
    write(root, "vault/files/aaaa0013.md", entry("aaaa0013", scope="ship", title="ManifestDeny"))
    # A per-studio boot derivation, ship-declared as the real one is: step_3f deletes it
    # from every box, so the list must not name it (talos-t82, Argus A182 H4).
    write(root, ".tropo/boot-digest.md", entry("aaaa0014", scope="ship", title="Digest"))
    commit_all(root, "placement and verdicts")

    out = tmp_path / "verdicts.jsonl"
    rc, stdout, rows = run_ship_list(root / ".git", out)
    assert rc == 0, stdout
    by_uid = {r.get("uid"): r for r in rows}

    # The resolver was built from the commit: this fixture has no index files at all.
    assert not (root / "vault" / "00-index.jsonl").exists()
    assert not (root / "vault" / "00-archive-index.jsonl").exists()

    # Destination is the path, verbatim — not the canonical_source it declares.
    assert by_uid["aaaa0010"]["to"] == "vault/files/aaaa0010.md"
    assert by_uid["aaaa0010"]["from"] == by_uid["aaaa0010"]["to"]
    assert by_uid["aaaa0010"]["verdict"] == "SHIP-AS-IS"

    # The minted-locally pair stays out although its front matter says ship.
    assert "7c3a8e91" not in by_uid
    assert "2d5f9b04" not in by_uid
    assert counts_from(stdout)["excluded-minted-locally"] == 2, stdout

    # The boot derivation step_3f removes is excluded by step_3f's own constant.
    assert "aaaa0014" not in by_uid
    assert counts_from(stdout)["excluded-kernel-derivation"] == 1, stdout

    # A manifest DENY beats record scope.
    assert "aaaa0013" not in by_uid
    assert counts_from(stdout)["denied-by-verdict"] >= 1, stdout

    # SHADOW withholds the SOURCE. The twin is emitted by the assembly, which holds its
    # bytes; a selector that invented a twin row would be claiming a file it cannot
    # produce. Proven on the real box by AC8's member-name equality.
    assert "aaaa0011" not in by_uid
    assert counts_from(stdout)["shadow-source-withheld"] == 1, stdout

    # Every row carries its blob hash at the commit, which is what makes the list a
    # packing list rather than a path list.
    for row in rows:
        assert row.get("git"), f"row without a blob hash: {row}"
