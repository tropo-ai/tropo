"""Bring a person's files into a project (dev-spec f0153d07e8cd, v1.104).

Files the person NAMED move into the project's 01-inbox and are filed in the same call. Files an agent only INFERRED,
and every folder, are previewed: their exact paths, sizes and destinations, ending with a token. Nothing of theirs
moves until a confirmation reproduces that token. A source outside the Studio is declined before it is opened.

The order of a moving batch: preflight (no write lock) -> sync, in a shared checkout -> under the index write lock, a
journal line -> no-replace moves (link, then unlink) -> filing through the landed intake, keyed by project and limited
to the batch (`project_inbox.file_project(..., only=...)`) -> a done line once every file is filed. One refusal in a
batch refuses the whole batch before any write. A retry finishes only from its own open journal line, and `finish`
follows one table for every state a journaled file can be in (`TABLE`), on the first run and on every retry.

Repair round 3 (Argus's HOLD of 66765b8697, F1 to F8 and p13), as the milestone journal already does it:
- the journal RECORDS each step of each file as it completes (`linked`, `moved`, `filed`, `released`), and a file's row
  is read from its record first: a file recorded `moved` is never again reported as not moved, or not found;
- an open batch HOLDS its paths (`open_holds`, registered in lib/held_paths): no other step files or adopts them;
- an open batch is finished by a call naming any of its files, and finished whole;
- a mixed request's confirmation lists what the same request's named batch did (`earlier_in_request`).

`destination` is the one place the layout rule lives.
"""
from __future__ import annotations

import contextlib
from dataclasses import dataclass, replace
import errno
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shlex
import sqlite3
import stat
import subprocess
import sys
import unicodedata
import uuid

from lib import index_surfaces, pair_move, project_inbox
from lib.project_inbox import _tool
from lib.pruning_contract import parse_markdown_bytes

JOURNAL = Path(".tropo-studio") / "bring-journal.jsonl"
STRUCTURE = {"projects", "docs", "04-external-work", ".crew"}
NO_HARD_LINKS = {errno.ENOTSUP, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP), errno.ENOSYS, errno.EXDEV, errno.EMLINK}
CURE = "Run it from the project agent's session, whose ordinary sync confirms the checkout."
#: What "named" means, said wherever an agent chooses between --named and --inferred (AC13).
NAMED_MEANS = ("Named means only a file name or path the person literally gave, or a file they selected. A file you "
               "resolved from a description, one you found, and every folder is inferred: preview it with --inferred, "
               "show the person the paths, and move it only on their yes.")
#: Base sentences for simple verdicts. receipt_outcome owns state-specific text, relay and success status.
RELAY = {"moved": "Moved: {source} -> {destination}",
         "moved, not filed": "Moved but not yet filed: {source} -> {destination} ({reason})",
         "previewed": "Not moved, waiting for your yes: {source} -> {destination}",
         "left in place": "Left where it is: {source} ({reason})",
         "refused": "Not moved: {source} ({reason})"}


def relay(lines):
    """The receipt's lines as sentences for the person, one each, in the receipt's order (AC13). A line an earlier
    call of the same request settled says so (F8)."""
    return [receipt_outcome(line).relay for line in lines]


def destination(home, source, folder=None):
    """THE layout rule (Argus, 3 Dec 04:24Z), Studio-relative: a file read as loose lands at
    01-inbox/<file name>; a file of a previewed folder confirmed whole lands at 01-inbox/<folder name>/<its path
    inside that folder>. The preview shows this, the token binds it, the journal records it and the retry uses it."""
    source = PurePosixPath(source)
    if folder is None:
        return f"{home}/01-inbox/{source.name}"
    folder = PurePosixPath(folder)
    return f"{home}/01-inbox/{folder.name}/{source.relative_to(folder).as_posix()}"


def token_of(project, items):
    """The confirmation token: sha256 over the project uid and the sorted (source, size, sha256, destination) of every
    bringable file, shown as its first 16 hex characters. It proves the set, the bytes and the destinations; it does
    not prove who saw them."""
    body = json.dumps([project, sorted([item["source"], item["size"], item["sha256"], item["destination"]]
                                       for item in items)], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def fold(name):
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


class Interrupted(RuntimeError):
    """An injected interruption (`TROPO_BRING_FAULT`). It stands for the process dying there, so nothing catches it."""


def fault(point, done=set()):  # noqa: B006 - fires once per process
    if os.environ.get("TROPO_BRING_FAULT") == point and point not in done:
        done.add(point)
        raise Interrupted(f"injected bring interruption: {point}")


def digest(path):
    hashed = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            hashed.update(block)
    return hashed.hexdigest()


def plain(path):
    """A regular file, not a link."""
    return stat.S_ISREG(os.lstat(path).st_mode) if os.path.lexists(path) else False


def inode(path):
    found = os.lstat(path)
    return found.st_dev, found.st_ino


def tidy(folders):
    """Folders this run made for a move that did not happen, when they are still empty."""
    for folder in reversed(folders):
        with contextlib.suppress(OSError):
            folder.rmdir()


def link_reason(exc, target):
    """Why a no-replace link was not made, said as what is known (N3: EPERM is not only a filesystem without links)."""
    if isinstance(exc, FileExistsError):
        return f"the destination is occupied: {target} (it was taken after the check)"
    if exc.errno == errno.EPERM:
        return (f"the hard link bring moves by was not permitted here ({exc.strerror}): the filesystem may not support "
                "hard links, or its permissions refuse one; a file is never copied and removed instead")
    if exc.errno in NO_HARD_LINKS:
        return (f"this filesystem refuses the hard link bring moves by ({exc.strerror}); a file is never copied and "
                "removed instead")
    return f"the move failed ({exc.strerror or exc})"


def front(path):
    path = Path(path)
    return parse_markdown_bytes(path.read_bytes()).frontmatter if path.is_file() else {}


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args], env=env, capture_output=True,
                          text=True, timeout=30)


class Line(dict):
    """One receipt line: source (the path as the disk spells it) and verdict, and as they apply the spelling the
    person gave (`given`, when it differs), destination, size, uid, kind, `note` (an earlier call of the same request
    settled it, F8) and reason."""

    def text(self):
        return receipt_outcome(self).text


@dataclass(frozen=True)
class FileState:
    """One ephemeral observation of a journal entry. Step/detail still unpack like the old TABLE row.

    Only the classifier and actual action results populate these facts. Receipt projection never reads disk.
    A historical UID, current verified filing, and whether an operation is open are independent facts.
    """
    source: str
    destination: str
    kind: str
    step: str = "left"
    detail: object = None
    moved: bool = False
    uid: object = None
    previous_uid: object = None
    place: object = None
    location: str = "unresolved"
    filing: str = "unverified"
    operation_open: bool = True
    command: str = ""
    source_new: bool = False
    target_occupied: bool = False
    operation_failure: object = None
    read_failure: object = None
    intake_route: str = ""
    extra_source: object = None
    content_changed: bool = False
    identity_issue: object = None
    physical_changed: bool = False
    continuity: str = "not established"
    observed_registrations: tuple = ()
    attempt_id: object = None
    revision_state: str = ""
    revises: str = ""
    intake_lines: tuple = ()

    def __iter__(self):
        return iter((self.step, self.detail))

    def __getitem__(self, index):
        return (self.step, self.detail)[index]

    def evolve(self, **changes):
        return replace(self, **changes)


@dataclass(frozen=True)
class ReceiptOutcome:
    line: Line
    pending: bool
    code: int
    relay: str
    text: str


def revision_observation(run, observed):
    """Annotate only an already-verified current filing; never infer movement or identity."""
    if not observed.uid or observed.filing != 'verified':
        return observed
    from lib import governed_path
    try:
        path = governed_path.resolve_governed_path(str(observed.uid), run.root)
        metadata = front(path) if path else {}
        state = metadata.get('revision_state')
        targets = {relation.get('to') for relation in (metadata.get('relations') or [])
                   if isinstance(relation, dict) and relation.get('rel') == 'revises'}
        if state != 'candidate' or len(targets) != 1:
            return observed
        working = next(iter(targets))
        if not isinstance(working, str) or not {str(observed.uid), working} <= run.visible([str(observed.uid), working]):
            return observed
        return observed.evolve(revision_state=state, revises=working)
    except (OSError, ValueError, TypeError):
        # Optional semantic annotation cannot erase independently verified
        # movement/identity when these extra metadata cannot be read.
        return observed


RECEIPT_TABLE = """One projection, used by both callers and every renderer:
move/unlink/undo/left -> not moved/refused; actual action results replace that observation.
file -> moved, filing unverified, non-success; filed/followed -> verified UID and current place.
stuck -> preserve movement AND verified filing, but report the blocker and non-success.
returned -> current_path at source, intended_destination separate, one placement/retry instruction.
changed/gone -> preserve movement, describe actual/unknown location and supported recovery.
historical UID only -> previous_uid, unresolved filing/location, non-success.
Retained indexed identity -> existing activation/relink continuation, never move-back advice.
Missing retained identity -> remain protected; journal history alone does not authorize intake.
Pending is open-operation AND unresolved work. Non-success never reopens completed history.
"""


def receipt_outcome(value, *, stop=None, closed_left=False):
    """Pure state/receipt policy. No filesystem, journal, index, or intake access is permitted here."""
    if isinstance(value, FileState):
        state = value
        stops = list(dict.fromkeys(str(item) for item in (state.operation_failure, stop) if item))
        waiting = (state.step in ("move", "unlink", "undo", "file", "stuck", "returned", "changed", "gone", "unknown")
                   or state.filing == "unresolved" or (state.moved and state.location == "unresolved")
                   or bool(stops))
        pending = state.operation_open and waiting
        line = Line(source=state.source, verdict="moved, not filed" if state.moved else "refused")
        if state.step == "left-in-place":
            line["verdict"] = "left in place"
        if state.kind:
            line["kind"] = state.kind
        if state.step == "unknown":
            line.update(attempt_id=state.attempt_id, move_status="unresolved")
        line["operation_status"] = "waiting" if pending else "complete"
        if state.uid:
            line.update(verdict="moved", uid=state.uid)
            if state.previous_uid:
                line["previous_uid"] = state.previous_uid
            if state.previous_uid and state.previous_uid != state.uid:
                line["identity_status"] = "changed"
            if state.content_changed:
                line["content_status"] = "changed"
        elif state.previous_uid:
            line.update(previous_uid=state.previous_uid, filing_status="unresolved")
            if state.step != "returned":
                line["verdict"] = "moved"
        if state.moved:
            line.update(move_status="historical", continuity_status=state.continuity,
                        historical_destination=state.destination)
            if state.uid:
                line["current_registration"] = dict(uid=state.uid, path=state.destination)
            if state.observed_registrations:
                line["observed_registrations"] = [dict(uid=uid, path=path) for uid, path, _ in state.observed_registrations]
            if state.location == "returned":
                line.update(current_path=state.source, intended_destination=state.destination,
                            location_status="returned")
            elif state.place:
                line["destination"] = state.place
            else:
                line.update(location_status="unresolved", last_known_destination=state.destination)
        elif state.step == "left-in-place":
            line["intended_destination"] = state.destination
        else:
            line["destination"] = state.destination
        reason = ""
        action_supplied = False
        if state.step == "unknown":
            reason = str(state.detail)
        elif state.step == "returned":
            reason = "the same file was returned to its source; it is left there, not brought again"
            if state.target_occupied:
                reason += (f". Preserve the file occupying {state.destination} at another safe path, then move "
                           f"{state.source} back to {state.destination}")
            else:
                reason += f". To retry from the intended placement, move this file back to {state.destination}"
            reason += f", then run: {state.command}"
            action_supplied = True
        elif state.step in ("changed", "gone"):
            reason = str(state.detail or "its current file state is unresolved")
        elif state.step == "stuck":
            reason = str(state.detail or "the file's state cannot be established")
            if state.extra_source:
                detail = reason + "; " if state.read_failure else ""
                reason = (detail + f"another name for the already-moved file is at {state.extra_source}; "
                          f"that path and {state.destination} currently name the same file. After verifying they "
                          f"still name the same file, remove only the extra source name {state.extra_source}, "
                          f"keeping the project file at {state.destination} intact; then run: {state.command}")
                action_supplied = True
            elif state.read_failure and state.command:
                reason += f"; after resolving this read error, run: {state.command}"
                action_supplied = True
            elif state.command:
                reason += f"; after resolving the stated condition, run: {state.command}"
                action_supplied = True
        elif state.filing == "unresolved":
            if state.identity_issue:
                reason = (f"current registration unresolved: {state.identity_issue}. The earlier UID is historical "
                          "only; it does not identify the file currently at the destination")
                if state.intake_route:
                    reason += REGISTRATION_RECOVERY
            elif state.intake_route == "retained":
                reason = ("filing unresolved; the retained identity is still indexed. The next activation may "
                          "register the file at the journaled destination or name the existing retained-identity "
                          "repair needed" + REGISTRATION_RECOVERY)
            else:
                reason = ("filing unresolved: the retained indexed identity is missing or unavailable. Preserve "
                          "the file and restore that identity/index evidence before continuing; activation is "
                          "not a verified cure while that evidence is missing")
            if state.location == "unresolved":
                reason += "; its current location is unresolved"
            if state.command and (not state.identity_issue or state.intake_route):
                reason += f", then run: {state.command}"
                action_supplied = True
        elif state.step == "file":
            reason = str(state.detail or "it is in the project and filing has not been confirmed")
            if state.intake_route:
                reason += (". An unchanged retry cannot resolve this pending filing. The next project activation "
                           "handles the file where it is or prints the existing identity/hold repair needed; "
                           "resolve that stated condition before retrying")
            elif state.detail:
                reason += "; resolve this filing condition before retrying"
            reason += f"; run: {state.command}" if state.command else AGAIN
            action_supplied = True
        elif state.step in ("move", "unlink", "undo", "left", "left-in-place"):
            reason = str(state.detail or "another file in this batch needs attention first")
            if closed_left and state.step == "left":
                reason += LEFT_OUT.get(state.kind, "")
        if state.uid and state.content_changed and not reason:
            reason = "contents changed since the recorded move; the current registration at the destination is verified"
        elif state.uid and line.get("identity_status") == "changed" and not reason:
            reason = "the current registered identity differs from the recorded identity"
        if state.moved and (reason or state.continuity != "established" or state.observed_registrations):
            statement = (f"The journal records the earlier move to {state.destination}; "
                         f"physical continuity is {state.continuity}")
            if state.uid:
                statement += f". UID {state.uid} is the file registered at that destination now"
            if state.observed_registrations:
                statement += ". Other current registrations observed: " + ", ".join(
                    f"{uid} at {path}" for uid, path, _ in state.observed_registrations)
                statement += "; these are not attributed to this move. Keep the existing files intact"
            reason = "; ".join(part for part in (reason, statement) if part)
        parts = [reason] if reason else []
        for cause in stops:
            if state.read_failure and state.read_failure in cause and any(state.read_failure in part for part in parts):
                continue  # the classifier already named this same verification failure, with its diagnostic
            if not any(cause in part for part in parts):
                parts.append(cause)
        if state.uid and stops and state.command and not action_supplied:
            parts.append(f"Once the stated condition is resolved, run: {state.command}")
        reason = "; ".join(parts)
        if reason:
            line["reason"] = reason
        if state.source_new:
            line["note"] = NEW_AT_SOURCE
        line["result_status"] = ("attention" if waiting or state.observed_registrations
                                 or line["verdict"] in ("refused", "moved, not filed")
                                 else "complete")
        if state.uid and state.revision_state and state.revises:
            line.update(revision_state=state.revision_state, revises=state.revises)
        if state.intake_lines:
            line["intake"] = list(state.intake_lines)
    else:
        line = Line(value)
        pending = line.get("operation_status") == "waiting"

    # The same status policy governs the CLI result and the human sentence, including already serialized lines.
    failed = (line["result_status"] == "attention" if "result_status" in line else
              pending or line["verdict"] in ("refused", "moved, not filed")
              or line.get("filing_status") == "unresolved" or line.get("location_status") == "unresolved")
    source, destination, reason = line["source"], line.get("destination", ""), line.get("reason", "")
    if line.get("move_status") == "unresolved":
        sentence = f"Move unresolved: {source}; {reason}"
    elif line.get("location_status") == "returned":
        sentence = f"Returned to source: {source}; {reason}"
    elif pending and line.get("uid"):
        sentence = f"Moved and filed, operation waiting: {source}"
        if destination:
            sentence += f" -> {destination}"
        sentence += f" ({reason})"
    elif line.get("filing_status") == "unresolved":
        sentence = f"Moved earlier: {source}; {reason}"
        if destination:
            sentence += f" (current location: {destination})"
    elif line.get("location_status") == "unresolved":
        sentence = f"Moved earlier: {source}; {reason}"
    else:
        sentence = RELAY[line["verdict"]].format(source=source, destination=destination, reason=reason)
        if reason and line["verdict"] == "moved":
            sentence += f" ({reason})"
    if line.get("note"):
        sentence += f" ({line['note']})"
    text = f"{line['verdict']}: {source}"
    if line.get("given"):
        text += f" (given as {line['given']})"
    if destination:
        text += f" -> {destination}"
    if "size" in line:
        text += f" ({line['size']} bytes)"
    if line.get("uid") or line.get("kind"):
        text += " [" + ", ".join(v for v in (line.get("uid"), line.get("kind")) if v) + "]"
    if line.get("note"):
        text += f" ({line['note']})"
    if reason:
        text += f": {reason}"
    if line.get('revises') and line.get('revision_state') == 'candidate':
        annotation = f" — revision candidate of {line['revises']}"
        sentence += annotation
        text += annotation
    for said in line.get('intake', ()):  # what an activation would have said of this file (AC2, AC14)
        sentence += f' — {said}'
        text += f' — {said}'
    return ReceiptOutcome(line, pending, int(failed), sentence, text)


