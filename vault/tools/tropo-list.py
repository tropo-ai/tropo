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
trigger_description: Reach for this to keep your working list and any other shared rows the graph cannot hold: a queue, a ledger, a checklist. At boot take over your working list's unfinished rows (show), then add, set, rank, done or drop a row as work is taken, changes, waits or finishes.
belt: true
belt_moment: create and change records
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
import json
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(STUDIO / "vault" / "tools"))

from lib import list_rows  # noqa: E402
from lib import origin_ids  # noqa: E402
from lib import release_pages_signal  # noqa: E402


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


def _yaml_value(value) -> str:
    """`_yaml_scalar`, and a sequence as a flow list of such scalars (`list_statuses`)."""
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_yaml_scalar(item) for item in value) + "]"
    return _yaml_scalar(value)


def stamp_front_matter(text: str, **fields) -> str:
    """`text` with front-matter values the TOOL owns replaced.

    Only keys already present are replaced; a key the template does not carry is
    appended before the closing fence. Values go through `_yaml_scalar` — see the
    note there for what a bare scalar cost. Text in, text out, so a caller that births
    a list inside a larger index transaction (a project's decision list,
    lib/project_decisions) stamps the same header this tool stamps.
    """
    if not text.startswith("---"):
        raise SystemExit("the list has no front matter to stamp")
    end = text.index("\n---", 3)
    head, body = text[4:end], text[end:]
    lines = head.splitlines()
    remaining = dict(fields)
    out = []
    for line in lines:
        key = line.split(":", 1)[0].strip() if ":" in line else ""
        if key in remaining:
            out.append(f"{key}: {_yaml_value(remaining.pop(key))}")
        else:
            out.append(line)
    for key, value in remaining.items():
        out.append(f"{key}: {_yaml_value(value)}")
    return "---\n" + "\n".join(out) + body


def _set_front_matter(path: Path, **fields) -> None:
    """Stamp the wrapper at `path` in place (`stamp_front_matter`)."""
    path.write_text(stamp_front_matter(path.read_text(encoding="utf-8"), **fields), encoding="utf-8")


def kind_fields(kind) -> dict:
    """The header a list of this kind is born with, beside its owner and data path.

    A decisions list (dev-spec f0152774be54) declares its four fixed statuses, and is shown
    as added: its rows carry no rank, and ranking them by id would put r10 before r2."""
    if not kind:
        return {}
    if kind == list_rows.DECISIONS_KIND:
        return {"list_kind": kind, "list_statuses": list(list_rows.DECISION_STATUSES),
                "list_order": "added"}
    if kind == list_rows.FACTS_KIND:  # Argus f015e647b443: no statuses to rewrite; its fields declared
        return {"list_kind": kind, "list_order": "added", "list_custom_fields": list(list_rows.FACTS_ROW_FIELDS)}
    return {"list_kind": kind}


#: What every generic gesture on a facts list is told (Argus f015e647b443): it names no row, source or reader.
FACTS_REFUSAL = ("REFUSED: this is a project's facts list; it is read and written only with "
                 "`python3 vault/tools/tropo-project.py facts <project>`. Nothing was written.")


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
    filled = fill_purpose_text(path.read_text(encoding="utf-8"), _working_purpose(agent))
    if filled is None:
        return False
    path.write_text(filled, encoding="utf-8")
    return True


def fill_purpose_text(text: str, purpose: str):
    """`text` with the Purpose placeholder replaced by `purpose`, or None when the placeholder is
    not found exactly once inside the Purpose section (see `_fill_working_purpose`). A project's
    decision list (lib/project_decisions) is the other list whose purpose the tool knows."""
    from lib.template_leg import REQUIRED_PLACEHOLDER_RE, SECTION_HEADING_RE

    headings = list(SECTION_HEADING_RE.finditer(text))
    for i, heading in enumerate(headings):
        if heading.group(2).strip() != "Purpose":
            continue
        start = heading.end()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        found = list(REQUIRED_PLACEHOLDER_RE.finditer(text, start, end))
        if len(found) != 1:
            return None
        match = found[0]
        return text[:match.start()] + purpose + text[match.end():]
    return None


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
    # --member-of (dev-spec f0152774be54): the list joins that project instead of the Studio
    # inbox. The minter's own fill checks the uid is a live project here, before any file is
    # written; without the flag the mint is exactly what it was.
    member_of = getattr(args, "member_of", None)
    fill = {"member_of": [member_of]} if member_of else None
    try:
        uid, wrapper = minter.mint_file(
            "list", author=author, title=args.title,
            activation_uid=args.activation_uid, studio_root=STUDIO, fill=fill)
    except minter.mint_fill.MintFillRefusal as refusal:
        raise SystemExit(f"ERROR: {refusal}. No list was minted.") from refusal
    wrapper = Path(wrapper)

    data_path = list_rows.data_path_for(STUDIO, uid)
    relative = data_path.relative_to(STUDIO).as_posix()

    # The two fields the TOOL owns, never the template's placeholder text.
    stamp = {"owner": args.as_agent, "data_path": relative}
    if args.kind:
        stamp.update(kind_fields(args.kind))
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
    if member_of:
        print(f"  member of: {member_of}")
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


# ─────────────────────────────────────────────────────────────────────────────
# v1.102 slice f015ead18727, contract items 1-3 and 7: RECORD A CHANGE ONCE.
#
# A row gesture that alters a row stamps WHEN (to the microsecond) and WHICH
# change it was, stores the basis the agent acted on, refreshes the rows index,
# and — on a working list — writes one attributable event carrying all of it.
# The row write always lands first and always stands: an event that fails is
# reported loudly with the command that re-sends it, never rolled into the row.
#
# THE IDENTITY IS NOT THE EVENT'S. Event ids are sequence-derived and a retry
# after a lost response would mint a new one, so the change carries its own id,
# a digest over (list, row, changed_at, what changed). Re-running a gesture that
# alters nothing looks that id up in the COMMITTED STREAM FILES (never an index,
# which lags per clone) and emits the missing event with the ORIGINAL id and
# time, or does nothing — and says which.
# ─────────────────────────────────────────────────────────────────────────────

ROW_CHANGED = "tropo.list.row_changed"
#: Exit code when the row was written and its event was not (contract item 2).
EVENT_NOT_RECORDED_EXIT = 3


def _utc_micro() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


#: Tool-written, yet part of what a change IS (f0151830c105 item 4): a new close reason
#: on a finished row is a change with its own identity and event.
IDENTITY_TOOL_FIELDS = frozenset({"item_close_reason"})


def _changed_fields(before, after) -> dict:
    """Fields whose value differs, tool stamps excluded: a stamp is not a change. The
    close reason is tool-written and still counts (f0151830c105 item 4)."""
    keys = (set(before) | set(after)) - (set(list_rows.TOOL_WRITTEN_ROW_FIELDS) - IDENTITY_TOOL_FIELDS)
    return {k: after.get(k) for k in sorted(keys) if before.get(k) != after.get(k)}


