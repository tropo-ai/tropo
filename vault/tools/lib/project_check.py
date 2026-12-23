"""The check at filing (dev-spec f01588146fda): the per-source decision-check state, the worksheet, the board section.

A source filed into a project that names a decision list, with or without an accepted row, is marked `unchecked` (or
`text-unreadable` when its text cannot be read yet), on both files of its pair, by the filing step both routes share
(`lib/project_inbox.file_project`, reached by activation and by `bring`). It stays so until a receipt closes it:
lane B's `checked` (f0152774be54) writes the `tropo.project.decisions_checked` event and calls `mark_checked`, which
moves the state to `checked` through the one atomic pair write (`lib/import_pair.patch_pair`). Nothing else moves it
to `checked`.

WHAT IS HERE, and who wires it:

* `Filing` -- built once per filing pass. `fields(path, uid)` answers the pair's new keys (the state, and the source's
  own date and basis) so the pair is BORN with them (the walker's one create, the move pass's journaled copy);
  `line(uid)` and `closing()` are the receipt's new lines, after the `Source uid:` line, at most ten and then one
  line naming the listing command.
* `mark_checked(root, source_uid)` -- what lane B's `checked` calls once its receipt is written (Talos wires it).
* `main(argv, root=, project=)` -- the read-only worksheet, mounted by Talos as `decisions <project> check`.
* `board_lines(root, project, members, *, visible)` over the pure `board_section(project, list_uid, records)` -- the
  board's section, wired into `81e168d6.py` by Talos after both branches land; `visible` is the board's audience.
* `Tally` -- one filing run's check lines across its passes (bring), closed once by the caller.

THE VIEWER RULES (AC3 as amended; second independent read F1) apply to everything the worksheet, the listing and the
board section print: the caller must be able to read the project and its decision list, and a row citing a source the
caller may not see shows no text, reason, evidence, source uid or line span (`Audience`, the evidence reader's and
the decision list's two rules: lib.viewer_projection and lib.source_disclosure).

READING THE LIST is a read of the list's files through `lib/list_rows` and nothing else: activation filing runs
under the index write lock, and no list write happens here. The project names its list in `decision_list`; lane B's
`project_decisions.named_list` is used when it exists, else that one field is read here (no reader guesses from
members).

THE TOOL LAYS OUT; IT NEVER JUDGES. The worksheet prints every accepted row in list order, every open proposal, and
the source; it ranks nothing and pre-selects nothing.

THE SOURCE'S OWN DATE (AC13). When in doubt, `unknown` (Talos, on the independent review): the basis is what makes an
order of dates look clear, and the printed rule then tells the agent not to propose. `stated` only for the Date header
of an email header block at the top, an explicit `Date:` line (or frontmatter `date:`) at the top, or the date of a
dated meeting or document heading: the document's own title (its first non-blank line, a level-one heading) names
what it is (minutes, notes, meeting, agenda, memo, call and the like) and the date stands as its own date at its start
or end; never a heading further down, never a date later than the filing day (an email whose Date header is later is
`unknown`, not dated by its file name). `inferred` when only the file's name carries a date.
A date in the body (a deadline, say), the file's modification time and the filing time never establish it. A calendar
date stays a calendar date; an email's stamp keeps its time and offset.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import io
import itertools
import os
import re
import shutil
import sys
from pathlib import Path

STATE_KEY = "decision_check"
UNCHECKED, CHECKED, UNREADABLE = "unchecked", "checked", "text-unreadable"
STATES = (UNCHECKED, CHECKED, UNREADABLE)
DATE_KEY, BASIS_KEY = "source_date", "source_date_basis"
#: The one source a filing does not mark: the project's own charter (f015ea409aa1; f01588146fda AC1 as amended).
EXEMPT_KEY, CHARTER = "decision_check_exempt", "charter"
STATED, INFERRED, UNKNOWN = "stated", "inferred", "unknown"

#: At most this many check lines per filing pass; then one line naming the listing command (AC12).
MAX_PRINTED = 10
PROJECT_TOOL = "python3 vault/tools/tropo-project.py"
READER_TOOL = "python3 vault/tools/tropo-evidence.py"
EXTRACT_TOOL = "python3 vault/tools/tropo-extract-text.py sync"
#: The originals the landed reader reads as text, whole (lib/orient_stage_c's imported-text rule).
TEXT_SUFFIXES = (".md", ".markdown", ".txt", ".rst")
READ_MAX = 65
#: The spec's source-date rule, printed in every worksheet (Talos, relaying the independent grader: readers shown only
#: the dates treated an older contradicting document as a change every time, and not once with the rule printed).
DATE_RULE = ("Rule on dates: if a source is clearly older than a decision it seems to contradict, that decision came "
             "later and stands: do not propose changing it, and still close the check. If the source is undated, or "
             "the order of the two dates is uncertain, judge the source's content on its merits; an undated source "
             "can still warrant a proposal.")
LINE_PREFIX = "  Decision check:"
MORE_PREFIX = "  Decision checks:"


# --------------------------------------------------------------------------------------------------------------- #
# Reading                                                                                                          #
# --------------------------------------------------------------------------------------------------------------- #

def _front(path) -> dict:
    from lib.pruning_contract import parse_markdown_bytes
    try:
        data = parse_markdown_bytes(Path(path).read_bytes()).frontmatter
    except Exception:  # noqa: BLE001 - an unreadable record reads as empty here; its own tools report it
        return {}
    return data if isinstance(data, dict) else {}


def _record_path(root, uid):
    from lib import governed_path
    if not (isinstance(uid, str) and governed_path.is_governed_uid_shape(uid)):
        return None
    try:
        return governed_path.resolve_governed_path(uid, Path(root), home="vault/files")
    except Exception:  # noqa: BLE001 - ambiguous or unsafe: not found, as far as this lane is concerned
        return None


def named_list(root, project_uid):
    """The uid of the decision list the project names in `decision_list`, or None. Lane B's reader when present."""
    try:
        from lib.project_decisions import named_list as lane_b
    except ImportError:
        lane_b = None
    if lane_b is not None:
        return lane_b(root, project_uid)
    path = _record_path(root, project_uid)
    value = _front(path).get("decision_list") if path else None
    return str(value) if value else None


def read_list(root, list_uid):
    """(header, rows) of a list, rows in file order, read through lib/list_rows. Never written here.

    A data file that is not there is NOT an empty list here (independent review F6): both list creators write the
    file empty at birth (`tropo-list.py new`; lane B's `create_data_file`), so a missing file means a wrong data_path
    or a file not synced, and the list cannot be read. `list_rows.read_rows` deliberately reads an absent file as
    empty, so the check is made before it."""
    from lib import list_rows
    root = Path(root)
    path = _record_path(root, list_uid)
    if path is None:
        raise ValueError(f"the decision list {list_uid} has no record in this Studio")
    header = _front(path)
    data = header.get("data_path")
    data = (root / str(data)) if data else list_rows.data_path_for(root, list_uid)
    if not data.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"the decision list {list_uid} names a data file outside the Studio")
    if not data.is_file():
        raise ValueError(f"its data file {data.relative_to(root).as_posix()} is missing")
    return header, list_rows.read_rows(data)


#: The originals `tropo-extract-text.py sync` reads (its EXTRACTABLE set). A test pins the two together.
EXTRACTABLE_SUFFIXES = (".docx", ".pptx", ".xlsx", ".pdf", ".rtf")
#: The ones only macOS Spotlight can read: with no `mdimport` here, "once sync extracts its text" never comes true.
SPOTLIGHT_ONLY_SUFFIXES = (".pdf", ".rtf")


def remedy(record):
    """What a person can do about a source whose text cannot be read yet, by its type (independent review F4)."""
    name = str(record.get("source_path") or record.get("original_path") or record.get("title") or "")
    if Path(name).suffix.lower() in EXTRACTABLE_SUFFIXES:
        if Path(name).suffix.lower() in SPOTLIGHT_ONLY_SUFFIXES and not shutil.which("mdimport"):
            return ("this machine has no reader for this kind of file, so it was not read; a Mac reads it, and once "
                    f"`{EXTRACT_TOOL}` has extracted its text it can be checked")
        return f"once `{EXTRACT_TOOL}` (run from the Studio) extracts its text it can be checked"
    if Path(name).suffix.lower() in TEXT_SUFFIXES:
        # A Markdown or text file the reader refuses is one whose bytes are not UTF-8 (second independent read F6).
        return ("its text is not readable as UTF-8; once the file is saved as UTF-8 text it is read again and can "
                "be checked")
    return ("the Studio cannot read this kind of file as text; a person can add a Markdown or text copy of it to "
            "the project, which is filed and checked as its own source")


#: In memory only, never written: the reason a board or listing record's text is known to be only part of its file.
INCOMPLETE_FIELD = "_incomplete"
#: In memory only, never written: True on a board record whose source was READ and held no text.
NO_TEXT_FIELD = "_no_text"
#: What is true of a source that was read and held no text (a scan with no text layer, an empty file): `sync` will not
#: find any, so no sentence promises that it will (v1.107 follow-up, line 4 of f015a2ba031c).
NO_TEXT = ("no text was found in it (a scan, or an empty file), and reading it again will not change that; a text copy "
           "of it added to the project is filed and checked as its own source")


def found_no_text(root, record):
    """True when the source was READ and the reading came back empty (the cache says `empty`). False when it was never
    read, or no reader is here to say: the old advice stands for those. Read-only."""
    from lib.orient_stage_c import _extractor_module
    extractor = _extractor_module()
    if extractor is None:
        return False
    cached = extractor.cache_read(Path(root), str(record.get("uid")))
    return isinstance(cached, dict) and cached.get("status") == "empty"


def source_name(record):
    name = str(record.get("source_path") or record.get("original_path") or record.get("title") or record.get("uid"))
    return Path(name).name


def incomplete_text(record, reason):
    """The one sentence for a source read only in part (Argus A230, 4290), wherever it is reported."""
    return f"{source_name(record)} is incomplete: {reason}; it is not ready to check"


#: What the check reader says of an older (unstamped) workbook reading (`orient_stage_c.older_reading_reason`).
OLDER_READING = "predates the cell reader"


#: The words of the offer that every surface shares: the closing note of `continue` finds the offer on the board by
#: them, so the two cannot drift apart (v1.107 follow-up).
OFFER_MARKER = "read before Tropo could read spreadsheet numbers"


def _folder_shown(path):
    """A mount's folder as a person names it: the last two parts of its path ('Finance/2026'), or None."""
    parts = [part for part in str(path or "").replace("\\", "/").split("/") if part]
    return "/".join(parts[-2:]) if parts else None