# ==================================================================================================================== #
# The journal: each batch's opening line, the steps recorded for its files, its closing line                         #
# ==================================================================================================================== #

#: The steps a batch records for one file (repair rounds 3 and 4, B, H1, H2; `TABLE`): each act's intent before it
#: (`linking`, `unlinking`) and its completion after it (`linked`, `moved`), its record (`filed`, with the uid), its
#: destination's hold released (rows 8 and 11u), and the batch's own link taken back (`undone`, which cancels the
#: intents before it). A note links a mixed request's preview token to its named batch (E).
STEPS = ("linking", "linked", "unlinking", "moved", "filed", "released", "undone")
NOTE = "previewed"
#: The `steps` of an opening line whose batch records each act's intent before it (round 4). A line without it (rounds
#: 2 and 3) reads its step in flight from the disk, as those rounds did.
INTENTS = 2
#: Why an open batch's paths are held from every other filing step (lib/held_paths), as their receipts say.
HOLD = "an interrupted bring is waiting for its retry"


class Damaged(ValueError):
    """The bring journal cannot be read as batches; the text is the reason, in a few words."""


class Batch(dict):
    """One batch of the journal: its opening line (this dict), the step records of its files in the order written
    (`steps`), the tokens of a mixed request's preview noted on it (`previewed`), and its closing line (`closing`,
    None while it is open)."""

    def __init__(self, opening):
        super().__init__(opening)
        self.steps, self.previewed, self.closing = [], [], None

    @property
    def open(self):
        return self.closing is None

    @property
    def intents(self):
        """True when this line announces each act before it (round 4); False for a line of rounds 2 and 3."""
        return self.get("steps") == INTENTS

    def state(self, source):
        """What this batch has recorded for the file whose source is `source`: linking, linked, unlinking, moved,
        filed (the uid or None) and released, `undone` cancelling the intents before it. A line written before step
        records (no `steps` in its opening) records none."""
        found = dict(linking=False, linked=False, unlinking=False, moved=False, filed=None, released=False)
        for step in self.steps:
            if step.get("source") != source:
                continue
            if step["step"] == "linking":
                found["linking"] = True
            elif step["step"] == "linked":
                found["linking"] = found["linked"] = True
            elif step["step"] == "unlinking":
                found["linking"] = found["linked"] = found["unlinking"] = True
            elif step["step"] == "moved":
                found["linking"] = found["linked"] = found["unlinking"] = found["moved"] = True
            elif step["step"] == "undone":
                found["linking"] = found["linked"] = found["unlinking"] = False
            elif step["step"] == "filed" and isinstance(step.get("uid"), str):
                found["filed"] = step["uid"]
            elif step["step"] == "released":
                found["released"] = True
        found["intent"] = found["linking"]
        return found


def _opening(item):
    """A batch's opening line: its kind, and for each file the places and the bytes every reader of it uses."""
    files = item.get("files")
    return (item.get("kind") in ("named", "confirmed") and isinstance(files, list) and bool(files)
            and all(isinstance(f, dict) and isinstance(f.get("source"), str) and isinstance(f.get("destination"), str)
                    and isinstance(f.get("sha256"), str) and isinstance(f.get("size"), int) for f in files))


def read_batches(journal, *, strict=True):
    """Every batch the journal holds, oldest first. A torn last line, and a torn tail the move journal's writer has
    marked, are skipped as the move journal's reader skips them (`pair_move.open_operations`). Any other line that is
    not a batch's opening, step, note or closing raises `Damaged` when `strict`; otherwise it is passed over."""
    try:
        raw = Path(journal).read_bytes()
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise Damaged(exc.strerror or type(exc).__name__) from exc
    lines, batches, index = raw.splitlines(keepends=True), {}, 0
    while index < len(lines):
        text = lines[index]
        if not text.endswith(b"\n") and index == len(lines) - 1:
            break  # no later write can have begun after a torn append
        if index + 1 < len(lines):
            try:
                repair = json.loads(lines[index + 1])
            except (ValueError, UnicodeDecodeError):
                repair = None
            if isinstance(repair, dict) and repair.get("ignored_tail_sha256") == pair_move.digest(text.rstrip(b"\n")):
                index += 2
                continue
        index += 1
        try:
            item = json.loads(text)
        except (ValueError, UnicodeDecodeError):
            item = None
        known = isinstance(item, dict) and isinstance(item.get("id"), str)
        batch = batches.get(item["id"]) if known else None
        if known and "files" in item and _opening(item) and batch is None:
            batches[item["id"]] = Batch(item)
        elif known and batch is not None and item.get("done") is True and batch.closing is None:
            batch.closing = item
        elif known and batch is not None and item.get("step") in STEPS and isinstance(item.get("source"), str):
            batch.steps.append(item)
        elif known and batch is not None and item.get("step") == NOTE and isinstance(item.get("token"), str):
            batch.previewed.append(item["token"])
        elif strict:
            raise Damaged("a damaged line")
    return list(batches.values())


def _may_see(studio, actor, uid):
    """True only when `actor` may see the record `uid`, by the visibility decision an activation applies to every uid
    it prints (`pair_move.visible`). An actor the step cannot name, or a decision that cannot be read, may not."""
    if not actor:
        return False
    try:
        return uid in pair_move.visible(Path(studio), actor, [{"uid": uid}])
    except Exception:  # noqa: BLE001 - a decision that cannot be read shows the plain reason
        return False


def holds_journaled(target, entry):
    """A regular file, never a link, that is the journaled inode holding the journaled bytes."""
    found = os.lstat(target) if os.path.lexists(target) else None
    return (found is not None and stat.S_ISREG(found.st_mode) and "ino" in entry and found.st_ino == entry["ino"]
            and digest(target) == entry["sha256"])


def _before_intents_moved(batch, entry, state, target):
    """Rounds 2 and 3 (`TABLE`, last paragraph): with the source gone and the destination there, was the move done? The
    journaled bytes at the reserved name, or, recorded `linked`, anything; before step records, the journaled inode."""
    if plain(target) and digest(target) == entry["sha256"]:
        return True
    if batch.get("steps"):
        return state["linked"]
    return "ino" in entry and plain(target) and os.lstat(target).st_ino == entry["ino"]


def unknown_move(root, batch, entry):
    """AC9 fallback after positive journal/link evidence: no proven move and neither reserved name retains it."""
    state = batch.state(entry["source"])
    return (batch.intents and state["intent"] and not done(root, batch, entry)
            and not holds_journaled(Path(root) / entry["source"], entry)
            and not holds_journaled(Path(root) / entry["destination"], entry))


def done(root, batch, entry):
    """`TABLE`'s DONE: the batch moved this file, which is the project's now, whatever its destination holds or
    whether it is there. Read from the record (H1, H2); the disk only says which side of an announced act it is on."""
    state = batch.state(entry["source"])
    if state["moved"]:
        return True
    source, target = Path(root) / entry["source"], Path(root) / entry["destination"]
    found = os.lstat(source) if os.path.lexists(source) else None
    if (plain(target) and "ino" in entry and os.lstat(target).st_ino == entry["ino"]
            and os.lstat(target).st_nlink > 1 and (found is None or found.st_ino != entry["ino"])):
        return False  # an announced unlink is not proof that the file has only its project name
    if not batch.intents:
        return found is None and os.path.lexists(target) and _before_intents_moved(batch, entry, state, target)
    # An announced/linked move needs its reserved file still at the destination. Source absence alone could
    # instead be a rename or deletion. Edits may change bytes; F6 permits device renumbering on a remount.
    destination_present = (plain(target) and "ino" in entry and os.lstat(target).st_ino == entry["ino"])
    if state["unlinking"]:  # H2: the unlink may have happened, so a link is never taken back once it was announced
        return destination_present and (found is None or ("ino" in entry and found.st_ino != entry["ino"]))
    if state["linked"]:
        return destination_present and found is None
    if state["linking"]:  # the link was made before its record, and the person removed the source's name
        return found is None and holds_journaled(target, entry)
    return False


def returned(root, batch, entry):
    """The recorded moved inode is back at its source, not a different file at an old path."""
    source, target = Path(root) / entry["source"], Path(root) / entry["destination"]
    return (batch.state(entry["source"])["moved"] and "ino" in entry and plain(source)
            and os.lstat(source).st_ino == entry["ino"]
            and digest(source) == entry["sha256"]
            and (not plain(target) or os.lstat(target).st_ino != entry["ino"]))


def belongs(root, batch, entry):
    """The request still belongs to this batch unless a different inode occupies its completed source path.
    The batch's same inode returned to its source is not a new request (round 5 B3)."""
    return (not done(root, batch, entry) or not os.path.lexists(Path(root) / entry["source"])
            or returned(root, batch, entry)
            or (holds_journaled(Path(root) / entry["source"], entry)
                and holds_journaled(Path(root) / entry["destination"], entry)))


def every_done(root, batch):
    """Every file of the batch is DONE: nothing of it can move again, so any of its paths may finish it."""
    return all(done(root, batch, entry) for entry in batch["files"])


def counted(root, batch):
    """D: the source paths by which a call is about this open batch: each file's that still belongs to it (H3), or,
    once every file of it is DONE and nothing of it can move again, every file's."""
    whole = every_done(root, batch)
    return [entry["source"] for entry in batch["files"] if whole or belongs(root, batch, entry)]


def matches(root, batch, given):
    """D: the given (folded) paths that are about this open batch (`counted`)."""
    mine = {fold(source) for source in counted(root, batch)}
    return [path for path in given if path in mine]


def finish_command(batch, actor=None, root=None):
    """The command that finishes this batch, as a hold or a receipt prints it: the same `bring` for its project and the
    first of its files that still belongs to it (a call naming any file of an open batch finishes it whole, D; a new
    file at a moved file's path does not belong, H3), with `--as <actor>` when the actor is known, and the token for a
    confirmation. Quoted as a shell line, whatever the journal says."""
    argv = ["python3", "vault/tools/tropo-project.py", *(["--as", actor] if actor else []), "bring",
            str(batch.get("project"))]
    first = (counted(root, batch) if root is not None else [entry["source"] for entry in batch["files"]])[0]
    if batch.get("kind") == "confirmed":
        return shlex.join(argv + ["--confirm", str(batch.get("token")), first])
    return shlex.join(argv + ["--named", first])


def hold_reason(batch, actor=None, studio=None):
    """Why an open batch's paths are held, as every receipt prints it, and, for an actor who may see the project, the
    command that finishes it (with `--as <actor>`). Anyone else, and a step that cannot name its actor, gets the plain
    reason, which names no uid."""
    if not _may_see(studio, actor, batch.get("project")):
        return HOLD
    return f"{HOLD} (to finish it run: {finish_command(batch, actor, studio)})"


def _held_by(batches, studio, actor, *, destinations):
    """The holds of these open batches: the source of every file not DONE (a new file at a moved file's path is not
    held, H3) and every destination not released. A file whose state cannot be read is held."""
    held = {}
    for batch in batches:
        if not batch.open or batch["id"] in held_paths_owned():
            continue
        try:
            reason = hold_reason(batch, actor, studio)
            moved = {entry["source"] for entry in batch["files"]
                     if done(studio, batch, entry) and not holds_journaled(Path(studio) / entry["source"], entry)}
        except OSError:  # its files cannot be read: every path of it is held, with the plain reason
            reason, moved = HOLD, set()
        for entry in batch["files"]:
            if entry["source"] not in moved:
                held[entry["source"]] = reason
            if destinations and not batch.state(entry["source"])["released"]:
                held[entry["destination"]] = reason
    return held


def held_paths_owned():
    from lib.held_paths import owned
    return owned()


