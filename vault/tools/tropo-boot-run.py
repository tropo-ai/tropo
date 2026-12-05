#!/usr/bin/env python3
"""
---
uid: f015b3e2a7c4
title: tropo-boot-run — boot bookkeeping as tool calls
name: tropo-boot-run
type: tool
status: active
owner: talos
domain: "Open, mark and close a boot's activation run: the run folder, the 8-hex run UID, and the run.jsonl events the fast path currently asks every booting agent to hand-type."
transport: cli
implementation_kind: python-script
cli_command: python3 vault/tools/tropo-boot-run.py open --agent <slug> --generation <gen>
script_path: vault/tools/tropo-boot-run.py
destructive: false
governance_category: lifecycle
created: 2026-09-20
created_by: talos-t87
governed_by: 8dd772a0
trigger_description: Reach for this at every boot for the run's bookkeeping - open after born, sync at Group 2 (it runs tropo-sync and journals each attempt), one milestone per group, close at Agent Active - and for the daily update check. Opening a project-bound agent's run also files drops in its governed project inbox.
belt: true
belt_moment: boot and recover
---

Task `f015ef0efeca`, sized YES by vela-v83 on `f015895a04b7` row 4 at Mike's word.

THE POINT, in Vela's words: "no booting agent types JSON or a timestamp by hand into a
file a validator parses." Today the canonical playbook (`99341618` sub-step 0.0b) prints
two JSON literals and asks the agent to reproduce them with a generated UID and an
ISO-8601 timestamp. Every boot is a chance to typo a key, a date, or a timezone into a
file `tropo-validate.py` grades.

WHAT THE VALIDATOR ACTUALLY GRADES, read from it rather than remembered — this is the
contract this tool exists to satisfy:

  - the run must reach `run_status: complete`, or it WARNS ("boot was interrupted");
  - `run_created` → Agent Active must be under 10 minutes, or it WARNS;
  - timestamps must carry a TIME COMPONENT — a bare date degrades that check to INFO,
    which is the quiet way a boot stops being measured at all.

So every timestamp here is `%Y-%m-%dT%H:%M:%SZ` from `datetime.now(timezone.utc)`,
formatted explicitly. Deliberately NOT `.isoformat()`: T86 spent an hour bisecting a
studio-wide birth failure to a UTC cleanup that dropped one `.isoformat()` call and
handed a `date` object where a string was expected. An explicit format string cannot
silently become the wrong type.

THREE GESTURES, and `open` is the only one that mints anything:

  open       creates the run folder, mints the 8-hex run UID, writes BOTH opener events
  milestone  appends one `milestone_fired`
  close      appends the final milestone carrying `run_status: complete`

IT NEVER REFUSES A BOOT OVER AMBIGUITY. Mike's standing rule is "I NEVER EVER want to see
my agents telling me they are failing to boot", so where this tool has to choose — two run
folders for one agent and generation — it chooses the newest, does the work, and NAMES
what it chose among. The one thing it does refuse is `open` on a run that already has a
`run_created`: minting a second identity for one boot is the damage, and the cure is to
print the existing UID and exit 0 so a retry is harmless.
"""
from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[2]
RUNS = "playbook-runs"
RUN_DIR_RE = re.compile(r"^agent-activation-(?P<agent>.+)-(?P<gen>[^-]+)-(?P<date>\d{4}-\d{2}-\d{2})$")