def _listed(items, joiner=", and "):
    """'a', 'a, and b', 'a, b, and c' (the items a sentence names)."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + joiner + items[-1]


def older_readings_offer(entries):
    """The one question, for the person, about the workbook sources a surface ALREADY lists as incomplete because their
    reading is an older, unstamped one: it names the files, says what is and is not changed, and asks before anything is
    read again (the architect 4338, the release owner 3157/3158, Argus 4358, Tiphys's wording). `entries`: (record,
    reason) pairs; nothing is read here. None when there are none.

    It is true about the only command there is (`sync --force --replace`): given a mount it reads that mount's files, and
    so the sentence names the folder; given none it reads every file it can in the Studio, so where ANY source has no
    mount the sentence says so and asks once, up front, about the whole Studio. A code is shown only where a mount has
    no folder name. The command itself stays in the agent-facing reason."""
    found = {}
    for record, reason in entries:
        uid = str(record.get("uid"))
        if not reason or OLDER_READING not in str(reason) or uid in found:
            continue
        mount = record.get("mount_uid")
        folder = (_folder_shown(record.get("mount_path")) or f"mount {mount}") \
            if isinstance(mount, str) and mount.strip() else None
        found[uid] = (source_name(record), folder)
    if not found:
        return None
    loose = sorted(name for name, folder in found.values() if folder is None)
    placed = sorted((folder, name) for name, folder in found.values() if folder is not None)
    many = len(found) > 1
    items = loose + [f"{name} in {folder}" for folder, name in placed]
    head = (f"{len(found)} spreadsheets ({_listed(items)}) were {OFFER_MARKER}, so their figures cannot be checked yet."
            if many else f"{(loose or [name for _folder, name in placed])[0]} was {OFFER_MARKER}, so its figures "
                         "cannot be checked yet.")  # one file: its name alone; the folder is in the question
    kept = "Your files are not changed; only Tropo's saved copy of their text is updated."
    # Only a file whose bytes have not changed keeps its earlier reading: a file edited since it was read is read afresh
    # and its old reading is not kept (`extract_and_cache` carries `legacy` and `prior` only for a current record).
    earlier = "For files that have not changed, Tropo keeps the earlier reading too."
    after = "Anything that quotes text that changes will need checking again."
    if loose:
        which = ("they" if many else "it") if not placed else _listed(loose, " and ")
        return (f"{head} Tropo cannot tell which folder {which} came from, so reading {'them' if many else 'it'} again "
                f"means reading every file it can across the whole Studio, in other projects too. {kept} {earlier} "
                f"{after} May I read the whole Studio again? Yes or no?")
    folders = sorted({folder for folder, _name in placed})
    one = len(folders) == 1
    question = (f"May I read {folders[0]} again?" if folders[0].startswith("mount ") else
                f"May I read the {folders[0]} folder again?") if one else "May I read those folders again?"
    return (f"{head} {question} {kept} Any other file {'there' if one else 'in those folders'} whose text comes out "
            f"different is updated too. {earlier} {after} Yes or no?")


def incomplete_reason(root, uid, record):
    """Why the source's text is known to be only part of its file (the check reader's EXTRACT_CACHE_INCOMPLETE: a
    workbook whose cell values were not read, a text cut at 4 MiB), else None. Read-only."""
    return _reading(root, uid, record)[1]


def _reading(root, uid, record):
    """(whole, why incomplete): whether the check reader takes the source's current reading as the whole file (a
    workbook the cell reader read completely, f015a2ba031c slice 3), and its EXTRACT_CACHE_INCOMPLETE reason, if any.
    Read-only."""
    from lib.orient_stage_c import BodySourceError, StudioBodyReader
    root = Path(root)
    try:
        StudioBodyReader(root, root / "vault/files", {uid: _source_row(record)}, historical=False).source(uid)
    except BodySourceError as exc:
        return False, (exc.message if exc.code == "EXTRACT_CACHE_INCOMPLETE" else None)
    except (OSError, ValueError):
        return False, None
    return True, None


def partial_reason(root, uid, record):
    """`incomplete_reason`, asked only of a source whose type the extractor reads (a Markdown or text file is read by
    the check reader itself, whole): the one question a listing, a worksheet and a close ask of a source that says
    `unchecked`, because a v1.106 filing marked a labels-only workbook `unchecked` (independent read 2, F1)."""
    name = str(record.get("source_path") or record.get("original_path") or record.get("title") or "")
    suffix = Path(name).suffix.lower()
    if suffix not in EXTRACTABLE_SUFFIXES:
        return None
    whole, reason = _reading(root, uid, record)
    if reason or suffix != ".xlsx":
        return reason
    if whole:
        return None  # a current reading the check reader takes as the whole file (slice 3: the cell reader's)
    # No current reading to go by (the cache is not in git: a fresh clone has none): a workbook is judged from its own
    # bytes, as the reader does (independent read 3, D2).
    from lib.orient_stage_c import _extractor_module
    where = record.get("source_path") or record.get("original_path")
    path = Path(str(where)) if where else None
    if path is None:
        return None
    full = path if path.is_absolute() else Path(root) / path
    if not os.path.lexists(full):
        return None  # not on this machine: said as that, by the callers that look first
    extractor = _extractor_module()
    if extractor is None:  # no reader to judge it with: doubt reads as incomplete, never complete
        return "workbook cells could not be read to see whether they hold values"
    try:
        if full.stat().st_size > extractor.MAX_WORKBOOK_BYTES:
            return (f"workbook file is larger than {extractor.MAX_WORKBOOK_BYTES >> 20} MiB, so whether its cells hold "
                    "values was not checked")
    except OSError:
        pass
    # Its bytes cannot be taken (a cloud placeholder, a pipe): doubt reads as incomplete, never complete.
    raw = extractor._read_regular(full, extractor.MAX_WORKBOOK_BYTES)
    if raw is None or not hasattr(extractor, "read_cells"):
        return extractor.incompleteness(".xlsx", raw, None)
    # The cell reader's own verdict on the bytes (independent read 1, D7): a workbook it would read whole is not
    # partial (it has no reading YET, which its state says); one it would read in part says why.
    reading = extractor.read_cells(raw)
    if reading is None:
        return "the file cannot be opened as a workbook, so its cells were not read"
    return reading.reason


def _file_present(root, record):
    name = record.get("source_path") or record.get("original_path")
    if not name:
        return False
    path = Path(str(name))
    return (path if path.is_absolute() else Path(root) / path).is_file()


def accepted_rows(rows):
    return [row for row in rows if row.get("item_status") == "accepted"]


def open_proposals(rows):
    return [row for row in rows if row.get("item_status") == "proposed"]


def _source_row(record):
    return {"type": "external-artifact", "source_path": record.get("source_path") or record.get("original_path"),
            "mount_uid": record.get("mount_uid")}


def readable_text(root, uid, record):
    """The source's text lines as the landed reader reads them (an imported text original, or a current extracted
    text of a document), or None when its text cannot be read yet."""
    from lib.orient_stage_c import BodySourceError, StudioBodyReader
    root = Path(root)
    try:
        body = StudioBodyReader(root, root / "vault/files", {uid: _source_row(record)}, historical=False).source(uid)
    except (BodySourceError, OSError, ValueError):
        return None
    if body.source_kind == "imported-text" or (body.source_kind == "extracted-cache" and body.body.strip()):
        try:
            text = body.body.decode("utf-8")
        except UnicodeDecodeError:
            return None
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        return lines
    return None


# --------------------------------------------------------------------------------------------------------------- #
# The source's own date                                                                                            #
# --------------------------------------------------------------------------------------------------------------- #

_MONTHS = {name: number for number, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
    ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
    ("december", "dec")), 1) for name in names}
_MONTH = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_ISO = re.compile(r"(?<![\d-])(\d{4})-(\d{2})-(\d{2})(?![\d])")
_DMY = re.compile(r"(?<![\w])(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH + r",?\s+(\d{4})(?!\d)", re.I)
_MDY = re.compile(r"(?<![\w])" + _MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})(?!\d)", re.I)
_NUMERIC = re.compile(r"(?<!\d)\d{1,2}[/.]\d{1,2}[/.]\d{2,4}(?!\d)")
_HEADER = re.compile(r"^([A-Za-z][A-Za-z-]{0,40}):\s?(.*)$")
_TIME = re.compile(r"T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?")
#: A dated meeting heading (AC13), as a CLOSED pattern with nothing to extend (Talos, on the second review of the fix
#: round: an allow-list of words checked only at the title's ends still let "Report deadline: 2026-03-01" through).
#: The only kind words; a title date is `stated` only in one of two shapes:
#:   (a) one to three words ending in a kind word, then nothing but punctuation, then the date
#:       ("Minutes, 3 March 2026", "Board meeting minutes — 3 March 2026");
#:   (b) the date, optional punctuation, at most one word, then a kind word, and nothing after
#:       ("2026-03-03 planning meeting", "2026-03-03: minutes").
#: "last", "previous" or "next" before the kind word makes it unknown, and so does any other word of
#: `_NOT_THIS_RECORD` ("proposed", "due", ...). Everything else is unknown.
_KINDS = frozenset(("minutes", "meeting", "notes", "agenda"))
_NOT_THIS_ONE = frozenset(("last", "previous", "next"))
#: A word of the title: letters, with inner hyphens or apostrophes ("Follow-up"); no digits, no punctuation.
_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
#: Nothing but punctuation (and the white space around it) between the words and the date.
_BETWEEN = re.compile(r"[\s,:;|\-–—(\[/.]*")
#: What may close a title after a date at its end ("Meeting notes (3 March 2026)").
_CLOSERS = " \t)]"
_SEPARATORS = " \t,:;|-–—([/"


def _valid(year, month, day):
    try:
        return datetime.date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return None


def _date_spans(text):
    """[(start, end, ISO calendar date)] of every full calendar date written out in `text` (an invalid one, such as
    2026-13-45, is not a date)."""
    spans = []
    for match in _ISO.finditer(text):
        spans.append((match.start(), match.end(), _valid(*match.groups())))
    for match in _DMY.finditer(text):
        d, month, y = match.groups()
        spans.append((match.start(), match.end(), _valid(y, _MONTHS.get(month.lower().rstrip("."), 0), d)))
    for match in _MDY.finditer(text):
        month, d, y = match.groups()
        spans.append((match.start(), match.end(), _valid(y, _MONTHS.get(month.lower().rstrip("."), 0), d)))
    return sorted(span for span in spans if span[2])


_CLOCK = re.compile(r"[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:Z|([+-])(\d{2}):?(\d{2}))?")


def _valid_clock(text):
    """An explicit time of day (with its offset) that can exist: hours 0-23, minutes and seconds 0-59, an offset under
    24 hours. `2026-03-03T25:30Z` names no instant, so its date is not the source's stated date either (Argus A225's
    gate on 476be1ecb4: an impossible explicit time is unknown date and basis, on every route)."""
    match = _CLOCK.fullmatch(text)
    if not match:
        return False
    hour, minute, second, _sign, off_hour, off_minute = match.groups()
    return (int(hour) <= 23 and int(minute) <= 59 and int(second or 0) <= 59
            and int(off_hour or 0) <= 23 and int(off_minute or 0) <= 59)


def _not_ahead(value, today):
    """`value` (an ISO date, or an ISO stamp) when its calendar day is not later than the filing day, else None."""
    return value if value and value[:10] <= today.isoformat() else None


#: Every date reader here accepts a WHOLE value or nothing. Three gates in a row found a lenient parse, or a pattern
#: anchored on part of a value, storing a date the source did not state as `stated` (Argus A225 twice, A226 on
#: 2d0fd07572). What does not match in full is doubt; nothing is normalised into a date.
_MAIL_DATE = re.compile(
    r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*(?:,\s*|\s+))?(\d{1,2})\s+" + _MONTH + r"\s+(\d{4})"
    r"\s+(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s+([+-]\d{4}|gmt|utc|ut|z|[ecmp][sd]t))?(?:\s*\([^()]*\))*", re.I)
#: The zone names RFC 5322 gives a fixed offset.
_ZONES = {"gmt": "+0000", "utc": "+0000", "ut": "+0000", "z": "+0000", "est": "-0500", "edt": "-0400",
          "cst": "-0600", "cdt": "-0500", "mst": "-0700", "mdt": "-0600", "pst": "-0800", "pdt": "-0700"}


def _mail_stamp(value):
    """The ISO stamp an email Date value states, at the precision it states it, or None."""
    match = _MAIL_DATE.fullmatch(value)
    if not match:
        return None
    day, month, year, hour, minute, second, zone = match.groups()
    date = _valid(year, _MONTHS.get(month.lower(), 0), day)
    clock = f"{int(hour):02d}:{minute}" + (f":{second}" if second else "")
    zone = _ZONES.get(zone.lower(), zone) if zone else None
    # "-0000" says the offset is not known (RFC 5322 3.3): no offset is written.
    offset = f"{zone[:3]}:{zone[3:]}" if zone and zone != "-0000" else ""
    if not date or not _valid_clock(f"T{clock}{offset}"):
        return None
    return f"{date}T{clock}{offset}"


#: The four pasted date shapes (Metis G161, into v1.105; task f015b67e4413). Each reads `stated` at the precision it
#: is written; each is a closed form matched whole, and whatever is near it but not it stays doubt.
_WEEKDAYS = {name: number for number, names in enumerate((
    ("monday", "mon"), ("tuesday", "tue", "tues"), ("wednesday", "wed"), ("thursday", "thu", "thur", "thurs"),
    ("friday", "fri"), ("saturday", "sat"), ("sunday", "sun")), 1) for name in names}  # ISO: Monday is 1
_WEEKDAY = "(" + "|".join(sorted(_WEEKDAYS, key=len, reverse=True)) + ")"
#: Zone abbreviations mail clients write that RFC 5322 gives no fixed offset (BST and IST each name more than one).
#: The clock time is kept as written with no offset, as for a time that names no zone. Any other word is doubt.
_LOOSE_ZONES = frozenset(("bst", "ist", "cet", "cest", "eet", "eest", "wet", "west", "jst", "kst", "hkt", "sgt", "msk",
                          "aest", "aedt", "acst", "acdt", "awst", "nzst", "nzdt", "akst", "akdt", "hst", "art", "brt"))
#: Shape 2, a pasted mail-client Date (or Outlook Sent): Gmail "Tue, Jun 2, 2026 at 10:00 AM", Apple Mail "June 2,
#: 2026 at 10:00:00 AM EDT", Outlook "Tuesday, June 2, 2026 10:00 AM". Only a value with one of the client marks (the
#: word "at", AM or PM, the month before the day) is read here: the RFC 5322 form keeps its own reader above.
_CLIENT_DATE = re.compile(
    r"(?:" + _WEEKDAY + r",?\s+)?(?:(\d{1,2})\s+" + _MONTH + r"|" + _MONTH + r"\s+(\d{1,2})),?\s+(\d{4}),?"
    r"(\s+at)?\s+(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*([ap]m))?(?:\s+([a-z]{1,4}))?", re.I)


def _weekday_agrees(weekday, iso):
    """True when there is no weekday, or it names the weekday `iso` falls on. A weekday that contradicts its date in
    one of the new forms is doubt: which of the two the writer meant is not known."""
    if not weekday:
        return True
    number = _WEEKDAYS.get(weekday.lower())
    return number is not None and datetime.date.fromisoformat(iso).isoweekday() == number


def _client_stamp(value):
    """Shape 2: the ISO stamp a pasted mail-client date states, at the precision it states it, or None. A 12-hour
    clock is turned into 24 hours (12 AM is 00, 12 PM is 12); an hour of 0 or above 12 with AM or PM is no time."""
    match = _CLIENT_DATE.fullmatch(value)
    if not match:
        return None
    weekday, d1, m1, m2, d2, year, at, hour, minute, second, half, zone = match.groups()
    if not (at or half or m2):
        return None
    month, day = (m1, d1) if m1 else (m2, d2)
    date = _valid(year, _MONTHS.get(month.lower().rstrip("."), 0), day)
    if not date or not _weekday_agrees(weekday, date):
        return None
    return _clock_stamp(date, hour, minute, second, half, zone)


def _clock_stamp(date, hour, minute, second, half, zone):
    """`date` with the clock time written after it, at its precision, or None. A 12-hour clock (`half`, "am" or
    "pm") is turned into 24 hours; a zone RFC 5322 fixes gives its offset, one in `_LOOSE_ZONES` gives none, and any
    other word is no zone, so None."""
    hour = int(hour)
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.lower() == "pm" else 0)
    offset = ""
    if zone:
        if zone.lower() in _ZONES:
            fixed = _ZONES[zone.lower()]
            offset = f"{fixed[:3]}:{fixed[3:]}"
        elif zone.lower() not in _LOOSE_ZONES or zone != zone.upper():
            return None
    clock = f"{hour:02d}:{minute}" + (f":{second}" if second else "")
    if not _valid_clock(f"T{clock}{offset}"):
        return None
    return f"{date}T{clock}{offset}"


def _calendar_date(value):
    """Shape 1 (and the date under a title, shape 4): the ISO date when `value` is, whole, one written-out calendar
    date ("2 June 2026", "June 2, 2026", "2026-06-02"), else None. A weekday before it is not part of this form."""
    spans = _date_spans(value)
    if len(spans) != 1 or _NUMERIC.search(value):
        return None
    start, end, iso = spans[0]
    return iso if (start, end) == (0, len(value)) else None


def _iso_stamp(value):
    """`value` when it is, whole, an ISO date and time (the form the `Date:` line route reads), else None. A block of
    From and Date alone was read on that route before shape 3 made it an email block: it reads the same here."""
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(" + _TIME.pattern + ")", value)
    return value if match and _valid(*match.groups()[:3]) and _valid_clock(match.group(4)) else None


def _header_stamp(value):
    """The date an email header block's Date (or Outlook Sent) value states: the RFC 5322 form, a pasted client form
    (shape 2), a calendar date with no clock (shape 1), or an ISO date and time. None when it is none of them, whole."""
    return _mail_stamp(value) or _client_stamp(value) or _calendar_date(value) or _iso_stamp(value)


#: The line a mail client writes above a forwarded or quoted header block: Gmail, Apple Mail, Outlook.
_FORWARDED = re.compile(r"-{2,}\s*Forwarded message\s*-{2,}|Begin forwarded message:|-{2,}\s*Original Message\s*-{2,}",
                        re.I)


def _email_date(lines, today):
    """The date header of an email header block at the very top (folded header lines allowed; a client's forwarding
    line may stand above it): the stamp, or "doubt" when the block has a date it cannot read, or a later one than the
    filing day; None when there is no such block. The block needs a From and a Date (shape 3: no To or Subject is
    needed). An Outlook `Sent:` stands for the Date only in a block that also has a To or a Subject (shape 2); a block
    with both a Date and a Sent is doubt."""
    if lines and _FORWARDED.fullmatch(lines[0].strip()):
        lines = list(itertools.dropwhile(lambda line: not line.strip(), lines[1:]))
    seen = []  # (name, value) of every header, each folded continuation unfolded into its own header (RFC 5322)
    for line in lines:
        if not line.strip():
            break
        if line[:1] in (" ", "\t") and seen:
            # A Date whose offset sits on the next line keeps it (Argus A225's gate on 476be1ecb4).
            seen[-1] = (seen[-1][0], f"{seen[-1][1]} {line.strip()}".strip())
            continue
        match = _HEADER.match(line)
        if not match:
            return None
        seen.append((match.group(1).lower(), match.group(2).strip()))
    headers = {}
    for name, value in seen:
        headers.setdefault(name, value)
    if "from" not in headers:
        return None
    if "date" in headers and "sent" in headers:
        return "doubt"
    key = "date" if "date" in headers else "sent"
    if key not in headers or (key == "sent" and not ({"to", "subject"} & set(headers))):
        return None
    # Two Date headers that disagree: which is the email's own is not known (Argus A225's pre-check of 2e548cd5a6).
    # Two identical ones say the same thing, so they read as one.
    if len({" ".join(value.split()) for name, value in seen if name == key}) > 1:
        return "doubt"
    mailed = _header_stamp(headers[key])
    # A Date header later than the filing day is doubt, never "no header": the file's name does not date it then
    # (second independent read F3, note).
    return _not_ahead(mailed, today) or "doubt"


def _date_line(line, today):
    """An explicit `Date:` line at the top: the date when its value is exactly one written-out date (with a time, for
    an ISO date), else "doubt"; None when the line is not a Date line."""
    match = re.match(r"^Date:\s*(.+?)\s*$", line)
    if not match:
        return None
    value = match.group(1)
    spans = _date_spans(value)
    if len(spans) != 1 or _NUMERIC.search(value):
        return "doubt"
    start, end, iso = spans[0]
    rest = value[end:]
    time = _TIME.match(rest) if value[start:end] == iso else None
    if start != 0 or (rest and not (time and time.end() == len(rest))):
        return "doubt"
    if time and not _valid_clock(time.group(0)):
        return "doubt"
    return _not_ahead(iso + (time.group(0) if time else ""), today) or "doubt"


def _meeting_words(text, *, most):
    """True when `text` is exactly 1..`most` words (white space between them only) ending in a kind word, with no
    word before it that doubts the event or names another one (`_NOT_THIS_RECORD`, the line-under-title shape's own
    words, inner hyphens split): "# Proposed meeting 4 June 2026" is unknown (Argus A226 at a0d83ca22c)."""
    words = text.split()
    if not 1 <= len(words) <= most or not all(_WORD.fullmatch(word) for word in words):
        return False
    words = [word.lower() for word in words]
    return words[-1] in _KINDS and not _NOT_THIS_RECORD & {part for word in words[:-1] for part in word.split("-")}


def _title_date(title, today):
    """The date of a Markdown document's own title (its first non-blank line, a level-one heading), only for a dated
    meeting heading in one of the two closed shapes above `_KINDS`. Everything else is doubt (when in doubt,
    unknown). None when the title names no date; "doubt" for one that is not its own, several, or a later one than
    the filing day."""
    spans = _date_spans(title)
    if not spans and not _NUMERIC.search(title):
        return None
    if len(spans) != 1 or _NUMERIC.search(title):
        return "doubt"
    start, end, iso = spans[0]
    head, tail = title[:start], title[end:]
    time = _TIME.match(tail) if title[start:end] == iso else None
    if time and not _valid_clock(time.group(0)):
        return "doubt"
    if time:
        tail = tail[time.end():]
    stamp = iso + (time.group(0) if time else "")
    if not tail.strip(_CLOSERS):                      # (a) the date ends the title
        between = re.search(_BETWEEN.pattern + r"\Z", head)
        if not _meeting_words(head[:between.start()], most=3):
            return "doubt"
        return _not_ahead(stamp, today) or "doubt"
    if not head.strip() and tail[:1] in _SEPARATORS:  # (b) the date opens the title
        rest = tail[_BETWEEN.match(tail).end():]
        if not _meeting_words(rest.rstrip(), most=2):
            return "doubt"
        return _not_ahead(stamp, today) or "doubt"
    return "doubt"                                     # the date sits inside a phrase


#: Shape 4, a transcript or meeting note dated on the line under its title. The title (the first non-blank line, a
#: Markdown heading of any level or plain text) is one to four words, letters only, ending in one of these kind words,
#: or one of the longer forms below `_record_title`'s comment.
_RECORD_KINDS = frozenset(("meeting", "transcript", "call", "minutes", "notes", "agenda"))
#: A word before the kind word that makes the title about another meeting, or about a deadline, not this record.
_NOT_THIS_RECORD = _NOT_THIS_ONE | frozenset(("prior", "upcoming", "future", "deadline", "deadlines", "due"))
#: A word that doubts the event itself: its date is not known to be when anything happened. It refuses a title here and,
#: through `_NOT_A_PLACE`, the words after the clock.
_NOT_THIS_RECORD |= frozenset(("proposed", "provisional", "tentative", "unconfirmed", "possible", "potential",
                               "planned", "suggested", "maybe", "cancelled", "canceled", "postponed", "rescheduled",
                               "moved", "not", "tbc", "tbd"))
#: The same doubt in its other spellings: a date only held, awaited or about to change.
_NOT_THIS_RECORD |= frozenset(("pending", "awaiting", "hold", "pencilled", "penciled", "perhaps", "possibly",
                               "provisionally", "tentatively", "might", "postpone", "cancel", "cancellation",
                               "reschedule"))


#: The longer titles a person really writes over a date line (Metis G161, into v1.105). A title is still a record
#: phrase of one to four words ending in a kind word; two things may be added to it, each positive evidence of a
#: title rather than a sentence:
#:   - a NAME before it, of one to four words, and ONE separator: a colon with a space after it, or a spaced dash
#:     ("Garden Club: planning meeting", "Allotment society - annual meeting minutes"). So at most eight words, each
#:     side held to the four-word bound the short title already had; a name with a word that makes it a sentence
#:     or points elsewhere (`_NOT_A_PLACE`, which holds every doubt word) is no name;
#:   - LABELS with digits, from a closed list (`_LABEL`): "Q3 planning meeting", "Sprint 14 planning meeting". A
#:     label beside a month or weekday name is part of a date ("4 June meeting"), so no title.
_TITLE_SEPARATOR = re.compile(r":\s+|\s+[-–—]\s+")
#: A quarter or half ("Q3", "H1"), a financial year ("FY26", "FY2026"), a year ("2026"), or a number or ordinal of up
#: to three digits ("14", "3rd"). Nothing else with a digit in it (a clock time, a date) is a title word.
_LABEL = re.compile(r"q[1-4]|h[12]|fy\d{2}(?:\d{2})?|(?:19|20)\d{2}|\d{1,3}(?:st|nd|rd|th)?", re.I)


def _title_words(words):
    """True when each of `words` is a word of letters or a `_LABEL`, and no label stands with a month or weekday."""
    if not all(_WORD.fullmatch(word) or _LABEL.fullmatch(word) for word in words):
        return False
    return not (any(_LABEL.fullmatch(word) for word in words)
                and {word.lower() for word in words} & (set(_MONTHS) | set(_WEEKDAYS)))


def _title_name(text):
    """True when `text`, the part of a title before its separator, is a name: one to four title words, none of them
    (inner hyphens split) a word of `_NOT_A_PLACE`."""
    words = text.split()
    return 1 <= len(words) <= 4 and not _NOT_A_PLACE & {part.lower() for word in words for part in word.split("-")}


def _record_title(line):
    text = re.sub(r"^#{1,6}\s+", "", line.strip()).rstrip("#").strip()
    parts = _TITLE_SEPARATOR.split(text)
    if len(parts) > 2 or (len(parts) == 2 and not _title_name(parts[0])):
        return False
    if not _title_words([word for part in parts for word in part.split()]):
        return False
    words = parts[-1].split()
    if not 1 <= len(words) <= 4:
        return False
    words = [word.lower() for word in words]
    if _NOT_THIS_RECORD & {part for word in words[:-1] for part in word.split("-")}:  # "Not-confirmed meeting"
        return False
    return words[-1] in _RECORD_KINDS and not _NOT_THIS_RECORD & set(words[:-1])


def _day_line(value):
    """The ISO date when `value` is, whole, a calendar date with an optional weekday before it that agrees with it."""
    match = re.fullmatch(_WEEKDAY + r",?\s+(.+)", value, re.I)
    if not match:
        return _calendar_date(value)
    iso = _calendar_date(match.group(2))
    return iso if iso and _weekday_agrees(match.group(1), iso) else None


def _looks_dated(text):
    return bool(_ISO.search(text) or _DMY.search(text) or _MDY.search(text) or _NUMERIC.search(text))


def _unstopped(text):
    """`text` without the one full stop that may end a date line; a second one stays, so the line stays unread. The
    stop that ends "a.m." or "p.m." is the abbreviation's own (a sentence's stop merges with it), so it stays."""
    if text.endswith("..") or re.search(r"(?<![^\W_])[ap]\.m\.\Z", text, re.I):
        return text
    return text[:-1].rstrip() if text.endswith(".") else text


def _under_title_date(lines, today):
    """Shape 4: under a record title (`_record_title`), the next non-blank line that is only a date, or `Date: <date>`,
    or a meeting line (`_meeting_line`, its date, clock time and perhaps place): the date or stamp, or "doubt" when
    that line holds a date that is not only one whole possible date or meeting line, when another `Date:` line or
    meeting line in its block says something else, or when it is later than the filing day. None when the first line
    is not such a title, or the line under it holds no date (a date further down is never this one)."""
    filled = [(at, line.strip()) for at, line in enumerate(lines) if line.strip()]
    if len(filled) < 2 or not _record_title(filled[0][1]):
        return None
    at, line = filled[1]
    line = _unstopped(line)
    labelled = re.fullmatch(r"Date:\s*(.*)", line)
    iso = _day_line(labelled.group(1)) if labelled else (_day_line(line) or _meeting_line(line))
    if not iso:
        return "doubt" if labelled or _looks_dated(line) else None
    if _title_weekday_disagrees(filled[0][1], iso):
        return "doubt"
    day = iso[:10]
    # Another `Date:` line, or another line that is only a date, in the same block: it must say the same day.
    for other in map(_unstopped, map(str.strip, itertools.takewhile(str.strip, lines[at + 1:]))):
        again = re.fullmatch(r"Date:\s*(.*)", other.strip())
        if (again and _day_line(again.group(1)) != day) or _day_line(other.strip()) not in (None, day):
            return "doubt"
        # Another meeting line in the block: it must say the same date and time, or which one is the record's is not
        # known.
        if _meeting_line(other.strip()) not in (None, iso):
            return "doubt"
    return _not_ahead(iso, today) or "doubt"


#: The meeting line under a record title (Argus A226's hold at 207d7797f4): an optional weekday, the date, a clock
#: time (with AM or PM, or "a.m." or "p.m." with both dots, and a zone, as a pasted client writes them), then perhaps
#: a short place. The clock follows the date after a comma or "at", and the place follows the clock the same way:
#: "Thursday 4 June 2026, 7:00 pm, club room". A space alone before the clock is not this form ("2 June 2026 10:00"
#: stays unknown, as shape 4 left it).
_MEETING_LINE = re.compile(
    r"(?:" + _WEEKDAY + r",?\s+)?(.+?)(?:\s*,\s*|\s+at\s+)(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\s*([ap]m|[ap]\.m\.))?"
    r"(?:\s+([a-z]{1,4}))?(?:(?:\s*,\s*|\s+at\s+)(.+))?", re.I)
#: A word after the clock that makes the line a deadline, a range, a change or another meeting, not this one's time
#: and place. It starts from the title rule's own "not this record" words, so the two cannot drift apart.
_NOT_A_PLACE = _NOT_THIS_RECORD | frozenset(("following", "previously", "by", "until", "before", "from", "to",
                          "till", "or"))
#: Words that make the phrase a sentence about something else, however venue-like its end.
_NOT_A_PLACE |= frozenset(("at", "for", "of", "on", "in", "close", "closes", "closing"))
#: A weekday named after the clock: which day the meeting was is then not known.
_DAY_AFTER_THE_CLOCK = frozenset(name for name in _WEEKDAYS if len(name) > 3)
#: A weekday as a title writes one. "Sat" and "Sun" alone are ordinary words, so only their full names count.
_TITLE_DAYS = _DAY_AFTER_THE_CLOCK | frozenset(("mon", "tue", "wed", "thu", "fri"))
#: A day of a month with no year, as a title's deadline is written ("due 15 Dec", "by December 15").
_DAY_OF_MONTH = re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|"
                           r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?\b",
                           re.I)
#: What names a venue. The words after the clock are a place only when each comma-separated part of them is one of
#: these forms: up to three words ending in a venue word ("club room", "the library annex"), a numbered one ("Room 4",
#: "Studio B"), or a remote one. Any other run of words ("submissions close") leaves the line unread.
_VENUE = re.compile(
    r"(?:the\s+)?(?:[^\W\d_][\w'’&-]*\s+){0,3}(?:room|boardroom|classroom|hall|annexe?|library|kitchen|clubhouse|"
    r"pavilion|auditorium|theatre|theater|lounge|studio|suite|office|centre|center|building|church|school|cafe|café|"
    r"chambers|atrium|lobby|gym)"
    r"|(?:room|suite|studio|lab|office|building)\s+(?:\d{1,4}[a-z]?|[a-z])"
    r"|online|zoom|microsoft\s+teams|google\s+meet", re.I)


def _meeting_line(line):
    """The ISO stamp of a meeting line, at the precision it is written, or None. None too for a second date anywhere
    in the line, a wrong weekday, a one-digit hour with no AM or PM (7:00 may be morning or evening), a word after the
    clock that is no zone (and no separator before a place), words after the clock that name no venue (`_VENUE`, so
    no second clock either), or ones that name a weekday or say a word in `_NOT_A_PLACE`."""
    match = _MEETING_LINE.fullmatch(line)
    if not match or len(_date_spans(line)) != 1 or _NUMERIC.search(line):
        return None
    weekday, date, hour, minute, second, half, zone, place = match.groups()
    half = half.replace(".", "") if half else half   # "p.m." is "pm"
    iso = _calendar_date(date)
    if not iso or not _weekday_agrees(weekday, iso):
        return None
    if not half and len(hour) == 1:
        return None
    if place is not None and not all(_VENUE.fullmatch(part.strip()) for part in place.split(",")):
        return None
    words = {word.lower() for word in re.split(r"[\s,-]+", f"{zone or ''} {place or ''}") if word}
    if words & _NOT_A_PLACE or words & _DAY_AFTER_THE_CLOCK:
        return None
    return _clock_stamp(iso, hour, minute, second, half, zone)


def _doubting_title(line):
    """True when `line`, the first non-blank line, is a heading that doubts an event or its date: a Markdown heading of
    any level, or a plain line of at most eight words (the longest title `_record_title` reads) with no full stop at its
    end. Part by part (split at a colon or a spaced dash), with `_NOT_THIS_RECORD` (inner hyphens split):
      - a part naming a meeting record has a doubt word before the kind word or at its end ("Tentative meeting"), or a
        part that is nothing but doubt words stands beside it ("Planning meeting - cancelled");
      - a part doubts a date it names ("maybe Friday", "due 15 Dec").
    A heading that names no event or date is ordinary, whatever its words ("Next steps", "Future priorities")."""
    text = re.sub(r"^#{1,6}\s+", "", line.strip()).rstrip("#").strip()
    if not re.match(r"#{1,6}\s", line.strip()) and (len(text.split()) > 8 or text.endswith(".")):
        return False
    parts = _TITLE_SEPARATOR.split(text.lower())
    words = [re.findall(r"[^\W\d_]+", part) for part in parts]
    named = False
    for part, said in zip(parts, words):
        kinds = [at for at, word in enumerate(said) if word in _RECORD_KINDS]
        if kinds:
            named = True
            if _NOT_THIS_RECORD & set(said[:kinds[-1]]) or said[-1] in _NOT_THIS_RECORD:
                return True
        if _NOT_THIS_RECORD & set(said) and (_TITLE_DAYS & set(said) or _DAY_OF_MONTH.search(part)):
            return True
    return named and any(said and set(said) <= _NOT_THIS_RECORD for said in words)


def _title_weekday_disagrees(title, iso):
    """A weekday in the meeting part of the title (after its separator, never in the name before it) that is not the
    day of `iso`: which date is the meeting's is then not known."""
    text = re.sub(r"^#{1,6}\s+", "", title.strip()).rstrip("#").strip()
    said = re.findall(r"[^\W\d_]+", _TITLE_SEPARATOR.split(text)[-1].lower())
    return any(not _weekday_agrees(word, iso[:10]) for word in said if word in _TITLE_DAYS)


