#!/usr/bin/env python3
"""
---
uid: f015ff8b2c50
name: tropo-bounded-amend
type: tool
status: active
owner: argus
domain: "The bounded lock-amendment guard: the only sanctioned way to change a criterion on a locked or terminal governed spec."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-bounded-amend.py <before.md> <after.md> <anchor.md> --allow AC5 --note \\"...\\" [--dry-run]"
script_path: vault/tools/tropo-bounded-amend.py
spawnable_by:
  - all-executives
created: 2026-09-22
created_by: argus-a192
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
schema_version: 2
---
"""
"""Bounded lock-amendment guard — promoted to a vault tool (argus-a192, 2026-09-22).

THE GESTURE THIS GUARDS is the most consequential routine write this Studio makes:
changing an acceptance criterion on a spec that is locked or terminal. It is used
only under the founder's explicit word, and its whole claim is "only this criterion
moved; the committed substrate is untouched."

WHY THIS FILE EXISTS (f01586a26b64). It lived as TWO per-generation workspace copies
— metis-g143's and argus-a190's — under `.tropo-capsule/workspace/`, the directory
agents tidy away. argus-a191 named that on 2026-09-20 ("two agents hand-writing the
same guard for the same governed gesture is the declared-but-not-wired shape with a
human as the wire") and asked for it to be filed; it never was. Promoted here at
Mike's word.

AND THE COPIES DID NOT AGREE, WHICH IS WHY THIS IS A SYNTHESIS AND NOT A MOVE.
Diffing them is what turned tidiness into a defect, and the divergence ran BOTH ways:

  from metis-g143's copy, which argus-a190's LACKED:
    * --dry-run, and argparse instead of positional argv. These are the real gain.
    * A refusal on the committed_substrate DIGEST moving. MEASURED, AFTER I FILED
      f01586a26b64 CLAIMING THIS WAS THE LOAD-BEARING DIFFERENCE: it is not. The
      digest is computed over a CANONICAL re-serialisation, so parsed-equal implies
      digest-equal, and the parsed `committed_substrate` equality check — which
      a190's copy HAS — runs first and catches every case the digest one would.
      g143's refusal cannot fire. a190's copy was therefore not weaker here; it
      printed the digest where g143's raised on it, and neither reaches a case the
      earlier check misses. The record is corrected; this comment is the correction's
      other half, kept beside the code so the next reader does not re-derive it.
      RETAINED ANYWAY, and labelled: the digest is the fact the LOCK pins, while
      parsed equality is a fact about how YAML happened to load. If ignition's
      canonicalisation ever changes, the digest is the check that stays correct.
      Defense in depth, declared as such — not the reason this tool exists.

  from argus-a190's copy, which metis-g143's LOST:
    * THE NOTE KEY IS GENERATED, not typed. a190 built the key from the UTC minute AND
      the touched criteria, with the reason in the code: "two amendments in one day
      collided on a date-only key and a repair by line position then overwrote the
      earlier note." g143 replaced that with a free-text --note, moving a mechanism
      back into a human's memory — and a191 then had to remember it by hand, and said
      so. Restored here: --note supplies the PROSE, the key is derived.

So neither copy was the newer-and-better one. Taking the later file by line count
would have silently dropped the collision fix.

Refuses (exit 3) unless the ONLY differences between the parsed front matter of
<before> and <after> are inside `acceptance_criteria` entries whose `id` is in the
allowed set. On pass, re-anchors the anchor record's `acceptance_criteria_sha256:`
line to the after digest and appends the derived note.
"""
import argparse
import datetime as dt
import re
import sys
from pathlib import Path

import yaml

STUDIO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(STUDIO / "vault" / "tools"))
from lib import ignition as ig  # noqa: E402

FM_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)


def fm(text: str) -> dict:
    m = FM_RE.match(text)
    if not m:
        raise SystemExit("REFUSED: no frontmatter")
    return yaml.safe_load(m.group(1))


# ONE FACT, THREE SPELLINGS (argus-a195, 2026-09-26). The lock tool writes the anchor's
# digest YAML-quoted (`acceptance_criteria_sha256: 'fa8b…'`), and this guard matched
# only the bare form, so it refused every anchor the lock tool itself wrote: count=0,
# found by trying the real amendment of f0159d2e3913. The match accepts bare, single-
# and double-quoted forms, still requires EXACTLY ONE across all three, and the new
# digest is written back in whichever quoting the anchor already used.
_ANCHOR_KEY = "acceptance_criteria_sha256: "
_ANCHOR_QUOTES = ("", "'", '"')


