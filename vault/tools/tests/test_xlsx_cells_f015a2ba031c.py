#!/usr/bin/env python3
"""v1.107 slice 3 (task f015a2ba031c): a workbook's cell values are read, so a workbook can be complete, ready and cited
by sheet, row and cell.

Before: a workbook was read by Spotlight (labels and sheet names, never a cell value) or by the plain reader (the
shared strings only), and slice 2 marked every workbook holding a value `incomplete`. Now the extractor's cell reader
(`read_cells`, stamp `reader: "xlsx-cells-1"`) goes first for `.xlsx`; its text is one line per non-empty row, every
line carrying its sheet, its row, its cells' addresses and its sheet's hidden state; and the check reader accepts a
record it wrote only when reading the same bytes again gives a complete reading of that very text.

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_xlsx_cells_f015a2ba031c.py

Workbooks are written by hand with the standard library (`book` below). The route tests use the slice 2 fixture (the
filing routes as real commands) and the decision-list fixture (a scratch Studio with this tree's tools, the real
`tropo-evidence.py` and the real proposal path).
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tracemalloc
import unittest
from types import SimpleNamespace
from unittest import mock
import zipfile

TOOLS = Path(__file__).resolve().parents[1]
for _path in (str(TOOLS), str(TOOLS / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

#: `make_inputs.py`'s workbook writer (agents/talos/.tropo-capsule/workspace/t137/v1107-prep, the v1.106 walk), copied
#: verbatim so this suite needs nothing outside the tree it tests.
MAKE_INPUTS_XLSX = r'''
CT = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def xlsx(path: Path) -> None:
    strings = ["Revenue", "Cost", "Plan revenue", "Margin"]
    sheet1 = (CT + f'<worksheet xmlns="{NS_MAIN}"><sheetData>'
              '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><v>8100000</v></c></row>'
              '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>6300000</v></c></row>'
              '<row r="3"><c r="A3" t="s"><v>3</v></c><c r="B3"><f>B1-B2</f><v>1800000</v></c></row>'
              '</sheetData></worksheet>')
    sheet2 = (CT + f'<worksheet xmlns="{NS_MAIN}"><sheetData>'
              '<row r="1"><c r="A1" t="s"><v>2</v></c><c r="B1"><v>9400000</v></c></row>'
              '</sheetData></worksheet>')
    shared = (CT + f'<sst xmlns="{NS_MAIN}" count="4" uniqueCount="4">'
              + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
    workbook = (CT + f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_REL}"><sheets>'
                '<sheet name="Actuals" sheetId="1" r:id="rId1"/><sheet name="Plan" sheetId="2" r:id="rId2"/>'
                '</sheets></workbook>')
    wb_rels = (CT + f'<Relationships xmlns="{NS_PKG}">'
               f'<Relationship Id="rId1" Type="{NS_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
               f'<Relationship Id="rId2" Type="{NS_REL}/worksheet" Target="worksheets/sheet2.xml"/>'
               f'<Relationship Id="rId3" Type="{NS_REL}/sharedStrings" Target="sharedStrings.xml"/></Relationships>')
    root_rels = (CT + f'<Relationships xmlns="{NS_PKG}">'
                 f'<Relationship Id="rId1" Type="{NS_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    types = (CT + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
             '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
             '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
             '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
             '</Types>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet1)
        z.writestr("xl/worksheets/sheet2.xml", sheet2)
        z.writestr("xl/sharedStrings.xml", shared)
'''


def xt():
    """The extractor, as the check reader loads it (one module: a patch here is seen by the reader too)."""
    from lib import orient_stage_c
    return orient_stage_c._extractor_module()


# ==================================================================================================================== #
# Workbooks, by hand                                                                                                   #
# ==================================================================================================================== #

CT = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def x(text):
    """XML text or attribute, with a carriage return, a newline and a tab kept as themselves (a parser turns a literal
    carriage return into a newline, and in an attribute any of them into a space)."""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
            .replace("\r", "&#13;").replace("\n", "&#10;").replace("\t", "&#9;"))


def c(ref, value=None, *, t=None, s=None, f=None, fattrs=""):
    """One cell. `t="inlineStr"` writes `value` as an inline string; `f` a formula (`""` an empty one)."""
    attrs = (f' r="{ref}"' if ref else "") + (f' t="{t}"' if t else "") + (f' s="{s}"' if s is not None else "")
    inner = ""
    if f is not None:
        inner += f"<f{fattrs}>{x(f)}</f>" if f else f"<f{fattrs}/>"
    if t == "inlineStr":
        inner += f'<is><t xml:space="preserve">{x(value)}</t></is>'
    elif value is not None:
        inner += f"<v>{x(value)}</v>"
    return f"<c{attrs}>{inner}</c>"


def row(r, *cells):
    return f'<row r="{r}">' + "".join(cells) + "</row>"


def sheet(*rows, head="", tail=""):
    return CT + f'<worksheet xmlns="{NS}">{head}<sheetData>{"".join(rows)}</sheetData>{tail}</worksheet>'


def book(sheets, *, strings=None, raw_strings=None, styles=None, date1904=False, recalc=False, extra=None,
         drop=()):
    """A workbook: `sheets` is [(name, sheet xml)] or [(name, sheet xml, state)]; `strings` the shared strings;
    `styles` ([numFmtId of each cell format], {custom id: code}); `extra` {part name: str or bytes}; `drop` part names
    to leave out."""
    parts = {}
    entries = "".join(
        f'<sheet name="{x(one[0])}" sheetId="{i}" r:id="rId{i}"' + (f' state="{one[2]}"' if len(one) > 2 else "")
        + "/>" for i, one in enumerate(sheets, 1))
    pr = '<workbookPr date1904="1"/>' if date1904 else ""
    calc = '<calcPr fullCalcOnLoad="1"/>' if recalc else ""
    parts["xl/workbook.xml"] = CT + f'<workbook xmlns="{NS}" xmlns:r="{NS_R}">{pr}<sheets>{entries}</sheets>{calc}</workbook>'
    rels = [f'<Relationship Id="rId{i}" Type="{NS_R}/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheets) + 1)]
    for i, one in enumerate(sheets, 1):
        parts[f"xl/worksheets/sheet{i}.xml"] = one[1]
    if strings is not None or raw_strings is not None:
        parts["xl/sharedStrings.xml"] = raw_strings if raw_strings is not None else (
            CT + f'<sst xmlns="{NS}">' + "".join(f'<si><t xml:space="preserve">{x(s)}</t></si>' for s in strings)
            + "</sst>")
        rels.append(f'<Relationship Id="rId900" Type="{NS_R}/sharedStrings" Target="sharedStrings.xml"/>')
    if styles is not None:
        formats, codes = styles
        numfmts = "".join(f'<numFmt numFmtId="{k}" formatCode="{x(v)}"/>' for k, v in codes.items())
        xfs = "".join(f'<xf numFmtId="{n}" fontId="0" fillId="0" borderId="0" xfId="0"/>' for n in formats)
        parts["xl/styles.xml"] = (CT + f'<styleSheet xmlns="{NS}"><numFmts>{numfmts}</numFmts>'
                                  '<cellStyleXfs><xf numFmtId="14"/></cellStyleXfs>'  # not a cell format: ignored
                                  f'<cellXfs>{xfs}</cellXfs><dxfs><dxf><numFmt numFmtId="0" formatCode="yyyy"/></dxf>'
                                  '</dxfs></styleSheet>')
        rels.append(f'<Relationship Id="rId901" Type="{NS_R}/styles" Target="styles.xml"/>')
    parts["xl/_rels/workbook.xml.rels"] = CT + f'<Relationships xmlns="{NS_PKG}">' + "".join(rels) + "</Relationships>"
    parts["_rels/.rels"] = (CT + f'<Relationships xmlns="{NS_PKG}"><Relationship Id="rId1" '
                                 f'Type="{NS_R}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    parts["[Content_Types].xml"] = CT + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
    parts["docProps/app.xml"] = CT + "<Properties/>"
    parts["xl/theme/theme1.xml"] = CT + "<a:theme xmlns:a='a'/>"
    parts.update(extra or {})
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            if name not in drop:
                z.writestr(name, data)
    return buffer.getvalue()


def figures_book():
    """The workbook `make_inputs.py` builds (v1.106 walk): figures 8100000, 6300000, 1800000, 9400000 only in cells."""
    return book([("Actuals", sheet(row(1, c("A1", 0, t="s"), c("B1", 8100000)),
                                   row(2, c("A2", 1, t="s"), c("B2", 6300000)),
                                   row(3, c("A3", 3, t="s"), c("B3", 1800000, f="B1-B2")))),
                 ("Plan", sheet(row(1, c("A1", 2, t="s"), c("B1", 9400000))))],
                strings=["Revenue", "Cost", "Plan revenue", "Margin"])


FIGURES_TEXT = ("## Sheet 1: Actuals\n"
                "Actuals!1: A1=Revenue | B1=8100000\n"
                "Actuals!2: A2=Cost | B2=6300000\n"
                "Actuals!3: A3=Margin | B3=1800000 [=B1-B2] [cached]\n"
                "## Sheet 2: Plan\n"
                "Plan!1: A1=Plan revenue | B1=9400000")
ACTUALS_3 = "Actuals!3: A3=Margin | B3=1800000 [=B1-B2] [cached]"


def labels_book():
    return book([("Actuals", sheet(row(1, c("A1", 0, t="s")), row(2, c("A2", 1, t="s"))))],
                strings=["Revenue", "Cost"])


def one_sheet(*rows, **options):
    head, tail = options.pop("head", ""), options.pop("tail", "")
    return book([("S", sheet(*rows, head=head, tail=tail))], **options)


def read(data):
    return xt().read_cells(data)


# -- reading a line back ----------------------------------------------------------------------------------------- #

_UNESCAPE = {"\\": "\\", "|": "|", "[": "[", "=": "=", "!": "!", "]": "]", "n": "\n", "r": "\r", "t": "\t",
             "u": None}  # `\uXXXX`: U+2028, U+2029, U+0085 (independent read 1, D5)
_PREFIX = re.compile(r"(\d+)( \(cont\.\))?(?: \((hidden|very hidden|not in the workbook list)\))?: ")
_CELL = re.compile(r"([A-Z]{1,3}[0-9]+)=")


def _unescape_at(line, i):
    """(the character an escape at `i` stands for, the index after it)."""
    if line[i + 1] == "u":
        return chr(int(line[i + 2:i + 6], 16)), i + 6
    return _UNESCAPE[line[i + 1]], i + 2


def decode(line):
    """(sheet, row, continued, state, [(address, value, notes)]) from one line, by the escapes the reader writes."""
    i, name = 0, []
    while line[i] != "!":
        if line[i] == "\\":
            ch, i = _unescape_at(line, i)
            name.append(ch)
        else:
            name.append(line[i])
            i += 1
    m = _PREFIX.match(line, i + 1)
    assert m, line
    i, cells = m.end(), []
    while True:
        a = _CELL.match(line, i)
        assert a, (line, i)
        i, value = a.end(), []
        while i < len(line) and not line.startswith((" | ", " ["), i):
            if line[i] == "\\":
                ch, i = _unescape_at(line, i)
                value.append(ch)
            else:
                value.append(line[i])
                i += 1
        start = i
        while i < len(line) and not line.startswith(" | ", i):
            i = _unescape_at(line, i)[1] if line[i] == "\\" else i + 1
        cells.append((a.group(1), "".join(value), line[start:i]))
        if i >= len(line):
            break
        i += 3
    return "".join(name), int(m.group(1)), bool(m.group(2)), m.group(3), cells


def values(text):
    """{address: value} of every cell in a text (the first sheet's addresses, continuation lines merged)."""
    out = {}
    for line in text.split("\n"):
        if line and not line.startswith("## "):
            for address, value, _notes in decode(line)[4]:
                out[address] = value
    return out


def cells_of(line):
    return {address: (value, notes) for address, value, notes in decode(line)[4]}


# ==================================================================================================================== #
# Values                                                                                                               #
# ==================================================================================================================== #

class TheFiguresAreRead(unittest.TestCase):
    def test_the_v1106_walk_workbook_reads_whole_with_every_figure_and_its_address(self):
        got = read(figures_book())
        self.assertIsNone(got.reason)
        self.assertEqual(str(got), FIGURES_TEXT)
        self.assertEqual(str(got).split("\n")[3], ACTUALS_3, "B3 of Actuals is on physical line 4 (Argus 4293)")

    def test_the_inputs_workbook_from_make_inputs_reads_the_same(self):
        space = {"zipfile": zipfile, "Path": Path}
        exec(MAKE_INPUTS_XLSX, space)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sheet.xlsx"
            space["xlsx"](path)
            got = read(path.read_bytes())
        self.assertIsNone(got.reason)
        self.assertEqual(str(got), FIGURES_TEXT)

    def test_shared_inline_and_rich_strings(self):
        rich = (CT + f'<sst xmlns="{NS}"><si><t>Plain</t></si>'
                "<si><r><rPr><b/></rPr><t>Rev</t></r><r><t xml:space=\"preserve\">enue </t></r>"
                "<rPh sb=\"0\" eb=\"1\"><t>PHONETIC</t></rPh></si></sst>")
        got = read(one_sheet(row(1, c("A1", 0, t="s"), c("B1", 1, t="s"), c("C1", "In line", t="inlineStr")),
                             raw_strings=rich))
        self.assertIsNone(got.reason)
        self.assertEqual(values(str(got)), {"A1": "Plain", "B1": "Revenue ", "C1": "In line"})
        self.assertNotIn("PHONETIC", str(got), "a phonetic run is not part of the string")

    def test_numbers_are_kept_exactly_as_stored(self):
        stored = ["0.1", "1E-05", "123456789012345678", "-0", "3.0000000000000004", "1e+300"]
        got = read(one_sheet(row(1, *(c(f"{chr(65 + i)}1", v) for i, v in enumerate(stored)))))
        self.assertIsNone(got.reason)
        self.assertEqual(list(values(str(got)).values()), stored)

    def test_booleans_and_error_cells(self):
        got = read(one_sheet(row(1, c("A1", 1, t="b"), c("B1", 0, t="b"), c("C1", "#DIV/0!", t="e"),
                                 c("D1", "#N/A", t="e", f="NA()"))))
        self.assertIsNone(got.reason)
        line = str(got).split("\n")[1]
        self.assertEqual(line, "S!1: A1=TRUE | B1=FALSE | C1=#DIV/0! | D1=#N/A [=NA()] [cached]")

    def test_a_formula_prints_its_saved_result_its_text_and_says_cached(self):
        got = read(one_sheet(row(1, c("A1", 2), c("B1", 4, f="A1*2"), c("C1", "two", t="str", f='"two"'),
                                 c("D1", 1, t="b", f="TRUE()"))))
        self.assertIsNone(got.reason)
        self.assertEqual(cells_of(str(got).split("\n")[1]), {
            "A1": ("2", ""), "B1": ("4", " [=A1*2] [cached]"), "C1": ("two", ' [="two"] [cached]'),
            "D1": ("TRUE", " [=TRUE()] [cached]")})

    def test_a_formula_with_no_saved_result_makes_the_workbook_incomplete_and_is_named(self):
        for unsaved in (c("B1", None, f="A1*2"), '<c r="B1"><f>A1*2</f><v/></c>', c("B1", None, f="", fattrs=' t="shared" si="0"')):
            got = read(one_sheet(row(1, c("A1", 2), unsaved), row(2, c("A2", 3), c("B2", 6, f="A2*2"))))
            self.assertIsNotNone(got.reason, unsaved)
            self.assertIn("1 formula has no saved result (first: S!1 cell B1)", got.reason)
            self.assertIn("[no saved result]", str(got))
        got = read(one_sheet(row(1, c("A1", None, f="1+1"), c("B1", None, f="2+2"))))
        self.assertIn("2 formulas have no saved result", got.reason)

    def test_a_formula_whose_saved_result_is_an_empty_text_is_saved(self):
        got = read(one_sheet(row(1, '<c r="A1" t="str"><f>IF(1,"","x")</f><v></v></c>', c("B1", 5))))
        self.assertIsNone(got.reason)
        self.assertEqual(cells_of(str(got).split("\n")[1])["A1"], ("", ' [=IF(1,"","x")] [cached]'))

    def test_a_shared_formula_names_its_group(self):
        got = read(one_sheet(row(1, c("A1", 2, f="1+1", fattrs=' t="shared" ref="A1:A2" si="0"')),
                             row(2, c("A2", 2, f="", fattrs=' t="shared" si="0"'))))
        self.assertIsNone(got.reason)
        self.assertEqual(str(got).split("\n")[2], "S!2: A2=2 [shared formula 0] [cached]")

    def test_a_workbook_that_asks_to_be_recalculated_does_not_call_its_saved_results_current(self):
        got = read(one_sheet(row(1, c("A1", 4, f="2*2")), recalc=True))
        self.assertIn("asks to be recalculated", got.reason or "")
        self.assertIsNone(read(one_sheet(row(1, c("A1", 4)), recalc=True)).reason, "no formula: nothing to doubt")

    def test_merged_cells_print_the_value_where_it_is_stored(self):
        got = read(one_sheet(row(1, c("A1", "Quarter", t="inlineStr"), c("B1"), c("C1")), row(2, c("A2", 7)),
                             tail='<mergeCells count="1"><mergeCell ref="A1:C1"/></mergeCells>'))
        self.assertIsNone(got.reason)
        self.assertEqual(str(got), "## Sheet 1: S\nS!1: A1=Quarter\nS!2: A2=7")

    def test_a_sheet_of_labels_alone_is_complete(self):
        got = read(labels_book())
        self.assertIsNone(got.reason)
        self.assertEqual(str(got), "## Sheet 1: Actuals\nActuals!1: A1=Revenue\nActuals!2: A2=Cost")

    def test_empty_rows_are_skipped_and_the_row_number_shows_the_gap(self):
        got = read(one_sheet(row(1, c("A1", 1)), row(2, c("A2")), row(9, c("C9", 3))))
        self.assertEqual(str(got), "## Sheet 1: S\nS!1: A1=1\nS!9: C9=3")

    def test_cells_and_rows_without_addresses_are_placed_in_order(self):
        got = read(one_sheet("<row>" + c(None, 1) + c(None, 2) + "</row>", "<row>" + c("C2", 3) + c(None, 4) + "</row>"))
        self.assertIsNone(got.reason)
        self.assertEqual(str(got), "## Sheet 1: S\nS!1: A1=1 | B1=2\nS!2: C2=3 | D2=4")


class DatesAndPercents(unittest.TestCase):
    """Ruling (c): the stored number exactly, with its format and the workbook's date system; an ISO date only where
    it is unambiguous."""

    def one(self, value, number_format, *, date1904=False, code=None):
        codes = {number_format: code} if code else {}  # a custom code under the id the cell's format names
        got = read(one_sheet(row(1, c("A1", value, s=1)), styles=([0, number_format], codes), date1904=date1904))
        self.assertIsNone(got.reason, got.reason)
        return cells_of(str(got).split("\n")[1])["A1"]

    def test_a_date_in_the_1900_system(self):
        self.assertEqual(self.one("46374", 164, code="yyyy-mm-dd"),
                         ("46374", " [date: yyyy-mm-dd, 1900 system] = 2026-12-18"))
        self.assertEqual(self.one("46374", 14), ("46374", " [date: mm-dd-yy, 1900 system] = 2026-12-18"))

    def test_the_same_date_in_the_1904_system_and_the_same_serial_read_in_it(self):
        self.assertEqual(self.one("44912", 14, date1904=True),
                         ("44912", " [date: mm-dd-yy, 1904 system] = 2026-12-18"))
        self.assertEqual(self.one("46374", 14, date1904=True)[1], " [date: mm-dd-yy, 1904 system] = 2030-12-19")
        self.assertEqual(self.one("1", 14, date1904=True)[1], " [date: mm-dd-yy, 1904 system] = 1904-01-02")

    def test_a_fractional_serial_is_a_time_of_day(self):
        self.assertEqual(self.one("46374.5", 22)[1], " [date: m/d/yy h:mm, 1900 system] = 2026-12-18T12:00:00")
        self.assertEqual(self.one("46374.25", 22, date1904=True)[1],
                         " [date: m/d/yy h:mm, 1904 system] = 2030-12-19T06:00:00")

    def test_serial_60_is_the_day_that_never_was_and_gets_no_iso_date_and_59_and_61_do(self):
        self.assertEqual(self.one("60", 14), ("60", " [date: mm-dd-yy, 1900 system]"))
        self.assertEqual(self.one("60.5", 14), ("60.5", " [date: mm-dd-yy, 1900 system]"))
        self.assertEqual(self.one("59", 14)[1], " [date: mm-dd-yy, 1900 system] = 1900-02-28")
        self.assertEqual(self.one("61", 14)[1], " [date: mm-dd-yy, 1900 system] = 1900-03-01")
        self.assertEqual(self.one("1", 14)[1], " [date: mm-dd-yy, 1900 system] = 1900-01-01")
        self.assertEqual(self.one("60", 14, date1904=True)[1], " [date: mm-dd-yy, 1904 system] = 1904-03-01")

    def test_a_serial_below_one_or_out_of_range_gets_no_iso_date(self):
        self.assertEqual(self.one("0.5", 14), ("0.5", " [date: mm-dd-yy, 1900 system]"))
        self.assertEqual(self.one("-3", 14), ("-3", " [date: mm-dd-yy, 1900 system]"))
        self.assertEqual(self.one("99999999", 14), ("99999999", " [date: mm-dd-yy, 1900 system]"))

    def test_times_durations_and_locale_dates(self):
        self.assertEqual(self.one("0.75", 20), ("0.75", " [time: h:mm, 1900 system]"))
        self.assertEqual(self.one("1.5", 46), ("1.5", " [duration: [h\\]:mm:ss]"))
        self.assertEqual(self.one("46374", 30), ("46374", " [date: built-in format 30, 1900 system] = 2026-12-18"))

    def test_a_custom_format_is_a_date_only_by_codes_outside_quotes_and_brackets(self):
        self.assertEqual(self.one("5", 164, code='0 "days"'), ("5", ' [format: 0 "days"]'))
        self.assertEqual(self.one("5", 164, code='[Red]0.00;\\d0'), ("5", " [format: [Red\\]0.00;\\\\d0]"))
        self.assertEqual(self.one("46374", 164, code='[$-409]d mmm yyyy'),
                         ("46374", " [date: [$-409\\]d mmm yyyy, 1900 system] = 2026-12-18"))

    def test_a_percent_prints_the_stored_number_and_its_format_never_a_percentage(self):
        self.assertEqual(self.one("0.125", 164, code="0.0%"), ("0.125", " [0.0%]"))
        self.assertEqual(self.one("0.125", 10), ("0.125", " [0.00%]"))

    def test_a_format_whose_sections_or_conditions_make_the_type_uncertain_gets_no_type_and_no_date(self):
        """Architect's review of d3c777c451: a positive 42 under `0.00;yyyy-mm-dd` is shown by the FIRST section, so
        it is no date; under `[>=100]yyyy-mm-dd;0.00` which section applies turns on the value. Neither is evaluated:
        the raw value, the format and the epoch are kept, and the type and the ISO date are left out."""
        for value in ("42", "46374"):
            self.assertEqual(self.one(value, 164, code="0.00;yyyy-mm-dd"),
                             (value, " [format: 0.00;yyyy-mm-dd, 1900 system]"))
            self.assertEqual(self.one(value, 164, code="[>=100]yyyy-mm-dd;0.00"),
                             (value, " [format: [>=100\\]yyyy-mm-dd;0.00, 1900 system]"))
            self.assertEqual(self.one(value, 164, code="[>=100]yyyy-mm-dd;0.00", date1904=True),
                             (value, " [format: [>=100\\]yyyy-mm-dd;0.00, 1904 system]"))
        self.assertEqual(self.one("0.5", 164, code="0%;0.00"), ("0.5", " [format: 0%;0.00, 1900 system]"))
        self.assertEqual(self.one("5", 164, code='[<0]"neg";0'), ("5", ' [format: [<0\\]"neg";0, 1900 system]'))

    def test_control_a_single_section_date_still_gets_its_iso_date_in_both_epochs(self):
        self.assertEqual(self.one("46374", 164, code="yyyy-mm-dd"),
                         ("46374", " [date: yyyy-mm-dd, 1900 system] = 2026-12-18"))
        self.assertEqual(self.one("44912", 164, code="yyyy-mm-dd", date1904=True),
                         ("44912", " [date: yyyy-mm-dd, 1904 system] = 2026-12-18"))

    def test_sections_that_agree_or_only_hold_text_leave_the_type_certain(self):
        self.assertEqual(self.one("46374", 164, code="m/d/yyyy;@"),
                         ("46374", " [date: m/d/yyyy;@, 1900 system] = 2026-12-18"))
        self.assertEqual(self.one("0.125", 164, code="0.0%;-0.0%"), ("0.125", " [0.0%;-0.0%]"))
        self.assertEqual(self.one("5", 164, code="0.00;-0.00;0"), ("5", " [format: 0.00;-0.00;0]"))

    def test_brackets_and_quotes_hold_no_date_codes(self):
        self.assertEqual(self.one("46374", 164, code="[Red]yyyy-mm-dd"),
                         ("46374", " [date: [Red\\]yyyy-mm-dd, 1900 system] = 2026-12-18"))
        self.assertEqual(self.one("46374", 164, code="[$-409]yyyy-mm-dd"),
                         ("46374", " [date: [$-409\\]yyyy-mm-dd, 1900 system] = 2026-12-18"))
        self.assertEqual(self.one("5", 164, code='0 "day"'), ("5", ' [format: 0 "day"]'))
        self.assertEqual(self.one("5", 164, code='"yyyy" 0.0'), ("5", ' [format: "yyyy" 0.0]'))
        self.assertEqual(self.one("5", 164, code='"yyyy-mm-dd"'), ("5", ' [format: "yyyy-mm-dd"]'),
                         "only quoted letters: no date")
        self.assertEqual(self.one("5", 164, code='[Red]0 "d;y"'), ("5", ' [format: [Red\\]0 "d;y"]'),
                         "a `;` inside quotes is no section")

    def test_a_locale_built_in_that_is_a_time_or_depends_on_the_locale_gets_no_calendar_inference(self):
        """Architect's second review (3523275cb0, and 4325): for 32, 33, 34, 35, 52, 53, 55 and 56 the raw number, the
        id and the epoch are kept, with no calendar inference and no fixed kind label: no `[date: ...]`, no `[time:
        ...]`, no ISO date. (34, 35, 55, 56 are times in the Chinese mappings and dates in the Japanese and Korean
        ones; 52, 53 a time in zh-tw and a date elsewhere; 32 and 33 are times in all four listed locales, and carry no
        label by the ruling.)"""
        for system, date1904 in (("1900", False), ("1904", True)):
            for number in (32, 33, 34, 35, 52, 53, 55, 56):
                self.assertEqual(self.one("42", number, date1904=date1904),
                                 ("42", f" [built-in format {number}, locale-dependent, {system} system]"))

    def test_control_the_plain_date_id_14_still_gets_its_iso_date_in_both_epochs(self):
        self.assertEqual(self.one("42", 14), ("42", " [date: mm-dd-yy, 1900 system] = 1900-02-11"))
        self.assertEqual(self.one("42", 14, date1904=True), ("42", " [date: mm-dd-yy, 1904 system] = 1904-02-12"))

    def test_a_custom_format_that_reuses_a_built_in_id_wins(self):
        self.assertEqual(self.one("42", 14, code="0.00"), ("42", " [format: 0.00]"))
        self.assertEqual(self.one("46374", 32, code="yyyy-mm-dd"),
                         ("46374", " [date: yyyy-mm-dd, 1900 system] = 2026-12-18"))
        self.assertEqual(self.one("42", 52, code="0%"), ("42", " [0%]"))

    #: Every built-in id from 0 to 63, as ISO/IEC 29500-1 §18.8.30 lists them (quoted in the Open XML SDK's
    #: NumberingFormat documentation, learn.microsoft.com/dotnet/api/documentformat.openxml.spreadsheet.numberingformat):
    #: "All Languages" gives a code for 0-4, 9-22 and 37-49; 27-36 and 50-58 have a code per locale (zh-tw, zh-cn,
    #: ja-jp, ko-kr); 59-62 are th-th numbers; the rest (5-8, 23-26, 41-44, 63) "shall follow the number format
    #: specified by the formatCode attribute", so with none they are not defined. The value is 42 (1900-02-11).
    BUILT_IN_42 = {
        0: "",  # General: nothing beside the number
        1: " [format: 0]", 2: " [format: 0.00]", 3: " [format: #,##0]", 4: " [format: #,##0.00]",
        11: " [format: 0.00E+00]", 12: " [format: # ?/?]", 13: " [format: # ??/??]",
        37: " [format: #,##0 ;(#,##0)]", 38: " [format: #,##0 ;[Red\\](#,##0)]",
        39: " [format: #,##0.00;(#,##0.00)]", 40: " [format: #,##0.00;[Red\\](#,##0.00)]",
        48: " [format: ##0.0E+0]", 49: " [format: @]",
        9: " [0%]", 10: " [0.00%]",
        14: " [date: mm-dd-yy, 1900 system] = 1900-02-11", 15: " [date: d-mmm-yy, 1900 system] = 1900-02-11",
        16: " [date: d-mmm, 1900 system] = 1900-02-11", 17: " [date: mmm-yy, 1900 system] = 1900-02-11",
        18: " [time: h:mm AM/PM, 1900 system]", 19: " [time: h:mm:ss AM/PM, 1900 system]",
        20: " [time: h:mm, 1900 system]", 21: " [time: h:mm:ss, 1900 system]",
        22: " [date: m/d/yy h:mm, 1900 system] = 1900-02-11",
        **{n: f" [date: built-in format {n}, 1900 system] = 1900-02-11"
           for n in (27, 28, 29, 30, 31, 36, 50, 51, 54, 57, 58)},
        **{n: f" [built-in format {n}, locale-dependent, 1900 system]" for n in (32, 33, 34, 35, 52, 53, 55, 56)},
        45: " [time: mm:ss, 1900 system]", 46: " [duration: [h\\]:mm:ss]", 47: " [time: mmss.0, 1900 system]",
        **{n: f" [format {n} not defined]" for n in (5, 6, 7, 8, 23, 24, 25, 26, 41, 42, 43, 44, 63)},
        **{n: f" [built-in format {n}, locale-dependent, 1900 system]" for n in (59, 60, 61, 62)},  # th-th
    }

    def test_every_built_in_id_from_0_to_63_is_pinned(self):
        self.assertEqual(sorted(self.BUILT_IN_42), list(range(64)), "the table must name every id")
        for number, note in self.BUILT_IN_42.items():
            self.assertEqual(self.one("42", number), ("42", note), f"built-in id {number}")

    def test_a_number_format_that_is_not_general_is_printed_unevaluated(self):
        """Metis (non-author gate, on 6e7b181b68): a currency, a unit written in the format and above all a scaling
        format were lost. Ruling (c): the number exactly, WITH its format, never evaluated."""
        self.assertEqual(self.one("1234.5", 164, code='"$"#,##0.00'), ("1234.5", ' [format: "$"#,##0.00]'))
        self.assertEqual(self.one("1234.5", 164, code='[$€-407]#,##0.00'), ("1234.5", " [format: [$€-407\\]#,##0.00]"))
        self.assertEqual(self.one("8.1", 164, code='0.0"M"'), ("8.1", ' [format: 0.0"M"]'))
        self.assertEqual(self.one("8100000", 164, code='0.0,,"M"'), ("8100000", ' [format: 0.0,,"M"]'))
        self.assertEqual(self.one("8100000", 164, code="#,##0,"), ("8100000", " [format: #,##0,]"))
        self.assertEqual(self.one("8100000", 3), ("8100000", " [format: #,##0]"), "by built-in id")
        self.assertEqual(self.one("8100000", 49), ("8100000", " [format: @]"), "the text format on a number")
        self.assertEqual(self.one("8100000", 164, code="@"), ("8100000", " [format: @]"))

    def test_control_general_prints_nothing_beside_the_number(self):
        self.assertEqual(self.one("8100000", 0), ("8100000", ""))
        self.assertEqual(self.one("8100000", 164, code="General"), ("8100000", ""))
        self.assertEqual(self.one("8100000", 164, code="general"), ("8100000", ""), "format codes ignore case")
        self.assertEqual(str(read(one_sheet(row(1, c("A1", 8100000))))), "## Sheet 1: S\nS!1: A1=8100000",
                         "no styles part at all")

    def test_a_hostile_format_code_forges_no_structure_and_is_capped(self):
        hostile = 'x] [cached] | C9=1\n=xx\\'  # no year, day or era letter outside brackets (D10a: `e`, `b`, `g`)
        got = read(one_sheet(row(1, c("A1", 5, s=1), c("B1", 6)), styles=([0, 164], {164: hostile})))
        self.assertIsNone(got.reason)
        lines = str(got).split("\n")
        self.assertEqual(len(lines), 2, "the code broke the row over two lines")
        cells = decode(lines[1])[4]
        self.assertEqual([(a, v) for a, v, _n in cells], [("A1", "5"), ("B1", "6")])
        self.assertEqual(cells[0][2], " [format: x\\] [cached\\] \\| C9=1\\n=xx\\\\]")
        long = "0" * 5000
        self.assertEqual(self.one("5", 164, code=long), ("5", f" [format: {'0' * 120} (5,000 characters)]"))
        letters = xt()._column_letters
        got = read(one_sheet(row(1, *(c(f"{letters(i)}1", i, s=1) for i in range(1, 40))), styles=([0, 164], {164: long})))
        self.assertIsNone(got.reason, "a long code made a cell too long for a citable line")
        self.assertTrue(all(len(line) <= xt().citable_line_length() for line in str(got).split("\n")))
        self.assertGreater(len(str(got).split("\n")), 3, "the notes count in the line split")

    def test_a_formulas_cached_number_gets_the_same_format_note_and_nothing_is_rendered(self):
        """Architect 4331 (1): raw numbers AND cached numbers carry the unevaluated code; no display engine."""
        got = read(one_sheet(row(1, c("A1", "1234.5", s=1, f="B1*2"), c("B1", "8100000", s=2)),
                             styles=([0, 164, 165], {164: '"$"#,##0.00', 165: '0.0,,"M"'})))
        self.assertIsNone(got.reason)
        self.assertEqual(str(got).split("\n")[1],
                         'S!1: A1=1234.5 [=B1*2] [cached] [format: "$"#,##0.00] | B1=8100000 [format: 0.0,,"M"]')
        self.assertNotIn("$1,234.50", str(got))
        self.assertNotIn("8.1M", str(got))

    def test_a_format_with_a_fake_cell_row_or_heading_forges_none(self):
        for code in ("0 | B9=666", "0] | B9=666 [cached", "0\n## Sheet 9: Forged\nS!9: A9=666", "0\\| B9=666"):
            got = read(one_sheet(row(1, c("A1", 5, s=1), c("B1", 6)), styles=([0, 164], {164: code})))
            self.assertIsNone(got.reason, code)
            lines = str(got).split("\n")
            self.assertEqual(len(lines), 2, f"{code!r} forged a line")
            self.assertEqual([(a, v) for a, v, _n in decode(lines[1])[4]], [("A1", "5"), ("B1", "6")], code)
            self.assertNotIn("B9", values(str(got)), code)

    def test_a_format_that_is_not_defined_is_said_and_no_date_is_guessed(self):
        self.assertEqual(self.one("46374", 200), ("46374", " [format 200 not defined]"))
        got = read(one_sheet(row(1, c("A1", "46374", s=9)), styles=([0], {})))
        self.assertEqual(cells_of(str(got).split("\n")[1])["A1"], ("46374", " [style 9 not found]"))

    def test_iso_date_alone(self):
        iso = xt().iso_date
        self.assertEqual(iso("46374.000001", False), "2026-12-18T00:00:00.086")
        self.assertEqual(iso("59.99999999999", False), None, "it rounds to the phantom day, which is not guessed")
        self.assertIsNone(iso("not a number", False))


# ==================================================================================================================== #
# Hidden sheets, escapes, order                                                                                        #
# ==================================================================================================================== #

class TextThatLooksLikeANumberSaysItIsText(unittest.TestCase):
    """Architect 4331 (2): a text cell holding `8100000` must never read as the number 8100000. A text value whose
    trimmed text is a number's spelling, or a boolean's or an error's (which print the same as those cells do), gets
    ` [text]` right after it; a plain label gets nothing. A cached string result of a formula (t="str") too."""

    MARKED = ["00123", "1E5", " 42 ", "1,234", "-0.5", "12%", "+7", "8100000", ".5", "1 234", "9" * 500,
              "TRUE", "false", "#N/A", "#DIV/0!"]
    PLAIN = ["Revenue", "Q1", "0x1F", "2026-12-18", "12 apples", "1.2.3", "E5", "%", "-", "Total: 42", "#hashtag"]

    def line_of(self, *cells, **options):
        got = read(one_sheet(row(1, *cells), **options))
        self.assertIsNone(got.reason)
        lines = str(got).split("\n")
        self.assertEqual(len(lines), 2)
        return lines[1]

    def test_each_edge_by_inline_and_shared_string(self):
        letters = xt()._column_letters
        for strings in (self.MARKED, self.PLAIN):
            for line in (self.line_of(*(c(f"{letters(i + 1)}1", s, t="inlineStr") for i, s in enumerate(strings))),
                         self.line_of(*(c(f"{letters(i + 1)}1", i, t="s") for i in range(len(strings))),
                                      strings=strings)):
                for (_a, value, notes), text in zip(decode(line)[4], strings):
                    self.assertEqual(value, text)
                    self.assertEqual(notes, " [text]" if strings is self.MARKED else "", repr(text[:40]))

    def test_a_number_a_boolean_and_an_error_cell_carry_no_marker(self):
        line = self.line_of(c("A1", "8100000"), c("B1", 0, t="s"), c("C1", 1, t="b"), c("D1", "#N/A", t="e"),
                            strings=["00123"])
        self.assertEqual(line, "S!1: A1=8100000 | B1=00123 [text] | C1=TRUE | D1=#N/A")

    def test_a_cached_string_result_that_looks_like_a_number_is_marked(self):
        line = self.line_of(c("A1", "8100000", t="str", f='TEXT(B1,"0")'), c("B1", "Q1", t="str", f='"Q1"'))
        self.assertEqual(line, 'S!1: A1=8100000 [text] [=TEXT(B1,"0")] [cached] | B1=Q1 [="Q1"] [cached]')

    def test_a_value_that_spells_the_marker_cannot_forge_it(self):
        line = self.line_of(c("A1", "Revenue [text]", t="inlineStr"), c("B1", "8100000 [text]", t="inlineStr"))
        self.assertEqual([(v, n) for _a, v, n in decode(line)[4]], [("Revenue [text]", ""), ("8100000 [text]", "")])

    def test_an_iso_date_cell_says_so_and_a_date_looking_text_is_a_label(self):
        line = self.line_of(c("A1", "2026-12-18", t="d"), c("B1", "2026-12-18", t="inlineStr"))
        self.assertEqual(line, "S!1: A1=2026-12-18 [date cell] | B1=2026-12-18")

    def test_a_very_long_digit_run_is_never_turned_into_a_number(self):
        digits = "7" * 1_000_000
        started = time.monotonic()
        with mock.patch("builtins.float", side_effect=AssertionError("float() asked")), \
                mock.patch("builtins.int", wraps=int) as spy:
            got = read(one_sheet(row(1, c("A1", digits, t="inlineStr"))))
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(any(len(str(call.args[0])) > 20 for call in spy.call_args_list if call.args), "int() of it")
        self.assertIn("A1=" + digits[:50], str(got))
        self.assertIn("value longer than a citable line", got.reason or "")

    def test_the_markers_count_in_the_line_split(self):
        letters = xt()._column_letters
        got = read(one_sheet(row(1, *(c(f"{letters(i)}1", "1" * 60, t="inlineStr") for i in range(1, 100)))))
        self.assertIsNone(got.reason)
        lines = str(got).split("\n")[1:]
        self.assertGreater(len(lines), 4)
        self.assertTrue(all(len(line) <= xt().citable_line_length() for line in lines))
        self.assertTrue(all(notes == " [text]" for line in lines for _a, _v, notes in decode(line)[4]))


def traced(function, *args):
    """(result, peak bytes) of one call, traced."""
    tracemalloc.start()
    try:
        result = function(*args)
        return result, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


class ARowCannotMultiplyALabel(unittest.TestCase):
    """Independent read 1, D1: a label referenced by every cell of one row was escaped and kept once per cell before the
    text limit was looked at (1,000 cells x a 100,000-character label: a 2 KiB file, 191 MiB)."""

    def shared_row(self, cells, label):
        return one_sheet(row(1, "".join('<c t="s"><v>0</v></c>' for _ in range(cells))), strings=[label])

    def test_a_shared_label_in_every_cell_stops_at_the_limit_in_bounded_memory(self):
        for cells, label in ((1000, "x" * 100_000), (4000, "x" * 100_000), (16_384, "x" * 1_000_000)):
            got, peak = traced(read, self.shared_row(cells, label))
            self.assertLess(peak, 48 << 20, f"{cells} cells x {len(label):,}: {peak >> 20} MiB")
            self.assertIn("row S!1 is larger than the text limit", got.reason or "")
            self.assertLessEqual(len(got), xt().MAX_CHARS)

    def test_inline_strings_and_a_non_latin_label_too(self):
        inline = one_sheet(row(1, "".join(c(None, "y" * 100_000, t="inlineStr") for _ in range(400))))
        got, peak = traced(read, inline)
        self.assertLess(peak, 48 << 20, f"inline: {peak >> 20} MiB")
        self.assertIn("row S!1 is larger than the text limit", got.reason or "")
        got, peak = traced(read, self.shared_row(1000, "€" * 100_000))
        self.assertLess(peak, 48 << 20, f"non-Latin: {peak >> 20} MiB")
        self.assertIn("row S!1 is larger than the text limit", got.reason or "")
        self.assertLessEqual(len(str(got).encode()), xt().MAX_BYTES)

    def test_control_a_row_that_fits_after_others_says_the_text_would_pass_the_limit(self):
        module = xt()
        with mock.patch.object(module, "MAX_CHARS", 60):
            got = read(one_sheet(row(1, c("A1", "a" * 30, t="inlineStr")), row(2, c("A2", "b" * 30, t="inlineStr"))))
        self.assertIn("the text would pass 60 characters; it stops before S!2", got.reason or "")


class ArrayAndDataTableResultsAreMarkedCached(unittest.TestCase):
    """Independent read 1, D2: only the anchor of an array, spilled or data-table formula carries `<f ... ref>`; every
    other cell of its range is a cached result too, and is marked so."""

    def lines(self, *rows):
        got = read(one_sheet(*rows))
        return got, str(got).split("\n")[1:]

    def test_an_array_formulas_range_is_marked_and_a_constant_outside_it_is_not(self):
        got, lines = self.lines(row(1, c("A1", 1, f="SEQUENCE(3)", fattrs=' t="array" ref="A1:A3"')), row(2, c("A2", 2)),
                                row(3, c("A3", 3)), row(4, c("A4", 9)))
        self.assertIsNone(got.reason)
        self.assertEqual(lines, ["S!1: A1=1 [=SEQUENCE(3)] [array A1:A3] [cached]", "S!2: A2=2 [array A1:A3] [cached]",
                                 "S!3: A3=3 [array A1:A3] [cached]", "S!4: A4=9"])

    def test_a_data_table_range_is_marked(self):
        got, lines = self.lines(row(2, c("B2", 5, f="", fattrs=' t="dataTable" ref="B2:C3" dt2D="1" r1="A1" r2="A2"'),
                                       c("C2", 6)), row(3, c("B3", 7), c("C3", "x", t="str")), row(4, c("C4", 8)))
        self.assertIsNone(got.reason)
        self.assertEqual(lines, ["S!2: B2=5 [data table B2:C3] [cached] | C2=6 [data table B2:C3] [cached]",
                                 "S!3: B3=7 [data table B2:C3] [cached] | C3=x [data table B2:C3] [cached]",
                                 "S!4: C4=8"])

    def test_a_range_that_covers_cells_after_a_gap(self):
        got, lines = self.lines(row(1, c("A1", 1, f="X()", fattrs=' t="array" ref="A1:C5"')), row(4, c("C4", 4), c("D4", 0)))
        self.assertEqual(lines[1], "S!4: C4=4 [array A1:C5] [cached] | D4=0")

    def test_an_overlapping_or_malformed_range_is_named_incomplete(self):
        got, _lines = self.lines(row(1, c("A1", 1, f="X()", fattrs=' t="array" ref="A1:B2"')),
                                 row(2, c("B2", 2, f="Y()", fattrs=' t="array" ref="B2:C3"')))
        self.assertIn("formula ranges A1:B2 and B2:C3 overlap", got.reason or "")
        for ref in ("nonsense", "A1:ZZZZ9", "B1:A1", "C5:D6"):
            got, _lines = self.lines(row(1, c("A1", 1, f="X()", fattrs=f' t="array" ref="{ref}"')))
            self.assertIn(f"formula range {ref!r} cannot be decoded", got.reason or "", ref)


class EveryLineBreakIsEscaped(unittest.TestCase):
    """Independent read 1, D5: U+2028, U+2029 and U+0085 are line breaks to some readers; written `\\u2028` etc."""

    def test_they_round_trip_in_values_and_sheet_names(self):
        tricky = ["a b", "c d", "e\u0085f"]
        got = read(book([("Q X", sheet(row(1, *(c(f"{chr(65 + i)}1", s, t="inlineStr") for i, s in enumerate(tricky)))))]))
        self.assertIsNone(got.reason)
        text = str(got)
        self.assertFalse(any(ch in text for ch in "  \u0085"), text)
        self.assertEqual(text.splitlines(), text.split("\n"), "a reader splitting on every line break sees more lines")
        decoded = decode(text.split("\n")[1])
        self.assertEqual(decoded[0], "Q X")
        self.assertEqual([v for _a, v, _n in decoded[4]], tricky)


class HandMadeShapesAreNamed(unittest.TestCase):
    """Independent read 1, D9."""

    def custom(self, workbook, rels, sheets):
        extra = {"xl/workbook.xml": CT + f'<workbook xmlns="{NS}" xmlns:r="{NS_R}"><sheets>{workbook}</sheets></workbook>',
                 "xl/_rels/workbook.xml.rels": CT + f'<Relationships xmlns="{NS_PKG}">{rels}</Relationships>', **sheets}
        return book([("S", sheet(row(1, c("A1", 1))))], strings=["label"], extra=extra)

    def test_a_cell_with_two_values_is_not_joined(self):
        got = read(one_sheet(row(1, '<c r="A1"><v>1</v><v>2</v></c>')))
        self.assertIn("a cell with two values", got.reason or "")
        self.assertNotIn("A1=12", str(got))

    def test_a_sheet_listed_twice_is_said_and_read_once(self):
        rel = f'<Relationship Id="rId1" Type="{NS_R}/worksheet" Target="worksheets/sheet1.xml"/>'
        got = read(self.custom('<sheet name="S" sheetId="1" r:id="rId1"/><sheet name="T" sheetId="2" r:id="rId1"/>',
                               rel, {}))
        self.assertIn("the workbook lists the part of sheet 'S' twice (also as 'T')", got.reason or "")
        self.assertEqual(str(got).count("A1=1"), 1)

    def test_a_listed_sheet_whose_part_is_not_a_worksheet_is_said(self):
        rels = (f'<Relationship Id="rId1" Type="{NS_R}/worksheet" Target="worksheets/sheet1.xml"/>'
                f'<Relationship Id="rId2" Type="{NS_R}/worksheet" Target="sharedStrings.xml"/>')
        got = read(self.custom('<sheet name="S" sheetId="1" r:id="rId1"/><sheet name="L" sheetId="2" r:id="rId2"/>',
                               rels, {}))
        self.assertIn("sheet 'L' is not a worksheet (its part holds sst)", got.reason or "")


class SmallerShapesFromTheFirstRead(unittest.TestCase):
    """Independent read 1, D10."""

    def one(self, value, number, code=None):
        return DatesAndPercents.one(self, value, number, code=code)

    def test_year_codes_e_b_and_g_make_a_date(self):
        for code in ("e", "bbbb", 'ggge"年"m"月"', "yyyy"):
            self.assertEqual(self.one("46374", 164, code=code)[1].split(",")[0], f" [date: {code}", code)
        self.assertEqual(self.one("5", 164, code="0.00E+00"), ("5", " [format: 0.00E+00]"))
        self.assertEqual(self.one("5", 164, code="General"), ("5", ""))

    def test_thai_ids_are_locale_dependent_and_63_to_66_are_not_defined(self):
        for number in (59, 60, 61, 62, *range(67, 82)):
            self.assertEqual(self.one("42", number), ("42", f" [built-in format {number}, locale-dependent, 1900 system]"))
        for number in (63, 64, 65, 66, 82, 163):
            self.assertEqual(self.one("42", number), ("42", f" [format {number} not defined]"))

    def test_rows_out_of_order_are_said_so_not_as_undecodable_cells(self):
        got = read(one_sheet(row(3, c("A3", 1)), row(2, c("A2", 2), c("B2", 3))))
        self.assertIn("rows out of order (first: S!2 after row 3)", got.reason or "")
        self.assertNotIn("could not be decoded", got.reason or "")
        got = read(one_sheet(row(1, c("B1", 1), c("A1", 2))))
        self.assertIn("cells out of order (first: S!1 cell A1)", got.reason or "")

    def test_a_labels_only_zip_read_without_spotlight_is_not_said_to_be_spotlights(self):
        module = xt()
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{NS}"><si><t>Only labels here</t></si></sst>')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "odd.xlsx"
            path.write_bytes(buffer.getvalue())
            with mock.patch.object(module, "_mdimport", lambda _p: None):
                _o, status, _t = module.extract_and_cache(Path(folder), "aaaa0000cafe", path, "talos")
            reason = module.cache_read(Path(folder), "aaaa0000cafe")["incomplete_reason"]
            with mock.patch.object(module, "_mdimport", lambda _p: "Only labels here, as Spotlight read them at length"):
                module.extract_and_cache(Path(folder), "aaaa0000beef", path, "talos")
            spotlight = module.cache_read(Path(folder), "aaaa0000beef")["incomplete_reason"]
        self.assertEqual(status, "incomplete")
        self.assertIn("read by the plain reader", reason)
        self.assertNotIn("Spotlight", reason)
        self.assertIn("read by Spotlight", spotlight)


class NoCacheRecordAskTheCellReader(unittest.TestCase):
    """Independent read 1, D7: with no cache record (a fresh clone), a workbook is judged by the cell reader's verdict
    on its bytes, not by slice 2's "any value cell" rule."""

    def partial(self, data):
        from lib import project_check
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "book.xlsx"
            path.write_bytes(data)
            return project_check.partial_reason(folder, "aaaa0000cafe", {"source_path": str(path)})

    def test_figures_labels_and_a_chart(self):
        self.assertIsNone(self.partial(figures_book()), "a workbook the cell reader reads whole is not partial")
        self.assertIsNone(self.partial(labels_book()))
        chart = book([("Actuals", sheet(row(1, c("A1", 0, t="s"))))], strings=["Revenue"],
                     extra={"xl/charts/chart1.xml": "<c/>"})
        self.assertEqual(self.partial(chart), "not read: 1 chart")
        self.assertIn("no saved result", self.partial(one_sheet(row(1, c("A1", None, f="1+1")))) or "")


HIDDEN = book([("Shown", sheet(row(1, c("A1", 0, t="s")))), ("Scratch", sheet(row(1, c("A1", 1, t="s"))), "hidden")],
              strings=["Revenue", "Cost"])
COMMENTED = book([("S", sheet(row(1, c("A1", 0, t="s"))))], strings=["Revenue"], extra={"xl/comments1.xml": "<comments/>"})
CHARTED = book([("S", sheet(row(1, c("A1", 0, t="s"))))], strings=["Revenue"], extra={"xl/charts/chart1.xml": "<c/>"})


class AnUnstampedWorkbookRecordIsNeverWhole(unittest.TestCase):
    """The architect's ruling on D8 (4333): the cell reader's stamp, with a complete and matching re-read, is what
    makes ANY workbook whole. An unstamped record (a v1.106 Spotlight record, a slice 2 `ok` labels record) is
    incomplete for readiness, whatever the workbook holds, with a reason that says so, carries its digest and names the
    command that gives a stamped reading. It stays readable as historical evidence: the evidence tool reads it as
    before (`historical=True`)."""

    UID = "aaaa0000cafe"

    def body(self, data, record, *, historical=False, mount=None):
        from lib.orient_stage_c import BodySourceError, StudioBodyReader
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "m" / "book.xlsx"
            path.parent.mkdir()
            path.write_bytes(data)
            xt().cache_write(root, self.UID, dict(record, content_sha256=hashlib.sha256(data).hexdigest()))
            row_ = {"type": "external-artifact", "source_path": str(path), **({"mount_uid": mount} if mount else {})}
            try:
                got = StudioBodyReader(root, root / "vault/files", {self.UID: row_},
                                       historical=bool(historical)).source(self.UID)
            except BodySourceError as error:
                return error.code, error.message
            return got.source_kind, got.body.decode()

    def records(self, text):
        digest = hashlib.sha256(text.encode()).hexdigest()
        legacy = {"uid": self.UID, "source_filename": "book.xlsx", "status": "ok", "chars": len(text),
                  "extracted_by": "metis", "text": text}
        return digest, {"v1.106 Spotlight record": legacy,
                        "slice 2 ok labels record": dict(legacy, extraction_version=2, text_sha256=digest)}

    def test_omitted_content_and_clean_workbooks_alike_are_incomplete_with_the_digest_and_the_command(self):
        for name, data in (("hidden sheet", HIDDEN), ("comment", COMMENTED), ("chart", CHARTED),
                           ("clean labels", labels_book())):
            digest, records = self.records("Revenue Cost")
            for kind, record in records.items():
                code, said = self.body(data, record)
                self.assertEqual(code, "EXTRACT_CACHE_INCOMPLETE", f"{name}, {kind}")
                # The three facts (architect 4337): it predates the cell reader and cannot show coverage; the old
                # text is kept and readable; the command may re-read any supported file of its scope (architect 4340:
                # it takes indexed files of an extractable type, and skips unavailable ones), needing consent for all.
                self.assertIn("predates the cell reader", said)
                self.assertIn("cannot show the whole workbook was read (hidden sheets, comments, charts)", said)
                self.assertIn("the old text is kept and stays readable", said)
                self.assertIn(digest, said, "the old reading's digest is named")
                self.assertIn("python3 vault/tools/tropo-extract-text.py sync --force --replace", said)
                self.assertIn("may re-read any supported file", said)
                for overstated in ("every document", "every file", "every workbook"):
                    self.assertNotIn(overstated, said)
                self.assertIn("not only this workbook", said)
                self.assertIn("needs the owner's consent for all of them", said)
                for offer in ("just this", "this file only", "only this file", "single file", "per-file", "--uid",
                              "refresh this"):
                    self.assertNotIn(offer, said, "a single-file refresh is offered, and none exists")
        _digest, records = self.records("Revenue Cost")
        code, said = self.body(labels_book(), records["v1.106 Spotlight record"], mount="f00dfeedcafe")
        self.assertIn("sync --force --replace --mount f00dfeedcafe", said, "scoped to the source's mount")
        self.assertIn("may re-read any supported file of mount f00dfeedcafe, not only this workbook", said)
        for overstated in ("every document", "every file", "every workbook"):
            self.assertNotIn(overstated, said)

    def test_control_the_cell_readers_own_record_is_whole(self):
        module = xt()
        text = str(read(labels_book()))
        stamped = module.cache_record(self.UID, None, Path("book.xlsx"), "ok", text, "talos", None, module.CELL_READER)
        self.assertEqual(self.body(labels_book(), stamped), ("extracted-cache", text))

    def test_the_old_reading_is_still_historical_evidence(self):
        _digest, records = self.records("Revenue Cost")
        for record in records.values():
            self.assertEqual(self.body(labels_book(), record, historical=True), ("extracted-cache", "Revenue Cost"))
        # Historical evidence is read as slice 2 read it: a workbook whose figures the old reading never took is refused.
        _digest, records = self.records("Revenue Cost Plan revenue Margin")
        self.assertEqual(self.body(figures_book(), records["v1.106 Spotlight record"], historical=True)[0],
                         "EXTRACT_CACHE_INCOMPLETE")

    def test_only_readiness_asks_for_the_stamp_every_other_reader_reads_the_old_reading_as_before(self):
        """Found by `test_orient_cockpit_route` (red at 894fa617d8): the stamp rule was off by default for the evidence
        tool alone, so orient, extract-parties and the rest refused every v1.106 workbook record. The default is the
        historical reading; the two `project_check` readiness calls ask for the strict rule; the evidence tool is main's
        text again (no flag)."""
        import inspect
        from lib import orient_stage_c, project_check
        self.assertIs(inspect.signature(orient_stage_c.StudioBodyReader.__init__).parameters["historical"].default, True)
        _digest, records = self.records("Revenue Cost")
        for kind, record in records.items():
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                path = root / "m" / "book.xlsx"
                path.parent.mkdir()
                path.write_bytes(labels_book())
                xt().cache_write(root, self.UID, dict(record, content_sha256=hashlib.sha256(labels_book()).hexdigest()))
                row_ = {"type": "external-artifact", "source_path": str(path)}
                # orient's own factory, with no flag: reads the older reading (what the cockpit route does)
                got = orient_stage_c.studio_body_reader(root, root / "vault/files", {self.UID: row_}).source(self.UID)
                self.assertEqual(got.body.decode(), "Revenue Cost", kind)
                # the readiness lane, through the real module, refuses it
                self.assertIsNone(project_check.readable_text(root, self.UID, row_), kind)
                self.assertIn("predates the cell reader", project_check.incomplete_reason(root, self.UID, row_) or "", kind)
        evidence = (Path(orient_stage_c.__file__).resolve().parents[1] / "tropo-evidence.py").read_text()
        self.assertNotIn("historical", evidence, "the evidence tool takes the default: its text is main's")


OLDER = ("its reading predates the cell reader, so it cannot show the whole workbook was read (hidden sheets, comments, "
         "charts); ...")


class TheOlderReadingsAreCountedAndOfferedOnce(unittest.TestCase):
    """The architect 4338 and the release owner 3157/3158: where a surface already lists workbook sources as incomplete
    because their reading is an older, unstamped one, it says so once, with a count and a plain question that is true
    about the command (it re-reads every file of a mount, not only these). Nothing new is read to say it."""

    def offer(self, *entries):
        from lib import project_check
        return project_check.older_readings_offer(entries)

    def rec(self, uid, mount=None, folder=None, name=None):
        return {"uid": uid, **({"mount_uid": mount} if mount else {}), **({"mount_path": folder} if folder else {}),
                **({"source_path": f"somewhere/{name}"} if name else {})}

    def assert_true_to_the_command(self, said):
        self.assertNotRegex(said, r"(?<!not )only (these|this)", "it implies the re-read is limited")
        # "every file it can" says what the command does (it skips what it cannot read); a bare "every file" overstates
        plain = said.replace("every file it can", "")
        for offer in ("just this", "this file only", "only this file", "single file", "per-file", "--uid",
                      "tropo-extract-text", "sync --force", "every file", "every workbook", "every document"):
            self.assertNotIn(offer, plain, "a command, a single-file refresh or an overstated scope is offered")
        self.assertTrue(said.endswith("Yes or no?"), said)
        self.assertIn("Your files are not changed; only Tropo's saved copy of their text is updated", said)
        self.assertIn("For files that have not changed, Tropo keeps the earlier reading too.", said)
        self.assertNotIn("every earlier copy", said, "a file changed since it was read does not keep its old reading")
        self.assertIn("Anything that quotes text that changes will need checking again.", said)

    HEAD = "was read before Tropo could read spreadsheet numbers, so its figures cannot be checked yet."
    KEPT = ("Your files are not changed; only Tropo's saved copy of their text is updated. For files that have not "
            "changed, Tropo keeps the earlier reading too. Anything that quotes text that changes will need checking "
            "again.")
    WHOLE = ("reading {them} again means reading every file it can across the whole Studio, in other projects too. "
             + KEPT + " May I read the whole Studio again? Yes or no?")

    def test_one_file_in_a_named_folder_asks_about_that_folder_only(self):
        """Tiphys's wording (her 16): the file and the folder named, no mount code where there is a folder name."""
        said = self.offer((self.rec("aaaa00000001", "f00dfeedcafe", "Finance/2026", "Budget.xlsx"), OLDER))
        self.assertEqual(said, "Budget.xlsx " + self.HEAD + " May I read the Finance/2026 folder again? "
                         "Your files are not changed; only Tropo's saved copy of their text is updated. Any other file "
                         "there whose text comes out different is updated too. For files that have not changed, Tropo "
                         "keeps the earlier reading too. Anything that quotes text that changes will need checking "
                         "again. Yes or no?")
        self.assert_true_to_the_command(said)
        self.assertNotIn("f00dfeedcafe", said, "a mount code is shown only where there is no folder name")

    def test_a_folder_with_no_name_is_shown_by_its_code_and_a_path_by_its_last_two_parts(self):
        code = self.offer((self.rec("aaaa00000001", "f00dfeedcafe", None, "Budget.xlsx"), OLDER))
        self.assertIn("May I read mount f00dfeedcafe again?", code)
        folder = Path(tempfile.gettempdir()).resolve() / "adas-private-folder" / "Finance" / "2026"   # absolute; never made
        path = self.offer((self.rec("aaaa00000001", "f00dfeedcafe", str(folder), "Budget.xlsx"), OLDER))
        self.assertIn("May I read the Finance/2026 folder again?", path)
        self.assertNotIn("adas-private-folder", path)

    def test_several_files_are_listed_with_their_folders_and_the_question_says_those_folders(self):
        said = self.offer((self.rec("aaaa00000001", "f00dfeedcafe", "Finance/2026", "Budget.xlsx"), OLDER),
                          (self.rec("aaaa00000002", "beadbeadbead", "Sales", "Plan.xlsx"), OLDER))
        self.assertTrue(said.startswith("2 spreadsheets (Budget.xlsx in Finance/2026, and Plan.xlsx in Sales) were read "
                                        "before Tropo could read spreadsheet numbers, so their figures cannot be "
                                        "checked yet. May I read those folders again? "), said)
        self.assertIn("Any other file in those folders whose text comes out different is updated too", said)
        self.assert_true_to_the_command(said)
        same = self.offer((self.rec("aaaa00000001", "f00dfeedcafe", "Finance/2026", "Budget.xlsx"), OLDER),
                          (self.rec("aaaa00000002", "f00dfeedcafe", "Finance/2026", "Plan.xlsx"), OLDER))
        self.assertIn("May I read the Finance/2026 folder again?", same)
        self.assertEqual(same.count("Finance/2026"), 3, "the two files and the one folder")

    def test_one_file_with_no_folder_asks_once_about_the_whole_studio(self):
        """Argus 4358 and Tiphys's 25: a file no mount names is a Studio-wide question, asked once, up front."""
        said = self.offer((self.rec("aaaa00000003", None, None, "Budget.xlsx"), OLDER))
        self.assertEqual(said, "Budget.xlsx " + self.HEAD + " Tropo cannot tell which folder it came from, so "
                         + self.WHOLE.format(them="it"))
        self.assert_true_to_the_command(said)
        self.assertNotIn("check first", said)
        self.assertEqual(said.count("May I"), 1, "one question, never a check followed by a second yes")

    def test_a_mixed_set_asks_the_whole_studio_question_and_names_who_has_no_folder(self):
        said = self.offer((self.rec("aaaa00000003", None, None, "Budget.xlsx"), OLDER),
                          (self.rec("aaaa00000001", "beadbeadbead", "Sales", "Plan.xlsx"), OLDER))
        self.assertEqual(said, "2 spreadsheets (Budget.xlsx, and Plan.xlsx in Sales) were read before Tropo could read "
                               "spreadsheet numbers, so their figures cannot be checked yet. Tropo cannot tell which "
                               "folder Budget.xlsx came from, so " + self.WHOLE.format(them="them"))
        self.assert_true_to_the_command(said)
        several = self.offer((self.rec("aaaa00000003", None, None, "A.xlsx"), OLDER),
                             (self.rec("aaaa00000004", None, None, "B.xlsx"), OLDER),
                             (self.rec("aaaa00000001", "beadbeadbead", "Sales", "Plan.xlsx"), OLDER))
        self.assertIn("(A.xlsx, B.xlsx, and Plan.xlsx in Sales)", several)
        self.assertIn("which folder A.xlsx and B.xlsx came from", several)
        none = self.offer((self.rec("aaaa00000003", None, None, "A.xlsx"), OLDER), (self.rec("aaaa00000004", None, None, "B.xlsx"), OLDER))
        self.assertIn("(A.xlsx, and B.xlsx)", none)
        self.assertIn("which folder they came from", none)

    def test_nothing_for_none_and_only_older_readings_are_counted_each_once(self):
        self.assertIsNone(self.offer())
        self.assertIsNone(self.offer((self.rec("aaaa00000001", "f00dfeedcafe"), "not read: 1 chart"),
                                     (self.rec("aaaa00000002", "f00dfeedcafe"), None)))
        said = self.offer((self.rec("aaaa00000001", "f00dfeedcafe"), OLDER), (self.rec("aaaa00000001", "f00dfeedcafe"), OLDER),
                          (self.rec("aaaa00000002", "f00dfeedcafe"), "1 formula has no saved result"))
        self.assertTrue(said.startswith("aaaa00000001 was read before Tropo could read spreadsheet numbers"), said)
        self.assertNotIn("spreadsheets (", said, "one file, counted once")

    def test_the_board_section_says_it_once_under_what_cannot_be_checked(self):
        from lib import project_check
        records = [dict(self.rec(f"aaaa0000000{n}", "f00dfeedcafe"), type="external-artifact", title=f"b{n}.xlsx",
                        source_path=f"m/b{n}.xlsx", created="2026-12-01", **{project_check.STATE_KEY: "unchecked",
                                                                              project_check.INCOMPLETE_FIELD: OLDER})
                   for n in (1, 2)]
        records.append(dict(records[0], uid="aaaa00000009", title="c.xlsx", **{project_check.INCOMPLETE_FIELD: "not read: 1 chart"}))
        lines = project_check.board_section("aaaa00000041", "aaaa000000d1", records)
        said = [line for line in lines if project_check.OFFER_MARKER in line]
        self.assertEqual(len(said), 1, "\n".join(lines))
        self.assertIn("2 spreadsheets (b1.xlsx in mount f00dfeedcafe, and b2.xlsx in mount f00dfeedcafe) were read "
                      "before Tropo could read spreadsheet numbers", said[0])
        none = project_check.board_section("aaaa00000041", "aaaa000000d1", records[2:])
        self.assertFalse(any(project_check.OFFER_MARKER in line for line in none))


#: A reference workbook and the exact text the cell reader writes for it (independent read 1, D6). If this test fails
#: because the reader's output changed on purpose, BUMP THE READER STAMP (`CELL_READER`, `xlsx-cells-N`) and only then
#: update the golden text: a record written by the old reader must not pass the re-read as if nothing had changed.
REFERENCE_BOOK = (lambda: book(
    [("Figures", sheet(row(1, c("A1", 0, t="s"), c("B1", 8100000, s=1), c("C1", 46374.5, s=2), c("D1", 0.125, s=3)),
                       row(3, c("A3", 1, t="s"), c("B3", 1800000, f="B1-B2"), c("C3", "00123", t="inlineStr"),
                           c("D3", 1, t="b"), c("E3", "#N/A", t="e")),
                       row(4, c("A4", 1, f="SEQUENCE(2)", fattrs=' t="array" ref="A4:A5"'), c("B4", "a|b\nc", t="inlineStr")),
                       row(5, c("A5", 2), c("B5", "=lead [x]", t="inlineStr")))),
     ("Scratch", sheet(row(1, c("A1", 2, t="s"))), "hidden")],
    strings=["Revenue", "Margin", "Q 1"], styles=([0, 164, 22, 10], {164: '"$"#,##0.00'}), date1904=False,
    extra={"xl/charts/chart1.xml": "<c/>"}))
REFERENCE_TEXT = ("\n".join([
    "## Sheet 1: Figures",
    'Figures!1: A1=Revenue | B1=8100000 [format: "$"#,##0.00] | C1=46374.5 [date: m/d/yy h:mm, 1900 system] = '
    "2026-12-18T12:00:00 | D1=0.125 [0.00%]",
    "Figures!3: A3=Margin | B3=1800000 [=B1-B2] [cached] | C3=00123 [text] | D3=TRUE | E3=#N/A",
    "Figures!4: A4=1 [=SEQUENCE(2)] [array A4:A5] [cached] | B4=a\\|b\\nc",
    "Figures!5: A5=2 [array A4:A5] [cached] | B5=\\=lead \\[x]",
    "## Sheet 2 (hidden): Scratch",
    "Scratch!1 (hidden): A1=Q\\u20281",
    "## Not read: 1 chart"]), "not read: 1 chart")


class TheReadersOutputIsPinned(unittest.TestCase):
    def test_the_reference_workbooks_text_is_pinned(self):
        got = read(REFERENCE_BOOK())
        self.assertEqual((str(got), got.reason), REFERENCE_TEXT,
                         "the cell reader's output changed: bump CELL_READER (xlsx-cells-N), then the golden text")
        self.assertEqual(xt().CELL_READER, "xlsx-cells-1")


class HiddenSheetsSayItOnEveryLine(unittest.TestCase):
    def test_a_hidden_and_a_very_hidden_sheet_say_so_in_the_header_and_every_line(self):
        long = [c(f"{xt()._column_letters(i)}1", "x" * 90, t="inlineStr") for i in range(1, 40)]
        got = read(book([("Shown", sheet(row(1, c("A1", 1)))), ("Scratch", sheet(row(1, *long), row(2, c("A2", 2))), "hidden"),
                         ("Deep", sheet(row(1, c("A1", 3))), "veryHidden")]))
        self.assertIsNone(got.reason)
        lines = str(got).split("\n")
        self.assertIn("## Sheet 2 (hidden): Scratch", lines)
        self.assertIn("## Sheet 3 (very hidden): Deep", lines)
        scratch = [line for line in lines if line.startswith("Scratch!")]
        self.assertGreater(len(scratch), 3, "the long row was not split, so continuation lines are not tested")
        for line in scratch:
            self.assertEqual(decode(line)[3], "hidden", line)
        self.assertEqual([decode(line)[3] for line in lines if line.startswith("Deep!")], ["very hidden"])
        self.assertEqual([decode(line)[3] for line in lines if line.startswith("Shown!")], [None])


class OneRowIsOneLineAndDecodesBackExactly(unittest.TestCase):
    TRICKY = ["a | b", "back\\slash", "two\nlines", "carriage\rreturn", "tab\there", "=SUM(A1)", "[bracket]",
              "x]", "  spaces  ", "pipe|", "\\", "ends with backslash\\", "\\n literally", "= leading", "B2=fake",
              "café — €9.4m", "!bang", "a [=B1] [cached]"]

    def test_every_tricky_value_round_trips_and_stays_on_one_line(self):
        strings = self.TRICKY
        got = read(one_sheet(row(1, *(c(f"{xt()._column_letters(i + 1)}1", i, t="s") for i in range(len(strings)))),
                             row(2, *(c(f"{xt()._column_letters(i + 1)}2", s, t="inlineStr") for i, s in enumerate(strings))),
                             strings=strings))
        self.assertIsNone(got.reason)
        lines = str(got).split("\n")
        self.assertEqual(len(lines), 3, "a value broke a row over more than one line")
        for number, line in ((1, lines[1]), (2, lines[2])):
            decoded = decode(line)
            self.assertEqual(decoded[1], number)
            self.assertEqual([value for _a, value, _n in decoded[4]], strings)
            self.assertTrue(all(notes == "" for _a, _v, notes in decoded[4]), line)
            # A text value that starts with `=` is written `\=`: after its address it never reads as a formula.
            self.assertNotRegex(line, r"(?:: | \| )[A-Z]+[0-9]+==", line)
            self.assertIn("=\\=SUM(A1)", line)

    def test_a_sheet_name_with_delimiters_is_escaped_in_its_header_and_its_lines(self):
        got = read(book([("Q1 ! draft\nv2", sheet(row(1, c("A1", 1))))]))
        lines = str(got).split("\n")
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "## Sheet 1: Q1 \\! draft\\nv2")
        self.assertEqual(decode(lines[1])[0], "Q1 ! draft\nv2")

    def test_rows_or_cells_out_of_order_are_never_reordered_silently(self):
        got = read(one_sheet(row(3, c("A3", 1)), row(2, c("A2", 2))))
        self.assertIn("rows out of order", got.reason or "")
        got = read(one_sheet(row(1, c("B1", 1), c("A1", 2))))
        self.assertIn("cells out of order", got.reason or "")

    def test_a_cell_that_cannot_be_decoded_is_named(self):
        for cell, why in ((c("ZZZZ1", 1), "a cell addressed"), (c("A1", "1,5"), "a number written"),
                          (c("A1", 7, t="s"), "not in the labels part"), (c("A1", 2, t="b"), "a boolean"),
                          (c("A1", 1, t="q"), "a cell of type"), (c("A9", 1), "a cell addressed")):
            got = read(one_sheet(row(1, cell), strings=["only"]))
            self.assertIsNotNone(got.reason, cell)
            self.assertIn("could not be decoded", got.reason)
            self.assertIn(why, got.reason, cell)


    def test_a_huge_run_of_digits_costs_nothing_to_refuse(self):
        digits = "9" * 1_000_000
        started = time.monotonic()
        got = read(one_sheet(f'<row r="{digits[:200000]}">' + c("A1", 1) + "</row>",
                             row(2, c("A2", digits, t="s"), c("B2", digits, s=digits[:100000]),
                                 c("C2", "1E+" + digits, s=1)), strings=["x"], styles=([0, 14], {})))
        self.assertLess(time.monotonic() - started, 5)
        self.assertIn("could not be decoded", got.reason or "")
        self.assertIn("C2=1E+", str(got), "a number is still printed as stored")