def source_date(path, *, today=None):
    """(date or None, basis) for a source file (independent review F2; Talos: when in doubt, unknown).

    `stated` only for: the Date header of an email header block at the top (or a pasted client's Date or Outlook
    Sent, with or without its forwarding line; a calendar date with no clock too); an explicit `Date:` line at the top
    (or a frontmatter `date:`); the document's own title, its first non-blank line as a level-one Markdown heading,
    where the date stands as the title's date; or the line under a meeting or transcript title that is only a date,
    or only its date, clock time and place (`_under_title_date`). Never a heading further down, never a text file's
    first sentence, never a date later than the filing day (`today`, the filing day, by default the clock's).
    `inferred` only from a date in the file's name when the text holds no date evidence of its own, and its title does
    not doubt its event (`_doubting_title`). Anything else, or any doubt, is `unknown`."""
    path = Path(path)
    today = today or datetime.date.today()
    name = _date_spans(path.stem)
    inferred = (_not_ahead(name[0][2], today), INFERRED) if len(name) == 1 and not _NUMERIC.search(path.stem) \
        else (None, UNKNOWN)
    inferred = inferred if inferred[0] else (None, UNKNOWN)
    if path.suffix.lower() not in TEXT_SUFFIXES:
        return inferred
    try:
        if path.stat().st_size > 4 * 1024 * 1024:
            return inferred
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return inferred
    lines = text.lstrip("﻿").splitlines()
    if lines and lines[0].strip() == "---":
        end = next((i for i, line in enumerate(lines[1:60], 1) if line.strip() == "---"), None)
        if end:
            # Every `date:` line counts, an empty or malformed one too: its value is the whole scalar, quoted or not.
            keyed = [re.fullmatch(r"date:\s*(?:'([^'#]*)'|\"([^\"#]*)\"|([^'\"#]*?))\s*(?:#.*)?", line)
                     for line in lines[1:end] if line.startswith("date:")]
            if not all(keyed):
                return None, UNKNOWN
            stated = [next(group for group in match.groups() if group is not None).strip() for match in keyed]
            if len(set(stated)) > 1:
                return None, UNKNOWN  # two `date:` keys that disagree: which is the source's own is not known
            if any(stated):
                value = stated[0]
                exact = (re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) and _valid(*value.split("-"))) or \
                    (re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:?\d{2})?", value)
                     and _valid(*value[:10].split("-")) and _valid_clock(value[10:]))
                value = _not_ahead(value, today) if exact else None
                return (value, STATED) if value else (None, UNKNOWN)
            lines = lines[end + 1:]
    found = _email_date(lines, today)
    if found is None:
        first = next((line for line in lines if line.strip()), "")
        found = _date_line(first.strip(), today)
        # Another `Date:` line in the same opening block that says something else: which is the source's own is not
        # known (the email route's rule, on this route; identical ones read as one).
        block = list(itertools.takewhile(str.strip, lines[lines.index(first):])) if first in lines else []
        others = {" ".join(line.strip()[len("date:"):].split()) for line in block
                  if line.strip().lower().startswith("date:")}
        if found not in (None, "doubt") and len(others) > 1:
            found = "doubt"
        if found is None and path.suffix.lower() in (".md", ".markdown") and re.match(r"^#\s", first):
            found = _title_date(first[1:].strip().rstrip("#").strip(), today)
        if found is None:
            found = _under_title_date(lines, today)
        # Under a title that doubts its event, a date in the file's name is as likely the proposed date, the deadline
        # or the other meeting's as the source's own: it is not `inferred` either (the builder's call, asked for by
        # Argus A226 at a0d83ca22c: "2026-02-03 proposed.txt" under "Tentative meeting" read 2026-02-03, inferred).
        if found is None and _doubting_title(first):
            found = "doubt"
    if found == "doubt":
        return None, UNKNOWN
    if found:
        return found, STATED
    return inferred


