#!/usr/bin/env python3
"""
---
uid: f0153a7c2e10
title: tropo-list — governed lists with ordered rows
name: tropo-list
type: tool
status: active
owner: talos
domain: "Create and work a governed list: an ordered set of rows that either point at records or stand in their own words. Session L1 ships `new`."
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-list.py new --title "<t>" --as <agent> [--kind working]
script_path: vault/tools/tropo-list.py
destructive: false
governance_category: work-management
created: 2026-09-20
created_by: talos-t87
governed_by: 8dd772a0
---

Dev-spec `f0152f241971`, design brief `f015fd68af36`. Session L1 under argus-a189's
GO: `new` only. The remaining six gestures — add, set, rank, done, drop, show and
render — are sessions L2-L4 and are deliberately absent rather than stubbed, so
`--help` never advertises a gesture that does nothing.

WHY `new` IS ITS OWN GESTURE AND NOT PART OF `add`: a list is TWO files. The
governed wrapper at `vault/files/<uid>.md` is minted through the ordinary template
route, and the data file at `vault/lists/<uid>.jsonl` is created empty beside it.
Creating them together, once, is what makes `data_path` a fact rather than a
convention some later caller has to guess.

THE ONE THING AC1 IS ACTUALLY ABOUT: `owner` is written by the TOOL from `--as`.
The template ships a placeholder, and a wrapper whose owner was typed into that
placeholder looks identical to one the tool wrote. So the test passes a different
`--as` than the template default and requires that owner to win.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(STUDIO / "vault" / "tools"))

from lib import list_rows  # noqa: E402


def _load_minter():
    """The canonical minter, loaded by path like every other caller in this tree."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_list_minter", STUDIO / "vault" / "tools" / "tropo-mint-id.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _yaml_scalar(value) -> str:
    """A front-matter value that survives a STRICT YAML parse.

    THIS FUNCTION EXISTS BECAUSE THE BARE-SCALAR VERSION BROKE THE WHOLE STUDIO
    FOR AN HOUR. `list_purpose` on the v1.100 build queue read "…on lists: the
    acceptance test…". Written unquoted, the `: ` inside it made the record's
    front matter invalid YAML — and `tropo-close-dev.resolve_run` parses every
    record strictly, so `tropo-verify --show` CRASHED FOR EVERY SPEC IN THE
    STUDIO. argus-a189 found it in his own retirement receipts (view-unreadable
    x11), quoted that one value, and said the thing worth writing down: *"The
    writer still emits bare scalars: a colon will do it again."* He cured the
    instance; this is the class.

    Quote conservatively rather than cleverly: any character that can start or
    change a YAML node, anything with surrounding space, and the empty string.
    A value that needs no quoting keeps its plain form so the minted records
    stay diff-clean against the template.
    """
    text = "" if value is None else str(value)
    needs_quote = (
        text == ""
        or text != text.strip()
        or text[0] in "&*!|>%@`{}[],\"'#?-:"
        or ": " in text
        or text.endswith(":")
        or " #" in text
        or "\n" in text
    )
    if not needs_quote:
        return text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _set_front_matter(path: Path, **fields) -> None:
    """Replace front-matter values the TOOL owns, in place.

    Only keys already present are replaced; a key the template does not carry is
    appended before the closing fence. Values go through `_yaml_scalar` — see the
    note there for what a bare scalar cost.
    """
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        raise SystemExit(f"{path} has no front matter to stamp")
    end = text.index("\n---", 3)
    head, body = text[4:end], text[end:]
    lines = head.splitlines()
    remaining = dict(fields)
    out = []
    for line in lines:
        key = line.split(":", 1)[0].strip() if ":" in line else ""
        if key in remaining:
            out.append(f"{key}: {_yaml_scalar(remaining.pop(key))}")
        else:
            out.append(line)
    for key, value in remaining.items():
        out.append(f"{key}: {_yaml_scalar(value)}")
    path.write_text("---\n" + "\n".join(out) + body, encoding="utf-8")


def _working_purpose(agent: str) -> str:
    """The Purpose a working list has by construction: whose it is and who reads it."""
    return (f"{agent}'s working to-do: the work {agent} has taken on, one row per next "
            f"action, in priority order. {agent} reads it at every boot and after "
            f"compaction (activation Step 3.0a), and so does every later generation of "
            f"{agent}; finished rows stay as the history of that work.")