class ALongRowIsSplitOnCellBoundaries(unittest.TestCase):
    """Argus A230, 4294: `tropo-evidence.py` shows a line to its READ_CUT and its slice hash covers only that much."""

    def test_the_limit_is_the_evidence_tools_own(self):
        spec = importlib.util.spec_from_file_location("tropo_evidence_for_cells", TOOLS / "tropo-evidence.py")
        evidence = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = evidence  # its dataclasses look their module up
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(evidence)
        self.assertEqual(xt().citable_line_length(), evidence.READ_CUT)

    def test_three_hundred_cells_split_with_the_prefix_repeated_and_the_last_figure_whole(self):
        letters = xt()._column_letters
        cells = [c(f"{letters(i)}7", f"label {i}", t="inlineStr") for i in range(1, 300)]
        cells.append(c(f"{letters(300)}7", "987654321.125"))
        got = read(one_sheet(row(7, *cells)))
        self.assertIsNone(got.reason)
        lines = str(got).split("\n")[1:]
        limit = xt().citable_line_length()
        self.assertGreater(len(lines), 2)
        self.assertTrue(all(len(line) <= limit for line in lines), [len(line) for line in lines])
        self.assertTrue(lines[0].startswith("S!7: A7="))
        self.assertTrue(all(line.startswith("S!7 (cont.): ") for line in lines[1:]))
        merged = {}
        for line in lines:
            merged.update({a: v for a, v, _n in decode(line)[4]})
        self.assertEqual(len(merged), 300)
        self.assertEqual(merged[f"{letters(300)}7"], "987654321.125")
        self.assertTrue(lines[-1].endswith(f"{letters(300)}7=987654321.125"))

    def test_a_single_cell_too_long_for_a_citable_line_makes_the_workbook_incomplete_named(self):
        got = read(book([("Actuals", sheet(row(7, c("J7", 1), c("K7", "y" * 1500, t="inlineStr"))))]))
        self.assertIn("Actuals!7 cell K7: value longer than a citable line", got.reason or "")
        fits = read(book([("Actuals", sheet(row(7, c("K7", "y" * 1380, t="inlineStr"))))]))
        self.assertIsNone(fits.reason, "control: a long value that fits a line is complete")


