"""Safe reading of uploaded CSV and Excel files into text-only DataFrames."""
from __future__ import annotations

import csv
import io
import re
import warnings
import zipfile
import zlib
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import pandas as pd
from openpyxl.utils import column_index_from_string
from python_calamine import CalamineError, SheetTypeEnum

from backend.errors import AppError

CSV_SUFFIXES = {".csv", ".tsv", ".txt"}
EXCEL_SUFFIXES = {".xlsx", ".xlsm"}
_MAX_UNPACKED_BYTES = 400 * 1024 * 1024
_HEADER_SEARCH = 60  # rows looked at to find where the table starts
_SHEETS_SEARCHED = 12
_MAX_COLUMNS = 300
_MAX_CELLS = 12_000_000  # the reader keeps room for every cell of the used area, empty or not
_FILLED_CELL = re.compile(rb"""<(?:\w+:)?c\s(?:[^<>]*?\s)?r=["']([A-Z]{1,3})(\d{1,7})["'][^<>]*(?<!/)>""")
_TWO_LETTERS = re.compile(rb"""\sr=["'][A-Z]{2}""")


def check_filename(filename: str) -> str:
    """Return the lower-case suffix, or explain which files are accepted."""
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".xls":
        raise AppError("Old .xls workbooks are not supported. Save the file as .xlsx or .csv and try again.")
    if suffix not in CSV_SUFFIXES | EXCEL_SUFFIXES:
        raise AppError("Choose a .csv, .tsv or .xlsx file.")
    return suffix


def safe_display_name(filename: str) -> str:
    """Drop any folder part and characters that could cause trouble in a header or path."""
    name = re.split(r"[\\/]", filename or "file")[-1]
    return re.sub(r"[^\w .()&+-]", "_", name).strip()[:150] or "file"


def sheet_names(path: Path) -> list[str]:
    if path.suffix.lower() not in EXCEL_SUFFIXES:
        return []
    _check_workbook(path)
    with _workbook(path) as book:
        return _table_sheets(book)


def _table_sheets(book: pd.ExcelFile) -> list[str]:
    """Leaves out sheets that only hold a chart."""
    return [sheet.name for sheet in book.book.sheets_metadata if sheet.typ == SheetTypeEnum.WorkSheet]


@contextmanager
def _workbook(path: Path) -> Iterator[pd.ExcelFile]:
    try:
        with pd.ExcelFile(path, engine="calamine") as book:  # about ten times as fast as openpyxl
            yield book
    except CalamineError as error:
        raise AppError("The workbook could not be opened. It may be damaged or protected by a password. "
                       "Open it in Excel, save it again and retry.") from error


def best_sheet(path: Path, fit: Callable[[pd.DataFrame], float]) -> str | None:
    """A workbook may open on a cover page, so take the sheet that fits best. The first one wins a tie."""
    best, highest = None, -1.0
    with _workbook(path) as book:
        for sheet in _table_sheets(book)[:_SHEETS_SEARCHED]:
            try:
                score = fit(_tidy(_read_sheet(book, sheet, _HEADER_SEARCH)[0]))
            except (AppError, ValueError):  # an empty sheet or a page of notes
                continue
            if score > highest:
                best, highest = sheet, score
    return best


def read_table(path: Path, sheet: str | None = None, max_rows: int | None = None) -> pd.DataFrame:
    """Read everything as text. Types are decided later, by the mapped field.

    The index plus two is the row number in the file. ``frame.attrs`` holds "header_row", the row with
    the column names, and "skipped_lines", the number of lines that did not fit and were left out.
    """
    skipped = 0
    try:
        if path.suffix.lower() in EXCEL_SUFFIXES:
            _check_workbook(path)
            with _workbook(path) as book:
                frame, start = _read_sheet(book, sheet or 0, max_rows)
        else:
            lines = _decode(path).split("\n")
            separator, start = _csv_layout(lines[:_HEADER_SEARCH], "\t" if path.suffix.lower() == ".tsv" else ",;\t|")
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", pd.errors.ParserWarning)
                # Blank lines are read and dropped later, so that row numbers stay true to the file.
                frame = pd.read_csv(io.StringIO("\n".join(lines[start:])), sep=separator, dtype=str, keep_default_na=False,
                                    nrows=max_rows, skip_blank_lines=False, on_bad_lines="warn")
            skipped = sum(str(item.message).count("Skipping line") for item in caught)
    except AppError:
        raise
    except pd.errors.EmptyDataError as error:
        raise AppError("The file is empty.") from error
    except (ValueError, KeyError, OSError, zipfile.BadZipFile, csv.Error, pd.errors.ParserError) as error:
        raise AppError(f"The file could not be read: {error}") from error
    frame.index = frame.index + start
    frame = _tidy(frame)
    frame.attrs.update(skipped_lines=skipped, header_row=start + 1)
    return frame


def _read_sheet(book: pd.ExcelFile, sheet: str | int, max_rows: int | None) -> tuple[pd.DataFrame, int]:
    """The table with its column names, and the position of the row that holds them."""
    limit = None if max_rows is None else _HEADER_SEARCH + 1 + max_rows
    whole = book.parse(sheet, header=None, dtype=object, nrows=limit)  # once, because opening a large sheet takes seconds
    if whole.empty:
        raise AppError("The sheet is empty.")
    top = [["" if pd.isna(value) else str(value) for value in row] for row in whole.head(_HEADER_SEARCH).itertuples(index=False)]
    start = _header_row(top) or 0
    frame = whole.iloc[start + 1 :].head(max_rows) if max_rows is not None else whole.iloc[start + 1 :]
    frame.columns = _unique(top[start])
    return frame.reset_index(drop=True), start


