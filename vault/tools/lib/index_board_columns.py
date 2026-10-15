"""The columns the release-board adapter's cheap path reads from `entries` in vault/00-index.sqlite, defined ONCE (dev-spec f015075f4be2; A213 2774, 2795).

The cheap path used to scan the two JSON-lines index files for the rows it needs (about 50 ms of the board's ~135 ms on the real corpus). The SQLite image is written in the
same locked transaction as those files, so it holds the same rows; but they sit inside `fm_json`, and a query over `fm_json` scans the same 13 MB (measured: no gain). These
columns hold, per row, exactly what the cheap path asks of it:

    board_path        the row's `path`                                   (the finders' plan-home listing, the candidates' file names)
    board_mentions    bit 1: the row's bytes mention `release-plan`, bit 2: `roadmap`   (`lib/frontmatter_verdict.mentions`, the one predicate, on the row as stored)
    board_type        the record's `type` when it is one of those two words, else NULL   (the typed rows; the `type` column is the raw front matter's, not the record's)
    board_fm_parse    the row's `_fm_parse` stamp, `_fm_sha256`, `_fm_type`           (the indexer's strict-parse verdict, `lib/frontmatter_verdict`)
    board_fm_sha256
    board_fm_type
    board_has_stamp   1 when the row carries an `_fm_parse` key at all

`values(rec)` is the ONE mapping from an index record to these columns: the full build, `freshen_one`, `freshen_many` and the dependents of `--remove-batch` all take it from the
shared row builder (`tropo-rebuild-index._record_to_index_rows`), so no writer has a second one. `is_board_column` is the ONE test for "this column is the board's": the readers
that merge every column of a row into a record (`lib/orient_context._records`) exclude them with it, so a record they return is the same before and after the columns exist.
An image without these columns (a Studio before its next full rebuild) is still read, by the JSON-lines scan; see `lib/release_board_refresh._IndexView`.

THE CERTIFICATION (A213 2814, Metis 1586). The columns are only as good as the writer that last touched the row, and the sealed writer's `route_record` (and any tool
that writes the JSON lines through it) moves a row without knowing them, behind a fresh image mtime. So the image carries ONE binding: `board_certification.generation`, "every
row's board columns are coherent with sealed generation N". The sealed generation is the one in the image's own embedded ratchet evidence (`sealed_generation`; the writer
stamps it in the same transaction as the JSON lines). The cheap path trusts the columns only when the two are equal (R2).
    R3  a full rebuild recomputes every row, so it certifies the generation its own commit will stamp (`certify`);
    R4  an incremental writer (`--only`, `--batch`, `--remove`, all through `_prepare_sqlite_image`) may ADVANCE the certification, only from a certified state: equal before its
        write, it becomes the generation its commit will stamp; unequal, it stays behind (`advance`), so a stale route followed by an unrelated freshen stays untrusted;
    R5  a writer that does not keep the columns never touches the table, so the generation moves past the certification by construction."""
from __future__ import annotations

import json
import sqlite3

from lib import frontmatter_verdict

PREFIX = "board_"
#: (name, SQLite type), in the order they follow the twelve original columns of `entries`.
COLUMNS = (
    ("board_path", "TEXT"),
    ("board_mentions", "INTEGER"),
    ("board_type", "TEXT"),
    ("board_fm_parse", "TEXT"),
    ("board_fm_sha256", "TEXT"),
    ("board_fm_type", "TEXT"),
    ("board_has_stamp", "INTEGER"),
)
NAMES = tuple(name for name, _ in COLUMNS)
#: The bit each trigger word sets in `board_mentions`.
WORD_BIT = {word: 1 << position for position, word in enumerate(frontmatter_verdict.TRIGGER_WORDS)}
#: Indexes created beside the table: the plan-home listing reads a path range, the candidates read only the rows that mention a word (`board_mentions > 0`), and the
#: check that every row was written with the columns reads the NULLs (`board_mentions IS NULL`): a full index on the small column answers both without a table scan.
INDEXES = (
    ("idx_entries_board_path", "board_path", ""),
    ("idx_entries_board_mentions", "board_mentions", ""),
)


#: The singleton table that holds the certified generation. Created by the full build; an image without it (built before the certification) is read by the scan.
CERT_TABLE = "board_certification"
_CERT_DDL = f"CREATE TABLE IF NOT EXISTS {CERT_TABLE} (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), generation INTEGER NOT NULL)"


def _whole_number(value):
    return value if type(value) is int and value >= 1 else None


def sealed_generation(conn):
    """The sealed generation the image is at: the `generation` of the ratchet evidence the sealed writer embeds in it (`lib/index_surfaces._sqlite_with_ratchet_evidence`),
    or None when the image carries none. Read with SQLite's JSON (about a millisecond on the real corpus: the evidence is 1.9 MB)."""
    try:
        row = conn.execute("SELECT json_extract(evidence_json, '$.generation') FROM index_ratchet_metadata WHERE singleton = 1").fetchone()
    except sqlite3.Error:
        return None
    return _whole_number(row[0]) if row else None


def certified_generation(conn):
    """The generation the image's board columns are certified coherent with, or None when it carries no certification."""
    try:
        row = conn.execute(f"SELECT generation FROM {CERT_TABLE} WHERE singleton = 1").fetchone()
    except sqlite3.Error:
        return None
    return _whole_number(row[0]) if row else None


def certify(conn, generation: int) -> None:
    """R3: record that every row's board columns are coherent with `generation` (a full build, which recomputed them all, passes the generation its commit will stamp)."""
    conn.execute(_CERT_DDL)
    conn.execute(f"INSERT OR REPLACE INTO {CERT_TABLE} (singleton, generation) VALUES (1, ?)", (int(generation),))


def advance(conn) -> bool:
    """R4: an incremental writer that kept the columns of every row it wrote moves the certification to the generation its commit will stamp, ONLY if the image was
    certified for the generation it is at now. Returns whether it advanced. An uncertified image stays uncertified: a full rebuild is what certifies it."""
    sealed, certified = sealed_generation(conn), certified_generation(conn)
    if sealed is None or certified != sealed:
        return False
    certify(conn, sealed + 1)
    return True


def is_board_column(name) -> bool:
    return str(name).startswith(PREFIX)


def column_ddl() -> str:
    """The column definitions to append to the CREATE TABLE of `entries`: ', board_path TEXT, ...'."""
    return "".join(f",\n                {name} {kind}" for name, kind in COLUMNS)


def values(record: dict, encoded: str | bytes | None = None) -> tuple:
    """The board columns of one index record, in `NAMES` order. `encoded` is the row as the image stores it (`fm_json`); when not given the record is encoded the
    way the indexer encodes it (compact JSON), which is the same bytes."""
    if encoded is None:
        encoded = json.dumps(record, separators=(",", ":"))
    line = encoded.encode("utf-8") if isinstance(encoded, str) else encoded
    bits = 0
    for word in frontmatter_verdict.mentions(line):
        bits |= WORD_BIT[word]
    path = record.get("path")
    parse, digest, kind = (record.get(frontmatter_verdict.KEY_PARSE), record.get(frontmatter_verdict.KEY_SHA256),
                           record.get(frontmatter_verdict.KEY_TYPE))
    record_type = record.get("type")
    return (path if isinstance(path, str) and path else None, bits,
            record_type if record_type in frontmatter_verdict.TRIGGER_WORDS else None,
            parse if isinstance(parse, str) else None, digest if isinstance(digest, str) else None, kind if isinstance(kind, str) else None,
            1 if frontmatter_verdict.KEY_PARSE in record else 0)