def _change_id(list_uid: str, item_id: str, changed_at: str, changed: dict,
               decision: dict | None = None) -> str:
    """A short digest over list, row, changed_at, the changed fields and the decision
    (12 hex). The decision is part of the change's identity (f0151830c105 item 4)."""
    import hashlib
    import json
    parts = [list_uid, str(item_id), changed_at, changed] + ([decision] if decision else [])
    payload = json.dumps(parts, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _headline(gesture: str, item_id, changed: dict, decision: dict | None) -> str:
    """`<verb> <item_id>: <changed field names>`, `; decision: <call>` when one rides
    (f0151830c105 item 1). Field NAMES only, never values, and never the list: the
    packet's activity block shows it to every viewer who may see the record, whether or
    not that viewer may see the list. A change of the decision alone names no field."""
    names = ", ".join(sorted(changed))
    text = f"{gesture} {item_id}: {names}" if names else f"{gesture} {item_id}"
    if decision:
        text += f"; decision: {decision['call']}"
    return text


def _check_decision_usage(args, header, row, *, gesture: str, working: bool, actor) -> None:
    """Every usage error --decision and --reason can make, BEFORE anything is written
    (f0151830c105 AC1): each names its flag, exits non-zero and leaves the list file as
    it was. The refusals name the irreversible harm they prevent: a decision recorded
    nowhere, or with no maker, cannot be corrected once the append-only bus carries it."""
    decision = getattr(args, "decision", None)
    reason = getattr(args, "reason", None)
    if reason is not None and "\n" in reason:
        raise SystemExit("ERROR: --reason is ONE line. A reason that needs a paragraph needs a "
                         "decision record, not a longer event. Nothing was written.")
    if reason is not None and not reason.strip():
        raise SystemExit("ERROR: --reason is empty: give one line of why, or leave --reason "
                         "out. Nothing was written.")
    if decision is None:
        if reason is not None and gesture in ("add", "set", "rank"):
            raise SystemExit(f"ERROR: --reason without --decision on {gesture}: a bare --reason "
                             f"belongs only to done and drop (why the row finished). Pass "
                             f"--decision with it, or drop it. Nothing was written.")
        return
    if not str(decision).strip():
        raise SystemExit("ERROR: --decision is empty: a decision is a call. Nothing was written.")
    if reason is None or not reason.strip():
        raise SystemExit("ERROR: --decision needs --reason: one line of why the call was made. "
                         "Nothing was written.")
    if not str(row.get("item_record") or "").strip():
        raise SystemExit("ERROR: --decision on a row with no item_record: a decision names the "
                         "work it governs, and this row names none. Nothing was written.")
    if not working:
        kind = header.get("list_kind") or "(none)"
        raise SystemExit(
            f"ERROR: --decision on a list whose list_kind is {kind!r}: only a working list "
            f"writes an event, so a decision here would be carried by none and invisible to "
            f"every other reader, a silent loss. For a decision about this row's record use: "
            f"python3 vault/tools/tropo-judgement.py decision --as <agent> --work "
            f"{row.get('item_record')} --call \"<call>\" --reason \"<why>\". Nothing was written.")
    if not actor:
        raise SystemExit("ERROR: --decision with no actor: pass --as (or set TROPO_AGENT). A "
                         "decision with no maker cannot be corrected once the append-only bus "
                         "carries it. Nothing was written.")


def _resolve_actor(args, header) -> tuple:
    """(actor, source) — `--as`, else TROPO_AGENT, else a working list's owner.

    Contract item 3: an actor that cannot be resolved is an error FOR THE EVENT
    (the row write stands) and is never emitted as "unknown".
    """
    import os
    if getattr(args, "as_agent", None):
        return args.as_agent, "as"
    if os.environ.get("TROPO_AGENT"):
        return os.environ["TROPO_AGENT"], "env"
    if header.get("list_kind") == "working" and header.get("owner"):
        return str(header["owner"]), "list-owner"
    return None, None


def _find_change_event(change_id: str):
    """The earliest committed event carrying this change id, or None.

    Stream files only, substring first and parsed where they match. When one
    change id has more than one event (the same agent re-sending from two
    clones), readers take the earliest.
    """
    import json
    from lib import event_identity
    found = None
    for _source, raw in event_identity.iter_raw_event_lines(STUDIO):
        if change_id not in raw or ROW_CHANGED not in raw:
            continue
        event = json.loads(raw)
        data = event.get("data") if isinstance(event, dict) else None
        if event.get("type") != ROW_CHANGED or not isinstance(data, dict):
            continue
        if data.get("change_id") != change_id:
            continue
        key = (str(event.get("time") or ""), event_identity.immutable_event_uid(event))
        if found is None or key < found[0]:
            found = (key, event)
    return found[1] if found else None


def _event_data(list_uid, row, *, actor_source, conflict=None, decision=None, headline=None) -> dict:
    """The event for a row's change: the row, and what the write stored beside it. The
    list is the wrapper's uid (f0151830c105 item 5); the decision and the headline are
    the write's, read from item_change_context, never rebuilt at a re-send."""
    data = {
        "list": list_uid, "row": str(row.get("item_id")),
        "change_id": row.get("item_change_id"), "changed_at": row.get("item_changed_at"),
        "next": row.get("item_text"), "why": row.get("item_why"),
        "depends_on": row.get("item_depends_on"), "status": row.get("item_status"),
        "rank": row.get("item_rank"), "basis": row.get("item_basis"),
        "actor_source": actor_source,
    }
    if conflict:
        data["conflict"] = conflict
    if decision:
        data["decision"] = dict(decision)
    if headline:
        data["headline"] = headline
    if row.get("item_close_reason"):
        data["close_reason"] = row["item_close_reason"]
    if row.get("item_record"):
        data["work"] = row["item_record"]
    return data


def _emit_row_changed(actor: str, data: dict) -> tuple:
    """(event_uid or None, error text) through the ONE door tropo-judgement.py uses:
    `event_types.check`, then the emit tool as a subprocess."""
    import json
    import subprocess
    from lib import event_types
    for complaint in event_types.check(ROW_CHANGED, data):
        print(f"WARN: {complaint}", file=sys.stderr)
    argv = [sys.executable, "-B", str(STUDIO / "vault" / "tools" / "tropo-emit-event.py"),
            "--type", ROW_CHANGED, "--source", f"/agents/{actor}", "--as", actor,
            "--lifecycle", "evergreen", "--data", json.dumps(data)]
    if data.get("work"):
        argv[argv.index("--data"):argv.index("--data")] = ["--work", data["work"]]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"{type(exc).__name__}: {exc}"
    if done.returncode != 0:
        return None, (done.stderr or done.stdout).strip()[-400:]
    try:
        emitted = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None, f"the emit tool printed no event: {done.stdout.strip()[-200:]}"
    return emitted.get("event_uid") or emitted.get("id"), ""


#: f015075f4be2 B7: the lists whose rows-index refresh failed in this process, so the release
#: pages are told (index_ok=False) instead of trusting an index the write could not refresh.
_ROWS_INDEX_FAILED: set = set()


def _refresh_rows_index(list_uid: str) -> None:
    """Contract item 7: the rows index follows the write. A failure warns and never
    undoes the row (AC5).

    The `--only` child is told (lib/release_pages_signal) that this gesture makes the one release-page call itself,
    `_refresh_release_pages` below, which covers the list too; without that the child made a second call of its own. On a path that never
    reaches that call (a plain list, a working list with no actor) the gesture makes it through `_refresh_release_pages_for_list` instead."""
    import subprocess
    tool = STUDIO / "vault" / "tools" / "tropo-rebuild-index.py"
    if not tool.is_file():
        print(f"WARN: rows index not refreshed for {list_uid}: no tropo-rebuild-index.py "
              f"in this Studio; the row IS written", file=sys.stderr)
        _ROWS_INDEX_FAILED.add(list_uid)
        return
    try:
        done = subprocess.run([sys.executable, "-B", str(tool), "--only", list_uid],
                              capture_output=True, text=True, timeout=300, cwd=STUDIO,
                              env=release_pages_signal.child_env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"WARN: rows index not refreshed for {list_uid} ({type(exc).__name__}); the row "
              f"IS written. Re-run: python3 vault/tools/tropo-rebuild-index.py --only {list_uid}",
              file=sys.stderr)
        _ROWS_INDEX_FAILED.add(list_uid)
        return
    if done.returncode != 0 or "[WARN] list_rows not refreshed" in (done.stdout + done.stderr):
        print(f"WARN: rows index not refreshed for {list_uid}; the row IS written. Re-run: "
              f"python3 vault/tools/tropo-rebuild-index.py --only {list_uid}\n"
              f"  {(done.stderr or done.stdout).strip()[-300:]}", file=sys.stderr)
        _ROWS_INDEX_FAILED.add(list_uid)


def _refresh_release_pages(before: dict, row: dict, *, index_ok: bool, list_uid: str | None = None) -> None:
    """The release pages after a row's change event (dev-spec f015075f4be2, B7).

    Touched is the record the row names, OLD and NEW (a row re-pointed away from a record
    must still refresh the page that showed it), and, when the gesture changed the row
    (`list_uid` given), the list itself: the call the `--only` child made for the list's
    own index row before A213 2664 made this the gesture's one call. A row naming no record
    and no list calls nothing.
    Advisory: it never raises into the gesture and prints nothing on stdout."""
    touched = [uid for uid in dict.fromkeys([str(list_uid or "").strip()]
                                            + [str(r.get("item_record") or "").strip() for r in (before, row)]) if uid]
    if not touched:
        return
    try:
        from lib import release_board_refresh
        release_board_refresh.refresh_after_write(STUDIO, touched, gesture="list", index_ok=index_ok)
    except Exception as exc:  # noqa: BLE001 - a release page is never the gate
        print(f"release pages: not refreshed ({type(exc).__name__}); repair: "
              f"python3 vault/tools/tropo-render-roadmap.py --refresh-releases", file=sys.stderr)


def _refresh_release_pages_for_list(list_uid: str) -> None:
    """The gesture's one release-page call on a path that never reaches its change event (A213 2674).

    `_refresh_rows_index` silences its `--only` child on every rows-index refresh, because the gesture makes the one call itself after the row's
    change event. A PLAIN list sends no event, and a WORKING list with no actor stops before it, so on those two paths the gesture makes that call
    here instead, and it covers exactly what the silenced child's call covered at 9a0190574: the list uid alone, never the record the row names.
    Every early return after a rows-index refresh must come through here."""
    _refresh_release_pages({}, {}, index_ok=list_uid not in _ROWS_INDEX_FAILED, list_uid=list_uid)


def _judgment_line(root, event_uid: str) -> str:
    """'<type> <event> by <who> at <time>' for a judgment the warning names."""
    import json
    from lib import event_identity
    for _source, raw in event_identity.iter_raw_event_lines(root):
        if event_uid not in raw:
            continue
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if event_identity.immutable_event_uid(event) != event_uid:
            continue
        data = event.get("data") or {}
        folded = data.get("decision") if isinstance(data.get("decision"), dict) else {}
        # A decision folded into a row change names its maker inside data.decision
        # (f0151830c105 item 5), never at the top level: without this the line named a
        # bare source path.
        who = (data.get("said_by") or data.get("made_by") or folded.get("made_by")
               or data.get("recorded_by") or event.get("source"))
        return f"{event.get('type')} {event_uid} by {who} at {event.get('time')}"
    return event_uid


def _send_change(list_uid, row, actor, actor_source) -> tuple:
    """(event_uid or None, error): THE one emit of a row's change, the gesture's own or a
    re-send. Built from the row and what its write stored (item_change_context): its
    actor source, conflict, decision and headline. Never from later state."""
    context = row.get("item_change_context") if isinstance(row.get("item_change_context"), dict) else {}
    data = _event_data(list_uid, row, actor_source=context.get("actor_source") or actor_source,
                       conflict=context.get("conflict"), decision=context.get("decision"),
                       headline=context.get("headline"))
    # ONE SEND PER CHANGE (task f015a0d57277): looked for and emitted under the change's own send lock, by the
    # gesture's send and every re-send alike, so a re-send run in the window before the gesture's own emit and that
    # emit never both go out. The second to take the lock finds the first's event and sends nothing.
    change_id = str(row.get("item_change_id") or "")
    try:
        with list_rows.change_lock(STUDIO, change_id, LIST_LOCK_TIMEOUT_S):
            already = _find_change_event(change_id)
            if already is not None:
                from lib import event_identity
                return event_identity.immutable_event_uid(already), ""
            event_uid, error = _emit_row_changed(actor, data)
    except list_rows.ChangeLockBusy:
        return None, (f"another run held change {change_id}'s send lock for {LIST_LOCK_TIMEOUT_S:g} seconds and may be "
                      f"sending it")
    return event_uid, error


def _resend_blocker(row, actor) -> str | None:
    """Why this caller cannot re-send the row's current change, or None. An event on the
    append-only bus names who made the change and cannot be corrected afterwards, so a
    re-send never re-attributes one, and never goes out with no actor."""
    context = row.get("item_change_context") if isinstance(row.get("item_change_context"), dict) else {}
    recorded_actor = context.get("actor")
    if recorded_actor and actor != recorded_actor:
        return (f"change {row.get('item_change_id')} was made by {recorded_actor}; only its maker "
                f"re-sends it")
    if not actor:
        return "no actor (pass --as, set TROPO_AGENT, or give the list an owner)"
    return None


def _record_gesture(args, header, data_path, row, before, *, rebase, verb, gesture,
                    passed_basis=None) -> int:
    """Everything after a gesture has shaped `row`: stamp, save, index, event.

    `before` is the row as it was (an empty dict for add). Returns the exit code.
    `gesture` names the verb the headline carries (add, set, rank, done, drop).
    `rebase` applies the gesture to the rows AS THEY ARE when the lock is held, and
    returns the rows to write (task f01526afb440); it raises `_Replan` when the row this
    gesture shaped has changed since it was read. `verb` may be a callable, read only
    after the write lands, for a gesture whose words depend on what landed.
    """
    # The list is the WRAPPER's uid everywhere a reader keys on it: data.list, the change
    # id and the row's own-decision key (f0151830c105 item 5). The argument as typed may
    # be a prefix or a filename slug that _load_list's glob accepted.
    list_uid = str(header.get("uid") or args.list_uid)
    working = header.get("list_kind") == "working"
    conflict = None
    actor, actor_source = _resolve_actor(args, header)
    _check_decision_usage(args, header, row, gesture=gesture, working=working, actor=actor)
    decision = ({"call": args.decision, "reason": args.reason, "made_by": actor}
                if getattr(args, "decision", None) is not None else None)
    owner = str(header.get("owner") or "")
    if working and actor and owner and actor != owner:
        # Proceeds and warns (f0151830c105 item 6); a shared queue never warns.
        print(f"WARN: {actor} is changing a row on {owner}'s working list {list_uid}.",
              file=sys.stderr)
    changed = _changed_fields(before, row)
    before_context = (before.get("item_change_context")
                      if isinstance(before.get("item_change_context"), dict) else {})
    # A call is IDENTICAL to the row's current change when it changes no field and the
    # decision it passes (if any) is the one that change holds (f0151830c105 item 4).
    decision_differs = decision is not None and decision != before_context.get("decision")
    is_change = bool(changed) or decision_differs
    decisions = header.get("list_kind") == list_rows.DECISIONS_KIND
    if working and is_change and before.get("item_change_id") and (
            decision is not None or before_context.get("decision")):
        # A decision is never back-dated and never lost (AC3(iv), (vi)): the row's
        # unrecorded change goes out FIRST, under its own identity and time.
        pending = before["item_change_id"]
        if _find_change_event(pending) is None:
            blocker = _resend_blocker(before, actor)
            event_uid, error = (None, blocker) if blocker else _send_change(
                list_uid, before, actor, actor_source)
            maker = before_context.get("actor")
            resend_command = (f"python3 vault/tools/tropo-list.py set {list_uid} "
                              f"{before.get('item_id')} --as {maker or '<agent>'}")
            if event_uid is None and before_context.get("decision"):
                # The irreversible harm (deb77758): writing over item_change_id and
                # item_change_context would destroy the only copy of a decision that
                # no event yet carries.
                print(f"WARN: change {pending} holds a decision no event carries, and it could "
                      f"not be re-sent ({error}). Nothing was written. Re-send it first: "
                      f"{resend_command}", file=sys.stderr)
                return EVENT_NOT_RECORDED_EXIT
            if event_uid is None:
                print(f"WARN: superseding unrecorded change {pending}"
                      + (f" by {maker}" if maker else "")
                      + f" ({error}); this change carries the row's whole state.", file=sys.stderr)
            else:
                print(f"  re-sent change {pending} as {event_uid} before this one")

    if is_change:
        records = list_rows._Records(STUDIO)
        record = str(row.get("item_record") or "").strip()
        own_row = list_rows.own_row_key(list_uid, row)
        judgments = None
        if record:
            judgments = list_rows.read_judgments(STUDIO, list_rows.judgment_scope(
                STUDIO, record, row.get("item_depends_on"), records=records), own_row=own_row)
        current = list_rows.basis_token(STUDIO, row, source="agent" if passed_basis else "write-time",
                                        records=records, judgments=judgments, own_row=own_row)
        if passed_basis and current != list_rows.BASIS_NONE and not list_rows.same_basis(passed_basis, current):
            differences = list_rows.basis_diff(passed_basis, current)
            print(f"WARN: row {row.get('item_id')} on {list_uid}: what you read is no longer current.",
                  file=sys.stderr)
            for line in differences:
                if line.startswith("judgment: ") and judgments and judgments.get("latest"):
                    from lib import event_identity
                    newer = event_identity.immutable_event_uid(judgments["latest"])
                    line += f"  ({_judgment_line(STUDIO, newer)})"
                print(f"  {line}", file=sys.stderr)
            conflict = {"passed": passed_basis, "changed": differences}
            # What the agent ACTED on is what it read, so that is what the row keeps.
            row["item_basis"] = "agent:" + passed_basis.partition(":")[2]
        else:
            row["item_basis"] = current
        row["item_changed_at"] = _utc_micro()
        row["item_change_id"] = _change_id(list_uid, row.get("item_id"), row["item_changed_at"],
                                           changed, decision)
        # WHAT THIS WRITE KNEW, kept with the change it describes (Argus A199's route
        # 1585, from Metis G147's probe 811). The event is the only other place these
        # live, and a lost event would take them with it: a re-send rebuilt from the
        # row alone dropped the conflict, and one run by another agent re-attributed
        # the change. The re-send reads this; it never reconstructs against later state.
        # f0151830c105: the decision and the headline live here too, for the same reason.
        row["item_change_context"] = {"actor": actor, "actor_source": actor_source,
                                      **({"conflict": conflict} if conflict else {}),
                                      **({"decision": decision} if decision else {}),
                                      "headline": _headline(gesture, row.get("item_id"), changed,
                                                            decision)}
        if decisions:
            from lib import project_decisions
            row[project_decisions.LOG_FIELD] = [*(before.get(project_decisions.LOG_FIELD) or []),
                                                project_decisions.change_record(
                list_uid, row.get("item_id"), change_id=row["item_change_id"], changed_at=row["item_changed_at"],
                status=row.get("item_status"), names=sorted(changed), actor=actor, tool="tropo-list",
                sender=project_decisions.sender_for(
                    STUDIO, actor, project_decisions._project_of(STUDIO, list_uid) or list_uid))]
            plain_rebase = rebase

            def rebase(fresh):
                # The send lock of this fresh change id, taken inside the list lock before the file is replaced and
                # held through the send (AC21): after the rebase, which may renumber an added row.
                rows = plain_rebase(fresh)
                project_decisions.hold_fresh(STUDIO, _HELD_SENDS, row[project_decisions.LOG_FIELD][-1:])
                return rows
    # THE ONE WRITE, under the lock (task f01526afb440): re-read the rows, apply this one
    # gesture to them as they are now, replace the file. Nothing else runs under it: the
    # index refresh, the release pages and the event all come after the with, because a
    # real write spends 43 to 75 seconds in those and the workspace lock is shared.
    with _list_lock(args, data_path):
        rows = rebase(list_rows.read_rows(data_path))
        _save(data_path, header, rows)
    if is_change:
        _refresh_rows_index(list_uid)
    _emit_warnings(row, header, list_uid)
    print(f"[DONE] {verb() if callable(verb) else verb}")
    if decisions:
        if is_change and before.get("item_status") == "accepted":
            # AC11: a plain gesture on an accepted decision proceeds, loudly, once, after the write; its change record
            # (and, where the log may carry it, its event) is the journal of the rewrite. Nothing claims the row is
            # protected: propose and accept are how a decision is meant to change.
            print(f"WARN: row {row.get('item_id')} of decision list {list_uid} is an accepted decision, and this "
                  f"{gesture} rewrote {', '.join(sorted(changed)) or 'it'} outside the decision gestures (propose, "
                  f"accept). The row IS written; its change record keeps who rewrote it and when. To change a decision, "
                  f"propose the change and have its owner accept it.", file=sys.stderr)
        return _decision_events(list_uid, row, is_change, actor)
    if not working:
        if is_change:
            _refresh_release_pages_for_list(list_uid)   # a plain list sends no event: this is the gesture's one call
        return 0

    context = row.get("item_change_context") if isinstance(row.get("item_change_context"), dict) else {}
    recorded_actor = context.get("actor")
    resend = f"python3 vault/tools/tropo-list.py set {list_uid} {row.get('item_id')}" + (
        f" --as {recorded_actor or actor}" if (recorded_actor or actor) else " --as <agent>")
    change_id = row.get("item_change_id")
    if not is_change:
        if not change_id:
            print(f"  no change, and this row carries no recorded change to re-send")
            return 0
        existing = _find_change_event(change_id)
        if existing is not None:
            from lib import event_identity
            print(f"  no change; change {change_id} is already recorded as "
                  f"{event_identity.immutable_event_uid(existing)}")
            return 0
        blocker = _resend_blocker(row, actor)
        if blocker and recorded_actor:
            print(f"WARN: change {change_id} is not recorded; {blocker}. Re-send: {resend}",
                  file=sys.stderr)
            return EVENT_NOT_RECORDED_EXIT
    if not actor:
        print(f"WARN: row written, event NOT recorded: no actor (pass --as, set TROPO_AGENT, or "
              f"give the list an owner). Re-send: {resend}", file=sys.stderr)
        if is_change:
            _refresh_release_pages_for_list(list_uid)   # no event without an actor: this is the gesture's one call
        return EVENT_NOT_RECORDED_EXIT
    event_uid, error = _send_change(list_uid, row, actor, actor_source)
    _refresh_release_pages(before, row, index_ok=list_uid not in _ROWS_INDEX_FAILED, list_uid=list_uid if is_change else None)
    if event_uid is None:
        print(f"WARN: row written, event NOT recorded ({error}). Re-send: {resend}", file=sys.stderr)
        return EVENT_NOT_RECORDED_EXIT
    print(f"  {'re-sent' if not is_change else 'recorded'} change {change_id} as {event_uid}")
    return 0


#: The send locks a decisions gesture holds from its file replacement until its send is done (AC21).
_HELD_SENDS = ExitStack()


def _decision_events(list_uid, row, is_change, actor) -> int:
    """After a decisions-list write (f0152774be54 AC21): send this change's pointer-only event; with no change (`set`
    with no field), finish whatever the row's records still owe the log. The row is written either way; a send not
    made exits 3 with the command that makes it."""
    from lib import project_decisions
    resend = f"python3 vault/tools/tropo-list.py set {list_uid} {row.get('item_id')} --as {actor or '<agent>'}"
    try:
        if is_change:
            record = row[project_decisions.LOG_FIELD][-1]
            _refresh_release_pages_for_list(list_uid)
            if not actor:
                # The write stands, as it did before this build; its event names who made it, and nobody was named
                # (no --as, no TROPO_AGENT): said apart from the write, with the command that sends it (Argus A227).
                print(f"WARN: row written, event NOT recorded: no actor (pass --as, or set TROPO_AGENT). Re-send: "
                      f"{resend}", file=sys.stderr)
                return EVENT_NOT_RECORDED_EXIT
            sent, failed = project_decisions.send_held(STUDIO, [record])
            if failed:
                print(f"WARN: row written, event NOT recorded ({failed[record['change_id']]}). Re-send: {resend}",
                      file=sys.stderr)
                return EVENT_NOT_RECORDED_EXIT
            print(f"  recorded change {record['change_id']} as {sent[record['change_id']]}")
            return 0
    finally:
        _HELD_SENDS.close()
    results = project_decisions.resend_row(STUDIO, list_uid, row, actor)
    if not results:
        print("  no change, and this row carries no recorded change to re-send")
        return 0
    code = 0
    for change, outcome, detail in results:
        if outcome == "recorded":
            print(f"  no change; change {change} is already recorded as {detail}")
        elif outcome == "re-sent":
            print(f"  re-sent change {change} as {detail}")
        elif outcome == "in flight":
            print(f"  change {change} is being sent now by the run that made it; nothing to re-send")
        elif outcome == "not yours":
            print(f"WARN: change {change} is not recorded; it was made by {detail}; only its maker re-sends it. "
                  f"Re-send: python3 vault/tools/tropo-list.py set {list_uid} {row.get('item_id')} --as {detail}",
                  file=sys.stderr)
            code = EVENT_NOT_RECORDED_EXIT
        else:
            print(f"WARN: change {change} is not recorded ({detail}). Re-send: {resend}", file=sys.stderr)
            code = EVENT_NOT_RECORDED_EXIT
    return code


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
    if header.get("list_kind") == list_rows.FACTS_KIND:
        raise SystemExit(FACTS_REFUSAL)  # before any row is read: set, add, drop, done, rank, show and render alike
    data_path = STUDIO / header.get("data_path", f"vault/lists/{uid}.jsonl")
    return wrapper, header, data_path, list_rows.read_rows(data_path)


def _save(data_path, header, rows) -> None:
    """Write rows back in LIST ORDER — the order is a property of the file, not
    of the last gesture that happened to touch it."""
    list_rows.write_rows(data_path, list_rows.order_rows(rows, header.get("list_order")))


# ─────────────────────────────────────────────────────────────────────────────
# Task f01526afb440: CONCURRENT WRITERS LOST ROWS.
#
# Eight concurrent `add`s on a 35-row list each printed [DONE] and the file then held
# 36 rows; every lost write still sent its change event. Each gesture read the file,
# shaped its row, and rewrote the whole file from what it had read, so the last
# writer's rows replaced everyone else's.
#
# THE CURE, in two halves. A gesture still plans outside any lock: it reads, checks,
# shapes and stamps its row, which can read the whole event bus. Then, under the
# workspace lock, it RE-READS the rows, applies its one change to the rows as they are
# now (`rebase`), and replaces the file; nothing else is held. A row this gesture
# shaped that changed in between is never overwritten: the gesture plans again from
# the file as it is (`_Replan`). An add whose generated id was taken meanwhile takes
# the next free one instead, when nothing it stamped depended on the id beyond the id
# itself.
# ─────────────────────────────────────────────────────────────────────────────

#: How long a row gesture waits for the lock, and keeps re-planning, before it fails
#: writing nothing. The lock is held for one re-read and one file replace, so a wait
#: this long means a stuck holder, not a busy one.
LIST_LOCK_TIMEOUT_S = 30.0


class _Replan(Exception):
    """The row this gesture shaped changed before it took the lock: plan again from the
    file as it is now, outside the lock."""

    def __init__(self, why: str, data_path):
        super().__init__(why)
        self.data_path = data_path


def _lock_deadline(args) -> float:
    import time
    deadline = getattr(args, "_lock_deadline", None)
    if deadline is None:
        deadline = args._lock_deadline = time.monotonic() + LIST_LOCK_TIMEOUT_S
    return deadline


def _not_written(data_path, why: str) -> SystemExit:
    try:
        where = Path(data_path).relative_to(STUDIO).as_posix()
    except ValueError:
        where = str(data_path)
    return SystemExit(f"ERROR: {where} was not written: {why}. This change was not written "
                      f"and its event was not sent. Run the same command again.")


@contextmanager
def _list_lock(args, data_path):
    """THIS LIST'S OWN LOCK, waited for until the gesture's deadline. A wait that runs out
    is a loud failure with nothing written: never a [DONE], never an event.

    Not the workspace lock (`ignition.lock`). That one is the spec lock's and the release
    lock's, taken non-blocking for a whole re-scan, plan and commit, on the premise that
    ignitions are rare and short: a list write holding it would make an ignition refuse
    outright, and an ignition holding it would stall a list write for its whole span.
    Only this tool writes `vault/lists/`, so one lock per list is all the exclusion the
    write needs, and two lists never wait on each other."""
    import time
    from lib import lock_transaction
    stack = ExitStack()
    held = lock_transaction.LOCK_JOURNAL_DIR / f"list-{Path(data_path).stem}.lock"
    try:
        stack.enter_context(lock_transaction.exclusive_workspace_lock(
            timeout_s=max(0.0, _lock_deadline(args) - time.monotonic()), path=held))
    except lock_transaction.LockContention as exc:
        try:
            held = held.relative_to(STUDIO)
        except ValueError:
            pass
        raise _not_written(data_path, f"another process held this list's lock ({held}) "
                                      f"for {LIST_LOCK_TIMEOUT_S:g} seconds") from exc
    with stack:
        yield


def _replanning(args, plan) -> int:
    """Run a gesture's plan, and run it again from the file as it is now each time its
    row changed before it took the lock, until the gesture's deadline.

    The deadline starts when the gesture first ASKS for the lock (`_list_lock`), never when
    it starts planning: a plan can run the pending re-send's emit, which on a real Studio
    takes most of the bound, and ordinary contention afterwards would then fail at once
    (independent review R1). A re-plan only follows a rebase, which runs inside the lock,
    so the deadline already exists by the time one is raised."""
    import time
    while True:
        try:
            return plan()
        except _Replan as why:
            if time.monotonic() >= _lock_deadline(args):
                raise _not_written(why.data_path, f"{why}, and it kept changing for "
                                                  f"{LIST_LOCK_TIMEOUT_S:g} seconds") from why


def _same_row(fresh, row):
    """The first fresh row with this row's item id, as `_find` picks it, or None."""
    return next((r for r in fresh if str(r.get("item_id")) == str(row.get("item_id"))), None)


def _rebase_row(data_path, row, before):
    """set, done and drop: put the shaped row in place of the fresh one, which must still
    be the row this gesture read."""
    def rebase(fresh):
        current = _same_row(fresh, before)
        if current != before:
            raise _Replan(f"row {before.get('item_id')} changed after this gesture read it", data_path)
        return [row if r is current else r for r in fresh]
    return rebase


def _emit_warnings(row, header, uid) -> None:
    for line in list_rows.row_warnings(row, list_header=header, list_uid=uid):
        print(line, file=sys.stderr)


def _apply_fields(row, pairs, header=None):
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
    # tool's own, so `caller_supplied=False`. The header goes with it: without it a
    # name the list declares in `list_custom_fields` was refused as undeclared, so no
    # custom field could ever be written (metis-g156, 2026-10-16).
    list_rows.validate_row(row, list_header=header, caller_supplied=False)
    return row


def _item_id_taken(item_id) -> SystemExit:
    # One item id names one row (f0151830c105 item 5): a second row under an id is a
    # row no later gesture can reach (_find returns the first), and the own-decision
    # rule would read the two as one.
    return SystemExit(f"ERROR: --item-id {item_id} already names a row on this list "
                      f"(row {item_id}). Pass another id, or none to have one generated. "
                      f"Nothing was written.")


def _renumber_added_row(row, list_uid, item_id) -> None:
    """An added row's generated id was taken by another writer before this one took the
    lock: give it the next free id, and the change id and headline that name it, exactly
    as _record_gesture computes them (before is empty for add, and the tool stamps are
    not part of what changed)."""
    row["item_id"] = item_id
    context = row.get("item_change_context") if isinstance(row.get("item_change_context"), dict) else {}
    decision = context.get("decision")
    changed = _changed_fields({}, row)
    row["item_change_id"] = _change_id(list_uid, item_id, row["item_changed_at"], changed, decision)
    context["headline"] = _headline("add", item_id, changed, decision)
    for record in row.get("item_change_log") or []:   # a decisions row's one record names the row and change too
        record.update(row=str(item_id), change_id=row["item_change_id"])


def action_add(args) -> int:
    return _replanning(args, lambda: _add(args))


def _add(args) -> int:
    _w, header, data_path, rows = _load_list(args.list_uid)
    if args.item_id and any(str(existing.get("item_id")) == str(args.item_id) for existing in rows):
        raise _item_id_taken(args.item_id)
    # The next id is taken above origin's copy of this list too, and a list that lacks an id origin holds is refused
    # (f015be998a98): a rewound file would otherwise re-mint r<n> for a row origin already has.
    minted = origin_ids.next_row_id(STUDIO, data_path, rows)
    if minted.refusal:
        raise SystemExit(f"ERROR: {minted.refusal}")
    row = {"item_id": args.item_id or minted.item_id}
    if args.text:
        row["item_text"] = args.text
    if args.record:
        row["item_record"] = args.record
    _apply_fields(row, args.field, header)
    # Tool-written, AFTER validation so a caller can never smuggle them in.
    row["item_added_date"] = _utc_date()
    row["item_added_by"] = _resolve_actor(args, header)[0] or "unknown"
    list_uid = str(header.get("uid") or args.list_uid)

    def rebase(fresh):
        if _same_row(fresh, row) is None:
            return fresh + [row]
        if args.item_id:
            raise _item_id_taken(args.item_id)
        if row.get("item_record"):
            # The basis was read with this id as the row's own (own_row_key), and the id
            # now names another writer's row: read the world again rather than guess.
            raise _Replan(f"id {row['item_id']} was taken by another writer", data_path)
        # Above every id the fresh file holds, and never below the planned one, which
        # already stood above origin's copy (f015be998a98).
        planned = int(str(row["item_id"])[1:])
        fresh_next = int(list_rows.next_item_id(fresh)[1:])
        _renumber_added_row(row, list_uid, f"r{max(planned, fresh_next)}")
        return fresh + [row]

    return _record_gesture(args, header, data_path, row, {}, rebase=rebase,
                           verb=lambda: f"added {row['item_id']} to {args.list_uid}", gesture="add")


def _find(rows, item_id):
    for row in rows:
        if str(row.get("item_id")) == str(item_id):
            return row
    raise SystemExit(f"ERROR: no row {item_id!r} on this list")


def action_set(args) -> int:
    """Change fields on a row. With no --field it changes nothing, and so is the
    re-send: a lost event for the row's current change is found missing and sent."""
    return _replanning(args, lambda: _set(args))


def _set(args) -> int:
    _w, header, data_path, rows = _load_list(args.list_uid)
    row = _find(rows, args.item_id)
    before = dict(row)
    _apply_fields(row, args.field, header)
    passed = getattr(args, "basis", None)
    if passed is not None and list_rows.parse_basis(passed)[0] is None:
        raise SystemExit(f"ERROR: --basis {passed!r} is not a basis token; pass the item_basis "
                         f"a view printed (it starts with agent: or write-time:)")
    return _record_gesture(args, header, data_path, row, before,
                           rebase=_rebase_row(data_path, row, before),
                           verb=f"set {row['item_id']} on {args.list_uid}", gesture="set",
                           passed_basis=passed)


def _renumber(rows, target, where) -> list:
    """`rows` in rank order with `target` moved to `where`, every rank renumbered."""
    ordered = [r for r in list_rows.order_rows(rows, "item_rank") if r is not target]
    ordered.insert(where - 1, target)
    for position, row in enumerate(ordered, 1):
        row["item_rank"] = position
    return ordered


def action_rank(args) -> int:
    """Move a row to a rank and RENUMBER the rest (AC2).

    Renumbering is the part an append-only writer cannot fake: every other row's
    rank changes, so the whole file must be rewritten and the old line cannot
    survive anywhere in it.
    """
    return _replanning(args, lambda: _rank(args))


def _rank(args) -> int:
    _w, header, data_path, rows = _load_list(args.list_uid)
    target = _find(rows, args.item_id)
    before = dict(target)
    where = max(1, min(int(args.to), len(rows)))
    ordered = _renumber(rows, target, where)

    def rebase(fresh):
        # The renumbering is applied to the rows as they are now. The moved row must be
        # the row this gesture read, and the count the one its words name.
        current = _same_row(fresh, before)
        if current != before or len(fresh) != len(ordered):
            raise _Replan(f"the rows of {args.list_uid} changed after this rank read them", data_path)
        return _renumber([target if r is current else r for r in fresh], target, where)

    # One event, for the row the gesture moved. The others were renumbered as a
    # consequence; their new ranks are on the rows, and the target's event says why.
    return _record_gesture(args, header, data_path, target, before, rebase=rebase,
                           verb=f"{args.item_id} is now rank {where} on {args.list_uid}; "
                                f"{len(ordered)} row(s) renumbered", gesture="rank")


def _finish(args, status) -> int:
    """done and drop KEEP the row (AC2): finished is a state a row carries, never
    an absence. A removed row loses why it existed and what it pointed at."""
    return _replanning(args, lambda: _finish_once(args, status))


def _finish_once(args, status) -> int:
    _w, header, data_path, rows = _load_list(args.list_uid)
    row = _find(rows, args.item_id)
    before = dict(row)
    if row.get("item_status") != status:
        # Re-running done on a done row keeps its original date: nothing happened.
        row["item_status"] = status
        row["item_done_date"] = _utc_date()
    if args.reason is not None:
        # Why the row FINISHED, beside why it was started, which stays as it is
        # (f0151830c105 AC4). With --decision this is the decision's reason too. A bad
        # reason is refused by name in _record_gesture before anything is saved.
        row["item_close_reason"] = args.reason
    return _record_gesture(args, header, data_path, row, before,
                           rebase=_rebase_row(data_path, row, before),
                           verb=f"{row['item_id']} is {status} on {args.list_uid} (row kept)",
                           gesture="done" if status == "done" else "drop")


def action_done(args) -> int:
    return _finish(args, "done")


def action_drop(args) -> int:
    return _finish(args, "dropped")


def _fmt(value):
    return "" if value is None else str(value)


#: Printed under a row by `show` when the row holds a value (dev-spec f0152774be54).
SHOWN_ROW_FIELDS = ("item_relates_to", "item_evidence", "item_why")
#: Carried by every row of `show --json`, null where the row has none (f0152774be54 AC4).
SHOW_JSON_KEYS = ("item_id", "item_text", "item_owner", "item_status", "item_relates_to", "item_evidence",
                  "item_why")


def _show_stale(list_uid: str, open_rows: list) -> int:
    """`show --stale`: the open rows whose record is already done, closed or archived, one per row with why and who closed it.

    READ-ONLY, and it closes nothing: a row done never closes its record and a record closing never touches the rows that point at it,
    so rows outlive their records; but a done record does not always mean a row's own remaining work is done (a handoff row can name a
    record in passing), so the owner reads each row and closes the finished ones with `done`. A row whose record cannot be read is not
    called stale, only counted: "I cannot see" is never "it is finished"."""
    from lib.open_work import is_closed
    stale, missing = [], []
    for row in open_rows:
        joined = list_rows.join_row(STUDIO, row)
        if not joined["record_uid"]:
            continue
        if joined["record_missing"]:
            missing.append(row)
        elif is_closed({"status": joined["record"].get("status", ""), "state": joined["record"].get("state", "")}):
            stale.append((row, joined["record_uid"], joined["record"]))
    print(f"{list_uid} — {len(stale)} open row(s) point at a record that is already done or closed (of {len(open_rows)} open); "
          f"read-only, nothing was changed")
    if not stale:
        print("no open row points at a record that is already done or closed")
    for row, uid, facts in stale:
        bits = [f"status {facts.get('status', '?')}"]
        if str(facts.get("state", "")).strip().casefold() == "archived":
            bits.append("archived")
        if facts.get("resolution"):
            bits.append(f"resolution {facts['resolution']}")
        if facts.get("closed_by"):
            bits.append(f"closed by {facts['closed_by']}")
        if facts.get("closed_at"):
            bits.append(f"closed {str(facts['closed_at'])[:10]}")
        print(f"  {row.get('item_id')}  {facts.get('title') or uid}  ({facts.get('type', '?')})  [record {uid}: {', '.join(bits)}]")
        text = " ".join(str(row.get("item_text") or "").split())
        if text:
            print(f"      row's words: {text[:200]}{'…' if len(text) > 200 else ''}")
    if missing:
        print(f"{len(missing)} open row(s) point at a record that was not found; not called stale: "
              f"{', '.join(str(r.get('item_id')) for r in missing)}")
    if stale:
        print(f"Close one you have read: python3 vault/tools/tropo-list.py done {list_uid} <row> --as <you> --reason \"...\"  "
              f"(never closed for you: a done record does not always mean the row's own work is done)")
    return 0


def action_show(args) -> int:
    """AC4 — print each row joined LIVE to the record it points at.

    The record's title, status and owner come from its source front matter AT
    SHOW TIME, never from a copy on the row. Where a row shadows a record field,
    BOTH print, labelled by whose fact each is, and a difference is marked with
    `!=` — guard rail 1 made visible rather than merely documented.
    """
    _w, header, _data, rows = _load_list(args.list_uid)
    ordered = _readable(args, header, rows)
    as_json = bool(getattr(args, "json", False))
    if not ordered and not as_json:
        print(f"{args.list_uid}: no rows")
        return 0

    # --open hides the finished rows (f01595b068c6); --stale lists the open rows whose record is already done or closed
    # (f015858c2ab1) and implies --open. Both read the rows through the reader above; neither writes anything.
    only_stale = bool(getattr(args, "stale", False))
    only_open = bool(getattr(args, "open", False)) or only_stale
    if only_open:
        ordered = [r for r in ordered if str(r.get("item_status") or "") not in list_rows.FINISHED_STATUSES]
        # f0152774be54: a list of kind decisions finishes two more statuses, superseded and declined, for that kind
        # only; the shared set above is what every other kind reads, unchanged.
        ordered = [r for r in ordered if str(r.get("item_status") or "") not in list_rows.finished_statuses(header)]
    if only_stale:
        return _show_stale(args.list_uid, ordered)
    if as_json:
        # f0152774be54 AC4: every row carries the seven decision keys, null where the row has none, beside its own fields.
        print(json.dumps({"list": str(header.get("uid") or args.list_uid), "list_kind": header.get("list_kind"),
                          "open_only": only_open,
                          "rows": [{**row, **{k: row.get(k) for k in SHOW_JSON_KEYS}} for row in ordered]},
                         ensure_ascii=False))
        return 0

    word = "open row(s)" if only_open else "row(s)"
    print(f"{args.list_uid} — {len(ordered)} {word}, order {header.get('list_order', 'added')}")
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
        elif row.get("withheld"):
            head += f"  (withheld: {row['withheld']})"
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

        # f0152774be54: what a row relates to, its evidence and its reason were stored and never printed.
        for field in SHOWN_ROW_FIELDS:
            value = row.get(field)
            if value in (None, "", [], {}):
                continue
            shown = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
            print(f"      {field}: {shown}")

        missing = [f for f in required if not str(row.get(f) or "").strip()]
        if missing and not row.get("withheld"):
            print(f"      [needs] {', '.join(missing)} — required by this list")
    return 0


def _readable(args, header, rows) -> list:
    """The rows a view prints, in list order. A list of kind decisions gets them from the one gate,
    lib/project_decisions.readable_rows (f0152774be54): the caller (`--as`; no caller when none is given) must be
    able to read the list and its project, else the refusal and exit 1; then source disclosure per row; and a
    decision row never brings the record it names into the view. Every other kind: the stored rows, unchanged."""
    if header.get("list_kind") != list_rows.DECISIONS_KIND:
        return list_rows.order_rows(rows, header.get("list_order"))
    from lib import project_decisions
    viewer = None
    requested = str(getattr(args, "as_agent", "") or "").strip()
    if requested and requested != "unknown":
        try:
            from lib.project_inbox import _tool
            viewer, _slug = _tool("tropo-project").actor_identity(STUDIO, requested, None)
        except Exception:  # noqa: BLE001 - a caller who cannot be resolved is no caller, and is refused
            viewer = None
    try:
        _header, readable = project_decisions.readable_rows(STUDIO, viewer, str(header.get("uid") or args.list_uid))
    except project_decisions.DecisionListError as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    return readable


def action_render(args) -> int:
    """AC4's second half: the same live join as a table a human reads.

    Columns come from `list_fields` when the list declares them, so the list
    decides its own shape rather than the tool guessing.
    """
    _w, header, _data, rows = _load_list(args.list_uid)
    ordered = _readable(args, header, rows)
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
    new.add_argument("--kind", default=None, choices=["working", list_rows.DECISIONS_KIND],
                     help="'working' for an agent's own to-do list; 'decisions' for a project's "
                          "decision list (its four statuses fixed; superseded and declined finished)")
    new.add_argument("--member-of", dest="member_of", default=None, metavar="PROJECT_UID",
                     help="the project this list joins, instead of the Studio inbox")
    new.add_argument("--activation-uid", default=None)

    def row_args(sp, *, needs_item=True):
        sp.add_argument("list_uid")
        if needs_item:
            sp.add_argument("item_id")
        # No "unknown" default (contract item 3): an absent --as resolves from
        # TROPO_AGENT, else a working list's owner, and an event is never
        # emitted under a name nobody has.
        sp.add_argument("--as", dest="as_agent", default=None,
                        help="the acting agent; else TROPO_AGENT; else a working list's owner")
        # f0151830c105: a decision rides the row change it explains, in its one event.
        sp.add_argument("--decision", default=None,
                        help="the call made (working lists, rows that name a record; needs "
                             "--reason and an actor)")
        sp.add_argument("--reason", default=None,
                        help="one line of why: the decision's reason; on done and drop, alone, "
                             "why the row finished")
        return sp

    add = row_args(sub.add_parser("add", help="add a row"), needs_item=False)
    add.add_argument("--text", default=None, help="the row's own words")
    add.add_argument("--record", default=None, help="uid of the record this row stands for")
    add.add_argument("--item-id", dest="item_id", default=None)
    add.add_argument("--field", action="append", help="name=value, repeatable")

    st = row_args(sub.add_parser(
        "set", help="change fields on a row; with no --field, re-send the row's lost event"))
    st.add_argument("--field", action="append", default=None, help="name=value, repeatable")
    st.add_argument("--basis", default=None,
                    help="the item_basis you read before deciding; a warning names what "
                         "changed since, and the event records the conflict")

    rk = row_args(sub.add_parser("rank", help="move a row and renumber the rest"))
    rk.add_argument("--to", required=True, type=int, help="the rank to move it to")

    row_args(sub.add_parser("done", help="mark a row done ON THIS LIST (row kept)"))
    row_args(sub.add_parser("drop", help="mark a row dropped (row kept)"))

    for name, helptext in (("show", "print rows joined live to their records"),
                           ("render", "the same join as a table")):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("list_uid")
        sp.add_argument("--as", dest="as_agent", default="unknown")
        if name == "show":
            sp.add_argument("--open", action="store_true",
                            help="hide the finished rows (done, dropped; on a decisions list also superseded, declined)")
            sp.add_argument("--json", action="store_true",
                            help="the rows as JSON; every row carries item_id, item_text, item_owner, item_status, "
                                 "item_relates_to, item_evidence and item_why")
            sp.add_argument("--stale", action="store_true",
                            help="read-only: the open rows whose record is already done, closed or archived "
                                 "(implies --open); closes nothing, so you read each and close the finished ones")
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
