#!/usr/bin/env python3
"""
---
uid: cdadf603
title: "tropo-extract-text — searchable text out of mounted binaries, cached by UID + content hash"
name: tropo-extract-text
type: tool
status: active
owner: metis
created: 2026-08-07
created_by: metis-g104
extraction_scope: ship
subsystem_hub:
- 99ed55fd
domain: "Mounted-content legibility. Extracts body text from .docx/.pptx/.xlsx/.pdf living in a folder mount so the studio can search what is INSIDE them, not only their filenames."
spawnable_by:
- all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-extract-text.py {sync|file|get|grep|stats} [...]"
script_path: vault/tools/tropo-extract-text.py
destructive: false
audit_required: false
writes_scope:
- ".tropo-studio/extract-cache/ (derived, regenerable, gitignored-by-intent)"
governance_category: derived-content
schema_version: 2
trigger_description: "Reach for this when a mounted .docx/.pptx/.xlsx/.pdf should be findable by its CONTENT and not just its name. `sync` walks a mount and fills the cache; the index reads the cache."
tags:
- mounting
- extraction
- search
- office
- pdf
---

Extract searchable text from mounted binary documents.

WHY A CACHE, AND WHY KEYED THIS WAY
-----------------------------------
Extraction costs ~200ms/file (measured: 79 real documents in 16.1s). Re-running it
on every index rebuild is 16s for one small folder and minutes for a real corpus,
so the result must be cached.

The cache key is ``uid + content_sha256`` — never the path. Obsidian's Text
Extractor plugin keys on ``MD5(file.path)`` and performs no staleness check on
read, which produces two bugs by construction: a rename loses the cache entirely,
and an edited file returns stale text *forever*. Keying on identity plus content
means a rename is free (same uid, same bytes) and an edit invalidates exactly
once.

WHAT IT WILL NOT DO
-------------------
* **It never hydrates a cloud placeholder.** On a OneDrive/SharePoint mount ~90% of
  files are ``SF_DATALESS`` stubs; reading one downloads it. Placeholders are
  reported ``dataless`` and skipped. That is a fact to surface, not an error.
* **It never invents text.** A document that yields nothing is recorded with
  ``chars: 0`` and ``status: empty`` — distinguishable from "not yet tried".
  Silence and emptiness are different facts.
* **No network, no service, no API key.** ``mdimport`` is Spotlight's own importer
  and ships with macOS; the OOXML fallback is stdlib ``zipfile``.

* **`.rtf` is read (macOS Spotlight only), and a file nothing on this machine can read says so.** Spotlight is the
  only reader for `.pdf` and `.rtf`; with none, they are `unread`, never `empty`, and never cached. Spotlight's
  text is decoded once, at its output boundary (`_spotlight_text`). Cache records carry `extraction_version` and a
  digest of their text; an older record is LEGACY: read as it is, never rewritten by an ordinary sync
  (f015a2ba031c, v1.107).
* **A workbook's cells are read by the cell reader, first** (`read_cells`, slice 3): one line per non-empty row,
  each carrying its sheet, row, cell addresses and hidden state; numbers exactly as stored; formulas with their saved
  result marked `[cached]`; dates only where unambiguous. Its records carry `reader: "xlsx-cells-1"`. Spotlight reads
  a `.xlsx` only when it is not a workbook package at all, and such a reading is never complete. Charts, pictures,
  pivot tables and any part it does not read are named (`## Not read: ...`) and make the reading `incomplete`.

metis-g104, 2026-08-07.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import zipfile
from pathlib import Path

EXTRACTABLE = {'.docx', '.pptx', '.xlsx', '.pdf', '.rtf'}
#: The types the stdlib fallback (`_ooxml`) can read when Spotlight cannot. Every other extractable
#: type has no reader but Spotlight, so without it the honest answer is UNREAD, never 'empty'.
FALLBACK_SUFFIXES = {'.docx', '.pptx', '.xlsx'}
#: Status of a file no reader on this machine could read (Spotlight is macOS only). Not 'empty', which
#: means a reader ran and found no text; and never cached, so a later sync on a Mac reads it.
UNREAD = 'unread'
#: Stamped on every cache record this version writes, with a digest of its text (f015a2ba031c, Argus A230
#: 4290). A record with no stamp was written by v1.106 or earlier: LEGACY. Its text is still read (the index
#: and the check reader take it as it is) so old citations keep their lines, and no ordinary sync rewrites it.
#: 2 decodes Spotlight's escapes and stops cutting text at a quote followed by a semicolon.
EXTRACTION_VERSION = 2
SF_DATALESS = 0x40000000
CACHE_DIRNAME = Path('.tropo-studio') / 'extract-cache'
MAX_CHARS = 4 * 1024 * 1024
#: The ceiling the index enforces on a body (`_MOUNTED_FTS_MAX_BYTES`, a test pins them together). Text is cut to
#: whichever of the two limits is reached first, on a whole character, so the index and the check reader are
#: never handed different documents (decoding turns six characters of escape into one character of two or
#: three bytes, so a large non-Latin document can reach the byte ceiling before the character one).
MAX_BYTES = 4 * 1024 * 1024
#: Status of a file that was read and whose text is known to be only part of it (Argus A230, 4290): a workbook
#: whose cell values were not read, a text cut at the limit. Never `ok`, so no reader takes it as the whole file
#: and it never becomes ready to check. Stored with `incomplete_reason`.
INCOMPLETE = 'incomplete'


# --------------------------------------------------------------------------
# extraction
# --------------------------------------------------------------------------

_SPOTLIGHT_ESCAPE = re.compile(r'\\(?:U([0-9a-fA-F]{4})|(.))', re.S)
_SPOTLIGHT_SINGLE = {'n': '\n', 't': '\t', 'r': '\r', '"': '"', '\\': '\\',
                     'a': '\a', 'b': '\b', 'f': '\f', 'v': '\v'}


class SpotlightText(str):
    """Spotlight's decoded text, remembering how long its escaped form was.

    The old rule 'under 40 characters: try the plain reader as well' always counted the escaped form (a Chinese
    character was six characters of it). Decoding must not move that line, so the length it counts is kept."""

    raw_length: int = 0

    def __new__(cls, text, raw_length=None):
        obj = super().__new__(cls, text)
        obj.raw_length = len(text) if raw_length is None else raw_length
        return obj


_SPOTLIGHT_VALUE = re.compile(
    r'^[ \t]*kMDItemTextContent\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([A-Za-z0-9]+)\s*;)', re.S | re.M)


def _spotlight_text(output: str) -> SpotlightText | None:
    """The text content in `mdimport -t -d3` output, decoded; '' for a file that really has none, None when the
    output holds no text-content line at all.

    Real Spotlight prints `kMDItemTextContent = "";` for a file with no text and prints NO such line when it could
    not import the file (it still exits 0, and in a sandbox it says `Nothing returned by server`): that is not an
    empty file, and it is not read as one (Argus A230 4298, reader round 2). The line is found only at the start of
    a line, so the same words inside another attribute's value or a file name are not mistaken for it.

    The value is a quoted string: `\\"` is a quote, `\\\\` a backslash, `\\n` and `\\t` a newline and a
    tab, and every character past ASCII is `\\Uxxxx` (an emoji as two halves). The closing quote is the first
    one not escaped, so `"quoted";` inside the text no longer ends it (the old pattern stopped there). A value
    made only of letters and digits is printed bare, without quotes, and is read too.
    """
    m = _SPOTLIGHT_VALUE.search(output)
    if not m:
        return None
    if m.group(1) is None:
        return SpotlightText(m.group(2), len(m.group(2)))

    def one(escape):
        if escape.group(1):
            return chr(int(escape.group(1), 16))
        return _SPOTLIGHT_SINGLE.get(escape.group(2), escape.group(0))

    text = _SPOTLIGHT_ESCAPE.sub(one, m.group(1))
    # Two `\Uxxxx` halves are one character: join them. A lone half cannot be one, so it is replaced.
    return SpotlightText(text.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace'),
                         len(m.group(1).strip()))


def _mdimport(path: Path) -> SpotlightText | None:
    """Spotlight's own importer. Handles docx/pptx/xlsx/pdf/iWork/RTF.

    None when it could not run at all (no `mdimport` on this machine, or it timed out): that is not the
    same as a file with no text, which is '' (f015a2ba031c).
    """
    try:
        done = subprocess.run(
            ['mdimport', '-t', '-d3', str(path)],
            capture_output=True, text=True, timeout=60,
        )
    except Exception:
        return None
    if done.returncode != 0:
        return None  # a failed run's output, whole or partial, is not a reading (Argus A230, 4296)
    return _spotlight_text(done.stdout)


def unread_why() -> str:
    """Why a file no reader could read was not read, said as it is on this machine."""
    if shutil.which('mdimport') is None:
        return 'no reader on this machine can read it (Spotlight is macOS only, and `.pdf` and `.rtf` have no other reader)'
    return 'Spotlight did not return a reading (it timed out or failed here)'


def _ooxml(path: Path) -> str:
    """stdlib fallback: OOXML files are zip archives of XML.

    Used when mdimport returns nothing — a fresh file Spotlight has not indexed,
    or a machine where the importer is unavailable. Deliberately dumb: pull the
    text runs, join them, let the caller decide if it is enough.
    """
    try:
        z = zipfile.ZipFile(path)
    except Exception:
        return ''
    suffix = path.suffix.lower()
    if suffix == '.docx':
        parts, pattern = ['word/document.xml'], r'<w:t[^>]*>([^<]*)</w:t>'
    elif suffix == '.pptx':
        parts = sorted(
            n for n in z.namelist()
            if re.match(r'ppt/slides/slide[0-9]+\.xml$', n)
        )
        pattern = r'<a:t>([^<]*)</a:t>'
    elif suffix == '.xlsx':
        parts, pattern = ['xl/sharedStrings.xml'], r'<t[^>]*>([^<]*)</t>'
    else:
        return ''
    chunks: list[str] = []
    for name in parts:
        try:
            xml = z.read(name).decode('utf8', 'replace')
        except Exception:
            continue
        chunks.extend(re.findall(pattern, xml))
    return ' '.join(c for c in chunks if c.strip())


#: A sheet part, by its standard name at any depth (macro sheets too); compared in lower case, as package part names are.
_WORKSHEET = re.compile(r'xl/(?:worksheets|macrosheets)/(?:[^/]+/)*[^/]+\.xml$')
#: A content type or relationship type that names a part holding cells (a parameter after it is fine).
_SHEET_TYPE = re.compile(r'(?:work|macro)sheet\+xml', re.I)
_SHEET_RELATIONSHIP = re.compile(r'/(?:worksheet|macrosheet|xlMacrosheet)\s*$', re.I)
#: The most of all of a workbook's sheets this reads (decompressed): a larger one is said not checked. The package's
#: own lists of parts and relationships are small by nature, and have a bound of their own.
MAX_SHEET_BYTES = 64 * 1024 * 1024
MAX_PACKAGE_LIST_BYTES = 8 * 1024 * 1024
#: The most of a workbook file `judged` and the check reader take into memory to look at.
MAX_WORKBOOK_BYTES = 512 * 1024 * 1024
#: DOCUMENTED LIMITS of the workbook reader (v1.107 follow-up, the release owner's ruling of 21 December): the reader is
#: built for the workbooks people have, from Excel, Numbers, Google Sheets and LibreOffice. A file made to attack a
#: reader is not guarded against: nesting a million elements deep, a single comment or tag of gigabytes, a document type
#: with entities that expand, tens of thousands of parts, or two parts of one name may cost the machine its memory or
#: its time, and the reader does not look for them. What IS kept is the memory bound an ordinary file needs: all the
#: sheets share MAX_SHEET_BYTES unpacked, the package's own lists MAX_PACKAGE_LIST_BYTES, the file MAX_WORKBOOK_BYTES, the
#: labels MAX_LABELS and MAX_LABEL_CHARS, the text MAX_CHARS and MAX_ROWS; a workbook past one is said not (all) read.
_CHUNK = 256 * 1024


class _Unchecked(Exception):
    """Whether a workbook's cells hold values could not be found out: its message says why."""