def _dated(record):
    date = record.get(DATE_KEY)
    basis = record.get(BASIS_KEY) or UNKNOWN
    if date in (None, "", "null") or basis == UNKNOWN:
        date = "unknown"
    return f"dated {date} (basis {basis})"


# --------------------------------------------------------------------------------------------------------------- #
# Filing                                                                                                           #
# --------------------------------------------------------------------------------------------------------------- #

def check_command(project_uid, uid, actor):
    return f"{PROJECT_TOOL} decisions {project_uid} check --source {uid} --as {actor}"


def listing_command(project_uid, actor):
    return f"{PROJECT_TOOL} decisions {project_uid} check --unchecked --as {actor}"


def record_command(project_uid, actor):
    return f'{PROJECT_TOOL} decisions {project_uid} record --text "<the decision>" --owner <name> --as {actor}'


def charter_of(source):
    """The uid of the project whose own charter the file `source` is, else None. All three must hold: it is exactly
    `<home>/README.md`; `<home>`'s folder marker is a project's; and the file's front matter says `charter_for`
    once, as one plain value equal to that project's uid. Anything that cannot be read is not a charter, so it is
    checked like any other source."""
    import yaml
    source = Path(source)
    marker = source.parent / ".tropo-studio" / ".tropo-folder.md"
    if source.name != "README.md" or source.is_symlink() or not marker.is_file():
        return None
    try:
        project = _front(marker)
        lines = source.read_text(encoding="utf-8-sig").splitlines()
        if project.get("type") != "project" or not lines or lines[0].rstrip() != "---":
            return None
        end = next(i for i, line in enumerate(lines[1:], 1) if line.rstrip() == "---")
        header = yaml.compose("\n".join(lines[1:end]), Loader=yaml.BaseLoader)  # every scalar stays text
        said = [value.value for key, value in header.value if key.value == "charter_for"]
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError, StopIteration, yaml.YAMLError):
        return None
    uid = str(project.get("uid"))
    return uid if said == [uid] else None


def _due_state(root, uid, source):
    """`unchecked`, or `text-unreadable` when the file's text cannot be read."""
    try:
        relative = Path(source).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        relative = str(source)
    return UNCHECKED if readable_text(root, uid, {"source_path": relative}) is not None else UNREADABLE


