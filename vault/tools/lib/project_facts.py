"""A project's facts list, Part A: what a filed source says, observed exactly (Argus f015e647b443; Talos T137).

ONE LIST PER PROJECT, found by name. The project record names it in `facts_list`, a field apart from `decision_list`;
it is a list of kind facts, a member of that project only, born as the decision list is (lib/project_decisions
ensure_named_list): looked for without the index lock, looked for again under it, the wrapper and the field committed
in one index transaction, the empty data file made after. Nothing is written before the list holding it is named.

AN OBSERVATION is one statement or figure from a source filed in the project, in the source's own words. The lines
come from the Studio's evidence reader, run as the actor (`read`, then `cite` with that read's token): no line, hash or
reader is taken from the caller. A span the reader would cut (past 65 lines, or a line past 1,400 characters, found
against the source's whole lines) is refused, and so is a claim not found exactly inside the span.

WHO MAY KNOW IT. The row stores the exact span, so before anything is written every reader of the project or its list
(the public included) and the actor and the caller must be shown the whole source (project_decisions
_require_whole_source); otherwise the one neutral sentence UNSAFE. The same test is asked again under the list's lock
before the write, and again for every row on every read (`readable_observations`), history included. No quote goes
into an event, a log line, an index or a message: this module emits no event, and prints ids and line numbers only.

THE WRITE: under the list's own lock, re-read the rows, look for the request id, re-check access and the source's
revision (original and extraction hash), and replace the file whole (lib/list_rows write_rows). A request id seen
again with the same asking returns the same observation and writes nothing; with other asking it is refused. With no
request id given, one is derived from the project, source, span, slice hash and claim, so a retry is idempotent.

PART B1 adds three row types to the same list, written the same way (`_append`): a METRIC (one question on one basis),
a FACT revision (a value, its supporting observations, its one change sentence, the accepted decision it holds on and
the one predecessor it replaces) and a CHECK (another actor's judgment of one exact revision and its support's
fingerprint). Replaced, checked and changed are derived on read (`facts_view`), never stored; nothing is summed.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

from lib import governed_path, list_rows
from lib import project_decisions as pd
from lib.project_inbox import _tool
from lib.pruning_contract import parse_markdown_bytes

FIELD = "facts_list"
NOT_NAMED = "no facts list named"
OBSERVATION = "observation"
DATE_BASES = ("stated", "inferred", "unknown")
UNAVAILABLE = pd.UNAVAILABLE
#: The decisions code's neutral refusal, said of an observation: it names no reader, source fact or reason.
UNSAFE = pd.UNSAFE.replace("the proposal was not filed", "the observation was not recorded")
CHANGED = ("the source changed while it was being read, so nothing was recorded. Run the same command again to "
           "read it as it is now. Nothing was written.")
#: The evidence reader's refusals that mean "this caller may not see it": the row is withheld, never historical.
WITHHELD_CODES = ("not-visible", "source-declined", "original-withheld", "projection-unavailable", "index-unavailable")
METRIC, FACT, CHECK = "metric", "fact", "check"
ORIGINS = ("decision", "document", "told", "estimate")
HASHES = ("source_hash", "extraction_hash", "slice_sha256")
#: Per row type: its item id prefix, its own id field, its clock field and the fields it may hold.
_TYPES = {OBSERVATION: ("o", "obs_id", "observed_at", list_rows.FACTS_OBSERVATION_FIELDS),
          METRIC: ("m", "metric_id", "recorded_at", list_rows.FACTS_METRIC_FIELDS),
          FACT: ("f", "fact_id", "recorded_at", list_rows.FACTS_FACT_FIELDS),
          CHECK: ("c", "check_id", "checked_at", list_rows.FACTS_CHECK_FIELDS)}
NO_DECISION = ("the decision in --holds-on is not an accepted row of this project's decisions list that this caller and "
               "every reader of the project may see. Nothing was written.")
SUPPORT_CHANGED = ("the support changed while this was being recorded, so nothing was recorded. Run the same command "
                   "again to read it as it is now. Nothing was written.")
CHANGED_SINCE = "changed since it was checked"
_PLAIN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")

#: Named here so a test can stand between the read and the write.
_list_lock = pd._list_lock
create_data_file = pd.create_data_file


class FactsError(ValueError):
    """A facts gesture that must not proceed; the message says what, and that nothing was written."""


@contextlib.contextmanager
def _worded():
    """A decisions helper's refusal, said of the facts list."""
    try:
        yield
    except pd.DecisionListError as exc:
        raise FactsError(str(exc).replace("decision list", "facts list")
                         .replace("takes no decision", "takes no observation")) from exc


def _text(value, flag: str, what: str, verb: str = "observe") -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        raise FactsError(f"{verb} needs {flag}: {what}. Nothing was written.")
    return text


def _opt(value):
    return (str(value).strip() or None) if value is not None else None


def _plain(value, flag: str, verb: str, what: str) -> str:
    text = _text(value, flag, what, verb)
    if not _PLAIN_ID.fullmatch(text):
        raise FactsError(f"{flag} takes a plain id: letters, digits, '.', '_' or '-', at most 64. Nothing was written.")
    return text


def _day(value, flag: str) -> str:
    text = str(value or "").strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) and date.fromisoformat(text):
            return text
    except ValueError:
        pass
    raise FactsError(f"{flag} takes a date as YYYY-MM-DD. Nothing was written.")


def _auto(*parts) -> str:
    """A derived request id: the same asking against the same versions of its support is the same request."""
    return "auto-" + hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def _line(value, flag: str) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        number = 0
    if number < 1:
        raise FactsError(f"observe needs {flag} as a line number of 1 or more. Nothing was written.")
    return number


def _require(root: Path, viewer, uids, project_uid: str) -> None:
    if not pd._visible(root, viewer, uids):
        raise FactsError(f"project {project_uid} {UNAVAILABLE}. Nothing was written.")


# ── finding and creating the list ─────────────────────────────────────────────────────────────────


def named_facts_list(root: Path, project_uid: str):
    """The uid the project record names in `facts_list`, or None. Reads that one field and nothing else."""
    with _worded():
        value = pd._front(pd._record_path(root, project_uid, "project")).get(FIELD)
    return str(value).strip() if value not in (None, "") else None


def _load(root: Path, project_uid: str, list_uid: str) -> tuple:
    """(wrapper, header, data path) of the list the project names, after checking it is a facts list that is a
    member of this project and of no other, with its data file under vault/lists."""
    root = Path(root)
    wrapper = governed_path.resolve_governed_path(str(list_uid), root)
    named = f"project {project_uid} names {list_uid} as its facts list, and"
    if wrapper is None or not wrapper.is_file():
        raise FactsError(f"{named} no record {list_uid} exists. Nothing was written.")
    header = pd._front(wrapper)
    members = pd._members(header.get("member_of"))
    if header.get("type") != "list" or str(header.get("list_kind") or "") != list_rows.FACTS_KIND:
        raise FactsError(f"{named} it is not a list of kind facts. Nothing was written.")
    if project_uid not in members or any(pd._is_project(root, uid) for uid in members if uid != project_uid):
        raise FactsError(f"{named} it is not a member of that project alone. Nothing was written.")
    data_path = root / (str(header.get("data_path") or "").strip() or f"vault/lists/{list_uid}.jsonl")
    if data_path.resolve().parent != (root / list_rows.LISTS_DIR_REL).resolve():
        raise FactsError(f"facts list {list_uid}'s data file is not under vault/lists. Nothing was written.")
    return wrapper, header, data_path