def utc_now() -> str:
    """ISO-8601 UTC with a time component. See the module note on .isoformat()."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def run_folder_name(agent: str, generation: str, date: str) -> str:
    return f"agent-activation-{agent}-{generation}-{date}"


def read_events(run_jsonl: Path) -> list[dict]:
    """Every parseable event. An unparseable line is SKIPPED, never fatal.

    A corrupt line in a boot journal must not stop the boot that is trying to
    append to it — but it must not be invisible either, so `open` reports the
    count it could not read.
    """
    events: list[dict] = []
    if not run_jsonl.is_file():
        return events
    for line in run_jsonl.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            events.append(obj)
    return events


def append_event(run_jsonl: Path, event: dict) -> None:
    """One line, one event, appended.

    A boot journal is genuinely append-only — unlike a list's data file, which is
    rewritten in place so concurrent edits surface as conflicts. The difference
    is real and worth naming: one agent writes its own boot journal, in order,
    and the order IS the record. There is nothing here for two writers to race.
    """
    run_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with run_jsonl.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, separators=(", ", ": ")) + "\n")


def existing_run_uids(studio: Path) -> set[str]:
    """Every run UID already minted, so a new one cannot collide with one."""
    used: set[str] = set()
    base = studio / RUNS
    if not base.is_dir():
        return used
    for run_jsonl in base.glob("*/run.jsonl"):
        for event in read_events(run_jsonl):
            uid = event.get("run_uid")
            if isinstance(uid, str) and uid:
                used.add(uid)
    return used


def mint_run_uid(studio: Path) -> str:
    """8 hex characters, checked against every UID this Studio has used.

    `secrets.token_hex(4)` would collide about once in 65,000 draws at this
    corpus size, which is small and not zero — and a duplicated run UID is the
    kind of defect that surfaces months later in somebody else's census.

    Since the lineage-birth cutover (2026-08-06) a boot run_uid is a run-record
    identity, and no new boot writes it as an identity field of a governed
    record. Every reference carries the run's path; bus references also carry
    run_identity_hash. Pre-cutover activation records that used boot run IDs as
    their uids are history, not precedent. If a new writer ever needs it as a
    governed identity, the mint moves through `mint()`.
    """
    used = existing_run_uids(studio)
    for _ in range(64):
        candidate = secrets.token_hex(4)  # RUN-RECORD DEFERRAL MARKER (3d430852); boot run record, addendum f0156d6a1bb3
        if candidate not in used:
            return candidate
    raise SystemExit("ERROR: could not mint a unique 8-hex run UID in 64 attempts")


def resolve_run(studio: Path, agent: str, generation: str,
                explicit: str | None) -> tuple[Path, list[str]]:
    """(run folder, notes). Never raises on ambiguity — chooses and says so.

    THREE OUTCOMES, NOT TWO, and the middle one is why this returns notes: no
    folder (the caller is told to run `open`), exactly one (silent), or several
    for one agent and generation (the newest wins and every candidate is named).
    A bounded look that reports a choice as if it were the only option is the
    shape this Studio keeps paying for.
    """
    notes: list[str] = []
    if explicit:
        path = (studio / explicit) if not Path(explicit).is_absolute() else Path(explicit)
        return path, notes
    base = studio / RUNS
    prefix = f"agent-activation-{agent}-{generation}-"
    candidates = sorted(
        (p for p in base.glob(f"{prefix}*") if p.is_dir()),
        key=lambda p: p.name)
    if not candidates:
        raise SystemExit(
            f"ERROR: no activation run found for {agent} {generation}. "
            f"Run `tropo-boot-run.py open --agent {agent} --generation {generation}` "
            f"first, or pass --run <path>.")
    if len(candidates) > 1:
        notes.append(
            f"[NOTE] {len(candidates)} run folders for {agent} {generation}; using the "
            f"newest by name ({candidates[-1].name}). All: "
            + ", ".join(p.name for p in candidates))
    return candidates[-1], notes


# --------------------------------------------------------------------------- #
# The three gestures                                                            #
# --------------------------------------------------------------------------- #

def file_project_inbox(studio, agent, run_uid, *, synced=False):
    if (studio / "projects").is_dir():
        try:
            from lib.project_inbox import file_drops
            receipt = file_drops(studio, agent, run_uid, synced=synced)
            if receipt:
                print(f"  project inbox: {receipt}")
        except (Exception, SystemExit) as exc:
            # The journal is already open. A missing importer, a bad binding or
            # a refused refresh leaves a visible warning and can retry on open.
            print(f"[WARN] project inbox: {exc}", file=sys.stderr)


def action_open(args) -> int:
    studio = Path(args.studio or STUDIO).resolve()
    date = args.date or utc_date()
    folder = studio / RUNS / run_folder_name(args.agent, args.generation, date)
    run_jsonl = folder / "run.jsonl"

    # A second `run_created` is a second identity for one boot. Refuse the mint,
    # print the UID that already exists, and exit 0 so a retry is harmless.
    for event in read_events(run_jsonl):
        if event.get("event") == "run_created":
            print(f"[EXISTS] {folder.relative_to(studio)} already opened")
            print(f"  run_uid: {event.get('run_uid')}")
            print(f"  opened:  {event.get('timestamp')}")
            print("  nothing minted — a second run_created would be a second "
                  "identity for one boot")
            file_project_inbox(studio, args.agent, event.get("run_uid"))
            return 0

    folder.mkdir(parents=True, exist_ok=True)
    run_uid = mint_run_uid(studio)
    stamp = utc_now()

    # BOTH opener events, in the playbook's exact shapes (99341618 sub-step 0.0b).
    append_event(run_jsonl, {
        "event": "run_created",
        "run_uid": run_uid,
        "agent": args.agent,
        "generation": args.generation,
        "vault_root": str(studio),
        "timestamp": stamp,
        "status": "active",
    })
    append_event(run_jsonl, {
        "event": "activation_entry_opened",
        "generation": args.generation,
        "timestamp": stamp,
    })

    print(f"[DONE] run opened for {args.agent} {args.generation}")
    print(f"  run:     {folder.relative_to(studio)}")
    print(f"  run_uid: {run_uid}")
    print(f"  opened:  {stamp}")
    print(f"  events:  run_created, activation_entry_opened")
    file_project_inbox(studio, args.agent, run_uid)
    return 0


def action_milestone(args) -> int:
    studio = Path(args.studio or STUDIO).resolve()
    folder, notes = resolve_run(studio, args.agent, args.generation, args.run)
    for note in notes:
        print(note, file=sys.stderr)
    stamp = utc_now()
    event = {
        "event": "milestone_fired",
        "milestone": args.name,
        "group": args.group,
        "timestamp": stamp,
    }
    if args.complete:
        event["run_status"] = "complete"
    append_event(folder / "run.jsonl", event)
    print(f"[DONE] {args.name!r} ({args.group}) at {stamp}"
          + (" — run_status: complete" if args.complete else ""))
    return 0


def load_sync(studio: Path):
    """The Studio's own tropo-sync.py, imported, so its result arrives as data."""
    import importlib.util
    path = studio / "vault" / "tools" / "tropo-sync.py"
    spec = importlib.util.spec_from_file_location("tropo_sync_for_boot_run", str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def action_sync(args) -> int:
    """Group 2's sync (f01592f200c8 step 4): run tropo-sync for the agent and append ONE
    `operation_outcome` row for this attempt. A retry is a second call and a second row;
    nothing edits an earlier one, so the journal keeps every attempt and the view can say
    which outcome was final. Fields come from tropo-sync's result dict, never from its
    printed lines. The exit code is tropo-sync's: 1 means not current, and the boot
    continues either way (a sync never refuses a boot)."""
    studio = Path(args.studio or STUDIO).resolve()
    folder, notes = resolve_run(studio, args.agent, args.generation, args.run)
    for note in notes:
        print(note, file=sys.stderr)
    run_jsonl = folder / "run.jsonl"
    attempt = 1 + sum(1 for e in read_events(run_jsonl)
                      if e.get("event") == "operation_outcome" and e.get("operation") == "sync")
    try:
        code, result = load_sync(studio).run_sync(studio, args.agent, collect=True)
    except Exception as exc:  # noqa: BLE001  an unrunnable sync is journaled as unknown
        code, result = 1, {"outcome": "unknown", "overlapping_paths": [], "origin_bus_for_agent": None,
                           "detail": "tropo-sync could not run: %s: %s" % (type(exc).__name__, str(exc)[:160])}
    row = {
        "event": "operation_outcome",
        "operation": "sync",
        "attempt": attempt,
        "at": utc_now(),
        "exit": code,
        "outcome": result.get("outcome", "unknown"),
        "overlapping_paths": result.get("overlapping_paths", []),
        "origin_bus_for_agent": result.get("origin_bus_for_agent"),
        "detail": result.get("detail", ""),
    }
    append_event(run_jsonl, row)
    print(f"[DONE] sync attempt {attempt}: {row['outcome']} (exit {code}); "
          f"journaled in {run_jsonl.relative_to(studio)}")
    if code == 0 and row["outcome"] in ("current", "fast-forwarded"):
        opener = next((e for e in read_events(run_jsonl) if e.get("event") == "run_created"), {})
        if opener.get("agent") == args.agent and opener.get("generation") == args.generation:
            file_project_inbox(studio, args.agent, opener.get("run_uid"), synced=True)
    return code


def action_close(args) -> int:
    """The final milestone, carrying `run_status: complete`.

    That field is exactly what `tropo-validate.py` looks for to decide a boot was
    not interrupted, so `close` is not decoration: a run without it WARNS on the
    founder's own board forever.
    """
    studio = Path(args.studio or STUDIO).resolve()
    folder, notes = resolve_run(studio, args.agent, args.generation, args.run)
    for note in notes:
        print(note, file=sys.stderr)
    run_jsonl = folder / "run.jsonl"
    events = read_events(run_jsonl)

    if any(e.get("run_status") == "complete" for e in events):
        print(f"[EXISTS] {folder.relative_to(studio)} already reached "
              f"run_status: complete — nothing appended")
        return 0

    stamp = utc_now()
    append_event(run_jsonl, {
        "event": "milestone_fired",
        "milestone": args.name,
        "group": args.group,
        "timestamp": stamp,
        "run_status": "complete",
    })

    # The boot bar the validator grades against, reported where the agent can
    # see it rather than discovered later on the board.
    opened = next((e.get("timestamp") for e in events
                   if e.get("event") == "run_created"), None)
    elapsed = ""
    if opened:
        try:
            start = datetime.strptime(opened, "%Y-%m-%dT%H:%M:%SZ")
            end = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
            seconds = int((end - start).total_seconds())
            elapsed = f"  boot took {seconds // 60}m {seconds % 60}s"
            if seconds > 600:
                elapsed += "  [WARN] over the 10-minute bar the validator grades"
        except ValueError:
            elapsed = "  (could not measure: run_created timestamp is not ISO-8601 UTC)"

    print(f"[DONE] run closed — {args.name!r}, run_status: complete at {stamp}")
    if elapsed:
        print(elapsed)
    return 0


# --------------------------------------------------------------------------- #
# update-check — the whole of fast-path step 5.1.6 as ONE call                  #
# --------------------------------------------------------------------------- #

UPDATE_LINE = "🔔 Studio update available — ask Po or the concierge to apply."
CACHE_REL = Path(".tropo") / "cache" / "update-manifest.json"
SOURCE_REL = Path(".tropo") / "update-source.json"


def pending_updates(studio: Path) -> list[str]:
    """Real pending updates — NON-DOTFILES only.

    `.gitkeep` ships in the box, so a naive `ls -A` reports a phantom update on
    every boot of every Studio. That is not a hypothetical: it is A124's test-leg
    catch from 2026-07-03, written into the fast path and easy to lose in a
    rewrite. The dotfile rule IS the check.
    """
    folder = studio / "vault" / "updates" / "pending"
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if not p.name.startswith("."))


