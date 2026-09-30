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
from lib.governed_path import UID_HEX_PATTERN, is_governed_uid_shape  # noqa: E402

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
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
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


def announce(root, agent, record):
    """Tell the crew. AFTER the line is on disk, and it can never affect the birth.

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
    # A11 (00d776ae W1): birth/retirement broadcasts rendered as BLANK rows in
    # every drain — the emit carried no --subject, so the crew's list surfaces
    # showed `subj=` with nothing anchoring the row. The subject is the
    # announcing agent's OWN party UID (the retire-tool's own broadcast already
    # carries it; announce() is the straggler). Unresolvable party → emit as
    # before (subject-less): the broadcast itself must never fail on this.
    subject_args = []
    entry = resolve_entry(root, agent)
    if entry:
        pm = re.search(r"^party_uid:\s*(%s)\s*$" % UID_HEX_PATTERN,
                       entry.read_text(encoding="utf-8"), re.MULTILINE)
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
        try:
            r = subprocess.run(
                [sys.executable, str(tool), "--type", "tropo.broadcast.crew",
                 "--source", f"/agents/{agent}", "--as", agent,
                 "--lifecycle", "evergreen"] + subject_args +
                ["--data", json.dumps(payload)],
                capture_output=True, text=True, timeout=30, cwd=str(root))
            if r.returncode == 0:
                return None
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
    """The unified entry at vault/agents/<uid>.md, via the activation pointer's
    agent_uid:. None when the pointer or the entry is absent — an agent without
    a card still has a complete lifecycle in the lineage file."""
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
    told = announce(root, args.agent, record)
    if told:
        notes.append(told)
    stranded = unmerged_note(root)
    if stranded:
        notes.append(stranded)

    print(json.dumps({"generation": gen, "agent": args.agent, "notes": notes}))
    for n in notes:
        print(f"note: {n}", file=sys.stderr)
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


def drain_preflight(root, agent):
    """Step 5. WARN, never refuse — and the count becomes debt on the row.

    Mike's rule (f015cb737702): a machine refuses only the structurally
    impossible. An open thread at retirement is a thing to say loudly, not a
    reason to trap an agent mid-close.
    """
    import subprocess  # deliberately local: unreachable until after the append
    tool = root / "vault" / "tools" / "tropo-check-events.py"
    if not tool.is_file():
        return _report("preflight", "absent", "tropo-check-events.py not found"), 0
    try:
        done = subprocess.run([sys.executable, str(tool), "--as", agent, "--json"],
                              cwd=str(root), capture_output=True, text=True, timeout=180)
        raw = json.loads(done.stdout or "{}")
    except Exception as error:  # noqa: BLE001 — never block a close
        return _report("preflight", "unavailable", str(error)[:200]), 0
    open_threads = raw.get("unanswered_reply_required") or []
    if not open_threads:
        return _report("preflight", "clear", "no unanswered reply_required"), 0
    listed = "; ".join(
        f"{e.get('id','')} {str((e.get('data') or {}).get('headline') or '')[:60]}"
        for e in open_threads[:5])
    return _report("preflight", "warn",
                   f"{len(open_threads)} unanswered reply_required: {listed}"), len(open_threads)


def append_memo(root, agent, gen, text):
    """Step 1. A raw append. No curation, ever — not a dispatch, not a score."""
    path = root / "agents" / agent / ".tropo-capsule" / "memory" / "agent-memories.jsonl"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(
                {"ts": now(), "generation": gen, "kind": MEMO_KIND, "note": text},
                ensure_ascii=False) + "\n")
        return _report("memo", "appended", str(path.relative_to(root)))
    except OSError as error:
        return _report("memo", "failed", str(error)[:200])


def append_captains_log(root, text, agent, gen):
    """Step 4. Verbatim append; creates the file's first line if absent."""
    path = root / CAPTAINS_LOG_REL
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with path.open("a", encoding="utf-8") as handle:
            if new:
                handle.write("# Captain's Log\n")
            handle.write(f"\n## {agent} {gen} — {now()[:10]}\n\n{text}\n")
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
    if entry_gen and entry_gen != gen:
        return _report("status-note", "successor-owns-entry",
                       f"entry belongs to {entry_gen}; left byte-identical, "
                       f"note carried on the lineage row instead")
    entry = resolve_entry(root, agent)
    if entry is None:
        return _report("status-note", "absent",
                       "no unified entry; note carried on the lineage row instead")
    try:
        body = entry.read_text(encoding="utf-8")
        marker = "## §Status-Notes"
        if marker not in body:
            return _report("status-note", "no-section",
                           "entry has no §Status-Notes; note carried on the lineage row")
        head, _, tail = body.partition(marker)
        # Newest first, immediately under the heading; nothing below is touched.
        entry.write_text(f"{head}{marker}\n\n{text}\n{tail}", encoding="utf-8")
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
        for line in text[3:text.find("\n---", 3)].splitlines():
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


