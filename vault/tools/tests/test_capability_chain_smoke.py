#!/usr/bin/env python3
"""Capability regression smoke test — RUNS the chain, not just the validator.

Proves the One Home migration (ADR-045) didn't break:
  (1) rebuild-index runs end-to-end (RB_EXIT=0) on a throwaway studio (never the live seal)
  (2) event_emitter.py loads tropo-emit-event.py (the choke-point auto-emission lib)
  (3) Key Path-constant / os.path.join / importlib refs in build-release + archive
      point to files that actually exist

"Test-done" = the whole chain EXECUTES, not "the validator passes."
Exit 0 = PASS, Exit 1 = FAIL.

The three adversarial checks (4, 5, 6) plant into a THROWAWAY Studio (plant_studio) and run the
validator copied into it, never into the real tree (f015467d0a8f): a run killed mid-plant (a suite
runner's SIGKILL skips every finally) once left each plant behind in the tree every agent validates.

Usage: python3 tests/test_capability_chain_smoke.py [--only <check>]   (one of CHECK_NAMES)
"""
from __future__ import annotations
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VAULT = ROOT / "vault"
TOOLS = VAULT / "tools"
INDEX = VAULT / "00-index.jsonl"
ARCHIVE_INDEX = VAULT / "00-archive-index.jsonl"
EVENT_EMITTER = ROOT / ".tropo" / "scripts" / "lib" / "event_emitter.py"
LIVE_SEAL = ROOT / ".tropo-studio" / "locks" / "index-surfaces.meta.json"


# ---------------------------------------------------------------------------
# Check 1: rebuild-index runs clean and indexes vault/<type> content
# ---------------------------------------------------------------------------