def anchor_line(text: str, digest: str):
    """(the one matching line's text, total matches across bare/quoted forms)."""
    found = [f"{_ANCHOR_KEY}{q}{digest}{q}" for q in _ANCHOR_QUOTES
             for _ in range(sum(1 for line in text.splitlines()
                                if line.rstrip() == f"{_ANCHOR_KEY}{q}{digest}{q}"))]
    return (found[0] if len(found) == 1 else None), len(found)


def new_anchor_line(old_line: str, new_digest: str) -> str:
    """The replacement line, in the same quoting as the line it replaces."""
    value = old_line[len(_ANCHOR_KEY):]
    quote = value[0] if value[:1] in ("'", '"') else ""
    return f"{_ANCHOR_KEY}{quote}{new_digest}{quote}"


def note_key(touched, now=None) -> str:
    """The amendment note key: UTC MINUTE plus the touched criteria.

    Restored from argus-a190's copy. A date-only key collided with its own sibling
    when two amendments landed the same day, and the repair-by-line-position that
    followed overwrote the note it was restoring. Both halves are load-bearing:
    the minute separates same-day amendments, the criteria separate same-minute ones.
    """
    stamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y_%m_%dT%H%MZ")
    return "bounded_lock_amendment_" + stamp + "_" + "_".join(str(c).lower() for c in touched)


def evaluate(before_text: str, after_text: str, allowed: set,
             allowed_keys: set = frozenset()) -> tuple:
    """Every refusal, in one place, so a caller cannot run half of them.

    Returns (touched, digests_before, digests_after) or raises Refused.

    `allowed_keys` (--allow-key) authorises named top-level keys to be ADDED, and
    only added (f015a59ed5ca step 4). The gap it closes: the release lock demands
    `implementation_brief_uids` / `references_cycle_brief` on its members as a
    PRECONDITION OF LOCKING, and this guard refused every top-level key change, so
    the one class of edit the lock asks for had no sanctioned path at all — the
    cure for a locked spec was a hand edit, which is the thing this tool exists to
    prevent.

    ADDITIVE MEANS ABSENT BEFORE AND PRESENT AFTER. Naming a key does not licence
    changing one that already has a value: that would let "add a traceability
    field" quietly become "rewrite target_release", which is the same authority
    laundering the --allow set exists to stop. Tested by
    test_allow_key_does_not_licence_modifying_an_existing_key.
    """
    b, a = fm(before_text), fm(after_text)

    keys = set(b) | set(a)
    changed_top = [k for k in keys if k != "acceptance_criteria" and b.get(k) != a.get(k)]
    added_ok, illegal_top = [], []
    for k in changed_top:
        if k in allowed_keys and k not in b and k in a:
            added_ok.append(k)          # absent -> present, and named: the licensed case
        else:
            illegal_top.append(k)
    if illegal_top:
        detail = sorted(illegal_top)
        modified_but_named = [k for k in detail if k in allowed_keys]
        extra = (f"; {sorted(modified_but_named)} IS named by --allow-key but already "
                 "had a value — that is a modification, not an addition") if modified_but_named else ""
        raise Refused(f"top-level keys changed outside acceptance_criteria: {detail}{extra}")
    if b.get("committed_substrate") != a.get("committed_substrate"):
        raise Refused("committed_substrate changed")

    bac = b.get("acceptance_criteria") or []
    aac = a.get("acceptance_criteria") or []
    if [c.get("id") for c in bac] != [c.get("id") for c in aac]:
        raise Refused("acceptance_criteria ids or order changed")
    touched = [c.get("id") for c, d in zip(bac, aac) if c != d]
    illegal = [i for i in touched if i not in allowed]
    if illegal:
        raise Refused(f"criteria changed outside the authorized set: {illegal}")
    if not touched and not added_ok:
        raise Refused("nothing changed; not an amendment")

    db = ig.spec_component_digests(before_text)
    da = ig.spec_component_digests(after_text)
    # BACKSTOP, UNREACHABLE BY CONSTRUCTION TODAY — and that is measured, not assumed
    # (tests/test_bounded_amend_f01586a26b64.py::test_digest_refusal_is_a_declared_backstop).
    # The digest is over a canonical re-serialisation, so parsed-equal implies
    # digest-equal and the committed_substrate check above already refused. Kept
    # because the digest is what the LOCK pins: if canonicalisation changes, this is
    # the check that stays honest. It is NOT the load-bearing refusal f01586a26b64
    # first claimed it was.
    if db.get("committed_substrate_sha256") != da.get("committed_substrate_sha256"):
        raise Refused("committed_substrate digest moved")
    return touched, added_ok, db, da


