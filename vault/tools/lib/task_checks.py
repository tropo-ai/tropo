"""task_checks — a task's Verification criteria, read at close, and the review that checked them.

v1.106 item 9 (brief f01596a5e382), built for talos-t137 on Argus A229's rulings
(evt_b51c083be28ac6fe_00004185 and _00004187). tropo-close-task.py is the one caller.

WHAT IT READS. The task's own `## Verification` section. Each top-level bullet is one criterion,
with an optional `command:`, `agent:` or `person:` prefix naming who or what checks it. Prose, or
bullets mixed with prose, is ONE criterion, kept verbatim. The `**Verification method:**` line and
the capsule template's own placeholder lines are left out. Nothing is executed (L4).

WHAT PROVES A CHECK. A receipt file the checker writes (JSON): the task uid, the criteria digest,
the review round, the checker, how they were dispatched, what they looked at (each file with its
sha256, each commit with its full id) and one verdict per criterion: pass, not_yet or
not_applicable, with evidence and reason. Only a traceable, independent party with bound evidence
produces a pass (L3):

  traceable    this exact receipt (its sha256) was recorded through
               `tropo-close-task.py <uid> --record-verdicts FILE --as <checker>`, as a message
               under the checker's name, before the close, and NOT from the closing harness
               session (the record carries a hash of the session id lib/tool_log reads). That
               is all it proves. The Studio does not authenticate names: anyone on the clone can
               record under any agent's name, so a pass means "recorded under <name>", and a
               record made in another session, or where either session id was not observable,
               still counts. The checks record says which.
  independent  the checker resolves, by every spelling (slug, `<slug>-anything`, party uid,
               principal uid, agent entry uids), to none of the doers: the closer, owner,
               assigned_to, every accepted_by acceptor and processor, the implied acceptor of
               this very close included (L2). The requester is not a doer. A doer who resolves
               to nobody leaves independence unprovable, so nothing passes.
  bound        every looked_at file still hashes as the receipt says, every commit still
               resolves to the id it gave, and the criteria digest and round are today's (L1, L6).

A delegated review (a cold session someone dispatched) is kept as reported and recorded unchecked,
naming the missing proof: nothing this Studio can read shows a cold dispatch with restricted
inputs. A gap the delegated reviewer reported stays visible beside it. An unobservable dispatch is
never recorded as a failed result.

A `person:` criterion is checked by a person, who cannot run the tool (L5). It needs everything
any other line needs (a traced, independent, bound party review), and more: its verdict names the
person (a human principal who is not a doer), quotes their words, and names the event they were
recorded in. That event must come from a party who is not a doer, name the person by one of their
spellings, and hold the words, each on word boundaries. It proves the words were recorded, not
that the person said them.

KNOWN LIMIT: the review round counts this tool's own closes. A close by hand and a reopen by hand
do not move it, so a receipt from before them still matches the round; the criteria digest and the
result binding still catch a change to either.

Missing proof is `unchecked`; nothing here blocks a close. Criterion and reason text stay in the
task record and never go on the bus: the close event's headline carries counts and the checker.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

VERDICTS = ("pass", "not_yet", "not_applicable")
UNCHECKED = "unchecked"
REVIEW_KINDS = ("party", "delegated")
METHODS = ("command", "agent", "person")
#: The message type the checker's record is sent as: a registered type, so recording a review
#: needs no change to the locked events capsule.
REVIEW_MESSAGE = "tropo.message.sent"
#: The data key that marks a message as a recorded review receipt.
REVIEW_KEY = "review_receipt"

_HEADING = re.compile(r"^## Verification\s*$")
#: A heading that looks like the criteria and is not the exact one: named, never read.
_NEAR = re.compile(r"^#{1,6}\s+.*(?:verification|acceptance criteria)", re.I)
_BULLET = re.compile(r"^(?:[-*+]|\d+[.)])\s+(.*)$")
_PREFIX = re.compile(r"^(command|agent|person):\s*")
_RULE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})\s*$")
#: An HTML comment on a line of its own, however many lines it runs. The mint template fills the section with these;
#: a comment inside a criterion's own line is part of the criterion.
_OWN_LINE_COMMENT = re.compile(r"(?ms)^[ \t]*<!--(?:(?!-->).)*-->[ \t]*$")
#: The capsule's own body template (tropo-task.capsule.md, Body shape): never a criterion.
_TEMPLATE_LINES = ("How to know the task is done. Acceptance criteria the verifier checks.",
                   "*(If not cold-boot, state the reason here.)*")
DELEGATED_PROOF = ("delegated review: no record this Studio can read shows a cold dispatch with "
                   "restricted inputs (a sub-agent's reads are not observed), so its findings are "
                   "kept as reported and not counted")


class ReceiptUnreadable(Exception):
    """The --verdicts file is missing or cannot be read as JSON: a bad argument."""


# ── the criteria ─────────────────────────────────────────────────────────────

def _section_lines(body: str):
    """The lines of the first `## Verification` section, or None when there is none."""
    lines = body.split("\n")
    for index, line in enumerate(lines):
        if _HEADING.match(line):
            out = []
            for following in lines[index + 1:]:
                if following.startswith("## ") or following.startswith("# "):
                    break
                out.append(following)
            return out
    return None


def read_criteria(body: str) -> dict:
    """{kind, criteria: [{n, method, text}], digest, why}. kind is list (one per top-level
    bullet), block (prose or a mix, one criterion verbatim), empty, placeholder or none."""
    lines = _section_lines(body)
    if lines is None:
        near = [line.strip() for line in body.split("\n") if _NEAR.match(line)]
        return _criteria("none", [], "the task has no ## Verification section" + (
            f" (it has {', '.join(repr(h) for h in near[:3])}, which is not read)" if near else ""))
    written = "\n".join(lines)
    kept = [line for line in _OWN_LINE_COMMENT.sub("", written).split("\n")
            if not line.startswith("**Verification method:**") and line.strip() not in _TEMPLATE_LINES]
    content = [line for line in kept if line.strip() and not _RULE.match(line)]
    if not content:
        placeholder = (any(line.strip() in _TEMPLATE_LINES for line in lines)
                       or bool(_OWN_LINE_COMMENT.search(written)))
        return _criteria("placeholder" if placeholder else "empty", [],
                         "the ## Verification section holds only the capsule's template"
                         if placeholder else "the ## Verification section is empty")
    bullets, prose, current = [], False, None
    for line in kept:
        match = _BULLET.match(line)
        if match:
            current = [match.group(1)]
            bullets.append(current)
        elif not line.strip() or _RULE.match(line):
            if current is not None:
                current.append(line)
        elif line[:1].isspace() and current is not None:
            current.append(line)
        else:
            prose = True
    if prose or not bullets:
        text = "\n".join(kept).strip("\n")
        return _criteria("block", [{"n": 1, "method": "block", "text": text}], None)
    criteria = []
    for number, chunk in enumerate(bullets, 1):
        while chunk and (not chunk[-1].strip() or _RULE.match(chunk[-1])):
            chunk.pop()
        text = "\n".join(chunk)
        prefix = _PREFIX.match(text)
        criteria.append({"n": number, "method": prefix.group(1) if prefix else "unmarked",
                         "text": text})
    return _criteria("list", criteria, None)


def _criteria(kind: str, criteria: list, why) -> dict:
    payload = json.dumps({"kind": kind, "criteria": [[c["method"], c["text"]] for c in criteria]},
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {"kind": kind, "criteria": criteria, "why": why,
            "digest": hashlib.sha256(payload.encode("utf-8")).hexdigest()}


# ── the receipt ──────────────────────────────────────────────────────────────

def load_receipt(path: str):
    """(receipt, sha256 of its bytes). ReceiptUnreadable when missing or not JSON."""
    try:
        raw = Path(path).read_bytes()
        receipt = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ReceiptUnreadable(f"the receipt {path!r} cannot be read ({type(exc).__name__}: {exc})")
    return receipt, hashlib.sha256(raw).hexdigest()


def skeleton(uid: str, crit: dict, round_now: int) -> dict:
    """The receipt a checker fills in, as --show-criteria prints it."""
    verdicts = []
    for c in crit["criteria"]:
        line = {"n": c["n"], "verdict": "pass | not_yet | not_applicable",
                "evidence": "<what you saw>", "reason": "<why>"}
        if c["method"] == "person":
            line.update(person="<the person's principal uid>", words="<their words, verbatim>",
                        said_in="<the event id their words are recorded in>")
        verdicts.append(line)
    return {"task": uid, "criteria_digest": crit["digest"], "round": round_now,
            "checker": "<your agent slug>", "review": "party | delegated",
            "dispatch": "<who asked you, and how>",
            "looked_at": [{"ref": "<path or uid>", "sha256": "<its sha256>"},
                          {"ref": "<commit>", "commit": "<its full id>"}],
            "verdicts": verdicts}


def counts_of(verdicts) -> dict:
    out = {key: 0 for key in VERDICTS}
    for line in verdicts if isinstance(verdicts, list) else []:
        if isinstance(line, dict) and line.get("verdict") in out:
            out[line["verdict"]] += 1
    return out


def binding_problems(receipt, uid: str, crit: dict, round_now: int) -> list:
    """What ties the receipt to this task, these criteria and this round, and what does not."""
    if not isinstance(receipt, dict):
        return ["the receipt is not a JSON object"]
    problems = []
    if receipt.get("task") != uid:
        problems.append(f"the receipt is for task {receipt.get('task')!r}, not {uid}")
    if receipt.get("criteria_digest") != crit["digest"]:
        problems.append(f"the criteria changed since the review (receipt digest "
                        f"{str(receipt.get('criteria_digest'))[:16]}, now {crit['digest'][:16]})")
    got = receipt.get("round")
    if isinstance(got, bool) or got != round_now:
        problems.append(f"the review was for round {got!r} and this close is round {round_now}"
                        + (" (the task was reopened since)" if isinstance(got, int)
                           and not isinstance(got, bool) and got < round_now else ""))
    verdicts = receipt.get("verdicts")
    if not isinstance(verdicts, list):
        problems.append("the receipt carries no list of verdicts")
        return problems
    numbers = [line.get("n") if isinstance(line, dict) else None for line in verdicts]
    known = {c["n"] for c in crit["criteria"]}
    stray = [n for n in numbers if n not in known]
    if stray:
        problems.append(f"the receipt gives verdicts for criteria this task does not have: {stray}")
    doubled = sorted({n for n in numbers if n in known and numbers.count(n) > 1})
    if doubled:
        problems.append(f"the receipt gives two verdicts for criteria {doubled}")
    return problems


# ── the result it looked at ──────────────────────────────────────────────────

def _ref_path(studio: Path, ref: str, governed_path):
    try:
        candidate = (studio / ref).resolve()
        if candidate.is_file() and candidate.is_relative_to(studio.resolve()):
            return candidate
    except (OSError, ValueError):
        pass
    try:
        return governed_path.resolve_governed_path(ref, studio)
    except Exception:  # noqa: BLE001 - not a governed uid either: unbound
        return None


def result_binding(studio: Path, looked_at, governed_path):
    """(result sha256 or None, problems): every looked_at file hashes as the receipt says now,
    and every commit resolves to the id it gave."""
    if not isinstance(looked_at, list) or not looked_at:
        return None, ["no bound evidence: the receipt's looked_at names nothing with a hash"]
    problems = []
    for item in looked_at:
        ref = item.get("ref") if isinstance(item, dict) else None
        if not isinstance(ref, str) or not ref:
            problems.append("a looked_at entry names no ref")
            continue
        if item.get("commit"):
            done = subprocess.run(["git", "-C", str(studio), "rev-parse", "--verify", "--quiet",
                                   f"{ref}^{{commit}}"], capture_output=True, text=True)
            full = done.stdout.strip() if done.returncode == 0 else ""
            if not full:
                problems.append(f"looked_at {ref!r} resolves to no commit here")
            elif full != str(item["commit"]).lower():
                problems.append(f"looked_at {ref!r} is commit {full[:12]} now, not "
                                f"{str(item['commit'])[:12]}")
        elif item.get("sha256"):
            path = _ref_path(studio, ref, governed_path)
            if path is None:
                problems.append(f"looked_at {ref!r} resolves to no file here")
                continue
            now = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            if now != str(item["sha256"]).lower():
                problems.append(f"the result changed since the review: {ref} hashes "
                                f"{now[:12]} now, {str(item['sha256'])[:12]} in the receipt")
        else:
            problems.append(f"looked_at {ref!r} carries no sha256 or commit")
    canonical = json.dumps(looked_at, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest(), problems


# ── who is who ───────────────────────────────────────────────────────────────

_GENERATION = re.compile(r"([a-z][a-z0-9_.-]*?)-[a-z]\d+")


class People:
    """Every spelling of a party this Studio can resolve, read once: agent entries (slug, entry
    uid, party uid, agent-root uid) and active principals (uid, name, slug, aliases).

    `door` is the emit door's own resolver (name -> party uid or None). It also knows spellings the
    records do not carry (the agent registry's names), and it is what accepts a `--as`, so a second
    spelling of a doer is the doer."""

    def __init__(self, studio: Path, load_fm, is_active_principal, door=None):
        self.door = door
        self.groups = []      # [(kind, set of lower-cased spellings, {'slug','party','principal'})]
        for path in sorted((studio / "vault" / "agents").glob("*.md")):
            fm = load_fm(path) or {}
            slug = str(fm.get("agent") or "").strip().lower()
            if not slug:
                continue
            spellings = {slug} | {str(fm.get(key)).lower() for key in ("uid", "party_uid", "agent_root_uid")
                                  if fm.get(key)}
            self.groups.append(("agent", spellings, {"slug": slug, "party": fm.get("party_uid")}))
        for path in sorted((studio / "vault" / "files").glob("*.md")):
            try:
                head = path.read_text(encoding="utf-8", errors="replace")[:500]
            except OSError:
                continue
            if "principal" not in head:
                continue
            fm = load_fm(path)
            if not is_active_principal(fm):
                continue
            uid = str(fm.get("uid") or path.stem).lower()
            spellings = {uid} | {str(fm.get(key)).lower() for key in ("name", "slug") if fm.get(key)}
            spellings |= {str(alias).lower() for alias in fm.get("slug_aliases") or []}
            self.groups.append(("principal", spellings,
                                {"principal": uid, "class": fm.get("principal_class")}))

    def identities(self, name) -> set:
        """Every spelling `name` is known by: itself, its base slug, every spelling of each agent
        entry or principal that shares one of them, and the party the emit door gives any of
        them, followed to a fixed point."""
        written = str(name or "").strip()
        name = written.lower()
        if not name:
            return set()
        found = {name}
        generation = _GENERATION.fullmatch(name)
        if generation:
            found.add(generation.group(1))
        # `<known slug>-anything` (talos-phase1b, metis-g39) is that slug.
        found |= {slug for slug in self.slugs() if name.startswith(slug + "-")}
        while True:
            before = len(found)
            for _kind, spellings, _info in self.groups:
                if spellings & found:
                    found |= spellings
            if self.door:
                for spelling in {written, *found}:
                    party = self.door(spelling)
                    if party:
                        found.add(str(party).lower())
            if len(found) == before:
                return found

    def slugs(self) -> set:
        return {info["slug"] for kind, _spellings, info in self.groups if kind == "agent"}

    def known(self, name) -> bool:
        """Whether `name` resolves to any agent entry or principal of this Studio, or at the emit door."""
        found = self.identities(name)
        return (any(spellings & found for _kind, spellings, _info in self.groups)
                or bool(self.door and self.door(str(name).strip())))

    def human(self, name):
        """The uid of the active human principal `name` names, or None."""
        found = self.identities(name)
        for kind, spellings, info in self.groups:
            if kind == "principal" and spellings & found and info.get("class") == "human":
                return info["principal"]
        return None

    def slug_of_party(self, party):
        for kind, _spellings, info in self.groups:
            if kind == "agent" and party and str(info.get("party") or "").lower() == str(party).lower():
                return info["slug"]
        return None


def doers(front: dict, closer: str) -> list:
    """(role, name) for everyone who did the work (L2): the closer, the owner, assigned_to, every
    accepted_by acceptor and every processor. `front` is the record as this close writes it, so
    the implied acceptor and a materialized owner are in it. Never the requester."""
    out = [("closer", closer)]
    if front.get("owner"):
        out.append(("owner", str(front["owner"])))
    for key in ("assigned_to", "processor"):
        value = front.get(key)
        for name in value if isinstance(value, list) else [value] if value else []:
            if isinstance(name, (str, int)):
                out.append((key, str(name)))
    rows = front.get("accepted_by")
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("accepted_by_uid"):
            out.append(("accepted_by", str(row["accepted_by_uid"])))
    return out


def same_as_doer(people: People, name, doer_list: list):
    """(role, doer name) of the first doer `name` resolves to, or None."""
    mine = people.identities(name)
    for role, doer in doer_list:
        if mine & people.identities(doer):
            return role, doer
    return None


# ── the bus ──────────────────────────────────────────────────────────────────

def read_bus(studio: Path, event_identity):
    """(every event that parses, None) or (None, why the bus cannot be read)."""
    events = []
    try:
        for source, raw in event_identity.iter_raw_event_lines(studio):
            try:
                events.append(event_identity.strict_event_json(raw, source_path=source))
            except Exception as exc:  # noqa: BLE001 - one bad line makes absence unprovable
                return None, f"{source} holds a line that does not parse ({exc})"
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"an event file will not read ({exc})"
    return events, None


def recorded_review(events, uid: str, receipt_sha: str, checker_party):
    """(the checker's message recording this receipt, None) or (None, what is missing)."""
    mine = []
    for event in events:
        data = event.get("data") if isinstance(event, dict) else None
        if (not isinstance(data, dict) or event.get("type") != REVIEW_MESSAGE
                or data.get("work") != uid or not isinstance(data.get(REVIEW_KEY), dict)):
            continue
        mine.append(event)
        if (data[REVIEW_KEY].get("receipt_sha256") == receipt_sha
                and str(event.get("source_uid") or "").lower() == str(checker_party).lower()):
            return event, None
    same = [e for e in mine if e["data"][REVIEW_KEY].get("receipt_sha256") == receipt_sha]
    if same:
        return None, ("this receipt was recorded by another party, not the checker it names "
                      f"({same[0].get('source')})")
    if any(str(e.get("source_uid") or "").lower() == str(checker_party).lower() for e in mine):
        return None, ("the receipt changed after the checker recorded it (no recorded review "
                      "carries this file's sha256)")
    return None, ("the checker never recorded this receipt (run tropo-close-task.py <uid> "
                  "--record-verdicts FILE --as <checker> before the close)")


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _on_boundaries(needle: str, haystack) -> bool:
    """Whether `needle` occurs in any string of `haystack` as whole words (case-insensitive)."""
    pattern = re.compile(r"(?<!\w)" + re.escape(needle.strip()) + r"(?!\w)", re.I)
    return any(pattern.search(text) for text in _strings(haystack))


def person_problems(line: dict, people: People, doer_list: list, events, bus_why, uid: str) -> list:
    """What a `person:` verdict lacks (L5), beyond what every line needs: a human principal who
    is not a doer, their words, and the event those words are recorded in, which comes from a
    party who is not a doer, is about this task, names the person, and holds the words, on word
    boundaries."""
    problems = []
    person, words, said_in = line.get("person"), line.get("words"), line.get("said_in")
    principal = people.human(person) if person else None
    if principal is None:
        problems.append(f"the person {person!r} resolves to no human principal")
    else:
        doer = same_as_doer(people, person, doer_list)
        if doer:
            problems.append(f"the person {person!r} is the {doer[0]} ({doer[1]}), who did the work")
    if not isinstance(words, str) or not words.strip():
        problems.append("no words of theirs are quoted")
    elif not said_in:
        problems.append("the quoted words name no event they were recorded in (said_in)")
    elif events is None:
        problems.append(f"the bus could not be read to find {said_in} ({bus_why})")
    else:
        event = next((e for e in events if said_in in (e.get("event_uid"), e.get("id"))), None)
        if event is None:
            problems.append(f"the event {said_in} is not on the bus")
        else:
            data = event.get("data")
            sender = event.get("source_uid")           # the party the emit door resolved
            doer = same_as_doer(people, sender, doer_list) if sender else None
            if not sender:
                problems.append(f"{said_in} names no sender")
            elif doer:
                problems.append(f"{said_in} was sent by the {doer[0]} ({doer[1]}), who did the work")
            spellings = people.identities(person) if person else set()
            if not any(_on_boundaries(spelling, data) for spelling in spellings):
                problems.append(f"{said_in} does not name the person {person!r}")
            if not _on_boundaries(words, data):
                problems.append(f"the quoted words do not appear in {said_in}")
            if not ((isinstance(data, dict) and data.get("work") == uid) or _on_boundaries(uid, data)):
                problems.append(f"{said_in} is not about task {uid}: words said about something else "
                                f"do not approve this")
    return problems


# ── the evaluation ───────────────────────────────────────────────────────────

def evaluate(*, studio: Path, uid: str, crit: dict, round_now: int, resolution: str, note,
             receipt, receipt_sha, doer_list: list, people_factory, door_party, governed_path,
             event_identity, closing_session=None) -> dict:
    """What the close records about its criteria: {checks, verdicts, check_gaps, warnings,
    headline_part}. Never raises on a defect in the receipt: each is a reason a line is
    unchecked."""
    criteria = crit["criteria"]
    checks = {"outcome": None, "criteria_kind": crit["kind"], "criteria_digest": crit["digest"],
              "round": round_now, "review": None, "checker": None, "checker_party": None,
              "dispatch": None, "receipt_sha256": receipt_sha, "result_sha256": None,
              "recorded_in": None, "trace": None, "session": None, "missing_proof": [],
              "counts": {key: 0 for key in VERDICTS + (UNCHECKED,)}}
    result = {"checks": checks, "verdicts": [], "check_gaps": [], "warnings": [],
              "headline_part": ""}

    if resolution != "done":                       # L7: no verdicts asked
        reason = note if note else f"the task was closed {resolution}"
        result["verdicts"] = [{"n": c["n"], "verdict": "not_applicable", "reason": reason}
                              for c in criteria]
        checks["outcome"] = "not_applicable"
        checks["counts"]["not_applicable"] = len(criteria)
        return result
    if not criteria:
        checks["outcome"] = "no_criteria"
        checks["missing_proof"] = [crit["why"]]
        result["check_gaps"] = [f"no criterion was checked: {crit['why']}"]
        result["warnings"] = [f"checks: no criterion was checked, because {crit['why']}; the close "
                              f"records no pass"]
        return result

    common, line_only = [], []        # reasons for every line; for every line with a verdict
    by_number = {}
    people = events = bus_why = None
    if receipt is None:
        common.append("no review receipt was given (--verdicts)")
    else:
        common.extend(binding_problems(receipt, uid, crit, round_now))
        if isinstance(receipt, dict):
            if isinstance(receipt.get("verdicts"), list):
                for line in receipt["verdicts"]:
                    if isinstance(line, dict) and line.get("n") not in by_number:
                        by_number[line.get("n")] = line
            checks["dispatch"] = receipt.get("dispatch")
            checks["checker"] = receipt.get("checker")
            review = receipt.get("review")
            checks["review"] = review if review in REVIEW_KINDS else None
            checks["result_sha256"], unbound = result_binding(studio, receipt.get("looked_at"),
                                                              governed_path)
            line_only.extend(unbound)
            people = people_factory()
            events, bus_why = read_bus(studio, event_identity)
            line_only.extend(_checker_problems(receipt, uid, receipt_sha, people, doer_list,
                                               door_party, events, bus_why, checks,
                                               closing_session))
    digest_ok = isinstance(receipt, dict) and receipt.get("criteria_digest") == crit["digest"]

    for c in criteria:
        given = by_number.get(c["n"]) if digest_ok else None
        reported = given.get("verdict") if isinstance(given, dict) else None
        problems = list(common)
        if receipt is not None and given is None and not common:
            problems.append(f"the receipt gives no verdict for criterion {c['n']}")
        if isinstance(given, dict):
            if reported not in VERDICTS:
                problems.append(f"the verdict {reported!r} is not one of {', '.join(VERDICTS)}")
            elif reported == "pass" and not str(given.get("evidence") or "").strip():
                problems.append("a pass with no evidence")
            elif reported == "not_applicable" and not str(given.get("reason") or "").strip():
                problems.append("not_applicable with no reason")
            problems.extend(line_only)
            if c["method"] == "person":
                problems.extend(person_problems(given, people, doer_list, events, bus_why, uid))
        line = {"n": c["n"], "verdict": UNCHECKED if problems else reported}
        if reported is not None:
            line["reported"] = reported
        if isinstance(given, dict):
            for key in ("evidence", "reason", "person", "words", "said_in"):
                if given.get(key):
                    line[key] = given[key]
        if problems:
            line["why"] = "; ".join(dict.fromkeys(problems))
        result["verdicts"].append(line)
        checks["counts"][line["verdict"]] += 1

    checks["missing_proof"] = list(dict.fromkeys(common + line_only))
    good = all(line["verdict"] in ("pass", "not_applicable") for line in result["verdicts"])
    checks["outcome"] = "checked" if good else "gaps"
    result["check_gaps"] = gaps(criteria, result["verdicts"])
    counts = checks["counts"]
    summary = ", ".join(f"{counts[key]} {key}" for key in VERDICTS + (UNCHECKED,))
    if receipt is None:
        # The ordinary close. One warning that says what would check it, not three that repeat.
        if not good:
            result["warnings"].append(
                f"checks: no review receipt was given (--verdicts), so {counts[UNCHECKED]} of "
                f"{len(criteria)} criteria are recorded unchecked; another agent can check them "
                f"(tropo-close-task.py <uid> --show-criteria)")
    elif not good:
        result["warnings"].append(f"checks: {summary} of {len(criteria)} criteria; the close goes "
                                  f"through and the record names each gap")
        for reason in checks["missing_proof"]:
            result["warnings"].append(f"checks: {reason}")
    if str(checks.get("session") or "").startswith("not observable"):
        result["warnings"].append(f"checks: the harness session was {checks['session']}, so a "
                                  f"review recorded from the closer's own session cannot be told")
    if receipt is not None:
        result["headline_part"] = f" (checks by {_who(checks, people, door_party)}: {summary})"
    return result


def session_hash(harness, session_id):
    """A hash of the harness session id (lib/tool_log.session_key), or None when there is none."""
    if not session_id:
        return None
    return hashlib.sha256(f"{harness}:{session_id}".encode("utf-8")).hexdigest()[:16]


def _checker_problems(receipt, uid, receipt_sha, people, doer_list, door_party, events, bus_why,
                      checks, closing_session=None) -> list:
    """Why the checker's verdicts cannot count (L3): delegated, unknown, a doer, a doer nobody
    can resolve, untraced, or recorded from the closing session."""
    review = receipt.get("review")
    if review == "delegated":
        return [DELEGATED_PROOF]
    if review not in REVIEW_KINDS:
        return [f"the review is {review!r}, not party or delegated"]
    checker = receipt.get("checker")
    party = checker_party(people, checker, door_party)
    checks["checker_party"] = party
    if party is None:
        return [f"the checker {checker!r} does not resolve to an agent in this Studio"]
    doer = same_as_doer(people, checker, doer_list)
    if doer:
        return [f"the checker {checker!r} is the {doer[0]} ({doer[1]}), who did the work"]
    unknown = [f"the {role} {name!r}" for role, name in doer_list if not people.known(name)]
    if unknown:
        return [f"independence cannot be proven: {', '.join(unknown)} resolves to nobody in this "
                f"Studio, so it cannot be told from the checker"]
    if events is None:
        return [f"the bus could not be read to find the checker's record ({bus_why})"]
    event, missing = recorded_review(events, uid, receipt_sha, party)
    if event is None:
        return [missing]
    checks["recorded_in"] = event.get("event_uid") or event.get("id")
    name = people.slug_of_party(party) or party
    checks["trace"] = (f"recorded under {name} in {checks['recorded_in']}; the Studio does not "
                       f"authenticate names")
    recorded_session = event["data"][REVIEW_KEY].get("session_sha256")
    if recorded_session and closing_session and recorded_session == closing_session:
        checks["session"] = "the same harness session as the close"
        return ["recorded from the closer's own session: the review and the close ran in one "
                "harness session"]
    if not recorded_session or not closing_session:
        side = " and ".join(s for s, v in (("the recording", recorded_session),
                                           ("the closing", closing_session)) if not v)
        checks["session"] = f"not observable: {side} session gave no session id"
    else:
        checks["session"] = "a different session id was reported at the recording"
    return []


def checker_party(people: People, name, door_party):
    """The party uid the emit door gives `name`, or any of its spellings, or None."""
    if not name or not isinstance(name, str):
        return None
    party = door_party(name)
    if party:
        return party
    for spelling in sorted(people.identities(name)):
        party = door_party(spelling)
        if party:
            return party
    return None


def _who(checks: dict, people, door_party) -> str:
    if checks.get("review") == "delegated":
        return "a delegated review"
    party = checks.get("checker_party")
    if party and people is not None:
        return people.slug_of_party(party) or party
    return "an unresolved checker"


def gaps(criteria: list, verdicts: list) -> list:
    """One plain sentence per criterion that is not a pass: what a second reader looks for."""
    text = {c["n"]: c["text"] for c in criteria}
    out = []
    for line in verdicts:
        if line["verdict"] in ("pass", "not_applicable"):
            continue
        head = re.sub(r"\s+", " ", text.get(line["n"], "")).strip()
        head = head if len(head) <= 100 else head[:97] + "..."
        if line["verdict"] == "not_yet":
            why = line.get("reason") or line.get("evidence") or "no reason given"
            out.append(f"criterion {line['n']} is not_yet ({head}): {why}")
            continue
        sentence = f"criterion {line['n']} is unchecked ({head}): {line.get('why')}"
        if line.get("reported"):
            sentence += f"; the review reported {line['reported']}"
            if line.get("reason"):
                sentence += f": {line['reason']}"
        out.append(sentence)
    return out