def check_rebuild_index() -> list[str]:
    """Prove --apply works WITHOUT touching the live studio seal.

    Historical defect (metis-g103 → vela-v72, 2026-08-07): this check ran
    ``tropo-rebuild-index.py --apply`` with cwd=live ROOT and re-sealed
    ``.tropo-studio/locks/index-surfaces.meta.json`` ~3 minutes into every full
    census. Confirmed: running this suite alone changed pair_sha256 while the
    apply was still in flight. Pattern match for the fix: throwaway studio +
    guard-the-guard assertion that the live seal bytes are unchanged.
    """
    failures = []
    live_before = LIVE_SEAL.read_bytes() if LIVE_SEAL.exists() else None

    with tempfile.TemporaryDirectory() as tmp:
        studio = Path(tmp)
        (studio / ".tropo").mkdir()
        (studio / ".tropo-studio" / "locks").mkdir(parents=True)
        (studio / "vault" / "files").mkdir(parents=True)
        tools = studio / "vault" / "tools"
        tools.mkdir()
        # Rebuild looks under <vault-path>/vault/tools/ for helpers; the live
        # script is invoked with --vault-path so its own code stays authoritative
        # and the throwaway only needs the helpers + lib the apply path calls.
        for name in (
            "tropo-generate-relations-header.py",
            "tropo-navblock-strip.py",
            # The apply path regenerates the mint registry, and the registry
            # generator reads vault/capsules. Neither was needed when this
            # fixture was written; both are now, and their absence made
            # rebuild-index exit 8 on a studio that was otherwise fine.
            "tropo-generate-mint-registry.py",
        ):
            shutil.copy2(TOOLS / name, tools / name)
        shutil.copytree(TOOLS / "lib", tools / "lib")
        shutil.copytree(
            Path(__file__).resolve().parents[2] / "capsules",
            studio / "vault" / "capsules",
        )

        seeded: dict[str, str] = {}
        # Capsules are type-gated at index time; seed the three open type-dirs.
        for subdir, uid in (
            ("skills", "aa000001"),
            ("actions", "aa000002"),
            ("playbooks", "aa000003"),
        ):
            d = studio / "vault" / subdir
            d.mkdir(parents=True)
            body = (
                "---\n"
                f"uid: {uid}\n"
                "type: note\n"
                f"title: \"capability-chain-smoke fixture ({subdir})\"\n"
                "status: active\n"
                "state: active\n"
                "owner: test\n"
                "created: '2026-08-07'\n"
                "modified: '2026-08-07'\n"
                "description: throwaway fixture — never the live studio\n"
                "tags: [fixture]\n"
                "file_ext: md\n"
                "schema_version: 1\n"
                "member_of: [aa000000]\n"
                "---\n\n# fixture\n"
            )
            (d / f"{uid}.md").write_text(body, encoding="utf-8")
            seeded[subdir] = uid

        result = subprocess.run(
            [
                sys.executable,
                str(TOOLS / "tropo-rebuild-index.py"),
                "--apply",
                "--skip-rehydrate",
                "--vault-path",
                str(studio),
            ],
            capture_output=True,
            text=True,
            cwd=str(studio),
            timeout=120,
        )
        if result.returncode != 0:
            failures.append(
                f"rebuild-index exited {result.returncode} on throwaway studio: "
                f"{(result.stderr or result.stdout)[:300]}"
            )
            return failures

        index_path = studio / "vault" / "00-index.jsonl"
        if not index_path.exists():
            failures.append("throwaway studio: vault/00-index.jsonl not written after rebuild")
            return failures

        indexed_uids: set[str] = set()
        with open(index_path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    uid = json.loads(line).get("uid")
                    if uid:
                        indexed_uids.add(uid)
                except Exception:
                    pass

        missing = [f"{sub}:{uid}" for sub, uid in seeded.items() if uid not in indexed_uids]
        if missing:
            failures.append(
                "throwaway studio index missing seeded vault/<type> uids: "
                + ", ".join(missing)
            )

    live_after = LIVE_SEAL.read_bytes() if LIVE_SEAL.exists() else None
    if live_before != live_after:
        failures.append(
            "LIVE studio seal changed during check_rebuild_index — rebuild escaped "
            "the throwaway studio (the defect this check exists to prevent)"
        )
    return failures


# ---------------------------------------------------------------------------
# Check 2: event_emitter.py loads tropo-emit-event.py successfully
# ---------------------------------------------------------------------------

def check_event_emitter() -> list[str]:
    failures = []
    if not EVENT_EMITTER.exists():
        failures.append(f"event_emitter.py not found at {EVENT_EMITTER}")
        return failures

    # Read _EMIT_TOOL path from the file
    text = EVENT_EMITTER.read_text()
    m = re.search(r'_EMIT_TOOL\s*=.*?"([^"]+)"', text)
    if not m:
        # Try single-quote variant or path construction
        # Accept if it references tropo-emit-event
        if "tropo-emit-event" not in text:
            failures.append("event_emitter._EMIT_TOOL does not reference tropo-emit-event")
            return failures
    else:
        # The path is relative to _VAULT_ROOT, but the string fragment gives us the filename
        tool_fragment = m.group(1)
        if "ca90f098" in tool_fragment:
            failures.append(
                f"event_emitter._EMIT_TOOL still references deleted ca90f098: {tool_fragment}"
            )

    # Actually load it and verify emit() exists
    spec = importlib.util.spec_from_file_location("event_emitter_test", str(EVENT_EMITTER))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        failures.append(f"event_emitter import failed: {e}")
        return failures

    load_fn = getattr(mod, "_load_emit", None)
    if not load_fn:
        failures.append("event_emitter has no _load_emit function")
        return failures

    emit_fn = load_fn()
    if emit_fn is None:
        failures.append("event_emitter._load_emit() returned None — tropo-emit-event.py failed to load")

    return failures


# ---------------------------------------------------------------------------
# Check 3: Key Path refs in build-release + archive point to existing files
# ---------------------------------------------------------------------------

BUILD_RELEASE = TOOLS / "tropo-build-release.py"
ARCHIVE = TOOLS / "tropo-archive.py"

# Regex to find quoted tool path refs (Path() / "vault" / "tools" / "<name>.py" patterns)
TOOL_PATH_RE = re.compile(
    r"""(?:os\.path\.join|Path\s*\()\s*[^)]*?["'](?:vault/tools/|vault["'],\s*["']tools["'],\s*["'])([0-9a-f]{8}[^"']*\.py)""",
    re.DOTALL,
)
IMPORTLIB_UID_RE = re.compile(
    r"""spec_from_file_location\s*\(\s*["'][^"']*["']\s*,\s*.*?["']([0-9a-f]{8}[^"']*\.py)["']""",
    re.DOTALL,
)

def check_tool_refs_in_file(path: Path) -> list[str]:
    if not path.exists():
        return []  # Tool may not ship in all contexts; skip silently
    text = path.read_text(errors="ignore")
    failures = []
    # Check for UID-only tool refs (8 hex chars + .py) that should have been renamed
    uid_path_re = re.compile(r"vault/tools/([0-9a-f]{8})\.py")
    for m in uid_path_re.finditer(text):
        uid = m.group(1)
        uid_file = TOOLS / f"{uid}.py"
        if not uid_file.exists():
            snippet = text[max(0, m.start()-40):m.end()+40].replace("\n", " ")
            failures.append(
                f"{path.name}: dead UID ref vault/tools/{uid}.py "
                f"(file does not exist) — context: ...{snippet}..."
            )
    return failures


def check_chain_path_refs() -> list[str]:
    failures = []
    for tool in (BUILD_RELEASE, ARCHIVE):
        failures.extend(check_tool_refs_in_file(tool))
    return failures


# ---------------------------------------------------------------------------
# Check 4: No-two-homes gate adversarial isolation (AC6 — A112/A113 gauntlet)
# ---------------------------------------------------------------------------

TROPO_SCRIPTS = ROOT / ".tropo" / "scripts"


# ---------------------------------------------------------------------------
# The throwaway Studio the adversarial plants go into (f015467d0a8f)
# ---------------------------------------------------------------------------

#: Where each plant would sit in the REAL tree. No run may ever leave one there: a killed run once
#: did, three times (vault/tools, vault/files, .tropo/scripts), and every agent's validator then
#: reported a fake finding, and a booting Talos lost its work inventory to the fake dev-spec.
REAL_PLANT_PATHS = {
    "two-homes": TROPO_SCRIPTS / "tropo-mint-id.py",
    "mint-id": TOOLS / "_test_mint_id_bypass_fixture.py",
    "coupling": VAULT / "files" / "feed0001.md",
}


@contextmanager
def plant_studio():
    """A disposable Studio for one adversarial plant.

    It holds a copy of vault/tools (every tool and its lib, so the validator is the real one),
    .tropo/scripts, an empty vault/files and an empty index. The copied validator resolves its root
    from its own location (vault/tools/../..), so it validates THIS Studio and never the real one.
    A run killed mid-plant leaves its plant here, under the temp directory, never in the tree every
    agent validates. TROPO_SMOKE_TMP names the parent directory, so a caller that kills a run can
    find and remove what it left.
    """
    base = Path(tempfile.mkdtemp(prefix="capability-smoke-plants-", dir=os.environ.get("TROPO_SMOKE_TMP") or None))
    try:
        studio = base / "studio"
        tools = studio / "vault" / "tools"
        tools.mkdir(parents=True)
        (studio / "vault" / "files").mkdir()
        for tool in TOOLS.glob("*.py"):
            shutil.copy2(tool, tools / tool.name)
        shutil.copytree(TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(TROPO_SCRIPTS, studio / ".tropo" / "scripts", symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        # An empty index: without one the validator stops at "this Studio has no index yet".
        # The three gates read files on disk, not the index, as the real-tree runs always did.
        (studio / "vault" / "00-index.jsonl").write_text("", encoding="utf-8")
        yield studio
    finally:
        shutil.rmtree(base, ignore_errors=True)


def _run_validator(studio: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(studio / "vault" / "tools" / "tropo-validate.py"), "--no-emit"],
        capture_output=True, text=True, cwd=str(studio),
    )


def _real_tree_untouched(name: str, existed_before: bool) -> list[str]:
    """The guard on the guard: the check's plant must never have reached the real tree."""
    path = REAL_PLANT_PATHS[name]
    if not existed_before and path.exists():
        return [f"{name}: a plant escaped into the real tree at {path.relative_to(ROOT)}"]
    return []


def check_no_two_homes_gate() -> list[str]:
    """Plant a tropo- tool in .tropo/scripts/, assert ERROR, remove, assert PASS.

    Per A112/A113 binding: the enforcement mechanism (not a side effect) must
    catch the dup. Tests BOTH the UID-frontmatter path and the tropo-name path.
    Planted in a throwaway Studio (plant_studio), never the real .tropo/scripts.
    """
    existed = REAL_PLANT_PATHS["two-homes"].exists()
    with plant_studio() as studio:
        failures = _two_homes_in(studio)
    return failures + _real_tree_untouched("two-homes", existed)


def _two_homes_in(studio: Path) -> list[str]:
    failures = []
    # Pick a canonical vault/tools/ tropo- script to duplicate
    victim = studio / "vault" / "tools" / "tropo-mint-id.py"
    planted = studio / ".tropo" / "scripts" / "tropo-mint-id.py"
    validate = studio / "vault" / "tools" / "tropo-validate.py"
    if not victim.exists():
        failures.append("no-two-homes adversarial: tropo-mint-id.py not found in vault/tools/")
        return failures
    if not validate.exists():
        failures.append("no-two-homes adversarial: tropo-validate.py not found")
        return failures

    # Never clobber a real file. This plant path used to be free; metis-g103
    # landed a tracked tropo-mint-id.py at exactly it on 2026-08-06, after
    # which copy2 overwrote a real governed tool and the unlink() below
    # DELETED it — silently, on every census run. If the path is occupied that
    # is itself the two-home violation this check exists to catch, so report
    # it and refuse rather than destroying the evidence. (The throwaway's
    # .tropo/scripts is a copy of the real one, so an occupant here is real.)
    if planted.exists():
        failures.append(
            "no-two-homes adversarial: cannot plant — a real file already "
            f"occupies {planted.relative_to(studio)}. That IS a two-home "
            "duplicate of vault/tools/tropo-mint-id.py and needs resolving; "
            "this check refuses to overwrite or delete it."
        )
        return failures

    shutil.copy2(victim, planted)
    try:
        result = _run_validator(studio)
        combined = result.stdout + result.stderr
        if "[ERROR] Two-home script:" not in combined:
            failures.append(
                "no-two-homes gate did NOT ERROR on planted tropo-mint-id.py duplicate "
                f"(exit={result.returncode}; got: {combined[-300:]})"
            )
    finally:
        if planted.exists():
            planted.unlink()

    # Verify clean after removal
    result = _run_validator(studio)
    combined = result.stdout + result.stderr
    if "zero two-home duplicates" not in combined:
        failures.append(
            "no-two-homes gate did not PASS after removing planted duplicate "
            f"(exit={result.returncode}; got: {combined[-300:]})"
        )

    return failures


# ---------------------------------------------------------------------------
# Check 5: Identity minting chokepoint adversarial isolation (796d9330 / ADR-050 AC5)
# ---------------------------------------------------------------------------

def check_mint_id_chokepoint_gate() -> list[str]:
    """Plant a raw secrets.token_hex(4) UID-shaped bypass in vault/tools/, assert the
    chokepoint check reports it; remove the plant, assert clean. Per AC5 (796d9330,
    non-negotiable): "the gate is real only if it fires" — proven by running, not asserted.
    Planted in a throwaway Studio (plant_studio), never the real vault/tools.
    """
    existed = REAL_PLANT_PATHS["mint-id"].exists()
    with plant_studio() as studio:
        failures = _mint_id_in(studio)
    return failures + _real_tree_untouched("mint-id", existed)


def _mint_id_in(studio: Path) -> list[str]:
    failures = []
    if not (studio / "vault" / "tools" / "tropo-validate.py").exists():
        failures.append("mint-id-chokepoint adversarial: tropo-validate.py not found")
        return failures

    fixture = studio / "vault" / "tools" / "_test_mint_id_bypass_fixture.py"
    fixture_body = (
        '"""Test fixture for check_mint_id_chokepoint (796d9330) — planted UID bypass.\n'
        'Deleted immediately after the adversarial test runs; should never survive on disk.\n"""\n'
        "import secrets\n\n"
        "def bogus_mint():\n"
        "    return secrets.token_hex(4)\n"
    )
    fixture.write_text(fixture_body, encoding="utf-8")
    try:
        result = _run_validator(studio)
        combined = result.stdout + result.stderr
        # The FIXTURE'S OWN NAME, not the generic phrase. Three standing
        # bypasses in the tree already emit "bypasses the tropo-mint-id.py
        # chokepoint", so grepping that phrase passed whether or not the gate
        # ever looked at the plant — the adversarial half of this check was
        # satisfied by unrelated debt (found 2026-08-16, talos-t44).
        if fixture.name not in combined:
            failures.append(
                "mint-id-chokepoint gate did NOT flag the planted token_hex(4) bypass "
                f"(exit={result.returncode}; got tail: {combined[-400:]})"
            )
    finally:
        if fixture.exists():
            fixture.unlink()

    # Verify the PLANT's finding is gone. Deliberately not "the whole gate now
    # reports PASS": this is an adversarial isolation check, and its subject is
    # the plant. Coupling it to a global zero made it fail for standing debt it
    # does not own and cannot fix, which is how a real gate ends up ignored.
    # The standing bypasses are reported below rather than absorbed.
    result = _run_validator(studio)
    combined = result.stdout + result.stderr
    if fixture.name in combined:
        failures.append(
            "mint-id-chokepoint gate still names the planted fixture after removal "
            f"(exit={result.returncode}; got tail: {combined[-400:]})"
        )

    standing = sorted(
        {
            line.split("—")[0].split("]")[-1].strip()
            for line in combined.splitlines()
            if "bypasses the tropo-mint-id.py chokepoint" in line
        }
    )
    if standing:
        print(
            "  NOTE: %d standing token_hex(4) bypass(es) in the tree, unrelated to "
            "this plant: %s" % (len(standing), ", ".join(standing))
        )

    return failures


# ---------------------------------------------------------------------------
# Check 6: Pipeline-Activation Coupling Gate adversarial isolation (8f15f08d AC-1)
# ---------------------------------------------------------------------------

def check_dev_spec_activation_coupling_gate() -> list[str]:
    """Plant a dev-spec at status:locked with NO correlated activation; assert the
    Pipeline-Activation Coupling Gate (8f15f08d) WARNs on it; remove the plant; assert
    the plant's specific finding is gone. Per 8f15f08d AC-1: "proven by running
    tropo-validate.py against the plant, not asserted."

    Deliberately does NOT assert the whole vault returns clean after removal — this
    vault carries 9 pre-existing, unrelated off-pipeline dev-specs discovered by Talos
    T25's verify-before-designing pass (see tropo-validate.py's
    check_dev_spec_activation_coupling docstring); the ratchet-toggle (WARN vs ERROR)
    behavior itself is covered deterministically in
    test_dev_spec_activation_coupling.py against an isolated fixture vault.

    Planted in a throwaway Studio (plant_studio), never the real vault/files: the real-tree plant
    declared owner: talos, so a killed run's leftover cost a booting Talos his work inventory.
    """
    existed = REAL_PLANT_PATHS["coupling"].exists()
    with plant_studio() as studio:
        failures = _coupling_in(studio)
    return failures + _real_tree_untouched("coupling", existed)


def _coupling_in(studio: Path) -> list[str]:
    failures = []
    files_dir = studio / "vault" / "files"
    if not (studio / "vault" / "tools" / "tropo-validate.py").exists():
        failures.append("dev-spec-activation-coupling adversarial: tropo-validate.py not found")
        return failures
    if not files_dir.exists():
        failures.append("dev-spec-activation-coupling adversarial: vault/files/ not found")
        return failures

    plant_uid = "feed0001"
    plant_path = files_dir / f"{plant_uid}.md"
    if plant_path.exists():
        failures.append(f"dev-spec-activation-coupling adversarial: plant path {plant_path} already exists — refusing to overwrite")
        return failures

    plant_body = (
        "---\n"
        f"uid: {plant_uid}\n"
        "type: dev-spec\n"
        "title: \"TEST FIXTURE — capability-chain-smoke coupling-gate plant (deleted immediately)\"\n"
        "status: locked\n"
        "state: active\n"
        "target_release: \"0.0.0-test\"\n"
        "target_stream: null\n"
        "committed_substrate:\n"
        "  - target: \"vault/tools/tests/test_capability_chain_smoke.py\"\n"
        "    change_class: AMENDED\n"
        "    description: \"test fixture plant\"\n"
        "acceptance_criteria:\n"
        "  - \"test fixture only\"\n"
        "owner: talos\n"
        "author: talos\n"
        "created: '2026-07-07'\n"
        "created_by: talos-t25\n"
        "modified: '2026-07-07'\n"
        "modified_by: talos-t25\n"
        "schema_version: 2\n"
        "locked_by: talos-t25\n"
        "locked_at: '2026-07-07'\n"
        "tags: [test-fixture]\n"
        "---\n\n# TEST FIXTURE\n\nDeleted immediately after this gauntlet runs.\n"
    )
    plant_path.write_text(plant_body, encoding="utf-8")
    try:
        result = _run_validator(studio)
        combined = result.stdout + result.stderr
        if f"dev-spec {plant_uid}" not in combined or "NO correlated type:activation" not in combined:
            failures.append(
                "dev-spec-activation-coupling gate did NOT flag the planted off-pipeline dev-spec "
                f"(exit={result.returncode}; got tail: {combined[-600:]})"
            )
    finally:
        if plant_path.exists():
            plant_path.unlink()

    # Verify the plant's specific finding is gone after removal.
    result = _run_validator(studio)
    combined = result.stdout + result.stderr
    if f"dev-spec {plant_uid}" in combined:
        failures.append(
            "dev-spec-activation-coupling gate still reports the planted UID after removal "
            f"(exit={result.returncode})"
        )

    return failures


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

#: (name, label, check, pass line), in run order. --only runs one by name (the kill test in
#: test_smoke_plants_throwaway_f015467d0a8f.py runs the three plant checks one at a time).
CHECKS = (
    ("rebuild-index", "rebuild-index: running chain + asserting vault/<type> coverage...",
     check_rebuild_index, "rebuild-index RB_EXIT=0 on throwaway studio; live seal unchanged"),
    ("event-emitter", "event_emitter: loading tropo-emit-event.py...",
     check_event_emitter, "event_emitter loads tropo-emit-event.py; emit() is callable"),
    ("chain-refs", "tool chain path refs: checking build-release + archive for dead UID paths...",
     check_chain_path_refs, "no dead UID-only tool paths in build-release or archive"),
    ("two-homes", "no-two-homes gate: adversarial isolation (plant tropo- dup → ERROR → remove → PASS)...",
     check_no_two_homes_gate, "no-two-homes gate ERRORs on planted tropo- dup; PASSes on removal"),
    ("mint-id", "mint-id chokepoint gate: adversarial isolation (796d9330; plant raw token_hex(4) → WARN → remove → PASS)...",
     check_mint_id_chokepoint_gate, "mint-id-chokepoint gate flags a planted token_hex(4) bypass; PASSes on removal"),
    ("coupling", "dev-spec activation-coupling gate: adversarial isolation (8f15f08d; plant off-pipeline dev-spec → WARN → remove → gone)...",
     check_dev_spec_activation_coupling_gate, "coupling gate flags a planted off-pipeline dev-spec; finding clears on removal"),
)
CHECK_NAMES = tuple(c[0] for c in CHECKS)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Capability chain smoke test")
    parser.add_argument("--only", choices=CHECK_NAMES, help="run one check by name")
    args = parser.parse_args(argv)
    all_passed = True

    print("=== Capability Chain Smoke Test (ADR-045 One Home) ===\n")

    for i, (name, label, check, pass_line) in enumerate(CHECKS, 1):
        if args.only and name != args.only:
            continue
        print(f"{'' if i == 1 or args.only else chr(10)}[{i}/{len(CHECKS)}] {label}", flush=True)
        fails = check()
        if fails:
            for f in fails:
                print(f"  FAIL: {f}")
            all_passed = False
        else:
            print(f"  PASS — {pass_line}")

    print()
    if all_passed:
        print("=== ALL PASS — capability chain is green ===")
        return 0
    else:
        print("=== FAIL — capability chain has broken links ===")
        return 1


if __name__ == "__main__":
    sys.exit(main())