def _size(n: int) -> str:
    return f'{n >> 20} MiB' if n >= 1 << 20 else (f'{n >> 10} KiB' if n >= 1024 else f'{n} bytes')


def _parse(stream, room: int, start=None, end=None, text=None, doubt=None, *, what: str = 'sheets') -> int:
    """Feed one XML part through a real parser (expat: it knows comments, processing instructions, CDATA, quoting,
    namespaces, entities and encodings as a spreadsheet application does, which a pattern never will) in chunks, so a
    part costs the memory of a chunk. Returns the bytes read. Anything it cannot read, a part over `room` bytes or XML
    that is not XML, raises _Unchecked: never an answer of "nothing found". A file made to attack a parser is not
    guarded against (see DOCUMENTED LIMITS)."""
    from xml.parsers import expat
    parser = expat.ParserCreate()
    parser.buffer_text = False
    if start:
        parser.StartElementHandler = start
    if end:
        parser.EndElementHandler = end
    if text:
        parser.CharacterDataHandler = text
    if doubt:  # a comment, a processing instruction or a CDATA section: something, never nothing
        parser.CommentHandler = doubt
        parser.ProcessingInstructionHandler = doubt
        parser.StartCdataSectionHandler = doubt
    read = 0
    try:
        while True:
            chunk = stream.read(_CHUNK)
            if not chunk:
                break
            read += len(chunk)
            if read > room:
                raise _Unchecked(f'workbook sheets are larger than {_size(MAX_SHEET_BYTES)} when unpacked, so whether '
                                 'their cells hold values was not checked' if what == 'sheets' else
                                 f'workbook {what} is larger than {_size(MAX_PACKAGE_LIST_BYTES)}, so whether its '
                                 'cells hold values was not checked')
            parser.Parse(chunk, False)
        if read:
            parser.Parse(b'', True)
    except expat.ExpatError as exc:
        raise _Unchecked(f'workbook part could not be read as XML ({exc}), so whether its cells hold values was '
                         'not checked') from None
    return read


def _local(name: str) -> str:
    """An element's name without its prefix: a prefix is only a spelling."""
    return name.rpartition(':')[2]


def _count_value_cells(stream, room: int) -> tuple[int, int, int]:
    """(value cells, bytes read, cells that point at a label) of one sheet. A cell holds a value when it has a formula (its result is a value the
    reader never took, saved or not), or, unless it is a shared-string reference (its text is in the labels the
    reader took), a saved value or an inline string with anything in it. A comment, a processing instruction or a
    CDATA section inside a value counts as something: doubt is a value."""
    cells: list[dict] = []
    depth = {'v': 0, 'is': 0}
    count = [0, 0]

    def start(name, attributes):
        local = _local(name)
        if local == 'c':
            cells.append({'t': attributes.get('t'), 'f': False, 'v': False})
        elif cells:
            if local == 'f':
                cells[-1]['f'] = True
            elif local in depth:
                depth[local] += 1

    def end(name):
        local = _local(name)
        if local == 'c' and cells:
            cell = cells.pop()
            if cell['t'] == 's':
                count[1] += 1  # its text is in the labels: which must then have been read
            if cell['f'] or (cell['t'] != 's' and cell['v']):
                count[0] += 1
        elif cells and local in depth and depth[local]:
            depth[local] -= 1

    def text(data):
        if cells and (depth['v'] or depth['is']) and data.strip():
            cells[-1]['v'] = True

    def doubt(*_args):
        if cells and (depth['v'] or depth['is']):
            cells[-1]['v'] = True
    used = _parse(stream, room, start, end, text, doubt)
    return count[0], used, count[1]


def _normal(name: str) -> str:
    """A part name as the package means it: forward slashes, no leading slash, `.` and `..` resolved, and in lower
    case, because part names are not case-sensitive."""
    import posixpath
    return posixpath.normpath(name.replace('\\', '/').lstrip('/')).lower()


def _package_facts(archive, keys: dict) -> tuple[dict, dict, list]:
    """(overrides {part: content type}, defaults {extension: content type}, workbook relationships [(type, target,
    external)]), read by the same parser. A list that exists and cannot be read raises _Unchecked."""
    overrides, defaults, relationships = {}, {}, []

    def types(name, attributes):
        local = _local(name)
        if local == 'Override' and 'PartName' in attributes:
            overrides[_normal(attributes['PartName'])] = attributes.get('ContentType', '')
        elif local == 'Default' and 'Extension' in attributes:
            defaults[attributes['Extension'].lower()] = attributes.get('ContentType', '')

    def rels(name, attributes):
        if _local(name) == 'Relationship':
            relationships.append((attributes.get('Type', ''), attributes.get('Target', ''),
                                  attributes.get('TargetMode', '').lower() == 'external'))
    for part, handler in (('[content_types].xml', types), ('xl/_rels/workbook.xml.rels', rels)):
        if part in keys:
            with archive.open(keys[part]) as stream:
                _parse(stream, MAX_PACKAGE_LIST_BYTES, start=handler, what='package list')
    return overrides, defaults, relationships


def _workbook_sheet_targets(archive, keys: dict, key: str) -> set:
    """The parts a workbook part lists as its sheets (`<sheet r:id=...>`, through the relationships beside it), of
    whatever relationship type and root: a reader that follows the workbook's list reads them all."""
    import posixpath
    ids: set = set()

    def sheet(name, attributes):
        if _local(name) == 'sheet':
            ids.update(value for attribute, value in attributes.items() if _local(attribute) == 'id')
    with archive.open(keys[key]) as stream:
        _parse(stream, MAX_PACKAGE_LIST_BYTES, start=sheet, what='package list')
    folder, _, name = key.rpartition('/')
    relations = f'{folder}/_rels/{name}.rels' if folder else f'_rels/{name}.rels'
    found: set = set()
    if not ids or relations not in keys:
        return found

    def relation(tag, attributes):
        if _local(tag) == 'Relationship' and attributes.get('Id') in ids and \
                attributes.get('TargetMode', '').lower() != 'external':
            target = attributes.get('Target', '').strip()
            found.add(_normal(target if target.startswith('/') else posixpath.join(folder, target.replace('\\', '/'))))
    with archive.open(keys[relations]) as stream:
        _parse(stream, MAX_PACKAGE_LIST_BYTES, start=relation, what='package list')
    return {target for target in found if target in keys}


def _classify(archive, keys: dict) -> tuple[list[str], list[str]]:
    """(sheet parts, shared-string parts) of a package. A part is a sheet when its standard name, a content type declared
    for it or its extension, the workbook's own relationships, or the workbook's own list of sheets say so. The labels
    part is the one at its standard name. A part is never looked into to see what it is: a package that names its parts
    in none of these ways is not a package people have (see DOCUMENTED LIMITS)."""
    import posixpath
    overrides, defaults, relationships = _package_facts(archive, keys)
    sheets = {key for key in keys if _WORKSHEET.match(key)}
    sheets |= {key for key, kind in overrides.items() if key in keys and _SHEET_TYPE.search(kind)}
    for key in keys:
        extension = key.rpartition('.')[2] if '.' in key.rpartition('/')[2] else ''
        if key not in overrides and extension and _SHEET_TYPE.search(defaults.get(extension, '')):
            sheets.add(key)
    for kind, target, external in relationships:
        if external or not _SHEET_RELATIONSHIP.search(kind):
            continue
        wanted = _normal(target.strip() if target.strip().startswith('/') else
                         posixpath.join('xl', target.strip().replace('\\', '/')))
        if wanted in keys:
            sheets.add(wanted)
    strings = {key for key in keys if key == 'xl/sharedstrings.xml'}
    workbooks = {key for key in keys if key == 'xl/workbook.xml'}
    sheets -= strings  # a labels part is not a sheet
    for key in workbooks:
        if key in keys:
            sheets |= _workbook_sheet_targets(archive, keys, key) - strings
    return sorted(keys[key] for key in sheets), sorted(keys[key] for key in strings)


def _sheet_parts(archive, keys: dict) -> list[str]:
    return _classify(archive, keys)[0]


class _Enough(Exception):
    """The labels collected are already past the text limit: no more is needed."""


class _Partial(str):
    """Text the plain reader took, which says whether it STOPPED before the end (labels were left out): the extractor
    records that as a cut, so the text is never taken for the whole (Argus A230, 4313)."""
    stopped = False


def _shared_strings(archive, keys: dict, strings=None, collect: bool = True) -> str:
    """The text of every shared string of a package, as the plain reader takes labels: each `t` element's text (a
    run, a phonetic run), CDATA and prefixes and comments and encodings as the parser reads them. All the labels parts
    share ONE allowance of bytes, and no more text is collected than the text limit (the rest would be cut anyway).
    `collect=False` only checks that every labels part can be read within the bounds."""
    pieces: list[str] = []
    current: list[str] = []
    inside = [0]
    emitted, raw = [0], [0]
    stopped = False

    def start(name, _attributes):
        if _local(name) == 't':
            inside[0] += 1
            current.clear()

    def end(name):
        if _local(name) == 't' and inside[0]:
            inside[0] -= 1
            word = ''.join(current).strip()
            current.clear()
            if word:
                pieces.append(word)
                emitted[0] += len(word) + 1  # what the text will hold: the limit is counted in THAT, not in padding
                if emitted[0] > MAX_CHARS:
                    raise _Enough

    def text(data):
        if inside[0]:
            current.append(data)
            raw[0] += len(data)
            if raw[0] > 2 * MAX_CHARS:  # a flood of padding: held no further, and said to be a stop
                raise _Enough
    room = MAX_SHEET_BYTES
    try:
        for name in (_classify(archive, keys)[1] if strings is None else strings):
            with archive.open(name) as stream:
                room -= _parse(stream, room, start if collect else None, end if collect else None,
                               text if collect else None)
    except _Enough:
        stopped = True
        partial = ''.join(current).strip()
        if partial:
            pieces.append(partial)
    result = _Partial(' '.join(pieces))
    result.stopped = stopped
    return result


def _plain_text(path: Path) -> str:
    """The plain reader the FILING uses when Spotlight gives (almost) nothing: `_ooxml`'s answer for a Word or PowerPoint
    file, and for a workbook the labels as the parser reads them (CDATA, prefixes, encodings, comments, a labels part
    wherever it sits), within bounds. It looks at the file BEFORE it opens it (a regular file, never a pipe, a device
    or a cloud placeholder), reads it once, and works on those bytes, so a name swapped for something else after the
    look is never what is opened. `_ooxml` itself is not changed: the external reach calls it with an in-memory file
    and keeps its spelling of entities (the architect's ruling, 4290)."""
    raw = _read_regular(path, MAX_WORKBOOK_BYTES)
    if raw is None:
        return ''  # not a regular file, a placeholder, unreadable, or too large to look at
    snapshot = io.BytesIO(raw)
    snapshot.suffix = path.suffix
    if path.suffix.lower() != '.xlsx':
        return _ooxml(snapshot)
    try:
        with zipfile.ZipFile(snapshot) as archive:
            keys = {_normal(name): name for name in archive.namelist()}
            return _shared_strings(archive, keys)
    except Exception:  # noqa: BLE001 - labels that cannot be read are no labels: the caller says "not read"
        return ''