def exemption_lost(root, uid, source, record):
    """The changes a pair recorded as its project's charter needs once it is edited or moved: nothing while it
    still is one. Otherwise the record of the exemption goes and the source is due its check. A check state the
    pair already has always wins and is never set aside."""
    if not record.get(EXEMPT_KEY) or (not record.get(STATE_KEY) and charter_of(source)):
        return {}
    fields = {EXEMPT_KEY: None}
    if not record.get(STATE_KEY):
        fields[STATE_KEY] = _due_state(root, uid, source)
    return fields


class Unread:
    """One source a filing run filed whose type the extractor reads and whose text is not read yet: its uid, its file,
    the pass (`Filing`) that filed it, and the check line that pass printed for it (None when the bound of ten hid
    it, or when it has none). `due`: True when it was born `text-unreadable` (its project names a decision list);
    False when its project names none, so it carries no state and only its text is read and cached."""

    __slots__ = ("uid", "path", "filing", "text", "due")

    def __init__(self, uid, path, filing, text, *, due=True):
        self.uid, self.path, self.filing, self.text, self.due = uid, Path(path), filing, text, due

    def __repr__(self):
        return f"Unread({self.uid!r}, {str(self.path)!r}, shown={self.text is not None})"


class Tally:
    """The check lines of one filing RUN, however many passes it makes: one `bring` can finish an open named batch and
    file a fresh one, two filing passes (second independent read F6). The bound of ten and the one closing line (the
    listing command, or why nothing was marked) hold across all of them. A pass given a caller's tally adds its lines
    here and leaves the closing to the caller, who calls `close()` once after its last pass."""

    def __init__(self, *, pass_closes=False):
        self.lines, self.hidden, self.sources, self.filing, self.closed = [], 0, 0, None, False
        #: The sources this run filed that were born `text-unreadable` and that the extractor reads (f015a2ba031c
        #: slice 2): one `Unread` each, in filing order, so the caller can read their text once the index lock is
        #: released (`lib.read_after_filing`). Every pass of a run adds to the same list.
        self.unread = []
        #: A caller that keeps the tally only to read `unread` (continue, activation): the pass still closes it and
        #: puts the closing line in its own receipt, as a pass with no caller's tally does.
        self.pass_closes = pass_closes
        #: The closing line `close` added, if any, so a read after filing can recompute it in place.
        self.closing_line = None

    def close(self):
        """Add the run's closing line, once, and return every check line of the run in order."""
        if not self.closed and self.filing is not None:
            self.closed = True
            text = self.filing.closing_text()
            if text:
                self.lines.append(text)
                self.closing_line = text
        return list(self.lines)


class Filing:
    """One filing pass into one project: what each new source is born with, and the receipt's check lines."""

    def __init__(self, root, project_uid, actor, *, tally=None):
        self.root, self.project, self.actor = Path(root), project_uid, actor
        self.list_uid = named_list(self.root, project_uid)
        self.accepted, self.unreadable_list = 0, None
        if self.list_uid:
            try:
                self.accepted = len(accepted_rows(read_list(self.root, self.list_uid)[1]))
            except Exception as exc:  # noqa: BLE001 - a list that cannot be read: mark, and say why (skip visible)
                self.accepted, self.unreadable_list = None, str(exc)
        #: Any named list, with or without an accepted row: a source may change a decision or record a new one.
        self.due = bool(self.list_uid)
        #: The run's tally: this pass's own, or the caller's shared across its passes (then the caller closes it).
        self.owned = tally is None or tally.pass_closes
        self.tally = Tally() if tally is None else tally
        self.tally.filing = self
        self.printed = self.tally.lines

    def fields(self, path, uid):
        """The check keys a source filed now is born with."""
        path = Path(path)
        date, basis = source_date(path)
        fields = {DATE_KEY: date, BASIS_KEY: basis}
        if self.due and charter_of(path) == str(self.project):
            fields[EXEMPT_KEY] = CHARTER
        elif self.due:
            fields[STATE_KEY] = _due_state(self.root, uid, path)
        return fields

    def state_of(self, uid):
        from lib import import_pair
        entry = import_pair.entry_path(self.root, uid)
        return _front(entry).get(STATE_KEY) if entry.is_file() else None

    def line(self, uid):
        """The receipt text for one source filed (or reopened) this pass: '' or a newline and its check line. A source
        born `text-unreadable` whose type the extractor reads is kept on the tally's `unread`, shown or hidden."""
        self.tally.sources += 1
        state = self.state_of(uid)
        text = self.text_for(uid, state)
        shown = bool(text) and len(self.printed) < MAX_PRINTED
        if state == UNREADABLE:
            self._collect(uid, text if shown else None, due=True)
        elif state is None and not self.due:
            # No decision list, so no state is set (none is invented), but the file is still read, so its text is
            # cached for search and for a check once a list exists (Argus A230, 4297).
            self._collect(uid, None, due=False)
        if not text:
            return ""
        if not shown:
            self.tally.hidden += 1
            return ""
        self.printed.append(text)
        return "\n" + text

    def _collect(self, uid, text, *, due):
        from lib import import_pair
        if any(item.uid == uid for item in self.tally.unread):
            return
        entry = import_pair.entry_path(self.root, uid)
        front = _front(entry) if entry.is_file() else {}
        name = front.get("source_path") or front.get("original_path")
        if not name or Path(str(name)).suffix.lower() not in EXTRACTABLE_SUFFIXES:
            return
        path = Path(str(name))
        self.tally.unread.append(Unread(uid, path if path.is_absolute() else self.root / path, self, text, due=due))

    def text_for(self, uid, state):
        """The check line a source in `state` gets in this pass's receipt, or None for a state that gets none. The one
        builder: filing uses it at birth, and the read after filing for a source whose text it has just read."""
        if state == UNCHECKED:
            if self.accepted is None:
                text = (f"{LINE_PREFIX} {uid} is unchecked against the decisions of list {self.list_uid}, which "
                        f"cannot be read now ({self.unreadable_list}); check it with: "
                        f"{check_command(self.project, uid, self.actor)}")
            elif self.accepted == 0:
                text = (f"{LINE_PREFIX} {uid} is unchecked; the decision list {self.list_uid} has no decision in "
                        f"force yet, so check it for new decisions with: {check_command(self.project, uid, self.actor)}")
            else:
                noun = "decision" if self.accepted == 1 else "decisions"
                text = (f"{LINE_PREFIX} {uid} is unchecked against {self.accepted} {noun} in force; check it with: "
                        f"{check_command(self.project, uid, self.actor)}")
        elif state == UNREADABLE:
            text = (f"{LINE_PREFIX} {uid} is text-unreadable: its text cannot be read yet, so it cannot be checked "
                    "against the decisions; the project board lists it until its text can be read")
        else:
            return None
        return text

    def unreadable_text(self, uid, why):
        """The check line of a source left `text-unreadable` once its text was tried after filing, saying why."""
        return f"{LINE_PREFIX} {uid} is text-unreadable: {why}"

    def closing_text(self):
        """The run's last check line: the listing command past ten, or why nothing was marked; None for neither."""
        tally = self.tally
        if tally.hidden:
            return (f"{MORE_PREFIX} {tally.hidden} more filed sources are marked and not listed here; list every "
                    f"unchecked source with: {listing_command(self.project, self.actor)}")
        if tally.sources and not self.list_uid:
            return (f"{LINE_PREFIX} project {self.project} names no decision list, so a source filed here is not marked "
                    "for a decision check; the first decisions record creates the list: "
                    f"{record_command(self.project, self.actor)}")
        return None

    def closing(self):
        """The pass's closing line as receipt text ('' or a newline and the line), when the pass owns its tally; ''
        when the tally is the caller's, who closes it once after its last pass."""
        if not self.owned:
            return ""
        before = len(self.tally.lines)
        self.tally.close()
        return "".join("\n" + text for text in self.tally.lines[before:])


# --------------------------------------------------------------------------------------------------------------- #
# The state's one writer                                                                                           #
# --------------------------------------------------------------------------------------------------------------- #

def _pair(root, uid):
    """(sidecar path, entry path, entry front, sidecar front) of a filed source, or ValueError."""
    from lib import import_pair
    root = Path(root)
    entry = import_pair.entry_path(root, uid)
    record = _front(entry) if entry.is_file() else {}
    if str(record.get("uid")) != uid or record.get("type") != "external-artifact":
        raise ValueError(f"{uid} is not a filed source in this Studio")
    sidecar = root / str(record.get("source_sidecar") or "")
    if not record.get("source_sidecar") or not sidecar.is_file() \
            or not sidecar.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"the companion of {uid} is not on this machine")
    companion = _front(sidecar)
    if str(companion.get("uid")) != uid:
        raise ValueError(f"the companion of {uid} names another record")
    return sidecar, entry, record, companion


class IndexPending(ValueError):
    """A pair write that landed and whose index row did not follow (Argus A226's gate on 7e5c0db65a, filing AC4 and
    AC11). `pending` maps each source to the state BOTH files of its pair now carry; the message says that, never that
    the check stays open. `landed` is False when an earlier call made the write and this call's repair of the index row
    failed. `checked` and the board render repair the row (`repair_index`) before they report; the worksheet and the
    listing do not (AC3), so what they say names those two."""

    RERUN = "run the same command again, which refreshes it before it reports"
    ELSEWHERE = ("the project board's next render, or the next close of the source, refreshes it; this command runs "
                 "again as before")

    def __init__(self, pending, *, landed=True, remedy=RERUN):
        self.pending, self.landed = dict(pending), landed
        said = "; ".join(f"{uid} is {state} on both files of its pair" for uid, state in sorted(self.pending.items()))
        super().__init__(f"{said}: that write landed. Its index row could not be refreshed and is pending; {remedy}")


def _freshen(root, pending, *, landed=True):
    """Refresh the index rows of `pending` ({uid: the state its pair now carries}); IndexPending when the writer fails,
    by what it returns or by raising: the pair is already written either way."""
    root = Path(root)
    if not pending or not (root / "vault/00-index.jsonl").is_file():
        return
    from lib.project_inbox import _tool
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            status = _tool("tropo-rebuild-index").freshen_many(sorted(pending), root)
    except (Exception, SystemExit) as raised:  # a read error on one of the writer's own inputs
        raise IndexPending(pending, landed=landed) from raised
    if status:
        raise IndexPending(pending, landed=landed)


def index_follows(root, uid):
    """Whether the primary index is there and `uid`'s derived rows carry what its record carries now. Read-only, and
    True only on a row that was seen: a record or an index that cannot be found is never agreement (`stale_index` alone
    reports nothing stale for a Studio with no index)."""
    path = _record_path(root, uid)
    if path is None or not (Path(root) / "vault/00-index.jsonl").is_file():
        return False
    return not stale_index(root, {uid: _front(path)})


