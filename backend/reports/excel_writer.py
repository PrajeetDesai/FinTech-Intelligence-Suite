"""Excel export: a cover sheet with the key figures, then one filterable sheet per table."""
from __future__ import annotations

import io
import re
import textwrap
import zipfile
from collections.abc import Iterator
from math import isfinite
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from backend.reports.csv_writer import safe_cell
from backend.reports.model import Bars, Metrics, Report, Table, Text

_FORMATS = {"int": "#,##0", "money": "[$₹-4009]#,##,##0.00", "percent": "0.0%", "score": "0.0", "number": "#,##0.00",
            "date": "dd mmm yyyy", "datetime": "dd mmm yyyy hh:mm:ss"}
_WIDTHS = {"int": 13, "money": 18, "percent": 12, "score": 11, "number": 14, "date": 14, "datetime": 21}
_INK = {"upi": "9A5200", "aml": "3B4FA3", "recon": "086860"}  # the light colours of the pages, dark enough for white words


def write(report: Report, path: Path) -> None:
    book = Workbook(write_only=True)
    _cover(book, report)
    used = {"summary", "history"}  # Excel keeps the name "History" for itself
    tables = {}
    for table in report.tables:
        if table.in_excel:
            styles = _table_sheet(book, table, _sheet_name(table.sheet or table.title, used), _INK[report.module])
            tables[f"xl/worksheets/sheet{len(book.worksheets)}.xml"] = (table, styles)
    draft = io.BytesIO()
    book.save(draft)
    _add_rows(draft, path, tables)


def _sheet_name(title: str, used: set[str]) -> str:
    """Excel allows 31 characters, no []:*?/\\, and ignores capitals when it compares names."""
    clean = re.sub(r"[\[\]:*?/\\\x00-\x1f]", " ", title).strip(" '") or "Data"

    def fit(width: int) -> str:
        return textwrap.shorten(clean, width, placeholder="").rstrip(" ,'") or clean[:width]  # ends at a whole word

    name, number = fit(31), 2
    while name.lower() in used:
        name, number = f"{fit(27)} {number}", number + 1
    used.add(name.lower())
    return name


def _cover(book: Workbook, report: Report) -> None:
    sheet = book.create_sheet("Summary")
    sheet.column_dimensions["A"].width = 34
    sheet.column_dimensions["B"].width = 26
    sheet.column_dimensions["C"].width = 60

    def line(*values: Any, bold: bool = False, size: int = 11, colour: str = "1E181D") -> None:
        cells = []
        for value in values:
            cell = WriteOnlyCell(sheet, value=safe_cell(value))
            cell.font = Font(bold=bold, size=size, color=colour)
            cell.alignment = Alignment(vertical="top", wrap_text=len(values) > 1)
            cells.append(cell)
        sheet.append(cells)

    line(report.title, bold=True, size=16, colour=_INK[report.module])
    line(report.subtitle)
    line(report.origin_notice, bold=True, colour="A3261F")
    if report.notice:
        line(report.notice, bold=True, colour="A3261F")
    line("")
    for label, value in report.facts:
        line(label, value)
    for section in report.sections:
        if isinstance(section, Metrics):
            line("")
            line(section.title or "Key figures", bold=True, size=13)
            for label, value, note in section.items:
                line(label, value, note)
        elif isinstance(section, Text):
            line("")
            line(section.title, bold=True, size=13)
            for text in (*section.paragraphs, *section.bullets):
                line(text)
        elif isinstance(section, Bars):
            line("")
            line(section.title, bold=True, size=13)
            for label, _, value in section.items:
                line(label, value)


def _table_sheet(book: Workbook, table: Table, name: str, ink: str) -> list[int]:
    """Create the sheet with its column names. Returns the style number of every column for its rows."""
    sheet = book.create_sheet(name)
    sheet.freeze_panes = "A2"
    for index, column in enumerate(table.columns, start=1):
        width = _WIDTHS.get(column.kind)
        if width is None:
            longest = table.rows[column.key].head(200).astype(str).str.len().max() if len(table.rows) else 0
            width = min(70, max(12, len(column.label) + 3, int(longest or 0) + 2))
        sheet.column_dimensions[get_column_letter(index)].width = max(width, len(column.label) + 3)
    if len(table.rows):
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(table.columns))}{len(table.rows) + 1}"

    head, styles = [], []
    for column in table.columns:
        cell = WriteOnlyCell(sheet, value=column.label)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=ink)
        head.append(cell)
        model = WriteOnlyCell(sheet)
        if column.kind != "text":
            model.number_format = _FORMATS[column.kind]
        styles.append(model.style_id)
    sheet.append(head)
    return styles


def _add_rows(draft: io.BytesIO, path: Path, tables: dict[str, tuple[Table, list[int]]]) -> None:
    """Copy the workbook and write the table rows straight into its sheets.

    openpyxl builds an object for every cell, which takes more than a minute for 100,000 payments.
    """
    with zipfile.ZipFile(draft) as source, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as target:
        for item in source.infolist():
            content = source.read(item)
            if item.filename not in tables:
                target.writestr(item.filename, content)
                continue
            top, end, bottom = content.partition(b"</sheetData>")
            with target.open(item.filename, "w") as sheet:
                sheet.write(top)
                for block in _row_blocks(*tables[item.filename]):
                    sheet.write(block.encode())
                sheet.write(end + bottom)


def _row_blocks(table: Table, styles: list[int], size: int = 4_000) -> Iterator[str]:
    letters = [get_column_letter(index) for index in range(1, len(table.columns) + 1)]
    for start in range(0, len(table.rows), size):
        part = table.rows.iloc[start:start + size]
        lines = range(start + 2, start + 2 + len(part))  # line 1 holds the column names
        columns = [_cells(part[column.key], column.kind, letter, style, lines)
                   for column, letter, style in zip(table.columns, letters, styles, strict=True)]
        yield "".join(f'<row r="{line}">{"".join(cells)}</row>' for line, *cells in zip(lines, *columns, strict=True))


def _cells(series: pd.Series, kind: str, letter: str, style: int, lines: range) -> list[str]:
    """One column as cells. Empty values become no cell at all."""
    if kind == "text":
        words = ["" if value is None or value is pd.NaT or (isinstance(value, float) and pd.isna(value)) else str(value) for value in series]
        safe = {word: escape(str(safe_cell(word))) for word in set(words)}
        return [f'<c r="{letter}{line}" t="inlineStr"><is><t xml:space="preserve">{safe[word]}</t></is></c>' if word else ""
                for line, word in zip(lines, words, strict=True)]
    if kind in ("date", "datetime"):  # a workbook counts the days since the end of 1899
        numbers = (pd.to_datetime(series) - pd.Timestamp("1899-12-30")) / pd.Timedelta("1D")
    else:
        numbers = pd.to_numeric(series.astype(object)).astype(float)
    return [f'<c r="{letter}{line}" s="{style}"><v>{int(value) if value.is_integer() else value!r}</v></c>' if isfinite(value) else ""
            for line, value in zip(lines, numbers.tolist(), strict=True)]

