#!/usr/bin/env python3
"""AC5 as a command a tool can run — the isolating pair, by SET (f0153dedb32b).

    python3 -B vault/tools/tests/ac5_isolating_pair_f015578a82ba.py [tested-commit]

AC5 re-cut (2026-09-22, Mike's "I approve both"): *the studio suite is no worse at
THE COMMIT WHERE THIS MEMBER CLOSES than at the commit this member landed on.*

CORRECTED 2026-09-23 by argus-a192 after metis-g145 read this docstring and found
it quoting the SUPERSEDED wording ("no worse AT THE MERGE COMMIT"). The re-cut
moved the subject from the merge to the closing commit, and a docstring citing
dead text is the same defect as a criterion citing a deleted tool — the thing this
whole release is about, in my own file.

Its command was bare `npm test`, which exits 2 on a substrate that has never been
green, so the receipt read `fail` whether or not the claim was true. Mike ruled
option 1 on 2026-09-23 12:02Z, verbatim "1".

SETS, NEVER COUNTS, and this is the whole point. metis-g144 ran the pair by hand
and measured `validator_failed` at 129 on BOTH sides, stable across four runs —
while the merge had ADDED 26 findings. A count-based criterion passes a release
that is measurably worse. Only the set difference can see it.

THE TRUNCATION HAD TO BE CURED TO MEASURE THIS AT ALL (metis-g145, f01590d8c8de).
tropo-validate says "run with -v for full list" in eleven places and REJECTS -v;
truncation is hardcoded `findings[:10]` / `[:20]` / `[:25]` with no switch, so NO
CLI invocation yields the full set. G144's first pass searched that truncated
output, found nothing, and reported a hypothesis disproven — the withheld lines
were the ones that proved it. AN ABSENCE MEASURED THROUGH A TRUNCATING INSTRUMENT
IS NOT AN ABSENCE.

So each throwaway worktree gets a DE-TRUNCATED COPY of the validator: the literal
slices are rewritten in the worktree only, never on main, and THE SUBSTITUTION
COUNT IS ASSERTED. A transform that silently matched nothing would hand back a
truncated set wearing a complete set's name, which is the same defect one level up.

EXIT 0 only when the tested commit adds no finding the baseline did not have.
Exit 1 when it adds one, naming each. Exit 2 when the pair could not be measured —
never a pass.

WHICH COMMIT IS `tested` IS A RULING, NOT A DEFAULT — so this script REFUSES to
choose one. The baseline is derived and fixed (the landing's first parent); the
tested commit changes the verdict, and three readings are defensible:

  (a) THE MERGE ITSELF. NOT a reading of the live text at all — it quotes the
      superseded wording (metis-g145, 2026-09-23). Kept only to record that it
      was considered and is wrong. Measured: 284 -> 314, ADDS 35, removes 5. It FAILS, and it always
      will, because the merge is history — every added finding is a deletion
      orphan naming a deleted tool, and fixing them afterwards cannot change what
      the merge did. Under this reading AC5 is unsatisfiable by construction,
      which is the condition the re-cut existed to remove.
  (b) HEAD. Measures the whole week and attributes it to the deletion. My first
      run did this and blamed the merge for two records I had set to status:verify
      that same afternoon.
  (c) A COMMIT AFTER THE ORPHAN CLEANUP. "The deletion, including its own cleanup,
      left the substrate no worse." Satisfiable, honest, and the only one that
      measures the member rather than history or the calendar.

RULED 2026-09-23 by metis-g145 as release owner: tested = THE COMMIT WHERE THE
MEMBER CLOSES, passed explicitly. (c) collapses into it, because no commit yet
carries a completed cleanup; (b)'s calendar cost is real and the answer is to fix
what the week added rather than pick a commit that hides it. Passing the commit explicitly is
how the reading gets recorded in the receipt instead of hidden in a default.

argus-a192, 2026-09-23, under Mike's "1". Scored by metis-g145 as non-author.

COUNT-BEARING SUMMARY LINES ARE COMPARED BY THEIR DEFECT NUMBERS (argus-a193,
2026-09-23, step 1 of metis-g145's order). Seven members of the finding set were
summary lines: "1092 owned work-item(s) checked; 295 ... stale", "M2: 4 task
entries resolve to lifecycle-N/A", "167 done dev-spec(s) checked; 108 finding(s),
18 at ERROR". Any commit anywhere moves those numbers, and a moved number made a
different string, so the set difference reported each one as REMOVED and ADDED.
The pair could not go green while they were members, and it blamed every new
record in the Studio on the deletion. talos-t89 measured it first: findings_at()
normalised exactly one thing, the worktree path.

They could not simply be dropped, because some of those numbers ARE defect counts,
and "normalise the digits" is how a real regression hides (talos-t89's warning,
taken as the design constraint). So a COUNT LINE, a finding whose text begins with
a count ("1092 owned...", "M2: 4 task..."), is paired with the one count line of
the same shape on the other side (digits masked; the shape must be unique on BOTH
sides or nothing is paired). A paired line is ADDED when any of its DEFECT numbers
rose; a population number (everything up to "checked") never counts. Everything
else keeps strict set semantics, per-file findings included, so a UID's digits are
never read as a count. Every pair treated as drift is PRINTED, never dropped
silently. RESIDUAL, named: a finding whose text starts with an all-digit
identifier followed by a word would be read as a count line; none exists today.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Every git and validator call runs in the scrubbed environment (tests/git_env.py): an
# inherited GIT_DIR beats cwd and -C alike, and this script adds and removes worktrees
# of the SHARED repository. Contained 2026-09-23 by argus-a193 (the containment
# ratchet counted this file's two worktree calls among the eight over its ceiling).
sys.path.insert(0, str(Path(__file__).resolve().parent))
import git_env  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]

#: The baseline the assignment f0153dedb32b names. Kept ONLY as a cross-check
#: against the derived value — a pasted identifier is a fact nobody re-reads, and
#: my line has been wrong five times this week by typing one instead of reading it.
BASELINE_PER_THE_RECORD = "39261d21a"


def deletion_pair() -> tuple:
    """(landing's first parent, the merge) DERIVED, never pasted.

    Imported from the AC4 census's `deletion_range()` — the same reader AC4 uses,
    because one fact with two readers is this release's own defect.

    AND THE DEFAULT MATTERS. My first cut defaulted `tested` to HEAD, which is two
    days and a few hundred commits past the merge, so it measured THE WHOLE WEEK
    and attributed it to the deletion. Among the findings it blamed on the merge
    were two records *I* had set to status:verify that same afternoon. AC5's own
    words are "no worse AT THE MERGE COMMIT than at the commit this member landed
    on" — so the merge is the subject, and anything later is a different question.
    """
    import importlib.util
    path = ROOT / "vault" / "tools" / "tests" / "test_deletion_census_f015578a82ba.py"
    spec = importlib.util.spec_from_file_location("_ac4_census_for_ac5", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.deletion_range()

TRUNCATION = re.compile(r"(\w*findings)\[:\d+\]")
FINDING = re.compile(r"^\s*\[(FAIL|ERROR)\]\s*(.+?)\s*$")

#: A COUNT LINE begins with a count: "1092 owned work-item(s) checked; ...",
#: "M2: 4 task entries ...". The digit run must be followed by a SPACE and a
#: lowercase word, so an identifier such as "05de711d: ..." is never one.
COUNT_LINE = re.compile(r"^(?:M\d+: )?\d+ [a-z]")
DIGITS = re.compile(r"\d+")


def shape(text: str) -> str:
    """The line with every number masked: what stays the same when only counts move."""
    return DIGITS.sub("#", text)


AT_ERROR = re.compile(r"(\d+) at ERROR")
WARNING_COUNT = re.compile(r"\d+ warning")


def defect_numbers(text: str) -> list:
    """The numbers in a count line that count FAIL/ERROR-level defects.

    Everything up to and including "checked" is the POPULATION examined ("1092 owned
    work-item(s) checked"), which moves whenever the Studio grows and is never a
    finding. A line without "checked" ("M2: 4 task entries ...") is all defect count.

    AC5 judges FAIL/ERROR findings, so a WARN-level count is not one of its measures:
    where a line states an "N at ERROR" count ("108 finding(s), 18 at ERROR", whose
    108 includes warnings), only that is compared, and a "302 warning(s)" count never
    is. Found while building step 2: the orphan rule turns ERRORs into visible WARNs,
    which raises the WARN-inclusive total while the ERROR count falls."""
    _, sep, tail = text.partition(" checked")
    tail = tail if sep else text
    at_error = AT_ERROR.findall(tail)
    if at_error:
        return [int(n) for n in at_error]
    return [int(n) for n in DIGITS.findall(WARNING_COUNT.sub("", tail))]


def compare(base: set, tested: set) -> tuple:
    """(added, removed, drifted): the three lists the AC5 verdict is read from.

    added   -- in tested and not in base, PLUS paired count lines whose defect numbers rose
    removed -- in base and not in tested, pairs excluded
    drifted -- (base_line, tested_line) count-line pairs where only a population moved or
               no defect number rose; main() prints every one, so nothing is dropped silently
    """
    only_base, only_tested = base - tested, tested - base

    def by_shape(lines):
        groups = {}
        for line in lines:
            if COUNT_LINE.match(line):
                groups.setdefault(shape(line), []).append(line)
        return groups

    # Uniqueness is judged over each WHOLE side, not only the unmatched lines: a shape
    # printed twice on either side is ambiguous, and an ambiguous line is never paired.
    base_shapes, tested_shapes = by_shape(base), by_shape(tested)
    added, drifted, paired = [], [], set()
    for line in sorted(only_tested):
        key = shape(line) if COUNT_LINE.match(line) else None
        before = base_shapes.get(key, []) if key else []
        if key and len(before) == 1 and len(tested_shapes[key]) == 1 and before[0] in only_base:
            old = before[0]
            paired.add(old)
            if any(new > was for new, was in zip(defect_numbers(line), defect_numbers(old))):
                added.append(f"{line}   (was: {old})")
            else:
                drifted.append((old, line))
        else:
            added.append(line)
    return added, sorted(only_base - paired), drifted

#: The validator's own refusal when no index exists. A named state beats
#: inferring brokenness from emptiness, so both guards are kept.
NO_INDEX_MARKER = "This Studio has no index yet"


class Unmeasurable(Exception):
    """The pair could not be measured. EXIT 2, never 1.

    Distinct from AC5 failing. `raise SystemExit("msg")` exits 1, which is the
    code for "the tested commit added a finding" — so an unmeasurable run would
    have been indistinguishable from a real regression. One reader, two states,
    inside the guards written to stop exactly that.
    """


def git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", "-C", str(cwd or ROOT), *args], env=git_env.scrubbed_env(),
                          capture_output=True, text=True, check=True).stdout


def de_truncate(validator: Path) -> int:
    """Rewrite the hardcoded slices in a WORKTREE COPY. Returns substitutions."""
    src = validator.read_text(encoding="utf-8")
    out, n = TRUNCATION.subn(r"\1[:]", src)
    if n:
        validator.write_text(out, encoding="utf-8")
    return n


def findings_at(commit: str) -> set:
    """The full set of FAIL/ERROR findings at `commit`, measured in a throwaway."""
    tmp = Path(tempfile.mkdtemp(prefix="ac5-"))
    wt = tmp / "wt"
    try:
        subprocess.run(["git", "-C", str(ROOT), "worktree", "add", "--detach",
                        str(wt), commit], env=git_env.scrubbed_env(),
                       capture_output=True, text=True, check=True)
        validator = wt / "vault" / "tools" / "tropo-validate.py"
        if not validator.is_file():
            raise Unmeasurable(f"MEASUREMENT FAILED: no validator at {commit} (exit 2)")
        subs = de_truncate(validator)
        if subs == 0:
            raise Unmeasurable(
                f"MEASUREMENT FAILED at {commit}: the de-truncation transform matched "
                f"NOTHING. Either the slices moved or this is the wrong file — and a "
                f"truncated set returned as a complete one is exactly the defect this "
                f"script exists to avoid. Refusing to report (exit 2).")
        # THE INDEX MUST EXIST OR THE VALIDATOR MEASURES NOTHING. vault/00-index.jsonl
        # is .gitignore'd and per-machine, so a fresh worktree has none, and the
        # validator then prints "This Studio has no index yet — nothing is wrong",
        # exits 2, and emits ZERO findings. My first cut ran exactly that on both
        # sides and reported AC5 PASSES off two empty sets — a vacuous pass, authored
        # by me, in the script written to stop vacuous passes.
        idx = subprocess.run([sys.executable, "-B",
                              str(wt / "vault" / "tools" / "tropo-rebuild-index.py"), "--apply"],
                             cwd=str(wt), env=git_env.scrubbed_env(),
                             capture_output=True, text=True, timeout=1800)
        if not (wt / "vault" / "00-index.jsonl").is_file():
            # The rebuild's own words are the diagnosis. The first run after this file's
            # step-1 change failed here as "rebuild exit 1" and nothing else; the same
            # rebuild then succeeded by hand, and the cause could not be read back.
            said = ((idx.stderr or "") + (idx.stdout or "")).strip().splitlines()[-6:]
            raise Unmeasurable(f"MEASUREMENT FAILED at {commit}: the index could not be built "
                             f"in the worktree (rebuild exit {idx.returncode}), so the "
                             f"validator would report zero findings and mean nothing (exit 2). "
                             f"The rebuild said: " + " | ".join(said))

        proc = subprocess.run([sys.executable, "-B", str(validator)],
                              cwd=str(wt), env=git_env.scrubbed_env(),
                              capture_output=True, text=True, timeout=1800)
        blob = proc.stdout + proc.stderr
        if NO_INDEX_MARKER in blob:
            raise Unmeasurable(f"MEASUREMENT FAILED at {commit}: the validator refused with "
                             f"'no index yet' AFTER a rebuild. Zero findings here is a "
                             f"broken measurement, never a clean substrate (exit 2)")
        found = set()
        for line in blob.splitlines():
            m = FINDING.match(line)
            if m:
                # normalise away the worktree path so the two sides are comparable
                found.add(m.group(2).replace(str(wt), "").lstrip("/"))
        print(f"  {commit[:9]}: {len(found)} FAIL/ERROR finding(s), "
              f"de-truncation applied at {subs} site(s), validator exit {proc.returncode}")
        if not found:
            raise Unmeasurable(
                f"MEASUREMENT FAILED at {commit}: ZERO findings parsed from "
                f"{len(blob.splitlines())} line(s) of validator output. This substrate has "
                f"never been green, so an empty set means the PARSER is broken, not that "
                f"the tree is clean. Refusing to compare (exit 2).")
        return found
    finally:
        subprocess.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(wt)],
                       env=git_env.scrubbed_env(), capture_output=True, text=True)
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    derived_base, derived_merge = deletion_pair()
    if len(sys.argv) < 2:
        print(__doc__.split("WHICH COMMIT IS `tested`")[1].split('"""')[0].strip(),
              file=sys.stderr)
        print(f"\n  the derived pair is: parent {derived_base[:9]}  merge {derived_merge[:9]}",
              file=sys.stderr)
        print("  pass one explicitly, e.g.  ... ac5_isolating_pair_f015578a82ba.py "
              f"{derived_merge[:9]}", file=sys.stderr)
        return 2
    base_sha = git("rev-parse", derived_base).strip()
    tested_sha = git("rev-parse", sys.argv[1]).strip()
    print("AC5 isolating pair — SETS, never counts")
    print(f"  baseline (DERIVED first parent)  : {base_sha[:9]}")
    print(f"  tested   (the merge, by default) : {tested_sha[:9]}")
    # the record's pasted baseline is a cross-check, never the source
    if not base_sha.startswith(BASELINE_PER_THE_RECORD.rstrip()):
        print(f"  NOTE: derived baseline {base_sha[:9]} differs from the value the "
              f"assignment names ({BASELINE_PER_THE_RECORD}). The DERIVED one is used; "
              f"reconcile the record.", file=sys.stderr)
    else:
        print(f"  cross-check                      : matches the record's "
              f"{BASELINE_PER_THE_RECORD}")
    if base_sha == tested_sha:
        print("MEASUREMENT FAILED: baseline and tested are the same commit; the pair "
              "cannot isolate anything (exit 2)", file=sys.stderr)
        return 2

    try:
        base = findings_at(base_sha)
        head = findings_at(tested_sha)
    except Unmeasurable as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 2
    added, removed, drifted = compare(base, head)

    print(f"\n  baseline findings : {len(base)}")
    print(f"  tested findings   : {len(head)}")
    print(f"  ADDED by tested   : {len(added)}")
    print(f"  removed by tested : {len(removed)}")
    print(f"  count lines that only DRIFTED (a population moved, or no defect count "
          f"rose): {len(drifted)}")
    for old, new in drifted:
        print(f"    ~ {new[:150]}\n        was {old[:150]}")
    if len(base) == len(head) and (added or removed):
        print(f"  ** the COUNTS are identical and the SETS are not — this is exactly the "
              f"case a count-based criterion passes **")

    if added:
        print(f"\nAC5 FAILS: the tested commit adds {len(added)} finding(s) the baseline "
              f"did not have:")
        for f in added:
            print(f"  + {f[:160]}")
        return 1

    print("\nAC5 PASSES: the tested commit adds no finding the baseline did not already "
          "have (removals are permitted; 'no worse' is the criterion, not 'green')")
    return 0


if __name__ == "__main__":
    sys.exit(main())