def _workbook_gaps(source_bytes: bytes) -> str | None:
    """Why a workbook's text is not the whole workbook, or None. The text reader takes only the shared strings
    (the labels); a cell that holds anything else (a number, a formula's result, a boolean, an inline string, a date
    serial, an error) was not read. A workbook of labels alone is complete. Whatever cannot be read as it is meant to be
    (not XML, an encoding unknown here, too large, labels that cannot be read, a zip the library refuses) is said not
    checked: doubt is never "complete". Only bytes that are plainly not a zip are not a workbook."""
    import io
    if not zipfile.is_zipfile(io.BytesIO(source_bytes)):
        return None  # not a workbook package at all: nothing in it is KNOWN to be left unread
    try:
        archive = zipfile.ZipFile(io.BytesIO(source_bytes))
        keys = {_normal(name): name for name in archive.namelist()}
        sheet_names, label_names = _classify(archive, keys)
        sheets, read, pointing = {}, 0, 0
        for name in sheet_names:
            with archive.open(name) as stream:
                sheets[name], used, shared = _count_value_cells(stream, MAX_SHEET_BYTES - read)
            read += used
            pointing += shared
        if pointing:  # cells that point at labels are complete only if the labels were there to be read
            if not label_names:
                raise _Unchecked('workbook cells point at shared labels and the package has none, so whether its '
                                 'cells hold values was not checked')
            try:
                _shared_strings(archive, keys, label_names, collect=False)
            except _Unchecked as exc:
                raise _Unchecked(f'workbook labels could not be read ({exc}); whether its cells hold values was '
                                 'not checked') from None
    except _Unchecked as exc:
        return str(exc)
    except Exception:  # noqa: BLE001 - a workbook whose parts cannot be read cannot be shown complete
        return 'workbook cells could not be read to see whether they hold values'
    cells = sum(sheets.values())
    if not cells:
        return None
    holding = sum(1 for count in sheets.values() if count)
    return (f'workbook cell values are not read ({cells} value cell{"s" if cells != 1 else ""} on {holding} of '
            f'{len(sheets)} sheet{"s" if len(sheets) != 1 else ""})')


def incompleteness(suffix: str, source_bytes: bytes | None, text: str | None,
                   cut: bool | None = None, reader: str | None = None) -> str | None:
    """PURE. Why a text read from a file is known to be only part of it, or None (Argus A230, 4290).

    Any type: a text cut at a limit ("text cut at 4 MiB"). `.xlsx`: any worksheet cell holding a value that is
    not a shared-string reference, which the reader does not read. Nothing is guessed for other types: a chart's
    numbers or a picture's words are not looked for here.

    `reader`: the stamp on the record the text came from. A workbook text stamped by the cell reader (CELL_READER) is
    judged by reading the same bytes with the cell reader again: it is whole only when that reading is complete AND is
    this very text, so a stamp alone never makes a text whole (f015a2ba031c slice 3). A workbook text with no stamp
    (Spotlight's, the plain reader's, a v1.106 record) is judged as before: incomplete when any cell holds a value."""
    if str(suffix).lower() == '.xlsx' and reader is not None:
        if source_bytes is None:
            return 'workbook cells could not be read to see whether they hold values'
        if reader != CELL_READER:
            return f'its text was written by a workbook reader this version does not know ({reader})'
        reading = read_cells(source_bytes)
        if reading is None:
            return 'its text was written by the cell reader, and the file is not a workbook it can open now'
        if reading.reason:
            return reading.reason
        if text is not None and text != str(reading):
            return 'the cached text is not what the cell reader reads from this workbook'
        return None
    # `cut` is what the extractor saw when it read the file; a caller that only has the text passes None and gets
    # the guess (`looks_cut`).
    if text is not None and (looks_cut(text) if cut is None else cut):
        return f'text cut at {MAX_CHARS // (1024 * 1024)} MiB'
    if str(suffix).lower() == '.xlsx':
        if source_bytes is None:
            return 'workbook cells could not be read to see whether they hold values'
        return _workbook_gaps(source_bytes)
    return None


# --------------------------------------------------------------------------
# the cell reader (f015a2ba031c slice 3, Argus A230's ruling of 4290 and A230 4294)
# --------------------------------------------------------------------------
#
# A workbook's cached text is one line per non-empty row, each line carrying its sheet, its row and its cells'
# addresses, so one cited line stands alone:
#
#     ## Sheet 1: Actuals
#     Actuals!1: A1=Revenue | B1=8100000
#     Actuals!3: A3=Margin | B3=1800000 [=B1-B2] [cached]
#     ## Sheet 2 (hidden): Plan
#     Plan!1 (hidden): A1=Plan revenue | B1=9400000
#
# Sheets in workbook order, rows ascending, cells left to right, empty rows skipped (the row number is printed). It is
# read with the same parser and the same bounds as the slice 2 check (`_parse`, `_classify`), never by pattern.

#: The stamp on a record the cell reader wrote (ruling (a): per reader; the global EXTRACTION_VERSION stays 2).
#: ANY CHANGE TO THE TEXT THIS READER WRITES MUST BUMP THIS STAMP (xlsx-cells-N): a record from the old reader must not
#: pass the re-read as if nothing changed. `test_the_reference_workbooks_text_is_pinned` fails on any such change.
CELL_READER = 'xlsx-cells-1'
#: The most non-empty rows one workbook's text holds (ruling (d)): the next one stops the reading, at a whole row.
MAX_ROWS = 50_000
#: The labels table the cells point at is held in memory while the sheets are read: bounded in entries and characters.
MAX_LABELS = 4_000_000
MAX_LABEL_CHARS = 4 * MAX_CHARS
_MAX_COLUMN, _MAX_ROW = 16384, 1048576
_ADDRESS = re.compile(r'([A-Z]{1,3})([1-9][0-9]{0,6})$')
_RANGE = re.compile(r'([A-Z]{1,3})([1-9][0-9]{0,6})(?::([A-Z]{1,3})([1-9][0-9]{0,6}))?$')
#: The most array or data-table ranges a sheet holds open at once (each cell looks itself up among them by bisection).
MAX_OPEN_RANGES = 10_000
_NUMBER = re.compile(r'[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$')
#: Number formats Excel does not write into the file, by id (ECMA-376 part 1, 18.8.30).
_BUILTIN_FORMATS = {
    0: 'General', 1: '0', 2: '0.00', 3: '#,##0', 4: '#,##0.00', 9: '0%', 10: '0.00%', 11: '0.00E+00', 12: '# ?/?',
    13: '# ??/??', 14: 'mm-dd-yy', 15: 'd-mmm-yy', 16: 'd-mmm', 17: 'mmm-yy', 18: 'h:mm AM/PM', 19: 'h:mm:ss AM/PM',
    20: 'h:mm', 21: 'h:mm:ss', 22: 'm/d/yy h:mm', 37: '#,##0 ;(#,##0)', 38: '#,##0 ;[Red](#,##0)',
    39: '#,##0.00;(#,##0.00)', 40: '#,##0.00;[Red](#,##0.00)', 45: 'mm:ss', 46: '[h]:mm:ss', 47: 'mmss.0',
    48: '##0.0E+0', 49: '@'}
#: Built-in ids whose code depends on the reader's locale (East Asian formats): no code to print.
#: Classified by what EVERY locale ISO/IEC 29500-1 §18.8.30 lists for them shows (zh-tw, zh-cn, ja-jp, ko-kr; quoted in
#: the Open XML SDK's NumberingFormat documentation): 'date' where every listed locale shows a date, else 'locale'
#: (34, 35, 55, 56 are times in Chinese and dates in Japanese and Korean; 52 and 53 a time in zh-tw and a date
#: elsewhere; 32 and 33 times in all four), which keeps the raw number, the id and the epoch with no calendar
#: inference and no kind label (the architect's review of 3523275cb0, and 4325).
_LOCALE_FORMATS = {
    **{n: 'date' for n in (27, 28, 29, 30, 31, 36, 50, 51, 54, 57, 58)},
    **{n: 'locale' for n in (32, 33, 34, 35, 52, 53, 55, 56)},
    # th-th (the same table): 59-62 and 67-70 numbers, 71-81 dates and times, all written only for Thai (D10b).
    **{n: 'locale' for n in (59, 60, 61, 62, *range(67, 82))},
}
#: What the cell reader does not read, by part name (package part names compared in lower case), named in the text.
_NOT_READ_KINDS = (
    (re.compile(r'xl/charts/chart[^/]*\.xml$'), 'chart', 'charts'),
    (re.compile(r'xl/chartsheets/[^/]+\.xml$'), 'chart sheet', 'chart sheets'),
    (re.compile(r'xl/media/[^/]+$'), 'picture', 'pictures'),
    (re.compile(r'xl/pivottables/[^/]+\.xml$'), 'pivot table', 'pivot tables'),
    (re.compile(r'xl/embeddings/[^/]+$'), 'embedded object', 'embedded objects'),
    (re.compile(r'xl/drawings/drawing[^/]*\.xml$'), 'drawing', 'drawings'),
    (re.compile(r'xl/(?:comments[^/]*\.xml|threadedcomments/[^/]+)$'), 'comment part', 'comment parts'),
    (re.compile(r'xl/vbaproject\.bin$'), 'macro project', 'macro projects'),
    (re.compile(r'xl/externallinks/[^/]+\.xml$'), 'external link', 'external links'),
    (re.compile(r'xl/richdata/[^/]+$'), 'rich value part', 'rich value parts'),
)
#: Parts that hold no content a reader of the cells misses: the package's own lists, properties, the theme, print
#: settings, table definitions (their headers are cells), the calculation chain and caches that mirror cells.
_NOT_CONTENT = re.compile(
    r'(?:\[content_types\]\.xml|(?:.*/)?_rels/[^/]*\.rels|docprops/.*|docmetadata/.*|customxml/.*|xl/theme/.*'
    r'|xl/calcchain\.xml|xl/printersettings/.*|xl/tables/.*|xl/metadata\.xml|xl/persons/.*|xl/connections\.xml'
    r'|xl/querytables/.*|xl/slicers/.*|xl/slicercaches/.*|xl/timelines/.*|xl/timelinecaches/.*|xl/webextensions/.*'
    r'|xl/featurepropertybag/.*|xl/charts/(?:style|colors)[^/]*\.xml|xl/drawings/vmldrawing[^/]*\.vml'
    r'|xl/pivotcache/.*|xl/ctrlprops/.*|xl/volatiledependencies\.xml)$')
_CITABLE: list = []


def citable_line_length() -> int | None:
    """The longest line `tropo-evidence.py read` and `cite` show whole (its READ_CUT; the slice hash covers only that
    much of a line), read from that tool's own source beside this file: never imported, never copied (Argus A230,
    4294). None when it cannot be read."""
    if _CITABLE:
        return _CITABLE[0]
    import ast
    found = None
    try:
        tree = ast.parse((Path(__file__).resolve().parent / 'tropo-evidence.py').read_text(encoding='utf-8'))
    except (OSError, SyntaxError, ValueError):
        return None
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            value = None
            if isinstance(target, ast.Name) and target.id == 'READ_CUT':
                value = node.value
            elif isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple) \
                    and len(target.elts) == len(node.value.elts):
                value = next((v for t, v in zip(target.elts, node.value.elts)
                              if isinstance(t, ast.Name) and t.id == 'READ_CUT'), None)
            if isinstance(value, ast.Constant) and type(value.value) is int and value.value > 0:
                found = value.value
    if found:
        _CITABLE.append(found)
    return found


class CellText(str):
    """The cell reader's text of a workbook, with its stamp (`reader`) and, when it is only part of the workbook, why
    (`reason`; None for a complete reading)."""
    reader = CELL_READER
    reason: str | None = None

    def __new__(cls, text: str, reason: str | None = None):
        obj = super().__new__(cls, text)
        obj.reason = reason
        return obj


class _Stop(Exception):
    """The text reached a bound (rows or characters): reading stops here, at a whole row."""


class _NotASheet(Exception):
    """The part's root says it is not a worksheet (a chart sheet, a labels part whose root was not told at first)."""


def escape_value(text: str) -> str:
    """A text value as a line holds it: one row is one physical line, and decoding gives the value back exactly.
    Backslash `\\\\`, the cell delimiter `\\|`, `[` (where a note starts) `\\[`, newline `\\n`, carriage return `\\r`,
    tab `\\t`, and a leading `=` `\\=` (it would read as a formula)."""
    out = _breaks(text.replace('\\', '\\\\').replace('|', '\\|').replace('[', '\\[').replace('\n', '\\n')
                  .replace('\r', '\\r').replace('\t', '\\t'))
    return '\\' + out if out.startswith('=') else out


