#!/usr/bin/env python3
"""
---
uid: 5b2e91c7
name: tropo-lineage
type: tool
title: "tropo-lineage — an agent's whole lifecycle, in one file it can read"
status: active
owner: metis
domain: "Agent birth and retirement. Append a line, read a line. Nothing else."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-lineage.py"
script_path: vault/tools/tropo-lineage.py
created: '2026-08-06'
created_by: metis-g102
version: "0.3"
version_note: '0.3 (argus-a175, f015f176a9d4): a first live birth claims the sole unretired studio-genesis placeholder once; original lineage is preserved and later generations advance normally. Prior 0.2 (talos-t46, 5fffbbe9 AC6): best-effort lifecycle-field sync onto the unified entry after the append — status/generation/predecessor/last_session/last_updated/born_at/retired_at, frontmatter only, body and voice untouched, every failure a swallowed warning. The lineage line remains the only record; the card is a convenience surface.'
schema_version: 2
extraction_scope: ship
trigger_description: Reach for this to retire when the principal ends your session (retire --agent <slug> --letter <file>), to be born at a cold activation (born; the fast path names it), and to read who holds a generation (who). The lineage file it appends to is the state.
belt: true
belt_moment: retire
---

THE WHOLE LIFECYCLE:

    born    read the file, take the highest number, add one, append a line
    retire  place the letter, append a line
    who     read the last line

That is it. There is no index, no mint, no card, no registry, no transaction,
no lock file, no journal, no receipt. Nothing here can refuse an agent. The
only thing that stops a birth is a disk that cannot be written to, and that is
not a refusal, it is the world saying no.

One crew broadcast IS emitted, on both born and retire, and it is swallowed
whole: a broken emitter, a missing tool or a malformed event costs the crew a
notification and costs the lineage nothing. See announce() below.
(This paragraph said "no event" from ad3afaf0 until 2026-08-06. 81ba7a55 added
announce() twelve lines down and did not revisit the sentence above it. Talos
T39 read the claim at Group 0, believed it, and then found his own birth
broadcast in his event drain twenty minutes later.)

WHY THIS FILE IS SHORT ON PURPOSE. The design it replaces grew through seven
adversarial reviews into an operation journal, receipt records, a resumption
scan, a canonical request hash and a seven-point crash matrix. Every finding
behind that machinery was correct. Nobody ever asked what the failure actually
COST. It cost a duplicate line in an append-only file: visible, harmless, and
fixed by appending a correction. We specified a two-phase commit to protect a
log whose defining property is that it does not need one.

THE THREE THINGS THAT DO REAL DAMAGE, and they are the only defences here:

  1. Overwriting a predecessor's letter. It cannot be reconstructed. So a
     letter is placed with link(), which fails if the name is taken.
  2. Guessing a number out of a file we cannot read. So an unreadable file
     stops the birth instead of inventing a generation.
  3. Reaching the index. Every birth failure this studio has ever had came
     from the index being on this path. This file imports nothing but the
     standard library. That is the whole defence, and it is enforced by a test.

Everything else is allowed to go wrong, because everything else is repairable
by a human reading a text file.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib.governed_path import (  # noqa: E402
    UID_HEX_PATTERN, AmbiguousGovernedPath, is_governed_uid_shape, resolve_governed_path)
# f0154b0493ed step A: the close journal and its reconcilers. Standard library only at
# import; it reads git only inside its delivery functions, after the lineage append.
from lib import close_effects  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
GEN_RE = re.compile(r"^([A-Za-z.\-_]*?)(\d+)$")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lineage_path(root, agent):
    return root / "agents" / agent / "lineage.jsonl"


def read_lines(path):
    """Every valid line, in order. An unreadable line stops us; see reason 2."""
    if not path.exists():
        return []
    out = []
    # A line ends at "\n" only (close_effects.text_lines): append() writes ensure_ascii=False,
    # so a --note holding U+2028, U+2029 or U+0085 is raw in its row, and str.splitlines()
    # cut that row in two and stopped every later birth (T106 round 4).
    for n, raw in enumerate(close_effects.text_lines(path.read_text(encoding="utf-8")), 1):
        if not raw.strip():
            continue
        try:
            out.append(json.loads(raw))
        except ValueError:
            raise SystemExit(
                f"cannot read {path} line {n}: it is not valid JSON.\n"
                f"Refusing to guess a generation number from a file I cannot read. "
                f"Nothing was written. Fix or remove that line by hand."
            )
    return out


def split_gen(gen):
    m = GEN_RE.match(str(gen or ""))
    return (m.group(1), int(m.group(2))) if m else ("G", 0)


def next_generation(lines, default_prefix="G"):
    births = [l for l in lines if l.get("t") == "born"]
    if not births:
        return f"{default_prefix}1"
    prefix, highest = default_prefix, 0
    for b in births:
        p, n = split_gen(b.get("gen"))
        if n > highest:
            prefix, highest = (p or default_prefix), n
    return f"{prefix}{highest + 1}"


def append(path, record):
    """One complete line, appended and flushed to disk. Never a rewrite."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def _retirement_body(root, agent, record, headline):
    """Build the retirement notice body playbook e2c7d185 step 7 specifies.

    Two to four sentences, and pointers to the letter and (if written) the
    reflection. Every lookup here is a plain existence check on a path this
    tool already knows, because announce() runs AFTER the lineage line is on
    disk and nothing in it may turn a completed close into a failure.

    The letter is resolved two ways on purpose. `--letter` records its
    destination on the record, but an agent who authors the letter directly at
    its canonical home closes WITHOUT that flag (the tool refuses to place over
    an existing slot), which is the documented path and is how metis-g115
    closed. So a missing `letter` key is not evidence of a missing letter:
    fall back to the canonical `transfers/<GEN>.md` home and check the disk.
    """
    gen = str(record.get("gen") or "")
    sentences = [f"{headline}."]

    note = str(record.get("note") or "").strip()
    if note:
        # The retiring agent's own one-line summary of the generation. This is
        # the substance the crew actually wants in a drain, and it is already
        # on the record; the old body threw it away.
        sentences.append(note if note.endswith(".") else note + ".")

    letter_rel = record.get("letter")
    if not letter_rel and gen:
        candidate = root / "agents" / agent / "transfers" / f"{gen}.md"
        if candidate.is_file():
            letter_rel = f"agents/{agent}/transfers/{gen}.md"
    if letter_rel:
        sentences.append(f"Letter: {letter_rel}")

    if gen:
        reflection_rel = f"agents/{agent}/reflections/{gen.lower()}-reflection.md"
        if (root / reflection_rel).is_file():
            sentences.append(f"Reflection: {reflection_rel}")

    sentences.append(f"Lineage: agents/{agent}/lineage.jsonl")
    return " ".join(sentences)


#: tropo-emit-event's exit for "written, not on origin" (its EXIT_NOT_SENT).
EMIT_WRITTEN_NOT_SENT = 13


def _emitted_event_is_written(root, stream, out):
    """Whether the id the emitter printed is in its stream, or, for a bare-number id (a Studio not yet on streams,
    which is every shipped box), in the single event log."""
    for line in reversed((out or "").strip().splitlines()):
        try:
            event_id = str(json.loads(line).get("id") or "")
        except (ValueError, AttributeError):
            continue
        if not event_id:
            continue
        try:
            text = (root / (stream or "vault/events/00-events.jsonl")).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        return f'"{event_id}"' in text
    return False


def _stream_from_emit(out):
    """The event stream file an emit wrote, from the emitter's own printed id.

    The emitter prints one JSON line carrying `id: evt_<writer>_<n>`, and the writer is
    the stream's file name. A birth commits THAT file and no other: the whole events
    folder would also take whatever a neighbour had half-written there. None when the
    output carries no such id, which only ever means "commit fewer files".
    """
    for line in reversed((out or "").strip().splitlines()):
        try:
            found = re.fullmatch(r"evt_([0-9a-f]+)_\d+", str(json.loads(line).get("id") or ""))
        except (ValueError, AttributeError):
            continue
        if found:
            return f"vault/events/streams/{found.group(1)}.jsonl"
    return None


def _bare_id_from_emit(out):
    """The emitter's printed id when it is a bare number: the event is in the one log every sender shares."""
    for line in reversed((out or "").strip().splitlines()):
        try:
            event_id = str(json.loads(line).get("id") or "")
        except (ValueError, AttributeError):
            continue
        if event_id:
            return event_id if event_id.isdigit() else None
    return None


def _has_remote(root):
    """A remote named origin is configured, fetched or not. False for a plain folder or a git that cannot answer."""
    import subprocess  # deliberately local: unreachable until after the append
    try:
        return subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(root), capture_output=True,
                              timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def send_birth_line(root, agent, event_id, step):
    """f015e60ccdee: in a Studio with one shared event log the birth commit does not take the log, so the birth's own
    broadcast would sit unsent and block this agent's later broadcasts and acks. Once the birth is on origin/main,
    deliver THAT event through the guarded sender, which refuses to carry anyone else's unsent line. It writes nothing,
    so a retry sends the same id. Returns a note when the event did not leave, else None; never costs the birth.

    The retry it offers is `send-birth`, never a commit of the log: that would publish every sender's unsent line."""
    try:
        if step.get("status") != "pushed":
            why, once = "the birth itself is not on origin/main", "Once it is"
        else:
            from lib import delivery
            sent, why, _sha = delivery.send_written(root, agent, delivery.SINGLE_LOG, [event_id])
            if sent:
                return None
            once = "Once that is cleared"
    except Exception as error:  # noqa: BLE001 — never turns a birth into a failure
        why, once = f"{type(error).__name__}: {error}"[:200], "Once that is cleared"
    return (f"birth broadcast NOT SENT: {why}. It is written (event {event_id}); do not send it again. {once}, run: "
            f"python3 vault/tools/tropo-lineage.py send-birth --agent {agent} --id {event_id} (it sends only this "
            f"event)")


def cmd_send_birth(args):
    """Deliver one already-written birth broadcast from the shared log. Exit 0 sent, 13 not sent (as the emitter)."""
    root = Path(args.root).resolve()
    from lib import delivery
    event = delivery._local(root, delivery.SINGLE_LOG, [args.id]).get(args.id) or {}
    data = event.get("data") or {}
    if (event.get("type") != "tropo.broadcast.crew" or event.get("source") != f"/agents/{args.agent}"
            or data.get("t") != "born"):
        print(f"NOT SENT: {args.id} is not a birth broadcast of {args.agent} in {delivery.SINGLE_LOG}",
              file=sys.stderr)
        return EMIT_WRITTEN_NOT_SENT
    if not on_main(root):  # before anything is committed: the sender would commit first and refuse after
        print("NOT SENT: this folder is not on main", file=sys.stderr)
        return EMIT_WRITTEN_NOT_SENT
    sent, text, _sha = delivery.send_written(root, args.agent, delivery.SINGLE_LOG, [args.id])
    print(text if sent else f"NOT SENT: {text}", file=sys.stderr)
    return 0 if sent else EMIT_WRITTEN_NOT_SENT