def _with_field(project_text: str, list_uid: str) -> str:
    """The project record naming its facts list in `facts_list: '<uid>'`; every other byte kept."""
    end = project_text.find("\n---", 3) if project_text.startswith("---\n") else -1
    if end < 0:
        raise FactsError("the project record has no front matter to name its list in. Nothing was written.")
    head, rest = project_text[:end], project_text[end:]
    if FIELD in dict(parse_markdown_bytes(project_text.encode("utf-8")).frontmatter):
        head, count = re.subn(rf"^{FIELD}:[^\n]*$", f"{FIELD}: '{list_uid}'", head, count=1, flags=re.M)
        if count != 1:
            raise FactsError(f"the project record's {FIELD} key is not one plain line. Nothing was written.")
    else:
        head += f"\n{FIELD}: '{list_uid}'"
    if dict(parse_markdown_bytes((head + rest).encode("utf-8")).frontmatter).get(FIELD) != list_uid:
        raise FactsError("the project record's front matter could not carry the field. Nothing was written.")
    return head + rest


def _prepare(root: Path, project_uid: str, project_text: str, *, author: str):
    """(project text naming the new list, its prepared birth), stamped as a list of kind facts with the project's
    own audience. Nothing is written."""
    from lib import mint_fill
    from lib.gardener import resolve_effective_scope
    project = dict(parse_markdown_bytes(project_text.encode("utf-8"), project_uid).frontmatter)
    title = str(project.get("title") or project_uid)
    tropo_list = _tool("tropo-list")
    prepared = _tool("tropo-mint-id").prepare_birth("list", title=f"{title} facts", author=author,
                                                    studio_root=Path(root))
    text = mint_fill.apply("list", prepared.text, {"member_of": [project_uid]})
    scope, _ = resolve_effective_scope({**project, "path": prepared.path.relative_to(Path(root).resolve()).as_posix()})
    purpose = (f"What the filed sources of the project {title} ({project_uid}) say, in the source's own words with where "
               f"it says it, and the metrics, fact revisions and checks built on them: one of these per row. Read and "
               f"written only with `tropo-project.py facts`.")
    fields = {"owner": str(project.get("owner") or author), "extraction_scope": str(scope or "private"),
              "data_path": list_rows.data_path_for(Path("."), prepared.uid).as_posix(), "list_purpose": purpose,
              **tropo_list.kind_fields(list_rows.FACTS_KIND)}
    text = tropo_list.stamp_front_matter(text, **fields)
    text = tropo_list.fill_purpose_text(text, purpose) or text
    return _with_field(project_text, prepared.uid), pd.ListBirth(prepared.uid, prepared.path, text)


def ensure_facts_list(root: Path, project_uid: str, *, author: str, viewer: str) -> tuple:
    """(list uid, created): the project's facts list, created first when it names none. Two first calls make one
    list; a birth killed anywhere leaves no row outside a named list, and a retry finds the same list."""
    from lib import index_surfaces
    root = Path(root)
    existing = named_facts_list(root, project_uid)
    if not existing:
        with index_surfaces.index_write_lock(root):
            existing = named_facts_list(root, project_uid)   # again under the lock: another first call may have won
            if not existing:
                with _worded():
                    project_path = pd._require_editable_project(root, project_uid)
                project_text, prepared = _prepare(root, project_uid, project_path.read_text(encoding="utf-8"),
                                                  author=author)
                output = io.StringIO()
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    code = _tool("tropo-rebuild-index").freshen_many(
                        [prepared.uid, project_uid], root, require_absent_sources=(prepared.path,),
                        source_replacements={prepared.path: prepared.text.encode("utf-8"),
                                             project_path: project_text.encode("utf-8")})
                if code:
                    raise FactsError(f"the facts list for {project_uid} was not created: "
                                     f"{output.getvalue().strip()[-400:]}. Nothing was written.")
                create_data_file(root, prepared.uid)
                return prepared.uid, True
    _require(root, viewer, [project_uid, existing], project_uid)
    _load(root, project_uid, existing)
    return existing, False


# ── who may know it ───────────────────────────────────────────────────────────────────────────────


def _shown_to_all(audience, project_uid: str, list_uid, source: str, people) -> None:
    """Every reader of the project or its list, and each of `people`, may see the project, the list and the whole
    source. A list not yet born has the project's audience, so the project stands in for it. Else UNSAFE."""
    try:
        pd._require_whole_source(audience, project_uid, list_uid or project_uid, source, None)
        paths = audience.source_paths(source)
        records = [project_uid] + ([list_uid] if list_uid else [])
        if not all(audience.sees(who, records) and audience.shown_whole(who, source, paths) for who in people):
            raise FactsError(UNSAFE)
    except Exception as exc:  # noqa: BLE001 - whatever cannot be determined refuses, in the one neutral sentence
        raise FactsError(UNSAFE) from exc


def _filed_here(root: Path, project_uid: str, source: str) -> None:
    from lib import project_check
    refused = FactsError(f"{source} is not a source filed in project {project_uid}, so it cannot be observed here. "
                         "File it with `tropo-project.py bring` first. Nothing was written.")
    try:
        _sidecar, _entry, record, _companion = project_check._pair(root, source)
    except ValueError:
        raise refused from None
    if not project_check.in_project(root, project_uid, record):
        raise refused


# ── the evidence reader ───────────────────────────────────────────────────────────────────────────

_EVIDENCE: dict = {}