def open_holds(project_home, studio, actor=None):
    """{studio-relative path: reason} for each open batch of the bring journal (`hold_reason`), the source registered
    in lib/held_paths (repair round 3, A; `_held_by`). Asked of a project home: the source of every file its open
    batches have not moved (H3), and every destination they have not released (rows 8 and 11u). Asked of the Studio
    root: those sources in every project home, since a source lies outside its project; that reading passes over a
    line it cannot read, so a damaged journal never stops the rest of the Studio (its own project files nothing). A
    closed batch, no journal, and the batch the running step finishes itself (`held_paths.own`) hold nothing. A project's
    journal that cannot be read raises `held_paths.Unreadable`."""
    home, studio = Path(project_home), Path(studio)
    if home.resolve() == studio.resolve():
        held = {}
        projects = studio / "projects"
        for journal in sorted(projects.glob("*/" + JOURNAL.as_posix())) if projects.is_dir() else []:
            try:
                held.update(_held_by(read_batches(journal, strict=False), studio, actor, destinations=False))
            except Damaged:
                continue  # unreadable as a whole: its project's own reading refuses
        return held
    journal = home / JOURNAL
    if not os.path.lexists(journal):
        return {}
    try:
        batches = read_batches(journal)
    except Damaged as exc:
        from lib.held_paths import Unreadable
        raise Unreadable(unreadable(home, studio, exc)) from exc
    return _held_by(batches, studio, actor, destinations=True)


def unreadable(home, studio, exc):
    """What a project's unreadable bring journal makes every caller say: the project, the reason, what was done, and
    the cure."""
    project, path = _studio_path(home, studio), _studio_path(Path(home) / JOURNAL, studio)
    return (f"{project}: bring journal unreadable ({exc}) at {path}; nothing in this project was filed this time. To "
            f"file anyway, move it aside ({shlex.join(['mv', path, path + '.damaged'])}); a file a bring left "
            "half-moved will then be filed as an ordinary file.")


def _studio_path(path, studio):
    try:
        return Path(path).relative_to(studio).as_posix()
    except ValueError:
        return Path(path).resolve().relative_to(Path(studio).resolve()).as_posix()