def announce(root, agent, record, wrote=None, close=None, reconcile=None, shared=None):
    """Tell the crew. AFTER the line is on disk, and it can never affect the birth.

    `shared`, when given, is a list that gains the id of an event written to the one shared log and not sent here.
    The emitter also answers 0 for a remote this folder has never fetched, where it sees nowhere to send, so the id is
    taken then too and the caller decides whether there is a remote.

    `wrote`, when given, is a list that gains the event stream path the emit wrote, so a
    caller can commit exactly that file (f01562c7263e).

    `close` and `reconcile` are the retirement close's (f0154b0493ed): `close` is stamped
    on the event as `data.close`, the marker its reconciler reads, and `reconcile()` is
    asked BEFORE attempt 2 or 3, because an emitter that wrote its event and then hung
    or died before answering has already sent it. It returns the stream paths of the
    event it found, [] when the streams are readable and hold none, or None when they
    cannot be read: then nothing is re-sent, because nobody can tell.

    Mike's requirement, 2026-08-05: one gesture writes both homes. The lineage
    file answers "who is this agent and what is their history". The event log
    answers "what happened across the crew, in order". Different questions, so
    they are two purposes rather than two copies — the event carries only
    identifiers and points at the lineage.

    Everything here is swallowed. A broken emitter, a missing tool, a malformed
    marker: none of them may turn a completed birth into a failure. The line is
    already on disk before this runs, so the worst case is a crew that has not
    heard yet, which a human can see and re-send.
    """
    tool = root / "vault" / "tools" / "tropo-emit-event.py"
    if not tool.is_file():
        return None
    import subprocess  # deliberately local: unreachable until after the append
    verb = "was born" if record["t"] == "born" else "retired"
    # A broadcast with no readable line renders as a BLANK ROW in every agent's
    # drain (metis-g102, seen in my own inbox from talos's retirement, 2026-08-06).
    # The crew reads this in a list; give them the sentence, not just the fields.
    headline = f"{agent} {record['gen']} {verb}"
    # S4 AC4(b) (29506520), argus-a154 2026-08-23. This payload is shared by BIRTH and
    # RETIREMENT, and it hard-coded `crew-state` for both. Playbook e2c7d185 §Required
    # Practice step 8 requires the retirement notice carry `category: retirement`, so the
    # tool satisfied the events capsule and broke the playbook — and every agent who
    # followed its output inherited the wrong value. Measured 2026-08-23 across both agent
    # lines: not ONE retirement notice carried the required value, including the tool's.
    # `retirement` became a declared value at events.capsule v1.12 (same spec's lock as
    # authority); this is the writer half landing behind that reconciliation, never ahead
    # of it. Birth keeps crew-state: the playbook mandates nothing for a birth.
    category = "retirement" if record["t"] == "retired" else "crew-state"
    # metis-g116, 2026-09-01. The `category` half of this payload was cured by
    # argus-a154 above; the BODY one line below it was not, and it is the half
    # playbook e2c7d185 step 7 actually specifies: "body 2-4 sentences, pointers
    # to the letter (and reflection if you wrote one)". The hard-coded body
    # pointed at the lineage file and named neither. Measured across the whole
    # event log at G116's boot: of 101 retirement broadcasts ever emitted, 37
    # carried a pointer to the letter; seven of the last ten named retirements
    # (A164, O36, T55, O37, T56, A165, G115) shipped this boilerplate alone.
    # The two that met the step (T54, T57) did it by hand-emitting a SECOND
    # broadcast beside the tool's. So the tool and the playbook were two writers
    # of one fact, the tool made the step LOOK done (right type, right category,
    # legal headline), and the letter — the artifact the playbook says to spend
    # most of retirement on — was the one thing the announcement never linked.
    # Same defect family, same function, one line apart, sixteen days later.
    body = f"{headline}. Lineage: agents/{agent}/lineage.jsonl"
    if record["t"] == "retired":
        body = _retirement_body(root, agent, record, headline)
    payload = {"category": category, "agent": agent, "gen": record["gen"],
               "t": record["t"], "headline": headline,
               "body": body,
               "lineage": f"agents/{agent}/lineage.jsonl"}
    if close:
        payload["close"] = close
    # A11 (00d776ae W1): birth/retirement broadcasts rendered as BLANK rows in
    # every drain — the emit carried no --subject, so the crew's list surfaces
    # showed `subj=` with nothing anchoring the row. The subject is the
    # announcing agent's OWN party UID (the retire-tool's own broadcast already
    # carries it; announce() is the straggler). Unresolvable party → emit as
    # before (subject-less): the broadcast itself must never fail on this.
    subject_args = []
    entry = resolve_entry(root, agent)
    if entry:
        try:
            pm = re.search(r"^party_uid:\s*(%s)\s*$" % UID_HEX_PATTERN,
                           entry.read_text(encoding="utf-8"), re.MULTILINE)
        except OSError:   # an unreadable entry costs the subject, never the broadcast
            pm = None
        if pm:
            subject_args = ["--subject", pm.group(1)]
    # BOUNDED RETRY — f0155913b62c defect 3. argus-a189's close reported
    # "broadcast: failed" once and stopped; the emit door had refused with
    # "cutover evidence working-tree hashing returned 0 id(s) for 3 path(s)",
    # and THE SAME EMIT SUCCEEDED BY HAND TWO MINUTES LATER. It was git
    # contention in a shared tree — four agents committing all morning — not a
    # real evidence failure. A crew that loses a retirement notice to a
    # half-second of contention loses it permanently, because nothing re-sends.
    #
    # Three attempts with a short backoff, and the whole thing still swallowed:
    # this runs AFTER the lineage line is on disk and may never turn a completed
    # close into a failure. The last refusal is CARRIED OUT, not summarised —
    # "broadcast: failed" with no reason is what sent A189 looking in the wrong
    # place at the moment he had least attention to spare.
    import time  # deliberately local, like subprocess above

    last = ""
    for attempt in range(3):
        if attempt:
            time.sleep(0.75 * attempt)
        if attempt and reconcile is not None:
            seen = reconcile()
            if seen is None:
                return (f"crew broadcast: attempt {attempt} did not answer and the event streams "
                        f"cannot be read, so whether it landed is unknown; NOT re-sent. "
                        f"last refusal: {last}")
            if seen:
                if wrote is not None:
                    wrote.extend(seen)
                return None
        try:
            r = subprocess.run(
                [sys.executable, str(tool), "--type", "tropo.broadcast.crew",
                 "--source", f"/agents/{agent}", "--as", agent,
                 "--lifecycle", "evergreen", "--no-push"] + subject_args +
                ["--data", json.dumps(payload)],
                capture_output=True, text=True, timeout=close_effects.emit_timeout(30),
                cwd=str(root))
            if r.returncode == 0:
                if wrote is not None:
                    stream = _stream_from_emit(r.stdout)
                    if stream:
                        wrote.append(stream)
                bare = _bare_id_from_emit(r.stdout)
                if bare and shared is not None:
                    shared.append(bare)
                return None
            if r.returncode == EMIT_WRITTEN_NOT_SENT:
                # f015389f50fe: --no-push ends 13 where there is an origin. The event is written and travels with this
                # line's own commit; sending it again would post it twice (birth has no duplicate check).
                stream = _stream_from_emit(r.stdout)
                if _emitted_event_is_written(root, stream, r.stdout):
                    if stream and wrote is not None:
                        wrote.append(stream)
                    bare = None if stream else _bare_id_from_emit(r.stdout)
                    if bare and shared is not None:
                        shared.append(bare)
                    return None
                return ("crew broadcast: the emit says it wrote the event (exit 13) but it cannot be found, "
                        "so whether it landed is unknown; NOT re-sent. lineage is unaffected")
            last = _last_meaningful_line(r.stderr) or _last_meaningful_line(r.stdout) \
                or f"exit {r.returncode}"
        except Exception as error:  # noqa: BLE001 — never turns a close into a failure
            last = f"{type(error).__name__}: {error}"[:200]
    return (f"crew broadcast failed after 3 attempts; lineage is unaffected — "
            f"last refusal: {last}")


def unmerged_note(root):
    """Say so when this line lands somewhere the crew cannot read.

    Vela V72 was born correctly on a Cursor Cloud branch on 2026-08-05 and the
    commit never reached main. The tool worked, the record was right, and for
    two hours the crew brief and every other agent saw V71 RETIRED. Not a
    refusal and not a duplicate -- a correct record nobody could see. An agent
    cannot act on something it was never told, so we tell it.

    Swallowed exactly like announce(), and for the same reason: the line is
    already on disk. A missing git, a detached HEAD, a worktree that is not a
    repo -- none of them may turn a completed birth into a failure. This only
    ever ADDS a sentence to the notes an agent already prints.
    """
    import subprocess  # deliberately local: unreachable until after the append
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=10, cwd=str(root))
        if r.returncode != 0:
            return None
        branch = r.stdout.strip()
    except Exception:
        return None
    if not branch or branch in ("main", "HEAD"):
        return None
    return (f"this line is on branch '{branch}', not main. The crew reads main "
            f"-- push or merge it, or to everyone else you were never born.")


def current(lines):
    """The live generation, or None. The last birth wins; a later retirement closes it."""
    live = None
    for l in lines:
        if l.get("t") == "born":
            live = dict(l, retired=False)
        elif l.get("t") == "retired" and live and l.get("gen") == live.get("gen"):
            live["retired"] = True
    return live


def resolve_entry(root, agent):
    """The unified entry in vault/agents (`<uid>.md` or `<slug>-<uid>.md`), via the
    activation pointer's agent_uid:. None when the pointer or the entry is absent, or
    when two files claim the uid — an agent without a card still has a complete
    lifecycle in the lineage file."""
    pointer = root / "agents" / agent / f"{agent}-activation.md"
    if not pointer.is_file():
        return None
    # THE SHAPE COMES FROM THE AUTHORITY, never a literal. This read
    # ``[0-9a-fA-F]{8}`` until 2026-09-01, so resolve_entry() returned None for
    # ANY agent minted after the Stage B flip -- the lineage tool could not find
    # that agent's own identity entry. Cal and Darin are minted composite at
    # genesis, so this would have bitten the companions on their first boot.
    m = re.search(r"^agent_uid:\s*(%s)\s*$" % UID_HEX_PATTERN,
                  pointer.read_text(encoding="utf-8"), re.MULTILINE)
    # UID_HEX_PATTERN's [0-9a-fA-F] accepts uppercase; is_governed_uid_shape
    # (the predicate, not the embedded regex) is lowercase-only. A case-
    # mismatched agent_uid must not resolve at all -- on a case-insensitive
    # filesystem it could otherwise open a DIFFERENT-cased path that happens
    # to be the same file, reading real content under an unverified name.
    if not m or not is_governed_uid_shape(m.group(1)):
        return None
    # Found by uid, whatever the file is called (v1.106 item 7, task f01566e2bc2a); the bare
    # name when the resolver finds nothing. Every caller writes through what this returns
    # (the card sync, the status note), so two files claiming the uid return None with a
    # note naming both: neither is written, and the lineage line is unaffected.
    try:
        found = resolve_governed_path(m.group(1), Path(root), home="vault/agents")
    except AmbiguousGovernedPath as exc:
        print(f"note: unified entry for {agent} not chosen: {exc}", file=sys.stderr)
        return None
    if found is not None:
        return Path(root) / found.relative_to(Path(root).resolve())
    entry = root / "vault" / "agents" / f"{m.group(1)}.md"
    return entry if entry.is_file() else None


def sync_entry(root, agent, fields):
    """Best-effort lifecycle-field sync onto the unified entry (5fffbbe9 AC6).

    Runs AFTER the lineage line is durably appended, so a card that is missing,
    malformed, or read-only can only cost a warning on stderr — never the
    lineage, never the exit code, and never a rollback. Touches the frontmatter
    lifecycle fields only; body and voice are preserved byte-for-byte, because
    the card is a convenience surface and the lineage file is the record.
    """
    entry = resolve_entry(root, agent)
    if entry is None:
        print(f"note: no unified entry resolved for {agent}; lifecycle fields "
              f"not synced — lineage is the record and is unaffected",
              file=sys.stderr)
        return False
    try:
        if not os.access(entry, os.W_OK):
            raise ValueError("entry is not writable")
        text = entry.read_text(encoding="utf-8")
        fm = re.match(r"\A---\n(.*?)\n---\n", text, re.DOTALL)
        if not fm:
            raise ValueError("entry has no frontmatter block")
        out, seen = [], set()
        for line in fm.group(1).split("\n"):
            key = line.split(":", 1)[0].strip() if ":" in line else None
            if key in fields:
                # A None value REMOVES the field (S3 f0153e0eb53e, 2026-09-05):
                # born clears the predecessor's retired_at, so an active entry
                # never reads retired-before-born — one fact, two fields, both
                # updated.
                if fields[key] is not None:
                    out.append(f"{key}: {fields[key]}")
                seen.add(key)
            else:
                out.append(line)
        for key, val in fields.items():
            if key not in seen and val is not None:
                out.append(f"{key}: {val}")
        new_text = "---\n" + "\n".join(out) + "\n---\n" + text[fm.end():]
        tmp = entry.with_suffix(".md.tmp")
        tmp.write_text(new_text, encoding="utf-8")
        os.replace(tmp, entry)
        return True
    except (OSError, ValueError) as e:
        print(f"note: lifecycle field sync skipped for {agent} ({e}); "
              f"lineage is the record and is unaffected", file=sys.stderr)
        return False


def today():
    return now()[:10]


from lib.lifecycle_target import lifecycle_lock, resolve, TargetError


def serialized(fn):
    def call(args):
        try:
            # Resolve target first so missing context leaves no lock artifact.
            if fn.__name__ == 'cmd_retire':
                resolve(Path(args.root).resolve(), args.agent, getattr(args, 'generation', None),
                        allow_retired=True, use_binding=not bool(getattr(args, 'generation', None)))
            with lifecycle_lock(Path(args.root).resolve(), args.agent):
                return fn(args)
        except TargetError as exc:
            raise SystemExit(str(exc)) from exc
    return call