def _fill_working_purpose(path: Path, agent: str) -> bool:
    """Fill the template's REQUIRED placeholder under `## Purpose`, for a working list.

    FOUND BY A STRANGER, NOT BY THIS SUITE (first-use walk 012, f01586e8cc5b): the
    boot's own `new --kind working` left `<!-- REQUIRED: what this list is for, and
    who reads it -->` in the body, and the customer validator the README prescribes
    then failed the first agent's first list. For an ordinary list only its author
    knows the purpose, so the placeholder stays and the validator is right to ask.
    For a working list the tool already knows both halves of the answer.

    The placeholder is found with the VALIDATOR'S OWN pattern, never a copy of the
    template's words: a second spelling of that text here is the one fact, two
    readers family. Exactly one match inside the Purpose section, or nothing is
    written and the caller warns; the heading the validator requires is kept.
    """
    from lib.template_leg import REQUIRED_PLACEHOLDER_RE, SECTION_HEADING_RE

    text = path.read_text(encoding="utf-8")
    headings = list(SECTION_HEADING_RE.finditer(text))
    for i, heading in enumerate(headings):
        if heading.group(2).strip() != "Purpose":
            continue
        start = heading.end()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        found = list(REQUIRED_PLACEHOLDER_RE.finditer(text, start, end))
        if len(found) != 1:
            return False
        match = found[0]
        path.write_text(text[:match.start()] + _working_purpose(agent)
                        + text[match.end():], encoding="utf-8")
        return True
    return False


def action_new(args) -> int:
    minter = _load_minter()
    # OWNER AND AUTHOR ARE TWO FACTS AND `--as` WAS SUPPLYING BOTH. AC1 binds
    # `owner` to `--as` and that is not in question; the defect was passing the
    # same value as the mint's `author`, so a list minted FOR another agent
    # recorded `created_by: <them>` — a provenance claim nobody made. Found by
    # migrating Metis's real to-do: I ran the command, the record said she did.
    # `--author` defaults to `--as`, so an agent minting their own list is
    # unchanged and AC1's contract is untouched.
    author = getattr(args, "author", None) or args.as_agent
    uid, wrapper = minter.mint_file(
        "list", author=author, title=args.title,
        activation_uid=args.activation_uid, studio_root=STUDIO)
    wrapper = Path(wrapper)

    data_path = list_rows.data_path_for(STUDIO, uid)
    relative = data_path.relative_to(STUDIO).as_posix()

    # The two fields the TOOL owns, never the template's placeholder text.
    stamp = {"owner": args.as_agent, "data_path": relative}
    if args.kind:
        stamp["list_kind"] = args.kind
        if args.kind == "working":
            # AC7: ambiguity is caught HERE, where the author is present to fix
            # it, rather than pushed onto every later reader as a lookup outcome.
            existing = [u for u in list_rows.working_list_candidates(STUDIO, args.as_agent)
                        if u != uid]
            if existing:
                print(f"[WARN] {args.as_agent} already owns a working list: "
                      f"{', '.join(existing)}. Two working lists means every later "
                      f"lookup has to choose, and the one holding real work is "
                      f"usually the older. Merge or retire one.", file=sys.stderr)
    _set_front_matter(wrapper, **stamp)
    if args.kind == "working" and not _fill_working_purpose(wrapper, args.as_agent):
        print(f"[WARN] {wrapper.relative_to(STUDIO)}: the template's Purpose "
              f"placeholder was not found exactly once, so it was not filled. Write "
              f"the list's purpose under '## Purpose' before relying on it; the "
              f"validator will report it until then.", file=sys.stderr)

    # Create the data file EMPTY. An absent file and an empty list are the same
    # thing to the reader, but an existing empty file is what makes `data_path`
    # true the moment the wrapper claims it.
    list_rows.write_rows(data_path, [])

    print(f"[DONE] list {uid} — {args.title!r}")
    print(f"  wrapper: {wrapper.relative_to(STUDIO)}")
    print(f"  rows:    {relative} (empty)")
    print(f"  owner:   {args.as_agent}")
    if author != args.as_agent:
        print(f"  author:  {author} (minted this list for {args.as_agent})")
    if args.kind:
        print(f"  kind:    {args.kind}")
    return 0