class Bring:
    def __init__(self, root, project, record, actor_uid, slug, actor_kind):
        self.root, self.project, self.record = root, project, record
        self.actor_uid, self.slug, self.actor_kind = actor_uid, slug, actor_kind
        self.home_rel = record["original_path"]
        self.home = root / self.home_rel
        self.journal = self.home / JOURNAL
        self.walker = _tool("tropo-import-walker")
        self.walker._mint_mod_iw.set_studio_root(root)
        self.patterns = self.walker.parse_tropoignore(root)
        self._pairs = None
        from lib.held_paths import Holds
        self.holds = Holds(root, slug)

    # ---------------------------------------------------------------- reading the Studio, never writing it
    @property
    def pairs(self):
        if self._pairs is None:
            self._pairs = pair_move.indexed_pairs(self.root)
        return self._pairs

    def visible(self, uids):
        try:
            return pair_move.visible(self.root, self.actor_uid, [{"uid": uid} for uid in uids])
        except ValueError:
            return set()

    def locate(self, given):
        """(Studio-relative path as the disk spells it, absolute path), or (None, None) for a path outside the Studio.
        Whether it is outside is decided lexically: nothing outside the Studio is opened, listed or hashed to decide
        it. Inside, each component is then spelled as its folder spells it (`canonical`), so every check below, the
        destination, the token and the journal see the on-disk name, however the person spelled it."""
        text = os.fsdecode(given)
        joined = os.path.normpath(text if os.path.isabs(text) else os.path.join(str(self.root), text))
        root = str(self.root)
        if joined != root and not joined.startswith(root + os.sep):
            parent = os.path.realpath(os.path.dirname(joined))  # the Studio under another spelling of its path
            if parent != root and not parent.startswith(root + os.sep):
                return None, None
            joined = os.path.join(parent, os.path.basename(joined))
        path = Path(joined)
        if path == self.root:
            return ".", path
        relative = self.canonical(path.relative_to(self.root).as_posix())
        return relative, self.root / relative

    def canonical(self, relative):
        """The path as the disk spells it (B1): each component is its folder's own entry, the exact one when it is
        there, else the one entry equal to it under case-folding and NFC. A component that matches no entry, or more
        than one, stays as given (and is then not found); nothing past a symlink is listed."""
        here, out = self.root, []
        parts = PurePosixPath(relative).parts
        for index, part in enumerate(parts):
            try:
                names = os.listdir(here)
            except OSError:
                return "/".join(out + list(parts[index:]))
            matching = [part] if part in names else [name for name in names if fold(name) == fold(part)]
            out.append(matching[0] if len(matching) == 1 else part)
            here = here / out[-1]
            if os.path.islink(here):
                return "/".join(out + list(parts[index + 1:]))
        return "/".join(out)

    def reserved(self, top):
        """A top-level folder that is Studio structure, however it is spelled (on a case-sensitive disk, a person's
        own `Agents/` beside `agents/` is refused too: the refusal is the safe side)."""
        names = {fold(name) for name in (*self.walker.KERNEL_INGEST_NEVER, *STRUCTURE)}
        return top.startswith(".") or fold(top) in names

    def structure_reason(self, top):
        """Why a file under a reserved top-level folder is refused. A folder spelled otherwise than the Studio's own
        is refused as that folder (Argus, 3 Dec: a Studio travels, and on a disk that ignores case the two are one),
        and the reason says the person can rename their folder."""
        reason = f"not a loose-file area: {top}/ is Studio structure; nothing there is brought"
        names = sorted({*self.walker.KERNEL_INGEST_NEVER, *STRUCTURE})
        own = [name for name in names if fold(name) == fold(top)]
        if own and top not in names:
            reason += (f". It differs from the Studio's own {own[0]}/ only in letter case or accents, and on a disk "
                       f"that ignores case the two are one folder. If {top}/ is your own folder, rename it, then "
                       "bring the file from its new place")
        return reason

    def linked(self, relative):
        parts = PurePosixPath(relative).parts
        return any(os.path.islink(self.root.joinpath(*parts[:end])) for end in range(1, len(parts) + 1))

    def outside_reason(self):
        return (f"outside the Studio: bring does not open or copy a file from outside the Studio. Drop it into "
                f"{self.home_rel}/01-inbox/ yourself, and the next activation of the project's agent files it, as "
                f"does continuing the project: python3 vault/tools/tropo-project.py --as {self.slug} continue "
                f"{self.project}")

    def name_ineligible(self, name):
        return (name.startswith((".", "~")) or name.endswith((".tmp", ".tropo.md"))
                or self.walker.matches_ignore(name, False, self.patterns, kernel=False))

    def folder_ineligible(self, name):
        from lib import legacy_home
        return (name.startswith(".") or name == legacy_home.LEGACY_SIDECARS
                or self.walker.matches_ignore(name, True, self.patterns, kernel=False))

    def root_reason(self, name):
        """D5: a named file at the Studio root, only when Git or the shipped manifest tells it from the Studio's own."""
        infrastructure = ("a file at the Studio root that {} is Studio infrastructure, never brought into a project; "
                          "nothing moved")
        inside = git(self.root, "rev-parse", "--show-toplevel")
        if inside.returncode == 0 and Path(inside.stdout.strip()).resolve() == self.root:
            # The index may spell a tracked file otherwise than the disk does (B1). Git's own icase folds ASCII only
            # (C5), so every tracked root file is compared here folded and NFC, as the disk compares names.
            tracked = [entry for entry in git(self.root, "ls-files", "-z", "--", ":(glob)*").stdout.split("\0")
                       if entry and "/" not in entry]
            if fold(name) in {fold(entry) for entry in tracked}:
                return infrastructure.format("Git tracks")
            if git(self.root, "check-ignore", "-q", "--", name).returncode == 0:
                return infrastructure.format("Git ignores")
            return None
        manifest = self.root / "MANIFEST.md"
        if fold(name) == fold("MANIFEST.md"):
            return infrastructure.format("is the shipped manifest")
        if manifest.is_file() and not manifest.is_symlink():
            from lib.tropo_update_namespace import parse_manifest_md
            listed, _ = parse_manifest_md(manifest.read_text(encoding="utf-8", errors="replace"))
            return (infrastructure.format("the shipped manifest lists")
                    if fold(name) in {fold(entry) for entry in listed} else None)
        return ("cannot tell this file at the Studio root from Studio infrastructure: there is no Git and no shipped "
                "manifest to say; nothing moved")

    def governed(self, uid, what):
        return uid if uid in self.visible([uid]) else what

    def source_reason(self, relative, path, named):
        """Why this file may not be brought, or None. Everything here only reads."""
        if self.linked(relative):
            return "a symlink, or under a symlinked folder: bring never follows a link"
        if not path.is_file():
            return "not found" if not os.path.lexists(path) else "not a regular file"
        parts = PurePosixPath(relative).parts
        if fold(relative).startswith(fold(self.home_rel) + "/"):
            return "already in this project"
        if len(parts) == 1:
            if not named:
                return "a file at the Studio root can only be named, never found or inferred"
            reason = self.root_reason(parts[0])
            if reason:
                return reason
        elif self.reserved(parts[0]):
            return self.structure_reason(parts[0])
        companion = pair_move.sidecar(path)
        if os.path.lexists(companion):
            uid = str(front(companion).get("uid") or "")
            if uid and uid in self.visible([uid]):
                return (f"already governed as {uid}; link it into the project instead: python3 vault/tools/"
                        f"tropo-project.py link {self.project} {uid} --why \"<why it belongs>\"")
            return "already governed, as a record outside your access"
        for end in range(1, len(parts)):
            folder = self.root.joinpath(*parts[:end])
            if os.path.lexists(folder / ".tropo-studio"):
                return (f"inside a governed folder ({PurePosixPath(*parts[:end]).as_posix()}); its files are filed "
                        "where they are")
        if not os.access(path.parent, os.W_OK | os.X_OK):  # S1: the move ends by removing its name there
            return "its folder is not writable, so it cannot be moved out of it; nothing moved"
        if os.stat(path).st_dev != os.stat(self.home).st_dev:
            return "on another device from the project: a hard link cannot move it there"
        from lib.held_paths import Unreadable
        try:
            _, held = self.holds.of(path)
        except Unreadable as exc:
            return str(exc)
        if held:
            return f"held: {held}"
        return None

    def identity_reason(self, path, target):
        kind, matched = project_inbox.identity(self.root, self.home, self.walker, self.pairs, self.root / target,
                                               content=path)
        if kind == "new":
            return None
        seen = [m["uid"] for m in matched if m["uid"] in self.visible([m["uid"]])]
        if kind in {"revision-candidate", "revision-ambiguous"}:
            return None if seen else "matches a governed record outside your access; nothing moved"
        if kind == "live":
            if seen:
                return (f"matches a governed record {seen[0]}; link that record into the project instead: python3 "
                        f"vault/tools/tropo-project.py link {self.project} {seen[0]} --why \"<why it belongs>\"")
            return "matches a governed record outside your access; nothing moved"
        if kind == "orphan":
            if seen:
                return (f"matches the orphaned record {seen[0]}: a governed file moved from its place. Put it back, "
                        "or let an activation relink it; nothing moved")
            return "matches an orphaned record outside your access; nothing moved"
        if kind == "ambiguous":
            return ("ambiguous: its bytes match several orphaned records"
                    + (f" ({', '.join(seen)})" if seen and len(seen) == len(matched) else "") + "; nothing moved")
        return ("drifted: the project's record " + (seen[0] if seen else "(outside your access)")
                + " is for a missing file of this name; restore or relink that one first; nothing moved")

    def target_reason(self, target, linked=False):
        """Why the destination cannot take a file, or None: taken (also by case or Unicode spelling), holding a stale
        companion, held, or reached through a link. `linked`: the destination is the batch's own link of the file, so
        its own name there is not a taking (C1's re-check of an unlink)."""
        inbox = self.home / "01-inbox"
        if inbox.is_symlink() or (inbox.exists() and not inbox.is_dir()):
            return "the project's 01-inbox is not a plain folder"
        here = inbox
        parts = PurePosixPath(target).relative_to(PurePosixPath(self.home_rel) / "01-inbox").parts
        for index, part in enumerate(parts):
            if here.is_dir():
                if any(fold(name) == fold(part) and name != part for name in os.listdir(here)):
                    return f"the destination is occupied: {target} (by a name that differs only in case or spelling)"
            following = here / part
            if os.path.islink(following):
                return f"the destination is reached through a link: {target}"
            if index == len(parts) - 1:
                if not linked and (os.path.lexists(following) or os.path.lexists(pair_move.sidecar(following))):
                    return f"the destination is occupied: {target}"
            elif os.path.lexists(following) and not following.is_dir():
                return f"the destination is occupied: {target}"
            here = following
        from lib.held_paths import Unreadable
        try:
            _, held = self.holds.of(self.root / target)
        except Unreadable as exc:
            return str(exc)
        return f"held: the destination {held}" if held else None

    def project_reason(self, moving):
        """The intake's own preconditions for this project: its index, its holds, its pending moves, the owner."""
        db = self.root / "vault/00-index.sqlite"
        if not db.is_file() or not (self.root / "vault" / index_surfaces.CURRENT_INDEX_NAME).is_file():
            return "the Studio's current index is unavailable; nothing moved. Rebuild it, then run this again"
        if not moving:
            return None
        from lib.held_paths import Unreadable, held_paths
        try:
            held_paths(self.home, self.root, self.slug)
        except Unreadable as exc:
            return str(exc)
        try:
            operations = pair_move.open_operations(self.home / ".tropo-studio/move-journal.jsonl")
        except ValueError as exc:
            return f"the project's move journal is unreadable ({exc}); nothing moved"
        for operation in operations.values():
            protected = ([parse_markdown_bytes(operation["record_before"].encode()).frontmatter["uid"]]
                         if operation.get("folder") else
                         [r["to"] for r in operation.get("relations", [])] if operation.get("copy")
                         else [operation.get("uid")])
            if set(protected) - self.visible(protected):
                return ("a pending move in this project is outside your access; nothing moved. An actor who can see "
                        "it must finish it first")
        from lib import import_owner
        try:
            import_owner.resolve_owner(self.root, executive=self.slug)
        except (import_owner.OwnerRefused, import_owner.OwnerUnresolved) as exc:
            return f"owner: {exc}"
        return None

    # ---------------------------------------------------------------- listing what a path holds
    def candidate(self, relative, path, folder, named):
        """A file that may be brought: its line and its item, or its refusal."""
        target = destination(self.home_rel, relative, folder)
        reason = self.source_reason(relative, path, named)
        if reason is None and self.name_ineligible(path.name):
            reason = "intake never files this name, so it would be moved and not filed"
        if reason is None and folder is not None:
            inner = PurePosixPath(target).relative_to(PurePosixPath(self.home_rel) / "01-inbox").parts[:-1]
            if any(self.folder_ineligible(part) for part in inner):
                reason = "intake never walks a folder of this name, so it would be moved and not filed"
        if reason is None:
            reason = self.identity_reason(path, target) or self.target_reason(target)
        if reason:
            return Line(source=relative, verdict="refused", reason=reason), None
        stat = path.stat()
        item = dict(source=relative, path=path, destination=target, size=stat.st_size, sha256=digest(path),
                    folder=folder)
        return None, item

    def candidate_or_refusal(self, relative, path, folder, named):
        """`candidate`, where an error reading one path is that path's refused line, never the whole call's (B2)."""
        try:
            return self.candidate(relative, path, folder, named)
        except (OSError, ValueError) as exc:
            return Line(source=relative, verdict="refused", reason=f"it could not be read ({exc}); nothing moved"), None

    def fresh(self):
        """Forget what preflight read (the index's pairs, the hold records), before checking a move again."""
        from lib.held_paths import Holds
        self._pairs = None
        self.holds = Holds(self.root, self.slug)

    def recheck(self, entry, named, linked=False):
        """Under the lock, just before a move or an unlink: every read-only check preflight made on this source, again
        (B3, C1). A sync or a person may have changed it since: given it a companion, governed its folder, held it,
        made it match a record, changed or replaced its bytes, or taken its destination. `linked`: both names stand
        on the batch's own inode (a crash between link and unlink), so the destination's name is the batch's own."""
        relative, path = entry["source"], self.root / entry["source"]
        try:
            reason = self.source_reason(relative, path, named)
            if reason is None and self.name_ineligible(path.name):
                reason = "intake never files this name, so it would be moved and not filed"
            if reason is None and (path.stat().st_size != entry["size"] or digest(path) != entry["sha256"]):
                reason = "the file changed since the check; nothing of it moved"
            if reason is None and "ino" in entry and os.lstat(path).st_ino != entry["ino"]:  # F6: the inode alone
                reason = "the file was replaced at its source since its batch began; nothing of it moved"
            if reason is None:
                reason = (self.identity_reason(path, entry["destination"])
                          or self.target_reason(entry["destination"], linked=linked))
        except (OSError, ValueError) as exc:
            reason = f"it could not be read again ({exc}); nothing of it moved"
        return reason

    def expand(self, relative, path):
        """A folder's contents: (files to consider, left-in-place lines). Never the folder name itself."""
        files, left = [], []
        if self.folder_ineligible(path.name):
            left.append(Line(source=relative, verdict="left in place",
                             reason="a folder intake never walks"))
            return files, left
        for directory, dirs, names in os.walk(path, followlinks=False):
            here = Path(directory)
            keep = []
            for name in sorted(dirs):
                child = here / name
                child_rel = child.relative_to(self.root).as_posix()
                if name == ".tropo-studio":
                    continue
                if child.is_symlink():
                    left.append(Line(source=child_rel, verdict="left in place", reason="a symlink is never followed"))
                elif self.folder_ineligible(name):
                    left.append(Line(source=child_rel, verdict="left in place", reason="a folder intake never walks"))
                else:
                    keep.append(name)
            dirs[:] = keep
            for name in sorted(names):
                child = here / name
                child_rel = child.relative_to(self.root).as_posix()
                if child.is_symlink():
                    left.append(Line(source=child_rel, verdict="left in place", reason="a symlink is never brought"))
                elif self.name_ineligible(name):
                    left.append(Line(source=child_rel, verdict="left in place",
                                     reason="intake never files this name (a dot-file, lock, temp or ignored file)"))
                else:
                    files.append((child_rel, child))
        return files, left

    # ---------------------------------------------------------------- the journal
    def batches(self):
        """Every batch of this project's journal, oldest first (`read_batches`). A journal that cannot be read raises
        ValueError with the reason and its cure, as the hold source's `Unreadable` says it."""
        try:
            return read_batches(self.journal)
        except Damaged as exc:
            raise ValueError(unreadable(self.home, self.root, exc)) from exc

    def open_lines(self):
        return [batch for batch in self.batches() if batch.open]

    def close(self, line_id, **extra):
        pair_move.append(self.journal, dict(id=line_id, done=True, **extra))

    def log_step(self, batch, entry, step, **extra):
        """Record one completed step of one file (B), in the journal and on the batch in hand."""
        item = dict(id=batch["id"], step=step, source=entry["source"], **extra)
        pair_move.append(self.journal, item)
        batch.steps.append(item)

    def journal_lines(self):
        """Every batch the journal holds, open or closed, oldest first; nothing when it cannot be read."""
        try:
            return self.batches()
        except ValueError:
            return []

    def moved(self, batch, entry):
        """True when this batch moved the file (`TABLE`'s DONE)."""
        return done(self.root, batch, entry)

    def follow(self, entry):
        """Observe a unique registered candidate elsewhere; never attribute it to the historical move."""
        found = {}
        rows = [row for row in index_surfaces.read_jsonl_strict(self.root / "vault" / index_surfaces.CURRENT_INDEX_NAME)
                if self.project in (row.get("member_of") or [])]
        visible = self.visible([str(row.get("uid")) for row in rows])
        for row in rows:
            if str(row.get("uid")) not in visible:
                continue
            origin = row.get("original_path")
            if (isinstance(origin, str) and origin != entry["destination"] and self.project in (row.get("member_of") or [])
                    and physical_entry(self, self.root / origin, entry)
                    and os.lstat(self.root / origin).st_nlink == 1):
                evidence = {}
                uid = filed(self, origin, entry=entry, evidence=evidence)
                if uid == str(row.get("uid")):
                    found[(uid, origin)] = evidence.get("content_changed", False)
        return tuple((uid, origin, changed) for (uid, origin), changed in sorted(found.items()))

    def retained_intake_route(self, uid):
        """Require an existing visible identity in this writable project before handing off to ordinary intake.

        Journal history alone is insufficient: without indexed identity evidence, intake could classify a loose
        file as new. This enables only the existing activation/retained-UID relink route; it does not perform it.
        """
        if uid not in self.visible([uid]):
            return False
        for meta in self.pairs:
            origin = meta.get("original_path")
            if (str(meta.get("uid")) == uid and isinstance(origin, str) and origin
                    and pair_move.inside(self.root / origin, [self.home])
                    and self.project in pair_move.memberships(meta)
                    and all(isinstance(meta.get(key), str) and meta[key]
                            for key in ("source_hash", "hash_function", "source_filename"))):
                return True
        return False

    def report(self, batch, entry, then=None):
        """Read one classified observation and project it; never reconstruct a receipt from historical flags."""
        from lib import held_paths
        with held_paths.own(batch["id"]):
            observed = self.row(batch, entry, batch.get("kind") == "named", False, None)
        return receipt_outcome(observed).line if observed.moved else None

    def brought(self, relative):
        """A source no longer at its place that a batch of this project moved (open or closed, the latest first):
        its line as it is now (`report`); else None. So the same command, run after its batch was closed, never
        reports a moved file as not moved, or as not found while the project holds it (C2, F2)."""
        for batch in reversed(self.journal_lines()):
            for entry in batch["files"]:
                if fold(str(entry.get("source"))) == fold(relative):
                    found = self.report(batch, entry)
                    if found:
                        return found
        return None

    def confirmed_before(self, token, located):
        """The lines of files an earlier confirmation with this token moved from the given paths (a given file, or a
        file under a given folder) and that are gone from there: (lines, their folded sources)."""
        given = [fold(relative) for _, relative, _ in located if relative not in (None, ".")]
        out, seen = [], set()
        for batch in self.journal_lines():
            if batch.get("kind") != "confirmed" or batch.get("token") != token:
                continue
            for entry in batch["files"]:
                source = str(entry.get("source"))
                if fold(source) in seen or os.path.lexists(self.root / source) \
                        or not any(fold(source) == path or fold(source).startswith(path + "/") for path in given):
                    continue
                found = self.report(batch, entry)
                if found:
                    out.append(found)
                    seen.add(fold(source))
        return out, seen

    def missing_folders(self, entries):
        """The folders under 01-inbox the batch's destinations still need: the journal records them, so an abandoned
        batch takes away what it made and nothing else."""
        out = []
        for entry in entries:
            for parent in reversed(PurePosixPath(entry["destination"]).parents):
                full = self.root / parent
                if full != self.home and self.home in full.parents and not os.path.lexists(full) \
                        and parent.as_posix() not in out:
                    out.append(parent.as_posix())
        return out

    def remove_folders(self, line):
        """A closed line's own folders, when they are empty (a folder anyone has put a file in stays)."""
        for folder in reversed(line.get("folders") or []):
            with contextlib.suppress(OSError):
                (self.root / folder).rmdir()

    # ---------------------------------------------------------------- the table, one journaled file at a time
    def own_link(self, batch, entry, source, target):
        """Both names on one file (`samestat`, which binds the device with the inode as the two names see it now),
        and that file the inode the journal recorded, compared by `st_ino` alone, since a remount changes `st_dev`
        (F6): the batch's own link, left by a crash after the link and before the unlink. Only after an intent is
        recorded (H1: nothing is inferred; a link no intent announced is not the batch's). A line from before intents
        needs no record, and one from before the inode was journaled has only the first test."""
        if batch.intents and not batch.state(entry["source"])["intent"]:
            return False
        a, b = os.lstat(source), os.lstat(target)
        same = stat.S_ISREG(a.st_mode) and stat.S_ISREG(b.st_mode) and os.path.samestat(a, b)
        return same and ("ino" not in entry or b.st_ino == entry["ino"])

    def own_stale(self, batch, entry, target):
        """C3 and H1, table row 5: the batch's own link, left behind when its source was replaced (an editor that saves
        by writing a new file and renaming it over the old one). The journal announced the link (F7: an inode alone
        may be a stranger's, recycled; once the unlink is announced the file is DONE and never reaches this row), the
        destination is the journaled inode holding the journaled bytes, and it has no companion. A line from before
        intents needs `linked`, and one from before step records the journaled inode."""
        state = batch.state(entry["source"])
        if batch.intents:
            linked = state["intent"]
        else:
            linked = state["linked"] if batch.get("steps") else "ino" in entry
        return (linked and not os.path.lexists(pair_move.sidecar(target)) and holds_journaled(target, entry))

    def row(self, batch, entry, named, checked, blocked):
        """Observe TABLE once. The step/detail pair still drives the existing transaction; facts drive receipts.

        A historical filing is deliberately not a verified current filing. The observation carries both so neither
        a stopped caller nor the closing decision needs to rediscover them or infer them from a verdict.
        """
        source, target = self.root / entry["source"], self.root / entry["destination"]
        record = batch.state(entry["source"])
        facts = dict(source=entry["source"], destination=entry["destination"], kind=batch.get("kind"),
                     moved=record["moved"], previous_uid=record["filed"], operation_open=batch.open,
                     filing="unresolved" if record["filed"] else "unverified",
                     intake_route="ordinary" if record["released"] and not record["filed"] else "")

        def result(step, detail):
            return revision_observation(self, FileState(step=step, detail=detail, **facts))

        try:
            here, there = os.path.lexists(source), os.path.lexists(target)
            facts.update(moved=self.moved(batch, entry), target_occupied=there)
            try:
                facts["command"] = finish_command(batch, self.slug, self.root)
            except (OSError, ValueError):
                facts["command"] = finish_command(batch, self.slug)
            facts["source_new"] = facts["moved"] and here and not belongs(self.root, batch, entry)
            if (there and plain(target) and "ino" in entry and os.lstat(target).st_ino == entry["ino"]
                    and os.lstat(target).st_nlink > (2 if here and plain(source)
                                                   and os.lstat(source).st_ino == entry["ino"]
                                                   and not batch.state(entry["source"])["moved"] else 1)):
                if facts["moved"]:
                    facts.update(place=entry["destination"], location="destination")
                    if (record["moved"] and here and os.lstat(target).st_nlink == 2
                            and os.path.samestat(os.lstat(source), os.lstat(target))
                            and holds_journaled(source, entry) and holds_journaled(target, entry)):
                        facts["extra_source"] = entry["source"]
                    evidence = {}
                    uid = filed(self, entry["destination"], entry=entry, prior_uid=record["filed"], evidence=evidence)
                    facts.update(content_changed=evidence.get("content_changed", False), identity_issue=evidence.get("issue"),
                                 physical_changed=evidence.get("physical_changed", False),
                                 continuity=evidence.get("continuity", "not established"))
                    if uid:
                        facts.update(uid=uid, filing="verified")
                return result("stuck", EXTRA_NAMES)
            if returned(self.root, batch, entry):
                facts.update(moved=True, place=entry["source"], location="returned")
                return result("returned", RETURNED)
            if facts["moved"]:  # DONE: never again "not moved", whatever happens after (H2)
                try:
                    evidence = {}
                    uid = filed(self, entry["destination"], entry=entry, prior_uid=record["filed"],
                                evidence=evidence) if there else None
                    facts.update(content_changed=evidence.get("content_changed", False), identity_issue=evidence.get("issue"),
                                 physical_changed=evidence.get("physical_changed", False),
                                 continuity=evidence.get("continuity", "not established"))
                except (OSError, ValueError, sqlite3.Error):
                    # Filing verification and physical placement are independent observations.
                    with contextlib.suppress(OSError, ValueError, sqlite3.Error):
                        if there and holds_journaled(target, entry):
                            facts.update(place=entry["destination"], location="destination")
                    raise
                if uid:
                    facts.update(uid=uid, filing="verified", place=entry["destination"], location="destination")
                followed = self.follow(entry)
                if followed:
                    facts["observed_registrations"] = followed
                uid = uid or record["filed"]
                if uid:
                    if not facts.get("uid") and holds_journaled(target, entry):
                        facts.update(place=entry["destination"], location="destination")
                    if not facts.get("uid") and there and self.retained_intake_route(uid):
                        facts["intake_route"] = "retained"
                    if not there:
                        facts["identity_issue"] = "the journaled destination has no current registration; observations elsewhere do not establish it"
                    return result("filed", uid)
                if there and plain(target) and digest(target) == entry["sha256"]:
                    facts.update(place=entry["destination"], location="destination")
                    if not batch.open:
                        facts["intake_route"] = "ordinary"
                    return result("file", None)
                if there:
                    facts.update(place=entry["destination"], location="changed")
                    if plain(target):
                        facts["intake_route"] = "ordinary"
                return result("changed", CHANGED) if there else result("gone", UNRESOLVED)
            # Proven operation-owned links are classified before the unknown fallback. Legacy entries without
            # an inode retain their existing route when the original bytes remain; no merely similar file qualifies.
            if here and there:
                if (self.own_link(batch, entry, source, target)
                        and ("ino" in entry or digest(source) == entry["sha256"])):
                    why = blocked or self.recheck(entry, named, linked=True)  # C1: an unlink is checked as a move is
                    if why and os.path.lexists(pair_move.sidecar(target)):
                        return result("stuck", why + FILED_WHILE_BOTH)
                    return result("undo", why) if why else result("unlink", None)
                if self.own_stale(batch, entry, target):
                    return result("undo", ("the file was replaced at its source after its batch began (an editor that saves "
                                    "by replacing the file does this); the batch's link to the old version is taken "
                                    "away, and nothing of it moved"))
            if unknown_move(self.root, batch, entry):
                facts.update(moved=False, filing="unverified", previous_uid=None, attempt_id=batch["id"])
                command = shlex.join(["python3", "vault/tools/tropo-project.py", "--as", self.slug,
                                      "bring", self.project, "--close-unresolved", batch["id"]])
                return result("unknown", f"attempt {batch['id']} recorded an interrupted move intent, but not its "
                              "completion; neither reserved name has the journaled inode and bytes. Whether the "
                              "move happened is unknown. Every file is left untouched. Ask the person how to "
                              f"proceed; only at their explicit direction, close this attempt as unresolved: {command}")
            if here and not there:
                if (batch.intents and batch.state(entry["source"])["intent"]
                        and os.lstat(source).st_nlink > entry.get("nlink", 1)):
                    return result("stuck", RENAMED_LINK)  # row 2b: an extra name with no established location
                why = None if checked else (blocked or self.recheck(entry, named))
                return result("left", why) if why else result("move", None)
            if here:
                return result("left", "the destination is occupied by a file this batch did not place: " + entry["destination"])
            if there:
                return result("left", ("the destination is occupied by a file this batch did not place, and the file is no "
                                "longer at its source: " + entry["destination"]))
            return result("left", "neither the file nor its destination is there any more")
        except (OSError, ValueError, sqlite3.Error) as exc:
            facts["read_failure"] = str(exc)
            return result("stuck", f"it could not be read ({type(exc).__name__}: {exc})")

    def undo(self, batch, entry):
        """Take the batch's own link back out of the project, so the file keeps only the name it had, and record
        `undone`, which cancels the intents before it. True when there is nothing of the batch's left there; False
        when its link could not be removed."""
        source, target = self.root / entry["source"], self.root / entry["destination"]
        try:
            if not (os.path.lexists(source) and os.path.lexists(target)
                    and not os.path.lexists(pair_move.sidecar(target))
                    and (self.own_link(batch, entry, source, target) or self.own_stale(batch, entry, target))):
                return True
            os.unlink(target)
        except OSError:
            return False
        self.log_step(batch, entry, "undone")  # an error here is `settle`'s to report, the line still open (C6)
        return True

    def move(self, batch, entry):
        """The move: folders as needed, then each act announced before it and recorded after it (H1, H2): `linking`, a
        link that never replaces, `linked`, then the unlink. An announcement that cannot be written stops the move
        before its act. (`moved`, None), (`left`, why) with nothing of it made, or (`linked`, why) when the link stands
        and the unlink failed."""
        source, target = self.root / entry["source"], self.root / entry["destination"]
        if "ino" in entry and os.lstat(source).st_ino != entry["ino"]:  # F6: the inode alone
            return "left", "the file was replaced at its source since its batch began"
        missing = [parent for parent in reversed(target.parents)
                   if parent != self.home and self.home in parent.parents and not parent.exists()]
        made = []
        try:
            for parent in missing:
                parent.mkdir()
                made.append(parent)
        except OSError as exc:
            tidy(made)
            return "left", f"its folder in the project could not be made ({exc.strerror or exc})"
        if batch.state(entry["source"])["intent"] and not os.path.lexists(target):
            self.log_step(batch, entry, "undone")  # no extra operation name: cancel its stale announcement
        self.log_step(batch, entry, "linking")  # a failure stops here; a folder it made is the line's, taken on closing
        fault("before-link")
        if os.lstat(source).st_nlink > 1:
            self.log_step(batch, entry, "undone")
            return "left", "the source already has other names; it was left intact and nothing moved"
        try:
            os.link(source, target)
        except OSError as exc:
            self.log_step(batch, entry, "undone")
            tidy(made)
            return "left", link_reason(exc, entry["destination"])
        fault("link-unrecorded")
        self.log_step(batch, entry, "linked")
        fault("after-link")
        return self.unlink(batch, entry)

    def unlink(self, batch, entry):
        """The move's second half, announced (`unlinking`) and then recorded (`moved`): the source's name removed, so
        the file has only its name in the project."""
        self.log_step(batch, entry, "unlinking")
        fault("before-unlink")
        try:
            os.unlink(self.root / entry["source"])
        except OSError as exc:
            return "linked", f"its name could not be removed from its folder ({exc.strerror or exc})"
        fault("unlink-unrecorded")
        self.log_step(batch, entry, "moved")
        return "moved", None