# ==================================================================================================================== #
# Completeness, what is not read, and the reader order                                                                 #
# ==================================================================================================================== #

class WhatIsNotReadIsNamed(unittest.TestCase):
    def test_charts_pictures_and_pivots_are_named_in_the_text_and_the_workbook_is_partial(self):
        extra = {"xl/charts/chart1.xml": "<c:chartSpace xmlns:c='c'/>", "xl/charts/chart2.xml": "<c:chartSpace xmlns:c='c'/>",
                 "xl/charts/style1.xml": "<cs:chartStyle xmlns:cs='cs'/>", "xl/media/image1.png": b"\x89PNG....",
                 "xl/pivotTables/pivotTable1.xml": "<pivotTableDefinition/>",
                 "xl/drawings/drawing1.xml": "<xdr:wsDr xmlns:xdr='x'/>"}
        got = read(book([("Actuals", sheet(row(1, c("A1", 8100000))))], extra=extra))
        self.assertEqual(got.reason, "not read: 2 charts, 1 picture, 1 pivot table, 1 drawing")
        self.assertEqual(str(got).split("\n")[-1], "## Not read: 2 charts, 1 picture, 1 pivot table, 1 drawing")
        self.assertIn("Actuals!1: A1=8100000", str(got), "its cells are still read")

    def test_a_part_the_reader_does_not_know_is_never_taken_as_nothing(self):
        got = read(book([("S", sheet(row(1, c("A1", 1))))], extra={"xl/mystery/blob.xml": "<x/>"}))
        self.assertEqual(got.reason, "not read: 1 other part")
        got = read(book([("S", sheet(row(1, c("A1", 1))))], extra={"xl/comments1.xml": "<comments/>"}))
        self.assertEqual(got.reason, "not read: 1 comment part")

    def test_a_chart_sheet_in_the_workbook_list_is_named_not_read(self):
        data = book([("S", sheet(row(1, c("A1", 1)))), ("Chart1", CT + "<chartsheet xmlns='x'/>")])
        got = read(data)
        # Independent read 1, D9: a sheet the workbook lists that is not a worksheet is said, once, by name.
        self.assertEqual(got.reason, "sheet 'Chart1' is not a worksheet (its part holds chartsheet)")
        self.assertNotIn("## Sheet 2", str(got))

    def test_an_unreadable_worksheet_part_is_named_never_complete(self):
        got = read(book([("S", sheet(row(1, c("A1", 1)))), ("Bad", "<worksheet><sheetData><row")]))
        self.assertIn("could not be read as XML", got.reason or "")
        got = read(book([("S", sheet(row(1, c("A1", 1))))], drop=("xl/worksheets/sheet1.xml",)))
        self.assertIn("the workbook lists sheet 'S' and its part cannot be found", got.reason or "")

    def test_a_sheet_part_the_workbook_does_not_list_is_still_read_and_said(self):
        data = book([("S", sheet(row(1, c("A1", 1))))], extra={"xl/worksheets/sheet2.xml": sheet(row(1, c("A1", 42)))})
        got = read(data)
        self.assertIsNone(got.reason)
        self.assertIn("## Sheet 2 (not in the workbook list): xl/worksheets/sheet2.xml", str(got))
        self.assertIn("xl/worksheets/sheet2.xml!1 (not in the workbook list): A1=42", str(got))

    def test_a_part_at_an_odd_name_is_not_looked_into_and_is_said_not_read(self):
        """The documented limit (v1.107 follow-up): the reader never looks inside a part to see what it is. A sheet
        under a name nothing in the package gives it is left unread, and the reading says so: never silently dropped."""
        data = book([("S", sheet(row(1, c("A1", 1))))], extra={"xl/hidden/data.xml": sheet(row(1, c("A1", 42)))})
        got = read(data)
        self.assertNotIn("A1=42", str(got))
        self.assertEqual(got.reason, "not read: 1 other part")