# ─────────────────────────────────────────────────────────────────────────────
# Session L2: the five row gestures. AC2 and AC3.
#
# EVERY ONE OF THEM REWRITES THE WHOLE FILE. AC2 says it outright — "no gesture
# appends a line to a file it could rewrite" — and the reason is AC9's: an
# append-only data file lets two agents' edits union silently, while a rewrite
# makes a concurrent edit a conflict a human resolves.
#
# The colliding state AC2 names is worth stating where the code is: after ONE
# gesture, an append-only writer and an in-place writer print the same `show`
# output. They diverge only on re-rank — the appender leaves the old line behind.
# ─────────────────────────────────────────────────────────────────────────────


def _utc_date() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _load_list(uid: str):
    """(wrapper_path, header_fields, data_path, rows) for a list uid."""
    hits = sorted((STUDIO / "vault" / "files").glob(f"*{uid}*.md"))
    if not hits:
        raise SystemExit(f"ERROR: no list wrapper found for {uid}")
    wrapper = hits[0]
    text = wrapper.read_text(encoding="utf-8")
    head = text[4:text.index("\n---", 3)] if text.startswith("---") else ""
    header = {}
    for line in head.splitlines():
        if ":" in line and not line.lstrip().startswith("#"):
            k, _, v = line.partition(":")
            header[k.strip()] = v.split("#")[0].strip().strip("'\"")
    if header.get("type") != "list":
        raise SystemExit(f"ERROR: {uid} is type {header.get('type')!r}, not a list")
    # list_ fields that are YAML sequences need the real parse; the cheap scan
    # above is only for scalars.
    try:
        import yaml
        parsed = yaml.safe_load(head) or {}
        if isinstance(parsed, dict):
            header.update({k: v for k, v in parsed.items() if k.startswith("list_")})
    except Exception:  # noqa: BLE001 — a scalar-only header is still usable
        pass
    data_path = STUDIO / header.get("data_path", f"vault/lists/{uid}.jsonl")
    return wrapper, header, data_path, list_rows.read_rows(data_path)


def _save(data_path, header, rows) -> None:
    """Write rows back in LIST ORDER — the order is a property of the file, not
    of the last gesture that happened to touch it."""
    list_rows.write_rows(data_path, list_rows.order_rows(rows, header.get("list_order")))


def _emit_warnings(row, header, uid) -> None:
    for line in list_rows.row_warnings(row, list_header=header, list_uid=uid):
        print(line, file=sys.stderr)


def _apply_fields(row, pairs):
    """Apply `--field name=value` pairs, refusing the tool-written names.

    THE CHECK IS ON WHAT THE CALLER SUPPLIED, not on the merged row — and that
    distinction is a bug I shipped and a test caught. `set` re-validates a row
    that ALREADY carries `item_added_by` and `item_added_date`, stamped by the
    tool at `add`; validating the merged row refused the tool's own fields and
    made every `set` on an added row impossible. "A caller never supplies a
    tool-written field" is a statement about this gesture's arguments.
    """
    supplied = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise SystemExit(f"ERROR: --field expects name=value, got {pair!r}")
        name, _, value = pair.partition("=")
        supplied[name.strip()] = value.strip()

    typed = sorted(list_rows.TOOL_WRITTEN_ROW_FIELDS & set(supplied))
    if typed:
        raise SystemExit(
            f"ERROR: {', '.join(typed)} is written by the tool from the clock and "
            f"the caller, never typed. A typed value is a claim the tool never made.")

    row.update(supplied)
    # The merged row is checked for SHAPE only — its tool-written fields are the
    # tool's own, so `caller_supplied=False`.
    list_rows.validate_row(row, caller_supplied=False)
    return row


def action_add(args) -> int:
    _w, header, data_path, rows = _load_list(args.list_uid)
    row = {"item_id": args.item_id or list_rows.next_item_id(rows)}
    if args.text:
        row["item_text"] = args.text
    if args.record:
        row["item_record"] = args.record
    _apply_fields(row, args.field)
    # Tool-written, AFTER validation so a caller can never smuggle them in.
    row["item_added_date"] = _utc_date()
    row["item_added_by"] = args.as_agent
    rows.append(row)
    _save(data_path, header, rows)
    _emit_warnings(row, header, args.list_uid)
    print(f"[DONE] added {row['item_id']} to {args.list_uid}")
    return 0


def _find(rows, item_id):
    for row in rows:
        if str(row.get("item_id")) == str(item_id):
            return row
    raise SystemExit(f"ERROR: no row {item_id!r} on this list")