# ==================================================================================================================== #
# The verb                                                                                                             #
# ==================================================================================================================== #

def actor_of(root, requested):
    """(uid, slug, kind) of the verified acting identity. An agent is its vault/agents record; a person is resolved
    as the ordinary resolver does, and their slug is the alias they acted under, or their first slug-shaped alias,
    or their uid: never the display name, which the walker's owner check refuses."""
    from lib import agent_viewer, governed_path, import_owner
    if requested:
        for path in sorted((root / "vault/agents").glob("*.md")):
            snapshot = parse_markdown_bytes(path.read_bytes())
            row = governed_path.identifiers_as_text(dict(snapshot.frontmatter), snapshot.frontmatter_text)
            if requested in {row.get("uid"), row.get("agent")} and row.get("type") == "agent":
                # The uid here is whose VISIBILITY applies (project_inbox.file_project); the slug is the owner. One rule
                # for who an agent is to the authority: lib/agent_viewer.py (f01516ae26fd).
                return agent_viewer.viewer_uid(root, row), str(row.get("agent") or row["uid"]), "agent"
    uid, _display = _tool("tropo-roadmap").resolve_actor(root, requested)
    from lib import governed_path
    path = governed_path.resolve_governed_path(uid, root)
    aliases = [str(a) for a in (front(path).get("slug_aliases") or [])] if path else []
    if requested in aliases and import_owner.SLUG.fullmatch(requested):
        return uid, requested, "person"
    slug = next((a for a in aliases if import_owner.SLUG.fullmatch(a)), uid)
    return uid, slug, "person"


def bound_project(root, token, resolve_project, renderer, verb="bring"):
    index = renderer.source_index(root)
    uid = resolve_project(root, token, renderer, index)
    record = index[uid]
    from lib.open_work import is_closed
    original = str(record.get("original_path") or "")
    home = PurePosixPath(original)
    if (record.get("type") != "project" or record.get("mirror_of") or is_closed(record)
            or len(home.parts) != 2 or home.parts[0] != "projects" or home.name in {"", ".", ".."}):
        raise ValueError(f"{verb} needs a live project with its own home under projects/; a folder mirror or a "
                         "record-only project is not one (adopt it first)")
    folder = root / original
    marker = folder / ".tropo-studio/.tropo-folder.md"
    if folder.resolve() != folder or marker.is_symlink() or front(marker).get("uid") != uid \
            or front(marker).get("type") != "project":
        raise ValueError(f"the project's home {original} has no folder marker carrying its uid {uid}")
    return uid, dict(record, original_path=original)


def main(root, args, extras, *, resolve_project, renderer):
    paths = [p for p in extras if not str(p).startswith("-")]
    unknown = [p for p in extras if str(p).startswith("-")]
    if unknown:
        raise ValueError("unrecognized arguments: " + " ".join(unknown))
    closing = getattr(args, "close_unresolved", None)
    if closing and (paths or args.confirm or args.named or args.inferred):
        raise ValueError("--close-unresolved names one attempt alone, only at the person's explicit direction")
    if paths and not args.confirm:
        raise ValueError("no bare paths: name files with --named, preview with --inferred, or confirm a preview with "
                         "--confirm <token> <path>...")
    if args.confirm and (args.named or args.inferred):
        raise ValueError("--confirm takes the previewed paths alone; preview or name others in a separate call")
    if not (args.named or args.inferred or args.confirm or closing):
        raise ValueError("nothing to bring: name files with --named, or preview found ones with --inferred")
    receipt = run_bring(root, args.project, args.actor, named_paths=args.named, inferred=args.inferred,
                        token=args.confirm, paths=paths, close_unresolved=closing,
                        resolve_project=resolve_project, renderer=renderer)
    print_receipt(receipt, as_json=args.json)
    return exit_code(receipt)


def run_bring(root, project, actor, *, named_paths=(), inferred=(), token=None, paths=(), close_unresolved=None,
              resolve_project, renderer):
    """One bring call's receipt: `bring` itself, and `new --named/--inferred` once `new` has created the project."""
    import sys
    with contextlib.redirect_stdout(sys.stderr):  # every tool's chatter goes to stderr; stdout is the receipt
        uid, record = bound_project(root, project, resolve_project, renderer)
        actor_uid, slug, kind = actor_of(root, actor)
        run = Bring(root, uid, record, actor_uid, slug, kind)
        from lib.project_check import Tally
        # The check at filing's lines (f01588146fda), from the shared filing step: one tally for the whole run, so the
        # bound of ten and the closing line hold across every batch this call files.
        run.checks = Tally()
        receipt = dict(project=uid, home=run.home_rel, lines=[])
        blocked = run.project_reason(moving=False)
        if blocked:
            for given in [*named_paths, *inferred, *paths, *([close_unresolved] if close_unresolved else [])]:
                relative, _ = run.locate(given)
                receipt["lines"].append(Line(source=relative or given, verdict="refused", reason=blocked))
        elif uid not in run.visible([uid]):
            raise ValueError("the project is unavailable to this actor")
        elif close_unresolved:
            receipt["lines"] = close_unresolved_attempt(run, close_unresolved)
        elif token:
            confirm(run, token, paths, receipt)
        else:
            named(run, list(named_paths), list(inferred), receipt)
    receipt["relay"] = relay(receipt["lines"])
    receipt["rule"] = NAMED_MEANS
    # Every pass of this call has released the index lock (close_unresolved_attempt and note_request file nothing;
    # execute and finish file, each under its own lock; a preview takes none and files nothing). Read the text of what
    # the run filed, once, then close the tally over the states as they are now (f015a2ba031c slice 2).
    read_lines = read_after_filing(run)
    checks = run.checks.close() + read_lines
    if getattr(run, "read_after_filing", None):
        receipt["read_after_filing"] = run.read_after_filing  # new key: each source read after filing, and how
    if checks:
        # New key, present only when a file was filed: each line as the filing step printed it, after the lines that
        # carry the uids. No existing line or key changes.
        receipt["checks"] = checks
    return receipt


def read_after_filing(run):
    """The read after filing (lib/read_after_filing) over the run's tally, with no index lock held: it rebuilds the
    tally's check lines in place and returns the lines to add after them (its summary, any line it could not rebuild).
    Each source's outcome is kept on `run.read_after_filing` for the JSON receipt."""
    import sys
    from lib import read_after_filing as reading
    try:
        with contextlib.redirect_stdout(sys.stderr):
            done = reading.after_filing(run.root, run.checks, run.actor_uid, run.slug)
    except Exception as exc:  # noqa: BLE001 - the filing stands either way; say it, with the retry
        run.read_after_filing = []
        return [f"{reading.SUMMARY_PREFIX} not run ({exc}); every file stays filed. Read them with: "
                "python3 vault/tools/tropo-extract-text.py sync"]
    run.read_after_filing = [result.as_dict() for result in done.results]
    if done.results:
        board(run)  # the batch rendered it under its lock, before the read: render it again over the states now
    return done.lines()


def close_unresolved_attempt(run, attempt_id):
    """Explicit AC9 user direction: append a close record only; never move, file, undo or clean up files."""
    reason = sync_reason(run)
    if reason:
        raise ValueError(reason)
    with index_surfaces.index_write_lock(run.root):
        batch = next((b for b in run.batches() if b["id"] == attempt_id and b["project"] == run.project), None)
        if batch is None:
            raise ValueError("no bring attempt with that ID in this project")
        if not batch.open:
            if batch.closing.get("unresolved"):
                return [Line(item) for item in batch.closing["receipt_lines"]]
            raise ValueError("that attempt is already closed; it cannot be marked unresolved")
        from lib import held_paths
        with held_paths.own(batch["id"]):
            rows = [run.row(batch, entry, batch["kind"] == "named", False, None) for entry in batch["files"]]
        if not any(row.step == "unknown" for row in rows):
            raise ValueError("this attempt has no unknowable interrupted move; use its ordinary retry or recovery")
        lines = []
        for row in rows:
            if row.step == "unknown":
                row = row.evolve(operation_open=False, detail=f"attempt {attempt_id} closed as unresolved at the "
                                 "person's explicit direction. The journal proves an interrupted intent, not a "
                                 "completed move or filing; every file was left untouched")
            elif not row.moved:
                row = row.evolve(step="left-in-place", operation_open=False,
                                 detail=f"attempt {attempt_id} closed as unresolved at the person's direction; "
                                 "this entry was left as found. Closing did not move, file or remove anything")
            else:
                row = row.evolve(operation_open=False, operation_failure=f"attempt {attempt_id} closed as "
                                 "unresolved at the person's direction; no additional file action was taken",
                                 intake_route=row.intake_route or ("ordinary" if row.step == "file" else ""))
            lines.append(receipt_outcome(row).line)
        run.close(attempt_id, unresolved=True, user_directed=True, receipt_lines=lines)
        return lines


def print_receipt(receipt, *, as_json):
    if as_json:
        print(json.dumps(receipt, ensure_ascii=False))
        return
    print(f"bring: {receipt['home']} ({receipt['project']})")
    for line in receipt["lines"]:
        print("  " + Line(line).text())
    for text in receipt.get("checks", ()):
        print(text)
    if receipt.get("relay"):
        print("to tell the person:")
        for sentence in receipt["relay"]:
            print("  - " + sentence)
    if receipt.get("rule"):
        print("rule: " + receipt["rule"])
    if receipt.get("reading"):
        print("reading: " + receipt["reading"])
    if receipt.get("request"):
        print("request: " + receipt["request"])
    if receipt.get("token"):
        print("token: " + receipt["token"])


def exit_code(receipt):
    return 1 if any(receipt_outcome(line).code for line in receipt["lines"]) else 0


def refuse_all(lines, reason, given=None):
    return [with_given(Line(source=line["source"], verdict="refused", reason=reason,
                            **({"destination": line["destination"]} if line.get("destination") else {})), given)
            for line in lines]


def as_given(given, relative, line_or_item):
    """Record the spelling the person gave beside the on-disk path, when the two differ."""
    if line_or_item is not None and relative is not None and os.path.normpath(os.fsdecode(given)) != relative:
        line_or_item["given"] = os.fsdecode(given)
    return line_or_item


def spellings(located):
    """{on-disk path: the spelling the person gave}, for each path given otherwise than the disk spells it."""
    return {relative: os.fsdecode(given) for given, relative, _ in located
            if relative not in (None, ".") and os.path.normpath(os.fsdecode(given)) != relative}


def with_given(line, given):
    """N2: every line of a path keeps the spelling the person gave, moved lines and retries' lines too."""
    if given and line.get("source") in given:
        line["given"] = given[line["source"]]
    return line


def is_folder(run, relative, path):
    """A folder given by path. Never raises (N1): a path whose folder cannot be read is the batch's to refuse, on
    its own line, and never loses the call's receipt."""
    try:
        return relative not in (None, ".") and path.is_dir() and not run.linked(relative)
    except OSError:
        return False