def _breaks(text: str) -> str:
    """The line breaks some readers split on besides newline (U+2028, U+2029, U+0085), written `\\u2028` etc. (rule
    (e): every embedded line break; independent read 1, D5). Run after the backslash is escaped."""
    return text.replace('\u2028', '\\u2028').replace('\u2029', '\\u2029').replace('\u0085', '\\u0085')


#: A number's spelling, as a text cell may hold one (architect 4331): sign, digits with thousands commas or spaces, a
#: decimal point, an exponent, a percent sign. Matched, never converted, so a digit run of any length costs nothing.
_NUMERIC_TEXT = re.compile(r'[+-]?(?:[0-9][0-9,  ]*(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?%?')
#: What a boolean or an error cell prints as: a text cell spelling one is marked too.
_TYPED_WORDS = frozenset(('TRUE', 'FALSE', '#NULL!', '#DIV/0!', '#VALUE!', '#REF!', '#NAME?', '#NUM!', '#N/A',
                          '#GETTING_DATA', '#SPILL!', '#CALC!', '#FIELD!', '#BLOCKED!', '#CONNECT!', '#BUSY!',
                          '#UNKNOWN!'))


def _text_shown(text: str) -> str:
    """A text value as a line holds it: escaped, and followed by ` [text]` when what it shows would otherwise read as a
    number, a boolean or an error (`00123`, `8100000`, `TRUE`, `#N/A`), so a text cell is never taken for one. A plain
    label (`Revenue`, `Q1`) gets nothing. A date-looking text (`2026-12-18`) is a label: no date cell prints so (a
    serial does), and an ISO date cell is marked itself."""
    bare = text.strip()
    typed = bool(bare) and (_NUMERIC_TEXT.fullmatch(bare) is not None or bare.upper() in _TYPED_WORDS)
    return escape_value(text) + (' [text]' if typed else '')


def _escape_note(text: str) -> str:
    """The inside of a `[...]` note (a formula, a format code): `]` is escaped so the note ends where it says."""
    return _breaks(text.replace('\\', '\\\\').replace(']', '\\]').replace('|', '\\|').replace('\n', '\\n')
                   .replace('\r', '\\r').replace('\t', '\\t'))


#: The most of a number format's code a line shows: a longer code is shown in part, with its length, never in full.
MAX_CODE_SHOWN = 120


def _code_shown(code: str) -> str:
    """A format code as a note holds it: escaped, and cut to MAX_CODE_SHOWN characters with its length said."""
    if len(code) <= MAX_CODE_SHOWN:
        return _escape_note(code)
    return f'{_escape_note(code[:MAX_CODE_SHOWN])} ({len(code):,} characters)'


def _escape_name(text: str) -> str:
    """A sheet name as a line's prefix holds it: `!` ends the name, so it is escaped, and so is every line break."""
    return _breaks(text.replace('\\', '\\\\').replace('!', '\\!').replace('|', '\\|').replace('\n', '\\n')
                   .replace('\r', '\\r').replace('\t', '\\t'))


def _column_number(letters: str) -> int:
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - 64
    return number


def _column_letters(number: int) -> str:
    letters = ''
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _format_sections(code: str) -> list[str]:
    """A number format's sections, split on each `;` that is not inside quotes or brackets and not escaped."""
    sections, current, i = [], [], 0
    while i < len(code):
        ch = code[i]
        if ch == '"' or ch == '[':
            j = code.find('"' if ch == '"' else ']', i + 1)
            j = len(code) if j < 0 else j + 1
        elif ch in '\\_*':
            j = i + 2
        elif ch == ';':
            sections.append(''.join(current))
            current, i = [], i + 1
            continue
        else:
            j = i + 1
        current.append(code[i:j])
        i = j
    sections.append(''.join(current))
    return sections


def _section_kind(section: str) -> str | None:
    """'date', 'time', 'duration', 'percent', 'text' or None, from ONE section's codes outside quotes and brackets."""
    bare = re.sub(r'"[^"]*"?', '', section)
    bare = re.sub(r'\\.', '', bare)
    bare = re.sub(r'[_*].', '', bare)
    if re.search(r'\[(?:h+|m+|s+)\]', bare, re.I):
        return 'duration'
    bare = re.sub(r'\[[^\]]*\]?', '', bare).lower().replace('general', '')
    # Year, day, era and Buddhist-year codes (`e`, `g`, `b`; `e` not an exponent's `E+`): a date (independent read 1, D10a).
    if re.search(r'[ydbg]', bare) or re.search(r'e(?![+-])', bare):
        return 'date'
    if re.search(r'[hs]', bare) or 'am/pm' in bare or 'a/p' in bare:
        return 'time'
    if 'm' in bare:
        return 'date'  # a month alone
    if '%' in bare:
        return 'percent'
    if '@' in bare and not re.search(r'[0#?]', bare):
        return 'text'  # the section for a text value: a number is never shown by it
    return None


def _format_kind(code: str) -> str | None:
    """'date', 'time', 'duration', 'percent', None (a plain number), or 'uncertain', from a number format's codes
    outside quotes and brackets (ruling (c), and the architect's review of d3c777c451). No format is evaluated: a
    format whose sections would show a number as different kinds (`0.00;yyyy-mm-dd`: a positive number takes the
    first, a negative one the second), or that has a condition (`[>=100]yyyy-mm-dd;0.00`: which section applies turns
    on the value), is 'uncertain'. Empty sections and a text-only section (`m/d/yyyy;@`) show no number and are left
    out of the comparison."""
    sections = _format_sections(code)
    if any(re.search(r'\[\s*[<>=]', re.sub(r'"[^"]*"?', '', section)) for section in sections):
        return 'uncertain'
    kinds = {_section_kind(section) for section in sections if section.strip()} - {'text'}
    if len(kinds) > 1:
        return 'uncertain'
    return next(iter(kinds), None)


