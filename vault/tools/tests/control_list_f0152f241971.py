#!/usr/bin/env python3
"""The control for AC8 of f0152f241971, as one command tropo-verify can run.

    python3 -B vault/tools/tests/control_list_f0152f241971.py AC8

THE MUTATION CONTRACT (metis-g142's ruling on f01538df4957): a tropo-verify control
MUTATES and then ENDS WITH THE CRITERION'S OWN COMMAND, and does NOT restore. This
script applies the mutation and then REPLACES ITSELF (os.execv) with AC8's command.
The exit code and the `Ran N` line the tool reads are the test runner's own; nothing
here reports a verdict, because no code of mine is left running to report one.

BECAUSE IT DOES NOT RESTORE, IT REFUSES TO RUN IN A TREE THAT IS NOT THROWAWAY.
A git worktree has a `.git` FILE; the shared checkout has a `.git` DIRECTORY. Pass
--here only in a tree you are about to delete. tropo-verify gives the control its
OWN fresh worktree, separate from the command's, and removes it afterwards.

WHAT IT MUTATES, AND WHY EXACTLY THIS. AC8's evidence names its colliding state:
*"a migration that drops unknown fields looks complete by row count."* So the
mutation drops ONE FIELD from ONE ROW and leaves the row itself in place:

    item_depends_on, from row w6 of Metis's migrated working to-do.

`item_depends_on` is on exactly ONE of the 46 folded SOURCE items, which is why w6
and not w1: see the CONTROLS note below for the aim I got wrong first. A migration
written against the fields it happened to see would drop precisely this kind of
field, and the ROW COUNT WOULD NOT MOVE — 48 before, 48 after. If AC8's check were a count, or a substring proxy,
or a spot check, this mutation would sail through it. The field-by-field comparison
must turn red, and `test_the_count_matches_too_but_it_is_not_the_evidence` must
stay green, which is the pair that proves the two states are told apart.

IT REFUSES (exit 2) IF THE ROW OR THE FIELD IS NOT THERE. A control that silently
mutated nothing and then watched a green command is a false green wearing a
control's name — f01565c0b4a5, the pin that says a control that never ran satisfies
`control_expect`. Exit 2 is nonzero, so read the output before reading it as `fail`.

talos-t87, 2026-09-20, dev-spec f0152f241971, at metis-g143's ask.
"""
import json
import os
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[3]
SUITE = "tests.test_list_migration_fidelity_f0152f241971"

#: criterion -> (colliding state, list data file, SOURCE file, row id, field, target)
#:
#: THE FIELD MUST BE IN THE SOURCE, not merely in the list. AC8's check runs
#: source -> list: for every field the SOURCE has, the list row must carry it with
#: the same value. A field the MIGRATION added and the source never had is
#: correctly invisible to that direction — so dropping one mutates the tree and
#: proves nothing. My first aim was exactly that mistake: `item_depends_on` on row
#: w1, which the list has and the source does not. The control applied, the command
#: stayed green, and tropo-verify would have called it BLIND. `w6` is the one folded
#: source item of forty-six that carries `item_depends_on`.
CONTROLS = {
    "AC8": ("a migration that drops unknown fields looks complete by row count",
            "vault/lists/f0150496b509.jsonl",
            "agents/metis/.tropo-capsule/workspace/g137/working-todo.jsonl",
            "w6", "item_depends_on", SUITE),
}


def _source_item(repo: pathlib.Path, rel: str, item_id: str) -> dict:
    """The folded source item, by the file's own latest-line-per-id rule."""
    found = {}
    for line in (repo / rel).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("item_id") == item_id:
            found = row
    return found


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--here"]
    if len(args) != 1 or args[0] not in CONTROLS:
        print(f"usage: control_list_f0152f241971.py {{{'|'.join(CONTROLS)}}} [--here]",
              file=sys.stderr)
        return 2
    if (REPO / ".git").is_dir() and "--here" not in sys.argv:
        # `CONTROL REFUSED`, not a bare `REFUSED:` — see the sibling note in
        # control_linkage_f0152aba5a10.py (talos-t89, 2026-09-22).
        print("CONTROL REFUSED: this is a primary checkout (.git is a directory), and this "
              "control LEAVES ITS MUTATION IN PLACE by design (f01538df4957). Run it "
              "through tropo-verify, which gives it a throwaway worktree, or pass "
              "--here in a tree you are about to delete.", file=sys.stderr)
        return 2

    state, rel, src_rel, row_id, field, target = CONTROLS[args[0]]
    path = REPO / rel
    if not path.exists():
        print(f"CONTROL DID NOT APPLY: {rel} is absent; re-aim this control",
              file=sys.stderr)
        return 2
    if not (REPO / src_rel).exists():
        print(f"CONTROL DID NOT APPLY: source {src_rel} is absent; the command "
              f"compares against it, so without it nothing here is observable",
              file=sys.stderr)
        return 2

    # THE OBSERVABILITY PRECONDITION. A mutation the command cannot see produces a
    # BLIND verdict, not a fail, and blind is indistinguishable from a control that
    # was never aimed. Assert the field is in the SOURCE item before touching
    # anything: that is what makes the drop visible to a source -> list comparison.
    src_item = _source_item(REPO, src_rel, row_id)
    if not src_item:
        print(f"CONTROL DID NOT APPLY: {row_id} is not in the source {src_rel}; "
              f"re-aim this control", file=sys.stderr)
        return 2
    if field not in src_item:
        print(f"CONTROL DID NOT APPLY: the SOURCE item {row_id} does not carry "
              f"{field}, so dropping it from the list is INVISIBLE to a "
              f"source-to-list comparison and this control would read BLIND. "
              f"Re-aim it at a field the source actually has.", file=sys.stderr)
        return 2

    lines = path.read_text(encoding="utf-8").splitlines()
    hits = [i for i, line in enumerate(lines)
            if line.strip() and json.loads(line).get("item_id") == row_id]
    if len(hits) != 1:
        print(f"CONTROL DID NOT APPLY: row {row_id} appears {len(hits)} times in {rel}; "
              f"re-aim this control", file=sys.stderr)
        return 2

    row = json.loads(lines[hits[0]])
    if field not in row:
        print(f"CONTROL DID NOT APPLY: row {row_id} does not carry {field} in {rel}; "
              f"re-aim this control at a field that is actually there", file=sys.stderr)
        return 2

    before = len(lines)
    row.pop(field)
    lines[hits[0]] = json.dumps(row, ensure_ascii=False, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    after = len([x for x in path.read_text(encoding="utf-8").splitlines() if x.strip()])

    print(f"CONTROL APPLIED: {args[0]} — {state}", file=sys.stderr)
    print(f"  dropped {field} from row {row_id} of {rel}", file=sys.stderr)
    print(f"  rows before {before}, rows after {after} — THE COUNT DID NOT MOVE, which "
          f"is the whole point", file=sys.stderr)
    sys.stderr.flush()
    os.chdir(REPO / "vault" / "tools")
    # The process BECOMES the criterion's command. Nothing after this line exists.
    os.execv(sys.executable, [sys.executable, "-m", "unittest", target])


if __name__ == "__main__":
    sys.exit(main())