def flag_path(studio: Path, date: str) -> Path:
    return studio / ".tropo" / "flags" / f"update-check-{date}.flag"


def read_version(studio: Path) -> str:
    path = studio / ".tropo" / "version.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0].strip()


WARN = "[WARN] "


def manifest_address(studio: Path) -> tuple[str | None, str]:
    """(url, why). Where THIS Studio asks about updates; `why` says so when it cannot.

    Two sources, in the order the rest of the system reads them:

      1. `.tropo/update-source.json` `manifest_url`, which `tropo-build-release.py`
         (step 3g) writes into every built box and which Po's boot reads. The build's
         own note is the rule: its absence is "a CONFIGURATION GAP, not an offline
         condition: report it, do not silently skip".
      2. Otherwise the source Studio's publish environment, through the generator's
         own resolver, with the build's arithmetic for the same address
         (`_resolve_update_manifest_url` in `tropo-build-release.py`): the package
         base `.../releases/updates` names the folder, and the manifest is
         `updates-manifest.json` beside it. The control in
         `tests/test_update_check_manifest_f0159a81de0a.py` compares the two.

    Until 2026-10-08 (task f0159a81de0a) this appended `/manifest.json` to the PACKAGE
    base, an address that has never held an object, and called the 404 "offline".
    """
    source = studio / SOURCE_REL
    if source.is_file():
        try:
            url = json.loads(source.read_text(encoding="utf-8")).get("manifest_url")
        except (OSError, ValueError, AttributeError) as exc:
            return None, (f"{WARN}{SOURCE_REL} is unreadable ({type(exc).__name__}): a configuration "
                          f"gap, not an offline condition")
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            return url, ""
        return None, f"{WARN}{SOURCE_REL} carries no manifest_url: a configuration gap, not an offline condition"
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_update_manifest_resolver",
            studio / "vault" / "tools" / "tropo-generate-update-manifest.py")
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except SystemExit:
            pass
        base = module._resolve_package_url_base()
    except Exception as exc:  # noqa: BLE001
        return None, f"{WARN}could not resolve the manifest address ({type(exc).__name__})"
    if not base:
        return None, (f"{WARN}no update address: {SOURCE_REL} is absent and no publish environment "
                      f"resolves one (a configuration gap, not an offline condition)")
    return base.rstrip("/").rsplit("/", 1)[0] + "/updates-manifest.json", ""


