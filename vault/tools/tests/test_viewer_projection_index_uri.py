"""The viewer projection opens the index through an encoded file: URI (Metis G159,
evt_18a966e2925916eb_00002240).

`SqliteGraphSource._connection` built `f"file:{path}?mode=ro"` from the native path and
handed it to SQLite as a URI. In a URI a literal `#` ends the path (everything after it,
`?mode=ro` included, is a fragment), `?` starts the query early, and `%HH` is decoded. On a
Studio whose path holds one of them SQLite opened a truncated name, read-write and with
create: reads failed with "no such table", and a zero-byte file appeared beside the
directory. The cure encodes the path (`Path.resolve().as_uri()`), so `mode=ro` stays a
query parameter and the name SQLite opens is the index itself.

Synthetic fixtures only: scratch directories and a two-row index with invented UIDs.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import viewer_projection as vp  # noqa: E402

#: Directory names a Studio may legally live under; each holds a character a SQLite URI
#: treats as syntax. The first is the one Metis named.
AWKWARD_NAMES = ("Reader [case] (alpha) #%", "Reader (beta) ?x=1 %41")

SRC, DST = "a1b2c3d4e5f6", "f6e5d4c3b2a1"


def _write_index(index: Path) -> None:
    index.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(index))  # a plain filename, never a URI: the fixture is not under test
    try:
        con.executescript(
            "CREATE TABLE entries (uid TEXT, extraction_scope TEXT, status TEXT, state TEXT, fm_json TEXT);"
            "CREATE TABLE edges (src_uid TEXT, rel TEXT, dst_uid TEXT);"
        )
        con.executemany("INSERT INTO entries VALUES (?,?,?,?,?)", [
            (SRC, "ship", "active", "active", "{}"),
            (DST, "ship", "active", "active", "{}"),
        ])
        con.execute("INSERT INTO edges VALUES (?,?,?)", (SRC, "refs", DST))
        con.commit()
    finally:
        con.close()


class IndexOpensUnderAnAwkwardPath(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="vp-index-uri-")).resolve()
        self.addCleanup(shutil.rmtree, self.scratch, True)

    def studio(self, name: str):
        root = self.scratch / name / "studio"
        index = root / "vault" / "00-index.sqlite"
        _write_index(index)
        return root, index

    def snapshot(self) -> list:
        """Everything under the scratch root: the Studio, the awkward directory, and its
        parents up to the scratch root, where SQLite's truncated name would land."""
        return sorted(p.relative_to(self.scratch).as_posix() for p in self.scratch.rglob("*"))

    def test_the_index_reads_correctly(self):
        for name in AWKWARD_NAMES:
            with self.subTest(directory=name):
                root, index = self.studio(name)
                source = vp.SqliteGraphSource(index, root)
                try:
                    has_node = source.has_node(SRC)
                    neighbours = source.neighbors(SRC)
                    inbound = source.inbound_sources(DST)
                    record = source.record(SRC)
                except (sqlite3.Error, vp.GraphError) as error:
                    self.fail(f"the index under {name!r} did not read: {type(error).__name__}: {error}")
                self.assertTrue(has_node)
                self.assertEqual(neighbours, [DST])
                self.assertEqual(inbound, [SRC])
                self.assertEqual(record["extraction_scope"], "ship")

    def test_no_stray_file_appears(self):
        for name in AWKWARD_NAMES:
            with self.subTest(directory=name):
                root, index = self.studio(name)
                digest = hashlib.sha256(index.read_bytes()).hexdigest()
                before = self.snapshot()
                source = vp.SqliteGraphSource(index, root)
                try:
                    source.has_node(SRC)
                    source.neighbors(SRC)
                except (sqlite3.Error, vp.GraphError):
                    pass  # the read is the other test's question; this one asks what it left behind
                finally:
                    if source._conn is not None:
                        source._conn.close()
                self.assertEqual(self.snapshot(), before, "opening the index created a file")
                self.assertEqual(hashlib.sha256(index.read_bytes()).hexdigest(), digest)

    def test_the_index_stays_read_only(self):
        """`mode=ro` must survive the encoding: a write through the connection is refused."""
        for name in AWKWARD_NAMES:
            with self.subTest(directory=name):
                root, index = self.studio(name)
                source = vp.SqliteGraphSource(index, root)
                try:
                    connection = source._connection()
                except (sqlite3.Error, vp.GraphError) as error:
                    self.fail(f"the index under {name!r} did not open: {type(error).__name__}: {error}")
                try:
                    with self.assertRaises(sqlite3.OperationalError, msg="the index opened writable"):
                        connection.execute("CREATE TABLE written_by_a_reader (x)")
                finally:
                    connection.close()

    def test_a_plain_path_still_reads(self):
        root, index = self.studio("plain")
        self.assertEqual(vp.SqliteGraphSource(index, root).neighbors(SRC), [DST])

    def test_a_relative_index_path_still_reads(self):
        root, index = self.studio("relative # project")
        relative_index = Path(os.path.relpath(index))
        self.assertFalse(relative_index.is_absolute())
        source = vp.SqliteGraphSource(relative_index, root)
        try:
            self.assertEqual(source.neighbors(SRC), [DST])
        except ValueError as error:
            self.fail(f"relative index path could not be resolved: {error}")
        finally:
            if source._conn is not None:
                source._conn.close()


if __name__ == "__main__":
    unittest.main()