class TheReaderOrderAndTheStamp(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="cells-"))
        self.addCleanup(shutil.rmtree, self.folder, True)

    def cached(self, name, data, spotlight="Actuals Plan Revenue Cost Plan revenue Margin"):
        module = xt()
        path = self.folder / "m" / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        asked = []
        with mock.patch.object(module, "_mdimport", lambda p: asked.append(p) or spotlight):
            outcome = module.extract_and_cache(self.folder, "aaaa0000cafe", path, "talos")
        return outcome, module.cache_read(self.folder, "aaaa0000cafe"), asked

    def test_a_workbook_is_read_by_the_cell_reader_first_and_spotlight_is_never_asked(self):
        (outcome, status, _text), record, asked = self.cached("sheet.xlsx", figures_book())
        self.assertEqual((outcome, status), ("extracted", "ok"))
        self.assertEqual(asked, [], "Spotlight was asked about a workbook the cell reader can open")
        self.assertEqual(record["reader"], "xlsx-cells-1")
        self.assertEqual(record["text"], FIGURES_TEXT)
        self.assertEqual(record["extraction_version"], 2)
        self.assertEqual(xt().EXTRACTION_VERSION, 2, "the global version is not bumped for one reader")
        self.assertEqual(record["text_sha256"], hashlib.sha256(FIGURES_TEXT.encode()).hexdigest())

    def test_a_file_that_is_not_a_zip_falls_to_spotlight_and_is_never_complete(self):
        (outcome, status, _text), record, asked = self.cached("bad.xlsx", b"this is not a zip file at all")
        self.assertEqual(len(asked), 1)
        self.assertEqual(status, "incomplete")
        self.assertEqual(record["incomplete_reason"], xt().SPOTLIGHT_LABELS)
        self.assertNotIn("reader", record)

    def test_a_zip_with_no_workbook_falls_to_spotlight_and_is_never_complete(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("word/document.xml", "<w:document/>")
        (_o, status, _t), record, asked = self.cached("renamed.xlsx", buffer.getvalue())
        self.assertEqual((len(asked), status), (1, "incomplete"))

    def test_a_zip_the_library_refuses_is_not_sent_to_spotlight_and_is_incomplete(self):
        data = bytearray(figures_book())
        at = data.find(b"PK\x01\x02")  # the central directory's first entry (the workbook part): a wrong checksum
        data[at + 16:at + 20] = bytes(b ^ 0xFF for b in data[at + 16:at + 20])
        (_o, status, _t), record, asked = self.cached("broken.xlsx", bytes(data))
        self.assertEqual(asked, [])
        self.assertEqual(status, "incomplete")
        self.assertEqual(record["reader"], "xlsx-cells-1")

    def test_a_partial_reading_is_cached_incomplete_with_its_reason(self):
        (_o, status, _t), record, _asked = self.cached("f.xlsx", one_sheet(row(1, c("A1", None, f="1+1"))))
        self.assertEqual(status, "incomplete")
        self.assertIn("no saved result", record["incomplete_reason"])
        self.assertEqual(record["reader"], "xlsx-cells-1")


# ==================================================================================================================== #
# Bounds                                                                                                               #
# ==================================================================================================================== #

def tall(rows, value="1"):
    return one_sheet(*(f'<row r="{n}"><c r="A{n}"><v>{value}</v></c></row>' for n in range(1, rows + 1)))


class TheRowCap(unittest.TestCase):
    """Ruling (d): 50,000 non-empty rows a workbook; the 50,001st stops the reading at a whole row."""

    def test_both_sides_of_the_cap(self):
        self.assertEqual(xt().MAX_ROWS, 50_000)
        for rows in (49_999, 50_000):
            got = read(tall(rows))
            self.assertIsNone(got.reason, rows)
            self.assertEqual(str(got).split("\n")[-1], f"S!{rows}: A{rows}=1")
        got = read(tall(50_001))
        self.assertIn("more than 50,000 rows; the text stops before S!50001", got.reason or "")
        lines = str(got).split("\n")
        self.assertEqual(lines[-1], "S!50000: A50000=1", "the text does not end at the last whole row")
        self.assertEqual(len(lines), 50_001)

    def test_the_cap_is_per_workbook_across_sheets_and_empty_rows_do_not_count(self):
        module = xt()
        with mock.patch.object(module, "MAX_ROWS", 3):
            data = book([("A", sheet(row(1, c("A1", 1)), row(2, c("A2")), row(3, c("A3", 1)))),
                         ("B", sheet(row(1, c("A1", 1))))])
            self.assertIsNone(read(data).reason)
            data = book([("A", sheet(row(1, c("A1", 1)), row(3, c("A3", 1)))),
                         ("B", sheet(row(1, c("A1", 1)), row(2, c("A2", 1))))])
            self.assertIn("more than 3 rows; the text stops before B!2", read(data).reason or "")


class TheCharacterCap(unittest.TestCase):
    """The existing MAX_CHARS, counted in characters, stopping at a whole row; both sides of the edge."""

    def length(self, data):
        module = xt()
        with mock.patch.object(module, "MAX_CHARS", 10 ** 9), mock.patch.object(module, "MAX_BYTES", 10 ** 9):
            got = read(data)
        self.assertIsNone(got.reason)
        return len(str(got)), str(got)

    def test_both_sides_with_a_small_cap_and_non_latin_text_counted_in_characters(self):
        module = xt()
        data = one_sheet(*(row(n, c(f"A{n}", "é" * 50 + "€" * 50, t="inlineStr")) for n in range(1, 30)))
        size, text = self.length(data)
        self.assertGreater(len(text.encode()), size + 1000, "fixture: the text must be much longer in bytes")
        with mock.patch.object(module, "MAX_CHARS", size):
            self.assertIsNone(read(data).reason, "a text exactly at the cap is whole")
        with mock.patch.object(module, "MAX_CHARS", size - 1):
            got = read(data)
        self.assertIn(f"the text would pass {size - 1:,} characters; it stops before S!29", got.reason or "")
        self.assertEqual(str(got), text.rsplit("\n", 1)[0], "the text does not stop at a whole row")

    def test_both_sides_of_the_real_cap(self):
        module = xt()
        cap = module.MAX_CHARS
        body = "x" * 1000
        count = 4000
        size, _text = self.length(one_sheet(*(row(n, c(f"A{n}", body, t="inlineStr")) for n in range(1, count + 1))))
        # Whole rows while two more lines still fit, then the last row is padded to land exactly on the cap.
        while cap - size - len(f"\nS!{count + 1}: A{count + 1}=") > 1300:
            count += 1
            size += len(f"\nS!{count}: A{count}=") + 1000
        rows = [row(n, c(f"A{n}", body, t="inlineStr")) for n in range(1, count + 1)]
        self.assertEqual(self.length(one_sheet(*rows))[0], size, "fixture: the measured size")
        last = count + 1
        need = cap - size - len(f"\nS!{last}: A{last}=")
        self.assertTrue(0 < need < 1300, f"fixture: {need} characters left for the last row")
        exact = one_sheet(*rows, row(last, c(f"A{last}", "y" * need, t="inlineStr")))
        got = read(exact)
        self.assertIsNone(got.reason)
        self.assertEqual(len(str(got)), cap)
        over = one_sheet(*rows, row(last, c(f"A{last}", "y" * (need + 1), t="inlineStr")))
        got = read(over)
        self.assertIn(f"the text would pass {cap:,} characters; it stops before S!{last}", got.reason or "")
        self.assertTrue(str(got).endswith(f"S!{last - 1}: A{last - 1}={body}"))


def bomb(megabytes, *, name="xl/worksheets/sheet1.xml"):
    """A workbook whose one sheet part is a few hundred kilobytes in the zip and `megabytes` MiB unpacked."""
    data = io.BytesIO(book([("S", sheet(row(1, c("A1", 1))))], drop=(name,)))
    info = zipfile.ZipInfo(name)
    info.compress_type = zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(data, "a", zipfile.ZIP_DEFLATED) as z:
        with z.open(info, "w", force_zip64=True) as part:
            part.write((CT + f'<worksheet xmlns="{NS}"><sheetData>').encode())
            chunk = b" " * (1 << 20)
            for _ in range(megabytes):
                part.write(chunk)
            part.write(b'<row r="1"><c r="A1"><v>1</v></c></row></sheetData></worksheet>')
    return data.getvalue()


class DecompressionAndSparseInputAreBounded(unittest.TestCase):
    def test_a_zip_bomb_stops_early_and_never_holds_what_it_inflates_to(self):
        data = bomb(256)
        self.assertLess(len(data), 2 << 20, "fixture: the bomb should be small in the zip")
        tracemalloc.start()
        started = time.monotonic()
        try:
            got = read(data)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertIn("larger than 64 MiB when unpacked", got.reason or "")
        self.assertLess(peak, 48 << 20, f"reading held {peak >> 20} MiB")
        self.assertLess(time.monotonic() - started, 60)

    def test_the_bound_is_per_part_and_for_all_parts_together(self):
        module = xt()
        with mock.patch.object(module, "MAX_SHEET_BYTES", 3 << 20):
            self.assertIn("larger than 3 MiB", read(bomb(4)).reason or "")
            self.assertIsNone(read(bomb(2)).reason, "control: a part under the bound is read")
            two = io.BytesIO(bomb(2))
            with zipfile.ZipFile(two, "a", zipfile.ZIP_DEFLATED) as z:
                z.writestr("xl/worksheets/sheet2.xml", (sheet(row(1, c("A1", 1))) + " " * (2 << 20)))
            self.assertIn("larger than 3 MiB", read(two.getvalue()).reason or "", "the parts share one allowance")

    def test_a_sparse_sheet_costs_what_its_cells_cost_never_its_claimed_area(self):
        head = '<dimension ref="A1:XFD1048576"/>'
        rows = [row(n * 1000, c(f"{xt()._column_letters(n * 1000)}{n * 1000}", n)) for n in range(1, 10)]
        rows.append(row(1048576, c("XFD1048576", 42)))
        data = one_sheet(*rows, head=head)
        tracemalloc.start()
        started = time.monotonic()
        try:
            got = read(data)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertIsNone(got.reason)
        self.assertIn("S!1048576: XFD1048576=42", str(got))
        self.assertLess(peak, 8 << 20, f"reading ten cells held {peak >> 20} MiB")
        self.assertLess(time.monotonic() - started, 5)


# ==================================================================================================================== #
# The check reader, the index, and what stays unchanged                                                                #
# ==================================================================================================================== #

class TheCheckReaderAcceptsOnlyAWholeCellReading(unittest.TestCase):
    """The reader judges the bytes on every read: a record the cell reader wrote is the body only when reading these
    bytes again with the cell reader is complete and gives this very text; a record with no stamp is screened as slice
    2 screens it."""

    UID = "aaaa0000cafe"

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="cells-reader-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.path = self.root / "m" / "sheet.xlsx"
        self.path.parent.mkdir()

    def body(self, data, record=None):
        """(source kind, text) or the refusal's code and message."""
        from lib.orient_stage_c import BodySourceError, StudioBodyReader
        module = xt()
        self.path.write_bytes(data)
        if record is None:
            with mock.patch.object(module, "_mdimport", lambda _p: self.fail("Spotlight asked")):
                module.extract_and_cache(self.root, self.UID, self.path, "talos")
        else:
            module.cache_write(self.root, self.UID, dict(record, content_sha256=hashlib.sha256(data).hexdigest()))
        row = {"type": "external-artifact", "source_path": str(self.path)}
        try:
            # the readiness question (is this source whole?): the caller that asks it says so (project_check does)
            got = StudioBodyReader(self.root, self.root / "vault/files", {self.UID: row},
                                   historical=False).source(self.UID)
        except BodySourceError as error:
            return error.code, error.message
        return got.source_kind, got.body.decode()

    def test_a_fresh_complete_record_is_the_body(self):
        self.assertEqual(self.body(figures_book()), ("extracted-cache", FIGURES_TEXT))

    def test_a_fresh_partial_record_is_refused_with_its_reason(self):
        code, said = self.body(one_sheet(row(1, c("A1", None, f="1+1"))))
        self.assertEqual(code, "EXTRACT_CACHE_INCOMPLETE")
        self.assertIn("no saved result", said)
        code, said = self.body(book([("S", sheet(row(1, c("A1", 1))))], extra={"xl/charts/chart1.xml": "<c/>"}))
        self.assertEqual((code, said), ("EXTRACT_CACHE_INCOMPLETE", "not read: 1 chart"))

    def test_a_record_with_no_stamp_is_refused_as_before_when_cells_hold_values(self):
        labels = "Actuals Plan Revenue Cost Plan revenue Margin"
        v1106 = {"uid": self.UID, "source_filename": "sheet.xlsx", "status": "ok", "chars": len(labels),
                 "extracted_by": "metis", "text": labels}
        code, said = self.body(figures_book(), v1106)
        self.assertEqual(code, "EXTRACT_CACHE_INCOMPLETE")
        self.assertIn("workbook cell values are not read (4 value cells on 2 of 2 sheets)", said)
        v2 = dict(v1106, extraction_version=2, text_sha256=hashlib.sha256(labels.encode()).hexdigest())
        self.assertEqual(self.body(figures_book(), v2)[0], "EXTRACT_CACHE_INCOMPLETE")
        # Even the cell reader's own text, if the record does not carry the stamp, is screened as slice 2 screens it.
        self.assertEqual(self.body(figures_book(), dict(v2, text=FIGURES_TEXT))[0], "EXTRACT_CACHE_INCOMPLETE")
        # A labels-only workbook with an unstamped record: slice 2 took it as whole; the architect's ruling on D8 (4333)
        # makes the stamp what establishes coverage, so it is incomplete too (`AnUnstampedWorkbookRecordIsNeverWhole`).
        self.assertEqual(self.body(labels_book(), dict(v1106, text="Revenue Cost"))[0], "EXTRACT_CACHE_INCOMPLETE")

    def test_a_stamp_alone_never_makes_a_text_whole(self):
        stamped = {"uid": self.UID, "source_filename": "sheet.xlsx", "status": "ok", "extracted_by": "x",
                   "extraction_version": 2, "reader": "xlsx-cells-1"}
        forged = FIGURES_TEXT.replace("8100000", "9100000")
        code, said = self.body(figures_book(), dict(stamped, text=forged, chars=len(forged)))
        self.assertEqual(code, "EXTRACT_CACHE_INCOMPLETE")
        self.assertIn("is not what the cell reader reads", said)
        code, _said = self.body(one_sheet(row(1, c("A1", None, f="1+1"))), dict(stamped, text="## Sheet 1: S"))
        self.assertEqual(code, "EXTRACT_CACHE_INCOMPLETE", "an `ok` stamp over a partial workbook is not whole")
        code, said = self.body(figures_book(), dict(stamped, text=FIGURES_TEXT, reader="xlsx-cells-9"))
        self.assertEqual(code, "EXTRACT_CACHE_INCOMPLETE")
        self.assertIn("does not know", said)
        self.assertEqual(self.body(figures_book(), dict(stamped, text=FIGURES_TEXT))[0], "extracted-cache",
                         "control: the stamped true text is whole")


class TheIndexFollowsTheStatus(unittest.TestCase):
    """The mounted full-text index is unchanged (the architect's ruling of 21 Dec): it takes only status `ok`, so a
    complete workbook becomes searchable by the existing rule and a partial one stays out. Called exactly as slice 2's
    `test_the_index_gives_an_incomplete_record_no_text` calls it."""

    def found(self, data):
        from lib.project_inbox import _tool
        index = _tool("tropo-rebuild-index")
        module = xt()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "m" / "sheet.xlsx"
            path.parent.mkdir()
            path.write_bytes(data)
            with mock.patch.object(module, "_mdimport", lambda _p: "Actuals Plan Revenue"):
                module.extract_and_cache(root, "aaaa0000cafe", path, "talos")
            status = module.cache_read(root, "aaaa0000cafe")["status"]
            return status, index._MountedSourceCatalog._cached_extracted_text(SimpleNamespace(vault_root=root),
                                                                              "aaaa0000cafe", root / "m", "sheet.xlsx")

    def test_a_complete_workbook_is_searchable_with_its_figures(self):
        status, found = self.found(figures_book())
        self.assertEqual(status, "ok")
        self.assertIsNotNone(found)
        self.assertEqual(found[0], FIGURES_TEXT)
        self.assertIn("8100000", found[0])

    def test_a_partial_workbook_stays_out(self):
        status, found = self.found(one_sheet(row(1, c("A1", None, f="1+1"))))
        self.assertEqual(status, "incomplete")
        self.assertIsNone(found)


class ThePlainReaderIsUnchanged(unittest.TestCase):
    """`_ooxml` is main's, byte for byte in what it gives (`lib/orient_reach.py` calls it with an in-memory file that has
    a `.suffix`, and keeps its spelling of entities: the architect's hold 4319), compared with a verbatim copy of
    main's function kept here, over an in-memory snapshot AND a real path. And `_extract` never calls it for a
    workbook: the cell reader goes first, and `_plain_text` is the only plain reader it calls."""

    #: main's `_ooxml` (f45ac8c506 and every release before v1.107), verbatim but for its name and docstring.
    REFERENCE = '''
def reference_ooxml(path):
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
            if re.match(r'ppt/slides/slide[0-9]+\\.xml$', n)
        )
        pattern = r'<a:t>([^<]*)</a:t>'
    elif suffix == '.xlsx':
        parts, pattern = ['xl/sharedStrings.xml'], r'<t[^>]*>([^<]*)</t>'
    else:
        return ''
    chunks = []
    for name in parts:
        try:
            xml = z.read(name).decode('utf8', 'replace')
        except Exception:
            continue
        chunks.extend(re.findall(pattern, xml))
    return ' '.join(c for c in chunks if c.strip())
'''

    def reference(self):
        space = {"zipfile": zipfile, "re": re}
        exec(self.REFERENCE, space)
        return space["reference_ooxml"]

    @staticmethod
    def inputs():
        def package(part, xml):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                z.writestr(part, xml)
            return out.getvalue()
        sst = lambda inner: f'<sst xmlns="{NS}">{inner}</sst>'  # noqa: E731
        return [
            (".xlsx", figures_book()), (".xlsx", labels_book()),
            (".xlsx", package("xl/sharedStrings.xml", sst("<si><t>R&amp;D &lt;b&gt; &quot;q&quot;</t></si>"))),
            (".xlsx", package("xl/sharedStrings.xml", sst('<si><t xml:space="preserve">  padded  </t></si>'))),
            (".xlsx", package("xl/sharedStrings.xml", sst("<si><r><t>Rev</t></r><r><t>enue</t></r></si>"))),
            (".xlsx", package("xl/sharedStrings.xml", sst("<si><t><![CDATA[kept]]></t></si>"))),
            (".pptx", package("ppt/slides/slide1.xml", '<a:p xmlns:a="u"><a:t>amber &amp; slide</a:t></a:p>')),
            (".docx", package("word/document.xml", '<w:p xmlns:w="u"><w:t>Board &amp; packet</w:t></w:p>')),
            (".xlsx", b"this is not a zip"), (".xlsx", b""), (".docx", b""),
        ]

    def test_in_memory_and_on_disk_it_gives_mains_answer_exactly(self):
        module, reference = xt(), self.reference()
        with tempfile.TemporaryDirectory() as folder:
            for n, (suffix, raw) in enumerate(self.inputs()):
                for make in ("memory", "path"):
                    if make == "memory":
                        mine, theirs = io.BytesIO(raw), io.BytesIO(raw)
                        mine.suffix = theirs.suffix = suffix
                    else:
                        mine = theirs = Path(folder) / f"in{n}{suffix}"
                        mine.write_bytes(raw)
                    self.assertEqual(module._ooxml(mine), reference(theirs), f"input {n} ({suffix}) by {make}")
        entities = io.BytesIO(self.inputs()[2][1])
        entities.suffix = ".xlsx"
        self.assertEqual(module._ooxml(entities), 'R&amp;D &lt;b&gt; &quot;q&quot;', "main keeps the spelling")

    def test_the_extractor_never_asks_ooxml_about_a_workbook_and_reads_plain_text_only_through_plain_text(self):
        module = xt()
        asked = []
        with tempfile.TemporaryDirectory() as folder:
            book_path, broken, word = (Path(folder) / name for name in ("a.xlsx", "b.xlsx", "c.docx"))
            book_path.write_bytes(figures_book())
            broken.write_bytes(b"this is not a zip")
            word.write_bytes(self.inputs()[7][1])
            real = module._plain_text
            with mock.patch.object(module, "_ooxml", lambda p: self.fail(f"_ooxml asked about {p}")), \
                    mock.patch.object(module, "_mdimport", lambda _p: None), \
                    mock.patch.object(module, "_plain_text", lambda p: asked.append(Path(p).name) or real(p)):
                self.assertEqual(module._extract(book_path)[:2], ("ok", FIGURES_TEXT))
                self.assertEqual(module._extract(broken)[0], "empty")
            with mock.patch.object(module, "_mdimport", lambda _p: None), \
                    mock.patch.object(module, "_plain_text", lambda p: asked.append(Path(p).name) or real(p)):
                # A Word file's plain reading is `_ooxml`'s, through `_plain_text`, as main gave it (slice 2's tip).
                self.assertEqual(module._extract(word)[:2], ("ok", "Board &amp; packet"))
        self.assertEqual(asked, ["b.xlsx", "c.docx"], "the cell reader goes first; _plain_text is the plain reader")


@unittest.skipUnless(shutil.which("mdimport"), "Spotlight is macOS only")
class RealSpotlightReturnsNoCellValues(unittest.TestCase):
    def test_spotlight_misses_the_figures_the_cell_reader_returns(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sheet.xlsx"
            path.write_bytes(figures_book())
            spotlight = xt()._mdimport(path)
            if spotlight is None:
                self.skipTest("Spotlight did not answer on this machine (a sandbox says 'Nothing returned by server')")
            for figure in ("8100000", "6300000", "1800000", "9400000"):
                self.assertNotIn(figure, spotlight)
                self.assertIn(figure, str(read(path.read_bytes())))


# ==================================================================================================================== #
# Through the filing routes, the state, the worksheet and the board (the slice 2 fixture)                              #
# ==================================================================================================================== #

from tests import test_read_after_filing_f015a2ba031c as raf  # noqa: E402


class AWorkbookThroughTheRoutes(raf._ReadStudio):
    def test_one_command_leaves_the_figures_workbook_ready_and_the_worksheet_lays_out_its_cells(self):
        receipt, uids = self.route("continue", {"sheet.xlsx": figures_book()})
        uid = uids["sheet.xlsx"]
        self.assert_ready(receipt, uid)
        self.assertIn("1 ready to check (sheet.xlsx)", self.summary(receipt))
        self.assertEqual(self.reads(), [], "Spotlight was asked about a workbook")
        record = self.cache(uid)
        self.assertEqual((record["status"], record["reader"], record["text"]), ("ok", "xlsx-cells-1", FIGURES_TEXT))
        code, sheet = self.worksheet("--source", uid)
        self.assertEqual(code, 0, sheet)
        self.assertIn("state unchecked  lines 6", sheet)  # the worksheet lays out the source; the evidence tool reads it
        self.assertIn(f"tropo-evidence.py --as {raf.ACTOR} read {uid} 1 6", sheet)
        self.assertEqual(self.pc().readable_text(self.root, uid, self.entry(uid))[3], ACTUALS_3)
        board = "\n".join(self.board(uid))
        self.assertIn("not yet checked", board)
        self.close(uid)
        self.assertEqual(self.both(uid), ("checked", "checked"))

    def test_a_text_unreadable_workbook_moves_once_a_complete_reading_is_cached(self):
        from lib import governed_path, import_pair
        _receipt, uids = self.route("continue", {"sheet.xlsx": figures_book()})
        uid = uids["sheet.xlsx"]
        (self.root / ".tropo-studio/extract-cache" / f"{uid}.json").unlink()
        sidecar = self.root / self.entry(uid)["source_sidecar"]
        import_pair.patch_pair(sidecar, Path(governed_path.resolve_governed_path(uid, self.root)),
                               {"decision_check": "text-unreadable"})
        self.assertEqual(self.pc().refresh_unreadable(self.root, [uid]), [])
        self.sync()
        self.assertEqual(self.pc().refresh_unreadable(self.root, [uid]), [uid])
        self.assertEqual(self.state(uid), "unchecked")

    def check_route(self, route):
        receipt, uids = self.route(route, {"sheet.xlsx": figures_book()})
        uid = uids["sheet.xlsx"]
        self.assert_ready(receipt, uid)
        self.assertEqual((self.cache(uid)["reader"], self.cache(uid)["text"]), ("xlsx-cells-1", FIGURES_TEXT))
        self.assertEqual(self.reads(), [])

    def test_by_bring(self):
        self.check_route("bring")

    def test_by_activation(self):
        self.check_route("activation")

    def test_a_v1106_labels_record_is_refused_until_a_forced_replacing_sync_reads_the_cells(self):
        _receipt, uids = self.route("continue", {"sheet.xlsx": figures_book()})
        sheet = uids["sheet.xlsx"]
        path = self.root / raf.INBOX / "sheet.xlsx"
        # As v1.106 left it: `unchecked`, with an `ok` record of Spotlight's labels and no version stamp.
        xt().cache_write(self.root, sheet, {
            "uid": sheet, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "source_filename": "sheet.xlsx", "status": "ok", "chars": len(raf.SPOTLIGHT_SHEET),
            "extracted_by": "metis", "text": raf.SPOTLIGHT_SHEET})
        self.assertEqual(self.both(sheet), ("unchecked", "unchecked"))
        with self.assertRaises(ValueError) as raised:
            self.close(sheet)
        self.assertIn("workbook cell values are not read", str(raised.exception))
        for flags in ((), ("--force",)):
            said = self.sync(*flags)
            self.assertNotEqual(self.cache(sheet).get("reader"), "xlsx-cells-1", f"sync {flags} replaced it: {said}")
        said = self.sync("--force", "--replace-legacy")
        record = self.cache(sheet)
        self.assertEqual((record["reader"], record["text"]), ("xlsx-cells-1", FIGURES_TEXT), said)
        self.assertEqual(record["legacy"]["text"], raf.SPOTLIGHT_SHEET, "the old text is not kept")
        code, text = self.worksheet("--source", sheet)
        self.assertEqual(code, 0, text)
        self.assertIn("state unchecked  lines 6", text)
        self.assertEqual(self.pc().readable_text(self.root, sheet, self.entry(sheet))[3], ACTUALS_3)
        self.close(sheet)
        self.assertEqual(self.both(sheet), ("checked", "checked"))

    def bus(self):
        events = self.root / "vault/events"
        return sorted((str(p), p.read_bytes()) for p in events.rglob("*.jsonl")) if events.is_dir() else []

    def unstamped(self, uid, name, text, *, v2):
        path = self.root / raf.INBOX / name
        record = {"uid": uid, "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                  "source_filename": name, "status": "ok", "chars": len(text), "extracted_by": "metis", "text": text}
        if v2:
            record.update(extraction_version=2, text_sha256=hashlib.sha256(text.encode()).hexdigest())
        xt().cache_write(self.root, uid, record)

    def test_an_unstamped_record_is_never_closed_whatever_the_workbook_holds_until_a_forced_replace(self):
        """The architect's ruling on D8 (4333), through the worksheet, the listing, the board, `mark_checked` and
        `decisions checked`; then `sync --force --replace` keeps the old reading under `legacy` and the source is
        ready."""
        from lib import project_decisions
        files = {"clean.xlsx": labels_book(), "hidden.xlsx": HIDDEN, "commented.xlsx": COMMENTED,
                 "charted.xlsx": CHARTED}
        _receipt, uids = self.route("continue", files)
        for v2 in (False, True):
            for name, uid in uids.items():
                self.unstamped(uid, name, "Revenue Cost", v2=v2)
                kind = "slice 2 record" if v2 else "v1.106 record"
                self.assertEqual(self.state(uid), "unchecked" if name in ("clean.xlsx", "hidden.xlsx")
                                 else "text-unreadable", f"{name}: fixture")
                code, sheet = self.worksheet("--source", uid)
                self.assertNotEqual(code, 0, f"{name}, {kind}: {sheet}")
                self.assertIn("predates the cell reader", sheet, f"{name}, {kind}")
                self.assertNotIn(f"checked --source {uid}", sheet)
                _code, listing = self.worksheet("--unchecked")
                mine = [line for line in listing.splitlines() if uid in line]
                self.assertEqual(len(mine), 1, listing)
                self.assertIn("is incomplete", mine[0])
                self.assertNotIn("check it with", mine[0])
                board = [line for line in self.board(uid) if uid in line]
                self.assertEqual(len(board), 1)
                self.assertIn("is incomplete", board[0])
                if self.state(uid) == "unchecked":
                    with self.assertRaises(ValueError, msg=f"{name}, {kind}"):
                        self.close(uid)
                    before = self.bus()
                    result = project_decisions.checked(self.root, raf.PROJECT, sources=[(uid, self.fingerprint(uid))],
                                                       actor=raf.ACTOR, viewer=self.pc()._principal(self.root, raf.ACTOR))
                    self.assertEqual(result["sources"][0]["outcome"], "refused", result)
                    self.assertIn("no receipt was written", result["sources"][0]["said"])
                    self.assertEqual(self.bus(), before, "a receipt was written")
                    self.assertEqual(self.state(uid), "unchecked")
        said = self.sync("--force", "--replace-legacy")
        for name, uid in uids.items():
            record = self.cache(uid)
            self.assertEqual(record.get("reader"), "xlsx-cells-1", said)
            kept = record.get("prior") or []
            self.assertTrue(any(one["text"] == "Revenue Cost" and one["text_sha256"]
                                == hashlib.sha256(b"Revenue Cost").hexdigest() for one in kept),
                            f"{name}: the old reading is not kept: {record.keys()}")
        for name in ("clean.xlsx", "hidden.xlsx"):
            self.close(uids[name])
            self.assertEqual(self.both(uids[name]), ("checked", "checked"))
        self.assertEqual(self.cache(uids["charted.xlsx"])["status"], "incomplete", "a chart is still not read")

    def test_the_offer_is_in_the_listing_the_board_and_continues_closing_note_and_reads_nothing_new(self):
        from lib import project_check
        raf.base.install_tools(self)  # the rendered board reads the Studio's own indexer, as a real Studio has it
        _receipt, uids = self.route("continue", {"one.xlsx": labels_book(), "two.xlsx": labels_book(),
                                                 "stamped.xlsx": labels_book(), "chart.xlsx": CHARTED})
        for name in ("one.xlsx", "two.xlsx"):
            self.unstamped(uids[name], name, "Revenue Cost", v2=False)
        sentence = ("2 spreadsheets (one.xlsx, and two.xlsx) were read before Tropo could read spreadsheet numbers, so "
                    "their figures cannot be checked yet. Tropo cannot tell which folder they came from, so reading them "
                    "again means reading every file it can across the whole Studio, in other projects too. Your files "
                    "are not changed; only Tropo's saved copy of their text is updated. For files that have not "
                    "changed, Tropo keeps the earlier reading too. Anything that quotes text that changes will need "
                    "checking again. May I read the whole Studio again? Yes or no?")
        _code, listing = self.worksheet("--unchecked")
        self.assertIn(sentence, listing.splitlines()[1], listing)
        self.assertEqual(listing.count(project_check.OFFER_MARKER), 1, listing)
        module = xt()
        calls = {"read_cells": 0, "_workbook_gaps": 0}

        def counted(name):
            real = getattr(module, name)

            def wrapper(*args, **kwargs):
                calls[name] += 1
                return real(*args, **kwargs)
            return wrapper
        with mock.patch.object(module, "read_cells", counted("read_cells")), \
                mock.patch.object(module, "_workbook_gaps", counted("_workbook_gaps")):
            board = "\n".join(self.board(*uids.values()))
        self.assertEqual(board.count(project_check.OFFER_MARKER), 1, board)
        self.assertIn(sentence, board)
        self.assertLessEqual(sum(calls.values()), len(uids), f"more workbook reads than sources: {calls}")
        again = self.run_continue()
        closing = [line for line in again.splitlines() if project_check.OFFER_MARKER in line]
        self.assertEqual(len(closing), 1, again)
        self.assertIn(sentence, closing[0])
        # With none left (a forced replacing sync), nothing is said anywhere.
        self.sync("--force", "--replace-legacy")
        _code, listing = self.worksheet("--unchecked")
        self.assertNotIn(project_check.OFFER_MARKER, listing)
        self.assertNotIn(project_check.OFFER_MARKER, "\n".join(self.board(*uids.values())))
        self.assertTrue(project_check)

    def test_a_forced_replace_keeps_a_v1106_records_text_under_legacy(self):
        _receipt, uids = self.route("continue", {"clean.xlsx": labels_book()})
        uid = uids["clean.xlsx"]
        self.unstamped(uid, "clean.xlsx", "Revenue Cost", v2=False)
        self.sync("--force", "--replace-legacy")
        record = self.cache(uid)
        self.assertEqual(record["legacy"]["text"], "Revenue Cost")
        self.assertEqual(record["legacy"]["text_sha256"], hashlib.sha256(b"Revenue Cost").hexdigest())
        self.assertEqual(record["reader"], "xlsx-cells-1")
        self.close(uid)

    def test_a_workbook_with_a_chart_is_filed_named_partial_and_kept_out_of_ready(self):
        data = book([("Actuals", sheet(row(1, c("A1", 8100000))))], extra={"xl/charts/chart1.xml": "<c/>",
                                                                           "xl/media/image1.png": b"png"})
        receipt, uids = self.route("continue", {"chart.xlsx": data})
        uid = uids["chart.xlsx"]
        self.assertEqual(self.state(uid), "text-unreadable", receipt)
        self.assertIn("chart.xlsx is incomplete: not read: 1 chart, 1 picture", self.line_of(receipt, uid))
        self.assertEqual(self.cache(uid)["status"], "incomplete")
        self.assertIn("## Not read: 1 chart, 1 picture", self.cache(uid)["text"])
        mine = [line for line in self.board(uid) if uid in line]
        self.assertEqual(len(mine), 1)
        self.assertIn("is incomplete: not read: 1 chart, 1 picture", mine[0])
        self.assertIsNone(self.pc().readable_text(self.root, uid, self.entry(uid)))


# ==================================================================================================================== #
# The critical integration: the real evidence tool and the real proposal path (the decision-list fixture)             #
# ==================================================================================================================== #

import test_project_decision_list_f0152774be54 as dl  # noqa: E402


class CitingAWorkbook(dl._Step3):
    def file_workbook(self, name, data):
        source = self.root / "notes" / name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(data)
        self.ok(self.s.project("bring", dl.PROJECT, "--named", f"notes/{name}"))
        companion = self.root / "projects/spring workshop/01-inbox/.tropo-studio" / f"{name}.tropo.md"
        uid = str(dl._front(companion)["uid"])
        return uid, self.root / self.entry(uid)["original_path"]

    def evidence(self, *args):
        done = subprocess.run([sys.executable, "-B", str(self.s.tools / "tropo-evidence.py"), "--as", dl.ACTOR_UID,
                               *args, "--json"], cwd=self.root, capture_output=True, text=True, env=self.s.env(),
                              timeout=300)
        return json.loads(done.stdout or "{}")

    def sync(self, *flags):
        done = subprocess.run([sys.executable, "-B", str(self.s.tools / "tropo-extract-text.py"), "sync", *flags],
                              cwd=self.root, capture_output=True, text=True, env=self.s.env(), timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def test_read_and_cite_return_the_sheet_row_and_value_and_an_old_token_is_refused_after_re_extraction(self):
        listed = self.three()
        uid, path = self.file_workbook("sheet.xlsx", figures_book())
        read = self.evidence("read", uid, "1")
        self.assertTrue(read.get("ok"), read)
        self.assertEqual(read["source_kind"], "extracted-text")
        self.assertEqual(read["lines"][3], {"line": 4, "text": ACTUALS_3})
        cite = self.evidence("cite", uid, "4", "4", "--lines")
        self.assertTrue(cite.get("ok"), cite)
        self.assertEqual(cite["lines"], [{"line": 4, "text": ACTUALS_3}])
        self.assertEqual(cite["slice_sha256"], hashlib.sha256(ACTUALS_3.encode()).hexdigest())
        token = self.evidence("read", uid, "4", "1")["token"]
        self.assertTrue(self.evidence("cite", uid, "4", "4", "--token", token).get("ok"), "control: the token holds")
        # The workbook's content changes: the old extraction is stale, a re-extraction reads the new figure, and the
        # old token is refused by name.
        path.write_bytes(book(
            [("Actuals", sheet(row(1, c("A1", 0, t="s"), c("B1", 8100000)), row(2, c("A2", 1, t="s"), c("B2", 6300000)),
                               row(3, c("A3", 3, t="s"), c("B3", 1700000, f="B1-B2-100000")))),
             ("Plan", sheet(row(1, c("A1", 2, t="s"), c("B1", 9400000))))],
            strings=["Revenue", "Cost", "Plan revenue", "Margin"]))
        self.assertEqual(self.evidence("cite", uid, "4", "4").get("refusal"), "extraction-unavailable")
        self.sync()
        refused = self.evidence("cite", uid, "4", "4", "--token", token)
        self.assertEqual(refused.get("refusal"), "source-changed", refused)
        self.assertIn("1700000", self.evidence("read", uid, "4", "1")["lines"][0]["text"])
        # A decision proposal citing a workbook line is refused exactly as before: extracted text is not cited there.
        before = self.written()
        proposal = self.propose(uid, first=4, last=4)
        self.assertNotEqual(proposal.returncode, 0, proposal.stdout)
        self.assertIn(f"lines 4-4 of {uid} are not lines of a Markdown or text original, so they cannot be cited in "
                      "a proposal. Nothing was written.", proposal.stdout + proposal.stderr)
        self.assertEqual(self.written(), before)
        self.assertTrue(listed)

    def test_an_old_token_is_refused_after_a_forced_replacing_sync_changes_the_text(self):
        uid, _path = self.file_workbook("labels.xlsx", labels_book())
        module = xt()
        legacy = "Revenue Cost"
        record = module.cache_read(self.root, uid)
        module.cache_write(self.root, uid, {"uid": uid, "content_sha256": record["content_sha256"],
                                            "source_filename": "labels.xlsx", "status": "ok", "chars": len(legacy),
                                            "extracted_by": "metis", "text": legacy})
        read = self.evidence("read", uid, "1")
        self.assertEqual(read.get("lines"), [{"line": 1, "text": legacy}], read)
        token = read["token"]
        self.sync()
        self.assertEqual(self.evidence("cite", uid, "1", "1", "--token", token).get("ok"), True,
                         "an ordinary sync rewrote a legacy record")
        self.sync("--force", "--replace-legacy")
        refused = self.evidence("cite", uid, "1", "1", "--token", token)
        self.assertEqual(refused.get("refusal"), "source-changed", refused)
        fresh = self.evidence("read", uid, "1")
        self.assertEqual([entry["text"] for entry in fresh["lines"]],
                         ["## Sheet 1: Actuals", "Actuals!1: A1=Revenue", "Actuals!2: A2=Cost"])

    def test_a_figure_beyond_the_evidence_tools_line_width_survives_and_its_slice_hash_covers_it(self):
        letters = xt()._column_letters

        def wide(figure):
            cells = [c(f"{letters(i)}7", f"label number {i}", t="inlineStr") for i in range(1, 300)]
            cells.append(c(f"{letters(300)}7", figure))
            return book([("Actuals", sheet(row(7, *cells)))])
        uid, path = self.file_workbook("wide.xlsx", wide("987654321.125"))
        read = self.evidence("read", uid, "1", "65")
        self.assertTrue(read.get("ok"), read)
        lines = [entry["text"] for entry in read["lines"]]
        last = len(lines)
        self.assertTrue(lines[-1].endswith(f"{letters(300)}7=987654321.125"), lines[-1])
        self.assertTrue(all(len(line) <= 1400 for line in lines))
        cite = self.evidence("cite", uid, str(last), str(last), "--lines")
        self.assertIn("987654321.125", cite["lines"][0]["text"])
        self.assertEqual(cite["slice_sha256"], hashlib.sha256(lines[-1].encode()).hexdigest(),
                         "the slice hash does not cover the whole line")
        token = self.evidence("read", uid, str(last), "1")["token"]
        path.write_bytes(wide("987654321.126"))
        self.sync()
        self.assertEqual(self.evidence("cite", uid, str(last), str(last), "--token", token).get("refusal"),
                         "source-changed")


if __name__ == "__main__":
    unittest.main()