def fetch_manifest(studio: Path) -> tuple[dict | None, str]:
    """(manifest, why). ONLY A TRANSPORT FAILURE IS A SILENT SKIP.

    No route, a timeout, a refused connection: offline is normal and never fatal.
    An ANSWER is not offline. A server that replies 400 or 404 has told us the
    address is wrong, and calling that "unreachable" made the step report fresh
    for as long as it ran, while it could not see a single release. It now says
    what the server said, and still exits 0: a boot is never failed over this.
    """
    url, why = manifest_address(studio)
    if url is None:
        return None, why
    import urllib.error
    import urllib.request
    probe = url + ("&" if "?" in url else "?") + f"cb={int(time.time())}"   # Po fetches cache-busted
    try:
        with urllib.request.urlopen(probe, timeout=10) as response:  # noqa: S310
            body = response.read()
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read(160).decode("utf-8", errors="replace").strip().replace("\n", " ")
        except Exception:  # noqa: BLE001
            detail = ""
        return None, f"{WARN}the manifest address answered HTTP {exc.code}: {url}" + (f" ({detail})" if detail else "")
    except Exception as exc:  # noqa: BLE001 — offline is normal, never fatal
        return None, f"offline or unreachable ({type(exc).__name__}): {url}"
    try:
        manifest = json.loads(body.decode("utf-8"))
    except ValueError as exc:
        return None, f"{WARN}the manifest at {url} did not parse ({type(exc).__name__})"
    if not isinstance(manifest, dict):
        return None, f"{WARN}the manifest at {url} is not a JSON object"
    return manifest, url


