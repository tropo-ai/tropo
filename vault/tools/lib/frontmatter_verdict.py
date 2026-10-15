"""The strict-parse verdict of a front matter, and the hash of the bytes it was taken on (task f01565bfd042; A213 2584, 2588,
evt 139, 2603, 2604; Metis 641, 665).

THE DEFECT THIS CURES: two readers of one fact. The indexer reads a record's fields with tolerant line matchers, so a file whose
front matter is not valid YAML still gets an ordinary row (the fixture `a0e0f101` reads as `type: note` because its title holds
`: ` inside a plain scalar). The board parser (`lib/roadmap._split_frontmatter`, behind `work_view.release_plan_records` and
`find_roadmap_sources`) reads the same file strictly and calls it an UNREADABLE plan or roadmap. Nothing in the row said they
disagree, so a reader that wanted the unreadable files had to parse every candidate itself.

WHAT THE INDEX NOW RECORDS, on every row `process_file` writes whose bytes MENTION a trigger word (A213 evt 139: stamp the
mentioning rows only, so that the fallback is per row and a Studio with few such rows pays for few). Three COMPUTED keys, in the
reserved underscore namespace (Metis 665): `reflect_frontmatter` never copies a `_`-prefixed front-matter key, so a record whose own
front matter carries `fm_parse`, `fm_sha256` or `fm_type` keeps them as ordinary fields and can never forge a computed one:

    _fm_parse    "ok" if the strict reader parses the front matter to a mapping, "unreadable" if it raises
                 `UnreadableRoadmap` (no opening fence, no closing fence, invalid YAML, or not a mapping)
    _fm_sha256   the sha256 (hex) of the exact text the verdict was taken on: the front matter slice
                 `roadmap.frontmatter_slice` cuts, or, when there is no slice, the whole text
    _fm_type     (only when _fm_parse is "ok") the `type` the STRICT reader reads, as the board's finders compare it:
                 `str(front.get("type") or "").strip()` (`strict_type`)

The key names are `KEY_PARSE`, `KEY_SHA256`, `KEY_TYPE`: the indexer writes them and the board reads them through these constants.

`_fm_type` is the same defect one field over. The row's own `type` is read by the tolerant matcher, and the two readers disagree on a
front matter that parses perfectly well: `type: !!str release-plan` and `type: &t release-plan` (the row's type keeps the tag or the
anchor), `type: >-` over a folded line (the row's type is `>-`), and a repeated `type:` key (the matcher keeps the FIRST, YAML the
LAST). Each is a release-plan to `release_plan_records` and something else to the index. Without `_fm_type`, "the verdict is ok" would
not say that the file is not a plan; with it, a reader that skips a row on `ok` + a matching hash + `_fm_type` not a trigger word skips
exactly the files the finders would reject (A213 2603: approved).

"Mentions" is ONE predicate, `mentions(line)`, on the bytes of an index row as the index writer writes it: the indexer calls it
(through `row_mentions`) to decide which rows to stamp, and the board's `_IndexView` calls it on each line it reads to decide which
rows are candidates. A mentioning row WITHOUT the keys is an old or mixed index: its reader parses it from source. A row that does
not mention a word is not a candidate for the board's finders and carries no stamp.

The rows of the tool family (`vault/tools/*.py`, built by `process_tool_file` from a docstring header, not by `process_file`) are
not stamped: their text has no front matter at byte 0, so the strict reader's verdict would be "unreadable" for each, which is what a
row with no verdict already means to the board (parse it from source). On this vault four such rows mention a word; the board reads
each from source and rejects it (a test of the real vault's finders against the full computation holds that).

A reader may rely on `_fm_parse == "ok"` only together with a `_fm_sha256` equal to the hash of the CURRENT file's slice
(`front_sha256`): a file edited since the index was built has another hash and is parsed from source, exactly as before.

SINGLE SOURCE, BY CONSTRUCTION. The cut is `roadmap.frontmatter_slice` and the parse is `roadmap.parse_frontmatter_slice`; this
module adds neither a splitter nor a parser. The words are `TRIGGER_WORDS` and the mention test is `mentions`, one list and one
predicate that the indexer (which stamps) and the board's `_IndexView` (which finds) both call. The indexer and the board both call
`verdict` / `front_sha256`. The text must be read the way the board reads it (`Path.read_text(encoding="utf-8", errors="replace")`,
which translates CRLF), or the hashes would differ for the same file.

`lib.roadmap` (and through it the YAML loader) is imported INSIDE the two functions that cut or parse, not at the top: the board's
cheap path imports this module on every call to read two words and must not pay for a YAML loader to do it.
"""
from __future__ import annotations

