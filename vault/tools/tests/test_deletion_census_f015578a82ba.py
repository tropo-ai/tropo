#!/usr/bin/env python3
"""AC2 and AC4 of dev-spec f015578a82ba, as commands a machine can run.

WHY THIS FILE EXISTS. Both criteria were declared with LITERAL PLACEHOLDERS:

    AC2:  git diff --stat <pre-deletion-commit>..HEAD -- vault/tools .tropo/scripts
    AC4:  grep -rn "<deleted-tool>" vault/tools .tropo/scripts .github
          plus a control grep for a tool known to have readers

A human can read those. `tropo-verify` cannot run them, so both read `prose only`
forever and the member could never record what had actually been measured. Mike
ruled this exact class on this exact spec on 2026-09-20 (D1, verbatim "go with your
recommendation, YES"): replace the literal placeholder in a criterion's command with
a form the verify tool can run. argus-a190 did AC0, AC1 and AC6 under that ruling;
these are the two he did not reach.

WHAT IS SUBSTITUTED, recorded rather than buried, because a substitution a reader
cannot see is the placeholder problem wearing different clothes:

  <pre-deletion-commit>  ->  the merge-base of the deletion merge with its first
                             parent, derived at run time from the merge commit that
                             landed the branch. NOT a pasted sha: a pasted sha is a
                             fact that goes stale, which is the defect one level up.
  <deleted-tool>         ->  all nine files (six tools and three tests) in the spec's own
                             `committed_substrate` DEPRECATED rows, read from the
                             record at run time. If the spec changes which tools it
                             deletes, this census follows it.

AC4's "control grep" is not prose here. It is an assertion: the same census run over
three tools the deletion KEEPS must find readers. A census that finds nothing because
it is broken looks exactly like a census that finds nothing because the work is clean
— `f015a7546c60`, one reader that cannot tell two states apart. The control is what
tells them apart, and it is asserted rather than described.

EXCLUSIONS ARE THE CRITERION'S OWN, not this file's invention: AC4b's declared
exclusions are the four frozen test fixtures that are copies of real run journals.
Those are recorded history. Anything outside them is a live reader and fails.

metis-g143, 2026-09-20, non-author of this spec (author argus-a184).
"""
from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "vault/files/delete-the-old-release-path-the-no-surgery-part-f015578a82ba.md"

#: The floor AC2 must beat: the new release program added 1,608 lines
#: (locked spec f01509d2252a, amendment row 9).
ADDED_BY_THE_NEW_PROGRAM = 1608

#: AC4b's declared exclusions: frozen copies of real run journals. Recorded history.
FIXTURE_DIRS = ("vault/tools/tests/fixtures/",)


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args],
                          capture_output=True, text=True, check=True).stdout


def deleted_tools() -> list[str]:
    """The tools this spec deletes, read from its own committed_substrate."""
    fm = SPEC.read_text(encoding="utf-8").split("---", 2)[1]
    spec = yaml.safe_load(fm)
    out = []
    for row in spec.get("committed_substrate") or []:
        if row.get("change_class") == "DEPRECATED":
            out.append(Path(str(row["target"])).name)
    return sorted(set(out))


def deletion_range() -> tuple[str, str]:
    """(pre-deletion commit, post-deletion commit), derived, never pasted.

    The branch landed as a --no-ff merge. Its first parent is main as it stood
    before the landing; that is the pre-deletion commit, and the merge itself is
    the post-deletion one.
    """
    # Select by the spec uid in the merge subject, over all history. A fixed
    # "last 50 merges" window slides off the deletion merge as main grows
    # (it is ~1300 merges back by 2026-12).
    # Anchored to the merge subject ("Land f015578a82ba: ..."): a later merge whose message merely names the spec
    # would otherwise be taken for the deletion (the independent read, F4).
    merge = git("log", "--merges", "--format=%H", "--grep=^Land f015578a82ba").split()
    for sha in merge:
        return git("rev-parse", f"{sha}^1").strip(), sha
    raise AssertionError("no merge commit naming f015578a82ba found in history")


class AC2TheDeletionRemovesMoreThanTheNewProgramAdded(unittest.TestCase):
    def test_lines_removed_exceed_the_1608_the_new_program_added(self) -> None:
        pre, post = deletion_range()
        stat = git("diff", "--numstat", f"{pre}..{post}", "--",
                   "vault/tools", ".tropo/scripts")
        added = removed = 0
        for line in stat.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                added += int(parts[0])
                removed += int(parts[1])
        self.assertGreater(
            removed, ADDED_BY_THE_NEW_PROGRAM,
            f"removed {removed} lines under vault/tools + .tropo/scripts between "
            f"{pre[:9]} and {post[:9]}; the floor is {ADDED_BY_THE_NEW_PROGRAM}")
        self.assertGreater(removed, added,
                           f"a deletion must remove more than it adds: +{added} / -{removed}")