def stale_index(root, records):
    """The uids among `records` ({uid: record front matter}) whose derived index rows (the jsonl row, and the sqlite
    row when there is one) do not carry the decision-check state and checked version their record carries. Read-only;
    none when the Studio has no index."""
    import json
    import sqlite3
    root = Path(root)
    current = root / "vault/00-index.jsonl"
    if not records or not current.is_file():
        return []
    wanted = {uid: (record.get(STATE_KEY), record.get(VERSION_KEY)) for uid, record in records.items()}
    seen = {}
    with current.open(encoding="utf-8") as handle:
        for line in handle:
            if not any(uid in line for uid in wanted):
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and str(row.get("uid")) in wanted:
                seen[str(row["uid"])] = (row.get(STATE_KEY), row.get(VERSION_KEY))
    stale = {uid for uid, facts in wanted.items() if seen.get(uid) != facts}
    table = root / "vault/00-index.sqlite"
    if table.is_file():
        try:
            with contextlib.closing(sqlite3.connect(table.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                for uid in sorted(set(wanted) - stale):
                    found = db.execute("SELECT fm_json FROM entries WHERE uid=?", (uid,)).fetchone()
                    front = json.loads(found[0]) if found and found[0] else {}
                    if (front.get(STATE_KEY), front.get(VERSION_KEY)) != wanted[uid]:
                        stale.add(uid)
        except (sqlite3.Error, ValueError, TypeError):
            pass  # a table that cannot be read: the jsonl row decides
    return sorted(stale)


def repair_index(root, uids):
    """Refresh the index row of each of `uids` that carries a decision-check state its row does not (a pair write whose
    index refresh failed earlier), under the index write lock. Returns the uids it refreshed; IndexPending (not landed
    here) when the writer fails again. Nothing is written when every row already agrees."""
    from lib import index_surfaces
    root = Path(root).resolve()
    with index_surfaces.index_write_lock(root):
        records = {}
        for uid in (str(uid) for uid in uids):
            path = _record_path(root, uid)
            record = _front(path) if path is not None else {}
            if str(record.get("uid")) == uid and record.get(STATE_KEY):
                records[uid] = record
        try:
            stale = stale_index(root, records)
        except OSError as raised:
            raise IndexPending({uid: record.get(STATE_KEY) for uid, record in records.items()},
                               landed=False) from raised
        _freshen(root, {uid: records[uid].get(STATE_KEY) for uid in stale}, landed=False)
    return stale


def _torn(record, companion):
    """True when the pair's two files disagree on the check: a kill between the one write's two placements. The next
    write repairs the pair (second independent read F6), never a refusal for ever."""
    return any(record.get(key) != companion.get(key) for key in (STATE_KEY, VERSION_KEY))


def _agreed(record, companion):
    """The state a torn pair reads as. When the two files disagree and one says `checked`, the other wins: a check
    that only one file records is not a check, in either direction (second review of the fix round, F4: a reset
    killed after the companion was placed left the record `checked`). Otherwise the companion, placed first."""
    mine, theirs = record.get(STATE_KEY), companion.get(STATE_KEY)
    if mine == theirs:
        return mine
    if CHECKED in (mine, theirs):
        return theirs if mine == CHECKED else mine
    return theirs


def _move(root, uid, new, allowed_from):
    """Move one source's state, through the one atomic pair write and under the index write lock. True if it moved
    (or a torn pair was repaired to it)."""
    from lib import import_pair, index_surfaces
    root = Path(root).resolve()
    with index_surfaces.index_write_lock(root):
        sidecar, entry, record, companion = _pair(root, uid)
        current = _agreed(record, companion)
        if current == new and not _torn(record, companion):
            return False
        if current != new and current not in allowed_from:
            raise ValueError(f"{uid} is {current or 'not marked for a decision check'}; it cannot become {new}")
        import_pair.patch_pair(sidecar, entry, {STATE_KEY: new, VERSION_KEY: companion.get(VERSION_KEY)})
        _freshen(root, {uid: new})
        return True


def content_fingerprint(root, record):
    """The sha256 of the source's original bytes as they are now: the evidence reader's source hash (an imported
    text's own bytes; a document's original bytes, which its extracted text is checked against). None when the file
    is not on this machine."""
    import hashlib
    name = record.get("source_path") or record.get("original_path")
    if not name:
        return None
    path = Path(str(name))
    path = path if path.is_absolute() else Path(root) / path
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _recorded_fingerprint(record):
    return record.get("content_sha256") or (record.get("source_hash") if record.get("hash_function") == "sha256"
                                            else None)


RECEIPT_TYPE = "tropo.project.decisions_checked"
#: What a source-scoped receipt carries (f0152774be54 AC9 as amended): the same facts as the ordinary event's data.
RECEIPT_KEYS = ("project", "source", "source_sha256", "list", "accepted_rows", "proposals", "notified")
VERSION_KEY, RECEIPT_KEY = "decision_check_version", "decision_check_receipt"


def find_receipt_event(root, event_id):
    """The ordinary receipt event with this id, read back from the Studio's event files, or None. Read-only."""
    import json
    if not event_id:
        return None
    for stream in sorted((Path(root) / "vault/events").rglob("*.jsonl")):
        try:
            with stream.open(encoding="utf-8") as handle:
                for line in handle:
                    if event_id not in line:
                        continue
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict) and event_id in (event.get("id"), event.get("event_uid")):
                        return event
        except OSError:
            continue
    return None


def _same_project(root, source_uid, record, facts, what):
    """The receipt's project is one the source is filed in, and its list is that project's named decision list
    (second independent read F6): a receipt of another project's check, or of another list, closes nothing here."""
    from lib import governed_path
    project, list_uid = facts.get("project"), facts.get("list")
    if not (isinstance(project, str) and governed_path.is_governed_uid_shape(project)
            and in_project(root, project, record)):
        raise ValueError(f"{what} names a project {source_uid} is not filed in; its check stays open")
    if not list_uid or named_list(root, project) != list_uid:
        raise ValueError(f"{what} names a list that is not the decision list of project {project}; {source_uid}'s "
                         "check stays open")


def _proof(root, source_uid, fingerprint, event_id, receipt, record):
    """The durable receipt for THIS version of THIS source, in a project it is filed in and that project's decision
    list, or ValueError: without one the state never becomes checked (f01588146fda AC4 as amended). Exactly one of
    `event_id` (the ordinary event, already written and read back here) and `receipt` (the source-scoped receipt, to
    be kept on the pair's companion in the same write as the state)."""
    import json
    if (event_id is None) == (receipt is None):
        raise ValueError(f"no durable receipt was named for {source_uid}: name the written receipt event, or give the "
                         "source-scoped receipt to keep with the source; its check stays open")
    if event_id is not None:
        event = find_receipt_event(root, event_id)
        data = (event or {}).get("data") or {}
        if not event or event.get("type") != RECEIPT_TYPE:
            raise ValueError(f"no receipt event {event_id} is written in this Studio; {source_uid}'s check stays open")
        if data.get("source") != source_uid or data.get("source_sha256") != fingerprint:
            raise ValueError(f"receipt {event_id} is not for this version of {source_uid}; its check stays open")
        _same_project(root, source_uid, record, data, f"receipt {event_id}")
        return None
    if not isinstance(receipt, dict) or set(RECEIPT_KEYS) - set(receipt):
        raise ValueError(f"the scoped receipt for {source_uid} does not carry {', '.join(RECEIPT_KEYS)}; its check "
                         "stays open")
    if receipt.get("source") != source_uid or receipt.get("source_sha256") != fingerprint:
        raise ValueError(f"the scoped receipt is not for this version of {source_uid}; its check stays open")
    _same_project(root, source_uid, record, receipt, "the scoped receipt")
    return json.dumps({key: receipt[key] for key in RECEIPT_KEYS}, sort_keys=True, separators=(",", ":"))


def receipt_history(companion):
    """Every completed check's scoped receipt kept on the companion, in the order the checks closed. The key holds a
    JSON list; a single receipt object (the form the first builds wrote) reads as a history of one. Unreadable text
    reads as none."""
    import json
    raw = companion.get(RECEIPT_KEY)
    if not raw:
        return []
    try:
        kept = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    kept = [kept] if isinstance(kept, dict) else kept
    return [item for item in kept if isinstance(item, dict)] if isinstance(kept, list) else []


def _with_receipt(companion, scoped):
    """The companion's receipt history with this close's receipt added once (Argus A225's gate on 476be1ecb4: a second
    completed check never overwrites the first's proof; a retry adds nothing). JSON text, for the one pair write."""
    import json
    history, receipt = receipt_history(companion), json.loads(scoped)
    if receipt not in history:
        history.append(receipt)
    return json.dumps(history, sort_keys=True, separators=(",", ":"))


def mark_checked(root, source_uid, fingerprint, *, event_id=None, receipt=None):
    """Close the check of one version of one source: `unchecked` -> `checked`, only with a durable receipt for that
    version (lane B's `checked` writes it, then calls this; nothing else moves a source to `checked`).

    `fingerprint`: the content sha256 the worksheet printed for the version that was read (Argus A225, ruling 3).
    `event_id`: the ordinary `tropo.project.decisions_checked` event lane B wrote, read back here; its data must name
    this source and this `source_sha256`. Or `receipt`: the source-scoped receipt (a mapping of RECEIPT_KEYS) when the
    event's audience may not see the association; it is kept on the source's own pair, in the SAME atomic pair write
    as the state, so the state is never checked without it (and a failed write leaves the source pending).

    Under the index write lock, the lock a refresh writes under, the close is refused (ValueError, nothing written)
    unless the file's bytes now, the pair's recorded content, the fingerprint and the receipt are one version, and the
    receipt names a project the source is filed in and that project's decision list. A retry with the same receipt
    reconciles: it closes a version left pending, repairs a pair a kill left torn between its two files (the
    companion, placed first, is the authority), or answers "already checked".

    The scoped receipt is kept on the companion alone, the pair's authority, which the index never reads: the
    record's index row carries the state and the checked version, never the receipt (second independent read F6).

    Returns "checked", "already checked", or "not marked" for a source that carries no state (filed before this, or
    into a project that named no decision list). A source whose text cannot be read yet is refused."""
    from lib import import_pair, index_surfaces
    root = Path(root).resolve()
    with index_surfaces.index_write_lock(root):
        sidecar, entry, record, companion = _pair(root, source_uid)
        state = _agreed(record, companion)  # a torn pair reads as not checked, and the write below repairs it
        if state == UNREADABLE:
            raise ValueError(f"{source_uid} is text-unreadable: its text cannot be read yet, so its check cannot be "
                             "closed; make it readable and run the worksheet")
        if state not in (UNCHECKED, CHECKED):
            return "not marked"
        if state == UNCHECKED:
            partial = partial_reason(root, source_uid, record)
            if partial:  # a v1.106 `unchecked` workbook of labels: its figures were never read, so nothing is closed
                raise ValueError(f"{incomplete_text(record, partial)}, so its check cannot be closed; run the "
                                 "worksheet for what can be done")
        now = content_fingerprint(root, record)
        if now is None:
            raise ValueError(f"{source_uid}'s file is not on this machine, so no version of it can be closed")
        if str(fingerprint or "") != now:
            raise ValueError(f"{source_uid}'s content is now {now}, not the version that was checked "
                             f"({fingerprint}); its check stays open. Run the worksheet again and check what it lays "
                             "out now")
        if _recorded_fingerprint(record) != now:
            raise ValueError(f"{source_uid}'s file changed since it was filed and is not refreshed yet; its check "
                             "stays open. The next activation refreshes it; then run the worksheet again")
        scoped = _proof(root, source_uid, now, event_id, receipt, record)
        if state == CHECKED and companion.get(VERSION_KEY) in (None, now) and not _torn(record, companion):
            repair_index(root, [source_uid])  # an earlier close whose index refresh failed: its row follows now
            return "already checked"
        updates, kept = {STATE_KEY: CHECKED, VERSION_KEY: now}, {}
        if scoped is not None:
            kept[RECEIPT_KEY] = _with_receipt(companion, scoped)
        import_pair.patch_pair(sidecar, entry, updates, sidecar_only=kept)
        _freshen(root, {source_uid: CHECKED})
        return "checked"


def _principal(root, actor):
    """`--as` is self-asserted, as in the evidence reader and Orient: a principal uid; an agent name resolved as the
    project filing step resolves it (`pair_move.visible`: its activation pointer's `agent_uid`), else by Orient's
    rule; an unresolvable name is a viewer with no group."""
    from lib import agent_viewer      # an agent record uid is not who the access authority knows (f01516ae26fd)
    if re.fullmatch(r"[0-9a-f]{8}|[0-9a-f]{12}", str(actor)):
        return agent_viewer.viewer_uid_of_record(Path(root), str(actor))
    try:
        # The one resolver every project verb uses: an agent's slug, and a person's name or alias (second and third
        # read, F11 and F16: `--as mike` was a viewer with no group here while every other verb resolved it).
        from lib.project_inbox import _tool
        return str(_tool("tropo-project").actor_identity(Path(root), str(actor), None)[0])
    except Exception:  # noqa: BLE001 - not a name the project verbs resolve: the older rules below
        pass
    try:
        from lib import boot_identity
        activation = boot_identity.find_activation_file(Path(root), actor)
        declared = agent_viewer.agent_uid_of_activation(activation) if activation is not None else ""
        if declared:
            return agent_viewer.viewer_uid_of_record(Path(root), declared)
    except Exception:  # noqa: BLE001 - fall through to Orient's rule
        pass
    try:
        from lib.orient_boot_current import principal_for
        return str(principal_for(Path(root), actor))
    except Exception:  # noqa: BLE001
        return str(actor)


class Audience:
    """One reader, by the Studio's existing rules, the ones the evidence reader and the decision list's `show` use:
    the viewer projection (lib.viewer_projection) decides which records the reader may see, and the whole-source
    disclosure rule (lib.source_disclosure) which sources may be shown to them. Fail closed: a projection that cannot
    be read shows nothing.

    `visible`, instead of an actor, is an audience the caller has already resolved: a function from uids to the set of
    them it may see (the board passes the uids its whole audience may see). The disclosure rule then asks it."""

    def __init__(self, root, actor=None, *, visible=None):
        self.root, self._cited, self.ok = Path(root), {}, False
        try:
            from lib.source_disclosure import SourceDisclosure
            if visible is not None:
                self._see = lambda uids: set(visible(tuple(uids)))
            else:
                from lib import viewer_projection as vp
                viewer = vp.Viewer(principal_uid=_principal(root, actor))
                projection = vp.ViewerProjection.from_repo_root(self.root)

                def see(uids):
                    result = projection.filter_visible_uids(tuple(uids), viewer)
                    return set(result.value) if result.ok else set()
                self._see = see
            self.disclosure = SourceDisclosure(self.root, self._visible)
            self.ok = True
        except Exception:  # noqa: BLE001 - fail closed
            self.ok = False

    def _visible(self, uids):
        if not self.ok:
            return set()
        try:
            return self._see(uids)
        except Exception:  # noqa: BLE001 - fail closed
            return set()

    def sees(self, uids):
        """The reader may see every one of `uids` (the project and its decision list, before any row is read)."""
        uids = [str(uid) for uid in uids]
        return bool(uids) and not set(uids) - self._visible(uids)

    def may_read(self, uid, record, path=None):
        if not self.ok or uid not in self._visible((uid,)):
            return False
        from lib import import_pair
        paths = [path or import_pair.entry_path(self.root, uid)]
        original = record.get("source_path") or record.get("original_path")
        if original:
            original = Path(str(original))
            original = original if original.is_absolute() else self.root / original
            if original.exists():  # a removed original has nothing to disclose; the worksheet says it is gone
                paths.append(original)
        try:
            return not any(self.disclosure.declined(item) for item in paths)
        except Exception:  # noqa: BLE001 - fail closed
            return False

    def may_cite(self, source):
        """A decision row citing `source` may show its text, reason and evidence to this reader: the cited source is
        a governed record this reader may read, by the same two rules. Evidence naming no record shows nothing."""
        if source not in self._cited:
            path = _record_path(self.root, source) if isinstance(source, str) else None
            self._cited[source] = path is not None and self.may_read(source, _front(path), path)
        return self._cited[source]


def effective_state(root, record):
    """The one answer every reader gives (second independent read F2): the stored state, except that a `checked`
    source whose file no longer holds the checked version reads `unchecked` before any refresh has reset it (AC4: an
    old receipt never hides a new version), and a pair whose two files disagree reads as `_agreed` says (a `checked`
    that only one file records is not a check). The board, the listing and the worksheet all read this."""
    state = record.get(STATE_KEY)
    if state == CHECKED:
        name = record.get("source_sidecar")
        companion = Path(root) / str(name) if name else None
        if companion is None or not companion.is_file():
            return UNCHECKED  # the companion that would carry the proof of the check is not here
        state = _agreed(record, _front(companion))
    if (state == CHECKED and record.get(VERSION_KEY)
            and content_fingerprint(root, record) not in (None, record[VERSION_KEY])):
        return UNCHECKED
    return state


#: What `scoped_receipt` adds: which version the kept receipt belongs to (second independent read F6).
CURRENT_VERSION, EARLIER_VERSION = "the current version", "an earlier version"


def scoped_receipts(root, source_uid, *, actor):
    """Every scoped receipt kept on a source's pair (its companion), in the order the checks closed, for a reader the
    existing rules let read that source; [] for anyone else and for a source that keeps none. Read-only. Each carries
    `belongs_to`: "the current version" only for the receipt whose version is the one the source's check is closed
    for now; every other is "an earlier version" (history, kept under the source's own access and out of the index)."""
    try:
        _sidecar, _entry, record, companion = _pair(root, source_uid)
    except ValueError:
        return []
    if not companion.get(RECEIPT_KEY) or not Audience(root, actor).may_read(source_uid, record):
        return []
    closed = (companion.get(VERSION_KEY) if effective_state(root, record) == CHECKED
              and companion.get(STATE_KEY) == CHECKED else None)
    return [dict(kept, belongs_to=CURRENT_VERSION if closed and kept.get("source_sha256") == closed
                 else EARLIER_VERSION)
            for kept in receipt_history(companion)]


def scoped_receipt(root, source_uid, *, actor):
    """The one scoped receipt a reader asks for first: the one that closes the source's check as it is now, else the
    latest earlier one (history). None for a reader the rules refuse, and for a source that keeps none. `belongs_to`
    says which (see `scoped_receipts`, which returns them all)."""
    kept = scoped_receipts(root, source_uid, actor=actor)
    current = [item for item in kept if item["belongs_to"] == CURRENT_VERSION]
    return (current or kept or [None])[-1]


def fields_for_new_content(root, uid, source, record):
    """What a pair carries once its source's CONTENT has changed (Argus A225, ruling 3): its own date and basis read
    again from the new bytes, and, when it carries a decision-check state, `unchecked` (or `text-unreadable` when the
    new bytes cannot be read): the check of the earlier version does not cover this one; its receipt stays as
    history. Nothing for a pair that carries neither (filed before this, and into no project with decisions)."""
    fields = {}
    if record.get(BASIS_KEY) or record.get(STATE_KEY):
        date, basis = source_date(source)
        fields.update({DATE_KEY: date, BASIS_KEY: basis})
    fields.update(exemption_lost(root, uid, source, record))
    if record.get(STATE_KEY) in STATES:
        fields[STATE_KEY] = _due_state(root, uid, source)
    return fields


def reset_for_new_content(root, uid, sidecar, entry, source):
    """The activation refresh's step for a source whose content changed: `fields_for_new_content`, written through
    the one atomic pair write BEFORE the refresh writes the new content facts. A crash between the two leaves the
    source unchecked with its old facts, which the next activation refreshes: the visible direction, never a new
    version that reads as checked. Returns True when it wrote."""
    from lib import import_pair
    front = _front(sidecar)
    fields = fields_for_new_content(root, uid, source, front)
    if fields.get(DATE_KEY, "") is None and front.get(DATE_KEY) in (None, ""):
        # Unknown before and after: nothing to change. (`location_bytes` reads "set to None" as "remove", and a null
        # it then does not remove fails its own round-trip check.) A known date becoming unknown is removed, which
        # reads as unknown, as a legacy pair's does.
        fields.pop(DATE_KEY)
    if not fields:
        return False
    return import_pair.patch_pair(sidecar, entry, fields)


def refresh_unreadable(root, uids, *, pending=None):
    """AC11: each named source marked `text-unreadable` whose text can now be read moves to `unchecked`, through the
    same writer. Returns the uids it moved. A move whose index refresh fails has still moved, and the others are still
    tried: the failures are added to `pending` ({uid: state}) when the caller gives one, else raised together as one
    IndexPending once every source has been tried."""
    moved, failed = [], {}
    for uid in uids:
        try:
            _sidecar, _entry, record, _companion = _pair(root, uid)
        except ValueError:
            continue
        if record.get(STATE_KEY) == UNREADABLE and readable_text(root, uid, record) is not None:
            try:
                if _move(root, uid, UNCHECKED, (UNREADABLE,)):
                    moved.append(uid)
            except IndexPending as exc:
                moved.append(uid)
                failed.update(exc.pending)
    if failed and pending is None:  # the worksheet and the listing, which repair no index row
        raise IndexPending(failed, remedy=IndexPending.ELSEWHERE)
    if pending is not None:
        pending.update(failed)
    return moved


# --------------------------------------------------------------------------------------------------------------- #
# The board's section                                                                                              #
# --------------------------------------------------------------------------------------------------------------- #

def _label(value):
    return (str(value or "").replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]").replace("<", "&lt;")
            .replace(">", "&gt;").replace("\n", " ").replace("\r", " "))