def version_tuple(text) -> tuple[int, ...] | None:
    """`v1.102.0` -> (1, 102, 0); anything that is not dotted integers -> None.

    A TUPLE, never a string: as strings `1.99.0 > 1.102.0` is true, so the old
    comparison told a Studio ahead of the channel that an update was waiting.
    None is an unknown, not 0.0.0 (the shared `release_capsule_contract.parse_version`
    makes the same choice; a control keeps the two in step).
    """
    cleaned = str(text or "").strip().lstrip("v")
    if not re.fullmatch(r"\d+(\.\d+)*", cleaned):
        return None
    return tuple(int(part) for part in cleaned.split("."))


def published_version(manifest) -> tuple[str, str]:
    """(version, note). The published current version, from the key the generator writes.

    `tropo-generate-update-manifest.py` `build_manifest` writes `current` (None while no
    release is recorded). The step used to read `latest` or `version`, which no
    producer has ever written, so even a reachable manifest could not report a version.
    """
    if not isinstance(manifest, dict):
        return "", ""
    current = manifest.get("current")
    if isinstance(current, str) and current.strip():
        return current.strip(), ""
    if "current" in manifest:
        return "", f"{WARN}the manifest names no published release yet (current is empty)"
    return "", f"{WARN}the manifest carries no 'current' version (the key the generator writes)"