def iso_date(serial: str, date1904: bool) -> str | None:
    """The ISO date (and time of day, to the millisecond, when the serial has one) a stored date serial stands for,
    ONLY where that is unambiguous: never for a serial below 1, never for serial 60 of the 1900 system (Excel's 29
    February 1900, a day that never was), never past the year 9999 (ruling (c))."""
    from datetime import date, timedelta
    from decimal import Decimal, ROUND_HALF_EVEN
    try:
        value = Decimal(serial)
    except (ArithmeticError, ValueError):  # a syntax error, or an exponent past what a decimal holds
        return None
    if not value.is_finite() or value < 1 or value > 3000000:  # Excel's last day is serial 2958465 (9999-12-31)
        return None
    total = int((value * 86400000).to_integral_value(ROUND_HALF_EVEN))
    days, ms = divmod(total, 86400000)
    if not date1904 and days == 60:
        return None
    base = date(1904, 1, 1) if date1904 else (date(1899, 12, 31) if days < 60 else date(1899, 12, 30))
    try:
        day = base + timedelta(days=days)
    except OverflowError:
        return None
    if not ms:
        return day.isoformat()
    hours, rest = divmod(ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, ms = divmod(rest, 1000)
    return f'{day.isoformat()}T{hours:02}:{minutes:02}:{seconds:02}' + (f'.{ms:03}' if ms else '')


def _small(text: str) -> bool:
    """Digits only, and few enough to be a row, an index or an id (a long run of digits costs time to turn into a
    number)."""
    return 0 < len(text) <= 10 and text.isdigit() and text.isascii()


def _plural(n: int, one: str, many: str) -> str:
    return f'{n} {one if n == 1 else many}'


class _Output:
    """The text being built, held to MAX_ROWS rows and to MAX_CHARS characters (and the index's MAX_BYTES), always at
    a whole row (ruling (d))."""

    def __init__(self):
        self.lines: list[str] = []
        self.chars = self.bytes = self.rows = 0

    def _cost(self, lines):
        joins = len(lines) - (0 if self.lines else 1)
        return (sum(len(line) for line in lines) + joins,
                sum(len(line.encode('utf-8', 'replace')) for line in lines) + joins)

    def add(self, lines, *, row: bool, where: str):
        if row and self.rows >= MAX_ROWS:
            raise _Stop(f'more than {MAX_ROWS:,} rows; the text stops before {where}')
        chars, size = self._cost(lines)
        if self.chars + chars > MAX_CHARS:
            raise _Stop(f'the text would pass {MAX_CHARS:,} characters; it stops before {where}')
        if self.bytes + size > MAX_BYTES:
            raise _Stop(f'the text would pass {MAX_BYTES:,} bytes; it stops before {where}')
        self.lines.extend(lines)
        self.chars += chars
        self.bytes += size
        self.rows += 1 if row else 0

    def fits(self, line):
        chars, size = self._cost([line])
        return self.chars + chars <= MAX_CHARS and self.bytes + size <= MAX_BYTES


class _Faults:
    """What makes a reading partial, counted, with the first of each kind named."""

    def __init__(self):
        self.kinds: dict[str, list] = {}

    def add(self, kind: str, where: str):
        entry = self.kinds.setdefault(kind, [0, where])
        entry[0] += 1

    def said(self):
        words = {
            'undecoded': lambda n, w: f'{_plural(n, "cell", "cells")} could not be decoded (first: {w})',
            'unsaved': lambda n, w: (f'{_plural(n, "formula has", "formulas have")} no saved result (first: {w}), '
                                     'so the file was never calculated'),
            'long': lambda n, w: f'{w}: value longer than a citable line'
                                 + (f' (and {n - 1} more)' if n > 1 else ''),
            'row-order': lambda n, w: f'rows out of order (first: {w})' + (f' ({n} times)' if n > 1 else ''),
            'cell-order': lambda n, w: f'cells out of order (first: {w})' + (f' ({n} times)' if n > 1 else ''),
            'range': lambda n, w: w + (f' (and {n - 1} more)' if n > 1 else ''),
        }
        order = ('undecoded', 'row-order', 'cell-order', 'range', 'unsaved', 'long')
        return [words[kind](*self.kinds[kind]) for kind in order if kind in self.kinds]


class _SheetCells:
    """One sheet part's cells, read as the parser meets them and written to the shared output a row at a time."""

    def __init__(self, out, faults, *, number, name, state, labels, styles, date1904, limit):
        self.out, self.faults, self.labels, self.styles, self.date1904 = out, faults, labels, styles, date1904
        self.number, self.name, self.state, self.limit = number, name, state, limit
        self.path: list[str] = []
        self.row = self.cell = None
        self.row_depth = self.cell_depth = 0
        self.last_row = 0
        self.headed = False
        self.formulas = 0
        self.is_sheet = False
        #: The ranges of array and data-table formulas still open (r1, c1, r2, c2, label, ref), and the current row's
        #: share of them (c1, c2, label), sorted, so a cell finds its range by bisection (independent read 1, D2).
        self.ranges: list = []
        self.spans: list = []
        #: The depth of a row that was refused (out of order, unreadable number): its cells are skipped, not miscounted.
        self.skip = 0

    # -- the header and the lines ---------------------------------------------------------------------------- #
    def header(self):
        marker = f' ({self.state})' if self.state else ''
        return f'## Sheet {self.number}{marker}: {_escape_name(self.name)}'

    def prefix(self, row, more):
        marker = f' ({self.state})' if self.state else ''
        return f'{_escape_name(self.name)}!{row}{" (cont.)" if more else ""}{marker}: '

    def _emit(self, row, cells):
        lines, line = [], None
        for address, shown in cells:
            if line is not None and len(line) + 3 + len(shown) <= self.limit:
                line += ' | ' + shown
                continue
            if line is not None:
                lines.append(line)
            line = self.prefix(row, bool(lines)) + shown
            if len(line) > self.limit:
                self.faults.add('long', f'{_escape_name(self.name)}!{row} cell {address}')
        lines.append(line)
        where = f'{_escape_name(self.name)}!{row}'
        if not self.headed:
            self.out.add([self.header()] + lines, row=True, where=where)
            self.headed = True
        else:
            self.out.add(lines, row=True, where=where)

    def finish(self):
        if self.is_sheet and not self.headed:
            self.out.add([self.header()], row=False, where=f'the header of sheet {self.number}')
            self.headed = True

    # -- the parser's three handlers --------------------------------------------------------------------------- #
    def start(self, name, attributes):
        local = _local(name)
        if not self.path:
            if local not in ('worksheet', 'macrosheet'):
                raise _NotASheet(local)
            self.is_sheet = True
        self.path.append(local)
        parent = self.path[-2] if len(self.path) > 1 else None
        if local == 'row' and parent == 'sheetData' and self.cell is None:
            self._open_row(attributes)
        elif local == 'c':
            if parent == 'row' and self.row is None and self.skip:
                return  # a cell of a refused row: the row is named once, its cells are not miscounted
            if parent != 'row' or self.row is None or self.cell is not None:
                self.faults.add('undecoded', f'{_escape_name(self.name)}: a cell outside a row')
                return
            self.cell = {'r': attributes.get('r'), 't': attributes.get('t'), 's': attributes.get('s'),
                         'v': None, 'f': None, 'fa': None, 'is': None, 'twice': False, 'held': 0}
            self.cell_depth = len(self.path)
        elif self.cell is not None and len(self.path) == self.cell_depth + 1 and local in ('v', 'f', 'is'):
            if self.cell[local] is not None and local == 'v':
                self.cell['twice'] = True  # two values in one cell: never joined (independent read 1, D9)
            if self.cell[local] is None:
                self.cell[local] = []
            if local == 'f':
                self.cell['fa'] = dict(attributes)

    def end(self, name):
        local = self.path.pop()
        if local == 'c' and self.cell is not None and len(self.path) == self.cell_depth - 1:
            cell, self.cell = self.cell, None
            self._close_cell(cell)
        elif local == 'row' and self.row is not None and len(self.path) == self.row_depth - 1:
            row, self.row = self.row, None
            if row['cells']:
                self._emit(row['number'], row['cells'])
        elif local == 'row' and self.skip and len(self.path) == self.skip - 1:
            self.skip = 0

    def text(self, data):
        cell = self.cell
        if cell is None or len(self.path) <= self.cell_depth:
            return
        child, top = self.path[self.cell_depth], self.path[-1]
        if len(self.path) == self.cell_depth + 1 and child in ('v', 'f'):
            cell[child].append(data)
        elif child == 'is' and top == 't' and 'rPh' not in self.path[self.cell_depth:]:
            cell['is'].append(data)
        else:
            return
        cell['held'] += len(data)
        if cell['held'] + self.row['chars'] > MAX_CHARS:  # one cell alone past the limit is never held whole (D1)
            raise _Stop(self._too_big())

    def _too_big(self):
        return (f'row {_escape_name(self.name)}!{self.row["number"]} is larger than the text limit ({MAX_CHARS:,} '
                f'characters, {MAX_BYTES:,} bytes); the text stops before it')

    def _open_range(self, ref, kind, at, where):
        """The note of an array or data-table formula's range, recorded so every cell of it is marked as a cached
        result; None (and a named fault) for a range that cannot be decoded or does not start at its formula."""
        match = _RANGE.match(ref)
        if match:
            c1, r1 = _column_number(match.group(1)), int(match.group(2))
            c2, r2 = (_column_number(match.group(3)), int(match.group(4))) if match.group(3) else (c1, r1)
        if not match or c1 > c2 or r1 > r2 or c2 > _MAX_COLUMN or r2 > _MAX_ROW or (r1, c1) != at:
            self.faults.add('range', f'formula range {ref[:40]!r} cannot be decoded (at {where})')
            return None
        label = f'{"array" if kind == "array" else "data table"} {ref}'
        for a1, b1, a2, b2, _other, other_ref in self.ranges:
            if not (c2 < b1 or c1 > b2 or r2 < a1 or r1 > a2):
                self.faults.add('range', f'formula ranges {other_ref} and {ref} overlap')
                return label
        if len(self.ranges) >= MAX_OPEN_RANGES:
            self.faults.add('range', f'more than {MAX_OPEN_RANGES:,} array or data table ranges are open at once '
                                     f'(at {where})')
            return label
        import bisect
        self.ranges.append((r1, c1, r2, c2, label, ref))
        bisect.insort(self.spans, (c1, c2, label))
        return label

    def _range_at(self, at):
        import bisect
        if not self.spans:
            return None
        i = bisect.bisect_right(self.spans, (at[1], _MAX_COLUMN + 1, '')) - 1
        if i >= 0 and self.spans[i][0] <= at[1] <= self.spans[i][1]:
            return self.spans[i][2]
        return None

    # -- rows and cells ------------------------------------------------------------------------------------------ #
    def _open_row(self, attributes):
        given = attributes.get('r')
        if given is None:
            number = self.last_row + 1
        elif _small(given) and 0 < int(given) <= _MAX_ROW:
            number = int(given)
        else:
            self.faults.add('undecoded', f'{_escape_name(self.name)}: a row numbered {given[:20]!r}')
            self.skip = len(self.path)
            return
        if number <= self.last_row:
            self.faults.add('row-order', f'{_escape_name(self.name)}!{number} after row {self.last_row}')
            self.skip = len(self.path)
            return
        self.last_row = number
        self.row = {'number': number, 'cells': [], 'column': 0, 'chars': len(self.prefix(number, True)), 'bytes': 0}
        self.row_depth = len(self.path)
        if self.ranges:  # the ranges this row is inside, by column
            self.ranges = [one for one in self.ranges if one[2] >= number]
            self.spans = sorted((c1, c2, label) for r1, c1, _r2, c2, label, _ref in self.ranges if r1 <= number)

    def _close_cell(self, cell):
        row = self.row
        where = f'{_escape_name(self.name)}!{row["number"]}'
        reference = cell['r']
        if reference is None:
            column = row['column'] + 1
        else:
            match = _ADDRESS.match(reference)
            column = _column_number(match.group(1)) if match else 0
            if not match or column > _MAX_COLUMN or int(match.group(2)) != row['number']:
                self.faults.add('undecoded', f'{where}: a cell addressed {reference!r}')
                return
        if column <= row['column'] or column > _MAX_COLUMN:
            self.faults.add('cell-order', f'{where} cell {_column_letters(min(column, _MAX_COLUMN))}{row["number"]}')
            return
        row['column'] = column
        address = f'{_column_letters(column)}{row["number"]}'
        shown = self._shown(cell, f'{where} cell {address}', (row['number'], column))
        if shown is not None:
            piece = f'{address}={shown}'
            # What the row will emit, counted as it is kept: a label repeated in every cell of a row is never held past
            # the text limit (independent read 1, D1).
            row['chars'] += len(piece) + 3
            row['bytes'] += len(piece.encode('utf-8', 'replace')) + 3
            if row['chars'] > MAX_CHARS or row['bytes'] > MAX_BYTES:
                raise _Stop(self._too_big())
            row['cells'].append((address, piece))

    def _shown(self, cell, where, at):
        kind = cell['t'] or 'n'
        if cell['twice']:
            self.faults.add('undecoded', f'{where}: a cell with two values')
            return None
        value = None if cell['v'] is None else ''.join(cell['v'])
        notes = []
        formula = cell['f']
        if formula is None:
            label = self._range_at(at)  # a cell of an array or data-table formula's range: its cached result
            if label:
                notes += [label, 'cached']
        else:
            self.formulas += 1
            written, attributes = ''.join(formula), cell['fa'] or {}
            label = None
            if attributes.get('t') in ('array', 'dataTable') and 'ref' in attributes:
                label = self._open_range(attributes['ref'], attributes['t'], at, where)
            if written:
                notes.append('=' + _escape_note(written))
            elif attributes.get('t') == 'shared':
                notes.append(f'shared formula {_escape_note(str(attributes.get("si", "?")))}')
            elif attributes.get('t') == 'dataTable':
                notes.append(label or 'data table')
                label = None
            else:
                notes.append('formula')
            if label:
                notes.append(label)
            # The saved result is what the file says the formula gave when it was last calculated: never a fresh
            # calculation. A formula with none (no `<v>`, or an empty one that is not a text result) was never saved.
            saved = value is not None and (value != '' or kind == 'str')
            if kind == 'inlineStr':
                saved = cell['is'] is not None
            if not saved:
                self.faults.add('unsaved', where)
                return f' [{"] [".join(notes)}] [no saved result]'
            notes.append('cached')
        if kind == 'n':
            if value is None or value == '':
                return None if formula is None else ''
            if not _NUMBER.match(value):
                self.faults.add('undecoded', f'{where}: a number written {value[:40]!r}')
                return f'{escape_value(value)} [not decoded]'
            return value + ''.join(f' [{note}]' for note in notes) + self._format(cell['s'], value)
        if kind == 's':
            if value is None or value == '':
                return None if formula is None else ''
            if self.labels is None or not _small(value) or int(value) >= len(self.labels):
                self.faults.add('undecoded', f'{where}: a label {value[:40]!r} that is not in the labels part')
                return None
            label = self.labels[int(value)]
            if self.row['chars'] + len(label) > MAX_CHARS:  # before it is escaped and kept once more (D1)
                raise _Stop(self._too_big())
            shown = _text_shown(label)
        elif kind == 'inlineStr':
            shown = _text_shown(''.join(cell['is'] or []))
        elif kind == 'b':
            if value in (None, '') and formula is None:
                return None
            if value not in ('0', '1'):
                self.faults.add('undecoded', f'{where}: a boolean written {str(value)[:40]!r}')
                return None
            shown = 'TRUE' if value == '1' else 'FALSE'
        elif kind == 'str':  # a formula's cached text result: marked as any text is
            shown = _text_shown(value or '')
        elif kind == 'e':
            shown = escape_value(value or '')
        elif kind == 'd':  # an ISO 8601 date cell (strict files): said, so a text that looks the same is told apart
            shown = escape_value(value or '') + (' [date cell]' if value else '')
        else:
            self.faults.add('undecoded', f'{where}: a cell of type {kind[:20]!r}')
            return None
        if shown == '' and formula is None:
            return None  # an empty text is no value
        return shown + ''.join(f' [{note}]' for note in notes)

    def _format(self, style, value):
        """The note a number's format earns: a date, a time, a duration or a percent, with its code (ruling (c))."""
        formats, codes = self.styles
        if not formats and style in (None, '0'):
            return ''
        index = 0 if style is None else (int(style) if _small(style) else -1)
        if not 0 <= index < len(formats):
            return '' if not formats and index == 0 else f' [style {_escape_note(str(style)[:20])} not found]'
        number = formats[index]
        system = '1904' if self.date1904 else '1900'
        if number in codes:  # a custom code wins, whatever id it reuses
            code = codes[number]
            kind = _format_kind(code)
        elif number in _LOCALE_FORMATS:
            kind = _LOCALE_FORMATS[number]
            if kind == 'locale':  # no calendar inference and no kind label (review 2, 4325)
                return f' [built-in format {number}, locale-dependent, {system} system]'
            code = f'built-in format {number}'
        elif number in _BUILTIN_FORMATS:
            code = _BUILTIN_FORMATS[number]
            kind = _format_kind(code)
        else:
            return f' [format {number} not defined]'
        shown = _code_shown(code)
        if kind == 'date':
            iso = iso_date(value, self.date1904)
            return f' [date: {shown}, {system} system]' + (f' = {iso}' if iso else '')
        if kind == 'time':
            return f' [time: {shown}, {system} system]'
        if kind == 'duration':
            return f' [duration: {shown}]'
        if kind == 'percent':
            return f' [{shown}]'
        if kind == 'uncertain':  # the raw value, the format and the epoch; no type, no ISO date
            return f' [format: {shown}, {system} system]'
        if code.strip().lower() == 'general':
            return ''  # General: the number shows as it is stored
        # Any other format (a currency, a unit in quotes, a scale such as `0.0,,"M"`, the text format `@`), beside the
        # number and never evaluated: the reader sees 8100000 was looked at as 8.1M (Metis, the non-author gate).
        return f' [format: {shown}]'


def _relations(archive, keys: dict, key: str | None) -> dict:
    """{id: (type, normalized target)} of a part's relationships (internal ones only); {} for none."""
    import posixpath
    found: dict = {}
    folder, _, name = (key or '').rpartition('/')
    relations = f'{folder}/_rels/{name}.rels' if folder else f'_rels/{name}.rels'
    if relations not in keys:
        return found

    def relation(tag, attributes):
        if _local(tag) == 'Relationship' and attributes.get('TargetMode', '').lower() != 'external':
            target = attributes.get('Target', '').strip()
            found[attributes.get('Id')] = (attributes.get('Type', ''), _normal(
                target if target.startswith('/') else posixpath.join(folder, target.replace('\\', '/'))))
    with archive.open(keys[relations]) as stream:
        _parse(stream, MAX_PACKAGE_LIST_BYTES, start=relation, what='package list')
    return found


def _workbook_part(archive, keys: dict) -> str | None:
    """The workbook part: the package's office document, else `xl/workbook.xml`."""
    for kind, target in _relations(archive, keys, '').values():
        if kind.rstrip().endswith('/officeDocument') and target in keys:
            return target
    if 'xl/workbook.xml' in keys:
        return 'xl/workbook.xml'
    return None


def _workbook_list(archive, keys: dict, key: str) -> tuple[list, bool, bool]:
    """([(name, state, relationship id)], date1904, recalculate on opening) from the workbook part."""
    sheets, flags = [], {'date1904': False, 'recalc': False}

    def start(name, attributes):
        local = _local(name)
        if local == 'sheet':
            rid = next((value for attribute, value in attributes.items() if _local(attribute) == 'id'), None)
            sheets.append((attributes.get('name', ''), attributes.get('state', 'visible'), rid))
        elif local == 'workbookPr':
            flags['date1904'] = attributes.get('date1904', '').strip().lower() in ('1', 'true')
        elif local == 'calcPr':
            flags['recalc'] = attributes.get('fullCalcOnLoad', '').strip().lower() in ('1', 'true')
    with archive.open(keys[key]) as stream:
        _parse(stream, MAX_PACKAGE_LIST_BYTES, start=start, what='package list')
    return sheets, flags['date1904'], flags['recalc']


def _styles(archive, keys: dict, key: str | None) -> tuple[list, dict]:
    """([number format id of each cell format], {custom format id: code}); ([], {}) for a workbook with no styles."""
    formats: list = []
    codes: dict = {}
    if key is None or key not in keys:
        return formats, codes
    inside = {'cellXfs': 0, 'numFmts': 0}

    def number(text):
        text = (text or '0').strip()
        return int(text) if _small(text) else -1

    def start(name, attributes):
        local = _local(name)
        if local in inside:
            inside[local] += 1
        elif local == 'xf' and inside['cellXfs']:
            formats.append(number(attributes.get('numFmtId')))
        elif local == 'numFmt' and inside['numFmts']:
            codes[number(attributes.get('numFmtId'))] = attributes.get('formatCode', '')

    def end(name):
        local = _local(name)
        if local in inside and inside[local]:
            inside[local] -= 1
    with archive.open(keys[key]) as stream:
        _parse(stream, MAX_PACKAGE_LIST_BYTES, start=start, end=end, what='package list')
    return formats, codes


def _label_table(archive, name: str, room: int) -> tuple[list, int]:
    """(every shared string, in order, exactly as stored: its runs joined, its phonetic runs left out; bytes read)."""
    items: list = []
    current: list = []
    state = {'si': 0, 'rPh': 0, 't': 0, 'chars': 0}

    def start(tag, _attributes):
        local = _local(tag)
        if local == 'si':
            state['si'] += 1
            current.clear()
        elif local == 'rPh':
            state['rPh'] += 1
        elif local == 't' and state['si'] and not state['rPh']:
            state['t'] += 1

    def end(tag):
        local = _local(tag)
        if local == 'si' and state['si']:
            state['si'] -= 1
            items.append(''.join(current))
            current.clear()
            if len(items) > MAX_LABELS:
                raise _Unchecked(f'workbook labels hold more than {MAX_LABELS:,} entries, so its cells were not read')
        elif local == 'rPh' and state['rPh']:
            state['rPh'] -= 1
        elif local == 't' and state['t']:
            state['t'] -= 1

    def text(data):
        if state['t']:
            current.append(data)
            state['chars'] += len(data)
            if state['chars'] > MAX_LABEL_CHARS:
                raise _Unchecked(f'workbook labels hold more than {MAX_LABEL_CHARS:,} characters, so its cells were '
                                 'not read')
    with archive.open(name) as stream:
        used = _parse(stream, room, start, end, text)
    return items, used


def _not_read(keys: dict, accounted: set) -> list[str]:
    """What the package holds that the cell reader did not read, named by kind ('2 charts', '1 picture'), in a fixed
    order; any part it neither read nor knows to hold no content is 'other part'."""
    counts: dict = {}
    for key in sorted(keys):
        if key.endswith('/') or key in accounted:
            continue
        for pattern, one, many in _NOT_READ_KINDS:
            if pattern.match(key):
                counts[(one, many)] = counts.get((one, many), 0) + 1
                break
        else:
            if not _NOT_CONTENT.match(key):
                counts[('other part', 'other parts')] = counts.get(('other part', 'other parts'), 0) + 1
    order = [(one, many) for _pattern, one, many in _NOT_READ_KINDS] + [('other part', 'other parts')]
    return [_plural(counts[kind], *kind) for kind in order if kind in counts]


def read_cells(source_bytes: bytes) -> CellText | None:
    """PURE. A workbook's cell values as text (see above), with why it is only part of the workbook when it is; None
    when the bytes are not a workbook package at all (not a zip, or a zip with neither a workbook nor a sheet in it):
    then, and only then, Spotlight is asked."""
    import io
    if not zipfile.is_zipfile(io.BytesIO(source_bytes)):
        return None
    limit = citable_line_length()
    if not limit:
        return CellText('', 'the longest citable line (READ_CUT in tropo-evidence.py) could not be read, so the '
                            'cells were not laid out')
    out, faults = _Output(), _Faults()
    reasons: list[str] = []
    try:
        archive = zipfile.ZipFile(io.BytesIO(source_bytes))
        keys: dict = {_normal(name): name for name in archive.namelist()}
        sheet_names, label_names = _classify(archive, keys)
        sheet_keys = {_normal(name) for name in sheet_names}
        label_keys = {_normal(name) for name in label_names}
        workbook = _workbook_part(archive, keys)
        if workbook is None and not sheet_keys:
            return None  # a zip, and no workbook: not a workbook at all
        accounted = {workbook} if workbook else set()
        listed, date1904, recalc = _workbook_list(archive, keys, workbook) if workbook else ([], False, False)
        relations = _relations(archive, keys, workbook) if workbook else {}
        by_kind = {}
        for kind, target in relations.values():
            by_kind.setdefault(kind.rstrip().rpartition('/')[2].lower(), []).append(target)
        styles_key = next((t for t in by_kind.get('styles', []) if t in keys), None) or \
            ('xl/styles.xml' if 'xl/styles.xml' in keys else None)
        styles = _styles(archive, keys, styles_key)
        accounted.add(styles_key)
        labels_key = next((t for t in by_kind.get('sharedstrings', []) if t in keys), None) or \
            ('xl/sharedstrings.xml' if 'xl/sharedstrings.xml' in keys else None) or \
            (next(iter(label_keys)) if len(label_keys) == 1 else None)
        room = MAX_SHEET_BYTES
        labels = None
        if labels_key is not None:
            labels, used = _label_table(archive, keys[labels_key], room)
            room -= used
            accounted.add(labels_key)
        plan, seen = [], {}
        for number, (name, state, rid) in enumerate(listed, 1):
            target = relations.get(rid, (None, None))[1] if rid else None
            state = {'hidden': 'hidden', 'veryhidden': 'very hidden'}.get(str(state).lower(), '')
            if target is None or target not in keys:
                reasons.append(f'the workbook lists sheet {_escape_name(name)!r} and its part cannot be found')
                continue
            if target in seen:  # read once, and said (independent read 1, D9)
                reasons.append(f'the workbook lists the part of sheet {_escape_name(seen[target])!r} twice (also as '
                               f'{_escape_name(name)!r})')
                continue
            plan.append((number, name, state, target, True))
            seen[target] = name
        number = len(listed)
        for key in sorted(sheet_keys - set(seen)):  # a part that is a sheet whatever the workbook's list says (slice 2)
            number += 1
            plan.append((number, key, 'not in the workbook list', key, False))
        formulas = 0
        for number, name, state, key, is_listed in plan:
            reader = _SheetCells(out, faults, number=number, name=name, state=state, labels=labels, styles=styles,
                                 date1904=date1904, limit=limit)
            fresh = key not in accounted  # a labels part whose root could not be told at first is also on the list
            accounted.add(key)
            try:
                with archive.open(keys[key]) as stream:
                    room -= _parse(stream, room, reader.start, reader.end, reader.text)
            except _NotASheet as root:
                if is_listed:  # the workbook says it is a sheet and it is not one: said, never dropped (D9)
                    reasons.append(f'sheet {_escape_name(name)!r} is not a worksheet (its part holds {str(root)[:40]})')
                elif fresh:
                    accounted.discard(key)  # an unlisted part that is not a sheet: named below as what was not read
                continue
            finally:
                formulas += reader.formulas
            reader.finish()
    except _Stop as stop:
        reasons.insert(0, str(stop))
        return CellText('\n'.join(out.lines), '; '.join(reasons + faults.said()))
    except _Unchecked as exc:
        return CellText('\n'.join(out.lines), '; '.join([f'workbook cells were not all read: {exc}'] + reasons))
    except Exception:  # noqa: BLE001 - a workbook whose parts cannot be read is never read as complete
        return CellText('\n'.join(out.lines), 'workbook cells could not be read')
    reasons += faults.said()
    if recalc and formulas:
        reasons.append('the workbook asks to be recalculated when it is opened, so its saved formula results may not '
                       'be current')
    missing = _not_read(keys, accounted)
    if missing:
        said = 'not read: ' + ', '.join(missing)
        line = '## Not read: ' + ', '.join(missing)
        if out.fits(line):
            out.lines.append(line)
        reasons.append(said)
    return CellText('\n'.join(out.lines), '; '.join(reasons) or None)


def _cell_text(path: Path) -> CellText | None:
    """The cell reader's text of a workbook file, through the guard every reader of bytes uses (`_read_regular`: never
    a cloud placeholder, a pipe or a device); None when the file is not a workbook at all."""
    data = _read_regular(path, MAX_WORKBOOK_BYTES)
    if data is None:
        return CellText('', f'workbook file could not be read whole (larger than {MAX_WORKBOOK_BYTES >> 20} MiB, or '
                            'not a plain file now)')
    return read_cells(data)


def _cap(text: str) -> tuple[str, bool]:
    """(text, cut): cut to whichever of MAX_CHARS and MAX_BYTES comes first, on a whole character. `cut` is true
    only when something did not fit: a text that fits exactly is whole."""
    cut = False
    if len(text) > MAX_CHARS:
        text, cut = text[:MAX_CHARS], True
    raw = text.encode('utf-8', 'replace')
    if len(raw) > MAX_BYTES:
        text, cut = raw[:MAX_BYTES].decode('utf-8', 'ignore'), True
    return text, cut


def looks_cut(text: str) -> bool:
    """A GUESS from the text alone, for callers that do not know: whether `text` ends where a limit cut it. The
    extractor itself knows exactly (`_extract` returns it) and never uses this."""
    if len(text) >= MAX_CHARS:
        return True
    # A cut at the byte ceiling stops at most three bytes short of it, and only when its last character did
    # not fit whole: an ASCII text below the character cap is never cut.
    return not text.isascii() and len(text.encode('utf-8', 'replace')) > MAX_BYTES - 4


def _extract(path: Path) -> tuple[str, str, bool, bool]:
    """(status, text, spotlight_ran, cut). Never raises on a bad document."""
    try:
        st = os.lstat(path)
    except OSError:
        return 'missing', '', False, False
    # Never trigger a cloud download to index something.
    if getattr(st, 'st_flags', 0) & SF_DATALESS:
        return 'dataless', '', False, False
    if path.suffix.lower() not in EXTRACTABLE:
        return 'unsupported', '', False, False
    if path.suffix.lower() == '.xlsx':
        # The cell reader goes first for a workbook (ruling (a)): Spotlight returns labels and never a cell value, so
        # it is asked only for a file that cannot be opened as a workbook at all. The reader answers (the third value
        # True), so an empty reading is a real one; its text is never stripped, cut or capped here: it stops itself at
        # a whole row and says why (`CellText.reason`).
        cells = _cell_text(path)
        if cells is not None:
            return ('ok' if cells else 'empty'), cells, True, False

    spotlight = _mdimport(path)  # already decoded at its output boundary; None when it could not run
    text = spotlight or ''
    # The rule has always counted Spotlight's own (escaped) length, not the decoded one: a short Chinese text
    # is long to it and stays Spotlight's.
    measured = spotlight.raw_length if isinstance(spotlight, SpotlightText) else len(text.strip())
    stopped = False
    if measured < 40:
        fallback = _plain_text(path)
        if len(fallback.strip()) > measured:
            # The plain reader's text is as it always was, including its `\\n` to newline step.
            text = fallback.replace('\\n', '\n')
            stopped = bool(getattr(fallback, 'stopped', False))  # it left labels out: that is a cut, said as one
    text, cut = _cap(text.strip())
    cut = cut or stopped
    if not text and spotlight is None and path.suffix.lower() not in FALLBACK_SUFFIXES:
        return UNREAD, '', False, False  # nothing on this machine can read it; not the same as a file with no text
    return ('ok' if text else 'empty'), text, spotlight is not None, cut


def extract(path: Path) -> tuple[str, str]:
    """Return (status, text). Never raises on a bad document."""
    status, text, _ran, _cut = _extract(path)
    return status, text


def _is_placeholder(path: Path) -> bool:
    """True when the file, or what a link at that path points to, is a cloud placeholder (SF_DATALESS): opening one
    downloads it, so nothing here opens one (Argus A230, 4311). Looking at it costs no download."""
    for look in (os.lstat, os.stat):
        try:
            if getattr(look(path), 'st_flags', 0) & SF_DATALESS:
                return True
        except OSError:
            continue
    return False


def _open_regular(path: Path):
    """The file opened for reading, or None when it is not a regular file (a named pipe, a device, a folder: opening
    a pipe blocks for good and a device never ends) or is a cloud placeholder (opening it downloads it). A link to a
    regular file is followed, as it always was."""
    if _is_placeholder(path):
        return None
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):
            return None  # looked at BEFORE it is opened: a device behind a link is never opened at all
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOCTTY', 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            return None
        return os.fdopen(fd, 'rb')
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        return None