def _unique(names: list[str]) -> list[str]:
    """Name repeated columns the way pandas does for CSV files: Account, Account.1"""
    seen: Counter[str] = Counter()
    result = []
    for position, name in enumerate(names):
        name = name.strip() or f"Unnamed: {position}"
        result.append(f"{name}.{seen[name]}" if seen[name] else name)
        seen[name] += 1
    return result


def _header_row(rows: list[list[str]]) -> int | None:
    """Statements often open with some lines about the account. The column names are the first row
    that is made of words and is about as full as the rows further down."""
    lower = rows[len(rows) // 2 :]
    filled = Counter(position for row in lower for position, cell in enumerate(row) if cell.strip())
    # One row seldom fills every column, for example when money in and money out are separate.
    used = sum(count >= 0.2 * len(lower) for count in filled.values())
    enough = max(2, 0.8 * used)
    named = (sum(any(letter.isalpha() for letter in cell) for cell in row) for row in rows)
    return next((position for position, count in enumerate(named) if count >= enough), None)


def _csv_layout(top: list[str], separators: str) -> tuple[str, int]:
    """Return the separator and the position of the column names."""
    options = []
    for order, separator in enumerate(separators):
        rows = list(csv.reader(top, delimiter=separator))
        start = _header_row(rows)
        if start is not None:
            options.append((start, -len(rows[start]), order))
    if options:  # the separator that finds column names earliest, then the one that finds the most
        start, _, order = min(options)
        return separators[order], start
    return separators[0], next((position for position, line in enumerate(top) if line.strip()), len(top))


def _decode(path: Path) -> str:
    raw = path.read_bytes()
    if b"\x00" in raw[:4096] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise AppError("This does not look like a text file. Export it as CSV or upload the .xlsx version.")
    for encoding in ("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            continue
    raise AppError("The text of this file could not be read. Save it as UTF-8 and try again.")


def _check_workbook(path: Path) -> None:
    state = path.stat()
    _check_size(path, state.st_mtime_ns, state.st_size)


@lru_cache(maxsize=32)  # a saved upload does not change, so one look is enough
def _check_size(path: Path, _changed: int, _size: int) -> None:
    """Refuse a workbook that would unpack to an unreasonable size."""
    try:
        with zipfile.ZipFile(path) as archive:
            if sum(item.file_size for item in archive.infolist()) > _MAX_UNPACKED_BYTES:
                raise AppError("This workbook is too large once unpacked. Split it or export it as CSV.")
            for item in archive.infolist():
                if item.filename.startswith("xl/worksheets/") and item.filename.endswith(".xml"):
                    _check_used_area(archive, item)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as error:
        raise AppError("The file is not a valid .xlsx workbook.") from error


def _check_used_area(archive: zipfile.ZipFile, item: zipfile.ZipInfo) -> None:
    """One value far away from the table would make the used area, and with it the memory needed, enormous."""
    last_row, wide = 0, set()
    for block in _blocks(archive, item):
        for part in (block[-50_000:], block):  # rows are in order, so the last cell is nearly always near the end
            if cells := _FILLED_CELL.findall(part):
                last_row = max(last_row, int(cells[-1][1]))
                break
        if _TWO_LETTERS.search(block):
            wide.update(letters for letters, _ in _FILLED_CELL.findall(block))
    if not wide and last_row * 26 > _MAX_CELLS:  # columns A to Z only: now the exact width matters
        wide.update(letters for block in _blocks(archive, item) for letters, _ in _FILLED_CELL.findall(block))
    column = max(wide, key=lambda letters: (len(letters), letters), default=b"Z").decode()
    if column_index_from_string(column) * last_row > _MAX_CELLS:
        raise AppError(f"A sheet of this workbook is used as far as column {column} and row {last_row:,}. "
                       "Delete everything outside the table, or save the table as CSV.")


def _blocks(archive: zipfile.ZipFile, item: zipfile.ZipInfo) -> Iterator[bytes]:
    """The parts of a file inside the workbook. They overlap a little, so that no cell is cut in two."""
    block = b""
    with archive.open(item) as source:
        while more := source.read(4 * 1024 * 1024):
            block = block[-300:] + more
            yield block


def _is_blank(column: pd.Series) -> pd.Series:
    return column.isna() | column.eq("")


def _tidy(frame: pd.DataFrame) -> pd.DataFrame:
    """Drop empty rows and columns and give every column a unique name. The index keeps the row numbers."""
    if frame.shape[1] > _MAX_COLUMNS:
        raise AppError(f"The file has {frame.shape[1]:,} columns. At most {_MAX_COLUMNS} can be read, so remove the ones you do not need.")
    blank_rows = pd.Series(True, index=frame.index)
    for position in range(frame.shape[1]):  # stops early: only a few rows stay candidates
        if not blank_rows.any():
            break
        blank_rows &= _is_blank(frame.iloc[:, position])
    frame = frame[~blank_rows]
    if frame.empty and frame.shape[1] > 1:
        raise AppError("The file has column names but no rows.")
    nameless = [str(name).strip() == "" or str(name).startswith("Unnamed:") for name in frame.columns]
    frame = frame.loc[:, [not (no_name and _is_blank(frame.iloc[:, position]).all())
                          for position, no_name in enumerate(nameless)]]
    seen: dict[str, int] = {}
    names = []
    for index, column in enumerate(frame.columns):
        name = re.sub(r"\s+", " ", str(column)).strip()
        if not name or name.lower().startswith("unnamed:"):
            name = f"Column {index + 1}"
        seen[name] = seen.get(name, 0) + 1
        names.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    frame.columns = names
    if frame.shape[1] < 2:
        raise AppError("Only one column was found. The file needs a row with the column names, separated into columns.")
    return frame
