#!/usr/bin/env python3
"""
---
uid: f0151a7c9e33
name: tropo-ship-list
type: tool
status: active
owner: talos
extraction_scope: ship
domain: "Given a commit and a repo, emit the packing list: every governed file that ships, with uid, source, destination, verdict and blob hash, read from the object store."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-ship-list.py <commit> --out <path> [--repo <path>]"
script_path: vault/tools/tropo-ship-list.py
created: 2026-09-16
created_by: talos-t81
governs: f01509d2252a
activation_uid: f01593a569d5
---

The packing list, read from a commit and nothing else.

Dev-spec f01509d2252a, activation f01593a569d5. Built by talos-t81 under Argus A182's
direction, 2026-09-16.

WHAT IT PROMISES. Same commit, same list, on any machine: the rows are derived from the
object store through `lib/commit_rows`, sorted by destination, and written with sorted
keys and no timestamp. Nothing here reads a working tree, `vault/00-index.jsonl`, a run
journal or an activation record — `--repo` may name a bare clone, where a working tree
does not exist, which is how AC2 proves the claim rather than asserting it.

WHAT IT DOES NOT DO. It does not assemble a box, and it does not list generated files. Per
the director's ruling on hole 1, the final packing list is written FROM the assembled box,
one row per file the box holds, so `verdict: GENERATED` rows fall out of assembly rather
than being appended by hand here. This tool produces the governed selection the assembly
consumes.

EVERY RULE HERE IS SOMEONE ELSE'S, ON PURPOSE. The surface is the index's own collectors;
the effective scope is the Gardener's precedence; the dedupe is the index's source
precedence; the two minted-locally exclusions are the build's constant; the migration
strip reads the applier's own `WIRED_MIGRATIONS`; the verdicts are `lib/ship_verdict`'s
algebra. This file adds no seventh definition of any of them — it orders them and counts
what they decided.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
_LIB = _TOOLS / "lib"

#: Values that name the absence of a decision rather than a decision. Denied and counted.
PLACEHOLDER_SCOPES = frozenset({"tbd", "todo", "placeholder", "unknown", "none", "-"})


def _load(module_name: str, path: Path):
    if str(_TOOLS) not in sys.path:
        sys.path.insert(0, str(_TOOLS))
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{path} could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def wired_migrations():
    """The applier's own allow-list, read from the enforcement point.

    THE STRIP IS NOT OPTIONAL AND IT IS NOT A SCOPE RULE. `step_4_copy_ship_entries`
    carries it (A2, 4e9ce4cc): a ship-scoped row addressing
    `.tropo/playbooks/migrations/*.playbook.md` rides the box unless its stem is wired,
    and v1.90 through v1.93 each shipped `migrate-file-status.playbook.md` undeclared, so
    bootstrap's `assert_migration_contract` refused on every one of those boxes. Exactly
    one selected row hits this at HEAD, and it is that one.

    A load failure REFUSES rather than stripping blind, exactly as the build does: a strip
    that cannot ask the applier what is wired must not guess.
    """
    module = _load("_ship_list_applier", _TOOLS / "tropo-apply-image.py")
    wired = getattr(module, "WIRED_MIGRATIONS", None)
    if not isinstance(wired, frozenset):
        raise ImportError(
            "applier WIRED_MIGRATIONS is missing or reshaped; the strip cannot proceed")
    return wired


def destination_for(record: dict) -> str:
    """Where the file lands in the box: its own path, verbatim.

    NOT `canonical_source`, NOT `output_path`, and the difference is measured.
    `step_4_copy_ship_entries` mirrors each entry's real relative path exactly — One Home,
    ADR-045, generalized on Argus A122's sign-off. Meanwhile `canonical_source` on a
    governed record says what the record DESCRIBES, not where it goes: at HEAD thirteen
    selected entries carry one pointing elsewhere entirely, such as
    `vault/files/3f3f67f4.md` carrying `app/(web)/build-with-tropo/copy.ts`. Honouring it
    as a destination would route those thirteen into the wrong place.

    The `canonical_source`/`output_path` override pair is real, but it belongs to
    ship-artifact MANIFEST entries, consumed by `_build_override_index` and
    `build_from_manifest` — a different channel, which keeps its own rule.
    """
    return str(record.get("path") or "")


def build_rows(source, strip_migrations: bool = True):
    """`(rows, counts)` for one commit. Rows are the governed selection, sorted."""
    resolver = source.build_resolver()
    ship_verdict_module = _load("_ship_list_verdicts", _LIB / "ship_verdict.py")
    wired = wired_migrations() if strip_migrations else frozenset()
    # THE LIST EQUALS THE BOX. step_3f deletes the per-studio boot derivations after every
    # copy channel has run, from this one constant; read here too, so both come from one
    # reader and the list never names a file the box does not hold (Argus A182, H4).
    derivations = frozenset(_load("_ship_list_exclusions", _LIB / "package_state_exclusions.py")
                            .PER_STUDIO_BOOT_DERIVATIONS)
    blobs = source.blobs()

    counts = {
        "ship": 0,
        "denied-off-surface": len(source.off_surface_ship_paths()),
        "denied-no-effective-scope": 0,
        "denied-placeholder": 0,
        "stripped-unwired-migration": 0,
        "denied-by-verdict": 0,
        "shadow-source-withheld": 0,
        "excluded-archived": 0,
        "excluded-minted-locally": 0,
        "excluded-kernel-derivation": 0,
        "path-derived-ship": 0,
    }
    path_derived_folders: dict[str, int] = {}
    stripped_migrations: list[str] = []

    rows = []
    for record, disposition, path_derived in source.classify():
        path = str(record.get("path") or "")
        uid = str(record.get("uid") or "")

        # Every disposition but SHIP is a count, and the vocabulary is the provider's, so
        # the census and the selector cannot drift apart. NOT_SHIP_SCOPE is the ordinary
        # majority — argo-reference, argo-private, external — and is not a denial worth
        # a line of its own.
        if disposition != source.SHIP:
            if disposition in counts:
                counts[disposition] += 1
            continue

        if (path.startswith(".tropo/playbooks/migrations/")
                and path.endswith(".playbook.md")
                and Path(path).stem not in wired):
            counts["stripped-unwired-migration"] += 1
            stripped_migrations.append(uid or path)
            continue

        if path in derivations:
            counts["excluded-kernel-derivation"] += 1
            continue

        decision = resolver.resolve(path)
        # THE VERDICT DECIDES, NOT THE SCOPE. A path the effective scope selects can still
        # be denied by the algebra — a manifest DENY beats record scope, and an unruled
        # path denies by default. Emitting it anyway would put a row in the packing list
        # for a file that must not ship, which is the leak the v1.94 inversion exists to
        # make impossible. Caught by a fixture, not by the live corpus: at HEAD every one
        # of the rows resolves SHIP-AS-IS, so a scope-selected DENY never appears there.
        if decision.verdict == ship_verdict_module.DENY:
            counts["denied-by-verdict"] += 1
            continue
        # SHADOW: the SOURCE does not ship; its twin ships in its place, and
        # ship_verdict says in as many words that the CALLER emits the twin separately.
        # The caller here is the box assembly, which has the twin's bytes; a selector
        # that invented a twin row would be claiming a file it cannot produce.
        if decision.verdict == ship_verdict_module.SHADOW:
            counts["shadow-source-withheld"] += 1
            continue

        if path_derived:
            counts["path-derived-ship"] += 1
            folder = "/".join(path.split("/")[:2]) if "/" in path else path
            path_derived_folders[folder] = path_derived_folders.get(folder, 0) + 1

        row = {
            "uid": uid,
            "from": path,
            "to": destination_for(record),
            "verdict": decision.verdict,
            "git": blobs.get(path),
        }
        if not row["uid"]:
            del row["uid"]
        if row["git"] is None:
            del row["git"]
        rows.append(row)
        counts["ship"] += 1

    rows.sort(key=lambda r: (r["to"], r.get("uid", "")))
    counts["stripped-migration-uids"] = sorted(stripped_migrations)
    return rows, counts, path_derived_folders


def write_rows(rows, out_path: Path) -> Path:
    """One JSON object per line, keys sorted, newline-terminated. No timestamp, ever."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
    return out_path


