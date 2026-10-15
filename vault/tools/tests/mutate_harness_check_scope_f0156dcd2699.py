#!/usr/bin/env python3
"""f0156dcd2699 — the mutation harness, shipped with the tests.

Each mutation puts back one way check 6 of `.tropo/scripts/test-harness-check.py` could print
"clean" over a private record, one way it could vouch for a box it did not read, or (argus-a203's
gate, What to Do 5 and 8) one way the build could pack a private record or its strip erase a
second scope key. The harness stages a throwaway Studio root (vault/tools without its tests, the
two test modules, .tropo/scripts, and the list and task capsules Step 10's mint registry reads),
applies ONE named mutation there, and runs ONE named test METHOD. The real tree is never edited.
The child environment is stripped of GIT_* and TROPO_*.

    python3 -B vault/tools/tests/mutate_harness_check_scope_f0156dcd2699.py --mutation NAME --test tests.MODULE.CLASS.METHOD
        runs the UNMUTATED method first and exits 2 unless it is green; then:
        exit 0: the method passed under the mutation (MISSED)
        exit 1: it failed BY ASSERTION (caught)
        exit 2: anything else: an error, a timeout, zero tests, an anchor not matching once
    python3 -B vault/tools/tests/mutate_harness_check_scope_f0156dcd2699.py --all
        for every mutation: its method and its pair green unmutated, then its method red BY
        ASSERTION and its pair still green; exit 0 only then.
    python3 -B vault/tools/tests/mutate_harness_check_scope_f0156dcd2699.py --list

A mutation is one or more edits; EVERY edit's anchor must match exactly once. It speaks
tropo-verify's control protocol: `CONTROL APPLIED:` once its edits are in, `CONTROL DID NOT
APPLY:` when an anchor misses, `CONTROL REFUSED:` when the unmutated method is not green, and it
prints the child runner's own `Ran N` and verdict lines so the count is the runner's.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]           # vault/tools
ROOT = TOOLS.parents[1]                                # the Studio
MODULE = "test_harness_check_scope_f0156dcd2699"
BUILD_MODULE = "test_build_scope_refusal_f0156dcd2699"
T = f"tests.{MODULE}."
SCOPE = T + "TheScopeIsReadFromTheClosedBlock."
UNREAD = T + "AnUnreadableBlockIsNeverClean."
QUIET = T + "TheCheckWritesNothingIntoTheBox."
EXACT = T + "TheAllowlistComparisonIsExact."
SWEEP = T + "TheWholeBoxIsSwept."
GENESIS = T + "TheGenesisPairOfABootedStudioPasses."
ROUND2 = T + "RoundTwoShapes."
PACKED = f"tests.{BUILD_MODULE}.ThePackedScopeIsReadAtSource."
STRIP = f"tests.{BUILD_MODULE}.TheStripRefusesTwoScopeKeys."
RELEASE = f"tests.{BUILD_MODULE}.TheReleaseFolderSide."
CHECKER = ".tropo/scripts/test-harness-check.py"       # staged-root relative, as every edit is
BUILDER = "vault/tools/tropo-build-release.py"
FOLDER = "vault/tools/tropo-release-folder.py"

# name -> ([(file under the staged root, anchor, replacement), ...], the method it must turn red, its pair)
MUTATIONS: dict = {
    "window-restored": (            # the 1,500-character window check 6 read before
        [(CHECKER, "            block = reader.frontmatter_text(p)\n",
          "            block = p.read_text(encoding=\"utf-8\", errors=\"replace\")[:1500]\n")],
        SCOPE + "test_a_private_scope_deep_in_the_frontmatter_fails_by_name",
        SCOPE + "test_a_private_scope_near_the_top_fails_too"),
    "double-quotes-only": (         # the old check's two spellings: bare and double-quoted
        # TWO edits: a single-quoted private value is named a leak by the word match AND by
        # the private-word scan of values the check cannot read, so taking one path away
        # changes nothing a reader can see (it went GREEN (MISSED) as a one-edit mutation
        # when the scan landed). Both away, the quoted test must go red.
        [(CHECKER, r'''_SCOPE_WORD = re.compile(r"""^(['"]?)''',
          r'''_SCOPE_WORD = re.compile(r"""^(["]?)'''),
         (CHECKER, "            scope for raw in unread for scope in PRIVATE_SCOPES\n",
          "            scope for raw in () for scope in PRIVATE_SCOPES\n")],
        SCOPE + "test_quoted_and_commented_scopes_are_read",
        SCOPE + "test_a_private_scope_near_the_top_fails_too"),
    "first-scope-line-only": (      # a YAML reader keeps the LAST of two keys
        [(CHECKER, "    for m in _SCOPE_KEY.finditer(block):\n",
          "    for m in list(_SCOPE_KEY.finditer(block))[:1]:\n")],
        SCOPE + "test_a_second_scope_line_that_is_private_fails",
        SCOPE + "test_a_private_scope_near_the_top_fails_too"),
    "canonical-key-only": (         # `extraction_scope : x` and a quoted key go unread
        [(CHECKER, r'''_SCOPE_KEY = re.compile(r"""^(['"]?)extraction_scope\1[ \t]*:(.*)$""", re.M)''',
          r'''_SCOPE_KEY = re.compile(r"""^()extraction_scope\1:(.*)$""", re.M)''')],
        SCOPE + "test_a_scope_key_spelled_another_way_is_read",
        SCOPE + "test_a_private_scope_near_the_top_fails_too"),
    "whole-text-searched": (        # a body that discusses a scope reads as stating one
        [(CHECKER, "        words, unread = _scope_values(block)\n",
          "        words, unread = _scope_values(p.read_text(encoding=\"utf-8\", errors=\"replace\"))\n")],
        SCOPE + "test_a_body_mention_is_not_a_scope",
        SCOPE + "test_a_clean_box_passes"),
    "odd-value-reads-as-no-scope": (  # a tag, an anchor or a next-line value reads "not private"
        [(CHECKER, "        elif unread:\n", "        elif False:\n")],
        UNREAD + "test_a_scope_value_that_is_not_one_word_fails_as_unreadable",
        UNREAD + "test_an_unterminated_block_fails_as_unreadable"),
    "scope-less-reads-clean": (     # an entry stating no scope passes (the index says argo-reference)
        [(CHECKER, '            census["not_ship"].append((p.name, "states no extraction_scope"))\n',
          "            pass\n")],
        T + "OnlyShipEntriesPass.test_a_scope_less_entry_fails_as_not_ship",
        T + "OnlyShipEntriesPass.test_another_scope_fails_as_not_ship"),
    "denylist-restored": (          # any word but ship and the private ones passes
        [(CHECKER, '        elif any(word != "ship" for word in words):\n', "        elif False:\n")],
        T + "OnlyShipEntriesPass.test_another_scope_fails_as_not_ship",
        T + "OnlyShipEntriesPass.test_a_scope_less_entry_fails_as_not_ship"),
    "no-block-reads-clean": (
        [(CHECKER, "            census[\"unreadable\"].append((p.name, \"no closed frontmatter block\"))\n",
          "            pass\n")],
        UNREAD + "test_an_unterminated_block_fails_as_unreadable",
        UNREAD + "test_a_block_open_at_the_ceiling_fails_as_unreadable"),
    "only-a-bare-fence-counts": (   # "no block" read as "no scope" unless the file opens with ---
        [(CHECKER, "            census[\"unreadable\"].append((p.name, \"no closed frontmatter block\"))\n",
          "            if p.read_bytes().startswith(b\"---\"):\n"
          "                census[\"unreadable\"].append((p.name, \"no closed frontmatter block\"))\n")],
        UNREAD + "test_a_byte_order_mark_before_the_fence_fails_as_unreadable",
        UNREAD + "test_an_unterminated_block_fails_as_unreadable"),
    "too-long-reads-clean": (
        [(CHECKER, "            census[\"unreadable\"].append((p.name, \"frontmatter still open at the reader's ceiling\"))\n",
          "            pass\n")],
        UNREAD + "test_a_block_open_at_the_ceiling_fails_as_unreadable",
        UNREAD + "test_an_unterminated_block_fails_as_unreadable"),
    "unopenable-reads-clean": (
        [(CHECKER, "                census[\"unreadable\"].append((p.name, f\"cannot be read ({exc.__class__.__name__})\"))\n",
          "                pass\n")],
        UNREAD + "test_a_file_that_cannot_be_read_is_unreadable",
        UNREAD + "test_an_unterminated_block_fails_as_unreadable"),
    "reader-from-the-checkers-studio": (  # the checker's own Studio vouches for a box that lacks it
        [(CHECKER, "    path = root / \"vault\" / \"tools\" / \"lib\" / \"governed_path.py\"\n",
          "    path = Path(__file__).resolve().parents[2] / \"vault\" / \"tools\" / \"lib\" / \"governed_path.py\"\n")],
        UNREAD + "test_a_box_without_the_reader_cannot_pass",
        SCOPE + "test_a_clean_box_passes"),
    "absent-reader-passes": (
        [(CHECKER, "            \"no private/reference-only scope leaked into vault/files\", False,\n",
          "            \"no private/reference-only scope leaked into vault/files\", True,\n")],
        UNREAD + "test_a_box_without_the_reader_cannot_pass",
        SCOPE + "test_a_clean_box_passes"),
    "any-reader-accepted": (        # a reader without the named error vouches for a box
        [(CHECKER, "              and isinstance(named, type) and issubclass(named, Exception))\n",
          "              or True)\n")],
        UNREAD + "test_a_reader_without_the_named_error_cannot_pass",
        SCOPE + "test_a_clean_box_passes"),
    "reference-scope-not-private": (  # the stale tuple: reference-only, which no record carries
        [(CHECKER, 'PRIVATE_SCOPES = PRIVATE_SPELLINGS + ("argo-reference", "reference-only")\n',
          'PRIVATE_SCOPES = PRIVATE_SPELLINGS + ("reference-only",)\n')],
        SCOPE + "test_a_reference_scope_is_a_leak",
        SCOPE + "test_a_private_scope_near_the_top_fails_too"),
    "private-word-in-unread-unnamed": (  # `!!str argo-private` reads only unreadable
        [(CHECKER, "            scope for raw in unread for scope in PRIVATE_SCOPES\n",
          "            scope for raw in () for scope in PRIVATE_SCOPES\n")],
        SCOPE + "test_a_private_word_inside_an_unreadable_value_is_a_leak",
        UNREAD + "test_a_scope_value_that_is_not_one_word_fails_as_unreadable"),
    "reader-load-failure-unnamed": (  # three reader states collapse to one
        [(CHECKER, '        return None, f"present and failed to load ({type(exc).__name__}: {exc})"[:300]\n',
          '        return None, "absent"\n')],
        UNREAD + "test_a_reader_that_fails_to_load_is_named",
        UNREAD + "test_a_box_without_the_reader_cannot_pass"),
    "reader-imports-a-studio-module": (  # the box reader stops loading on the stdlib alone
        [("vault/tools/lib/governed_path.py", "import json\n",
          "import json\nfrom lib import segment  # a Studio import the box reader must never take\n")],
        UNREAD + "test_the_box_reader_loads_with_the_standard_library_alone",
        UNREAD + "test_a_box_without_the_reader_cannot_pass"),
    "bytecode-written": (           # the observer leaves the reader's bytecode in the box
        [(CHECKER, "    sys.dont_write_bytecode = True\n", "    pass\n")],
        QUIET + "test_loading_the_reader_leaves_no_bytecode",
        SCOPE + "test_a_clean_box_passes"),

    # ── argus-a203's gate, What to Do 9: the loose comparisons, each pinned ──────────────
    "startswith-ship": (            # `ship-private` and `shipyard` read as ship
        [(CHECKER, '        elif any(word != "ship" for word in words):\n',
          '        elif any(not word.startswith("ship") for word in words):\n')],
        EXACT + "test_words_that_contain_ship_fail_as_not_ship",
        T + "OnlyShipEntriesPass.test_a_scope_less_entry_fails_as_not_ship"),
    "substring-ship": (             # `do-not-ship` reads as ship
        [(CHECKER, '        elif any(word != "ship" for word in words):\n',
          '        elif any("ship" not in word for word in words):\n')],
        EXACT + "test_words_that_contain_ship_fail_as_not_ship",
        T + "OnlyShipEntriesPass.test_a_scope_less_entry_fails_as_not_ship"),
    "in-the-string-ship": (         # `hip` reads as ship: a str where a tuple was meant
        [(CHECKER, '        elif any(word != "ship" for word in words):\n',
          '        elif any(word not in "ship" for word in words):\n')],
        EXACT + "test_words_that_contain_ship_fail_as_not_ship",
        T + "OnlyShipEntriesPass.test_a_scope_less_entry_fails_as_not_ship"),
    "casefold-ship": (              # `Ship` reads as ship
        [(CHECKER, '        elif any(word != "ship" for word in words):\n',
          '        elif any(word.lower() != "ship" for word in words):\n')],
        EXACT + "test_words_that_contain_ship_fail_as_not_ship",
        T + "OnlyShipEntriesPass.test_a_scope_less_entry_fails_as_not_ship"),
    "last-scope-line-only": (       # YAML's rule alone: a private key before ship goes unread
        [(CHECKER, "    for m in _SCOPE_KEY.finditer(block):\n",
          "    for m in list(_SCOPE_KEY.finditer(block))[-1:]:\n")],
        EXACT + "test_a_private_key_before_ship_fails",
        SCOPE + "test_a_second_scope_line_that_is_private_fails"),
    "continuation-ignored": (       # `ship` over an indented `  later` reads as ship
        [(CHECKER, "        if _continues(block, m.end()):\n", "        if False:\n")],
        EXACT + "test_a_value_continued_on_the_next_line_is_unreadable",
        EXACT + "test_an_indented_comment_after_the_scope_does_not_continue_it"),
    "continuation-swallows-comments": (  # an indented comment makes `ship` unreadable
        [(CHECKER, '            return bool(re.match(r"[ \\t]+[^ \\t#]", line))\n',
          '            return bool(re.match(r"[ \\t]+\\S", line))\n')],
        EXACT + "test_an_indented_comment_after_the_scope_does_not_continue_it",
        EXACT + "test_a_value_continued_on_the_next_line_is_unreadable"),

    # ── What to Do 6: the whole box, and the genesis pair ────────────────────────────────
    "sweep-removed": (              # check 6 reads vault/files only, as it did
        # The empty sweep has the sweep's whole shape (f015e126ac0f added its mint companion
        # keys), so the mutated check fails by assertion, not by a KeyError.
        [(CHECKER, "        sweep = private_scope_sweep(root, reader)\n",
          '        sweep = {"private": [], "unreadable": [], "examined": 0, "companions": [], '
          '"no_companion": ""}\n')],
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path",
        SCOPE + "test_a_clean_box_passes"),
    "sweep-skips-unterminated": (   # a private record that lost its fence is not a record
        [(CHECKER, '    return "\\n".join(lines[1:])\n', "    return None\n")],
        SWEEP + "test_an_unterminated_private_record_fails",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "sweep-case-sensitive": (       # an entry named .MD goes unread
        [(CHECKER, "        suffix = path.suffix.lower()\n", "        suffix = path.suffix\n")],
        SWEEP + "test_a_suffix_the_allowlist_does_not_glob_is_swept",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "sweep-reads-prose": (          # a file with no frontmatter is read as a record
        [(CHECKER, '    if lines[0].rstrip() != "---":\n        return None\n',
          "    if False:\n        return None\n")],
        SWEEP + "test_reference_use_and_prose_outside_vault_files_pass",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "sweep-fails-reference-use": (  # argo-reference outside vault/files refuses the release
        [(CHECKER, '        named = [word for word in stated if word in PRIVATE_SPELLINGS] + [\n',
          '        named = [word for word in stated if word in PRIVATE_SPELLINGS + ("argo-reference",)] + [\n')],
        SWEEP + "test_reference_use_and_prose_outside_vault_files_pass",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "genesis-exemption-removed": (  # L1 after first boot fails the pair genesis writes
        [(CHECKER, "        elif not words and _genesis_record(block):\n", "        elif False:\n")],
        GENESIS + "test_the_genesis_pair_passes_and_is_named",
        GENESIS + "test_a_scope_less_record_that_is_not_genesis_still_fails"),
    "genesis-by-author-stamp": (    # any scope-less record stamped genesis-bootstrap passes
        [(CHECKER, "    return any(all(fields.get(key) == value for key, value in shape.items())\n",
          '    return any(fields.get("created_by") == shape["created_by"]\n')],
        GENESIS + "test_a_scope_less_record_that_is_not_genesis_still_fails",
        GENESIS + "test_the_genesis_pair_passes_and_is_named"),
    "genesis-before-scope": (       # the exemption is checked before the stated scope
        [(CHECKER, "        if private:\n            census[\"private\"].append((p.name, private[0]))\n",
          "        if _genesis_record(block):\n            census[\"genesis\"].append(p.name)\n"
          "        elif private:\n            census[\"private\"].append((p.name, private[0]))\n")],
        GENESIS + "test_a_genesis_shaped_record_that_states_a_scope_is_read_as_one",
        GENESIS + "test_the_genesis_pair_passes_and_is_named"),

    # ── What to Do 5: the build refuses a packed private record, read at source ─────────
    "copy-file-notes-nothing": (    # the chokepoint copies without reading the source's scope
        [(BUILDER, "    SHIP_CENSUS.copied(dst, source_rel, decision.verdict)\n"
                   "    _note_packed_scope(src, dst, source_rel, root)\n",
          "    SHIP_CENSUS.copied(dst, source_rel, decision.verdict)\n")],
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name",
        PACKED + "test_an_unarmed_build_says_the_refusal_did_not_run"),
    "step-10-skips-refusal": (      # the refusal exists and nothing in the build calls it
        [(BUILDER, "    refuse_private_records_packed(build_dir)\n"
                   "    print('Step 10 — Sanitize the Studio Identity')\n",
          "    print('Step 10 — Sanitize the Studio Identity')\n")],
        PACKED + "test_step_10_runs_the_refusal_before_it_rewrites_anything",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "first-key-only-at-build": (    # the index's rule: ship then argo-private packs as ship
        [(BUILDER, "    return scopes\n", "    return scopes[:1]\n")],
        PACKED + "test_ship_then_private_refuses",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "line-reader-at-build": (       # the build shares the harness's line reader and its blind spots
        [(BUILDER, "        document = yaml.compose(block)\n", "        document = None\n")],
        PACKED + "test_every_key_spelling_yaml_reads_is_read",
        PACKED + "test_ship_then_private_refuses"),
    "unterminated-is-no-record-at-build": (
        [(BUILDER, "    return '\\n'.join(lines[1:])\n", "    return None\n")],
        PACKED + "test_an_unterminated_private_record_refuses",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "unreadable-passes-at-build": (
        [(BUILDER, "        elif why:\n", "        elif False:\n")],
        PACKED + "test_a_block_open_at_the_reader_ceiling_refuses_as_unreadable",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "removed-copy-counted": (       # a record a later step removed still refuses the build
        [(BUILDER, "        if not (DRY_RUN or os.path.exists(dst)):\n", "        if False:\n")],
        PACKED + "test_a_record_removed_before_step_10_does_not_ship_and_is_not_counted",
        PACKED + "test_ship_records_and_prose_pass"),
    "dry-run-judges-nothing": (     # a dry run copies nothing, so it reads a clean empty box
        [(BUILDER, "        if not (DRY_RUN or os.path.exists(dst)):\n",
          "        if not os.path.exists(dst):\n")],
        PACKED + "test_a_dry_run_judges_what_it_would_pack",
        PACKED + "test_a_record_removed_before_step_10_does_not_ship_and_is_not_counted"),
    "outside-copies-pass": (        # a recorded copy outside the box is judged as if inside it
        [(BUILDER, "        if rel.startswith('..'):\n", "        if False:\n")],
        PACKED + "test_a_copy_recorded_outside_this_box_refuses",
        PACKED + "test_ship_records_and_prose_pass"),
    "last-key-only-at-build": (     # YAML's rule alone (a safe_load rewrite): private then ship packs
        [(BUILDER, "    return scopes\n", "    return scopes[-1:]\n")],
        PACKED + "test_private_then_ship_refuses",
        PACKED + "test_ship_then_private_refuses"),
    "reference-warning-dropped": (  # argo-reference outside vault/files ships unnamed
        [(BUILDER, "    for rel in reference:\n", "    for rel in ():\n")],
        PACKED + "test_reference_use_outside_vault_files_warns_by_name_and_ships",
        PACKED + "test_ship_records_and_prose_pass"),
    "unarmed-silent": (             # a refusal that cannot run says nothing
        [(BUILDER, "    if PACKED_SCOPES is None:\n        print(",
          "    if PACKED_SCOPES is None:\n        return\n    if False:\n        print(")],
        PACKED + "test_an_unarmed_build_says_the_refusal_did_not_run",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),

    # ── What to Do 8: the strip refuses two scope keys ───────────────────────────────────
    "strip-erases-second-key": (
        [(BUILDER, "                two_scope_keys.append(os.path.relpath(path, build_dir).replace(os.sep, '/'))\n"
                   "                continue\n", "                pass\n")],
        STRIP + "test_ship_then_reference_refuses_instead_of_erasing_the_second_key",
        STRIP + "test_one_reference_key_is_still_stripped"),
    "two-key-refusal-vault-files-only": (  # the refusal kept to vault/files; the strip erases elsewhere
        [(BUILDER, "                two_scope_keys.append(os.path.relpath(path, build_dir).replace(os.sep, '/'))\n"
                   "                continue\n",
          "                if os.path.relpath(path, build_dir).startswith('vault/files/'):\n"
          "                    two_scope_keys.append(os.path.relpath(path, build_dir).replace(os.sep, '/'))\n"
          "                    continue\n")],
        STRIP + "test_ship_then_reference_refuses_instead_of_erasing_the_second_key",
        STRIP + "test_one_reference_key_is_still_stripped"),

    # ── sa.skeptic 225's partial regressions, each pinned ────────────────────────────────
    "sweep-unread-reads-clean": (   # outside vault/files a scope value it cannot read passes
        [(CHECKER, '            sweep["unreadable"].append(\n'
                   '                (rel, f"an extraction_scope value that is not one word ({unread[0][:40]!r})"))\n',
          "            pass\n")],
        SWEEP + "test_a_scope_value_it_cannot_read_fails_outside_vault_files_too",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "genesis-shape-loses-slug": (   # the inbox shape stops checking its slug
        [(CHECKER, '    {"created_by": "genesis-bootstrap", "type": "project", "slug": "01-studio-inbox"},\n',
          '    {"created_by": "genesis-bootstrap", "type": "project"},\n')],
        GENESIS + "test_a_scope_less_record_that_is_not_genesis_still_fails",
        GENESIS + "test_the_genesis_pair_passes_and_is_named"),

    # ── argus-a203's round 2 (R2-1 to R2-8), each mechanism pinned ───────────────────────
    "allowance-ignored": (          # R2-1: the named paths refuse like any other
        [(BUILDER, "        if hit is not None and rel in PACKED_PRIVATE_ALLOWED:\n", "        if False:\n")],
        PACKED + "test_the_named_allowance_passes_its_paths_loud_and_nothing_else",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "allowance-silent": (           # R2-1: an allowed path passes without a word
        [(BUILDER, "    for rel in allowed:\n", "    for rel in ():\n")],
        PACKED + "test_the_named_allowance_passes_its_paths_loud_and_nothing_else",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "allowance-never-expires": (    # R2-1: the allowance outlives its release
        [(FOLDER, '    if last.get("release_commit") != allowance["release_commit"]:\n', "    if False:\n")],
        RELEASE + "test_the_allowance_applies_only_while_its_commit_is_the_last_shipped",
        RELEASE + "test_the_named_allowance_is_its_paths_at_one_commit"),
    "allowance-any-commit": (       # R2-1: any build meets the allowance, not only its commit's
        [(FOLDER, '    if commit != allowance["release_commit"]:\n        return frozenset(), ""\n', "")],
        RELEASE + "test_the_allowance_applies_only_while_its_commit_is_the_last_shipped",
        RELEASE + "test_the_named_allowance_is_its_paths_at_one_commit"),
    "docstring-unread-at-build": (  # R2-2: a tool's docstring frontmatter packs unread
        [(BUILDER, "_RECORD_SUFFIXES = ('.md', '.markdown', '.py')\n",
          "_RECORD_SUFFIXES = ('.md', '.markdown')\n")],
        PACKED + "test_a_tools_docstring_frontmatter_is_read",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "docstring-unswept": (          # R2-2: the sweep reads no tool's docstring frontmatter
        [(CHECKER, '_SWEPT_SUFFIXES = (".md", ".markdown", ".py")\n',
          '_SWEPT_SUFFIXES = (".md", ".markdown")\n')],
        ROUND2 + "test_a_tools_docstring_frontmatter_is_swept",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "bare-exit-refusal": (          # R2-3: Step 10.0 exits without the stop's shape
        [(BUILDER, "        raise BuildStop('no-private-record-packed', (private + unreadable)[0].split(' (')[0],\n",
          "        raise SystemExit(1) or BuildStop('no-private-record-packed', (private + unreadable)[0].split(' (')[0],\n")],
        PACKED + "test_the_refusal_carries_the_release_folders_stop_shape",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "folder-records-only-its-own-stops": (  # R2-3: the builder's stop is printed, never written
        [(FOLDER, "    except SystemExit as stop:\n", "    except Stop as stop:\n")],
        RELEASE + "test_a_builder_stop_is_recorded_like_the_folders_own",
        RELEASE + "test_the_named_allowance_is_its_paths_at_one_commit"),
    "early-stop-keeps-stale-outputs": (  # R2-3: an earlier run's zip beside this run's stop
        [(FOLDER, "        if not prepared:\n            prepare_folder(folder)\n", "")],
        RELEASE + "test_a_builder_stop_is_recorded_like_the_folders_own",
        RELEASE + "test_the_named_allowance_is_its_paths_at_one_commit"),
    "strict-fence-at-build": (      # R2-4: a BOM or a trailing blank hides a record from the build
        [(BUILDER, "    lines = text.lstrip(_BOM).split('\\n')\n    if lines[0].rstrip() != '---':\n",
          "    lines = text.split('\\n')\n    if lines[0] != '---':\n")],
        PACKED + "test_a_loose_fence_does_not_hide_a_record",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "strict-fence-in-sweep": (      # R2-4: the same, in the sweep
        [(CHECKER, '    lines = text.lstrip(_BOM).split("\\n")\n    if lines[0].rstrip() != "---":\n',
          '    lines = text.split("\\n")\n    if lines[0] != "---":\n')],
        ROUND2 + "test_a_loose_fence_outside_vault_files_is_a_record",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "symlink-judged-by-name": (     # R2-5: a link named anything packs a private record unread
        [(BUILDER, "    real = os.path.realpath(src)\n", "    real = str(src)\n")],
        PACKED + "test_a_symlink_is_judged_by_what_it_points_at",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "merge-key-unfollowed": (       # R2-6: `<<: *a` carries the scope past the build
        [(BUILDER, "        if isinstance(key, yaml.ScalarNode) and key.tag == _YAML_MERGE:\n", "        if False:\n")],
        PACKED + "test_a_merge_key_carrying_the_scope_is_followed",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "merge-key-clean-in-sweep": (   # R2-6: the same, in both of check 6's readers
        [(CHECKER, "    if _MERGE_KEY.search(block):\n", "    if False:\n")],
        ROUND2 + "test_a_merge_key_is_never_clean",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "aliased-box-is-outside": (     # R2-7: /tmp and /private/tmp read as two directories
        [(BUILDER, "        rel = os.path.relpath(os.path.realpath(dst), box).replace(os.sep, '/')\n",
          "        rel = os.path.relpath(dst, build_dir).replace(os.sep, '/')\n")],
        PACKED + "test_the_box_reached_through_a_symlink_is_the_same_box",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    # R2-8: lens 1's surviving hand mutations, one control each (the `startswith('.')` skip
    # has none here: the outside branch now refuses, so that regression fails closed)
    "private-word-equality": (
        [(BUILDER, "        hit = next((scope for scope in scopes if _PRIVATE_SCOPE_WORD.search(scope)), None)\n",
          "        hit = next((scope for scope in scopes if scope == 'argo-private'), None)\n")],
        PACKED + "test_each_hand_mutation_the_lens_found_is_pinned",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "non-scalar-dropped": (
        [(BUILDER, "                          else yaml.serialize(value).strip())\n",
          "                          else '')\n")],
        PACKED + "test_each_hand_mutation_the_lens_found_is_pinned",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "markdown-unread-at-build": (
        [(BUILDER, "_RECORD_SUFFIXES = ('.md', '.markdown', '.py')\n", "_RECORD_SUFFIXES = ('.md', '.py')\n")],
        PACKED + "test_each_hand_mutation_the_lens_found_is_pinned",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "line-fallback-removed": (
        [(BUILDER, "    return [match.group(2).strip() for match in _SCOPE_LINE.finditer(block)], None\n",
          "    return [], None\n")],
        PACKED + "test_each_hand_mutation_the_lens_found_is_pinned",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "generated-copy-unnoted": (
        [(BUILDER, "        SHIP_CENSUS.copied(dst, source_rel, _V_GENERATED, verdict_exempt)\n"
                   "        _note_packed_scope(src, dst, source_rel, root)\n",
          "        SHIP_CENSUS.copied(dst, source_rel, _V_GENERATED, verdict_exempt)\n")],
        PACKED + "test_each_hand_mutation_the_lens_found_is_pinned",
        PACKED + "test_a_private_fixture_under_vault_tools_refuses_the_build_by_name"),
    "sweep-ceiling-skipped": (
        [(CHECKER, '                sweep["unreadable"].append((rel, "frontmatter still open at the reader\'s ceiling"))\n',
          "                pass\n")],
        ROUND2 + "test_each_hand_mutation_the_lens_found_is_pinned",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "sweep-unopenable-skipped": (
        [(CHECKER, '                sweep["unreadable"].append((rel, f"cannot be read ({exc.__class__.__name__})"))\n',
          "                pass\n")],
        ROUND2 + "test_an_unopenable_file_outside_vault_files_is_unreadable",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "markdown-unswept": (
        [(CHECKER, '_SWEPT_SUFFIXES = (".md", ".markdown", ".py")\n', '_SWEPT_SUFFIXES = (".md", ".py")\n')],
        ROUND2 + "test_each_hand_mutation_the_lens_found_is_pinned",
        SWEEP + "test_a_private_fixture_under_vault_tools_fails_by_path"),
    "genesis-before-unread": (
        [(CHECKER, "        elif unread:\n",
          "        elif _genesis_record(block):\n            census[\"genesis\"].append(p.name)\n"
          "        elif unread:\n")],
        ROUND2 + "test_a_genesis_shaped_record_with_an_unreadable_scope_is_unreadable",
        GENESIS + "test_the_genesis_pair_passes_and_is_named"),

    # ── Round 3: the re-gate's lens A (one reader for tool frontmatter) and lens B ─────────
    "tool-reader-strict-at-build": (    # a second parser: the quotes alone on the opening line
        [(BUILDER, "    block = _tool_frontmatter.tool_frontmatter(text)\n",
          "    block = _tool_frontmatter.tool_frontmatter(text) if '\"\"\"\\n---' in text[:300] else None\n")],
        PACKED + "test_every_tool_docstring_shape_is_read_through_the_one_reader",
        PACKED + "test_a_tools_docstring_frontmatter_is_read"),
    "tool-reader-strict-in-sweep": (
        [(CHECKER, "    block = tool_reader.tool_frontmatter(text)\n",
          "    block = tool_reader.tool_frontmatter(text) if '\"\"\"\\n---' in text[:300] else None\n")],
        ROUND2 + "test_every_tool_docstring_shape_is_swept_through_the_boxs_reader",
        ROUND2 + "test_a_tools_docstring_frontmatter_is_swept"),
    "unclosed-tool-frontmatter-clean-at-build": (   # a fence that never closes, read as no record
        [(BUILDER, "        return None, 'frontmatter opens in the module docstring and never closes'\n",
          "        return None, None\n")],
        PACKED + "test_every_tool_docstring_shape_is_read_through_the_one_reader",
        PACKED + "test_a_tools_docstring_frontmatter_is_read"),
    "unclosed-tool-frontmatter-clean-in-sweep": (
        [(CHECKER, '        return None, "frontmatter opens in the module docstring and never closes"\n',
          "        return None, None\n")],
        ROUND2 + "test_every_tool_docstring_shape_is_swept_through_the_boxs_reader",
        ROUND2 + "test_a_tools_docstring_frontmatter_is_swept"),
    "tool-reader-absent-unnamed": (     # check 6 does not say it cannot verify
        [(CHECKER, "    elif tool_reader is None:\n", "    elif False:\n")],
        ROUND2 + "test_a_box_without_its_tool_reader_cannot_be_verified",
        ROUND2 + "test_a_tools_docstring_frontmatter_is_swept"),
    "allowance-by-basename": (          # lens B: an allowed NAME packed anywhere passes
        [(BUILDER, "        if hit is not None and rel in PACKED_PRIVATE_ALLOWED:\n",
          "        if hit is not None and Path(rel).name in {Path(p).name for p in PACKED_PRIVATE_ALLOWED}:\n")],
        PACKED + "test_an_allowance_is_its_exact_paths_not_their_names",
        PACKED + "test_the_named_allowance_passes_its_paths_loud_and_nothing_else"),
    "allowance-when-unresolvable": (    # lens B: paths granted when nothing shipped resolves
        [(FOLDER, "({getattr(exc, 'cure', exc)})\")\n        return frozenset(), \"\"\n",
          "({getattr(exc, 'cure', exc)})\")\n        return frozenset(allowance[\"paths\"]), \"unresolvable\"\n")],
        RELEASE + "test_an_unresolvable_last_shipped_release_allows_nothing",
        RELEASE + "test_the_allowance_applies_only_while_its_commit_is_the_last_shipped"),
    "allowance-commit-prefix": (        # lens B: the commit compared by its 7-hex prefix
        [(FOLDER, '    if commit != allowance["release_commit"]:\n',
          '    if commit[:7] != allowance["release_commit"][:7]:\n')],
        RELEASE + "test_the_commit_is_compared_whole_not_by_prefix",
        RELEASE + "test_the_named_allowance_is_its_paths_at_one_commit"),
}


def _stage(work: Path) -> Path:
    """The staged root's vault/tools: what the two test modules reach. The checker is loaded
    by path from the root and copies the box reader into each fixture box; the genesis tests
    run the real `_mint_genesis_pair`; the build tests load tropo-build-release.py, which
    imports vault/tools/lib and .tropo/scripts/lib, and Step 10 reads the list and task
    capsules for its mint registry. So vault/tools is staged whole, without its tests."""
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(TOOLS, tools, symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "tests"))
    (tools / "tests").mkdir()
    shutil.copy2(TOOLS / "tests" / "__init__.py", tools / "tests" / "__init__.py")
    for module in (MODULE, BUILD_MODULE):
        shutil.copy2(TOOLS / "tests" / f"{module}.py", tools / "tests" / f"{module}.py")
    shutil.copytree(ROOT / ".tropo" / "scripts", studio / ".tropo" / "scripts", symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("list", "task"):
        for rel in (f"vault/capsules/tropo-{name}.capsule.md",
                    f"vault/capsules/templates/{name}.template.md"):
            (studio / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, studio / rel)
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done: subprocess.CompletedProcess | None) -> int:
    """0 passed, 1 failed BY ASSERTION, 2 anything else (an error, a timeout, zero tests,
    or a skip: a skipped method proves nothing either way)."""
    if done is None:
        return 2
    lines = done.stderr.splitlines()
    ran = [line for line in lines if line.startswith("Ran ")]
    if not ran or ran[-1].startswith("Ran 0 "):
        return 2
    if done.returncode == 0:
        ok = [line for line in lines if line.startswith("OK")]
        return 2 if ok and "skipped=" in ok[-1] else 0
    summary = [line for line in lines if line.startswith("FAILED (")]
    if summary and "failures=" in summary[-1] and "errors=" not in summary[-1]:
        return 1
    return 2


def _runner_lines(done: subprocess.CompletedProcess | None) -> list:
    """The child runner's own count and verdict lines, for tropo-verify to read."""
    if done is None:
        return ["(the run timed out)"]
    return [line for line in done.stderr.splitlines()
            if line.startswith(("Ran ", "OK", "FAILED (", "AssertionError"))]


def _apply(tools: Path, name: str) -> tuple:
    """(originals {path: text}, error or None). Every edit's anchor must match exactly once."""
    root = tools.parents[1]
    originals: dict = {}
    for rel, old, new in MUTATIONS[name][0]:
        path = root / rel
        text = path.read_text(encoding="utf-8")   # a second edit to one file reads the first's result
        originals.setdefault(path, text)          # the restore keeps the file as it was staged
        if text.count(old) != 1:
            _restore(originals)
            return {}, f"an anchor of {name!r} appears {text.count(old)} times in {rel}, not once"
        path.write_text(text.replace(old, new), encoding="utf-8")
    return originals, None


def _restore(originals: dict) -> None:
    for path, text in originals.items():
        path.write_text(text, encoding="utf-8")


def one(name: str, test: str) -> int:
    if name not in MUTATIONS:
        print(f"CONTROL REFUSED: unknown mutation {name!r}; known: {', '.join(MUTATIONS)}")
        return 2
    if test.count(".") < 3:
        print(f"CONTROL REFUSED: name one test METHOD (tests.MODULE.CLASS.METHOD), not {test!r}")
        return 2
    with tempfile.TemporaryDirectory(prefix="mutate-f0156dcd2699-") as tmp:
        tools = _stage(Path(tmp))
        baseline = _run(tools, test)
        if _verdict(baseline) != 0:
            print(f"CONTROL REFUSED: the unmutated {test} is not green, so a red under the "
                  f"mutation would prove nothing")
            print("\n".join(_runner_lines(baseline)))
            return 2
        _originals, broken = _apply(tools, name)
        if broken:
            print(f"CONTROL DID NOT APPLY: {broken}")
            return 2
        edits = MUTATIONS[name][0]
        print(f"CONTROL APPLIED: {name} ({len(edits)} edit(s) in "
              f"{', '.join(sorted({rel for rel, _o, _n in edits}))})")
        done = _run(tools, test)
        verdict = _verdict(done)
    print("\n".join(_runner_lines(done)))
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed (MISSED)", "FAILED by assertion (caught)",
                                                     "ERROR")[verdict])
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f0156dcd2699-") as tmp:
        tools = _stage(Path(tmp))
        for name, (edits, test, pair) in MUTATIONS.items():
            baselines = {method: _verdict(_run(tools, method)) for method in (test, pair) if method}
            if any(verdict != 0 for verdict in baselines.values()):
                print(f"UNMUTATED NOT GREEN  {name}: {baselines}; a red would prove nothing")
                missed += 1
                continue
            originals, broken = _apply(tools, name)
            if broken:
                print(f"BROKEN MUTATION   {broken}")
                missed += 1
                continue
            try:
                done = _run(tools, test)
                verdict = _verdict(done)
                pair_verdict = _verdict(_run(tools, pair)) if pair else 0
            finally:
                _restore(originals)
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}"
                  + (f"  (pair {pair.rsplit('.', 1)[-1]})" if pair else ""))
            if verdict == 2 and done is not None:
                print(done.stderr[-1500:])
    print(f"mutations missed: {missed} of {len(MUTATIONS)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--mutation")
    parser.add_argument("--test")
    args = parser.parse_args()
    if args.list:
        for name, (edits, test, pair) in MUTATIONS.items():
            print(f"{name:34} {test.rsplit('.', 2)[-2]}.{test.rsplit('.', 1)[-1]}")
        return 0
    if args.all:
        return every()
    if args.mutation and args.test:
        return one(args.mutation, args.test)
    parser.error("give --all, --list, or --mutation NAME --test tests.MODULE.CLASS.METHOD")


if __name__ == "__main__":
    sys.exit(main())