def sha256_of(path: Path) -> str | None:
    """Content hash — only ever called on a materialized file. None for anything that is not a regular file."""
    h = hashlib.sha256()
    fh = _open_regular(path)
    if fh is None:
        return None
    try:
        with fh:
            for block in iter(lambda: fh.read(1 << 20), b''):
                h.update(block)
    except OSError:
        return None
    return h.hexdigest()


def _read_regular(path: Path, limit: int | None = None) -> bytes | None:
    """A regular file's bytes, or None (the guard `sha256_of` has); None too for one larger than `limit`."""
    fh = _open_regular(path)
    if fh is None:
        return None
    try:
        with fh:
            if limit is None:
                return fh.read()
            data = bytearray()  # in pieces: one read(limit + 1) would set aside the whole bound before reading a byte
            while True:
                piece = fh.read(1 << 20)
                if not piece:
                    return bytes(data)
                data += piece
                if len(data) > limit:
                    return None
    except OSError:
        return None


# --------------------------------------------------------------------------
# cache
# --------------------------------------------------------------------------

def cache_path(root: Path, uid: str) -> Path:
    return root / CACHE_DIRNAME / f'{uid}.json'


def cache_read(root: Path, uid: str) -> dict | None:
    p = cache_path(root, uid)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text())
    except Exception:
        return None
    return data if isinstance(data, dict) else None  # valid JSON that is not a record is no record


