#!/usr/bin/env python3
"""f01540e9c045 (R1(a)): the mutation control for a release board admitting records from their files.

Every mutation is a slip a real hand could make. Each must turn its named test RED by an ASSERTION (a crash proves
nothing and counts as a miss); the unmutated copy must be green first. A mutation that SURVIVES is read as a vacuous
test, not an unimportant mutation.

    python3 -B vault/tools/tests/mutate_board_admission_from_source_f01540e9c045.py [workdir]

Works on a throwaway copy of vault/tools (plus the capsule and schema folders the fixtures read); the real tree is
never edited. Exit 0 only when the baseline is green and every mutation is caught. NOT covered, and said so: the
two-line anchors below are exact text, so a re-wrap of the code under test reads as BROKEN MUTATION, never as a pass.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
STUDIO = SRC.parents[1]
MODULE = 'tests.test_board_admission_from_source_f01540e9c045'
T = MODULE + '.BoardAdmissionFromSource.'
EXTRA_DIRS = ('vault/capsules', 'vault/schema')      # read by the fixtures through TOOLS.parent

VP, ADAPTER = 'lib/viewer_projection.py', 'lib/release_board_refresh.py'
CLAIM = 'test_two_checkouts_at_one_commit_with_different_indexes_render_identical_bytes'
OTHER_HOMES = 'test_records_in_the_other_governed_homes_and_memory_homes_answer_exactly_like_the_index'
LAGGING = 'test_those_records_are_admitted_from_their_files_in_both_modes_when_the_index_lags'
LIMIT = 'test_a_home_only_a_full_rebuild_reaches_is_still_answered_by_the_index_and_says_so'

MUTATIONS = [
    # --- where the audience reads ------------------------------------------------------------------------------
    ('the audience reads the per-machine index again', ADAPTER,
     "    projection = vp.ViewerProjection.from_repo_root(root, graph=graph)\n",
     "    projection = vp.ViewerProjection.from_repo_root(root)\n", CLAIM),
    ('the same slip, caught at the question: a record the index lacks', ADAPTER,
     "    projection = vp.ViewerProjection.from_repo_root(root, graph=graph)\n",
     "    projection = vp.ViewerProjection.from_repo_root(root)\n", 'test_a_record_the_index_lacks_is_admitted_from_its_file'),
    ('with no index file the page still has to render: the index read again', ADAPTER,
     "    projection = vp.ViewerProjection.from_repo_root(root, graph=graph)\n",
     "    projection = vp.ViewerProjection.from_repo_root(root)\n", 'test_with_no_index_file_at_all_the_page_still_renders_the_same'),
    ('from_repo_root ignores the graph it is given', VP,
     "        if graph is None:\n            graph = SqliteGraphSource(", "        if True:\n            graph = SqliteGraphSource(", CLAIM),
    # --- the verdict itself: nothing about what is admitted may change -----------------------------------------
    ('extraction_scope is ignored: every record reads unscoped', VP,
     '            "extraction_scope": scope or None,\n', '            "extraction_scope": None,\n',
     'test_group_mode_verdicts_equal_the_indexed_graph_for_every_record'),
    ('extraction_scope is ignored, caught on a record in another home', VP,
     '            "extraction_scope": scope or None,\n', '            "extraction_scope": None,\n', OTHER_HOMES),
    ('a memory entry takes the scope its file declares, not the one the index build derives', VP,
     "        if derived:\n            scope, _ = _gardener.resolve_effective_scope({", "        if False:\n            scope, _ = _gardener.resolve_effective_scope({", OTHER_HOMES),
    ('the playbook quirk is "cured": a governed-home record takes the derived scope', VP,
     "        if derived:\n            scope, _ = _gardener.resolve_effective_scope({", "        if True:\n            scope, _ = _gardener.resolve_effective_scope({", OTHER_HOMES),
    ('created_by is added to the record (a genesis record takes another branch)', VP,
     '            "path": f"vault/files/{node_uid}.md",\n        }\n        if getattr(self, "_standalone_read", False):\n            rec["_resident_source"]',
     '            "path": f"vault/files/{node_uid}.md",\n            "created_by": "genesis-bootstrap",\n        }\n        if getattr(self, "_standalone_read", False):\n            rec["_resident_source"]',
     OTHER_HOMES),
    ('the resident-source proof is always true', VP,
     '            rec["_resident_source"] = _resident_source_proof(\n                self._repo_root, {"path": relative, "mount_uid": front.get("mount_uid"),\n                                  "mount_relpath": front.get("mount_relpath")})\n',
     '            rec["_resident_source"] = True\n', 'test_a_nested_vault_manifest_withholds_what_it_withheld_before'),
    ('the resident-source proof reads the synthesized path, not the real file', VP,
     '{"path": relative, "mount_uid"', '{"path": f"vault/files/{node_uid}.md", "mount_uid"', OTHER_HOMES),
    # --- fail closed -----------------------------------------------------------------------------------------
    ('a file found for the uid whose front matter does not parse falls through to the index', VP,
     "            except Exception:  # noqa: BLE001 - an unreadable record is not a node: it is withheld, never guessed\n                return self._INVALID\n",
     "            except Exception:  # noqa: BLE001\n                return self._UNLOCATED\n",
     'test_a_file_whose_front_matter_does_not_parse_is_withheld_not_guessed_unscoped'),
    ('two files claiming one uid fall through to the index instead of being withheld', VP,
     "            return self._INVALID                # two files claim it, or its identity cannot be read\n",
     "            return self._UNLOCATED\n", 'test_two_files_that_claim_one_uid_are_withheld_not_picked'),
    ('a file that declares another uid is taken for the uid it is named for', VP,
     "        return (front, str(relative)) if named == uid else None\n", "        return (front, str(relative))\n",
     'test_a_file_whose_uid_is_not_the_one_it_is_looked_up_by_is_not_that_uids_record'),
    # --- where a record is found -------------------------------------------------------------------------------
    ('a uid YAML reads as a number is taken for absent', VP,
     "            named = declared if isinstance(declared, str) else self._declared_text(block)\n",
     "            named = declared if isinstance(declared, str) else None\n",
     'test_a_record_whose_uid_is_all_digits_is_found_by_its_file'),
    ('the memory homes are not consulted', VP,
     "        candidates += [(folder / name, True) for folder, table in self._memory_tables() for name in table.get(uid, ())]\n",
     "", LAGGING),
    ('a record with no uid line is not found by its file name', VP,
     "        else:                                   # a record with no `uid:` line is indexed under its file name's uid\n"
     "            candidates += [(candidate, False) for _, home in listing.homes for candidate in listing.candidates(home, uid)]\n",
     "        else:\n            pass\n", LAGGING),
    ('a uid the files cannot place is not asked of the index', VP,
     "            return self._fallback is not None and self._fallback.has_node(node_uid)\n", "            return False\n", LIMIT),
    ('the fallback is not told it is a standalone read', VP,
     "                self._fallback._standalone_read = True      # the fallback proves resident source the same way\n",
     "                pass\n", LIMIT),
]


def run(tools, test, env):
    return subprocess.run([sys.executable, '-B', '-m', 'unittest', test], cwd=tools, env=env,
                          capture_output=True, text=True, timeout=900)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix='mutate-r1a-'))
    base = work / 'studio'
    tools = base / 'vault' / 'tools'
    if base.exists():
        shutil.rmtree(base)
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns('__pycache__'))
    for extra in EXTRA_DIRS:
        if (STUDIO / extra).is_dir():
            shutil.copytree(STUDIO / extra, base / extra)
    (base / '.tropo').mkdir()
    (base / 'STUDIO.md').write_text('# mutation fixture\n')
    if (STUDIO / '.gitignore').exists():
        shutil.copy(STUDIO / '.gitignore', base / '.gitignore')
    subprocess.run(['git', 'init', '-q', '-b', 'main'], cwd=base, capture_output=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}

    baseline = run(tools, MODULE, env)
    print('baseline (unmutated copy):', 'GREEN' if baseline.returncode == 0 else 'RED')
    if baseline.returncode != 0:
        print(baseline.stderr[-1500:])
        return 2

    missed = 0
    for name, rel, old, new, test in MUTATIONS:
        path = tools / rel
        original = path.read_text()
        if original.count(old) != 1:
            print(f'BROKEN MUTATION   {name}: its anchor appears {original.count(old)} times, not once')
            missed += 1
            continue
        path.write_text(original.replace(old, new))
        try:
            cp = run(tools, T + test, env)
        finally:
            path.write_text(original)
        by_assertion = cp.returncode != 0 and 'FAILED (failures=' in cp.stderr and 'errors=' not in cp.stderr
        if not by_assertion:
            missed += 1
        verdict = 'RED (caught)' if by_assertion else ('RED BY ERROR' if cp.returncode else 'GREEN (MISSED)')
        why = next((line for line in cp.stderr.splitlines() if line.startswith('AssertionError')), '')
        print(f'{verdict:15} {name}  ->  {test}')
        if why:
            print(f'                {why[:150]}')
    print(f'mutations missed: {missed} of {len(MUTATIONS)}')
    return 1 if missed else 0


if __name__ == '__main__':
    sys.exit(main())