def print_counts(counts, path_derived_folders, elapsed=None):
    """The census, out loud, every run.

    `path-derived-ship` is printed because of 38f706de: five crew souls shipped for years
    on a path rule nobody had read. The rule is legitimate and load-bearing — 75 files at
    HEAD ship only because of it — and the safeguard is that its size is said aloud every
    time rather than discovered by a customer.
    """
    print(f"ship: {counts['ship']}")
    print(f"denied-off-surface: {counts['denied-off-surface']}")
    print(f"denied-no-effective-scope: {counts['denied-no-effective-scope']}")
    print(f"denied-placeholder: {counts['denied-placeholder']}")
    stripped = counts.get("stripped-migration-uids") or []
    print(f"stripped-unwired-migration: {counts['stripped-unwired-migration']}"
          + (f" ({', '.join(stripped)})" if stripped else ""))
    print(f"denied-by-verdict: {counts['denied-by-verdict']}")
    print(f"shadow-source-withheld: {counts['shadow-source-withheld']}")
    print(f"excluded-archived: {counts['excluded-archived']}")
    print(f"excluded-minted-locally: {counts['excluded-minted-locally']}")
    print(f"excluded-kernel-derivation: {counts['excluded-kernel-derivation']}")
    folders = ", ".join(f"{k} {v}" for k, v in sorted(path_derived_folders.items()))
    print(f"path-derived-ship: {counts['path-derived-ship']}"
          + (f" ({folders})" if folders else ""))
    if elapsed is not None:
        print(f"elapsed: {elapsed:.2f}s")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Emit the packing list for a commit, read from the object store.")
    parser.add_argument("commit", nargs="?", default="HEAD",
                        help="the commit to read (default HEAD)")
    parser.add_argument("--out", required=True, help="where to write the packing list")
    parser.add_argument("--repo", default=None,
                        help="git directory to read; may be a bare clone "
                             "(default: this studio's own .git)")
    parser.add_argument("--no-migration-strip", action="store_true",
                        help=argparse.SUPPRESS)   # tests only; never a release path
    args = parser.parse_args(argv)

    commit_rows = _load("_ship_list_commit_rows", _LIB / "commit_rows.py")
    repo = args.repo or str(_TOOLS.parent.parent / ".git")

    started = time.time()
    with commit_rows.CommitRowSource(repo, args.commit) as source:
        rows, counts, folders = build_rows(
            source, strip_migrations=not args.no_migration_strip)
        out = write_rows(rows, Path(args.out))
        commit = source.commit
    print_counts(counts, folders, elapsed=time.time() - started)
    print(f"commit: {commit}")
    print(f"wrote: {out}")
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