def _evidence(root: Path):
    """The Studio's own tropo-evidence.py as a module, for the whole lines of a source (which its `read` cuts)."""
    path = (Path(root) / "vault" / "tools" / "tropo-evidence.py").resolve()
    if str(path) not in _EVIDENCE:
        if not path.is_file():
            raise FactsError("this Studio has no evidence reader (vault/tools/tropo-evidence.py), so no line can be "
                             "read. Nothing was written.")
        spec = importlib.util.spec_from_file_location("_facts_evidence_" + hashlib.sha256(
            str(path).encode()).hexdigest()[:12], path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module   # its dataclass looks itself up here
        kept, bytecode = list(sys.path), sys.dont_write_bytecode
        try:
            spec.loader.exec_module(module)
        finally:
            sys.path[:], sys.dont_write_bytecode = kept, bytecode
        _EVIDENCE[str(path)] = module
    return _EVIDENCE[str(path)]


def _source_now(root: Path, who: str, uid: str) -> tuple:
    """(the source's whole readable text as the evidence route reads it for `who` now, None) or (None, refusal)."""
    ev = _evidence(root)
    try:
        route = ev.Route(str(who))
        return route.source(uid, route.record(uid, cite=True)), None
    except ev.Refusal as refusal:
        return None, refusal.code


def _reader(root: Path, actor: str, *args) -> dict:
    """One evidence-reader verb run as the actor, its JSON answer ({} when it gave none)."""
    tool = Path(root) / "vault" / "tools" / "tropo-evidence.py"
    try:
        done = subprocess.run([sys.executable, "-B", str(tool), "--as", str(actor), *map(str, args), "--json"],
                              cwd=str(root), capture_output=True, text=True, timeout=300)
        payload = json.loads(done.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        payload = {}
    return payload if isinstance(payload, dict) else {}


def _span(root: Path, actor: str, source: str, first: int, last: int) -> dict:
    """The span as the reader reads and cites it for the actor, checked whole against the source's own lines."""
    where = f"lines {first}-{last} of {source}"
    read = _reader(root, actor, "read", source, first, last - first + 1)
    cite = _reader(root, actor, "cite", source, first, last, "--token", read.get("token") or "none") \
        if read.get("ok") else read
    if not cite.get("ok"):
        if cite.get("refusal") == "source-changed":
            raise FactsError(CHANGED)
        raise FactsError(f"the reader cannot read {where} for this caller ({cite.get('message') or 'no answer'}). "
                         "Nothing was written.")
    kind, hashes = cite.get("source_kind"), (cite.get("source_hash"), cite.get("extraction_hash"))
    if kind not in ("markdown", "imported-text", "extracted-text"):
        raise FactsError(f"{where} are not lines of a text or extracted source. Nothing was written.")
    shown = [entry["text"] for entry in read.get("lines") or []]
    whole, _code = _source_now(root, actor, source)
    if whole is None or (whole.kind, whole.source_hash, whole.extraction_hash) != (kind, *hashes) \
            or read.get("slice_sha256") != cite["slice_sha256"] \
            or hashlib.sha256("\n".join(shown).encode("utf-8")).hexdigest() != cite["slice_sha256"]:
        raise FactsError(CHANGED)
    lines = list(whole.lines[first - 1:last])
    for number, line in enumerate(lines, first):
        if len(line) > _evidence(root).READ_CUT:
            raise FactsError(f"line {number} of {source} is {len(line):,} characters and the reader shows only the "
                             "first 1,400, so this span would be cut. Cite lines the reader shows whole; a claim on "
                             f"line {number} cannot be observed until that line is split. Nothing was written.")
    if lines != shown:
        raise FactsError(CHANGED)
    return {"kind": kind, "source_hash": hashes[0], "extraction_hash": hashes[1],
            "slice_sha256": cite["slice_sha256"], "text": "\n".join(lines), "token": read["token"]}


# ── observe ───────────────────────────────────────────────────────────────────────────────────────


def _dated(date, basis) -> tuple:
    """(source_date, source_date_basis): a date only with how it is known; no date is unknown, never guessed."""
    date = str(date).strip() if date not in (None, "") else None
    basis = str(basis).strip() if basis not in (None, "") else None
    if basis not in (None, *DATE_BASES):
        raise FactsError("--source-date-basis is stated, inferred or unknown. Nothing was written.")
    if date is None:
        if basis not in (None, "unknown"):
            raise FactsError(f"--source-date-basis {basis} needs --source-date. With no date, leave both out: the "
                             "source's date stays unknown. Nothing was written.")
        return None, "unknown"
    if not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", date):
        raise FactsError("--source-date takes a date as YYYY-MM-DD, YYYY-MM or YYYY. Nothing was written.")
    if basis in (None, "unknown"):
        raise FactsError("--source-date needs --source-date-basis stated (the source says it) or inferred (worked "
                         "out from it). Nothing was written.")
    return date, basis


def _identity(root: Path, actor) -> str:
    actor = _text(actor, "--as", "who is reading the source")
    if governed_path.is_governed_uid_shape(actor):
        return actor
    try:
        return str(_tool("tropo-project").actor_identity(Path(root), actor, None)[0])
    except Exception as exc:  # noqa: BLE001 - an actor with no governed identity records nothing
        raise FactsError(f"--as {actor} is not an identity this Studio knows. Nothing was written.") from exc


def observe(root: Path, project_uid: str, *, source, first, last, claim, actor, viewer, request_id=None,
            source_date=None, source_date_basis=None, metric=None) -> dict:
    """One observation row in the project's facts list, the list created first when the project names none.
    Everything is checked before the first write; the result carries ids and line numbers, never the quote. A
    `metric` must be one of the list's metrics, refused before the source is read."""
    root = Path(root)
    source = _text(source, "--source <uid>", "the filed source")
    if claim is None or not str(claim).strip():
        raise FactsError("observe needs --claim: the statement or figure, copied exactly from the cited lines. "
                         "Nothing was written.")
    claim = str(claim)
    first, last = _line(first, "--first"), _line(last, "--last")
    if last < first:
        raise FactsError("observe needs --last at or after --first. Nothing was written.")
    date, basis = _dated(source_date, source_date_basis)
    request_id = None if request_id is None else _text(request_id, "--request-id", "a name for this request")
    actor, viewer = _identity(root, actor), _text(viewer, "a caller", "who is asking")
    if last - first + 1 > _evidence(root).READ_MAX:
        raise FactsError(f"lines {first}-{last} are {last - first + 1} lines and the reader shows at most 65, so "
                         "this span would be cut. Cite at most 65 lines: the lines that state the claim. "
                         "Nothing was written.")
    for who in dict.fromkeys((viewer, actor)):
        _require(root, who, [project_uid], project_uid)
    with _worded():
        pd._require_editable_project(root, project_uid)
    metric, listed = _opt(metric), named_facts_list(root, project_uid)
    if metric:
        _metric(_rows(root, project_uid, listed, (actor, viewer)) if listed else [], metric)
    if not pd._visible(root, viewer, [source]):
        raise FactsError(f"source {source} {UNAVAILABLE}. Nothing was written.")
    _filed_here(root, project_uid, source)
    _shown_to_all(pd._Audience(root), project_uid, named_facts_list(root, project_uid), source, (actor, viewer))
    span = _span(root, actor, source, first, last)
    if claim not in span["text"]:
        raise FactsError(f"the claim is not in lines {first}-{last} of {source} exactly as written. Copy it from "
                         "those lines, keeping its punctuation, signs, currency, unit and qualification. "
                         "Nothing was written.")
    asked = {"source_uid": source, "first_line": first, "last_line": last, "claim": claim, "source_date": date,
             "source_date_basis": basis, "metric_id": metric}
    # The retry key names the version of the source it was made against: the same line read again after the source
    # (or only its extraction) changed elsewhere is a NEW observation, never the old, now historical, one (Argus 4376).
    # A metric joins the key only when given, so a row with none keeps the key Part A gave it.
    request = request_id or _auto(project_uid, source, first, last, *(span[key] for key in HASHES), claim,
                                  *([metric] if metric else []))
    row = {"row_type": OBSERVATION, **asked, "source_kind": span["kind"], **{key: span[key] for key in HASHES},
           "span_text": span["text"], "reader": actor, "request_id": request}
    list_uid, created = ensure_facts_list(root, project_uid, author=actor, viewer=viewer)

    def under_lock(fresh):
        stored = _again(fresh, OBSERVATION, request, asked, {key: row[key] for key in HASHES},
                        "lines, claim, date or metric", ("another version of the source", "observe it as it reads now"))
        if stored is not None:
            return stored, None
        _shown_to_all(pd._Audience(root), project_uid, list_uid, source, (actor, viewer))
        again = _reader(root, actor, "cite", source, first, last, "--token", span["token"])
        if not again.get("ok") or tuple(again.get(key) for key in HASHES) != tuple(row[key] for key in HASHES):
            raise FactsError(CHANGED)
        return None, row
    stored, written = _append(root, project_uid, list_uid, OBSERVATION, under_lock, created)
    return {"project": project_uid, "facts_list": list_uid, "created_list": created, "observation": stored["obs_id"],
            "outcome": "observed" if written else "already observed", "source": stored["source_uid"],
            "first_line": stored["first_line"], "last_line": stored["last_line"], "request_id": stored["request_id"],
            "persistence": "uncommitted"}


def _append(root: Path, project_uid: str, list_uid: str, kind: str, under_lock, created: bool = False) -> tuple:
    """THE ONE WRITE, for every row type: under the list's own lock re-read the rows; `under_lock(fresh)` gives (the
    row this request already wrote, None) or (None, the new row); a new row takes the next id of its kind and the
    clock, is validated against its kind's fields, and the file is replaced whole. (row, written)."""
    from lib import origin_ids
    prefix, key, clock, fields = _TYPES[kind]
    try:
        wrapper, header, data_path = _load(root, project_uid, list_uid)
        with _worded():
            pd._require_writable_list(list_uid, header, wrapper, data_path)
        planned = origin_ids.next_row_id(root, data_path, list_rows.read_rows(data_path, facts=True), prefix=prefix)
        if planned.refusal:
            raise FactsError(planned.refusal)
        try:
            with _list_lock(root, data_path):
                fresh = list_rows.read_rows(data_path, facts=True)   # the rows as they are now, under the list's lock
                stored, new = under_lock(fresh)
                if new is not None:
                    item = f"{prefix}{max(int(planned.item_id[1:]), int(list_rows.next_item_id(fresh, prefix)[1:]))}"
                    stored = {key: item, **new, "item_id": item, clock: pd._stamp(pd._utc_now())}
                    list_rows.validate_row(stored, list_header={"list_custom_fields": fields}, caller_supplied=False)
                    list_rows.write_rows(data_path, fresh + [stored])
        except pd.DecisionListError as exc:   # the lock's own refusal: nobody else's words
            raise FactsError(f"facts list {list_uid} was not written: another process held its lock for "
                             f"{pd.LOCK_TIMEOUT_S:g} seconds. Nothing was written; run the same command again.") from exc
    except FactsError as exc:
        if not created:
            raise
        reason = str(exc).split(" Nothing was written", 1)[0].rstrip(" .;")
        raise FactsError(f"facts list {list_uid} was created and named in project {project_uid}'s record, and no "
                         f"{kind} was recorded: {reason}. Run the same command again.") from exc
    return stored, new is not None


def _again(fresh, kind: str, request: str, asked: dict, versions: dict, other: str,
           against=("other support (its observations, or the decision it holds on)",
                    "record it against its support as it is now")):
    """The row of this kind that `request` already wrote, or None. Other asking, or the same asking against other
    versions of its support, is refused, naming the request and the row only."""
    stored = next((r for r in fresh if r.get("row_type") == kind and r.get("request_id") == request), None)
    if stored is not None:
        said = f"request {request} already recorded {kind} {stored.get(_TYPES[kind][1])}"
        if any(stored.get(key) != value for key, value in asked.items()):
            raise FactsError(f"{said} with other {other}, so this one was not recorded. Give a new --request-id for a "
                             f"new {kind}. Nothing was written.")
        if any(stored.get(key) != value for key, value in versions.items()):
            raise FactsError(f"{said} against {against[0]}, so this one was not recorded. Give a new --request-id to "
                             f"{against[1]}. Nothing was written.")
    return stored


# ── reading, with the boundary built in ───────────────────────────────────────────────────────────


def readable_observations(root: Path, viewer, project_uid: str) -> dict:
    """Every observation of the project's facts list as `viewer` may read it now. For each row the whole-source test
    and the viewer's own rights are asked again: a row that fails says only that it is withheld. A row whose source,
    extraction or span has changed since keeps its own locator and text and is `historical`, never redirected to new
    text at the old line; a source that cannot be read now cannot make a row `current`."""
    root = Path(root)
    _require(root, viewer, [project_uid], project_uid)
    list_uid = named_facts_list(root, project_uid)
    if not list_uid:
        return {"project": project_uid, "facts_list": None, "outcome": NOT_NAMED, "rows": []}
    _require(root, viewer, [project_uid, list_uid], project_uid)
    _wrapper, _header, data_path = _load(root, project_uid, list_uid)
    audience, now, shown = pd._Audience(root), {}, []
    for row in list_rows.read_rows(data_path, facts=True):
        if row.get("row_type") != OBSERVATION:
            continue
        source = str(row.get("source_uid"))
        if source not in now:
            try:
                _shown_to_all(audience, project_uid, list_uid, source, (viewer,))
                found, code = _source_now(root, viewer, source)
                now[source] = found if found is not None else (None if code in WITHHELD_CODES else False)
            except FactsError:
                now[source] = None
        if now[source] is None:
            shown.append({"obs_id": row.get("obs_id"), "status": "withheld"})
            continue
        whole, first, last = now[source], int(row["first_line"]), int(row["last_line"])
        current = bool(whole) and last <= len(whole.lines) and (whole.kind, whole.source_hash, whole.extraction_hash,
                                                                _evidence(root).slice_sha(whole.lines, first, last)) \
            == (row.get("source_kind"), row.get("source_hash"), row.get("extraction_hash"), row.get("slice_sha256"))
        view = {key: row.get(key) for key in list_rows.FACTS_OBSERVATION_FIELDS}
        view["status"] = "current" if current else "historical"
        view["text_is"] = ("a transcription of the original (extracted-text lines)"
                           if row.get("source_kind") == "extracted-text" else "the source's own lines")
        shown.append(view)
    return {"project": project_uid, "facts_list": list_uid, "outcome": "found", "rows": shown}


# ── Part B1: metrics, fact revisions and checks ───────────────────────────────────────────────────


def _rows(root: Path, project_uid: str, list_uid: str, people) -> list:
    for who in dict.fromkeys(people):
        _require(root, who, [project_uid, list_uid], project_uid)
    return list_rows.read_rows(_load(root, project_uid, list_uid)[2], facts=True)


def _ready(root: Path, project_uid: str, actor, viewer, request_id, verb: str, create: bool = False) -> tuple:
    """(actor, viewer, request id, list uid, created, rows): both may read the project and its facts list, the
    project takes writes, and the list exists (created first only when `create`)."""
    request_id = None if request_id is None else _text(request_id, "--request-id", "a name for this request", verb)
    actor, viewer = _identity(root, actor), _text(viewer, "a caller", "who is asking")
    for who in dict.fromkeys((viewer, actor)):
        _require(root, who, [project_uid], project_uid)
    with _worded():
        pd._require_editable_project(root, project_uid)
    list_uid, created = named_facts_list(root, project_uid), False
    if create:
        list_uid, created = ensure_facts_list(root, project_uid, author=actor, viewer=viewer)
    elif not list_uid:
        raise FactsError(f"project {project_uid} has no facts list yet, so it has nothing to cite. Observe a source "
                         "first. Nothing was written.")
    return actor, viewer, request_id, list_uid, created, _rows(root, project_uid, list_uid, (actor, viewer))


def _metric(rows, metric_id: str) -> dict:
    found = next((r for r in rows if r.get("row_type") == METRIC and r.get("metric_id") == metric_id), None)
    if found is None:
        raise FactsError(f"metric {metric_id} is not a metric of this project's facts list. Add it first with "
                         "`tropo-project.py facts <project> metric`. Nothing was written.")
    return found


def _said(project_uid: str, list_uid: str, created: bool, written: bool, stored: dict, **ids) -> dict:
    """What a gesture returns and prints: ids only, never a value, a quote or the caller's words."""
    return {"project": project_uid, "facts_list": list_uid, "created_list": created,
            "outcome": "recorded" if written else "already recorded", **ids, "request_id": stored["request_id"],
            "persistence": "uncommitted"}


def metric(root: Path, project_uid: str, *, metric_id, question, basis, unit, actor, viewer, question_id=None,
           due_date=None, due_event=None, request_id=None) -> dict:
    """A metric: one question on one basis, its unit, and when its next value is due (a date, an event, or neither:
    then unknown, never guessed). Never edited: a changed basis is a new metric. Metrics may share a question_id."""
    root = Path(root)
    metric_id = _plain(metric_id, "--id", "metric", "the metric's own stable id")
    asked = {"metric_id": metric_id,
             "question_id": _plain(question_id or metric_id, "--question-id", "metric", "the question's id"),
             **{key: _text(value, f"--{key}", what, "metric") for key, value, what in (
                 ("question", question, "the question, in a person's words"),
                 ("basis", basis, "what it counts and what it leaves out"), ("unit", unit, "the unit of its values"))},
             "due_date": _day(due_date, "--due-date") if _opt(due_date) else None, "due_event": _opt(due_event)}
    if asked["due_date"] and asked["due_event"]:
        raise FactsError("metric takes --due-date or --due-event, not both: with neither, the schedule stays unknown. "
                         "Nothing was written.")
    actor, viewer, request_id, list_uid, created, _rows_now = _ready(root, project_uid, actor, viewer, request_id,
                                                                     METRIC, create=True)
    request = request_id or _auto(METRIC, project_uid, asked)

    def under_lock(fresh):
        stored = _again(fresh, METRIC, request, asked, {}, "id, question, basis, unit or schedule") or next(
            (r for r in fresh if r.get("row_type") == METRIC and r.get("metric_id") == metric_id), None)
        if stored is not None and any(stored.get(key) != value for key, value in asked.items()):
            raise FactsError(f"metric {metric_id} already exists with another question, basis, unit or schedule. A "
                             "metric is never edited: a changed basis is a new metric with its own --id. "
                             "Nothing was written.")
        shares = next((r for r in fresh if r.get("row_type") == METRIC and r.get("question_id") == asked["question_id"]
                       and r.get("question") != asked["question"]), None)
        if shares:   # else a value would be shown under another question's words
            raise FactsError(f"question {asked['question_id']} is already asked in other words by metric "
                             f"{shares['metric_id']}. Copy its exact --question (`show` lists it), or give this one its "
                             "own --question-id. Nothing was written.")
        return (stored, None) if stored else (None, {"row_type": METRIC, **asked, "author": actor,
                                                     "request_id": request})
    stored, written = _append(root, project_uid, list_uid, METRIC, under_lock, created)
    return _said(project_uid, list_uid, created, written, stored, metric=metric_id, question_id=stored["question_id"])


def _support(root: Path, project_uid: str, ids, people) -> list:
    """[(obs_id, source_hash, extraction_hash, slice_sha256)] of the cited observations, each `current` for every one
    of `people` now, as `readable_observations` reads it (withheld and historical alike refuse, naming the id only)."""
    found = []
    for who in dict.fromkeys(people):
        seen = {row.get("obs_id"): row for row in readable_observations(root, who, project_uid)["rows"]}
        for obs in ids:
            if (seen.get(obs) or {}).get("status") != "current":
                raise FactsError(f"observation {obs} is not a current observation of this project's facts list as "
                                 "this caller reads it now, so it cannot support a fact. Nothing was written.")
        found.append([tuple(seen[obs].get(key) for key in ("obs_id", *HASHES)) for obs in ids])
    if any(item != found[0] for item in found):
        raise FactsError(SUPPORT_CHANGED)
    return found[0]


def _tuples(rows, ids) -> list:
    stored = {r.get("obs_id"): r for r in rows if r.get("row_type") == OBSERVATION}
    return [tuple((stored.get(obs) or {}).get(key) for key in ("obs_id", *HASHES)) for obs in ids]


def _fingerprint(tuples, change) -> str:
    """The support of one revision: its observations' versions and the decision row's latest change id."""
    return hashlib.sha256(json.dumps([list(map(list, tuples)), change]).encode()).hexdigest()[:16]


def _change_of(row) -> str | None:
    """A decision row's latest change id: the last of its change records, else the one tropo-list stamps."""
    return ((row.get(pd.LOG_FIELD) or [{}])[-1] or {}).get("change_id") or row.get("item_change_id") if row else None


def _decision_row(root: Path, who, project_uid: str, row_id: str):
    """The decision row as `who` may read it through the decisions list's one gate (`readable_rows`), else None."""
    try:
        decisions = pd.named_list(root, project_uid)
        rows = pd.readable_rows(root, who, decisions, project_uid=project_uid)[1] if decisions else []
    except pd.DecisionListError:
        return None
    return next((r for r in rows if r.get("item_id") == row_id and "withheld" not in r), None)


def _decisions_now(root: Path, project_uid: str):
    try:
        return pd.named_list(root, project_uid)
    except pd.DecisionListError:
        return None


def _holds(root: Path, project_uid: str, list_uid: str, row_id: str, people) -> dict:
    """The accepted decision row `row_id`, read as every one of `people`, on a decisions list every reader of the
    project or its facts list may see: its list uid, row id and latest change id. Else NO_DECISION, naming nothing."""
    try:
        decisions, audience = pd.named_list(root, project_uid), pd._Audience(root)
        readers = [who for who in audience.readers(public=True)
                   if audience.sees(who, [project_uid]) or audience.sees(who, [list_uid])]
        found = [_decision_row(root, who, project_uid, row_id) for who in dict.fromkeys(people)]
        if not decisions or not all(audience.sees(who, [decisions]) for who in readers) \
                or any(row is None or row.get("item_status") != "accepted" for row in found) \
                or len({_change_of(row) for row in found}) != 1:
            raise FactsError(NO_DECISION)
    except Exception as exc:  # noqa: BLE001 - whatever cannot be determined refuses, in the one neutral sentence
        raise FactsError(NO_DECISION) from exc
    return {"holds_on": row_id, "holds_on_list": decisions, "holds_on_change": _change_of(found[0])}


def _head(rows, fact_id: str, metric_id: str) -> None:
    """`fact_id` is a fact of this metric that no other fact replaces yet; else refused, naming the head's id only."""
    facts = {r.get("fact_id"): r for r in rows if r.get("row_type") == FACT}
    if (facts.get(fact_id) or {}).get("metric_id") != metric_id:
        raise FactsError(f"--replaces {fact_id} is not a fact of metric {metric_id} in this project's facts list. "
                         "Nothing was written.")
    after, head = {r.get("replaces"): key for key, r in facts.items() if r.get("replaces")}, fact_id
    for _ in facts:   # bounded, so a doctored file cannot loop
        head = after.get(head, head)
    if head != fact_id:
        raise FactsError(f"fact {fact_id} has already been replaced; the current revision is {head}. Revise that one "
                         f"with --replaces {head}. Nothing was written.")


def record(root: Path, project_uid: str, *, metric, period, value, as_of, origin, change, observations, actor, viewer,
           holds_on=None, replaces=None, note=None, request_id=None) -> dict:
    """One fact revision: a value for a metric and period, true as of a date, how it is known (`origin`), the current
    observations that support it, one sentence on what changed, and optionally the accepted decision it holds on and
    the one current revision it replaces. All refused before the first write; nothing is summed or inferred here (a
    computed value is `--origin estimate`, its inputs in `--note`), and `value` is kept exactly as given."""
    root = Path(root)
    need = lambda given, flag, what: _text(given, flag, what, "record")   # noqa: E731
    if value is None or not str(value).strip():
        raise FactsError("record needs --value: the value as its support states it, or as the estimate gives it. "
                         "Nothing was written.")
    change = need(change, "--change", "one plain sentence saying what changed and why")
    if "\n" in change or re.search(r"[.!?][\"')\]]*\s+[A-Z]", change):
        raise FactsError("--change is one plain sentence on one line: what changed and why. Nothing was written.")
    if origin not in ORIGINS:
        raise FactsError("--origin is decision, document, told or estimate. Nothing was written.")
    asked = {"metric_id": need(metric, "--metric", "the metric this value answers"),
             "period": need(period, "--period", "the period the value covers"), "value": str(value),
             "as_of": _day(as_of, "--as-of"), "origin": origin, "change": change,
             "observations": list(dict.fromkeys(need(o, "--observation", "an observation id") for o in observations)),
             "holds_on": _opt(holds_on), "replaces": _opt(replaces), "note": _opt(note)}
    if not asked["observations"]:
        raise FactsError("record needs --observation: at least one observation that states the value. "
                         "Nothing was written.")
    if origin == "decision" and not asked["holds_on"]:
        raise FactsError("--origin decision needs --holds-on: the accepted decision row the value comes from. "
                         "Nothing was written.")
    actor, viewer, request_id, list_uid, _created, rows = _ready(root, project_uid, actor, viewer, request_id, "record")
    _metric(rows, asked["metric_id"])

    def support():   # the observations and the decision, as every one of them reads it now
        held = _holds(root, project_uid, list_uid, asked["holds_on"], (actor, viewer)) if asked["holds_on"] else {}
        return _support(root, project_uid, asked["observations"], (actor, viewer)), held
    found, held = support()
    fingerprint = _fingerprint(found, held.get("holds_on_change"))
    request = request_id or _auto(FACT, project_uid, asked, fingerprint)

    def under_lock(fresh):
        stored = _again(fresh, FACT, request, asked, {"support_fingerprint": fingerprint},
                        "metric, period, value, date, origin, sentence, support or note")
        if stored is not None:
            return stored, None
        if asked["replaces"]:
            _head(fresh, asked["replaces"], asked["metric_id"])   # the expected predecessor, again under the lock
        if support() != (found, held):
            raise FactsError(SUPPORT_CHANGED)
        return None, {"row_type": FACT, **asked, **held, "support_fingerprint": fingerprint, "author": actor,
                      "request_id": request}
    stored, written = _append(root, project_uid, list_uid, FACT, under_lock)
    return _said(project_uid, list_uid, False, written, stored, fact=stored["fact_id"], metric=stored["metric_id"],
                 replaces=stored.get("replaces"))


def check(root: Path, project_uid: str, *, fact, outcome, actor, viewer, reason=None, request_id=None) -> dict:
    """An independent judgment of one exact fact revision against its support, by an actor who is not its author:
    `yes` only when every supporting observation is current for the checker now, `failed` with a reason. The check
    keeps its support's fingerprint, so neither a later revision nor changed support inherits it."""
    root = Path(root)
    fact = _text(fact, "--fact", "the fact revision judged", "check")
    if outcome not in ("yes", "failed"):
        raise FactsError("--outcome is yes or failed. Nothing was written.")
    reason = _text(reason, "--reason", "what in the support does not hold", "check") if outcome == "failed" \
        else _opt(reason)
    actor, viewer, request_id, list_uid, _created, rows = _ready(root, project_uid, actor, viewer, request_id, CHECK)
    judged = next((r for r in rows if r.get("row_type") == FACT and r.get("fact_id") == fact), None)
    if judged is None:
        raise FactsError(f"fact {fact} is not a fact of this project's facts list. Nothing was written.")
    if actor == judged.get("author"):
        raise FactsError(f"fact {fact} was recorded by this caller, and a fact is checked by someone other than its "
                         "author. Nothing was written.")
    asked, ids = {"fact_id": fact, "outcome": outcome, "reason": reason}, judged.get("observations") or []

    def support():   # the fingerprint as the checker reads the support now
        held = _decision_row(root, actor, project_uid, judged["holds_on"]) if judged.get("holds_on") else None
        if outcome == "failed":
            return _fingerprint(_tuples(rows, ids), _change_of(held))
        try:   # a yes stands only on the very accepted row, list and change id the fact was bound to (Argus)
            bound = {key: judged.get(key) for key in ("holds_on", "holds_on_list", "holds_on_change")}
            if bound["holds_on"] and _holds(root, project_uid, list_uid, bound["holds_on"], (actor, viewer)) != bound:
                raise FactsError(NO_DECISION)
            return _fingerprint(_support(root, project_uid, ids, (actor, viewer)), _change_of(held))
        except FactsError as exc:
            if str(exc) == SUPPORT_CHANGED:
                raise
            raise FactsError(f"fact {fact} cannot be checked yes: its support, or the decision it holds on, is not all "
                             "current as this caller reads it now. Record a failed check with --reason, or revise the "
                             "fact against the decision as it is now. Nothing was written.") from None
    fingerprint = support()
    request = request_id or _auto(CHECK, project_uid, asked, fingerprint, actor)   # two checkers: two judgments

    def under_lock(fresh):
        stored = _again(fresh, CHECK, request, asked, {"support_fingerprint": fingerprint}, "fact, outcome or reason")
        if stored is not None:
            return stored, None
        if support() != fingerprint:
            raise FactsError(SUPPORT_CHANGED)
        return None, {"row_type": CHECK, **asked, "checker": actor, "support_fingerprint": fingerprint,
                      "request_id": request}
    stored, written = _append(root, project_uid, list_uid, CHECK, under_lock)
    return _said(project_uid, list_uid, False, written, stored, check=stored["check_id"], fact=fact, result=outcome)


def facts_view(root: Path, viewer, project_uid: str) -> dict:
    """THE SHARED PROJECTION, which Part B2's `show` and `tables` only format: for `viewer` alone, the metrics, the
    observations as `readable_observations` gives them, and every fact revision with its DERIVED fields (none stored):
    `status` (replaced once another fact names it in `replaces`), `checked` (blank; `yes` or `failed` from the latest
    check of this exact fact whose fingerprint equals its support's now, never `yes` on support not current; else
    "changed since it was checked"), `checked_by`, `check_reason`, `support`, `decision_changed` and `withheld`. A fact
    citing an observation withheld from the viewer keeps its ids only. A plain dict of lists."""
    root = Path(root)
    seen = readable_observations(root, viewer, project_uid)
    shown = {"project": project_uid, "facts_list": seen["facts_list"], "metrics": [], "observations": seen["rows"],
             "facts": []}
    if not seen["facts_list"]:
        return shown
    rows = _rows(root, project_uid, seen["facts_list"], (viewer,))
    metrics = {r.get("metric_id"): r for r in rows if r.get("row_type") == METRIC}
    shown["metrics"] = [{key: r.get(key) for key in list_rows.FACTS_METRIC_FIELDS} for r in metrics.values()]
    observed = {r.get("obs_id"): r for r in seen["rows"]}
    facts = [r for r in rows if r.get("row_type") == FACT]
    replaced, decided = {r.get("replaces") for r in facts}, {}
    for fact in facts:
        view = {key: fact.get(key) for key in list_rows.FACTS_FACT_FIELDS}
        view.update({key: metrics.get(fact.get("metric_id"), {}).get(key)
                     for key in ("question_id", "question", "basis", "unit")})
        view["support"] = [{"obs_id": obs, "source": s.get("source_uid"), "first_line": s.get("first_line"),
                            "last_line": s.get("last_line"), "status": s.get("status") or "withheld"}
                           for obs, s in ((obs, observed.get(obs) or {}) for obs in fact.get("observations") or [])]
        view["status"] = "replaced" if fact.get("fact_id") in replaced else "current"
        if fact.get("holds_on") and fact["holds_on"] not in decided:
            decided[fact["holds_on"]] = _decision_row(root, viewer, project_uid, fact["holds_on"])
        held = decided.get(fact.get("holds_on"))
        bound = not fact.get("holds_on") or bool(held) and held.get("item_status") == "accepted" and (  # the very row
            _change_of(held), _decisions_now(root, project_uid)) == (fact["holds_on_change"], fact["holds_on_list"])
        view["decision_changed"] = None if fact.get("holds_on") and not held else not bound
        now = _fingerprint(_tuples(rows, fact.get("observations") or []), _change_of(held))
        checks = [r for r in rows if r.get("row_type") == CHECK and r.get("fact_id") == fact.get("fact_id")]
        same = [r for r in checks if r.get("support_fingerprint") == now]
        last = (same or checks or [{}])[-1]
        current = bound and all(s["status"] == "current" for s in view["support"])   # else no yes stands
        view.update(checked=last["outcome"] if same and (current or last["outcome"] != "yes")
                    else (CHANGED_SINCE if checks else ""), checked_by=last.get("checker"),
                    check_reason=last.get("reason"), withheld=any(s["status"] == "withheld" for s in view["support"]))
        if view["withheld"]:   # the answer, its sentence and its judgment come from the source the viewer may not see
            view.update({key: None for key in ("period", "value", "note", "change", "checked", "checked_by",
                                               "check_reason", "as_of", "origin", "author", "recorded_at",
                                               "support_fingerprint")})
        shown["facts"].append(view)
    return shown


# ── Part B2: show, for the caller only ────────────────────────────────────────────────────────────

_KNOWN = {"decision": "from an accepted decision on the project's decisions list", "told": "told to its author",
          "document": "stated in a filed document", "estimate": "its author's estimate"}
_CHECKED = {"": "nobody has checked it yet", "yes": "yes by {who}", "failed": "failed ({check_reason}) by {who}"}


def _today() -> str:
    """Today (UTC), the one clock freshness reads. A test stands in for it here."""
    return pd._utc_now().date().isoformat()


def _gaps(root: Path, viewer, project_uid: str, facts) -> dict:
    """The accepted decisions `viewer` may read that were accepted after EACH current fact's own `holds_on` row, never
    after the newest alone (Argus 4393), less every row a current fact of the question holds on: the union. A scope
    fact on a later row assesses that row only. A time that cannot be read counts as after, so the row is listed."""
    named = {f["holds_on"] for f in facts if f.get("holds_on")}
    gaps = {"baselines": sorted(named), "unreadable": [], "rows": []}
    if not named:
        return gaps
    try:
        decisions = pd.named_list(root, project_uid)
        rows = pd.readable_rows(root, viewer, decisions, project_uid=project_uid)[1] if decisions else []
    except pd.DecisionListError:
        rows = []
    by_id, after = {r.get("item_id"): r for r in rows}, set()
    for fact in (f for f in facts if f.get("holds_on")):
        if fact["holds_on"] not in by_id:
            gaps["unreadable"].append(fact["fact_id"])
            continue
        since = list_rows.parse_stamp(by_id[fact["holds_on"]].get("item_accepted_at"))
        after.update(r.get("item_id") for r in rows if r.get("item_status") == "accepted" and not (
            since and (list_rows.parse_stamp(r.get("item_accepted_at")) or since) < since))
    gaps["rows"] = [r.get("item_id") for r in rows if r.get("item_id") in after - named]
    return gaps


def _names(root: Path, viewer, uids) -> dict:
    """The name or title of each record of `uids` that `viewer` may read, by uid; one it may not read, or with no name,
    is left out, so its uid stands alone."""
    names = {}
    for uid in pd.visible_among(root, viewer, sorted({str(uid) for uid in uids if uid})):
        with contextlib.suppress(Exception):   # a record that cannot be read names nobody
            front = pd._front(pd._record_path(root, uid, "record"))
            said = [front[key] for key in ("display_name", "name", "agent", "title") if front.get(key)]
            names[uid] = " ".join(str(said[0]).split()) if said else ""
    return {uid: name for uid, name in names.items() if name}


def show(root: Path, project_uid: str, *, question, actor, viewer) -> dict:
    """`facts <project> show`, for the caller alone: the one question `question` names (a question id or metric id
    exactly, else words of its question), and under each of its metrics every current fact as `facts_view` gives it,
    each support with its claim beside its whole cited lines, its freshness, then `_gaps`. Several matching questions,
    or on a miss every question the list holds (`choices`), give ids and questions only. It formats: nothing is added,
    totalled or filled in."""
    root, words = Path(root), _text(question, "--question", "words of the question, or its id", "show")
    _require(root, actor, [project_uid], project_uid)   # the viewer is asked in facts_view
    view = facts_view(root, viewer, project_uid)
    metrics, said = view["metrics"], {"project": project_uid, "facts_list": view["facts_list"]}
    whole = re.compile(rf"(?<!\w){re.escape(words.casefold())}(?!\w)")   # never part of a word: rent is not in current
    found = [m for m in metrics if m.get("question_id") == words] or [
        m for m in metrics if m.get("metric_id") == words] or [
        m for m in metrics if whole.search(str(m.get("question") or "").casefold())]
    asked = {m.get("question_id"): m.get("question") for m in found}
    if len(asked) != 1:   # a miss names every question there is to ask, for the caller to choose: none is picked
        known = asked or {m.get("question_id"): m.get("question") for m in metrics}
        known = [{"question_id": key, "question": text} for key, text in known.items()]
        return {**said, "outcome": "several questions match" if asked else "no question matches",
                **({"matches": known} if asked else {"matches": [], "choices": known})}
    (qid, text), = asked.items()
    observed, today, bases = {o.get("obs_id"): o for o in view["observations"]}, _today(), []
    current = [f for f in view["facts"] if f.get("question_id") == qid and f.get("status") == "current"]
    names = _names(root, viewer, [f["checked_by"] for f in current]
                   + [s["source"] for f in current for s in f["support"]])
    cited = {o for f in view["facts"] if f.get("status") == "current" for o in f.get("observations") or []}
    # A fact's evidence date (Argus 4399): its as_of, or a supporting source's own date if later. Never recorded_at.
    dated = lambda f: max([str(f.get("as_of") or "")] + [str((observed.get(s["obs_id"]) or {}).get(  # noqa: E731
        "source_date") or "") for s in f["support"]])
    for m in (m for m in metrics if m.get("question_id") == qid):
        due, mid = m.get("due_date"), m.get("metric_id")
        mine = [f for f in current if f.get("metric_id") == mid]
        met = bool(due) and any(dated(f) >= due for f in mine)
        late = bool(due) and today > due and not met and not any(f["withheld"] for f in mine)   # withheld: unknown
        waiting = [{key: o.get(key) for key in ("obs_id", "source_date", "status")} for o in view["observations"]
                   if o.get("metric_id") == mid and o.get("obs_id") not in cited]
        facts = [{**f, "checked_by_name": names.get(f["checked_by"]), "due_met": met, "out_of_date": late,
                  "newer_evidence": [o for o in waiting if not f["withheld"] and o["source_date"]   # undated: unknown
                                     and o["source_date"] > dated(f)],
                  "support": [s if s["status"] == "withheld" else {**s, "source_title": names.get(s["source"]), **{
                      key: (observed.get(s["obs_id"]) or {}).get(key) for key in ("claim", "span_text")}}
                              for s in f["support"]]} for f in mine]
        bases.append({**{key: m.get(key) for key in ("metric_id", "basis", "unit", "due_date", "due_event")},
                      "out_of_date": late, "unused_evidence": [] if mine else waiting, "facts": facts})
    return {**said, "outcome": "found", "question_id": qid, "question": text, "bases": bases,
            "not_yet_assessed": _gaps(root, viewer, project_uid, current)}


def _waiting(found) -> str:
    return "; ".join(f"{o['obs_id']}, source " + (f"dated {o['source_date']}" if o["source_date"] else "date unknown")
                     + (" (the source changed since)" if o["status"] == "historical" else "") for o in found)


def _block(fact: dict, basis: dict) -> list:
    """One current fact as a person reads it, in the brief's order, except that a failed check is said first."""
    checked, name = fact.get("checked"), fact.get("checked_by_name")
    who = f"{name} ({fact['checked_by']})" if name else fact.get("checked_by")
    said = "      checked: " + ("withheld from this caller" if fact.get("withheld")
                                else _CHECKED.get(checked, checked).format(**fact, who=who))
    lines = [f"    fact {fact['fact_id']}, current:"] + ([said] if checked == "failed" else [])
    if fact.get("withheld"):
        lines.append("      value: withheld from this caller, with its change and its check: a source it cites is "
                     "withheld")
    else:
        known = _KNOWN.get(fact.get("origin"), str(fact.get("origin")))
        known += (f"; its inputs: {fact.get('note') or 'none recorded'}" if fact.get("origin") == "estimate" else
                  f"; its note: {fact['note']}" if fact.get("note") else "")
        lines += [f"      value: {fact['value']}, for the period {fact['period']}, as of {fact['as_of']}",
                  f"      how it is known: {known}"]
    lines += ([] if checked == "failed" else [said]) + ["      supporting lines:"]
    for s in fact["support"]:
        if s["status"] == "withheld" or not s.get("span_text"):   # no text, and never a claim without its lines
            lines.append(f"        {s['obs_id']}: withheld from this caller")
            continue
        source = f"\"{s['source_title']}\" ({s['source']})" if s.get("source_title") else s["source"]
        lines.append(f"        {s['obs_id']} ({s['status']}), {source} lines {s['first_line']}-{s['last_line']}, "
                     f"the claim \"{s['claim']}\" in the line(s):")
        lines += [f"          | {line}" for line in str(s["span_text"]).split("\n")]
    if not fact.get("withheld"):
        lines.append(f"      change: {fact['change']}" + (f" (it replaces {fact['replaces']})"
                                                         if fact.get("replaces") else ""))
    due, event = basis.get("due_date"), basis.get("due_event")
    lines.append("      freshness: " + (f"the value due {due} is recorded; no later due date is set" if fact["due_met"]
        else (f"next value due {due}" + (
            f"; this may be out of date: the next value was due {due}" if fact["out_of_date"] else "")) if due else
        f"next expected after {event}" if event else "no schedule recorded"))
    if fact["newer_evidence"]:
        lines.append("      newer evidence for this metric awaits review: " + _waiting(fact["newer_evidence"]))
    if fact.get("holds_on"):
        flag = {True: "the decision this holds on changed after it was recorded: review it",
                None: "the decision this holds on cannot be read by this caller"}.get(
            fact.get("decision_changed"), "accepted, and unchanged since this was recorded")
        lines.append(f"      holds on decision {fact['holds_on']}: {flag}")
    return lines


def render_show(result: dict) -> str:
    """`show` as a person reads it, from its result alone: a claim only with its whole cited lines, a withheld
    support or fact with no text, every basis apart, and no value ever added to another."""
    if result["outcome"] != "found":
        listed, here = result["matches"] or result["choices"], f"project {result['project']}'s facts list"
        head = ("several questions match; ask again with one question id:" if result["matches"] else
                f"no question in {here} matches those words; nothing was computed. This does not mean nothing is "
                "recorded: these are its questions. If one is what was asked, ask again with its id:" if listed else
                f"{here} holds no question yet; nothing was computed. A question is added with `tropo-project.py facts "
                "<project> metric`.")
        return "\n".join([head] + [f"  question id {m['question_id']}: {m['question']}" for m in listed])
    lines = [f"question id {result['question_id']}: {result['question']}"]
    word = "basis" if any(basis["facts"] for basis in result["bases"]) else "question"
    for basis in result["bases"]:
        lines.append(f"  metric id {basis['metric_id']}, basis: {basis['basis']}; unit: {basis['unit']}")
        if not basis["facts"]:
            lines.append(f"    no fact is recorded for this {word} yet; nothing was computed. It can be recorded with "
                         f"`tropo-project.py facts {result['project']} record --metric {basis['metric_id']}`.")
            lines += [f"    its value was due {basis['due_date']}"] if basis["out_of_date"] else []
            if basis["unused_evidence"]:
                lines.append(f"    evidence for this metric awaits review: {_waiting(basis['unused_evidence'])}")
        for fact in basis["facts"]:
            lines += _block(fact, basis)
    gaps = result["not_yet_assessed"]
    lines.append("  Not yet assessed for this question:")
    lines += [f"    the decision fact {fact_id} holds on cannot be read by this caller, so what was accepted after it "
              "is unknown" for fact_id in gaps["unreadable"]]
    if not gaps["baselines"]:
        lines.append("    no decision baseline recorded for this question")
    elif gaps["rows"]:
        lines.append("    accepted after the decision a current fact holds on, and named by no fact of this question: "
                     f"{', '.join(gaps['rows'])} (read them with `tropo-project.py decisions {result['project']} show`)")
    elif not gaps["unreadable"]:
        lines.append("    none: each decision accepted after a fact's own decision is named by a fact of this question")
    lines.append("  Nothing here is added up: each value answers its own basis only. Work that no value counts, "
                 "including a decision not yet assessed, is unknown, not zero.")
    return "\n".join(lines)