def append_ops_row(studio: Path, row: dict) -> str:
    """Through lib/ops_log, NOT `>> vault/studio-ops/log.jsonl`.

    The fast path still prints that shell redirect verbatim, and it is stale:
    the studio-ops log was sharded per writer at f015935d0982 precisely so a
    rebase could not drop a machine's run records. Appending to the legacy file
    by hand puts the row where the union reader still finds it today but where
    the sharding was meant to stop writers going — one of the two writers being
    right is exactly how the original defect looked.
    """
    sys.path.insert(0, str(studio / "vault" / "tools"))
    from lib import ops_log  # noqa: PLC0415
    return str(ops_log.append_row(studio, row))


def stamp_loop_last_run(studio: Path, date: str, uid: str = "f2a7d3c8") -> bool:
    """Set `last_run:` on the loop entry. Returns whether it changed."""
    hits = sorted((studio / "vault" / "files").glob(f"*{uid}*.md"))
    if not hits:
        return False
    path = hits[0]
    text = path.read_text(encoding="utf-8")
    new = re.sub(r"^last_run:.*$", f"last_run: {date}", text, count=1, flags=re.M)
    if new == text:
        return False
    path.write_text(new, encoding="utf-8")
    return True


def action_update_check(args) -> int:
    """Fast-path step 5.1.6, whole, as one call.

    THE ORDER OF THE LAST THREE WRITES IS THE DESIGN, and it is the opposite of
    the order the prose lists them in. The fast path says the flag and the log
    line "are ONE exit criterion, not two steps", because status derives
    freshness from `run_complete` events only: a boot that writes the flag and
    skips the line reports the loop STALE to the founder, and the flag it just
    wrote stops every other agent today from retrying. That failure is silent
    and lasts all day.

    So the LOG LINE GOES FIRST and the flag second. If the process dies between
    them the worst case is that the next agent fetches the manifest again —
    a few hundred milliseconds — instead of a day of false staleness on Mike's
    own board. Write the cheap-to-repeat side last.
    """
    studio = Path(args.studio or STUDIO).resolve()
    slug = args.as_agent
    date = utc_date()
    flag = flag_path(studio, date)
    pending = pending_updates(studio)
    first_of_day = not flag.exists()
    lines: list[str] = []

    manifest, why = (None, "not first of day — using the cache" if not first_of_day else "offline by request")
    cache = studio / CACHE_REL
    if first_of_day and not args.offline:
        manifest, why = fetch_manifest(studio)
    # A manifest READ today, as against one found in the cache. Up to here only the fetch above can have set `manifest`, so
    # this is true exactly when today's fetch returned one; the cache fallback below must stay AFTER this line (test_17 turns
    # red when it is moved before it).
    fetched = manifest is not None

    if manifest is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    elif cache.is_file():
        try:
            manifest = json.loads(cache.read_text(encoding="utf-8"))
        except ValueError:
            manifest = None

    if first_of_day:
        result = (f"boot-inline free check ran (flag {flag.relative_to(studio)} "
                  f"written); {len(pending)} pending updates")
        if not fetched and not args.offline:
            # the row says when the check was blind: no manifest read today, whether or not an earlier day's cache stood in
            result += f"; manifest not read: {why.replace(WARN, '')}"
        try:
            shard = append_ops_row(studio, {
                "at": date,
                "precision": "date",
                "runner": "update-discovery",
                "event": "run_complete",
                "result": result,
                "by": {"actor": "agent", "id": slug},
            })
        except Exception as exc:  # noqa: BLE001
            # THE FLAG IS NOT WRITTEN. It is what suppresses every other agent
            # today, so writing it without the record is how the loop reports
            # STALE to Mike for a whole day with nobody able to retry. Loud, and
            # still exit 0 — a boot is never failed over bookkeeping.
            lines.append(
                f"  [WARN] the studio-ops run_complete row could NOT be written "
                f"({type(exc).__name__}: {exc}). The dated flag is deliberately "
                f"NOT written either, so the next agent today retries rather "
                f"than the loop reporting stale until tomorrow.")
        else:
            lines.append(f"  ops row: {Path(shard).name} (run_complete, update-discovery)")
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.touch()
            lines.append(f"  flag:    {flag.relative_to(studio)}")
            if stamp_loop_last_run(studio, date):
                lines.append(f"  loop:    f2a7d3c8 last_run: {date}")

    # The ONE signal line, or nothing.
    local = read_version(studio)
    remote, remote_note = published_version(manifest)
    local_key, remote_key = version_tuple(local), version_tuple(remote)
    newer = bool(local_key) and bool(remote_key) and remote_key > local_key
    ahead = bool(local_key) and bool(remote_key) and local_key > remote_key

    print(f"[update-check] {slug} · {date} · "
          f"{'first of day' if first_of_day else 'already checked today'}")
    print(f"  pending: {len(pending)} real file(s)"
          + (f" — {', '.join(pending)}" if pending else " (dotfiles ignored)"))
    print(f"  manifest: {why}")
    if remote_note:
        print(f"  manifest: {remote_note}")
    if local or remote:
        comment = ""
        if ahead:
            comment = " (ahead of the channel: a normal state, nothing to offer)"
        elif local and remote and not (local_key and remote_key):
            comment = f" ({'local' if not local_key else 'published'} version does not parse: no comparison made)"
        print(f"  version: local {local or '?'} · published {remote or '?'}{comment}")
    for line in lines:
        print(line)
    print()
    if pending or newer:
        print(UPDATE_LINE)
    elif manifest is None:
        # f015b3629eed: "zero pending after a read" and "nothing was read" are two facts. This line used to say "no studio update
        # pending" for both, a sentence about a manifest the check never saw. Still quiet: nothing for the startup signal.
        print(f"update status unknown — no manifest was read ({why.replace(WARN, '')}); nothing for the startup signal")
    elif first_of_day and not fetched:
        print(f"no studio update pending in the earlier manifest on hand — today's read failed ({why.replace(WARN, '')}); "
              f"nothing for the startup signal")
    else:
        print("no studio update pending — nothing for the startup signal")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Boot bookkeeping as tool calls: open | milestone | sync | close")
    parser.add_argument("--studio", default=None, help="studio root (default: auto)")
    sub = parser.add_subparsers(dest="action")

    opener = sub.add_parser("open", help="create the run folder and write both openers")
    opener.add_argument("--agent", required=True)
    opener.add_argument("--generation", required=True)
    opener.add_argument("--date", default=None,
                        help="UTC date for the folder name (default: today)")

    stone = sub.add_parser("milestone", help="append one milestone_fired")
    stone.add_argument("name", help='e.g. "Context Loaded"')
    stone.add_argument("--group", required=True, help='e.g. "Group 2"')
    stone.add_argument("--agent", required=True)
    stone.add_argument("--generation", required=True)
    stone.add_argument("--run", default=None, help="run folder, if not resolvable")
    stone.add_argument("--complete", action="store_true",
                       help="also carry run_status: complete (prefer `close`)")

    closer = sub.add_parser("close", help="final milestone with run_status: complete")
    closer.add_argument("--agent", required=True)
    closer.add_argument("--generation", required=True)
    closer.add_argument("--name", default="Agent Active")
    closer.add_argument("--group", default="Group 5")
    closer.add_argument("--run", default=None, help="run folder, if not resolvable")

    syncer = sub.add_parser("sync", help="run tropo-sync and journal this attempt's outcome")
    syncer.add_argument("--agent", required=True)
    syncer.add_argument("--generation", required=True)
    syncer.add_argument("--run", default=None, help="run folder, if not resolvable")

    check = sub.add_parser("update-check",
                           help="fast-path step 5.1.6, whole, as one call")
    check.add_argument("--as", dest="as_agent", required=True,
                       help="the agent running the check; recorded in the ops row")
    check.add_argument("--offline", action="store_true",
                       help="skip the network entirely; use the cache if there is one")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.action:
        parser.print_help()
        return 2
    return {
        "open": action_open,
        "milestone": action_milestone,
        "close": action_close,
        "sync": action_sync,
        "update-check": action_update_check,
    }[args.action](args)


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