def cache_write(root: Path, uid: str, rec: dict) -> None:
    p = cache_path(root, uid)
    p.parent.mkdir(parents=True, exist_ok=True)
    # One temporary file per write, never one shared by name: two writers of one record would otherwise
    # replace each other's half-written file and a reader could see a torn record.
    tmp = p.with_name(f'{p.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp')
    try:
        tmp.write_text(json.dumps(rec, indent=1))
        tmp.replace(p)  # atomic
    finally:
        if tmp.exists():
            tmp.unlink()


def is_current(rec: dict | None, content_hash: str | None) -> bool:
    """The whole point of the cache key: identity + content, never path."""
    return bool(rec) and bool(content_hash) and rec.get('content_sha256') == content_hash


def is_legacy(rec: dict | None) -> bool:
    """A record written before extraction version 2 (v1.106 and earlier): no stamp, no digest. A stamp that is
    not a whole number cannot be trusted, so it reads as legacy too, never as a crash."""
    if not rec:
        return False
    version = rec.get('extraction_version')
    return not (isinstance(version, int) and not isinstance(version, bool) and version >= EXTRACTION_VERSION)


def is_newer(rec: dict | None) -> bool:
    """A record from a newer extraction version than this code writes: never downgraded."""
    version = (rec or {}).get('extraction_version')
    return isinstance(version, int) and not isinstance(version, bool) and version > EXTRACTION_VERSION


def text_digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest()


def cache_record(uid: str, content_hash: str | None, path: Path, status: str, text: str, executive: str,
                 reason: str | None = None, reader: str | None = None) -> dict:
    record = {
        'uid': uid,
        'content_sha256': content_hash,
        'source_filename': path.name,
        'status': status,
        'chars': len(text),
        'extracted_by': executive,
        'text': text,
        'extraction_version': EXTRACTION_VERSION,
        'text_sha256': text_digest(text),
    }
    if reader:
        record['reader'] = str(reader)  # per reader (slice 3): the global extraction version is unchanged
    if status == INCOMPLETE:
        record['incomplete_reason'] = reason or 'incomplete'
    return record


#: Why a workbook read by anything but the cell reader is never whole (f015a2ba031c slice 3, ruling (a)).
SPOTLIGHT_LABELS = 'read by Spotlight, which returns labels only (the file could not be opened as a workbook)'
PLAIN_LABELS = 'read by the plain reader, which returns labels only (the file could not be opened as a workbook)'


def judged(path: Path, status: str, text: str, cut: bool | None = None,
           reader: str | None = None, spotlight_ran: bool = True) -> tuple[str, str | None]:
    """(status, reason): a reading (`ok`, or `empty`: a workbook of figures and no labels) of a file known to be
    only part of it becomes INCOMPLETE, with why. A workbook read by the cell reader carries its own verdict, from
    the bytes it read (`CellText.reason`); a workbook read any other way (Spotlight, for a file that is not a workbook
    package) is never whole."""
    if status not in ('ok', 'empty'):
        return status, None
    if path.suffix.lower() == '.xlsx':
        reason = getattr(text, 'reason', None) if reader == CELL_READER else (
            SPOTLIGHT_LABELS if spotlight_ran else PLAIN_LABELS)  # the reader that did read it (D10d)
        return (INCOMPLETE, reason) if reason else (status, None)
    reason = incompleteness(path.suffix, None, text, cut)
    return (INCOMPLETE, reason) if reason else (status, None)


def _kept_reading(existing: dict, old: str) -> dict:
    """The exact prior text of a record that is being replaced, with its digest and where it came from."""
    return {
        'extraction_version': existing.get('extraction_version'),
        'text_sha256': existing.get('text_sha256') or text_digest(old),
        'status': existing.get('status'),
        'chars': existing.get('chars', len(old)),
        'extracted_by': existing.get('extracted_by'),
        'text': old,
    }


def extract_and_cache(root: Path, uid: str, path: Path, executive: str, *, force: bool = False,
                      replace_legacy: bool = False, dry_run: bool = False,
                      before_write=None) -> tuple[str, str, str]:
    """Read one file and keep its text in the cache. The one place that does it: `sync` calls it, and so will
    reading a file's text right after it is filed.

    Returns (outcome, status, text). Outcomes: `missing`, `dataless` (a cloud placeholder, never downloaded),
    `unreadable` (the file exists but cannot be opened: the cache is left exactly as it was), `cached` (current,
    left alone), `newer` (a record from a newer extraction version: never downgraded), `kept` (Spotlight could not run and the
    plain reader read something different: the good record stays), `extracted`, `unread`
    (no reader on this machine, or nothing here could confirm an empty file: never cached, so a later run on a
    Mac reads it), and for a record that is CURRENT (its source unchanged) and about to be re-read by --force:
    `restamped` (a legacy record, same text, now stamped), `replaced` (new text; the exact old text and digest
    kept, under `legacy` for a legacy record and in the `prior` list for a current one, an earlier `legacy` block
    never overwritten) or `refused` (new text differs and --replace was not given; nothing written, because a
    line cited against the old text could silently point somewhere else). An ordinary run never touches a
    current record, legacy or not. A dry run says what each would be,
    as `would-extract`, `would-restamp`, `would-replace` or `would-refuse`, and writes nothing.
    A reading `incompleteness` finds partial is stored with status `incomplete` and its `incomplete_reason`,
    never `ok` (f015a2ba031c slice 2, Argus A230 4290).

    `before_write`, when given, is called with the staged record just before it would be written: a non-empty
    answer (why not) means nothing is written, the cache stays as it was, and the outcome is `withheld`. The read
    after filing uses it to check the pair, the actor and the source's bytes again BEFORE the text is published
    (Argus A230, 4297).
    """
    try:
        st = os.lstat(path)
    except OSError:
        return 'missing', '', ''
    if getattr(st, 'st_flags', 0) & SF_DATALESS:
        return 'dataless', '', ''
    content_hash = sha256_of(path)
    if content_hash is None:
        return 'unreadable', '', ''
    existing = cache_read(root, uid)
    current = is_current(existing, content_hash)
    if current and not force:
        return 'cached', str(existing.get('status') or ''), str(existing.get('text') or '')
    if current and is_newer(existing):
        return 'newer', str(existing.get('status') or ''), str(existing.get('text') or '')
    status, text, spotlight_ran, cut = _extract(path)
    if status == UNREAD or (status == 'empty' and not spotlight_ran):
        return 'unread', status, text
    if not spotlight_ran and current and existing.get('status') == 'ok' and existing.get('text') \
            and text.strip() != str(existing.get('text')).strip():
        # Spotlight could not run, so the plain reader's different reading is not allowed to replace a good record.
        return 'kept', status, text
    reader = getattr(text, 'reader', None)  # the cell reader's stamp, on a workbook it read (slice 3)
    # never `ok` for a reading known to be partial (A230, 4290)
    status, reason = judged(path, status, text, cut, reader, spotlight_ran)
    record = cache_record(uid, content_hash, path, status, str(text), executive, reason, reader)
    outcome = 'extracted'
    if current:
        for kept in ('legacy', 'prior'):  # what earlier replacements kept is carried forward, never clobbered
            if existing.get(kept):
                record[kept] = existing[kept]
        old = str(existing.get('text') or '')
        changed = not (text == old and status == existing.get('status'))
        if is_legacy(existing):
            if not changed:
                outcome = 'restamped'
            elif not replace_legacy:
                outcome = 'refused'
            else:
                record['legacy'] = _kept_reading(existing, old)
                outcome = 'replaced'
        elif changed and old:
            # A current record someone may have cited lines of (Argus A230, 4302): the same rule as a legacy one.
            if not replace_legacy:
                outcome = 'refused'
            else:
                prior = list(existing.get('prior') or [])
                entry = _kept_reading(existing, old)
                if entry['text_sha256'] not in {str(one.get('text_sha256')) for one in prior}:
                    prior.append(entry)
                record['prior'] = prior
                outcome = 'replaced'
    if dry_run:
        return {'extracted': 'would-extract', 'restamped': 'would-restamp', 'replaced': 'would-replace',
                'refused': 'would-refuse'}[outcome], status, text
    if outcome == 'refused':
        return 'refused', status, text
    if before_write is not None and before_write(record):
        return 'withheld', status, text  # staged, not published: the cache is left exactly as it was
    cache_write(root, uid, record)
    return outcome, status, text


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def mounted_records(root: Path, mount_uid: str | None) -> list[dict]:
    """Mounted projections from the index, optionally scoped to one mount."""
    out = []
    idx = root / 'vault' / '00-index.jsonl'
    if not idx.exists():
        return out
    for line in idx.open():
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if rec.get('type') != 'external-artifact':
            continue
        if mount_uid and str(rec.get('mount_uid') or '') != mount_uid:
            continue
        src = rec.get('source_path')
        if src and Path(str(src)).suffix.lower() in EXTRACTABLE:
            out.append(rec)
    return out