@serialized
def cmd_born(args):
    root = Path(args.root).resolve()
    path = lineage_path(root, args.agent)
    lines = read_lines(path)
    births = [row for row in lines if row.get("t") == "born"]
    claim = (len(births) == 1 and births[0].get("by") == "studio-genesis"
             and GEN_RE.fullmatch(str(births[0].get("gen") or "")) is not None
             and args.by != "studio-genesis"
             and not any(row.get("t") == "retired"
                         and row.get("gen") == births[0].get("gen") for row in lines))
    gen = births[0]["gen"] if claim else next_generation(lines, args.prefix)

    open_gen = current(lines)
    notes = []
    if claim:
        notes.append("claimed unlived genesis placeholder; generation unchanged")
    elif open_gen and not open_gen["retired"]:
        notes.append(f"{open_gen['gen']} never retired; recorded, not blocked")

    prev = None
    for l in lines:
        if l.get("t") == "born":
            prev = l.get("gen")

    record = {"t": "born", "gen": gen, "at": now(), "by": args.by}
    if args.model:
        record["model"] = args.model
    if notes:
        record["notes"] = notes
    append(path, record)
    born_fields = {"status": "active", "generation": gen,
                   "last_session": f"'{today()}'",
                   "last_updated": f"'{today()}'",
                   "born_at": f"'{record['at']}'",
                   # S3 (f0153e0eb53e): retire wrote retired_at; a birth must clear
                   # it or the active entry reads retired-before-born forever.
                   "retired_at": None}
    if claim:
        born_fields["predecessor"] = None
    elif prev:
        born_fields["predecessor"] = prev
    if args.model:
        # metis-g111 2026-08-23: the sleeve is a lifecycle fact the lineage line already
        # carries; without this the entry's model: goes stale on every sleeve change.
        born_fields["model"] = args.model
    sync_entry(root, args.agent, born_fields)
    wrote, shared = [], []
    told = announce(root, args.agent, record, wrote, shared=shared)
    if told:
        notes.append(told)
    stranded = unmerged_note(root)
    if stranded:
        notes.append(stranded)
    # f01562c7263e: a birth on main is committed and pushed, so the crew's other clones can
    # see it (a birth only this clone knows about is a birth that did not happen for them,
    # and another machine could be issued the same generation). After every write, by
    # pathspec: the lineage file, the unified entry this birth synced, and the one event
    # stream its broadcast wrote. Never refuses: any failure is a note, and the line is
    # already on disk. Main only, because the push is `HEAD:main`. Never for the genesis
    # placeholder (`--by studio-genesis`): tropo-genesis-companions.py births each companion
    # mid-install, and a commit per companion would leave a half-installed Studio in the
    # customer's history; genesis is an install step, not an agent boot, so nobody needs telling.
    step = None
    if (not getattr(args, "no_commit", False) and args.by != "studio-genesis"
            and on_main(root)):
        entry = resolve_entry(root, args.agent)
        # f015357f9b6c (R2, A218 evt 3496): the crew brief is a function of the lineage, so the birth that changes the
        # lineage renders it and commits it in the same commit. Rendered AFTER the line, the card sync and the
        # broadcast, so it names the newborn; and only when this birth will commit, so a --no-commit, genesis or
        # side-branch birth leaves the brief exactly as it was. Any failure is a note, never a refused birth.
        brief = rerender_crew_brief(root, timeout=30)
        if brief["status"] == "failed":
            notes.append(f"crew brief not rendered: {brief['detail']}")
        step = commit_and_push(
            root,
            [f"agents/{args.agent}/lineage.jsonl",
             *([str(entry.relative_to(root))] if entry else []),
             *wrote,
             *(["00-crew-brief.md"] if brief["status"] == "rendered" else [])],
            f"{args.agent} {gen} born {record['at']}",
            carry_tool_log=False, timeout=30, refuse_ahead=True)
        if step["status"] in COMMIT_TROUBLE:
            notes.append(f"birth {step['status']}: {step['detail']}")
        # f015e60ccdee: after the birth commit, outside its locks; only where this birth pushes, and there is a remote
        if shared and _has_remote(root):
            unsent = send_birth_line(root, args.agent, shared[0], step)
            if unsent:
                notes.append(unsent)

    print(json.dumps({"generation": gen, "agent": args.agent, "notes": notes}))
    for n in notes:
        print(f"note: {n}", file=sys.stderr)
    if step and step["status"] not in COMMIT_TROUBLE:
        print(f"  {step['step']}: {step['status']} {step['detail']}".rstrip(), file=sys.stderr)
    return 0


# --------------------------------------------------------------------------- #
# One-call retirement (f015aaec5748)                                           #
#                                                                              #
# THE PRINCIPLE EVERY FUNCTION BELOW IS BUILT AROUND, and the one a reviewer   #
# should fail this build on: THE TOOL OWNS THE MECHANICS, THE AGENT OWNS THE   #
# WORDS. Every text here is passed in verbatim by the retiring agent and is    #
# never generated, summarised or rephrased. A tool that writes an agent's      #
# status note in its own words makes the lineage a fiction, and any string     #
# this tool composes on the agent's behalf is a defect, not a convenience.     #
#                                                                              #
# T80 measured a complete close at 18 invocations, 6 writes, 3 commits and 2   #
# pushes — one of which died on an apostrophe under zsh. That is the wrapper   #
# this section removes.                                                        #
#                                                                              #
# NOTHING HERE MAY REFUSE A CLOSE (AC6). Every helper returns a report and     #
# swallows its own failure; the close is ungated and stays ungated. A dead     #
# session cannot come back to finish a ceremony that refused it.               #
# --------------------------------------------------------------------------- #

#: The envelope the tool stamps on a --memo line. Named HERE rather than left
#: to each caller because one agent's memory file already carries four
#: different hand-written shapes from months of appends (metis-g137). The tool
#: owns ts/generation/kind; the agent's text goes verbatim into `note`.
MEMO_KIND = "retirement"
CAPTAINS_LOG_REL = Path("library") / "captains-log.md"


def _report(step, status, detail=""):
    return {"step": step, "status": status, "detail": detail}


#: The commit step's outcomes that need SAYING (a birth turns them into a note, a retirement into a
#: WARN line). `not-committed` is new with the integrate-first rule (argus-a207's gate on
#: f01562c7263e): behind origin and unable to fast-forward, so NOTHING was committed.
COMMIT_TROUBLE = ("failed", "committed-not-pushed", "not-committed")


def drain_preflight(root, agent):
    """Step 5. WARN, never refuse, and NEVER CONSUME (f0154b0493ed).

    Mike's rule (f015cb737702): a machine refuses only the structurally
    impossible. An open thread at retirement is a thing to say loudly, not a
    reason to trap an agent mid-close.

    It runs `tropo-check-events.py --count-only`, which writes nothing: no cursor,
    no receipt, no projection heal. It used `--json`, the real drain, which
    advances the party's cursor and writes read receipts, so a predecessor's late
    retry consumed events addressed to the party its successor was waiting on.
    """
    import subprocess  # deliberately local: unreachable until after the append
    tool = root / "vault" / "tools" / "tropo-check-events.py"
    if not tool.is_file():
        return _report("preflight", "absent", "tropo-check-events.py not found"), 0
    try:
        done = subprocess.run([sys.executable, str(tool), "--as", agent, "--count-only"],
                              cwd=str(root), capture_output=True, text=True, timeout=180)
    except Exception as error:  # noqa: BLE001 — never block a close
        return _report("preflight", "unavailable", str(error)[:200]), 0
    said = (done.stdout or "").strip().splitlines()
    line = said[-1] if said else ""
    counted = re.search(r"bus: (\d+) new for \S+, (\d+) reply_required unanswered", line)
    if line.startswith("bus: quiet"):
        return _report("preflight", "clear", "bus: quiet (counted, not drained)"), 0
    if not counted:
        cause = _last_meaningful_line(done.stderr) or line or f"exit {done.returncode}"
        return _report("preflight", "unavailable", f"could not count: {cause}"[:200]), 0
    new, open_threads = int(counted.group(1)), int(counted.group(2))
    if not open_threads:
        return _report("preflight", "clear", f"{new} new, no unanswered reply_required "
                                             f"(counted, not drained)"), 0
    return _report("preflight", "warn",
                   f"{open_threads} unanswered reply_required, {new} new (counted, not drained: "
                   f"the close never consumes events; drain them with tropo-check-events.py)"), open_threads


