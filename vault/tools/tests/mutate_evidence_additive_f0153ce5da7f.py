#!/usr/bin/env python3
"""f0153ce5da7f: the mutation harness for the additive reader flags and the filing uid lines.

Each mutation is a slip a person could make in the code the new tests guard. The harness copies the tools, capsules and
tests into a throwaway Studio, applies ONE named mutation there (one or two edits), runs the test that must turn red and
a pair that must stay green, and restores. The real tree is never edited.

    python3 -B tests/mutate_evidence_additive_f0153ce5da7f.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red BY ASSERTION and leave
        its pair green; exit 0 only then. A red by error, a timeout, zero tests, a skip, or an anchor that does not
        match exactly once is never caught.

Run from vault/tools.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
E = "tests.test_evidence_additive_f0153ce5da7f."
CITE = E + "CiteLines."
TYPE = E + "EdgesType."
MORE = E + "EdgesMore."
F = "tests.test_project_inbox_source_uids_f0153ce5da7f.FilingPrintsTheUid."
M = "tests.test_project_inbox_source_uids_f0153ce5da7f.TheMovePassFilesAreSourcesToo."

EVID, INBOX, MOVE = "tropo-evidence.py", "lib/project_inbox.py", "lib/pair_move.py"
UID_LOOP = "        for name in created:\n            if name in created_uids:\n"
UID_FORMAT = 'receipt += f"\\n  Source uid: {created_uids[name]} filed  {name}"\n'
MOVE_LOOP = ('        for name, uid, label in minted:\n'
             '            receipt += f"\\n  Source uid: {uid} {label}  {name}"\n')
FILED_LINE = '            receipt += "\\n  Filed locally (uncommitted): " + ", ".join(created)\n'

# name -> (edits [(file under vault/tools, anchor, replacement), ...], the test it must turn red, its pair)
MUTATIONS = {
    "lines-printed-without-the-flag": (        # someone makes --lines the default
        [(EVID, '    if getattr(args, "lines", False):\n', "    if True:\n")],
        CITE + "test_control_without_the_flag_nothing_is_printed_and_nothing_changed",
        CITE + "test_the_flag_prints_the_same_numbered_lines_read_prints"),
    "cited-line-printed-uncut": (               # Argus's mutation: the 1,400-character cut is not applied to --lines
        [(EVID, '        out["lines"] = [{"line": n, "text": source.lines[n - 1][:READ_CUT]} for n in range(start, shown + 1)]\n',
          '        out["lines"] = [{"line": n, "text": source.lines[n - 1]} for n in range(start, shown + 1)]\n')],
        CITE + "test_a_line_longer_than_the_cut_prints_cut_like_read_and_hashes_to_the_slice_hash",
        CITE + "test_the_flag_prints_the_same_numbered_lines_read_prints"),
    "the-65-line-cap-forgotten": (             # the span is printed whole, as cite once verified it whole
        [(EVID, "        shown = min(end, start + READ_MAX - 1)\n", "        shown = end\n")],
        CITE + "test_a_span_over_65_lines_prints_the_first_65_says_how_many_more_and_hashes_all_of_it",
        CITE + "test_the_flag_prints_the_same_numbered_lines_read_prints"),
    "lines-for-a-source-the-viewer-may-not-read": (   # someone makes --lines still answer when the source refuses
        [(EVID,
          "    source = route.source(args.uid, row)\n    if end > len(source.lines):\n        raise Refusal(\"bad-span\","
          " f\"the readable text has {len(source.lines)} lines; the span ends after it. \"\n",
          "    try:\n        source = route.source(args.uid, row)\n    except Refusal:\n"
          "        if not getattr(args, \"lines\", False):\n            raise\n"
          "        own = route.own_file(args.uid, row)\n"
          "        return {\"uid\": args.uid, \"title\": row.get(\"title\"), \"source_kind\": \"markdown\","
          " \"coordinates\": \"file lines\", \"start\": start, \"end\": end, \"source_hash\": \"\","
          " \"extraction_hash\": None, \"slice_sha256\": \"\", \"original\": None, \"link\": None,"
          " \"lines\": [{\"line\": n, \"text\": t} for n, t in enumerate(own.read_text().splitlines(), 1)"
          " if start <= n <= end]}\n"
          "    if end > len(source.lines):\n        raise Refusal(\"bad-span\","
          " f\"the readable text has {len(source.lines)} lines; the span ends after it. \"\n")],
        CITE + "test_a_source_the_viewer_may_not_read_prints_no_line_even_when_it_may_see_the_record",
        CITE + "test_the_flag_prints_the_same_numbered_lines_read_prints"),
    "type-flag-accepted-and-ignored": (        # the filter never applies
        [(EVID, '            if kind is not None and str(rows[other].get("type") or "") != kind:\n',
          "            if False:\n")],
        TYPE + "test_a_type_keeps_only_that_type_in_the_unfiltered_order",
        TYPE + "test_control_without_the_flag_the_rows_are_the_pinned_ones"),
    "more-counts-rows-the-viewer-cannot-see": (    # the count taken before the viewer filter
        [(EVID, '            "more": max(0, len(ordered) - MAX_EDGES)}\n',
          '            "more": max(0, len(neighbours) - MAX_EDGES)}\n')],
        MORE + "test_the_count_never_includes_a_row_the_viewer_may_not_see",
        MORE + "test_json_says_how_many_rows_the_cap_left_out"),
    "text-mode-starts-saying-more": (          # the silent cap stops being silent in text
        [(EVID, '        if not payload["rows"]:\n            out.append("(no matches)")\n'
                '        return "\\n".join(out) + "\\n"\n',
          '        if not payload["rows"]:\n            out.append("(no matches)")\n'
          '        if payload.get("more"):\n            out.append(f"{payload[\'more\']} more rows")\n'
          '        return "\\n".join(out) + "\\n"\n')],
        MORE + "test_control_text_mode_is_unchanged_and_stays_silent_about_the_cap",
        MORE + "test_json_says_how_many_rows_the_cap_left_out"),
    "uid-lines-also-for-files-already-governed": (  # the line names a file an earlier pass filed
        [(INBOX, '            if name in new_files:\n                created_uids[name] = entry["uid"]\n',
          '            created_uids[name] = entry["uid"]\n'),
         (INBOX, UID_LOOP, "        for name in [*created, *already]:\n            if name in created_uids:\n")],
        F + "test_a_file_already_governed_is_not_named_again_when_a_new_one_arrives",
        F + "test_a_filed_file_gets_one_line_naming_its_uid_and_kind"),
    "an-empty-uid-line-always-printed": (      # a pass that files nothing still ends with the line
        [(INBOX, "        return receipt\n", '        receipt += "\\n  Source uid: (none)"\n        return receipt\n')],
        F + "test_control_a_pass_that_files_nothing_prints_no_uid_line",
        # The pair strips every Source uid line before it compares the pinned ones, so a stray line cannot redden it.
        F + "test_control_the_pinned_lines_are_exactly_what_they_were"),
    "uid-appended-to-the-pinned-line": (       # a person edits the pinned line instead of adding one
        [(INBOX, FILED_LINE,
          '            receipt += "\\n  Filed locally (uncommitted): " + ", ".join(f"{n} ({created_uids.get(n)})"'
          " for n in created)\n")],
        F + "test_control_the_pinned_lines_are_exactly_what_they_were",
        F + "test_a_filed_file_gets_one_line_naming_its_uid_and_kind"),
    "the-folders-uid-instead-of-the-files": (  # the wrong record's uid
        [(INBOX, '                created_uids[name] = entry["uid"]\n', '                created_uids[name] = folder["uid"]\n')],
        F + "test_a_filed_file_gets_one_line_naming_its_uid_and_kind",
        F + "test_control_a_pass_that_files_nothing_prints_no_uid_line"),
    "path-first-so-a-name-can-break-the-split": (   # the one-line list's weakness, back in a per-file line
        [(INBOX, UID_FORMAT, 'receipt += f"\\n  Source uid: {name} = {created_uids[name]}"\n')],
        F + "test_awkward_names_still_split_exactly",
        F + "test_control_a_pass_that_files_nothing_prints_no_uid_line"),
    "move-pass-files-not-named": (              # the lines for files the move pass minted are dropped
        [(INBOX, MOVE_LOOP, MOVE_LOOP.replace("in minted:", "in []:"))],
        M + "test_a_returned_revision_is_named_as_a_revision_candidate",
        M + "test_control_a_pass_that_mints_nothing_prints_no_line"),
    "a-copy-labelled-new": (                    # the kind of a copy is lost
        [(MOVE, "                               else 'copy' if kind == 'copy' else 'new'))\n",
          "                               else 'new'))\n")],
        M + "test_an_identical_copy_is_named_as_a_copy",
        M + "test_a_returned_revision_is_named_as_a_revision_candidate"),
    "interrupted-operation-finished-but-not-named": (   # the recovery path forgets to report what it finished
        [(MOVE, "                    minted.append((operation['new'], operation['uid'], _minted_label(operation)))\n",
          "                    pass\n")],
        M + "test_an_operation_finished_from_an_interrupted_pass_is_named_when_it_finishes",
        M + "test_a_returned_revision_is_named_as_a_revision_candidate"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> "subprocess.CompletedProcess | None":
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done: "subprocess.CompletedProcess | None") -> int:
    """0 passed, 1 failed by assertion, 2 anything else (error, timeout, zero tests, a skip)."""
    if done is None:
        return 2
    lines = done.stderr.splitlines()
    ran = [line for line in lines if line.startswith("Ran ")]
    if not ran or ran[-1].startswith("Ran 0 "):
        return 2
    if done.returncode == 0:
        return 2 if any("skipped=" in line for line in lines if line.startswith("OK")) else 0
    summary = [line for line in lines if line.startswith("FAILED (")]
    if summary and "failures=" in summary[-1] and "errors=" not in summary[-1]:
        return 1
    return 2


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f0153ce5da7f-") as tmp:
        tools = _stage(Path(tmp))
        base = [_verdict(_run(tools, "tests.test_evidence_additive_f0153ce5da7f")),
                _verdict(_run(tools, "tests.test_project_inbox_source_uids_f0153ce5da7f"))]
        print("baseline (unmutated copy): evidence", "GREEN" if base[0] == 0 else "NOT GREEN",
              "| filing", "GREEN" if base[1] == 0 else "NOT GREEN")
        if base != [0, 0]:
            return 2
        for name, (edits, test, pair) in MUTATIONS.items():
            originals = {}
            broken = None
            for rel, old, _new in edits:
                text = originals.get(rel)
                if text is None:
                    text = originals[rel] = (tools / rel).read_text(encoding="utf-8")
                if text.count(old) != 1:
                    broken = f"anchor appears {text.count(old)} times in {rel}: {old[:60]!r}"
                    break
            if broken:
                print(f"BROKEN MUTATION   {name}: {broken}")
                missed += 1
                continue
            for rel, old, new in edits:
                path = tools / rel
                path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
            try:
                verdict = _verdict(_run(tools, test))
                pair_verdict = _verdict(_run(tools, pair))
            finally:
                for rel, text in originals.items():
                    (tools / rel).write_text(text, encoding="utf-8")
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}")
    print(f"mutations missed: {missed} of {len(MUTATIONS)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if args.all:
        return every()
    parser.error("give --all")


if __name__ == "__main__":
    sys.exit(main())
