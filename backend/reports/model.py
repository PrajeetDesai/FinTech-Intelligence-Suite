"""One description of a report, which the CSV, Excel and PDF writers all understand."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

SYNTHETIC_NOTICE = "Specimen: synthetic data made for demonstration. It does not describe real people, accounts or banks."
UPLOAD_NOTICE = "Based on a file supplied by the user, who confirmed that it holds synthetic or anonymised data."


@dataclass
class Column:
    key: str
    label: str
    kind: str = "text"  # text | int | money | percent | score | number | date | datetime
    width: float = 1.0  # relative width in the PDF


@dataclass
class Table:
    title: str
    columns: list[Column]
    rows: pd.DataFrame
    note: str = ""
    pdf_rows: int = 20  # longer tables are cut in the PDF, which then points to the Excel file
    in_pdf: bool = True
    in_excel: bool = True
    sheet: str = ""  # a shorter name for the Excel sheet


@dataclass
class Metrics:
    items: list[tuple[str, str, str]]  # label, value, small note
    title: str = ""


@dataclass
class Text:
    title: str
    paragraphs: list[str] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)


@dataclass
class Bars:
    title: str
    items: list[tuple[str, float, str]]  # label, length, value as text
    note: str = ""


@dataclass
class Lines:
    title: str
    labels: list[pd.Timestamp]
    series: list[tuple[str, list[float | None]]]
    kind: str = "int"  # int | percent | money
    note: str = ""


@dataclass
class Network:
    title: str
    nodes: list[dict[str, Any]]  # id, band, focus
    links: list[dict[str, Any]]  # source, target, total, marked
    note: str = ""


Section = Table | Metrics | Text | Bars | Lines | Network


@dataclass
class Report:
    module: str
    kind: str
    title: str
    subtitle: str
    facts: list[tuple[str, str]]  # what the report covers: dataset, period, filters
    synthetic: bool
    sections: list[Section]
    notice: str = ""  # project-specific warning, shown at the top
    params: dict[str, Any] = field(default_factory=dict)
    dataset_id: int | None = None

    @property
    def tables(self) -> list[Table]:
        return [section for section in self.sections if isinstance(section, Table)]

    @property
    def origin_notice(self) -> str:
        return SYNTHETIC_NOTICE if self.synthetic else UPLOAD_NOTICE