def action_set(args) -> int:
    _w, header, data_path, rows = _load_list(args.list_uid)
    row = _find(rows, args.item_id)
    _apply_fields(row, args.field)
    _save(data_path, header, rows)
    _emit_warnings(row, header, args.list_uid)
    print(f"[DONE] set {row['item_id']} on {args.list_uid}")
    return 0


def action_rank(args) -> int:
    """Move a row to a rank and RENUMBER the rest (AC2).

    Renumbering is the part an append-only writer cannot fake: every other row's
    rank changes, so the whole file must be rewritten and the old line cannot
    survive anywhere in it.
    """
    _w, header, data_path, rows = _load_list(args.list_uid)
    target = _find(rows, args.item_id)
    ordered = [r for r in list_rows.order_rows(rows, "item_rank") if r is not target]
    where = max(1, min(int(args.to), len(ordered) + 1))
    ordered.insert(where - 1, target)
    for position, row in enumerate(ordered, 1):
        row["item_rank"] = position
    _save(data_path, header, ordered)
    print(f"[DONE] {args.item_id} is now rank {where} on {args.list_uid}; "
          f"{len(ordered)} row(s) renumbered")
    return 0


def _finish(args, status) -> int:
    """done and drop KEEP the row (AC2): finished is a state a row carries, never
    an absence. A removed row loses why it existed and what it pointed at."""
    _w, header, data_path, rows = _load_list(args.list_uid)
    row = _find(rows, args.item_id)
    row["item_status"] = status
    row["item_done_date"] = _utc_date()
    _save(data_path, header, rows)
    _emit_warnings(row, header, args.list_uid)
    print(f"[DONE] {row['item_id']} is {status} on {args.list_uid} (row kept)")
    return 0


def action_done(args) -> int:
    return _finish(args, "done")


def action_drop(args) -> int:
    return _finish(args, "dropped")


def _fmt(value):
    return "" if value is None else str(value)


def action_show(args) -> int:
    """AC4 — print each row joined LIVE to the record it points at.

    The record's title, status and owner come from its source front matter AT
    SHOW TIME, never from a copy on the row. Where a row shadows a record field,
    BOTH print, labelled by whose fact each is, and a difference is marked with
    `!=` — guard rail 1 made visible rather than merely documented.
    """
    _w, header, _data, rows = _load_list(args.list_uid)
    ordered = list_rows.order_rows(rows, header.get("list_order"))
    if not ordered:
        print(f"{args.list_uid}: no rows")
        return 0

    print(f"{args.list_uid} — {len(ordered)} row(s), order {header.get('list_order', 'added')}")
    required = list_rows.as_list(header.get("list_required_fields"))
    for row in ordered:
        joined = list_rows.join_row(STUDIO, row)
        facts, shadowed = joined["record"], joined["shadowed"]
        head = f"  {row.get('item_id')}"
        if joined["record_uid"]:
            if joined["record_missing"]:
                head += f"  [{joined['record_uid']} — RECORD NOT FOUND]"
            else:
                # AC4 names THREE facts — title, status and owner — and they print
                # for every joined row, not only where a row happens to shadow one.
                # A row with no item_status would otherwise never show the record's
                # status at all, which is the criterion's whole subject.
                head += (f"  {facts.get('title') or joined['record_uid']}"
                         f"  ({facts.get('type', '?')})"
                         f"  [record: status {facts.get('status', '?')}"
                         f" · owner {facts.get('owner', '?')}]")
        elif row.get("item_text"):
            head += f"  {row['item_text']}"
        print(head)

        # THE ROW'S OWN WORDS ARE NEVER SUPPRESSED BY THE RECORD'S TITLE.
        # Found by using my own working list: every row I had graduated printed
        # the dev-spec's title and NOTHING I had written, so twelve rows pointing
        # at four records were indistinguishable from each other. Metis's
        # migrated to-do has the same shape — her w1 reads "DONE (superseded by
        # w18)..." in the file and printed as the record's title.
        #
        # This is guard rail 1 read the right way round. The rail says a row
        # never stores the RECORD's facts; it does not say the record's facts
        # replace the ROW's. `item_text` is the row's own words by the capsule's
        # own definition, and a joined row is exactly where they matter most —
        # the record says what the work is, the row says what THIS list has to
        # say about it.
        if joined["record_uid"] and row.get("item_text"):
            print(f"      item_text: {row['item_text']}  (this row's own words)")

        for field, pair in shadowed.items():
            record_field = list_rows.SHADOWING_FIELDS[field]
            if pair["record"] is None:
                print(f"      {field}: {_fmt(pair['row'])}  (list's own; the record has no "
                      f"{record_field})")
                continue
            mark = " !=" if pair["differs"] else " =="
            print(f"      {field}: {_fmt(pair['row'])} (this list){mark} "
                  f"{record_field}: {_fmt(pair['record'])} (the record)")

        missing = [f for f in required if not str(row.get(f) or "").strip()]
        if missing:
            print(f"      [needs] {', '.join(missing)} — required by this list")
    return 0