def cmd_sync(args, root: Path) -> int:
    records = mounted_records(root, args.mount)
    print(f'{len(records)} extractable mounted document(s)'
          + (f' in mount {args.mount}' if args.mount else ''))
    counts = {'ok': 0, 'cached': 0, 'empty': 0, 'dataless': 0, 'missing': 0,
              'unsupported': 0, 'unread': 0, 'unreadable': 0, 'newer': 0, 'kept': 0, 'legacy': 0, 'refused': 0,
              'replaced': 0, 'restamped': 0}
    names: dict[str, list[str]] = {'unread': [], 'unreadable': [], 'refused': [], 'kept': []}
    incomplete_names: list[str] = []
    replace_legacy = bool(getattr(args, 'replace_legacy', False))
    t0 = time.time()
    for rec in records:
        uid = str(rec.get('uid'))
        path = Path(str(rec.get('source_path')))
        outcome, status, text = extract_and_cache(
            root, uid, path, args.executive, force=args.force, replace_legacy=replace_legacy,
            dry_run=args.dry_run)
        if outcome in ('missing', 'dataless', 'newer'):
            counts[outcome] += 1
            if args.verbose:
                note = {'dataless': '  (not downloading)', 'newer': '  (written by a newer extractor: left alone)'}.get(outcome, '')
                print(f'  {outcome:8} {uid}  {path.name}{note}')
            continue
        if outcome == 'cached':
            counts['cached'] += 1
            if is_legacy(cache_read(root, uid)):
                counts['legacy'] += 1
            continue
        if outcome in ('unread', 'unreadable', 'refused', 'kept'):
            counts[outcome] += 1
            names[outcome].append(path.name)
            if args.verbose:
                why = {'unread': f'not read: {unread_why()}',
                       'unreadable': 'the file cannot be opened: its cache record is left as it is',
                       'refused': 'legacy text would change: nothing written',
                       'kept': 'Spotlight could not run here and the plain reader read something different: '
                               'the existing record stays'}[outcome]
                print(f'  {outcome:9} {uid}  {path.name}  ({why})')
            continue
        if outcome == 'would-refuse':
            counts['refused'] += 1
            names['refused'].append(path.name)
            print(f'  would refuse {uid}  {path.name}  (the text would change; --replace would keep the old)')
            continue
        if outcome.startswith('would-'):
            print(f'  {outcome.replace("-", " ")} {uid}  {path.name}  -> {status} ({len(text):,} chars)')
        elif args.verbose:
            label = '' if outcome == 'extracted' else f'  [{outcome} legacy]'
            print(f'  {status:9} {uid}  {path.name}  ({len(text):,} chars){label}')
        counts[status] = counts.get(status, 0) + 1
        if status == INCOMPLETE and not outcome.startswith('would-'):
            incomplete_names.append(path.name)
        if outcome in ('replaced', 'restamped'):
            counts[outcome] += 1
    el = time.time() - t0
    done_word = 'would extract' if args.dry_run else 'extracted'
    legacy_part = ''.join(f' · {word} {counts[key]}' for key, word in (('replaced', 'replaced'), ('restamped', 'restamped'))
                          if counts[key] and not args.dry_run)
    print(f'\n{done_word} {counts["ok"]} · cached {counts["cached"]} · '
          f'empty {counts["empty"]} · dataless {counts["dataless"]} · '
          f'missing {counts["missing"]}{legacy_part}')
    print(f'{el:.1f}s'
          + (f'  ({el/max(len(records),1)*1000:.0f} ms/doc)' if records else ''))
    # Dataless is a normal state on a cloud mount, not a failure. Say so rather
    # than letting a count look like an error.
    if counts['dataless']:
        print(f'note: {counts["dataless"]} file(s) are cloud placeholders and were '
              f'skipped without downloading. Make them available locally to index them.')
    if counts['unread']:
        shown = ', '.join(names['unread'][:5]) + (' …' if len(names['unread']) > 5 else '')
        print(f'note: {counts["unread"]} file(s) not read: {unread_why()}, or nothing here could confirm an empty '
              f'file: {shown}. They are not cached; a sync that can read them (a Mac) reads them.')
    if counts['unreadable']:
        shown = ', '.join(names['unreadable'][:5]) + (' …' if len(names['unreadable']) > 5 else '')
        print(f'note: {counts["unreadable"]} file(s) cannot be opened (permissions?): {shown}. Their cache '
              f'records, if any, were left exactly as they were.')
    if counts['newer']:
        print(f'note: {counts["newer"]} cached record(s) were written by a newer extractor and were left alone.')
    if counts['kept']:
        shown = ', '.join(names['kept'][:5]) + (' …' if len(names['kept']) > 5 else '')
        print(f'note: {counts["kept"]} record(s) kept: Spotlight could not run here, and the plain reader read '
              f'something different from what is cached, so the cached text stays: {shown}.')
    if counts['legacy']:
        print(f'note: {counts["legacy"]} cached record(s) are legacy (written before extraction version '
              f'{EXTRACTION_VERSION}): read as they are and never rewritten by sync. `sync --force --dry-run` shows '
              f'what a refresh would do to each; `--force --replace` keeps the old text under `legacy` and uses '
              f'the new (`--force` alone re-reads every record and refuses any current one whose text would change).')
    if counts['refused']:
        shown = ', '.join(names['refused'][:5]) + (' …' if len(names['refused']) > 5 else '')
        print(f'note: {counts["refused"]} record(s) NOT replaced because a line cited against the old text could '
              f'point somewhere else: {shown}. Re-run with --force --replace to replace them and keep the exact old '
              f'text and digest (under `legacy` or `prior`).')
    if incomplete_names:
        shown = ', '.join(incomplete_names[:5]) + (' …' if len(incomplete_names) > 5 else '')
        print(f'note: {len(incomplete_names)} file(s) read only in part (a workbook\'s cell values, or a text cut at '
              f'{MAX_CHARS // (1024 * 1024)} MiB), cached as `{INCOMPLETE}` and not ready to check: {shown}.')
    return 0


def cmd_file(args, root: Path) -> int:
    path = Path(args.path).expanduser()
    status, text = extract(path)
    if status == UNREAD:
        print(f'{status}  not read: {unread_why()}')
        return 1
    print(f'{status}  {len(text):,} chars')
    if text and args.show:
        print('---')
        print(text[:args.show])
    return 0 if status == 'ok' else 1


def cmd_get(args, root: Path) -> int:
    rec = cache_read(root, args.uid)
    if not rec:
        print(f'no cached extraction for {args.uid}', file=sys.stderr)
        return 1
    if is_legacy(rec):
        print(f'(legacy record: written before extraction version {EXTRACTION_VERSION}; read as it is)',
              file=sys.stderr)
    if args.json:
        print(json.dumps(rec, indent=1))
    else:
        print(rec.get('text', ''))
    return 0


def cmd_grep(args, root: Path) -> int:
    """DIAGNOSTIC ONLY — a substring probe over the cache. NOT a search surface.

    Deliberately named `grep`, not `search`, and deliberately dumb: no ranking,
    no stemming, no query syntax. THE STUDIO HAS ONE SEARCH SURFACE AND IT IS
    THE INDEX. This exists to answer "did extraction actually capture anything
    useful" before the indexer is touched, and to debug a specific document.

    Note 4af60d6e (metis-g99, 2026-08-02) filed two search engines over one
    corpus as a defect -- they disagree about what the body is, rank
    differently, and a fix to one silently leaves the other broken. Adding a
    third would be repeating a defect we have already written down. If you find
    yourself adding ranking or filters here, stop: the work belongs in the FTS
    index, which is what this cache exists to feed.
    """
    d = root / CACHE_DIRNAME
    if not d.exists():
        print('cache empty — run `sync` first', file=sys.stderr)
        return 1
    needle = args.query.lower()
    hits = []
    for p in sorted(d.glob('*.json')):
        try:
            rec = json.loads(p.read_text())
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        text = rec.get('text') or ''
        low = text.lower()
        n = low.count(needle)
        if n:
            i = low.find(needle)
            start, end = max(0, i - 90), min(len(text), i + len(needle) + 90)
            snippet = ' '.join(text[start:end].split())
            hits.append((n, rec.get('uid'), rec.get('source_filename'), snippet))
    hits.sort(reverse=True)
    print(f'\n{len(hits)} document(s) contain "{args.query}"\n')
    for n, uid, name, snippet in hits[:args.limit]:
        print(f'  [{n}x] {name}')
        print(f'        uid {uid}')
        print(f'        …{snippet}…\n')
    return 0 if hits else 1


def cmd_stats(args, root: Path) -> int:
    d = root / CACHE_DIRNAME
    if not d.exists():
        print('cache empty')
        return 0
    n = chars = legacy = 0
    by_status: dict[str, int] = {}
    for p in d.glob('*.json'):
        try:
            rec = json.loads(p.read_text())
        except Exception:
            continue
        if not isinstance(rec, dict):
            continue
        n += 1
        legacy += 1 if is_legacy(rec) else 0
        chars += int(rec.get('chars') or 0)
        s = str(rec.get('status'))
        by_status[s] = by_status.get(s, 0) + 1
    print(f'cached documents : {n}')
    print(f'total characters : {chars:,}  (~{chars//5:,} words)')
    print(f'by status        : {by_status}')
    print(f'legacy records   : {legacy}  (written before extraction version {EXTRACTION_VERSION}; read as they are)')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description='Extract searchable text from mounted binary documents.')
    ap.add_argument('--root', default=None, help='studio root')
    sub = ap.add_subparsers(dest='cmd', required=True)

    s = sub.add_parser('sync', help='fill the cache for mounted documents')
    s.add_argument('--mount', help='limit to one mount uid')
    s.add_argument('--force', action='store_true', help='re-extract even if current')
    s.add_argument('--replace', '--replace-legacy', dest='replace_legacy', action='store_true',
                   help='with --force: replace a record whose text would change, keeping its exact old text and '
                        'digest (under `legacy` for an old record, `prior` for a current one)')
    s.add_argument('--dry-run', action='store_true')
    s.add_argument('--verbose', action='store_true')
    s.add_argument('--executive', default='unknown')
    s.set_defaults(fn=cmd_sync)

    f = sub.add_parser('file', help='extract one file, print nothing to cache')
    f.add_argument('path')
    f.add_argument('--show', type=int, default=0, help='print N chars of text')
    f.set_defaults(fn=cmd_file)

    g = sub.add_parser('get', help='read cached text for a uid')
    g.add_argument('uid')
    g.add_argument('--json', action='store_true')
    g.set_defaults(fn=cmd_get)

    q = sub.add_parser('grep', help='DIAGNOSTIC substring probe over the cache; NOT a search surface')
    q.add_argument('query')
    q.add_argument('--limit', type=int, default=8)
    q.set_defaults(fn=cmd_grep)

    t = sub.add_parser('stats', help='what is in the cache')
    t.set_defaults(fn=cmd_stats)

    args = ap.parse_args()
    if getattr(args, 'replace_legacy', False) and not args.force:
        ap.error('--replace only applies together with --force')
    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parents[2]
    return args.fn(args, root)


if __name__ == '__main__':
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