def preview(run, args_paths, receipt):
    """Show, never move: each bringable file, the left-in-place files, and one token for the bringable set. A path
    that cannot be read is that path's refused line (B2): a preview never loses the call's receipt."""
    lines, items = [], []
    blocked = run.project_reason(moving=False)
    for given in args_paths:
        relative = None
        try:
            relative, path = run.locate(given)
            if relative is None:
                lines.append(Line(source=given, verdict="refused", reason=run.outside_reason()))
                continue
            if blocked:
                lines.append(as_given(given, relative, Line(source=relative, verdict="refused", reason=blocked)))
                continue
            if relative == ".":
                lines.append(Line(source=relative, verdict="refused",
                                  reason="the Studio root is never scanned: name the root files you mean"))
                continue
            if path.is_dir() and not run.linked(relative):
                files, left = run.expand(relative, path)
                lines.extend(left)
                for child_rel, child in files:
                    line, item = run.candidate_or_refusal(child_rel, child, relative, named=False)
                    lines.append(line) if line else items.append(item)
                continue
            if path.is_file() and not run.linked(relative) and run.name_ineligible(path.name) \
                    and run.source_reason(relative, path, named=False) is None:
                lines.append(as_given(given, relative, Line(
                    source=relative, verdict="left in place",
                    reason="intake never files this name (a dot-file, lock, temp or ignored file)")))
                continue
            line, item = run.candidate_or_refusal(relative, path, None, named=False)
            lines.append(as_given(given, relative, line)) if line else items.append(as_given(given, relative, item))
        except (OSError, ValueError) as exc:
            lines.append(as_given(given, relative, Line(source=relative or os.fsdecode(given), verdict="refused",
                                                        reason=f"it could not be read ({exc}); nothing moved")))
    clashes = same_names(items)
    for item in items:
        extra = {"given": item["given"]} if item.get("given") else {}
        if item["destination"] in clashes:
            lines.append(Line(source=item["source"], verdict="refused", destination=item["destination"],
                              reason="the same name as another file shown here, at " + item["destination"], **extra))
        else:
            lines.append(Line(source=item["source"], verdict="previewed", destination=item["destination"],
                              size=item["size"], **extra))
    shown = [item for item in items if item["destination"] not in clashes]
    receipt["lines"].extend(lines)
    if shown:
        receipt["token"] = token_of(run.project, shown)


def same_names(items):
    folded = {}
    for item in items:
        folded.setdefault(fold(item["destination"]), []).append(item["destination"])
    return {target for group in folded.values() if len(group) > 1 for target in group}


def named(run, files_named, inferred, receipt):
    """The named batch moves and is filed now; named folders and inferred paths are only previewed."""
    batch, previewed = [], []
    for given in files_named:
        relative, path = run.locate(given)
        if is_folder(run, relative, path):
            previewed.append(given)  # a folder is never moved on its name alone (AC5)
        else:
            batch.append(given)
    touched = bring_named(run, batch, receipt) if batch else []
    if previewed or inferred:
        try:
            preview(run, previewed + list(inferred), receipt)
        except Exception as exc:  # noqa: BLE001 - once the named batch has moved, its receipt is always printed (B2)
            listed = {line.get("given") or line["source"] for line in receipt["lines"]}
            receipt["lines"].extend(Line(source=os.fsdecode(given), verdict="refused",
                                         reason=f"the preview stopped ({exc}); nothing of it moved")
                                    for given in previewed + list(inferred) if os.fsdecode(given) not in listed)
    if touched and receipt.get("token"):
        try:  # E (F8): the preview's confirmation will list what this request's named batch did
            note_request(run, touched, receipt["token"])
        except Exception as exc:  # noqa: BLE001 - the named batch's receipt is always printed, noted or not (B2, E)
            receipt["request"] = (f"this request's named files could not be noted on its preview ({exc}); its "
                                  "confirmation lists only what it confirms")


def bring_named(run, batch, receipt):
    """The named batch. Each open named batch of this project that holds any of these files is finished whole first
    (D, p13); the files no finished batch holds are then preflighted as one batch, moved and filed. Returns the ids of
    the batches this call finished or wrote (E)."""
    located = [(given,) + run.locate(given) for given in batch]
    sources = [relative for _, relative, _ in located]
    try:
        lines_open = run.open_lines()
    except ValueError as exc:  # the journal cannot be read: nothing of the batch moves
        receipt["lines"].extend(order([as_given(g, r, Line(source=r or g, verdict="refused", reason=str(exc)))
                                       for g, r, _ in located], sources))
        return []
    wanted = {fold(relative) for relative in sources if relative not in (None, ".")}
    out, stale, handled, touched = [], {}, set(), []
    for line in lines_open:
        if line.get("kind") != "named" or not matches(run.root, line, wanted):
            continue
        # H3: a new file at the path of a file the line moved is not the line's: it is checked by its own batch below
        held = {fold(entry["source"]) for entry in line["files"] if belongs(run.root, line, entry)}
        finished = finish(run, line, given=spellings(located))
        if finished.fresh:  # nothing of the line had moved, and it no longer matched: closed, so its files are afresh
            stale.update({fold(item["source"]): item["reason"] for item in finished.lines
                          if fold(item["source"]) in wanted})
            out.extend(item for item in finished.lines if fold(item["source"]) not in wanted)
            continue
        out.extend(finished.lines)
        handled |= held
        touched.append(line["id"])
    rest = [(given, relative, path) for given, relative, path in located
            if relative is None or fold(relative) not in handled]
    if rest:
        found, written = fresh_named(run, rest, stale)
        out.extend(found)
        touched.extend(written)
    receipt["lines"].extend(order(out, sources))
    return touched


def fresh_named(run, located, stale):
    """A named batch no open batch holds: preflight, then `execute`. (its lines, the id of the batch it wrote)."""
    lines, items, done = [], [], []
    blocked = run.project_reason(moving=True)
    for given, relative, path in located:
        if relative is None:
            lines.append(Line(source=given, verdict="refused", reason=run.outside_reason()))
        elif relative == ".":
            lines.append(Line(source=relative, verdict="refused",
                              reason="the Studio root is never scanned: name the root files you mean"))
        elif not os.path.lexists(path) and (found := earlier(run, relative)):
            done.append(as_given(given, relative, found))  # brought by an earlier call of this batch (C2)
        elif not os.path.lexists(path) and fold(relative) in stale:  # at neither place: what its closed line found
            lines.append(as_given(given, relative, Line(source=relative, verdict="refused",
                                                        reason=stale[fold(relative)])))
        elif blocked:
            lines.append(as_given(given, relative, Line(source=relative, verdict="refused", reason=blocked)))
        else:
            line, item = run.candidate_or_refusal(relative, path, None, named=True)
            lines.append(as_given(given, relative, line)) if line else items.append(as_given(given, relative, item))
    clashes = same_names(items)
    for item in items:
        if item["destination"] in clashes:
            lines.append(Line(source=item["source"], verdict="refused", destination=item["destination"],
                              reason="the same name as another file in this batch, at " + item["destination"],
                              **({"given": item["given"]} if item.get("given") else {})))
    if lines:
        for item in items:
            if item["destination"] not in clashes:
                lines.append(Line(source=item["source"], verdict="refused", destination=item["destination"],
                                  reason="not moved: another path in this named batch was refused",
                                  **({"given": item["given"]} if item.get("given") else {})))
        return lines + done, []
    if not items:
        return done, []
    moved, written = execute(run, "named", items, token_of(run.project, items))
    return done + moved, [written] if written else []


def earlier(run, relative):
    """`Bring.brought`, never raising: a source that cannot be looked up this way is checked as any other."""
    try:
        return run.brought(relative)
    except Exception:  # noqa: BLE001 - an unreadable journal or index leaves the ordinary checks to say why
        return None


def order(lines, sources):
    rank = {fold(source): index for index, source in enumerate(sources) if source is not None}
    return sorted(lines, key=lambda line: rank.get(fold(str(line["source"])), len(rank)))


#: C4: a file in a confirmed folder that the open line of that confirmation does not hold.
NOT_SHOWN = ("it is in the folder now but was not in the preview this confirmation is for, so it is not brought; "
             "preview it to bring it")


def beyond(run, located, line):
    """C4: a confirmation finishing an open line names the folder's files that line does not hold, as left in place
    (they appeared after its preview), with the folder's own left-in-place files, so nothing in a folder the person
    confirmed goes unmentioned. A new file at the path of a file the line moved is one of them (H3)."""
    held = {fold(entry["source"]) for entry in line["files"] if belongs(run.root, line, entry)}
    out = []
    for _, relative, path in located:
        if not is_folder(run, relative, path):
            continue
        try:
            inner, left = run.expand(relative, path)
        except (OSError, ValueError) as exc:
            out.append(Line(source=relative, verdict="refused", reason=f"it could not be listed ({exc})"))
            continue
        out.extend(left)
        out.extend(Line(source=child, verdict="left in place", reason=NOT_SHOWN)
                   for child, _ in inner if fold(child) not in held)
    return out


def readings(run, files):
    """The candidate readings of files confirmed by path: as loose files, or as the files of one previewed folder,
    which may be any folder above all of them that is below the Studio root and in the loose-file area."""
    yield None
    parents = [set(PurePosixPath(relative).parents) for relative, _ in files]
    common = set.intersection(*parents) if parents else set()
    for folder in sorted(common, key=lambda p: -len(p.parts)):
        if folder == PurePosixPath(".") or not folder.parts or run.reserved(folder.parts[0]):
            continue
        yield folder.as_posix()


def confirm(run, token, given, receipt):
    """Move exactly what a preview showed (`confirm_paths`). The receipt covers the whole request (E, F8): when the
    preview was a mixed request's, the files its named batch moved come first, each as it is now and marked so."""
    confirm_paths(run, token, given, receipt)
    try:
        before = earlier_in_request(run, token)
    except Exception:  # noqa: BLE001 - an unreadable journal or index leaves the confirmation's own lines to say why
        before = []
    receipt["lines"][0:0] = before


def earlier_in_request(run, token):
    """E (F8): every file of the named batches of the request whose preview this token is, each as it is now (`report`)
    and marked as settled earlier in that request; nothing else. A file such a batch left out is refused, with the
    reason it recorded."""
    out = []
    for batch in run.journal_lines():
        if batch.get("kind") != "named" or token not in batch.previewed:
            continue
        closing = batch.closing or {}
        left = {fold(str(item.get("source"))): item.get("reason") for item in closing.get("left") or []
                if isinstance(item, dict)}
        then = f"; to finish it run: {finish_command(batch, run.slug, run.root)}"
        for entry in batch["files"]:
            line = run.report(batch, entry, then=then)
            if line:
                line["note"] = "moved earlier in this request"
            else:
                line = Line(source=entry["source"], verdict="refused", destination=entry["destination"],
                            note="not moved earlier in this request",
                            reason=left.get(fold(entry["source"])) or closing.get("reason") or "it was not moved")
            out.append(line)
    return out


def note_request(run, ids, token):
    """E (F8): a mixed request's preview token, noted on each named batch the same call finished or wrote, so the
    confirmation of that preview lists their files too. Under the index write lock, as every journal line."""
    with index_surfaces.index_write_lock(run.root):
        for line_id in ids:
            pair_move.append(run.journal, dict(id=line_id, step=NOTE, token=token))


def within(given, sources):
    """D (p13): the given paths are about this batch: each is one of its sources, or a folder holding one. Compared
    case-folded and NFC, as the disk compares them. A path beyond the batch never finishes it (S3)."""
    given, sources = [fold(p) for p in given], [fold(p) for p in sources]
    return bool(given) and all(any(s == g or s.startswith(g + "/") for s in sources) for g in given)


def confirm_paths(run, token, given, receipt):
    """Move exactly what a preview showed: the given paths, with their current bytes and the destinations of the one
    reading that reproduces the token. An open batch of this token that the given paths are about is finished whole
    first (D, p13): any of its files is enough."""
    located = [(path_given,) + run.locate(path_given) for path_given in given]
    try:
        lines_open = run.open_lines()
    except ValueError as exc:  # the journal cannot be read: nothing of the confirmation moves
        receipt["lines"].extend(as_given(g, r, Line(source=r or g, verdict="refused", reason=str(exc)))
                                for g, r, _ in located)
        return
    for line in lines_open:
        if line.get("kind") != "confirmed" or line.get("token") != token or None in [r for _, r, _ in located]:
            continue
        # S3: an open line is finished only by a confirmation naming its own paths, never by its token alone
        if within([r for _, r, _ in located], counted(run.root, line)):
            fresh = [(g, r, p) for g, r, p in located if not is_folder(run, r, p) and any(
                fold(r) == fold(entry["source"]) and not belongs(run.root, line, entry) for entry in line["files"])]
            extra = beyond(run, located, line)
            finished = finish(run, line, given=spellings(located))
            if finished.fresh:
                break  # nothing of the line had moved, and it no longer matched: it is closed, so check afresh
            receipt["reading"] = line.get("reading")
            receipt["lines"].extend(extra + finished.lines)
            if fresh:  # H3: a new file at the path of a file the line moved is checked as itself
                confirm_fresh(run, token, fresh, receipt)
            return
    confirm_fresh(run, token, located, receipt)