def board_section(project_uid, list_uid, records, *, link=None, list_problem=None, list_shown=True):
    """PURE. The board's decision-check section from the project's member records (frontmatter dicts the board has
    already read and filtered for its audience): each filed source still unchecked, with its filing date, and
    separately each whose text cannot be read yet. A project that names no decision list gets the sentence saying so
    and how the list is created; a list that cannot be read (`list_problem`) gets that said. A named list with no
    accepted decision is no exception: its sources are marked and listed like any (they may hold new decisions).
    Otherwise the section is absent (no lines) when nothing is unchecked or unreadable. `link(uid)`, when given,
    links a title. `list_shown` False (the audience may not see the list): the list is named only as "the project's
    decision list", with no uid and no detail of why it cannot be read (second review of the fix round, F6)."""
    heading = ["## Decision checks", ""]
    the_list = f"the decision list `{list_uid}`" if list_shown else "the project's decision list"
    if list_problem and not list_shown:
        list_problem = "it is not available to this board's readers"
    if not list_uid:
        return heading + [f"This project names no decision list, so the sources filed here are not marked for a "
                          f"decision check. The first decisions record creates the list and names it: "
                          f"`{record_command(project_uid, '<you>')}`", ""]
    sources = [r for r in records if r.get("type") == "external-artifact"]
    waiting = sorted((r for r in sources if r.get(STATE_KEY) == UNCHECKED and not r.get(INCOMPLETE_FIELD)),
                     key=lambda r: (str(r.get("created", "")), str(r.get("uid"))))
    # A source marked `unchecked` whose text is known to be only part of its file (a v1.106 workbook of labels) is
    # listed with the ones that cannot be checked, with its reason, and offered no command that would be refused.
    unreadable = sorted((r for r in sources if r.get(STATE_KEY) == UNREADABLE
                         or (r.get(STATE_KEY) == UNCHECKED and r.get(INCOMPLETE_FIELD))),
                        key=lambda r: (str(r.get("created", "")), str(r.get("uid"))))
    notes = []
    if list_problem:
        notes = [f"{the_list[0].upper()}{the_list[1:]} cannot be read now ({_label(list_problem)}), so every source "
                 "filed here is marked for a check until it can be read and the check is run.", ""]
    if not waiting and not unreadable and not notes:
        return []

    def title(record):
        text = _label(record.get("title") or record.get("uid"))
        target = link(str(record.get("uid"))) if link else None
        return f"[{text}]({target})" if target else text

    out = list(heading) + notes
    if waiting:
        out += [f"Filed sources awaiting a check against the decisions in {the_list}:", ""]
        for record in waiting:
            uid = str(record.get("uid"))
            out.append(f"- {title(record)} — `{uid}` — filed {_label(record.get('created'))} — {_dated(record)} — "
                       f"not yet checked: `{check_command(project_uid, uid, '<you>')}`")
        out.append("")
    if unreadable:
        out += ["Filed, but their text cannot be read yet, so they cannot be checked:", ""]
        for record in unreadable:
            uid = str(record.get("uid"))
            head = "text-unreadable: " if record.get(STATE_KEY) == UNREADABLE else ""
            said = (f"{head}{_label(incomplete_text(record, record[INCOMPLETE_FIELD]))}"
                    if record.get(INCOMPLETE_FIELD) else
                    f"{head}{NO_TEXT}" if record.get(NO_TEXT_FIELD) else f"text cannot be read yet; {remedy(record)}")
            out.append(f"- {title(record)} — `{uid}` — filed {_label(record.get('created'))} — {_dated(record)} — "
                       f"{said}")
        offer = older_readings_offer((record, record.get(INCOMPLETE_FIELD)) for record in unreadable)
        if offer:
            out += ["", offer]
        out.append("")
    return out


def board_lines(root, project_uid, members, *, visible, link=None, apply=True, pending=None):
    """The board's section for the project's members (uids the board already walked): first any source whose text has
    become readable moves to `unchecked` (AC11), and any index row an earlier pair write left behind is refreshed; then
    the pure section over the records as they are.

    `visible` is the board's audience, required so that forgetting it fails loudly rather than naming a source: a
    function from uids to the set of them the whole audience may see (the board's `allowed` intersection). A member it
    leaves out, or one the whole-source disclosure rule declines for that audience, is not named (second independent
    read F1), by the same rules the worksheet and the listing apply.

    `pending`: when given (a dict), a pair written whose index row could not be refreshed is added to it ({uid: the
    state its pair now carries}) and the section is still built from the pair, so the board shows what persisted; the
    caller reports it, and its next render refreshes the row. Without it such a failure raises IndexPending."""
    root = Path(root)
    audience = Audience(root, visible=visible)
    shown = []
    for uid in (str(uid) for uid in members):
        path = _record_path(root, uid)
        record = _front(path) if path is not None else {}
        if str(record.get("uid")) == uid and audience.may_read(uid, record, path):
            shown.append(uid)
    if apply:  # a preview render writes nothing, the pair included
        failed = {}
        refresh_unreadable(root, shown, pending=failed)
        try:
            repair_index(root, [uid for uid in shown if uid not in failed])
        except IndexPending as exc:
            failed.update(exc.pending)
        if failed and pending is None:
            raise IndexPending(failed)
        if pending is not None:
            pending.update(failed)
    records = []
    for uid in shown:
        record = _front(_record_path(root, uid))
        # A checked source whose file changed before any refresh reads unchecked: the one answer (effective_state).
        state = effective_state(root, record)
        extra = ({INCOMPLETE_FIELD: incomplete_reason(root, uid, record), NO_TEXT_FIELD: found_no_text(root, record)}
                 if state == UNREADABLE
                 else {INCOMPLETE_FIELD: partial_reason(root, uid, record)} if state == UNCHECKED else {})
        records.append(dict(record, **{STATE_KEY: state}, **extra))
    list_uid = named_list(root, project_uid)
    problem = None
    if list_uid:
        try:
            read_list(root, list_uid)
        except Exception as exc:  # noqa: BLE001 - said on the board, never a failed render
            problem = str(exc)
    shown = bool(list_uid) and audience.sees([list_uid])  # the list is named only to an audience that may see it
    return board_section(project_uid, list_uid, records, link=link, list_problem=problem, list_shown=shown)


# --------------------------------------------------------------------------------------------------------------- #
# The worksheet                                                                                                    #
# --------------------------------------------------------------------------------------------------------------- #

def _one_line(value):
    return " ".join(str(value or "").split())


def _cited(row):
    """The source a row's evidence cites, or None for a row that cites nothing (every row `record` writes)."""
    evidence = row.get("item_evidence")
    if evidence in (None, "", [], {}):
        return None
    # A mapping with no `source`, or a null one, names nothing that can be judged: withheld, as other unusable
    # evidence is (second review of the fix round, F5).
    source = evidence.get("source") if isinstance(evidence, dict) else None
    return source if isinstance(source, str) and source else ""


def _withheld(row, audience):
    """True when the row cites a source this reader may not see: its text, reason, evidence, source uid and line span
    are then not shown (the decision list's `show` rule, f0152774be54 AC4 as amended; second independent read F1).
    Evidence that is not an evidence object names no source that can be judged, so it is withheld too."""
    source = _cited(row)
    return source is not None and not audience.may_cite(source)