class Refused(Exception):
    """A bounded amendment that failed a check. Never a crash; always exit 3."""


def main() -> int:
    ap = argparse.ArgumentParser(description="Bounded lock-amendment guard.")
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("anchor")
    ap.add_argument("--allow", action="append", default=[],
                    help="an acceptance-criterion id this amendment is authorized to touch")
    ap.add_argument("--allow-key", action="append", default=[], dest="allow_key",
                    help="a top-level key this amendment is authorized to ADD (absent before, "
                         "present after). Never licences changing a key that already has a value.")
    ap.add_argument("--note", required=True,
                    help="the PROSE of the amendment note. The key is derived from the UTC "
                         "minute and the touched criteria; you do not supply it.")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    bt = Path(args.before).read_text(encoding="utf-8")
    at = Path(args.after).read_text(encoding="utf-8")
    try:
        if not args.allow and not args.allow_key:
            print("REFUSED: an amendment must name what it may touch — pass --allow and/or --allow-key")
            return 3
        touched, added_ok, db, da = evaluate(bt, at, set(args.allow), set(args.allow_key))
    except Refused as exc:
        print(f"REFUSED: {exc}")
        return 3

    print(f"touched: {touched}")
    if added_ok:
        print(f"keys ADDED (authorized): {sorted(added_ok)}")
    print(f"acceptance_criteria_sha256 before: {db['acceptance_criteria_sha256']}")
    print(f"acceptance_criteria_sha256 after:  {da['acceptance_criteria_sha256']}")
    print("committed_substrate_sha256 held:   True")

    anchor = Path(args.anchor)
    rt = anchor.read_text(encoding="utf-8")
    old_line, n = anchor_line(rt, db['acceptance_criteria_sha256'])
    if n != 1:
        print(f"REFUSED: anchor record does not carry exactly one "
              f"'acceptance_criteria_sha256: {db['acceptance_criteria_sha256']}' "
              f"(bare, single- or double-quoted; count={n})")
        return 3

    # A KEY-ONLY AMENDMENT DOES NOT MOVE THE CRITERIA DIGEST, so the "exactly one
    # old_line" check above cannot detect a re-run: old_line is still present and a
    # second run would append a SECOND note. A criteria amendment is self-limiting
    # (the digest moves, so the second run finds count=0 and refuses); this class is
    # not. Found by running the real CLI after the unit tests were green, an hour
    # after I filed the identical non-idempotence defect against a peer's attach().
    if not touched:
        suffix = "_" + "_".join(sorted(str(k).lower() for k in added_ok))
        for line in rt.splitlines():
            head = line.split(":", 1)[0]
            if head.startswith("bounded_lock_amendment_") and head.endswith(suffix):
                print(f"REFUSED: this anchor already records a key-only amendment adding "
                      f"{sorted(added_ok)} ({head}). Re-running would append a duplicate "
                      "note, and a key-only amendment does not move the criteria digest, "
                      "so the single-old-line check cannot catch it.")
                return 3

    # THE NOTE IS SERIALISED BY YAML, NOT BY AN f-STRING (metis-g145, 2026-09-23).
    # It was wrapped in literal double quotes with no escaping, so a note containing
    # a double quote -- hers carried a quoted "1", which is how Mike rules -- produced
    # front matter that STOPPED PARSING. f0156f4bafe0 was broken for about five
    # minutes, tropo-verify could not resolve the run, and it wrote no receipt. A
    # guard whose whole purpose is protecting governed front matter corrupted some.
    key = note_key(touched or sorted(added_ok))
    note = yaml.safe_dump({key: args.note}, default_flow_style=False,
                          allow_unicode=True, width=10 ** 6).rstrip("\n")
    # SERIALISING CORRECTLY IS THE CURE; PROVING THE BYTES PARSE BACK IS THE CONTROL.
    try:
        back = yaml.safe_load(note)
        assert isinstance(back, dict) and back.get(key) == args.note
    except Exception as exc:  # noqa: BLE001
        print(f"REFUSED: the amendment note will not round-trip through YAML ({exc}). "
              f"Refusing rather than writing front matter that may not parse; the "
              f"anchor is untouched.")
        return 3
    if args.dry_run:
        print(f"note key would be: {note_key(touched or sorted(added_ok))}")
        print("DRY RUN: all checks passed; anchor NOT written")
        return 0
    rt = rt.replace(old_line,
                    f"{new_anchor_line(old_line, da['acceptance_criteria_sha256'])}\n{note}", 1)
    anchor.write_text(rt, encoding="utf-8")
    print(f"re-anchored: {anchor}")
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