def confirm_fresh(run, token, located, receipt):
    """A confirmation no open batch finishes: what earlier calls of it brought, then the token over the given paths'
    files as they are now, and the moves."""
    try:  # C2: what an earlier call of this confirmation brought is reported as moved, never as not found
        done, brought = run.confirmed_before(token, located)
    except Exception:  # noqa: BLE001 - an unreadable journal or index leaves the ordinary checks to say why
        done, brought = [], set()
    receipt["lines"].extend(with_given(item, spellings(located)) for item in done)
    lines, folders, files = [], [], []
    blocked = run.project_reason(moving=True)
    for path_given, relative, path in located:
        if relative is None:
            lines.append(Line(source=path_given, verdict="refused", reason=run.outside_reason()))
        elif relative == ".":
            lines.append(Line(source=relative, verdict="refused",
                              reason="the Studio root is never scanned: name the root files you mean"))
        elif fold(relative) in brought:
            continue
        elif blocked:
            lines.append(as_given(path_given, relative, Line(source=relative, verdict="refused", reason=blocked)))
        elif is_folder(run, relative, path):
            inner, left = run.expand(relative, path)
            receipt["lines"].extend(left)
            folders.append((relative, inner))
        else:
            files.append((path_given, relative, path))
    if lines:
        receipt["lines"].extend(lines)
        return
    fixed, refused = [], []
    for folder, inner in folders:
        for relative, path in inner:
            line, item = run.candidate_or_refusal(relative, path, folder, named=False)
            refused.append(line) if line else fixed.append(item)
    loose = []
    for path_given, relative, path in files:
        try:
            reason = run.source_reason(relative, path, named=False)
            if reason is None and run.name_ineligible(path.name):
                reason = "intake never files this name, so it would be moved and not filed"
        except (OSError, ValueError) as exc:
            reason = f"it could not be read ({exc}); nothing moved"
        if reason:
            refused.append(as_given(path_given, relative, Line(source=relative, verdict="refused", reason=reason)))
        else:
            loose.append((relative, path))
    if refused:
        receipt["lines"].extend(refused + [Line(source=item["source"], verdict="refused",
                                                reason="not moved: another path in this confirmation was refused")
                                           for item in fixed] + [Line(source=relative, verdict="refused",
                                                reason="not moved: another path in this confirmation was refused")
                                                                 for relative, _ in loose])
        return
    if done and not fixed and not loose:
        return  # every file of this confirmation was brought by an earlier call
    sized = {relative: (path.stat().st_size, digest(path)) for relative, path in loose}
    matched = []
    for folder in (readings(run, loose) if loose else [None]):
        items = fixed + [dict(source=relative, path=path, destination=destination(run.home_rel, relative, folder),
                              size=sized[relative][0], sha256=sized[relative][1], folder=folder)
                         for relative, path in loose]
        if token_of(run.project, items) == token:
            matched.append((folder, items))
    if len(matched) != 1:
        reason = ("this confirmation does not reproduce its preview's token (the files, their bytes or their places "
                  "differ from what was shown, or more than one reading fits); nothing moved. Preview again: "
                  f"python3 vault/tools/tropo-project.py bring {run.project} --inferred <path>...")
        receipt["lines"].extend(Line(source=item["source"], verdict="refused", reason=reason) for item in fixed)
        receipt["lines"].extend(Line(source=relative, verdict="refused", reason=reason) for relative, _ in loose)
        return
    folder, items = matched[0]
    names = [f"folder {f}" for f, _ in folders] + ([("folder " + folder) if folder else "loose files"] if loose else [])
    receipt["reading"] = "; ".join(names)
    problems = []
    for item in items:
        reason = run.identity_reason(item["path"], item["destination"]) or run.target_reason(item["destination"])
        if reason:
            problems.append(Line(source=item["source"], verdict="refused", destination=item["destination"],
                                 reason=reason))
    clashes = same_names(items)
    problems += [Line(source=item["source"], verdict="refused", destination=item["destination"],
                      reason="the same name as another file in this confirmation, at " + item["destination"])
                 for item in items if item["destination"] in clashes]
    if problems:
        bad = {line["source"] for line in problems}
        receipt["lines"].extend(problems + [Line(source=item["source"], verdict="refused",
                                                 destination=item["destination"],
                                                 reason="not moved: another path in this confirmation was refused")
                                            for item in items if item["source"] not in bad])
        return
    receipt["lines"].extend(execute(run, "confirmed", items, token, reading=receipt["reading"],
                                    given=spellings(located))[0])


# ==================================================================================================================== #
# Moving and filing                                                                                                    #
# ==================================================================================================================== #

def sync_reason(run):
    """AC11: in a shared checkout, the ordinary sync for the verified acting agent, before the index lock."""
    try:
        shared = project_inbox._shared_checkout(run.root)
    except Exception as exc:  # noqa: BLE001 - an unreadable checkout cannot be confirmed current
        return f"this checkout cannot be read ({exc}); nothing moved. {CURE}"
    if not shared:
        return None
    if run.actor_kind != "agent":
        return (f"{run.slug} has no supported sync (a person's call cannot confirm this shared checkout is "
                f"current, and nothing syncs in anyone else's name); nothing moved. {CURE}")
    path = run.root / "vault/tools/tropo-sync.py"
    if path.is_file():  # the Studio's own sync tool, as tropo-boot-run's load_sync imports it
        import importlib.util
        import sys
        spec = importlib.util.spec_from_file_location("tropo_sync_for_bring", str(path))
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    else:
        module = _tool("tropo-sync")
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            code, result = module.run_sync(run.root, run.slug)
    except Exception as exc:  # noqa: BLE001
        code, result = 1, {"outcome": f"stopped: {exc}"}
    if code == 0 and result.get("outcome") in ("current", "fast-forwarded"):
        return None
    return (f"this shared checkout was not confirmed current (sync for {run.slug}: {result.get('outcome')}); nothing "
            f"moved. {CURE}")


def execute(run, kind, items, token, reading=None, given=None):
    """A batch that passed preflight: the sync, then under the index write lock every check again, the journal line,
    and `finish`. Nothing is written for a batch the checks under the lock refuse. (its receipt lines, the id of the
    line it journaled or None)."""
    given = dict(given or {}, **{item["source"]: item["given"] for item in items if item.get("given")})
    entries = [dict(source=item["source"], destination=item["destination"], size=item["size"], sha256=item["sha256"])
               for item in items]
    reason = sync_reason(run)
    if reason:
        return refuse_all(entries, reason, given), None
    with index_surfaces.index_write_lock(run.root):
        if index_surfaces.trusted_index_provenance_schema(run.root) != 3:
            return refuse_all(entries, "the Studio's current index is unavailable; nothing moved", given), None
        run.fresh()  # B3: after the sync and under the lock, every source is checked again, not only its bytes
        blocked = run.project_reason(moving=True)  # N3: and intake's own preconditions with it
        changed = [(entry, blocked or run.recheck(entry, named=kind == "named")) for entry in entries]
        if any(why for _, why in changed):
            return [with_given(Line(source=e["source"], verdict="refused", destination=e["destination"],
                                    reason=why or "not moved: another path in this batch was refused"), given)
                    for e, why in changed], None
        try:  # C3: the inode each link will carry, by which a retry knows the batch's own destination
            for entry in entries:
                entry["dev"], entry["ino"] = inode(run.root / entry["source"])
                entry["nlink"] = os.lstat(run.root / entry["source"]).st_nlink
        except OSError as exc:
            return refuse_all(entries, f"it could not be read again ({exc}); nothing moved", given), None
        # `steps`: this line announces each act before it and records it after (B, H1, H2): a retry reads the record
        line = Batch(dict(id=uuid.uuid4().hex, project=run.project, kind=kind, token=token, steps=INTENTS,
                          files=entries, folders=run.missing_folders(entries)))
        if reading:
            line["reading"] = reading
        pair_move.append(run.journal, line)
        fault("after-journal")
        return finish(run, line, checked=True, given=given).lines, line["id"]


TABLE = """Every state a journaled file can be in, and what finish() does with it, on the first run and on every retry
alike, under the index write lock and with the batch's own holds set aside for its own steps (`held_paths.own`).
Round 8 continuation: an indexed, visible retained identity in this writable project allows 12u/12v to hand
only their destination to the existing ordinary activation/relink route via `released`. Without that evidence,
the operation stays pending and protected. A normal intake exclusion also hands its destination to ordinary
intake and names the condition to resolve before retry; no new repair operation or automatic remint is added.
Receipt semantics are projected only through RECEIPT_TABLE/receipt_outcome. Verified filing, historical filing,
and an operation's completion are separate facts. An open unresolved operation waits even if it has a historical
UID; reporting unresolved current facts never reopens a completed journal.

ROUND 5 OWNERSHIP AND LOCATION (B1-B3, S1): a recorded move is history, not proof of a current location.
Round 6 Q2: two known names are allowed only before `moved` is recorded. Recreating the source name afterwards
keeps the original request waiting once; it never reclassifies a completed move as an in-flight link. Q3: a
returned source must match both the journaled inode and bytes, not an inode number that may have been reused.
Q4 receipts describe a returned source without claiming another move, and name placement restoration plus retry
only when the reserved destination is absent. Extra names or an occupied destination remain intact and waiting.
Q5 distinguishes a historical UID from current filing: if the file is located but its current companion/index
does not verify filing, the receipt carries `previous_uid` and `filing_status: unresolved`, never a current uid.
This does not reopen a completed journal or invent a metadata-repair operation.
The source's initial name count is recorded beside its inode. An extra name that predates this operation is
never described as the operation's renamed link. A link intent with no link is cancelled before a fresh act;
a failed link also cancels its intent. A source with its own other names is left intact with an accurate refusal.
An unfiled target whose journaled inode still has another name is held, never filed. A same-inode file put back
at its source belongs to the original batch: it is reported once, at the source, waiting; it is not moved again.
Only a different inode at a completed entry's source is a new file. A historical filing UID with no established
current location is reported as previously filed with location unresolved, never placed at the old destination.

THE RECORD (repair round 4, H1 and H2: no step is inferred). Each act on a file is announced before it and recorded
after it, each line appended and synced before the next act; an append that fails stops the step before the act it
would announce, so the step in flight at a crash is always named:
    linking     before os.link(source, destination)
    linked      after the link
    unlinking   before os.unlink(source)
    moved       after the unlink: the file is the project's
    filed       after intake has filed it, with its uid
    released    rows 8 and 11u: its destination's hold ends
    undone      after the batch took its own link back out of the project (rows 4 and 5, a failed unlink, abandon):
                it cancels the intents before it
"An intent" is `linking`, `linked` or `unlinking`, recorded since the last `undone`. `ino` and `sha256` are the
source's inode and bytes as journaled. "One file" is both names on one inode (`samestat`) that is `ino` (by `st_ino`
alone, F6). "Checks" are every read-only check preflight made (area, link, companion, governed folder, writable
folder, device, holds, name, size and sha256, inode, identity, destination), made again.

DONE records historical completion. It does not prove that a file remains at its destination or can be filed now.
Before inferring an unrecorded completion, a journaled destination with extra names blocks that inference:
  - `moved` is recorded; or
  - `unlinking` is recorded, and the source path holds no file or another file than `ino` (H2: the unlink may have
    happened, so a link is never taken back once its unlink was announced); or
  - `linked` is recorded and the source path holds no file (H2); or
  - `linking` is recorded, the source path holds no file, and the destination is `ino` holding `sha256` (the link was
    made, and the person removed the source's name).
A DIFFERENT inode now at the source path of a DONE file is a NEW FILE (H3): no line holds it or is matched by it,
and a call naming it checks it by its own batch. The SAME inode returned there stays with the original batch:
it is held and reported once at that source, not moved again; its line waits, with no claim of project filing.

     recorded          source       destination                               step            receipt line
  1  nothing, or an    here         absent; the checks pass                   move            moved [uid]
     intent; one name
  2  as 1              here         absent; a check fails                     none            refused: why
  2b an intent         here, with   absent: more names than the journaled    none; waits     refused: another name
                       extra names  initial count; location not established
  2c an intent         absent or    journaled inode with an extra name      none; waits     refused: another name
                       other inode  outside the two known operation paths
  2d moved             same inode   absent or another inode                 none; waits     moved, not filed:
                                                                                              returned to source
  3  an intent         here         one file; the checks pass                 unlink (C1)     moved [uid]
  4  an intent         here         one file; a check fails                   undo            refused: why
  4f an intent         here         one file, filed since by a step that      none; waits     refused: two names
                                    could not see the hold
  5  linking or        another      `ino` holding `sha256`, no companion      undo            refused: replaced since
     linked            file         (H1, C3; F7: never without an intent)
  6  not DONE          here         anything else                             none            refused: occupied
  7  DONE              any          holding `sha256`, not filed               file it         moved [uid], or moved,
                                                                                              not filed: why
  8  DONE              any          there, other bytes                        release; waits  moved, not filed: changed
 12  DONE              any          filed (companion, record, rows, edge)     none            moved [uid]
 12u DONE              any          missing/unestablished, `filed` recorded   none; waits     previous_uid,
                                                                                              location/filing unresolved
 12v DONE              any          located, but current filing unverified    none; waits     previous_uid,
                                                                                              filing unresolved
 11f DONE              any          absent; this project's index has a        none            moved [uid], where it is
                                    record whose file is `ino` holding                        now
                                    `sha256` (H4)
 11u DONE              any          absent; the index does not say where      release; waits  moved, not filed: where
                                                                                              it is now is unresolved
  9  not DONE          gone         there                                     none            refused: occupied
 10  not DONE          gone         absent                                    none            refused: neither
     a file that cannot be read                                               none; waits     as it is, with why

The line, from its rows:
- Nothing of it is DONE and a row cannot go on (2, 4, 5, 6, 9, 10): every link of the batch's own is undone, the line
  closes as abandoned with its folders, and nothing of it moved. A named batch is then checked afresh in the same call
  (its file may have changed, so it is brought as it is now); a confirmed one recomputes its token, so a changed file
  asks for a new preview.
- Otherwise a DONE file not yet recorded `moved` is recorded so, rows 4 and 5 are undone, and 1 and 3 run in order. A
  step that fails undoes its own link and is left with its reason; if nothing is DONE by then, the batch is abandoned
  as above, all or nothing up to the first move. Every row 7 file is then filed.
- The line closes when every file is currently verified filed (12, 11f) or left out with its reason recorded.
  A filing failure, a file that cannot be read, 2b, 2c, 2d, 4f, 8, 11u, 12u and 12v keep an already-open line open.
  The same pure outcome's pending flag governs this decision and its receipt; historical UID alone never closes it.
- While the line is open it holds the source of every file that is not DONE, and every destination it has not
  released (A); each step it holds a path from names the hold and the command that finishes the line.
- A call matches an open line (D) by the path of one of its files that is not DONE, or of a DONE file whose path
  holds no file now; or, once every file of the line is DONE (nothing of it can move again), by any of its paths. A
  path that holds a new file is checked as that new file, whichever way the line was matched.

THE WINDOWS: a crash between two records, what the retry reads, and what the person may have done before it.
  journal line | linking   nothing in the project: 1. A save by rename or an edit in place: 2, and afresh.
  linking | the link       as above.
  the link | linked        one file by two names: 3. The source saved by rename: 5 (H1), and the saved file afresh.
                           An edit in place: 4, and afresh. The link renamed in the inbox: 2b. The source's name
                           removed: DONE, 7.
  linked | unlinking       as the link | linked.
  unlinking | the unlink   one file by two names: 3. The source saved by rename: DONE, 7 (the old version is filed,
                           since the unlink may have happened; the saved file is a new file). An edit in place: 4. The
                           link renamed in the inbox: 2b.
  the unlink | moved       DONE (H2): 7. The destination edited, or saved by rename: 8. Renamed in the inbox: 11f once
                           an activation has filed it there, 11u until then. A new file at the source path: a new file.
  moved | filed            as the unlink | moved; or 12, when intake filed it before the crash.
  filed | the closing      12.

A line written before intents (no `steps: 2` in its opening: rounds 2 and 3) reads its step in flight from the disk as
they did: both names on one file are the batch's link; the source gone with the journaled bytes (or, recorded
`linked`, anything; or, before step records, the journaled inode) at the reserved name is a move; row 5 needs `linked`
(or, before step records, the journaled inode); and there is no row 2b. One written before the inode was recorded has
no `ino`: there "one file" is both names on one inode, and row 5 never applies."""


class Outcome:
    """What `finish` made of a line: its receipt lines, and `fresh` when it closed the line with nothing of it moved,
    so the caller checks the given paths afresh."""

    def __init__(self, lines, fresh=False):
        self.lines, self.fresh = lines, fresh