def action_render(args) -> int:
    """AC4's second half: the same live join as a table a human reads.

    Columns come from `list_fields` when the list declares them, so the list
    decides its own shape rather than the tool guessing.
    """
    _w, header, _data, rows = _load_list(args.list_uid)
    ordered = list_rows.order_rows(rows, header.get("list_order"))
    columns = list_rows.as_list(header.get("list_fields")) or ["item_id", "item_status", "item_text"]

    print(f"# {args.list_uid}")
    if header.get("list_purpose") and "<!--" not in str(header["list_purpose"]):
        print(f"\n{header['list_purpose']}\n")
    print("| " + " | ".join(list(columns) + ["record (live)"]) + " |")
    print("|" + "---|" * (len(columns) + 1))
    for row in ordered:
        joined = list_rows.join_row(STUDIO, row)
        facts = joined["record"]
        cells = [_fmt(row.get(c)) for c in columns]
        if joined["record_uid"]:
            live = ("RECORD NOT FOUND" if joined["record_missing"]
                    else f"{facts.get('status', '?')} · {facts.get('owner', '?')}")
        else:
            live = "—"
        # Mark a shadowed difference right in the cell the reader is looking at.
        for index, column in enumerate(columns):
            pair = joined["shadowed"].get(column)
            if pair and pair["differs"]:
                cells[index] = f"{cells[index]} != {_fmt(pair['record'])}"
        print("| " + " | ".join(cells + [live]) + " |")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Governed lists: ordered rows that point at records or stand alone.")
    sub = parser.add_subparsers(dest="action")

    new = sub.add_parser("new", help="mint a list wrapper and its empty data file")
    new.add_argument("--title", required=True)
    new.add_argument("--as", dest="as_agent", required=True,
                     help="the owner, written by the tool into the wrapper")
    new.add_argument("--author", default=None,
                     help="who is RUNNING this, when that is not the owner "
                          "(minting a list for another agent); defaults to --as")
    new.add_argument("--kind", default=None, choices=["working"],
                     help="'working' for an agent's own to-do list")
    new.add_argument("--activation-uid", default=None)

    def row_args(sp, *, needs_item=True):
        sp.add_argument("list_uid")
        if needs_item:
            sp.add_argument("item_id")
        sp.add_argument("--as", dest="as_agent", default="unknown")
        return sp

    add = row_args(sub.add_parser("add", help="add a row"), needs_item=False)
    add.add_argument("--text", default=None, help="the row's own words")
    add.add_argument("--record", default=None, help="uid of the record this row stands for")
    add.add_argument("--item-id", dest="item_id", default=None)
    add.add_argument("--field", action="append", help="name=value, repeatable")

    st = row_args(sub.add_parser("set", help="change fields on a row"))
    st.add_argument("--field", action="append", required=True, help="name=value, repeatable")

    rk = row_args(sub.add_parser("rank", help="move a row and renumber the rest"))
    rk.add_argument("--to", required=True, type=int, help="the rank to move it to")

    row_args(sub.add_parser("done", help="mark a row done ON THIS LIST (row kept)"))
    row_args(sub.add_parser("drop", help="mark a row dropped (row kept)"))

    for name, helptext in (("show", "print rows joined live to their records"),
                           ("render", "the same join as a table")):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("list_uid")
        sp.add_argument("--as", dest="as_agent", default="unknown")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    dispatch = {"new": action_new, "add": action_add, "set": action_set,
                "rank": action_rank, "done": action_done, "drop": action_drop,
                "show": action_show, "render": action_render}
    handler = dispatch.get(args.action)
    if handler:
        return handler(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