def append_memo(root, agent, gen, text):
    """Step 1. A raw append. No curation, ever — not a dispatch, not a score.

    The line carries `close: close:<slug>:<GEN>`, the marker its reconciler reads
    (f0154b0493ed); the agent's words stay verbatim in `note`. The file is resolved
    through memory_surfaces (close_effects.memo_path)."""
    path = close_effects.memo_path(root, agent)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # A TORN LAST LINE (a neighbour's append killed mid-row) gets exactly one newline first,
        # so this close's row is its own line and its reconciler can find it after a kill;
        # glued onto the partial bytes it was unparseable and a retry wrote the memo twice
        # (A209, task f0156151bb9a). The partial bytes are not edited or deleted.
        torn = ""
        if path.is_file() and path.stat().st_size:
            with path.open("rb") as tail:
                tail.seek(-1, os.SEEK_END)
                if tail.read(1) != b"\n":
                    torn = (f"{path.relative_to(root)}: its last line had no newline (a torn write by "
                            f"another writer); one newline was added before this close's row; nothing "
                            f"was edited or deleted")
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n" if torn else "")   # the terminator
            handle.write(json.dumps(
                {"ts": now(), "generation": gen, "kind": MEMO_KIND, "note": text,
                 "close": close_effects.close_id(agent, gen)},
                ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        report = _report("memo", "appended", str(path.relative_to(root)))
        if torn:
            report["torn"] = torn
        return report
    except OSError as error:
        return _report("memo", "failed", str(error)[:200])


def append_captains_log(root, text, agent, gen):
    """Step 4. Verbatim append; creates the file's first line if absent. The marker
    `<!-- close:<slug>:<GEN> -->` goes on its own line AFTER the text's last line,
    never inside it (f0154b0493ed)."""
    path = root / CAPTAINS_LOG_REL
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with path.open("a", encoding="utf-8") as handle:
            if new:
                handle.write("# Captain's Log\n")
            handle.write(f"\n## {agent} {gen} — {now()[:10]}\n\n{text}\n"
                         f"{close_effects.marker(agent, gen)}\n")
            handle.flush()
            os.fsync(handle.fileno())
        return _report("captains-log", "created" if new else "appended",
                       str(path.relative_to(root)))
    except OSError as error:
        return _report("captains-log", "failed", str(error)[:200])


def append_status_note(root, agent, text, gen, entry_gen, latest):
    """Step 6. APPEND ONLY, and byte-identical when a successor owns the entry.

    TWO RULES, both from metis-g137's amendments and both load-bearing:

    AMENDMENT 2 (AC9) — when the unified entry's `generation:` is not the
    retiring generation, a successor already owns it. Leave it BYTE-IDENTICAL
    and carry the note on the lineage row instead. Late closes are real: she
    wrote that amendment while her own predecessor was still answering
    questions after she was born.

    AMENDMENT 3 — NEVER REMOVE ANY EXISTING NOTE. The playbook says historical
    notes age out "through the existing archive practice", and she searched and
    found that no such practice exists — only the phrase. A tool that deletes
    authored text with no named home for it destroys substrate, and it is
    another agent's voice.
    """
    if entry_gen != gen:
        # An entry naming no generation is not this generation's either (sa.skeptic 290, 11).
        # Reached only when the caller decided this entry is the note's home; the row is already
        # written, so say only what is true: the entry is untouched and the note is not here.
        return _report("status-note", "successor-owns-entry" if entry_gen else "absent",
                       f"entry {'belongs to ' + entry_gen if entry_gen else 'names no generation'}; "
                       f"left byte-identical, and the note was NOT written to it")
    entry = resolve_entry(root, agent)
    if entry is None:
        return _report("status-note", "absent",
                       "no unified entry; note carried on the lineage row instead")
    try:
        body = entry.read_text(encoding="utf-8")
        heading = "## §Status-Notes"
        if heading not in body:
            return _report("status-note", "no-section",
                           "entry has no §Status-Notes; the note has no home here")
        head, _, tail = body.partition(heading)
        # Newest first, immediately under the heading; nothing below is touched. The
        # close's marker is its own line after the paragraph, outside the authored text.
        entry.write_text(f"{head}{heading}\n\n{text}\n{close_effects.marker(agent, gen)}\n{tail}",
                         encoding="utf-8")
        return _report("status-note", "appended", str(entry.relative_to(root)))
    except OSError as error:
        return _report("status-note", "failed", str(error)[:200])


def _owned_locked_specs(root, agent):
    """[(uid, title)] of LOCKED dev-specs this agent owns or is assigned, read from SOURCE.

    From each record's own frontmatter, never from a derived table: that is the Studio's
    rule for a state assertion, it works on a fresh box, and this file is forbidden from
    reaching the derived tables at all (see the module docstring, defence 3). Measured
    2026-09-20: 5,874 files in about one second.
    """
    found = []
    files = root / "vault" / "files"
    if not files.is_dir():
        return found
    for path in sorted(files.glob("*.md")):
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                text = handle.read(16000)
                if text.startswith("---") and "\n---" not in text[3:]:
                    text += handle.read()      # a frontmatter longer than the first read
        except OSError:
            continue
        if not text.startswith("---"):
            continue
        scalars = {}
        for line in close_effects.text_lines(text[3:text.find("\n---", 3)]):  # "\n" only: a title can hold U+2028
            if line[:1] in (" ", "\t", "-", "#") or ":" not in line:
                continue
            key, _, value = line.partition(":")
            scalars[key.strip()] = value.split(" #", 1)[0].strip().strip("'\"")
        if scalars.get("type") != "dev-spec" or scalars.get("status") != "locked":
            continue
        if agent.lower() in (scalars.get("owner", "").lower(), scalars.get("assigned_to", "").lower()):
            found.append((scalars.get("uid") or path.stem, scalars.get("title") or path.stem))
    return found


#: A traceback's final "SomeError: message" line — qualified names included
#: (yaml.scanner.ScannerError), and Refusal/Warning/Exception shapes this Studio raises.
_EXCEPTION_LINE = re.compile(r"^[A-Za-z_][\w.]*(Error|Exception|Refusal|Warning|Interrupt)\b[^:]*:\s*\S")


def _last_meaningful_line(stderr) -> str:
    """The line of a failed view's stderr that actually names the cause.

    f0155913b62c defect 2. Python puts the useful sentence LAST in a traceback,
    under the frame noise, so the last non-empty line is the one to carry. Lines
    that are pure traceback scaffolding are skipped: "Traceback (most recent call
    last):" and the indented `File "..."` / source-echo frames say where, never
    what, and a table that quoted them would be as unhelpful as the count it
    replaces.

    Returns "" when there is nothing worth quoting, so the caller can fall back
    to the exception it caught rather than print an empty reason.
    """
    text = stderr if isinstance(stderr, str) else ""
    lines = text.splitlines()

    # PREFER THE EXCEPTION LINE, not merely the last one — found by running this
    # on a real ScannerError. YAML errors are MULTI-LINE: the final line is
    # `in "<unicode string>", line 4, column 44`, a location with no cause, and
    # "the last non-empty line" happily returned it. The reason the table exists
    # is to name the cause, so a rule that picks the address instead is the same
    # defect in a new field.
    for index in range(len(lines) - 1, -1, -1):
        stripped = lines[index].strip()
        if lines[index].startswith((" ", "\t")) or not stripped:
            continue
        if _EXCEPTION_LINE.match(stripped):
            tail = [stripped]
            # Carry an immediately-following location line, which is what makes
            # a YAML error actionable: the cause AND where it is.
            for follow in lines[index + 1:index + 2]:
                if follow.strip().startswith("in \""):
                    tail.append(follow.strip())
            return " ".join(tail)[:300]

    for line in reversed(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("Traceback (most recent call", "File \"")):
            continue
        if line.startswith("    "):  # an echoed source line under a File frame
            continue
        return stripped[:300]
    return ""


def receipts_at_close(root, agent, gen):
    """The close's receipt table, in the TOOL's words, beside the letter. Never refuses.

    f015671d8547 (Mike, 2026-09-20: "Proceed"). Three Argus generations closed with the
    same sentence — every defect I shipped was caught by running it or by a colleague —
    and on 2026-09-20 four surfaces, a retirement letter among them, said a criterion was
    "built" while `tropo-verify.py --show` said `prose only` for it. The instrument knew
    and nothing on the path where claims are made asked it. This asks it, at the one
    moment a claim is about to become a successor's plan.

    WHY A SIBLING FILE AND NOT THE LETTER. One-call retirement's AC2 (f015aaec5748) makes
    the letter byte-identical to what the agent passed: "the tool never generates,
    summarises or rephrases", and a reviewer is told to treat any string this tool composes
    on the agent's behalf as a defect. So the table is `transfers/<GEN>.receipts.md`, the
    tool's words under the tool's name, and the letter is not touched.

    WHY A SUBPROCESS. This file may not load another tool by path and may not reach the
    derived tables (test_the_birth_path_reaches_nothing). The receipt view runs as its own
    process, AFTER the lineage row is on disk, with a timeout, and every failure is a
    reported step, never a refusal. The specs are found from their source files.

    Four answers that must never look alike: a table; "owns no locked dev-spec";
    "the receipt view is not in this Studio"; and a spec whose view could not be read.
    """
    dest = root / "agents" / agent / "transfers" / f"{gen}.receipts.md"
    if dest.exists():
        return _report("receipts", "already-written", str(dest.relative_to(root))), dest
    tool = Path(__file__).resolve().parent / "tropo-verify.py"
    if not tool.is_file():
        return _report("receipts", "unavailable",
                       "no tropo-verify.py in this Studio — NO RECEIPT TABLE WAS WRITTEN; "
                       "nothing here says which criteria were verified"), None
    try:
        specs = _owned_locked_specs(root, agent)
    except Exception as error:  # noqa: BLE001 — the close must land
        return _report("receipts", "failed", f"could not read the dev-specs: {error}"[:200]), None
    import subprocess  # deliberately local
    out = [f"# Receipts at retirement — {agent} {gen}", "",
           f"*Written by `tropo-lineage.py retire` at {now()}, not by the agent. The letter beside "
           f"this file, `{gen}.md`, is the agent's own words and was not touched. Every verdict "
           f"below was read from a run journal by `tropo-verify.py --show`. **\"prose only\" means "
           f"no receipt exists, whatever a letter, a commit message or a board says.** Only "
           f"`pass` is a pass. (task f015671d8547)*", ""]
    totals = {}
    view_errors: list = []
    banner_at = len(out)  # where a one-line "every spec failed, and here is why" goes
    if not specs:
        out.append(f"**{agent} owns no locked dev-spec in this Studio**, so there is no "
                   f"criterion whose state a successor could be misled about.")
    for uid, title in specs:
        out += [f"## {title}", "", f"`{uid}`", ""]
        done = None
        try:
            done = subprocess.run([sys.executable, "-B", str(tool), uid, "--show", "--json",
                                   "--root", str(root)],
                                  capture_output=True, text=True, timeout=120)
            shown = json.loads(done.stdout)
        except Exception as error:  # noqa: BLE001
            # f0155913b62c defect 2: SAY WHY. argus-a189's close printed
            # "11 view-unreadable" eleven times and the reason it gave was the
            # JSON decoder's "Expecting value: line 1 column 1" — which is simply
            # what EMPTY STDOUT looks like, and says nothing about the cause. The
            # cause was on the view's STDERR, naming the record, and this function
            # already captured it and threw it away.
            detail = _last_meaningful_line(getattr(done, "stderr", "")) or str(error)[:160]
            view_errors.append(detail)
            totals["view-unreadable"] = totals.get("view-unreadable", 0) + 1
            out += [f"**The receipt view could not be read for this spec** — {detail}. "
                    f"That is not the same as no receipts.", ""]
            continue
        if shown.get("no_run"):
            out += [f"*No run resolves for this spec: {shown['no_run']}*", ""]
        out += ["| Criterion | Receipt | Verifier | Commit |", "|---|---|---|---|"]
        for cid, row in (shown.get("by_criterion") or {}).items():
            verdict = "prose only" if row is None else str(row.get("verdict"))
            totals[verdict] = totals.get(verdict, 0) + 1
            if row is None:
                out.append(f"| {cid} | **prose only** | — | — |")
            else:
                who = str(row.get("verifier") or "?") + (
                    " (the author's line)" if row.get("verifier_is_author_line") else "")
                out.append(f"| {cid} | {verdict} | {who} | `{str(row.get('commit') or '')[:12]}` |")
        for where in shown.get("unreadable") or []:
            out.append(f"| — | UNREADABLE journal line {where} | — | — |")
        out.append("")
    # EVERY SPEC FAILED FOR THE SAME REASON: say it ONCE, at the top, where the
    # first thing read is the cause and not the eleventh repetition of a symptom.
    # A table that repeats "view-unreadable" per spec makes one broken record look
    # like eleven broken specs — which is exactly how argus-a189's close read.
    shared = ""
    if specs and len(view_errors) == len(specs) and len(set(view_errors)) == 1:
        shared = view_errors[0]
        out[banner_at:banner_at] = [
            f"> **EVERY spec below is `view-unreadable`, and it is ONE cause, not "
            f"{len(specs)}:** {shared}",
            ">",
            "> Nothing here says these criteria are unverified — it says the "
            "instrument could not answer. Fix the cause and re-run "
            "`tropo-verify.py --show` before reading anything below as a verdict.",
            "",
        ]
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("\n".join(out).rstrip("\n") + "\n", encoding="utf-8")
    except OSError as error:
        return _report("receipts", "failed", f"could not write {dest.name}: {error}"[:200]), None
    summary = ", ".join(f"{count} {verdict}" for verdict, count in sorted(totals.items())) \
        or "no locked dev-spec owned"
    # The close's own one-line report carries the cause too: that line is what the
    # retiring agent actually reads, and a bare count sent A189 looking in the
    # wrong place at the one moment he had least attention to spare.
    if shared:
        summary += f" — ONE cause for all of them: {shared}"
    elif view_errors:
        summary += f" — first unreadable: {view_errors[0]}"
    return _report("receipts", "written",
                   f"{dest.relative_to(root)} — {len(specs)} locked spec(s): {summary}"), dest


def rerender_crew_brief(root, timeout=120):
    """Step 6b. ABSENT IS NOT A FAILURE — a shipped Studio carries no brief.

    AC7's whole reason: a required step that could not pass in the shipped
    product made every customer's first retirement read OPEN forever.

    Called by the close (step 6b) and, since f015357f9b6c, by a birth that is about to commit: both then COMMIT the
    brief with their lineage line (the close through `owned_at`, the birth through its pathspec), so it is never left
    dirty for whichever commit comes next. `timeout` is the birth's to shorten: a boot must not wait on a renderer.
    """
    import subprocess  # deliberately local: unreachable until after the append
    brief = root / "00-crew-brief.md"
    if not brief.is_file():
        return _report("crew-brief", "absent", "no 00-crew-brief.md in this Studio")
    renderer = root / "vault" / "tools" / "6510afc7.py"
    if not renderer.is_file():
        return _report("crew-brief", "absent", "renderer not present")
    try:
        done = subprocess.run([sys.executable, str(renderer)], cwd=str(root),
                              capture_output=True, text=True, timeout=timeout)
        if done.returncode != 0:
            return _report("crew-brief", "failed", (done.stderr or "")[-160:].strip())
        return _report("crew-brief", "rendered", (done.stdout or "").strip()[:120])
    except Exception as error:  # noqa: BLE001
        return _report("crew-brief", "failed", str(error)[:200])


def cited_evidence_paths(record):
    """The files the retire line cites by sha256: the boot baseline and the scratch receipt.

    The close commits what its own line cites (Argus A198's gate, S1). Before this, the line
    carried each file's sha and the commit left the file behind, so from any other clone the
    successor's packet read the receipt as `unavailable`, and each successor committed its
    predecessor's baseline by hand (A196 A195's, A197 A196's, T94 T93's, A198 A197's).
    Only a captured, Studio-relative path is cited; anything else is skipped, never refused.
    """
    paths = []
    for key in ('boot_baseline', 'scratch_receipt'):
        ref = record.get(key)
        if not isinstance(ref, dict) or ref.get('status') != 'captured':
            continue
        cited = ref.get('path')
        if isinstance(cited, str) and cited and not Path(cited).is_absolute() and '..' not in Path(cited).parts:
            paths.append(cited)
    return paths


def on_main(root):
    """True only on a checked-out branch named `main`. Detached HEAD, another branch, no
    repository and a git that cannot answer are all False.

    A birth pushes `HEAD:main`, so from any other branch that would publish the branch.
    The same harm as f0158609acd0, and a birth on a side branch keeps saying so instead.
    """
    import subprocess  # deliberately local: unreachable until after the append
    try:
        r = subprocess.run(["git", "symbolic-ref", "--short", "-q", "HEAD"], cwd=str(root),
                           capture_output=True, text=True, timeout=10)
    except Exception:  # noqa: BLE001 — a question about git never costs a birth
        return False
    return r.returncode == 0 and r.stdout.strip() == "main"


def commit_and_push(root, paths, message, carry_tool_log=True, timeout=120, refuse_ahead=False):
    """Step 8. Q1: PATHSPEC ONLY, never -a, never force, push only fast-forward.

    `carry_tool_log=False` and a short `timeout` are the birth's (f01562c7263e): a birth
    commits its own three files, not this machine's tool-call logs, and a hung network
    must not hold a boot for minutes.

    A live co-resident's work sits in this same tree — four agents shared it
    the night this was built — so `-a` would take a collaborator's uncommitted
    work into a retirement commit. On a non-fast-forward the tool STOPS and
    says so: it does not rebase, does not merge, does not retry. An emitted
    event is not delivered until pushed (`bca49394`), so the push is part of
    the close, but a forced one is never the answer.

    The COMMIT is scoped too, not only the add (argus-a193, 2026-09-23). This
    step used to run `git add -- <paths>` and then a bare `git commit`, which
    takes the whole shared index: whatever a co-resident had staged at that
    moment rode into the retirement commit under the retiring agent's name.
    The same shape put argus-a193's boot files into metis-g145's commit
    6a84f219c. lib/scoped_commit.py commits exactly these paths and leaves a
    neighbour's staged work staged.
    """
    import subprocess  # deliberately local: unreachable until after the append
    def git(*args, **kw):
        return subprocess.run(["git", *args], cwd=str(root), capture_output=True,
                              text=True, timeout=timeout, **kw)
    try:
        if git("rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
            return _report("commit", "absent", "not a git work tree — a plain Studio is a real shape")
        # This machine's changed tool-call log files ride along, so a retiring
        # machine leaves nothing unsynced (f0159d2e3913). Outside-repo files are
        # skipped by carry_paths, never refused. Every skip is named on this step,
        # and a missing log module or a git that cannot answer never decides the
        # close (Argus A195's rulings, evt 1413).
        if not carry_tool_log:
            carried, skipped = [], []
        else:
            try:
                from lib import tool_log
            except ImportError as exc:
                carried, skipped = [], [f"tool_log unavailable: {type(exc).__name__}: {exc}"]
            else:
                carried, skipped = tool_log.carry_paths(root, root)
        noted = "".join(f"; tool-log: skipped ({reason})" for reason in skipped)
        paths = list(paths) + carried
        existing = [p for p in paths if (root / p).exists()]
        if not existing:
            return _report("commit", "nothing", "no paths to commit" + noted)
        from lib import scoped_commit
        # INTEGRATE BEFORE COMMITTING (argus-a207's gate on f01562c7263e, 2026-10-04). This step
        # used to commit first and fetch afterwards, so an origin that had moved left a local
        # commit that could not fast-forward, and in the shared primary that diverges main for every
        # agent (his own boot that morning: behind 5, Metis's files overlapping). On main, fetch and
        # fast-forward FIRST. Behind and not integrable (a dirty file in the way, or a diverged
        # history): commit NOTHING and say why; the files are written, the line is on disk, and the
        # cure is one `git pull --ff-only` away. Offline still commits locally, as before.
        #
        # AHEAD of origin is the mirror case (argus-a207's second gate, 2026-10-04): a neighbour's
        # UNPUSHED commit on main, origin unmoved. A push of HEAD:main publishes it, so the birth
        # would have published someone else's work with exit 0 and no note. Ahead before committing
        # means no commit, naming those commits.
        #
        # OFF main (f015d5f007db, ruled with the lean): commit by pathspec as before, but NEVER push
        # HEAD:main from another branch: that fast-forwards main to the branch's tip and publishes
        # every commit on it. The step says it committed there and did not push.
        #
        # THE FETCH DECIDES NOTHING (G1, argus-a208's third gate, 2026-10-04). These checks used to sit
        # inside `if fetch succeeded`, so when the fetch failed (offline, an auth hiccup, a concurrent
        # fetch losing the ref lock) and the push still worked, a birth published a neighbour's
        # unpushed commit with exit 0 and no note. They now run against the LAST-KNOWN origin/main
        # whatever the fetch did; only a tree that has never seen origin/main skips them, and the wall
        # before the push still stands for it.
        main_tree = on_main(root)
        if main_tree:
            fetched = git("fetch", "origin", "--quiet").returncode == 0
            last_known = "" if fetched else " (last-known; this step's fetch failed)"
            if git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main").returncode == 0:
                behind = git("rev-list", "--count", "HEAD..origin/main").stdout.strip()
                if behind in ("", "0") and refuse_ahead:
                    ahead = git("rev-list", "--count", "origin/main..HEAD").stdout.strip()
                    if ahead not in ("", "0"):
                        # A BIRTH has no unpushed commit of its own, so anything ahead is someone
                        # else's, and a push would publish it. (A CLOSE commits its own files here and
                        # meets the wall before its push instead: argus-a208's ruling, evt 2052.)
                        shas = git("rev-list", "--max-count=5", "origin/main..HEAD").stdout.split()
                        names = ", ".join(s[:9] for s in shas)
                        return _report(
                            "commit", "not-committed",
                            f"this tree's main is {ahead} commit(s) ahead of origin/main{last_known} "
                            f"({names}): unpushed work, possibly a neighbour's, and a push from here "
                            f"would publish it. NOTHING was committed. The files are written. Push or "
                            f"set those commits aside first, then commit these files by pathspec and push."
                            + noted)
                if behind not in ("", "0"):
                    merged = git("merge", "--ff-only", "--quiet", "origin/main")
                    if merged.returncode != 0:
                        err = [ln.strip() for ln in (merged.stderr or "").splitlines() if ln.strip()]
                        in_the_way = [ln for ln in (merged.stderr or "").splitlines() if ln.startswith("\t")]
                        cause = (err[0] if err else f"exit {merged.returncode}")[:160]
                        if in_the_way:
                            cause += ": " + ", ".join(p.strip() for p in in_the_way[:3])
                        return _report(
                            "commit", "not-committed",
                            f"origin/main is {behind} commit(s) ahead and this tree cannot fast-forward "
                            f"to it ({cause}). NOTHING was committed: a commit here would leave main "
                            f"unable to fast-forward for every agent sharing this tree. The files are "
                            f"written. Integrate (git pull --ff-only, or tropo-sync), then commit them "
                            f"by pathspec and push." + noted)
        done = scoped_commit.commit_paths(root, existing, message)
        if done.status == scoped_commit.NOTHING:
            return _report("commit", "nothing", "paths already committed" + noted)
        if done.status != scoped_commit.COMMITTED:
            return _report("commit", "failed", f"{done.status}: {done.detail}"[-200:] + noted)
        head = done.sha[:9]
        if not main_tree:
            named = git("symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
            where = f"branch {named}" if named else "a detached HEAD"
            return _report("commit", "committed-not-pushed",
                           f"{head} committed by pathspec on {where}, NOT pushed: this tree is not on main, "
                           f"and `git push origin HEAD:main` from here would fast-forward main to that "
                           f"branch's tip and publish every other commit on it. Return the tree to main, or "
                           f"push these files from your own clone." + noted)
        git("fetch", "origin", "--quiet")
        behind = git("rev-list", "--count", "HEAD..origin/main").stdout.strip()
        if behind and behind != "0":
            return _report("commit", "committed-not-pushed",
                           f"{head} committed; origin/main is {behind} ahead — NOT a fast-forward. "
                           f"Nothing rebased, merged or forced. Integrate and push by hand." + noted)
        # THE WALL (G1, argus-a208's cure part 1; his ruling evt 2052 part 3): push only when what a push
        # of HEAD:main would publish is exactly the commit this step made. Anything else in
        # origin/main..HEAD is a commit this step did not make, and publishing another agent's commit to
        # origin is an outward act nobody can take back without force, so the step does NOT push. It
        # says so with a WARN that names each such commit and gives the cure; running that push is the
        # explicit confirm (f015cb737702: a loud warning plus an explicit confirm, never a denial and
        # never silent). It cannot tell an agent's own clone from a shared tree, so it asks in both.
        # For a CLOSE this replaces T104's push-and-name: naming after publishing is a warning without
        # the confirm. For a BIRTH it is a note, the second stop behind the ahead check above.
        listed = git("log", "--format=%H %s", "origin/main..HEAD")
        unpushed = [ln.split(" ", 1) for ln in listed.stdout.splitlines() if ln.strip()]
        if listed.returncode != 0:
            return _report("commit", "committed-not-pushed",
                           f"{head} committed by pathspec, NOT pushed: `git log origin/main..HEAD` could not "
                           f"say what a push would publish ({(listed.stderr or '').strip()[:100]}). Check "
                           f"`git log origin/main..HEAD`, then `git push origin HEAD:main`." + noted)
        others = [(sha, (rest or [""])[0]) for sha, *rest in unpushed if sha != done.sha]
        if others:
            shown = "; ".join(f"{sha[:9]} {subject}".strip() for sha, subject in others[:10])
            more = f"; and {len(others) - 10} more" if len(others) > 10 else ""
            return _report("commit", "committed-not-pushed",
                           f"WARN: {head} committed by pathspec, NOT pushed: origin/main..HEAD also holds "
                           f"{len(others)} commit(s) this step did not make ({shown}{more}), and a push "
                           f"would publish them. Inspect them (`git log origin/main..HEAD`), then run "
                           f"`git push origin HEAD:main` to publish them with this commit." + noted)
        pushed = git("push", "origin", "HEAD:main")
        if pushed.returncode != 0:
            return _report("commit", "committed-not-pushed",
                           f"{head} committed; push failed: {(pushed.stderr or '')[-140:].strip()}" + noted)
        return _report("commit", "pushed", f"{head} committed by pathspec and pushed" + noted)
    except Exception as error:  # noqa: BLE001 — a close is never blocked by git
        return _report("commit", "failed", str(error)[:200])


#: Delivery outcomes of a close (f0154b0493ed, Output).
DELIVERY_STATES = ("delivered", "committed-not-pushed", "not-committed", "pending-decision", "absent")


def close_commit_and_push(root, agent, gen, owned_at, message, carry_tool_log=True, timeout=120):
    """The close's step 8 (f0154b0493ed): OWN CONTENT ONLY, through a private index.

    `owned_at(head)` returns {path: close_effects.Owned}: for every path in the delivery
    set, the bytes this close owns (HEAD's blob plus only what it wrote, or the whole
    working file where it is the only writer). Those bytes are committed with
    scoped_commit.commit_blobs, never the working tree, so a neighbour's paragraph in the
    shared Captain's Log, a successor's uncommitted birth line in the shared lineage file
    and anyone's staged entry stay exactly where they were.

    DELIVERED is read from origin, never from a receipt: after a fetch, every path's own
    content is on origin/main. A push made by hand counts. A commit that delivered an
    earlier revision does not, once the close has written anything newer.

    PUSH follows f01562c7263e as landed (integrate first; nothing pushed from off main)
    with the close-ahead rule of evt 2052: push only when every commit in
    origin/main..HEAD carries this generation's lifecycle trailer (Tropo-Close, or
    Tropo-Fold for this generation). Anything else: committed and not pushed, with a
    WARN naming each such commit and the cure. Never forced, rebased or merged.
    """
    import subprocess  # deliberately local: unreachable until after the append
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"

    def git(*args):
        return subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True,
                              timeout=timeout, env=env)

    kept = []   # paths whose shared index entry someone staged differently, left as they staged it

    def result(status, detail, pending=(), committed=""):
        if status not in DELIVERY_STATES:   # the spec's vocabulary; anything else is a defect here
            raise ValueError(f"delivery status {status!r} is not one of {DELIVERY_STATES}")
        return {"status": status, "detail": detail, "pending": list(pending), "committed": committed,
                "kept": list(kept)}

    try:
        if git("rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
            return result("absent", "not a git work tree — a plain Studio is a real shape")
        if git("rev-parse", "--verify", "-q", "HEAD").returncode != 0:
            return result("not-committed", "the repository has no commits yet; nothing was committed")

        def origin_known():
            return git("rev-parse", "--verify", "--quiet", "refs/remotes/origin/main").returncode == 0

        def count(spec):
            return int(git("rev-list", "--count", spec).stdout.strip() or 0)

        # Names differ from commit_and_push's on purpose: test_birth_pushes' one-line mutants
        # anchor on that function's text and must match it exactly once.
        main_branch = on_main(root)
        last_known = ""
        if main_branch:
            fetched_ok = git("fetch", "origin", "--quiet").returncode == 0
            last_known = "" if fetched_ok else " (last-known; this step's fetch failed)"
            if origin_known():
                behind = count("HEAD..origin/main")
                if behind:
                    merged = git("merge", "--ff-only", "--quiet", "origin/main")
                    if merged.returncode != 0:
                        err = [ln.strip() for ln in (merged.stderr or "").splitlines() if ln.strip()]
                        in_the_way = [ln.strip() for ln in (merged.stderr or "").splitlines()
                                      if ln.startswith("\t")]
                        cause = (err[0] if err else f"exit {merged.returncode}")[:160]
                        if in_the_way:
                            cause += ": " + ", ".join(in_the_way[:3])
                        mine = [c for c in (close_effects.unpushed(root) or [])
                                if close_effects.is_own_lifecycle(c, agent, gen)]
                        return result(
                            "committed-not-pushed" if mine else "not-committed",
                            f"origin/main is {behind} commit(s) ahead and this tree cannot fast-forward "
                            f"to it ({cause}). NOTHING was committed this run: a commit here would leave "
                            f"main unable to fast-forward for every agent sharing this tree. Integrate "
                            f"(git pull --ff-only, or tropo-sync), then run retire again for {agent} {gen}: "
                            f"every effect, and any --accept or --redo already recorded in the close "
                            f"journal, is not repeated, and this close's own content is committed then.")
        head = git("rev-parse", "HEAD").stdout.strip()
        owned = owned_at(head)
        pending = sorted(p for p, own in owned.items() if own.pending)
        pending_named = "; ".join(f"{p}: {owned[p].pending}" for p in pending)
        changed = {p: own.blob for p, own in owned.items()
                   if not own.pending and own.blob is not None and own.blob != own.head}
        committed, noted = "", ""
        if changed:
            if carry_tool_log:
                try:
                    from lib import tool_log
                    carried, skipped = tool_log.carry_paths(root, root)
                except Exception as exc:  # noqa: BLE001 — a log never decides the close
                    carried, skipped = [], [f"tool_log unavailable: {type(exc).__name__}: {exc}"]
                noted = "".join(f"; tool-log: skipped ({reason})" for reason in skipped)
                for carried_path in carried:
                    rel = Path(carried_path).resolve().relative_to(root).as_posix() \
                        if Path(carried_path).is_absolute() else str(carried_path)
                    if rel not in changed:
                        try:
                            changed[rel] = (root / rel).read_bytes()
                        except OSError:
                            pass
            from lib import scoped_commit
            done = scoped_commit.commit_blobs(root, changed, message, head, fault=close_effects.fault)
            if done.status == scoped_commit.COMMITTED:
                committed = done.sha
                kept.extend(done.others_staged)
                if done.notes:
                    noted += "; " + "; ".join(done.notes)
            elif done.status != scoped_commit.NOTHING:
                return result("not-committed", f"{done.status}: {done.detail}" + noted, pending)
        made = f"{committed[:9]} committed from this close's own content" if committed else \
            "nothing new to commit"
        if pending:
            made += f"; PENDING a person's decision, not committed: {pending_named}"
        if not main_branch:
            branch = git("symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
            where = f"branch {branch}" if branch else "a detached HEAD"
            if origin_known() and close_effects.delivered(root, owned)[0] and not pending:
                return result("delivered", f"{made}; origin/main already holds this close's content",
                              pending, committed)
            return result("committed-not-pushed",
                          f"{made} on {where}, NOT pushed: this tree is not on main, and `git push origin "
                          f"HEAD:main` from here would fast-forward main to that branch's tip and publish "
                          f"every other commit on it. Return the tree to main, or push these files from "
                          f"your own clone." + noted, pending, committed)
        if not origin_known():
            return result("committed-not-pushed", f"{made}; there is no origin/main to deliver to" + noted,
                          pending, committed)
        git("fetch", "origin", "--quiet")
        ok, missing = close_effects.delivered(root, owned)
        if ok:
            return result("pending-decision" if pending else "delivered",
                          f"{made}; origin/main holds this close's own content" + noted, pending, committed)
        behind = count("HEAD..origin/main")
        if behind:
            return result("committed-not-pushed",
                          f"{made}; origin/main is {behind} ahead — NOT a fast-forward. Nothing rebased, "
                          f"merged or forced. Integrate and re-run." + noted, pending, committed)
        ahead = close_effects.unpushed(root)
        if ahead is None:
            return result("committed-not-pushed",
                          f"{made}, NOT pushed: `git log origin/main..HEAD` could not say what a push would "
                          f"publish. Check it, then `git push origin HEAD:main`." + noted, pending, committed)
        foreign = [c for c in ahead if not close_effects.is_own_lifecycle(c, agent, gen)]
        if foreign:
            listed = "; ".join(f"{sha[:9]} {subject}".strip() for sha, subject, _c, _f in foreign[:10])
            more = f"; and {len(foreign) - 10} more" if len(foreign) > 10 else ""
            return result("committed-not-pushed",
                          f"WARN: {made}, NOT pushed: origin/main..HEAD{last_known} also holds "
                          f"{len(foreign)} commit(s) this close did not make ({listed}{more}), and a push "
                          f"would publish them. Inspect them (`git log origin/main..HEAD`), then run "
                          f"`git push origin HEAD:main` to publish them with this close." + noted,
                          pending, committed)
        if not ahead:
            return result("pending-decision" if pending else "not-committed",
                          f"{made}; origin/main lacks this close's content at {', '.join(missing)} and "
                          f"there is nothing of it to push" + noted, pending, committed)
        from lib import scoped_commit  # this push can run with no commit of this run's own (v1.106 item 13)
        wrong_studio = scoped_commit.crew_refusal(root)
        if wrong_studio:
            return result("committed-not-pushed", f"{made}; not pushed: {wrong_studio}" + noted, pending, committed)
        pushed = git("push", "origin", "HEAD:main")
        if pushed.returncode != 0:
            return result("committed-not-pushed",
                          f"{made}; push failed: {(pushed.stderr or '').strip()[-160:]}" + noted,
                          pending, committed)
        git("fetch", "origin", "--quiet")
        ok, missing = close_effects.delivered(root, owned)
        if pending:
            return result("pending-decision", f"{made}; pushed" + noted, pending, committed)
        if ok:
            return result("delivered", f"{made}; pushed {len(ahead)} commit(s) of this close" + noted,
                          pending, committed)
        return result("committed-not-pushed",
                      f"{made}; pushed, yet origin/main lacks {', '.join(missing)}" + noted, pending, committed)
    except Exception as error:  # noqa: BLE001 — a close is never blocked by git
        return result("not-committed", f"the delivery step raised {type(error).__name__}: {error}"[:300])


def _gestures(args):
    """--accept / --redo, each with --reason: a person's decision, recorded in the journal.
    A gesture without its reason, or naming no known effect, is refused by name; the
    rest of the close proceeds (warn-safe default, f015cb737702)."""
    reason = (getattr(args, "reason", None) or "").strip()
    gestures, refused = {}, []
    for kind in ("accept", "redo"):
        for name in getattr(args, kind, None) or []:
            if name not in close_effects.EFFECTS:
                refused.append(f"--{kind} {name}: refused, no such effect. Cure: one of "
                               f"{', '.join(close_effects.EFFECTS)}")
            elif not reason:
                refused.append(f"--{kind} {name}: refused, a person's decision needs its reason. "
                               f"Cure: add --reason <text>. Nothing was {kind}ed.")
            elif name in gestures:
                refused.append(f"--{kind} {name}: refused, {name} is named by both --accept and --redo. "
                               f"Cure: name it once.")
                gestures.pop(name)
            else:
                gestures[name] = (kind, reason)
    return gestures, refused


def _file_bytes(path):
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


@serialized
def cmd_retire(args):
    root = Path(args.root).resolve()
    path = lineage_path(root, args.agent)
    lines = read_lines(path)
    live = resolve(root, args.agent, getattr(args, 'generation', None), allow_retired=True,
                   use_binding=not bool(getattr(args, 'generation', None)))
    gen = live['gen']
    original = live['retirement']

    # --body materialises the letter to the same create-only slot --letter
    # places into, so both paths share one placement and one set of guarantees.
    body_tmp = None
    if getattr(args, "body", None) and not args.letter:
        body_tmp = root / "agents" / args.agent / "transfers" / f".{gen}.body.tmp"
        body_tmp.parent.mkdir(parents=True, exist_ok=True)
        body_tmp.write_text(args.body, encoding="utf-8")
        args.letter = str(body_tmp)

    letter_ref = None
    if args.letter:
        src = Path(args.letter)
        if not src.is_file():
            raise SystemExit(f"letter not found: {src}")
        # An empty source is a bad source, and it must be refused BEFORE the
        # placement: the destination slot is create-only because a letter
        # cannot be reconstructed, so placing a truncated letter permanently
        # consumes the irreplaceable slot — the exact harm refusal exists for
        # (A152 review pass 1, F1; sanctioned by AC2's "bad letter source").
        if not src.read_text(encoding="utf-8", errors="replace").strip():
            raise SystemExit(
                f"letter source is empty: {src}. Nothing was placed — an empty "
                f"letter would permanently consume the create-only slot at "
                f"transfers/{gen}.md. Write the real letter and re-run.")
        dest = root / "agents" / args.agent / "transfers" / f"{gen}.md"
        dest.parent.mkdir(parents=True, exist_ok=True)

        # AC4 (b1e78abb, v1.92): a letter already authored IN PLACE at its
        # own create-only destination is not a collision to refuse — it is
        # the retirement's actual letter, and refusing it is the defect
        # A154, A155 and T49 each hand-worked around. The occupied
        # destination is accepted ONLY when it IS this source: identity by
        # samefile() (the ordinary in-place case — one file, one inode) or
        # by equal content (a defensive fallback if inode identity doesn't
        # hold for some reason but the bytes are the same letter). A
        # DIFFERENT source against an occupied destination still refuses
        # unconditionally — this is idempotent-accept, never overwrite; the
        # create-only guarantee (a letter can never be reconstructed) is
        # untouched.
        if dest.exists():
            same = False
            try:
                same = os.path.samefile(src, dest)
            except OSError:
                same = False
            if not same:
                same = (
                    dest.read_text(encoding="utf-8", errors="replace")
                    == src.read_text(encoding="utf-8", errors="replace")
                )
            if not same:
                raise SystemExit(
                    f"{dest} already exists and was not replaced. "
                    f"{gen}'s letter is already written; nothing was changed."
                )
            # Identity confirmed: dest already correctly holds this letter.
            # Nothing to write — writing identical bytes over an existing
            # create-only file would be a no-op at best and a needless
            # mtime/inode churn at worst.
        else:
            tmp = dest.with_suffix(".md.tmp")
            tmp.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
            try:
                # link() fails if the name is taken. Reason 1: a letter is
                # never overwritten, because it cannot be reconstructed.
                # rename() would silently replace it.
                os.link(tmp, dest)
            except FileExistsError:
                # A concurrent writer placed dest between our check above
                # and this call — same refusal, not a crash. Idempotent-
                # accept is handled by the branch above; a fresh race here
                # is exactly the collision that guard exists to catch.
                tmp.unlink(missing_ok=True)
                raise SystemExit(
                    f"{dest} already exists and was not replaced. "
                    f"{gen}'s letter is already written; nothing was changed."
                )
            finally:
                tmp.unlink(missing_ok=True)
        letter_ref = str(dest.relative_to(root))

    if body_tmp is not None:
        body_tmp.unlink(missing_ok=True)

    # Resolved BEFORE the row is written, because AC9's decision (does a
    # successor own the entry?) determines whether the status note goes to the
    # entry or onto the row — and a row already on disk cannot be amended.
    # Found by AC2: the fallback was computed after append() and never landed.
    entry = resolve_entry(root, args.agent)
    entry_gen = None
    entry_readable = False
    if entry:
        try:
            match = re.search(r'^generation:\s*[\"\']?([A-Za-z]+[0-9]+)', entry.read_text(), re.M)
            entry_readable = True
        except OSError:
            # An entry that cannot be read never stops the close (AC6 of f015aaec5748); its
            # status-note reconciler reports it unknown instead (f0154b0493ed AC10).
            match = None
        entry_gen = match.group(1) if match else None
    # An entry that READS and names no generation ('' or no line) is not this close's: the
    # spec's home for a note is this generation's entry, else the lineage row (sa.skeptic 290
    # finding 11; writing it there left the entry pending a decision nobody could make).
    entry_is_ours = entry_readable and entry_gen == gen

    # THE CLOSE JOURNAL (f0154b0493ed). Read before anything is written; its intent line is
    # appended immediately before the lineage row, as local preparation like the letter.
    journal = close_effects.Journal(root, args.agent, gen, append).load()
    gestures, refused_gestures = _gestures(args)
    untracked = ""
    if journal.status == "unreadable":
        # WHO DECIDES AND WHAT STAYS UNTOUCHED, never a bare error (A209, evt 2167). The lineage
        # clause is what is true: a retry does not touch the row; a fresh close still writes it,
        # because the close always lands.
        untracked = (f"the close journal {journal.rel} is unreadable ({journal.error}); a person must "
                     f"repair it. Nothing was performed: the entry, the memo log, the Captain's Log, the "
                     f"receipts table, the crew brief and the event streams were not touched; "
                     + ("the lineage row was not touched" if original else
                        "the lineage row is written, because the close always lands")
                     + "; --accept and --redo are refused while it is unreadable")

    # DECIDED before the append, WRITTEN after it. The decision is a pure read
    # of the entry's own `generation:` — no outward call — and it has to happen
    # first because AC9 determines whether the note goes to the entry or onto
    # the row, and a row already on disk cannot be amended. The WRITE waits,
    # because nothing outward may run before the line lands.
    note_goes_on_row = bool(getattr(args, "status_note", None)) and (entry is None or (entry_readable and not entry_is_ours))

    record = original or {"t": "retired", "gen": gen, "at": now()}
    if not original:
        if note_goes_on_row:
            # The note must land somewhere it will be read. The lineage row is
            # the one surface always present and always this generation's own.
            record["status_note"] = args.status_note
        if letter_ref:
            record['letter'] = letter_ref
        if args.note:
            record['note'] = args.note
        # Q3, AC3 — THE MOST IMPORTANT OF THE FOUR RULINGS. An omitted flag is
        # recorded, never silently dropped. Without this we ship a tool that
        # converts a RECORDED skip into a SILENT one, building the defect
        # family this spec exists to close inside the tool meant to close it.
        # The playbook's own sentence, inherited as a requirement: "if you skip
        # one under time pressure, the close still lands and the gap is
        # recorded honestly, not hidden."
        debt = {}
        for flag, value in (("status-note", getattr(args, "status_note", None)),
                            ("memo", getattr(args, "memo", None)),
                            ("log", getattr(args, "log", None))):
            if not value:
                debt[flag] = "omitted"
        # NOTE THE DELTA, deliberately: Q3's prose also wanted the open-thread
        # COUNT on the row. It cannot be, without running the drain before the
        # append and breaking this file's invariant. The count is reported
        # loudly in the steps instead, and the tension is written up for the
        # locker rather than resolved by quietly weakening a tested guard.
        if debt:
            record["close_debt"] = debt
        # Operational evidence only: never prevent the authoritative close.
        try:
            from lib.orient_boot_current import capture_retirement_baseline
            record['boot_baseline'] = (capture_retirement_baseline(root, args.agent, gen, letter_ref)
                if letter_ref else {'status': 'unavailable', 'reason': 'real retirement letter unavailable'})
        except Exception as error:
            record['boot_baseline'] = {'status': 'unavailable', 'reason': str(error)}
        # The scratch places this agent holds at retire (f0158eb7bc6f; Argus A196, event
        # 1512). Pure file reads only (lib/scratch_places.py, which the t46 guard also
        # reads), so nothing outward runs before the append. Places, not state: the
        # receipt names tropo-scratch.py for clean, on-origin and size. Operational
        # evidence only: any failure, a full disk included, is recorded and the close lands.
        try:
            from lib.scratch_places import capture_receipt
            record['scratch_receipt'] = capture_receipt(root, args.agent, gen, at=record['at'])
        except Exception as error:
            record['scratch_receipt'] = {'status': 'unavailable', 'reason': str(error)}
        # The intent, then the row. A journal that cannot be written NEVER stops the close:
        # the row lands, and every content effect is then reported unknown and none is
        # performed, because none could be tracked (f0154b0493ed, review 283 F3).
        if not untracked and not journal.write_intent(f"agents/{args.agent}/lineage.jsonl"):
            untracked = (f"the close journal {journal.rel} could not be written "
                         f"({journal.write_error}): the close landed, every effect is unknown and "
                         f"none was performed")
        close_effects.fault("after-intent")
        append(path, record)
    elif letter_ref and not original.get('letter'):
        practice = root / 'agents' / args.agent / 'transfers' / (gen + '.practice.jsonl')
        if not any(r.get('letter') == letter_ref for r in read_lines(practice)):
            append(practice, dict(t='letter_recovered', gen=gen, at=now(), letter=letter_ref,
                                  retired_at=original['at']))
    if not original:
        # Directly after the row (nothing runs in between on a fresh close); placed here so
        # the append stays textually followed by `elif letter_ref`, the needle
        # test_generation_targeted_lifecycle's crash mutants anchor on.
        close_effects.fault("after-lineage-append")
    agent = args.agent
    lineage_rel = f"agents/{agent}/lineage.jsonl"
    entry_rel = str(entry.relative_to(root)) if entry else None
    # LEGACY, defined (f0154b0493ed): a retired row exists and no journal of this change
    # does. The intent line is what only this change writes, so a journal without one
    # (closes made before it, and closes whose intent could not be written) takes the
    # conservative legacy reconcilers, which say unknown when in doubt.
    legacy = bool(original) and not journal.has_intent()
    run = close_effects.CloseRun(root, agent, gen, journal, legacy=legacy, untracked=untracked,
                                 gestures=gestures,
                                 by=getattr(args, "by", None) or os.environ.get("USER") or "unknown")
    performed = {}   # effect -> the writer's own step report, when a writer ran

    def via(step_name, writer):
        """Adapt a writer's step report to the journal's (ok, paths, detail)."""
        def perform():
            step = writer()
            performed[step_name] = step
            ok = step["status"] not in ("failed", "unavailable", "absent", "no-section",
                                        "successor-owns-entry")
            first = step["detail"].split(" — ")[0].strip() if ok and step["detail"] else ""
            where = first.split() if first and not first.startswith(("no ", "entry ")) else []
            if step["status"] == "already-written":
                # Found there, nothing written: never reported as performed (sa.skeptic 290, 6).
                return None, where, f"{step['detail']} already exists and is create-only: it is never rewritten"
            return ok, where, f"{step['status']} {step['detail']}".strip()
        return perform

    # The entry's lifecycle fields. Idempotent, recorded only when it changed bytes,
    # and only while the entry's generation is this close's.
    projection = 'drift: entry missing, malformed or does not represent latest lineage; preserved'
    if live['latest_generation'] != gen and entry_gen == live['latest_generation']:
        projection = 'successor-preserved'
    if live['latest_generation'] == gen and entry_gen == gen:
        def do_sync():
            before = _file_bytes(entry)
            synced = sync_entry(root, agent,
                       {"status": "retired", "last_session": f"'{record['at'][:10]}'",
                        "last_updated": f"'{record['at'][:10]}'", "retired_at": f"'{record['at']}'"})
            if not synced:
                return "failed", [entry_rel], "lifecycle projection failed"
            return ("changed" if _file_bytes(entry) != before else "unchanged"), [entry_rel], \
                "lifecycle fields synced"
        synced = run.run_idempotent("entry_sync", do_sync)["outcome"]
        projection = ("synced" if synced in ("performed", "unchanged", "already confirmed", "accepted",
                                             "redone")
                      else "unknown: " + run.effects["entry_sync"]["detail"] if synced == "unknown"
                      else "drift: lifecycle projection failed; retry this target")

    steps = []
    # Step 5 runs HERE, after the append (talos-t46's guard), and it only COUNTS.
    preflight, open_threads = drain_preflight(root, agent)
    steps.append(preflight)

    # The status note's home: this generation's entry with a §Status-Notes section; on the
    # run that writes the row, the row itself; otherwise none, and the note is refused
    # with reason no-home and its text kept in the journal line.
    status_note = getattr(args, "status_note", None)
    if status_note is not None or "status_note" in gestures:
        if not original and note_goes_on_row:
            why = ("no unified entry" if entry is None else
                   f"the entry belongs to {entry_gen}" if entry_gen else "the entry names no generation")
            run.record_done("status_note", status_note, [lineage_rel], "carried on the lineage row: " + why)
            performed["status_note"] = _report(
                "status-note", "successor-owns-entry" if entry_gen else "absent",
                f"{why}; left byte-identical, note carried on the lineage row instead" if entry is not None
                else "no unified entry; note carried on the lineage row")
        else:
            body = _file_bytes(entry) if entry is not None else None
            no_home = None
            if entry is None:
                no_home = "no unified entry, and the lineage row is already written"
            elif entry_readable and not entry_is_ours:
                no_home = (f"the entry belongs to {entry_gen}" if entry_gen else
                           "the entry names no generation, so it is not this close's to write") + \
                    " and the lineage row is already written"
            elif body is not None and b"## \xc2\xa7Status-Notes" not in body:
                no_home = "the entry has no §Status-Notes section"
            if status_note is None and gestures.get("status_note", ("",))[0] == "redo":
                no_home = "--redo status_note needs --status-note <text>"
            run.run("status_note", text=status_note, has_payload=status_note is not None,
                    reconcile=lambda: close_effects.reconcile_status_note(
                        root, agent, gen, entry=entry, row=record, text=status_note, journal=journal,
                        lineage_rel=lineage_rel),
                    legacy_reconcile=lambda: close_effects.legacy_status_note(
                        root, agent, gen, entry=entry, row=record, lineage_rel=lineage_rel),
                    perform=via("status_note", lambda: append_status_note(
                        root, agent, status_note, gen, entry_gen, live['latest_generation'])),
                    no_home=no_home)

    for effect, text, writer, reconcile, legacy_reconcile in (
            ("memo", getattr(args, "memo", None),
             lambda text: append_memo(root, agent, gen, text),
             close_effects.reconcile_memo, close_effects.legacy_memo),
            ("log", getattr(args, "log", None),
             lambda text: append_captains_log(root, text, agent, gen),
             close_effects.reconcile_log, close_effects.legacy_log)):
        if text is None and effect not in gestures:
            continue
        run.run(effect, text=text, has_payload=text is not None,
                reconcile=lambda r=reconcile: r(root, agent, gen),
                legacy_reconcile=lambda r=legacy_reconcile: r(root, agent, gen),
                perform=via(effect, lambda w=writer, t=text: w(t)),
                no_home=(f"--redo {effect} needs --{effect} <text>"
                         if text is None and gestures[effect][0] == "redo" else None))

    def write_receipts():
        step, _dest = receipts_at_close(root, agent, gen)
        return step
    run.run("receipts", reconcile=lambda: close_effects.reconcile_receipts(root, agent, gen),
            perform=via("receipts", write_receipts))

    def render_brief():
        step = rerender_crew_brief(root)
        performed["crew_brief"] = step
        return ({"rendered": "changed", "absent": "absent"}.get(step["status"], "failed"),
                ["00-crew-brief.md"] if step["status"] == "rendered" else [],
                f"{step['status']} {step['detail']}".strip())
    run.run_idempotent("crew_brief", render_brief)

    notes = []
    if projection.startswith("drift:"):
        notes.append(projection)

    # The broadcast: sent once. Reconciled against the stream union before it is sent,
    # and again before attempt 2 or 3 inside announce().
    def broadcast_seen():
        hits = close_effects.find_broadcast(root, agent, gen)
        if isinstance(hits, close_effects.Evidence):
            return None
        return sorted({stream for stream, _line, _event in hits})

    def send_broadcast():
        if not (root / "vault" / "tools" / "tropo-emit-event.py").is_file():
            # THREE STATES, NOT TWO: announce() returns None both when it emitted AND when
            # the emitter file is absent, so silence is never evidence of an event.
            return _report("broadcast", "absent", "no tropo-emit-event.py in this Studio — NO EVENT "
                                                  "WAS SENT; the close is complete and the crew was not told")
        wrote = []
        told = announce(root, agent, record, wrote, close=close_effects.close_id(agent, gen),
                        reconcile=broadcast_seen)
        if told:
            # AC4's second half (f015aaec5748): the swallow stays, and it is LOUD.
            notes.append(told)
            return _report("broadcast", "failed", str(told)[:200])
        return _report("broadcast", "emitted", " ".join(sorted(set(wrote))) + " — one tropo.broadcast.crew, "
                                               "category retirement, data.close " + close_effects.close_id(agent, gen))
    run.run("broadcast", reconcile=lambda: close_effects.reconcile_broadcast(root, agent, gen),
            legacy_reconcile=lambda: close_effects.legacy_broadcast(root, agent, gen),
            perform=via("broadcast", send_broadcast))

    stranded = unmerged_note(root)
    if stranded:
        notes.append(stranded)

    # A gesture this run never read is refused by name, never listed as applied (sa.skeptic
    # 290 finding 6): an effect that does not run in this close cannot take a person's word.
    not_run = {"entry_sync": "the entry is not this generation's, so this close does not sync it",
               "status_note": "this run carries the note on the lineage row with the close itself, "
                              "or no --status-note text was given"}
    for effect in [e for e in gestures if e not in run.consulted]:
        kind = gestures.pop(effect)[0]
        if journal.status == "unreadable":
            why = (f"the close journal {journal.rel} cannot be read ({journal.error}), so a person's "
                   f"--{kind} cannot be tracked and a repeated --redo would replay it; a person must repair "
                   f"the journal first")
        else:
            why = run.effects.get(effect, {}).get("detail") if untracked else \
                not_run.get(effect, f"{effect} did not run in this close")
        refused_gestures.append(f"--{kind} {effect}: not applied: {why}")

    # The step list the close has always printed, now read from the journal's outcomes.
    names = {"status_note": "status-note", "memo": "memo", "log": "captains-log", "receipts": "receipts",
             "crew_brief": "crew-brief", "broadcast": "broadcast", "entry_sync": "entry-sync"}
    for effect in close_effects.EFFECTS:
        if effect not in run.effects or effect == "entry_sync":
            continue
        outcome = run.effects[effect]
        if effect in performed and outcome["outcome"] in ("performed", "redone", "failed", "absent"):
            steps.append(performed[effect])
        elif effect == "receipts" and outcome["outcome"] in ("already confirmed", "reconciled"):
            # The receipts step's own word for "the table is there" (f015671d8547's readers).
            steps.append(_report("receipts", "already-written", outcome["detail"]))
        else:
            steps.append(_report(names[effect], outcome["outcome"].replace(" ", "-").replace(":", ""),
                                 outcome["detail"]))

    # Step 8, last: this close's own content, through a private index; delivered is read
    # from origin. After every write, so the close is one commit and not several.
    def owned_at(head):
        owned = {}
        # The lineage file is shared across generations: HEAD's blob plus this close's own row.
        owned[lineage_rel] = close_effects.own_append(root, lineage_rel, head, close_effects.lineage_units(gen), require=True)  # noqa: E501
        transfers = f"agents/{agent}/transfers/{gen}"
        whole = [f"{transfers}.md", f"{transfers}.practice.jsonl", f"{transfers}.receipts.md",
                 *cited_evidence_paths(record)]
        if (root / journal.rel).is_file() and (root / journal.rel).stat().st_size:
            whole.append(journal.rel)
        if entry is not None and entry_gen == gen:
            whole.append(entry_rel)
        for rel in whole:
            if (root / rel).is_file() and rel not in owned:
                owned[rel] = close_effects.own_whole(root, rel, head)
        decided = {e: journal.decision(e) or {} for e in close_effects.EFFECTS}
        # f015357f9b6c (R2, A218 evt 3496): the brief this close rendered rides in the close's one commit, whole, as the
        # transfer files do. The journal's record is the evidence, not this run's memory, so a close finished in two
        # runs and a `--redo crew_brief` deliver it too; an absent renderer or a failed render recorded nothing.
        brief_rel = "00-crew-brief.md"
        if (decided["crew_brief"].get("state") == "confirmed" and brief_rel in (decided["crew_brief"].get("paths") or ())
                and (root / brief_rel).is_file() and brief_rel not in owned):
            owned[brief_rel] = close_effects.own_whole(root, brief_rel, head)

        def required(effect):
            row = decided[effect]
            return row.get("state") == "confirmed" and not row.get("accepted")
        if entry is not None and entry_gen != gen:
            mark = close_effects.marker(agent, gen).encode("utf-8")
            work, base = _file_bytes(entry), close_effects.blob_at(root, head, entry_rel)
            if work is not None and mark in work and not (base and mark in base):
                owned[entry_rel] = close_effects.Owned(
                    entry_rel, "append", head=base,
                    pending="this close's status note sits in an entry another generation now owns; "
                            "a person decides how it is committed")
        memo_rel = close_effects.memo_path(root, agent).relative_to(root).as_posix()
        for effect, rel, units, header in (
                ("memo", memo_rel, close_effects.memo_units(agent, gen, decided["memo"].get("legacy")), b""),
                ("log", str(CAPTAINS_LOG_REL),
                 close_effects.log_units(agent, gen, decided["log"].get("legacy")), b"# Captain's Log\n")):
            own = close_effects.own_append(root, rel, head, units, require=required(effect), header=header)
            if own.pending or own.units:
                owned[rel] = own
        hits = close_effects.find_broadcast(root, agent, gen, legacy=bool(decided["broadcast"].get("legacy")))
        if isinstance(hits, close_effects.Evidence):
            notes.append(f"delivery: the event streams could not be read ({hits.detail}); this close's "
                         f"event line was not delivered")
        elif hits:
            stream, _line, event = hits[0]
            owned[stream] = close_effects.own_append(root, stream, head,
                                                     close_effects.event_units(event.get("id")), require=True)
        return owned

    delivery = {"status": "not-committed", "detail": "--no-commit: nothing was committed or pushed",
                "pending": [], "committed": ""}
    if not getattr(args, "no_commit", False):
        delivery = close_commit_and_push(
            root, agent, gen, owned_at,
            f"{agent} {gen} retired {record['at']} — one-call close"
            + (f": {args.note}" if args.note else "")
            + f"\n\n{close_effects.CLOSE_TRAILER}: {close_effects.close_id(agent, gen)}\n")
    commit_status = {"delivered": "pushed" if delivery.get("committed") or "pushed" in delivery["detail"]
                     else "delivered"}.get(delivery["status"], delivery["status"])
    steps.append(_report("commit", commit_status, delivery["detail"]))

    if untracked:
        print(f"WARN journal: {untracked}", file=sys.stderr)
    if journal.torn_tail:
        print(f"WARN journal: {journal.rel}: {journal.torn_tail}, a torn write: read past it; the next "
              f"append terminates it and records an acknowledgement (line, bytes, sha256); it is never "
              f"edited or deleted", file=sys.stderr)
    if (performed.get("memo") or {}).get("torn"):
        print(f"WARN memo: {performed['memo']['torn']}", file=sys.stderr)
    for gesture in refused_gestures:
        print(f"WARN gesture: {gesture}", file=sys.stderr)
    for path in delivery.get("kept") or []:
        # sa.skeptic 290 finding 3, run first-hand: the close never changes another agent's
        # staged entry, so the staged blob lacks this close's content, and a plain `git commit`
        # of it removes that content from HEAD (a retry of this close commits it back).
        print(f"WARN commit: kept staged {path}: someone staged a version of it that lacks this "
              f"close's content; this close committed its own content and left their staged entry "
              f"as it was, so a plain `git commit` of that staged entry would remove this close's "
              f"content from HEAD. Cure, for whoever staged it: re-stage from the working file "
              f"(`git add {path}`), which holds both.", file=sys.stderr)
    for n in notes:
        print(f"note: {n}", file=sys.stderr)
    # Every step says what it did, on stderr, so a close is readable without
    # parsing JSON. A step that degraded says so rather than staying quiet.
    loud = ("failed", "warn", "committed-not-pushed", "not-committed", "successor-owns-entry",
            "refused", "refused-no-home", "unknown", "pending-decision", "unavailable")
    for s in steps:
        if s["status"] in loud:
            print(f"WARN {s['step']}: {s['status']} — {s['detail']}", file=sys.stderr)
        else:
            print(f"  {s['step']}: {s['status']} {s['detail']}".rstrip(), file=sys.stderr)

    print(json.dumps({"generation": gen, "agent": agent,
                      "letter": letter_ref or record.get("letter"), "notes": notes,
                      "retired_at": record["at"], "already_retired": bool(original), "projection": projection,
                      "identity_basis": live["identity_basis"], "latest_generation": live["latest_generation"],
                      "steps": steps, "close_debt": record.get("close_debt") or {},
                      # The spec's Output fields (f0154b0493ed): effects, delivery with the pending
                      # paths named, journal. The delivery's sentence is the `commit` step's detail
                      # above, and refused gestures are the `WARN gesture:` lines: not repeated here.
                      "effects": run.effects,
                      "delivery": delivery["status"],
                      "pending_paths": delivery["pending"],
                      "journal": {"path": journal.rel, "status": "untracked" if untracked else journal.status,
                                  "appended": journal.appended, "legacy": legacy,
                                  "detail": untracked or journal.write_error or journal.torn_tail}}))
    return 0


def cmd_who(args):
    lines = read_lines(lineage_path(Path(args.root).resolve(), args.agent))
    live = current(lines)
    print(json.dumps(live or {}, sort_keys=True))
    return 0


def cmd_log(args):
    root = Path(args.root).resolve()
    for l in read_lines(lineage_path(root, args.agent)):
        mark = "born   " if l.get("t") == "born" else "retired"
        extra = l.get("letter") or l.get("note") or ""
        print(f"{l.get('at','?')}  {mark}  {l.get('gen','?'):<6} {extra}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="tropo-lineage.py",
        description="An agent's lifecycle: append a line to be born, append a line to retire.",
    )
    p.add_argument("--root", default=str(ROOT), help="studio root")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("born", help="issue the next generation and record it")
    b.add_argument("--agent", required=True)
    b.add_argument("--by", required=True, help="who authorised this")
    b.add_argument("--model", default=None)
    b.add_argument("--prefix", default="G", help="generation prefix for a first birth")
    b.add_argument("--no-commit", action="store_true",
                   help="on main a birth commits its own files and pushes (fast-forward only); "
                        "this leaves them uncommitted, as before")
    b.set_defaults(fn=cmd_born)

    s = sub.add_parser("send-birth", help="send one written birth broadcast that did not leave (shared event log)")
    s.add_argument("--agent", required=True)
    s.add_argument("--id", required=True, help="the event id the birth named")
    s.set_defaults(fn=cmd_send_birth)

    r = sub.add_parser("retire", help="place the letter and close the generation")
    r.add_argument("--agent", required=True)
    r.add_argument("--generation", default=None)
    r.add_argument("--letter", default=None, help="path to the letter for the successor")
    r.add_argument("--note", default=None,
                   help="one-line summary for the lineage row and the broadcast")
    # f015aaec5748 — the close, absorbed. Every one of these takes the agent's
    # OWN words and writes them verbatim; the tool never composes any of them.
    # `--status-note`, not `--notes`: `--note` above already exists and lands
    # somewhere else entirely. One letter apart, two destinations — T80's close
    # died on shell quoting and metis-g137 caught that the next one would die
    # on this.
    r.add_argument("--body", default=None,
                   help="the letter's text INLINE (alternative to --letter; kills the "
                        "staged-source duplicate a real close wrote twice)")
    r.add_argument("--status-note", default=None,
                   help="1-2 sentences appended VERBATIM to the unified entry's "
                        "§Status-Notes. Append-only: nothing existing is ever removed")
    r.add_argument("--memo", default=None,
                   help="one raw memory line, appended with a tool-stamped envelope. "
                        "No curation, ever")
    r.add_argument("--log", default=None,
                   help="2-3 lines appended verbatim to the Captain's Log")
    r.add_argument("--no-commit", action="store_true",
                   help="do everything except the git commit and push (for a shared "
                        "tree where the agent wants to stage the close itself)")
    # f0154b0493ed: a person closes a stuck effect, explicitly and on the record.
    r.add_argument("--accept", action="append", default=[], metavar="EFFECT",
                   help="record EFFECT as confirmed by a person (accepted: true, by); needs --reason. "
                        "Effects: " + ", ".join(close_effects.EFFECTS))
    r.add_argument("--redo", action="append", default=[], metavar="EFFECT",
                   help="perform EFFECT once more, on a person's word, recorded; needs --reason")
    r.add_argument("--reason", default=None, help="why, for --accept or --redo (required by both)")
    r.add_argument("--by", default=None, help="who decides --accept/--redo (default: $USER)")
    r.set_defaults(fn=cmd_retire)

    w = sub.add_parser("who", help="the live generation")
    w.add_argument("--agent", required=True)
    w.set_defaults(fn=cmd_who)

    g = sub.add_parser("log", help="the whole lineage")
    g.add_argument("--agent", required=True)
    g.set_defaults(fn=cmd_log)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