def _withheld_text():
    from lib.source_disclosure import DECLINED_MESSAGE
    return f"(withheld: {DECLINED_MESSAGE})"


def _accepted_line(row, audience):
    body = _withheld_text() if _withheld(row, audience) else _one_line(row.get("item_text"))
    return (f"  {row.get('item_id')}  owner {row.get('item_owner') or 'unknown'}  accepted "
            f"{row.get('item_accepted_at') or 'unknown'}  {body}")


def _proposal_line(row, audience):
    concerns = (f"proposes replacing {row['item_relates_to']}" if row.get("item_relates_to")
                else "proposes a new decision")
    head = f"  {row.get('item_id')}  {concerns}  owner {row.get('item_owner') or 'unknown'}"
    if _withheld(row, audience):
        return f"{head}  {_withheld_text()}"
    evidence = row.get("item_evidence")
    if isinstance(evidence, dict):
        span = f"source {evidence.get('source')} lines {evidence.get('first_line')}-{evidence.get('last_line')}"
    else:
        span = "cites no source"
    return f"{head}  {span}  {_one_line(row.get('item_text'))}"


#: How far up the folder chain a source's membership is followed (the board's subtree walk reaches as deep).
MEMBER_DEPTH = 6


def _parents(value):
    return [value] if isinstance(value, str) else [str(item) for item in (value or [])]


def _within(project_uid, parents, parents_of):
    """True when the project is reached from `parents` along member_of, through folders, within MEMBER_DEPTH. A
    direct edge is not required: a full pair re-render (tropo-import-batch refresh) drops a filed source's direct
    project edge and keeps its folder's (found by this lane, pre-existing on the base), and the board walks the
    subtree, so the worksheet does too."""
    seen, frontier = set(), list(parents)
    for _ in range(MEMBER_DEPTH):
        if project_uid in frontier:
            return True
        seen.update(frontier)
        frontier = [p for uid in frontier for p in parents_of(uid) if p not in seen]
        if not frontier:
            return False
    return project_uid in frontier


def in_project(root, project_uid, record):
    def parents_of(uid):
        path = _record_path(root, uid)
        return _parents(_front(path).get("member_of")) if path else []
    return _within(project_uid, _parents(record.get("member_of")), parents_of)


def project_sources(root, project_uid):
    """uid -> record of every filed source in the project (directly, or through its folders), found in the current
    index and then read from each record's own file (the state is read from the file, never from a copy)."""
    from lib import index_surfaces
    root = Path(root)
    surface = root / "vault" / index_surfaces.CURRENT_INDEX_NAME
    found = {}
    if not surface.is_file():
        return found
    rows = list(index_surfaces.read_jsonl_strict(surface))
    parents = {str(row.get("uid")): _parents(row.get("member_of")) for row in rows}
    for row in rows:
        uid = str(row.get("uid"))
        if row.get("type") == "external-artifact" and _within(project_uid, parents[uid], lambda u: parents.get(u, [])):
            path = _record_path(root, uid)
            if path is not None:
                found[uid] = _front(path)
    return found


#: The one refusal for a caller who may not read the project or its decision list: it names no list, row or source.
UNAVAILABLE = "is unavailable to this caller; nothing is laid out"


def _listing(root, project_uid, actor, out):
    audience = Audience(root, actor)
    list_uid = named_list(root, project_uid) if audience.sees([project_uid]) else None
    if not audience.sees([project_uid] + ([list_uid] if list_uid else [])):
        out(f"decisions check --unchecked: project {project_uid} {UNAVAILABLE}")
        return 1

    def readable_sources():
        return {uid: record for uid, record in project_sources(root, project_uid).items()
                if audience.may_read(uid, record)}
    refresh_unreadable(root, list(readable_sources()))
    sources = {uid: dict(record, **{STATE_KEY: effective_state(root, record)})  # the one answer (F2)
               for uid, record in readable_sources().items()}
    waiting = [(uid, r) for uid, r in sorted(sources.items()) if r.get(STATE_KEY) == UNCHECKED]
    unreadable = [(uid, r) for uid, r in sorted(sources.items()) if r.get(STATE_KEY) == UNREADABLE]
    # A v1.106 filing left a labels-only workbook `unchecked`: it is listed as it is, said incomplete, with no command
    # that would only be refused (independent read 2, F1).
    partial = {uid: reason for uid, r in waiting if _file_present(root, r)
               for reason in [partial_reason(root, uid, r)] if reason}
    out(f"decisions check --unchecked: project {project_uid}: {len(waiting) - len(partial)} unchecked, "
        f"{len(unreadable) + len(partial)} whose text cannot be read yet")
    # The reasons are found once, before the header's offer, and used again for each line below (no second read).
    unreadable_reasons = {uid: incomplete_reason(root, uid, record) for uid, record in unreadable}
    offer = older_readings_offer([(sources[uid], reason) for uid, reason in partial.items()]
                                 + [(sources[uid], reason) for uid, reason in unreadable_reasons.items()])
    if offer:
        out(f"  {offer}")
    for uid, record in waiting:
        if not _file_present(root, record):
            out(f"  {uid}  unchecked  {_one_line(record.get('title'))}  its file is not on this machine (removed or "
                "moved away); the next activation records where it went")
            continue
        if uid in partial:
            out(f"  {uid}  unchecked  {_one_line(record.get('title'))}  {incomplete_text(record, partial[uid])}")
            continue
        out(f"  {uid}  unchecked  {_one_line(record.get('title'))}  {_dated(record)}  check it with: "
            f"{check_command(project_uid, uid, actor)}")
    for uid, record in unreadable:
        reason = unreadable_reasons[uid]
        said = incomplete_text(record, reason) if reason else "its text cannot be read yet"
        out(f"  {uid}  text-unreadable  {_one_line(record.get('title'))}  {said}")
    return 0


def worksheet(root, project_uid, source_uids, actor, out=print):
    """Lay out the decisions in force, the open proposals and each named source, with the rule on dates, for an agent
    to read and judge. On sources whose readability has not changed it writes nothing (AC3 as amended, e39b9bdedb);
    AC11's move of a previously unreadable source whose text can now be read is the one write it may make. Returns
    the exit code: 1 when any named source was refused."""
    root = Path(root)
    audience = Audience(root, actor)
    # The caller must be able to read the project, and then its decision list, before anything of either is read or
    # said (the decision list's `show` rule; second independent read F1). One refusal for both, naming no list.
    if not audience.sees([project_uid]):
        out(f"decisions check: project {project_uid} {UNAVAILABLE}")
        return 1
    list_uid = named_list(root, project_uid)
    if not list_uid:
        out(f"decisions check: project {project_uid} names no decision list, so there is nothing to check against; "
            f"the first decisions record creates it: {record_command(project_uid, actor)}")
        return 1
    if not audience.sees([project_uid, list_uid]):
        out(f"decisions check: project {project_uid} {UNAVAILABLE}")
        return 1
    try:
        header, rows = read_list(root, list_uid)
    except Exception as exc:  # noqa: BLE001 - said, and nothing laid out against a list that cannot be read
        out(f"decisions check: the decision list {list_uid} of project {project_uid} cannot be read now ({exc}), so "
            "nothing is laid out; the sources stay marked until it can be read")
        return 1
    laid, refused = [], []
    for uid in source_uids:
        try:
            _sidecar, _entry, record, _companion = _pair(root, uid)
        except ValueError:
            refused.append((uid, None, f"{uid} is not a source filed in this project; nothing is laid out for it"))
            continue
        # The reader and membership FIRST: a source this reader may not see, or another project's, reads exactly as a
        # uid that is no source here (no title, fingerprint or other fact), and nothing moves (review F7; AC3 as
        # revised: the existing viewer rules apply to every source-derived field and to the printed commands).
        if not audience.may_read(uid, record) or not in_project(root, project_uid, record):
            refused.append((uid, None, f"{uid} is not a source filed in this project; nothing is laid out for it"))
            continue
        if record.get(STATE_KEY) == UNREADABLE and refresh_unreadable(root, [uid]):
            _sidecar, _entry, record, _companion = _pair(root, uid)  # AC11: its text became readable
        if not _file_present(root, record):
            refused.append((uid, record, "its file is not on this machine (removed or moved away), so nothing is "
                                         "laid out for it; the next activation records where it went"))
            continue
        lines = readable_text(root, uid, record) if record.get(STATE_KEY) != UNREADABLE else None
        reason = partial_reason(root, uid, record) if lines is None else None
        if reason:
            # The state is said as it is: a v1.106 workbook of labels reads `unchecked` and is just as incomplete.
            head = "state text-unreadable: " if record.get(STATE_KEY) == UNREADABLE else ""
            refused.append((uid, record, f"{head}{incomplete_text(record, reason)}, so it is not laid out for a "
                                         "check; the text read from it is only part of the file"))
            continue
        if lines is None and found_no_text(root, record):
            refused.append((uid, record, f"state {record.get(STATE_KEY)}: {NO_TEXT}, so it is not laid out for a check"))
            continue
        if lines is None:
            refused.append((uid, record, f"state {record.get(STATE_KEY)}: its text cannot be read yet, so it is not "
                                         f"laid out for a check; {remedy(record)}, and then this worksheet lays it "
                                         "out"))
            continue
        laid.append((uid, record, lines))
    if laid:
        project = _front(_record_path(root, project_uid) or "")
        in_force, proposals = accepted_rows(rows), open_proposals(rows)
        out(f"decisions check: project {project_uid} ({_one_line(project.get('title'))}), decision list {list_uid}")
        out("This lays the decisions and the sources side by side; it does not judge. Read each source against every "
            "decision, propose where the source changes one, and close the check whatever you found.")
        out("Finding the decisions is your reading, not the tool's: where a source states a new decision someone "
            "made (a choice, not an action item or a task), propose it with the `new` command, citing at most "
            "five lines that state it, and its owner if the source names one.")
        out(DATE_RULE)
        out("")
        out(f"Decisions in force ({len(in_force)}, in list order):")
        for row in in_force:
            out(_accepted_line(row, audience))
        if not in_force:
            out("  (none)")
        out("")
        out(f"Open proposals ({len(proposals)}; already proposed, so not proposed again):")
        for row in proposals:
            out(_proposal_line(row, audience))
        if not proposals:
            out("  (none)")
        for uid, record, lines in laid:
            out("")
            out(f"Source {uid}: {_one_line(record.get('title'))}")
            fingerprint = content_fingerprint(root, record)
            out(f"  state {effective_state(root, record) or 'not marked'}  lines {len(lines)}  {_dated(record)}")
            out(f"  content sha256 {fingerprint} (the version laid out here; the close names it, and a close of "
                "another version is refused)")
            if _recorded_fingerprint(record) not in (None, fingerprint):
                out("  its file changed since it was filed or last refreshed: a close waits until the next activation "
                    "refreshes it; then run this worksheet again")
            out(f"  read it:  {READER_TOOL} --as {actor} read {uid} 1 {max(1, min(len(lines), READ_MAX))}")
            if len(lines) > READ_MAX:  # one read shows 65 lines (independent review F8)
                out(f"  it has {len(lines)} lines; read on with {READER_TOOL} --as {actor} read {uid} {READ_MAX + 1} "
                    f"{READ_MAX}, and so on to line {len(lines)}")
            out(f"  propose:  {PROJECT_TOOL} decisions {project_uid} propose --replaces <row-id> --text \"<the decision "
                f"as this source would change it>\" --source {uid} --first-line <N> --last-line <M> --why \"<one "
                f"line>\" --as {actor}")
            out(f"  new:      {PROJECT_TOOL} decisions {project_uid} propose [--owner <name>] --text \"<the new "
                f"decision>\" --source {uid} --first-line <N> --last-line <M> --why \"<one line>\" --as {actor}")
            out(f"  close:    {PROJECT_TOOL} decisions {project_uid} checked --source {uid} --fingerprint "
                f"{fingerprint} --as {actor}")
    for uid, record, why in refused:
        out("")
        title = f": {_one_line(record.get('title'))}" if record else ""
        out(f"Source {uid}{title}")
        out(f"  {why}")
    return 1 if refused else 0


def main(argv=None, *, root=None, project=None):
    """`decisions <project> check --source <uid> [--source <uid> ...] --as <actor>`, or `--unchecked` to list every
    unchecked source. Talos mounts it under tropo-project.py with `root` and `project` given; standalone it takes
    --studio and --project."""
    parser = argparse.ArgumentParser(prog="decisions <project> check",
                                     description="Lay out a filed source beside the project's decisions (read-only).")
    parser.add_argument("--studio", default=None)
    parser.add_argument("--project", default=None)
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--unchecked", action="store_true", help="list every unchecked source of the project")
    parser.add_argument("--as", dest="actor", required=True)
    args = parser.parse_args(argv)
    root = Path(root or args.studio or Path(__file__).resolve().parents[3]).resolve()
    project = project or args.project
    if not project:
        parser.error("name the project")
    if args.unchecked:
        if args.source:
            parser.error("--unchecked lists the project's sources; name sources without it")
        return _listing(root, project, args.actor, print)
    if not args.source:
        parser.error("name a filed source with --source <uid>, or list them with --unchecked")
    return worksheet(root, project, list(dict.fromkeys(args.source)), args.actor, print)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.exit(main())