def finish(run, line, *, checked=False, given=None):
    """Finish one journal line by `TABLE`. `checked`: the caller (`execute`) has just made every check under the lock
    it holds; otherwise this takes the sync and the lock, and checks again."""
    given = given or {}
    if checked:
        return settle(run, line, True, given)
    reason = sync_reason(run)
    if reason:
        return Outcome(as_they_are(run, line, reason, given))
    with index_surfaces.index_write_lock(run.root):
        if index_surfaces.trusted_index_provenance_schema(run.root) != 3:
            return Outcome(as_they_are(run, line, "the Studio's current index is unavailable", given))
        return settle(run, line, False, given)


def settle(run, line, checked, given):
    from lib import held_paths
    with held_paths.own(line["id"]):  # A: the batch's own holds never stop its own steps; every other hold does
        try:
            return walk(run, line, checked, given)
        except Interrupted:
            raise
        except Exception as exc:  # noqa: BLE001 - C6: past the journal line every file is reported, as it is
            return Outcome(as_they_are(run, line, f"the batch stopped ({exc})", given))


#: The rows of a file that is DONE (TABLE 7, 8, 11f, 11u and 12).
MOVED = ("file", "filed", "followed", "changed", "gone", "returned")


def walk(run, line, checked, given):
    """`TABLE` for one line: each file's row, then the line's rule, its steps, its filing and its closing."""
    named = line["kind"] == "named"
    blocked = None
    if not checked:
        run.fresh()
        blocked = run.project_reason(moving=True)  # N3
    files = line["files"]
    rows = [run.row(line, entry, named, checked, blocked) for entry in files]
    if any(step in ("stuck", "unknown") for step, _ in rows):
        return Outcome(as_they_are(run, line, None, given, rows))
    committed = any(step in MOVED for step, _ in rows)
    if not committed and any(step in ("undo", "left") for step, _ in rows):
        return abandon(run, line, rows, given, fresh=True)
    for entry, (step, _) in zip(files, rows):  # DONE by an announced act whose completion was never recorded
        if step in MOVED and not line.state(entry["source"])["moved"]:
            run.log_step(line, entry, "moved")
    for index, (entry, (step, why)) in enumerate(zip(files, rows)):
        if step == "undo":
            next_step, detail = ("left", why) if run.undo(line, entry) else ("stuck", why + BOTH_NAMES)
            rows[index] = rows[index].evolve(step=next_step, detail=detail)
        elif step in ("move", "unlink"):
            done, why = run.move(line, entry) if step == "move" else run.unlink(line, entry)
            if done == "linked":  # S1: the unlink failed, so the link is undone, at any count of moves so far
                done, why = ("left", why) if run.undo(line, entry) else ("stuck", why + BOTH_NAMES)
            if done == "moved":
                committed, done = True, "file"
                if step == "move":
                    fault("after-move")
            elif not committed:  # all or nothing up to the first move
                rows[index] = rows[index].evolve(step=done, detail=why)
                return abandon(run, line, rows, given, fresh=False, why=why)
            rows[index] = rows[index].evolve(step=done, detail=why, moved=done == "file",
                                            place=entry["destination"] if done == "file" else None,
                                            location="destination" if done == "file" else "unresolved")
    to_file = [entry for entry, (step, _) in zip(files, rows) if step == "file"]
    filed_states, unfiled = file_batch(run, line, to_file)
    for index, (entry, observed) in enumerate(zip(files, rows)):
        step, why = observed
        if step == "file":
            rows[index] = filed_states[entry["source"]].evolve(command=observed.command,
                                                             source_new=observed.source_new,
                                                             observed_registrations=observed.observed_registrations)
        elif step == "filed" and observed.uid and not line.state(entry["source"])["filed"]:
            run.log_step(line, entry, "filed", uid=why)  # filed since (row 12): by the activation, or before a crash
        elif step in ("changed", "gone") and not line.state(entry["source"])["released"]:
            run.log_step(line, entry, "released")  # C, H4: its hold ends, so the next activation files it where it is
    # Action producers refresh this fact after their writes, before the pure receipt projection.
    for index, (entry, observed) in enumerate(zip(files, rows)):
        if observed.moved:
            rows[index] = observed.evolve(source_new=os.path.lexists(run.root / entry["source"])
                                         and not belongs(run.root, line, entry),
                                         previous_uid=line.state(entry["source"])["filed"])
        if observed.intake_route and not line.state(entry["source"])["released"]:
            run.log_step(line, entry, "released")  # hand off only this destination to existing ordinary intake
    waiting = any(receipt_outcome(observed).pending for observed in rows)
    closes = not unfiled and not waiting
    if closes:  # an error closing it is `settle`'s to report (C6): every file as it is, and the line still open
        left = [dict(source=entry["source"], reason=why) for entry, (step, why) in zip(files, rows) if step == "left"]
        run.close(line["id"], **({"left": left} if left else {}))
        run.remove_folders(line)
        if to_file:
            board(run)
    return Outcome([with_given(receipt_outcome(observed, closed_left=closes).line, given) for observed in rows])


BOTH_NAMES = "; it has both names now, and the same command finishes it once its folders are writable"
#: TABLE row 4, filed since: a step that did not see the hold filed the batch's link while both names stood.
FILED_WHILE_BOTH = ("; both its names stand on one file and its destination has been filed since; nothing is "
                    "touched, and its recovery line stays open while those names remain")
#: TABLE row 8 and row 11: a file the batch moved, as it is now.
REGISTRATION_RECOVERY = (". Run the next project activation, then this bring command. If a partial first filing "
                         "only repairs registration/index membership and the content hash remains stale, run one "
                         "more project activation, then this command; that activation refreshes the current "
                         "registration. Resolve any specific repair or deferral it reports before retrying")
CHANGED = ("it has changed at its destination since the recorded move; filing the current bytes is unresolved "
           "and its hold is released" + REGISTRATION_RECOVERY)
#: TABLE row 11u (H4, AC9): a file the batch moved, gone from its destination, which this project's index does not
#: place. The line stays open, and the same command reports it once an activation has filed it where it is.
UNRESOLVED = ("the recorded move is historical; the journaled destination has no current registration. "
              "Registrations elsewhere cannot establish that destination's filing or the moved file's identity. "
              "Keep the existing files intact; this command cannot resolve the missing evidence")
#: TABLE row 2b: the batch's link, renamed or moved in the project since, so the file has two names.
RENAMED_LINK = ("the file has another name whose location this journal cannot establish; nothing is touched or "
                "filed, and the recovery line stays open")
EXTRA_NAMES = ("the file still has another name whose location this operation has not established; no additional "
               "action was taken. Preserve existing files while resolving that additional name before retrying")
RETURNED = ("the same file was returned to its source; it is left there, not brought again. Its project filing "
            "is unresolved; the recovery line stays open")
#: H3: said of a DONE file's line when its old path holds a file now.
NEW_AT_SOURCE = "moved from this path earlier; the file at this path now is another one"
AGAIN = "; run the same command again to finish it"
#: Said of a file a closed line left out, by the line's kind.
LEFT_OUT = {"named": "; this batch is closed with it left out, so the same command checks it afresh",
            "confirmed": "; this batch is closed with it left out: preview it again to bring it"}


def abandon(run, line, rows, given, *, fresh, why=None):
    """Nothing of the batch has moved: every link of its own is undone, and the line is closed with its folders. With
    `fresh`, the caller checks the paths afresh; otherwise every file is refused with `why`, nothing of it moved."""
    stuck = [entry for entry in line["files"] if not run.undo(line, entry)]
    if stuck:
        said = [rows[index][1] or why or "it could not be put back" for index in range(len(line["files"]))]
        return Outcome(as_they_are(run, line, None, given, [
            rows[index].evolve(step="stuck", detail=said[index] + ("" if BOTH_NAMES in said[index] else BOTH_NAMES))
            if entry in stuck else rows[index] for index, entry in enumerate(line["files"])]))
    reasons = sorted({reason for _, reason in rows if reason} | ({why} if why else set()))
    try:
        run.close(line["id"], abandoned=True, reason="; ".join(reasons))
    except Exception as exc:  # noqa: BLE001 - nothing moved; the line stays open and the same command closes it
        return Outcome(refuse_all(line["files"], f"its batch could not be closed ({exc}); nothing moved", given))
    run.remove_folders(line)
    if fresh:
        return Outcome([with_given(receipt_outcome(observed.evolve(step="left", operation_open=False,
                            detail=observed.detail or "not moved: another file in this batch was refused")).line, given)
                        for observed in rows], fresh=True)
    return Outcome(refuse_all(line["files"], why + "; nothing moved", given))


def as_they_are(run, line, why, given, rows=None):
    """Project the same classified facts as finish, without rewriting a line or rediscovering filing/location."""
    if rows is None:
        from lib import held_paths
        with held_paths.own(line["id"]):
            rows = [run.row(line, entry, line["kind"] == "named", False, None) for entry in line["files"]]
    return [with_given(receipt_outcome(observed, stop=why).line, given) for observed in rows]


def file_batch(run, line, entries):
    """Unchanged intake action; return verified action results as observations, not a separate receipt dialect."""
    if not entries:
        return {}, False
    only = {run.root / entry["destination"] for entry in entries}
    excluded, failure, notes = {}, None, []
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            project_inbox.file_project(run.root, run.home, run.actor_uid, run.slug, None, only=only,
                                       excluded=excluded, notes=notes, checks=getattr(run, "checks", None))
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - every moved file is still reported, and the line stays open
        failure = str(exc) or type(exc).__name__
    fault("filed-unrecorded")
    out, unfiled = {}, False
    for entry in entries:
        evidence = {}
        uid = filed(run, entry["destination"], entry=entry, prior_uid=line.state(entry["source"])["filed"],
                    evidence=evidence)  # C6
        said = tuple(text for text in notes if uid and f"({uid})" in text)
        if uid and failure is None:
            run.log_step(line, entry, "filed", uid=uid)
            out[entry["source"]] = FileState(entry["source"], entry["destination"], line["kind"],
                                            step="filed", detail=uid, moved=True, uid=uid, filing="verified",
                                            place=entry["destination"], location="destination", operation_open=line.open,
                                            intake_lines=said, content_changed=evidence.get("content_changed", False),
                                            physical_changed=evidence.get("physical_changed", False),
                                            continuity=evidence.get("continuity", "not established"))
        elif uid:
            unfiled = True  # filing verifies, but the enclosing action did not finish cleanly
            out[entry["source"]] = FileState(entry["source"], entry["destination"], line["kind"],
                                            step="filed", detail=uid, moved=True, uid=uid, filing="verified",
                                            place=entry["destination"], location="destination", operation_open=line.open,
                                            operation_failure=failure, intake_lines=said,
                                            content_changed=evidence.get("content_changed", False),
                                            physical_changed=evidence.get("physical_changed", False),
                                            continuity=evidence.get("continuity", "not established"))
        else:
            unfiled = True
            why = evidence.get("issue") or excluded.get(run.root / entry["destination"]) or failure or "intake did not file it"
            out[entry["source"]] = FileState(entry["source"], entry["destination"], line["kind"],
                                            step="file", detail=why, moved=True, place=entry["destination"],
                                            location="destination", operation_open=line.open,
                                            intake_route="ordinary" if failure is None and not evidence.get("issue") else "",
                                            identity_issue=evidence.get("issue"))
    return {source: revision_observation(run, observed) for source, observed in out.items()}, unfiled


def board(run):
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            _tool("81e168d6").render_local_board(run.root, run.project)
    except Exception as exc:  # noqa: BLE001 - the board is derived; a filing never fails on it
        print(f"[WARN] project board: {exc}", file=sys.stderr)


def physical_entry(run, path, entry):
    """Current physical continuity, independent of old device numbers across a project remount (F6)."""
    return (entry is not None and "ino" in entry and plain(path)
            and os.lstat(path).st_ino == entry["ino"]
            and os.lstat(path).st_dev == os.stat(run.home).st_dev)


def filed(run, target, *, entry=None, prior_uid=None, evidence=None):
    """Verify CURRENT registration at this path, not historical physical identity.

    The stored content must verify regardless of inode. Other locations never replace this path's registration;
    the classifier reports those observations separately. Continuity is evidence, never a filing condition.
    """
    import sqlite3
    from lib import governed_path
    evidence = {} if evidence is None else evidence
    path = run.root / target
    if not plain(path):
        return None
    companion = pair_move.sidecar(run.root / target)
    carried = front(companion)
    uid = str(carried.get("uid") or "")
    if not uid:
        return None
    record = governed_path.resolve_governed_path(uid, run.root)
    meta = front(record) if record else {}
    if (str(meta.get("uid")) != uid or carried.get("original_path") != target
            or meta.get("original_path") != target or run.project not in pair_move.memberships(meta)):
        return None
    index = index_surfaces.read_jsonl_strict(run.root / "vault" / index_surfaces.CURRENT_INDEX_NAME)
    rows = [row for row in index if str(row.get("uid")) == uid]
    if len(rows) != 1 or run.project not in (rows[0].get("member_of") or []):
        return None
    claims = [row for row in index if row.get("type") == "external-artifact" and row.get("original_path") == target]
    if len(claims) != 1 or str(claims[0].get("uid")) != uid:
        evidence["issue"] = ("no registered identity claims the destination" if not claims else
                             "the registered identity at the destination is not unique")
        return None
    with sqlite3.connect((run.root / "vault/00-index.sqlite").as_uri() + "?mode=ro", uri=True) as db:
        edge = db.execute("SELECT COUNT(*) FROM edges WHERE src_uid=? AND dst_uid=? AND rel='member_of'",
                          (uid, run.project)).fetchone()[0]
    if edge != 1:
        return None
    current_hash = digest(path)
    same_physical = physical_entry(run, path, entry)
    # Stable Office identifiers establish a document ID, not agreement of current bytes. Legacy registrations
    # without a comparable content digest must use ordinary source refresh before they can verify here.
    byte_hash = meta.get("content_sha256") or (meta.get("source_hash") if meta.get("hash_function") == "sha256" else None)
    carried_hash = carried.get("content_sha256") or (carried.get("source_hash") if carried.get("hash_function") == "sha256" else None)
    if not byte_hash or byte_hash != carried_hash or current_hash != byte_hash:
        evidence["issue"] = "current bytes are unverified; the companion and record need a matching current content digest"
        return None
    method = meta.get("hash_function")
    if (not isinstance(meta.get("source_hash"), str) or not method
            or carried.get("source_hash") != meta.get("source_hash") or carried.get("hash_function") != method):
        evidence["issue"] = "current companion and record content identity do not agree"
        return None
    actual, used = run.walker.compute_hash(path, filename=meta.get("source_filename") if method == "stable-id" else None,
                                         hash_function=method)
    if actual != meta["source_hash"] or used != method:
        evidence["issue"] = "the current bytes are not verified by the registered content metadata"
        return None
    evidence["content_changed"] = bool(entry is not None and current_hash != entry["sha256"])
    evidence["physical_changed"] = bool(entry is not None and "ino" in entry and not same_physical)
    evidence["continuity"] = ("established" if same_physical and not evidence["content_changed"]
                              and entry.get("dev") == os.lstat(path).st_dev else "not established")
    return uid
