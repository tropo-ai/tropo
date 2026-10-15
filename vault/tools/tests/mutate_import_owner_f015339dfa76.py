#!/usr/bin/env python3
"""L4 f015339dfa76: the mutation controls for the import owner's resolver and for the walker's use of it. Talos T113.

Each mutant is a regression a real hand could make, and each must turn its NAMED tests in test_import_owner_f015339dfa76 RED BY AN ASSERTION: every
named test must appear among the failures, and no test may error. The unmutated copy must be green first, so every red is the mutant's own.

    env -u PYTHONPATH python3 -B vault/tools/tests/mutate_import_owner_f015339dfa76.py [--check]

Works on a throwaway copy of vault/tools (+ .tropo/); the real tree is never edited. Each anchor must occur EXACTLY once in its file. The copy's file
is restored after every mutant whatever happens (SIGTERM, SIGINT and SIGHUP included). `--check` only verifies the anchors. Exit 0 only when the
baseline is green and every mutant is caught.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
TEST = "test_import_owner_f015339dfa76"
T = f"tests.{TEST}."
LIB, WALKER = "lib/import_owner.py", "tropo-import-walker.py"
#: The sidecar and the entry are rendered from one metadata dict by the one pair renderer since importer v2 (f0150d693472): their owner write sites live
#: here, not in the walker. The tool-default mutants below use `meta['created_by']`, which the walker sets to the tool-and-version string: that is the
#: regression "default the owner to the tool that wrote it" at its new site.
PAIR = "lib/import_pair.py"
PAIR_SIDECAR_OWNER = "content_class: {content_class}\nowner: {_bare_or_quoted(meta['owner'], quote)}\nsource_filename"
PAIR_ENTRY_OWNER = "owner: {_bare_or_quoted(meta['owner'], quote)}\nsource_sidecar:"
OWNER_WINS = "TheOrderOfThePrecedence.test_an_explicit_owner_beats_the_executive_and_the_principal"
EXEC_WINS = "TheOrderOfThePrecedence.test_the_executive_beats_the_principal"
PRINCIPAL = "TheOrderOfThePrecedence.test_with_neither_the_owner_is_the_sole_active_human_principal"
E2E = "AnImportWritesThatOwnerOnEverySurface."
KEEPS = "AnOwnerKeepsItsStringOnEverySurface."

# (name, file, old, new, named tests)
MUTATIONS = [
    ("(a) executive-before-owner", LIB,
     '    if owner:\n        return check(str(owner), "--owner"), "owner"\n    if executive:\n        return check(str(executive), "--executive"), "executive"\n',
     '    if executive:\n        return check(str(executive), "--executive"), "executive"\n    if owner:\n        return check(str(owner), "--owner"), "owner"\n',
     [OWNER_WINS, E2E + "test_with_an_explicit_owner_every_surface_names_it"]),
    ("(b) executive-ignored", LIB, '    if executive:\n        return check(str(executive), "--executive"), "executive"\n', '    if False:\n        return None, None\n',
     [EXEC_WINS, E2E + "test_with_an_executive_every_surface_names_the_executive"]),
    ("(c) principal-skipped", LIB, '    if len(humans) == 1:\n        return humans[0], "principal"\n', '    if False:\n        return humans[0], "principal"\n',
     [PRINCIPAL, E2E + "test_with_neither_every_surface_names_the_principal"]),
    ("(d) agent-principal-counts", LIB,
     '        if (str(fm.get("principal_class", "")).strip() == "human"\n                and str(fm.get("status", "")).strip() == "active"\n',
     '        if (str(fm.get("status", "")).strip() == "active"\n',
     ["ThePrincipalIsTheSoleActiveHuman.test_an_agent_principal_is_not_the_studios_principal"]),
    ("(e) inactive-counts", LIB, '                and str(fm.get("status", "")).strip() == "active"\n', '',
     ["ThePrincipalIsTheSoleActiveHuman.test_an_inactive_or_superseded_human_does_not_count"]),
    ("(f) superseded-counts", LIB, '                and not str(fm.get("superseded_by", "") or "").strip()\n', '',
     ["ThePrincipalIsTheSoleActiveHuman.test_an_inactive_or_superseded_human_does_not_count"]),
    ("(g) first-of-several", LIB, '    if len(humans) == 1:\n', '    if humans:\n',
     ["ThePrincipalIsTheSoleActiveHuman.test_two_active_humans_are_a_refusal_that_names_them",
      "ThePrincipalIsTheSoleActiveHuman.test_it_agrees_with_the_roadmap_tools_reading_of_the_sole_human"]),
    ("(h) no-principal-guesses", LIB, '    if not humans:\n        raise OwnerUnresolved(', '    if False:\n        raise OwnerUnresolved(',
     ["ThePrincipalIsTheSoleActiveHuman.test_no_principal_is_a_refusal_that_names_the_cure"]),
    ("(i) a-tool-is-an-owner", LIB, '    return any(value == name or value.startswith(name + "-") for name in TOOL_NAMES)\n', '    return False\n',
     ["AToolIsNeverAnOwner.test_the_walkers_own_name_and_version_are_refused_as_owner_and_as_executive"]),
    ("(j) prefix-loose", LIB, 'value.startswith(name + "-")', 'value.startswith(name)',
     ["AToolIsNeverAnOwner.test_a_name_that_only_starts_like_a_tool_is_not_a_tool"]),
    ("(k) length-unbounded", LIB, '{0,%d}" % (OWNER_MAX - 1))', '{0,%d}" % 99)',
     ["AToolIsNeverAnOwner.test_the_owner_is_a_slug_or_a_uid_of_at_most_thirty_characters"]),
    ("(l) sidecar-owner-is-the-tool", PAIR, PAIR_SIDECAR_OWNER,
     "content_class: {content_class}\nowner: {_bare_or_quoted(meta['created_by'], quote)}\nsource_filename",
     [E2E + "test_with_an_executive_every_surface_names_the_executive", "NoWriterHasADefaultOwner.test_the_pair_renderer_writes_a_tool_default_owner_nowhere"]),
    ("(m) marker-owner-is-the-tool", WALKER, 'description: {_yaml_str("Imported folder governed by Tropo.")}\nowner: {_owner_scalar(owner)}\n',
     'description: {_yaml_str("Imported folder governed by Tropo.")}\nowner: {TOOL_NAME}-v{TOOL_VERSION}\n',
     [E2E + "test_with_an_executive_every_surface_names_the_executive", "NoWriterHasADefaultOwner.test_the_walker_writes_a_tool_and_version_owner_nowhere"]),
    ("(n) mirror-owner-is-the-tool", WALKER,
     'description: {_yaml_str("Imported folder governed by Tropo (vault-resident mirror of the on-disk .tropo-folder.md).")}\nowner: {_owner_scalar(owner)}\n',
     'description: {_yaml_str("Imported folder governed by Tropo (vault-resident mirror of the on-disk .tropo-folder.md).")}\nowner: {TOOL_NAME}-v{TOOL_VERSION}\n',
     [E2E + "test_with_an_executive_every_surface_names_the_executive", "NoWriterHasADefaultOwner.test_the_walker_writes_a_tool_and_version_owner_nowhere"]),
    ("(o) entry-owner-is-the-tool", PAIR, PAIR_ENTRY_OWNER, "owner: {_bare_or_quoted(meta['created_by'], quote)}\nsource_sidecar:",
     [E2E + "test_with_an_executive_every_surface_names_the_executive", "NoWriterHasADefaultOwner.test_the_pair_renderer_writes_a_tool_default_owner_nowhere"]),
    ("(p) projection-row-owner-is-the-tool", PAIR, '        "status": meta["status"],\n        "owner": meta["owner"],\n        "governance": meta["governance"],',
     '        "status": meta["status"],\n        "owner": meta["created_by"],\n        "governance": meta["governance"],',
     [E2E + "test_with_an_executive_every_surface_names_the_executive", "NoWriterHasADefaultOwner.test_the_pair_renderer_writes_a_tool_default_owner_nowhere"]),
    ("(q) folder-row-owner-is-the-tool", WALKER, "        'stage': 'build',\n        'owner': owner,\n        'lifecycle': 'standing',",
     "        'stage': 'build',\n        'owner': f'{TOOL_NAME}-v{TOOL_VERSION}',\n        'lifecycle': 'standing',",
     [E2E + "test_with_an_executive_every_surface_names_the_executive", "NoWriterHasADefaultOwner.test_the_walker_writes_a_tool_and_version_owner_nowhere"]),
    ("(r) unavailable-default-is-the-tool", WALKER, "    owner = str(metadata.get('owner') or 'unknown')", "    owner = str(metadata.get('owner') or f'{TOOL_NAME}-v{TOOL_VERSION}')",
     ["NoWriterHasADefaultOwner.test_the_walker_writes_a_tool_and_version_owner_nowhere"]),
    ("(s) the-owner-flag-is-ignored", WALKER, "            studio_root, owner=getattr(args, 'owner', None),", "            studio_root, owner=None,",
     [E2E + "test_with_an_explicit_owner_every_surface_names_it"]),
    ("(t) reconcile-names-its-label", WALKER, "        owner = _import_owner(args, studio_root)       # before the lock and before any write: a refusal leaves the Studio untouched (L4)\n",
     "        owner = None\n", [E2E + "test_reconcile_with_no_executive_names_the_principal_not_its_run_label"]),
    ("(u) apply-names-its-label", WALKER, "    owner = _import_owner(args, studio_root) if event.get('action') == 'create_sidecar' else None\n", "    owner = None\n",
     [E2E + "test_apply_of_a_create_event_names_the_principal_not_its_run_label"]),
    ("(v) ingest-resolves-per-file-from-its-label", WALKER, "    owner = None if getattr(args, 'dry_run', False) else _import_owner(args, studio_root)\n", "    owner = None\n",
     [E2E + "test_ingest_with_no_principal_and_no_executive_refuses_before_any_file"]),
    ("(w) resolved-after-the-first-write", WALKER, "    owner = _import_owner(args, studio_root)\n\n    parent_folder = source_path.parent\n    tropo_studio = parent_folder / '.tropo-studio'\n",
     "    owner = None\n\n    parent_folder = source_path.parent\n    tropo_studio = parent_folder / '.tropo-studio'\n",
     [E2E + "test_a_studio_with_no_principal_and_no_executive_refuses_and_writes_nothing"]),
    # ---- the owner is a STRING on every surface (Metis G152 1570): the helper, then each template that writes it ----
    ("(x) scalar-helper-never-quotes", LIB, "    return json.dumps(text)\n", "    return text\n", [KEEPS + "test_every_owner_the_resolver_accepts_comes_back_the_same_string_from_every_surface"]),
    ("(y) scalar-helper-always-quotes", LIB, '        if isinstance(loaded, dict) and type(loaded.get("v")) is str and loaded["v"] == text:\n',
     "        if False:\n", [KEEPS + "test_an_ordinary_owner_stays_bare_so_its_bytes_do_not_move"]),
    # compared as TEXT: `str(False)` is not `false`, but `str(123)` is `123`, so the decimal integers slip through bare (the type check and the equality are a
    # stated redundancy for the booleans and the octal, so no single mutant of either exists; this one drops both for the text comparison)
    ("(z) scalar-helper-compares-as-text", LIB, '        if isinstance(loaded, dict) and type(loaded.get("v")) is str and loaded["v"] == text:\n',
     '        if isinstance(loaded, dict) and str(loaded.get("v")) == text:\n',
     [KEEPS + "test_every_owner_the_resolver_accepts_comes_back_the_same_string_from_every_surface"]),
    ("(aa) sidecar-writes-the-owner-bare", PAIR, PAIR_SIDECAR_OWNER,
     "content_class: {content_class}\nowner: {meta['owner']}\nsource_filename", [KEEPS + "test_every_owner_the_resolver_accepts_comes_back_the_same_string_from_every_surface", KEEPS + "test_no_template_writes_the_owner_bare"]),
    ("(ab) marker-writes-the-owner-bare", WALKER, 'description: {_yaml_str("Imported folder governed by Tropo.")}\nowner: {_owner_scalar(owner)}\n',
     'description: {_yaml_str("Imported folder governed by Tropo.")}\nowner: {owner}\n',
     [KEEPS + "test_every_owner_the_resolver_accepts_comes_back_the_same_string_from_every_surface", KEEPS + "test_no_template_writes_the_owner_bare"]),
    ("(ac) mirror-writes-the-owner-bare", WALKER,
     'description: {_yaml_str("Imported folder governed by Tropo (vault-resident mirror of the on-disk .tropo-folder.md).")}\nowner: {_owner_scalar(owner)}\n',
     'description: {_yaml_str("Imported folder governed by Tropo (vault-resident mirror of the on-disk .tropo-folder.md).")}\nowner: {owner}\n',
     [KEEPS + "test_every_owner_the_resolver_accepts_comes_back_the_same_string_from_every_surface", KEEPS + "test_no_template_writes_the_owner_bare"]),
    ("(ad) entry-writes-the-owner-bare", PAIR, PAIR_ENTRY_OWNER, "owner: {meta['owner']}\nsource_sidecar:",
     [KEEPS + "test_every_owner_the_resolver_accepts_comes_back_the_same_string_from_every_surface", KEEPS + "test_no_template_writes_the_owner_bare"]),
    ("(ae) tombstone-writes-the-owner-bare", WALKER, "owner: {_owner_scalar(owner)}\ndescription: {_yaml_str(description)}\navailability: {availability}",
     "owner: {owner}\ndescription: {_yaml_str(description)}\navailability: {availability}",
     [KEEPS + "test_the_unavailable_projection_keeps_the_string_in_owner_created_by_and_modified_by", KEEPS + "test_no_template_writes_the_owner_bare"]),
    ("(af) tombstone-writes-created-by-bare", WALKER, "created_by: {_owner_scalar(created_by)}\nmodified: {modified}\nmodified_by: {_owner_scalar(modified_by)}\n",
     "created_by: {created_by}\nmodified: {modified}\nmodified_by: {modified_by}\n",
     [KEEPS + "test_the_unavailable_projection_keeps_the_string_in_owner_created_by_and_modified_by"]),
]


#: No test must stay green under a mutant here (the importer entry driver uses this for its ancestor test).
STAYS = {}


class Stopped(Exception):
    """A signal arrived: unwind through every finally, which restores the copy."""


def _stop(signum, _frame):
    raise Stopped(f"signal {signum}")


def stage(work: Path) -> Path:
    tools = work / "studio" / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    # The copy's root carries .tropo/ too: the walker mints uids through the Studio's identity manifest.
    shutil.copytree(SRC.parents[1] / ".tropo", work / "studio" / ".tropo", ignore=shutil.ignore_patterns("__pycache__", "cache"))
    return tools


def run(tools: Path, telemetry: Path, *tests: str):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
    env.update({"TROPO_TELEMETRY_ROOT": str(telemetry), "TROPO_ORIGIN": "test"})
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", *tests], cwd=str(tools), env=env,
                              capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None


def verdict(cp, named=(), stays=()) -> str:
    """unittest's own summary line and failure headers, never the whole output: an assertion message can quote text that contains 'errors='
    or 'FAIL' and a whole-text match would misread it."""
    if cp is None:
        return "TIMED OUT"
    ran = re.findall(r"^Ran (\d+) tests? in ", cp.stderr, re.M)
    if not ran or int(ran[-1]) == 0:
        return "NO TESTS RAN"
    summary = [ln for ln in cp.stderr.splitlines() if ln.startswith(("OK", "FAILED ("))]
    if not summary:
        return "INDETERMINATE"
    counts = dict((k, int(v)) for k, v in re.findall(r"(\w+)=(\d+)", summary[-1]))
    if counts.get("errors") or counts.get("skipped"):
        return "RED BY ERROR OR SKIP"
    if cp.returncode == 0 and summary[-1].startswith("OK"):
        return "GREEN"
    if cp.returncode != 0 and counts.get("failures"):
        failed = {f"{m.group(2)}.{m.group(1)}"
                  for m in re.finditer(r"^FAIL: (\w+) \(tests\.\w+\.(\w+)\)", cp.stderr, re.M)}
        if any(n not in failed for n in named):
            return "RED, BUT NOT THE NAMED TESTS"
        if any(n in failed for n in stays):
            return "A STAY-GREEN TEST WENT RED"
        return "RED BY ASSERTION"
    return "INDETERMINATE"


def main() -> int:
    check_only = "--check" in sys.argv[1:]
    counts = [(name, (SRC / file).read_text(encoding="utf-8").count(old)) for name, file, old, _new, _t in MUTATIONS]
    broken = [(n, c) for n, c in counts if c != 1]
    print(f"anchors: {len(MUTATIONS)} mutants, {len(MUTATIONS) - len(broken)} occur exactly once, "
          f"{len(broken)} do not{'' if not broken else ': ' + ', '.join(f'{n} x{c}' for n, c in broken)}")
    if check_only or broken:
        return 1 if broken else 0
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _stop)
    work = Path(tempfile.mkdtemp(prefix="mutate-f015339dfa76-"))
    telemetry = work / "telemetry"
    telemetry.mkdir()
    try:
        tools = stage(work)
        every_test = sorted({t for *_, named in MUTATIONS for t in named} | {t for ts in STAYS.values() for t in ts})
        baseline = run(tools, telemetry, *(T + t for t in every_test))
        print(f"baseline (unmutated copy, the {len(every_test)} named tests):", verdict(baseline))
        if verdict(baseline) != "GREEN":
            print("" if baseline is None else baseline.stderr[-2000:])
            return 2
        missed = 0
        for name, file, old, new, named in MUTATIONS:
            path = tools / file
            original = path.read_text(encoding="utf-8")
            try:
                path.write_text(original.replace(old, new), encoding="utf-8")
                stays = STAYS.get(name, [])
                cp = run(tools, telemetry, *(T + t for t in [*named, *stays]))
            finally:
                path.write_text(original, encoding="utf-8")
            outcome = verdict(cp, named, stays)
            if outcome != "RED BY ASSERTION":
                missed += 1
            print(f"{outcome:30} {name}")
            for t in named:
                print(f"{'':30}   -> {t.split('.')[-1]}")
            for t in STAYS.get(name, []):
                print(f"{'':30}   (stays green) {t.split('.')[-1]}")
            why = "" if cp is None else next((ln for ln in cp.stderr.splitlines() if ln.startswith("AssertionError")), "")
            if why:
                print(f"{'':30}   {why[:150]}")
        restored = all((tools / f).read_bytes() == (SRC / f).read_bytes() for f in {m[1] for m in MUTATIONS})
        print("copy restored byte-identical after the last mutant:", restored)
        print(f"mutants missed: {missed} of {len(MUTATIONS)}")
        return 1 if missed or not restored else 0
    except Stopped as stop:
        print(f"stopped by {stop}; the copy was restored and is being removed", file=sys.stderr)
        return 130
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
