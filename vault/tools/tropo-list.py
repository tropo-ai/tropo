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
import sys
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
    event_uid, error = _emit_row_changed(actor, data)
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


def _record_gesture(args, header, data_path, rows, row, before, *, verb, gesture,
                    passed_basis=None) -> int:
    """Everything after a gesture has shaped `row`: stamp, save, index, event.

    `before` is the row as it was (an empty dict for add). Returns the exit code.
    `gesture` names the verb the headline carries (add, set, rank, done, drop).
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
    _save(data_path, header, rows)
    if is_change:
        _refresh_rows_index(list_uid)
    _emit_warnings(row, header, list_uid)
    print(f"[DONE] {verb}")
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


def action_add(args) -> int:
    _w, header, data_path, rows = _load_list(args.list_uid)
    if args.item_id and any(str(existing.get("item_id")) == str(args.item_id) for existing in rows):
        # One item id names one row (f0151830c105 item 5): a second row under an id is a
        # row no later gesture can reach (_find returns the first), and the own-decision
        # rule would read the two as one.
        raise SystemExit(f"ERROR: --item-id {args.item_id} already names a row on this list "
                         f"(row {args.item_id}). Pass another id, or none to have one generated. "
                         f"Nothing was written.")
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
    rows.append(row)
    return _record_gesture(args, header, data_path, rows, row, {},
                           verb=f"added {row['item_id']} to {args.list_uid}", gesture="add")


def _find(rows, item_id):
    for row in rows:
        if str(row.get("item_id")) == str(item_id):
            return row
    raise SystemExit(f"ERROR: no row {item_id!r} on this list")


def action_set(args) -> int:
    """Change fields on a row. With no --field it changes nothing, and so is the
    re-send: a lost event for the row's current change is found missing and sent."""
    _w, header, data_path, rows = _load_list(args.list_uid)
    row = _find(rows, args.item_id)
    before = dict(row)
    _apply_fields(row, args.field, header)
    passed = getattr(args, "basis", None)
    if passed is not None and list_rows.parse_basis(passed)[0] is None:
        raise SystemExit(f"ERROR: --basis {passed!r} is not a basis token; pass the item_basis "
                         f"a view printed (it starts with agent: or write-time:)")
    return _record_gesture(args, header, data_path, rows, row, before,
                           verb=f"set {row['item_id']} on {args.list_uid}", gesture="set",
                           passed_basis=passed)


def action_rank(args) -> int:
    """Move a row to a rank and RENUMBER the rest (AC2).

    Renumbering is the part an append-only writer cannot fake: every other row's
    rank changes, so the whole file must be rewritten and the old line cannot
    survive anywhere in it.
    """
    _w, header, data_path, rows = _load_list(args.list_uid)
    target = _find(rows, args.item_id)
    before = dict(target)
    ordered = [r for r in list_rows.order_rows(rows, "item_rank") if r is not target]
    where = max(1, min(int(args.to), len(ordered) + 1))
    ordered.insert(where - 1, target)
    for position, row in enumerate(ordered, 1):
        row["item_rank"] = position
    # One event, for the row the gesture moved. The others were renumbered as a
    # consequence; their new ranks are on the rows, and the target's event says why.
    return _record_gesture(args, header, data_path, ordered, target, before,
                           verb=f"{args.item_id} is now rank {where} on {args.list_uid}; "
                                f"{len(ordered)} row(s) renumbered", gesture="rank")


def _finish(args, status) -> int:
    """done and drop KEEP the row (AC2): finished is a state a row carries, never
    an absence. A removed row loses why it existed and what it pointed at."""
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
    return _record_gesture(args, header, data_path, rows, row, before,
                           verb=f"{row['item_id']} is {status} on {args.list_uid} (row kept)",
                           gesture="done" if status == "done" else "drop")


def action_done(args) -> int:
    return _finish(args, "done")


def action_drop(args) -> int:
    return _finish(args, "dropped")


def _fmt(value):
    return "" if value is None else str(value)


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
    ordered = list_rows.order_rows(rows, header.get("list_order"))
    if not ordered:
        print(f"{args.list_uid}: no rows")
        return 0

    # --open hides the finished rows (f01595b068c6); --stale lists the open rows whose record is already done or closed
    # (f015858c2ab1) and implies --open. Both read the rows through the reader above; neither writes anything.
    only_stale = bool(getattr(args, "stale", False))
    only_open = bool(getattr(args, "open", False)) or only_stale
    if only_open:
        ordered = [r for r in ordered if str(r.get("item_status") or "") not in list_rows.FINISHED_STATUSES]
    if only_stale:
        return _show_stale(args.list_uid, ordered)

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
            sp.add_argument("--open", action="store_true", help="hide the finished (done, dropped) rows")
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