def _prose_spans(path: Path) -> list[tuple[int, int]]:
    """Line ranges that are COMMENT or DOCSTRING — recorded history, not code.

    A name in a comment is a record of something that happened. A name in
    executable code is a reader. A grep cannot tell them apart, which is why
    the first cut of this census reported two live readers that were both
    comments: a docstring recording why an anchor moved, and a comment naming
    the exact writer a resolver had once dropped. Both are exactly the kind of
    history the Studio wants kept.
    """
    import ast, io, tokenize
    src = path.read_text(encoding="utf-8", errors="ignore")
    spans: list[tuple[int, int]] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.COMMENT:
                spans.append((tok.start[0], tok.end[0]))
    except Exception:
        pass
    try:
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node, clean=False)
                if doc and node.body and isinstance(node.body[0], ast.Expr):
                    s = node.body[0]
                    spans.append((s.lineno, getattr(s, "end_lineno", s.lineno)))
    except Exception:
        pass
    return spans


class AC4NoDeletedToolHasALiveReader(unittest.TestCase):
    def assert_complete_population(self, names):
        """Independent row extraction guards the collector, including input loss."""
        frontmatter = SPEC.read_text(encoding="utf-8").split("---", 2)[1]
        targets = re.findall(r'^  - target: ([^\n]+)\n    change_class: DEPRECATED$',
                             frontmatter, re.MULTILINE)
        self.assertEqual(len(targets), 9, "the locked declaration is six tools plus three tests")
        self.assertEqual(sum('/tests/' in target for target in targets), 3)
        expected = sorted(Path(target).name for target in targets)
        self.assertEqual(sorted(names), expected, "collector omitted or duplicated declared DEPRECATED input")

    def _census(self, names: list[str], code_only: bool = True) -> dict[str, list[str]]:
        """Files naming each tool. With code_only, comments and docstrings do not count."""
        found: dict[str, list[str]] = {}
        for name in names:
            out = subprocess.run(
                ["git", "-C", str(ROOT), "grep", "-n", "-F", name, "--",
                 "vault/tools", ".tropo/scripts", ".github"],
                capture_output=True, text=True).stdout
            hits: list[str] = []
            for line in out.splitlines():
                if not line.strip():
                    continue
                path, _, rest = line.partition(":")
                lineno_s, _, _ = rest.partition(":")
                if not code_only:
                    hits.append(path)
                    continue
                if not path.endswith(".py"):
                    hits.append(f"{path}:{lineno_s}")
                    continue
                try:
                    lineno = int(lineno_s)
                except ValueError:
                    hits.append(path)
                    continue
                spans = _prose_spans(ROOT / path)
                if not any(a <= lineno <= b for a, b in spans):
                    hits.append(f"{path}:{lineno}")
            found[name] = sorted(set(hits))
        return found

    def test_the_census_finds_no_live_reader_of_any_deleted_tool(self) -> None:
        names = deleted_tools()
        self.assert_complete_population(names)
        live: list[str] = []
        for name, hits in self._census(names).items():
            for path in hits:
                if not any(path.startswith(d) for d in FIXTURE_DIRS):
                    live.append(f"{name} read by {path}")
        self.assertEqual(live, [], "live readers of a deleted tool: " + "; ".join(live))

    def test_a_dropped_target_fails_the_same_population_assertion(self):
        names = deleted_tools()
        self.assert_complete_population(names)
        with self.assertRaisesRegex(AssertionError, "collector omitted"):
            self.assert_complete_population(names[:-1])

    def test_THE_CONTROL_the_same_census_finds_readers_of_tools_the_deletion_KEEPS(self) -> None:
        """The colliding state: a census finds nothing because it is BROKEN.

        Without this, a census that greps for the wrong thing, or in the wrong
        place, reports the same clean result as one over genuinely clean code.
        """
        kept = ["tropo-build-release.py", "tropo-publish-release.py", "tropo-release-folder.py"]
        blind = [name for name, hits in self._census(kept).items() if not hits]
        self.assertEqual(
            blind, [],
            "the census found NO readers of tools the deletion keeps, so it cannot "
            f"tell 'clean' from 'broken': {blind}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