def rerender_crew_brief(root):
    """Step 6b. ABSENT IS NOT A FAILURE — a shipped Studio carries no brief.

    AC7's whole reason: a required step that could not pass in the shipped
    product made every customer's first retirement read OPEN forever.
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
                              capture_output=True, text=True, timeout=120)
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


def commit_and_push(root, paths, message):
    """Step 8. Q1: PATHSPEC ONLY, never -a, never force, push only fast-forward.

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
                              text=True, timeout=120, **kw)
    try:
        if git("rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
            return _report("commit", "absent", "not a git work tree — a plain Studio is a real shape")
        # This machine's changed tool-call log files ride along, so a retiring
        # machine leaves nothing unsynced (f0159d2e3913). Outside-repo files are
        # skipped by carry_paths, never refused. Every skip is named on this step,
        # and a missing log module or a git that cannot answer never decides the
        # close (Argus A195's rulings, evt 1413).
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
        done = scoped_commit.commit_paths(root, existing, message)
        if done.status == scoped_commit.NOTHING:
            return _report("commit", "nothing", "paths already committed" + noted)
        if done.status != scoped_commit.COMMITTED:
            return _report("commit", "failed", f"{done.status}: {done.detail}"[-200:] + noted)
        head = done.sha[:9]
        git("fetch", "origin", "--quiet")
        behind = git("rev-list", "--count", "HEAD..origin/main").stdout.strip()
        if behind and behind != "0":
            return _report("commit", "committed-not-pushed",
                           f"{head} committed; origin/main is {behind} ahead — NOT a fast-forward. "
                           f"Nothing rebased, merged or forced. Integrate and push by hand." + noted)
        pushed = git("push", "origin", "HEAD:main")
        if pushed.returncode != 0:
            return _report("commit", "committed-not-pushed",
                           f"{head} committed; push failed: {(pushed.stderr or '')[-140:].strip()}" + noted)
        return _report("commit", "pushed", f"{head} committed by pathspec and pushed" + noted)
    except Exception as error:  # noqa: BLE001 — a close is never blocked by git
        return _report("commit", "failed", str(error)[:200])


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
    if entry:
        match = re.search(r'^generation:\s*[\"\']?([A-Za-z]+[0-9]+)', entry.read_text(), re.M)
        entry_gen = match.group(1) if match else None

    # DECIDED before the append, WRITTEN after it. The decision is a pure read
    # of the entry's own `generation:` — no outward call — and it has to happen
    # first because AC9 determines whether the note goes to the entry or onto
    # the row, and a row already on disk cannot be amended. The WRITE waits,
    # because nothing outward may run before the line lands.
    note_goes_on_row = bool(getattr(args, "status_note", None)) and (
        entry is None or (entry_gen and entry_gen != gen))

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
        append(path, record)
    elif letter_ref and not original.get('letter'):
        practice = root / 'agents' / args.agent / 'transfers' / (gen + '.practice.jsonl')
        if not any(r.get('letter') == letter_ref for r in read_lines(practice)):
            append(practice, dict(t='letter_recovered', gen=gen, at=now(), letter=letter_ref,
                                  retired_at=original['at']))
    projection = 'drift: entry missing, malformed or does not represent latest lineage; preserved'
    if live['latest_generation'] != gen and entry_gen == live['latest_generation']:
        projection = 'successor-preserved'
    if live['latest_generation'] == gen and entry_gen == gen:
        synced = sync_entry(root, args.agent,
                   {"status": "retired", "last_session": f"'{record['at'][:10]}'",
                    "last_updated": f"'{record['at'][:10]}'", "retired_at": f"'{record['at']}'"})
        projection = "synced" if synced else "drift: lifecycle projection failed; retry this target"
    # The absorbed close. Order follows the playbook; every step reports and
    # none of them can refuse. The status note runs after entry_gen is known,
    # because AC9 turns on exactly that comparison.
    steps = []
    # Step 5 runs HERE, not first, and the spec's shape table says "first".
    # THE TOOL'S INVARIANT WINS AND THE DELTA IS ON THE RECORD: this file is
    # tested to reach nothing outward before the lineage line is on disk, so a
    # close can never be lost to an external hang (talos-t46's guard). A drain
    # that preceded the append would put a 180-second subprocess in front of
    # the one write that actually matters. It still warns, still lists the
    # threads, and still cannot refuse; only its position moved.
    preflight, open_threads = drain_preflight(root, args.agent)
    steps.append(preflight)
    if getattr(args, "status_note", None):
        steps.append(append_status_note(root, args.agent, args.status_note, gen,
                                        entry_gen, live['latest_generation']))
    if getattr(args, "memo", None):
        steps.append(append_memo(root, args.agent, gen, args.memo))
    if getattr(args, "log", None):
        steps.append(append_captains_log(root, args.log, args.agent, gen))
    receipts_step, receipts_path = receipts_at_close(root, args.agent, gen)
    steps.append(receipts_step)
    steps.append(rerender_crew_brief(root))

    notes = []
    if projection.startswith("drift:"):
        notes.append(projection)
    told = None if original else announce(root, args.agent, record)
    if told:
        notes.append(told)
        # AC4's second half: the swallow stays, and it is LOUD. tropo-archive
        # passed the first half and failed this one for 2,233 archives, landing
        # zero events while printing [DONE] every time.
        steps.append(_report("broadcast", "failed", str(told)[:200]))
    elif not original:
        # THREE STATES, NOT TWO, and this cost me a false report before I read
        # my own output: announce() returns None both when it emitted AND when
        # the emitter FILE IS ABSENT (`if not tool.is_file(): return None`). So
        # "no note" is not evidence of an event. Reporting `emitted` off that
        # silence is exactly the archive defect this criterion exists to catch,
        # reproduced inside the build meant to close it. The presence of the
        # emitter is checked here rather than inferred.
        if (root / "vault" / "tools" / "tropo-emit-event.py").is_file():
            steps.append(_report("broadcast", "emitted",
                                 "one tropo.broadcast.crew, category retirement"))
        else:
            steps.append(_report("broadcast", "absent",
                                 "no tropo-emit-event.py in this Studio — NO EVENT WAS SENT; "
                                 "the close is complete and the crew was not told"))
    stranded = unmerged_note(root)
    if stranded:
        notes.append(stranded)
    # Step 8, last: one commit by pathspec, push only on fast-forward. After
    # every write, so the close is one commit and not three.
    if not getattr(args, "no_commit", False):
        steps.append(commit_and_push(
            root,
            [f"agents/{args.agent}/lineage.jsonl",
             f"agents/{args.agent}/transfers/{gen}.md",
             *([str(receipts_path.relative_to(root))] if receipts_path else []),
             f"agents/{args.agent}/.tropo-capsule/memory/agent-memories.jsonl",
             *cited_evidence_paths(record),
             str(CAPTAINS_LOG_REL), "00-crew-brief.md", "vault/events",
             str(resolve_entry(root, args.agent).relative_to(root))
             if resolve_entry(root, args.agent) else "vault/agents"],
            f"{args.agent} {gen} retired {record['at']} — one-call close"
            + (f": {args.note}" if args.note else "")))

    for n in notes:
        print(f"note: {n}", file=sys.stderr)
    # Every step says what it did, on stderr, so a close is readable without
    # parsing JSON. A step that degraded says so rather than staying quiet.
    for s in steps:
        if s["status"] in ("failed", "warn", "committed-not-pushed", "successor-owns-entry"):
            print(f"WARN {s['step']}: {s['status']} — {s['detail']}", file=sys.stderr)
        else:
            print(f"  {s['step']}: {s['status']} {s['detail']}".rstrip(), file=sys.stderr)

    print(json.dumps({"generation": gen, "agent": args.agent,
                      "letter": letter_ref or record.get("letter"), "notes": notes,
                      "retired_at": record["at"], "already_retired": bool(original), "projection": projection,
                      "identity_basis": live["identity_basis"], "latest_generation": live["latest_generation"],
                      "steps": steps, "close_debt": record.get("close_debt") or {}}))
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
    b.set_defaults(fn=cmd_born)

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