import hashlib
import json

OK, UNREADABLE = "ok", "unreadable"

#: The computed keys of a stamped row. Underscore-prefixed: never reflected from a front matter (Metis 665).
KEY_PARSE, KEY_SHA256, KEY_TYPE = "_fm_parse", "_fm_sha256", "_fm_type"

#: The words whose presence in an index row's bytes makes it a candidate for the board's plan and roadmap finders. ONE list:
#: `process_file` stamps the rows that mention one, and `release_board_refresh._IndexView` finds the rows that mention one.
TRIGGER_WORDS = ("release-plan", "roadmap")


def mentions(line: bytes) -> tuple:
    """The trigger words that occur anywhere in the bytes of ONE index row, as the index writer writes it. The one mention
    predicate: the indexer stamps the rows for which this is not empty, and the board reads those rows as candidates."""
    return tuple(word for word in TRIGGER_WORDS if word.encode() in line)


def row_mentions(record: dict, file_name: str = "") -> bool:
    """True when `record`, encoded as the index writer encodes it (`lib/index_surfaces._encode_jsonl_rows`: compact JSON), is a row
    for which `mentions` is not empty. A record that cannot be encoded is treated as mentioning: stamping is the safe side.

    `process_file` makes the record BEFORE its caller sets `path` (about twenty call sites do), so it passes the file's name: the
    written path ends with it, so a row whose only mention is its file name (two such rows in this vault's index at the time of
    writing) is still stamped. A mention that only a directory of the path or a later transform adds is not seen here: that row
    carries no stamp, and its reader parses it from source, as it would for an old index. Never the other way: the name is part of
    the written path, so a row is never stamped without mentioning a word."""
    candidate = dict(record)
    if file_name:
        candidate.setdefault("path", file_name)
    try:
        line = json.dumps(candidate, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError):
        return True
    return bool(mentions(line))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def strict_type(front: dict) -> str:
    """The `type` of a strictly parsed front matter, the way the board's finders compare it (`work_view.release_plan_records`,
    `release_board_refresh._plan_record`): `str(front.get("type") or "").strip()`. (`roadmap.find_roadmap_sources` spells it
    `str(fm.get("type", "")).strip()`; the two differ only for a falsy value, and no falsy value reads as a trigger word.)"""
    return str(front.get("type") or "").strip()


def verdict(text: str) -> tuple[str, str, str | None]:
    """(_fm_parse, _fm_sha256, _fm_type) for a file's text: one cut, one parse. The type is None unless the parse is ok."""
    from lib import roadmap
    try:
        front = roadmap.frontmatter_slice(text)
    except roadmap.UnreadableRoadmap:
        return UNREADABLE, _sha(text), None
    try:
        parsed = roadmap.parse_frontmatter_slice(front)
    except roadmap.UnreadableRoadmap:
        return UNREADABLE, _sha(front), None
    return OK, _sha(front), strict_type(parsed)


def front_sha256(text: str) -> str | None:
    """The sha256 of the CURRENT text's front matter slice, or None when it has none: what a reader compares with a row's
    `_fm_sha256` before it trusts that row's `_fm_parse == "ok"`. It cuts and hashes; it does not parse."""
    from lib import roadmap
    try:
        return _sha(roadmap.frontmatter_slice(text))
    except roadmap.UnreadableRoadmap:
        return None
