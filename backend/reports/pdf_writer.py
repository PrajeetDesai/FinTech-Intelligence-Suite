"""PDF export drawn with fpdf2: the horizon and the ruler of the pages, then key figures, charts, tables and a network diagram."""
from __future__ import annotations

import io
import math
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from fpdf import FPDF
from fpdf.enums import TableBordersLayout, XPos, YPos
from fpdf.fonts import FontFace
from PIL import Image, ImageChops, ImageDraw, ImageFont

from backend.config import APP_NAME, MODULE_TITLES
from backend.formatting import rupees, rupees_short
from backend.reports.model import Bars, Column, Lines, Metrics, Network, Report, Section, Table, Text

FONTS = Path(__file__).resolve().parent / "fonts"
PICTURES = Path(__file__).resolve().parent / "art"
INK = {"upi": (51, 124, 217), "aml": (59, 79, 163), "recon": (8, 104, 96)}
SECOND = (148, 65, 0)
TEXT, MUTED, HAIRLINE, PALE = (30, 24, 29), (88, 80, 90), (221, 218, 220), (241, 240, 238)
STAMP, RULE = (163, 38, 31), (150, 143, 149)
BANDS = {"urgent": (217, 54, 54), "high": (238, 122, 69), "medium": (242, 174, 27), "low": (152, 144, 153)}
MARGIN, WIDTH = 16.0, 178.0
HORIZON = 45.0  # millimetres from the top of the first page to the line on which the title stands


class _Document(FPDF):
    def __init__(self, report: Report) -> None:
        super().__init__(format="A4")
        self.report = report
        self.ink = INK[report.module]
        self.add_font("anek", "", FONTS / "AnekLatin-Regular.ttf")
        self.add_font("anek", "B", FONTS / "AnekLatin-Bold.ttf")
        self.add_font("title", "", FONTS / "AnekLatin-Title.ttf")
        self.set_margins(MARGIN, 18, MARGIN)
        self.c_margin = 0  # words begin exactly where the ruler begins
        self.set_auto_page_break(True, margin=18)
        self.set_title(report.title)
        self.set_creator(APP_NAME)

    def header(self) -> None:
        if self.report.synthetic:
            self._watermark()
        if self.page_no() == 1:
            return
        self.set_font("anek", "", 8.5)
        self.set_text_color(*MUTED)
        self.set_xy(MARGIN, 9)
        self.cell(WIDTH, 5, f"{MODULE_TITLES[self.report.module]}: {self.report.title}")
        self.set_draw_color(*HAIRLINE)
        self.set_line_width(0.2)
        self.line(MARGIN, 15, MARGIN + WIDTH, 15)
        self.set_y(20)

    def footer(self) -> None:
        self.set_y(-13)
        self.set_font("anek", "", 8)
        self.set_text_color(*MUTED)
        origin = "Specimen: synthetic data" if self.report.synthetic else "User-supplied data"
        self.cell(WIDTH / 2, 5, f"{APP_NAME}. {origin}")
        self.cell(WIDTH / 2, 5, f"Page {self.page_no()} of {{nb}}", align="R")

    def _watermark(self) -> None:
        """One word across every page with synthetic data, light enough to read through."""
        with self.local_context(fill_opacity=0.055, text_color=STAMP), self.rotation(38, 105, 150):
            self.set_font("anek", "B", 118)
            self.text(105 - self.get_string_width("SPECIMEN") / 2, 165, "SPECIMEN")

    def room(self, height: float) -> None:
        """Start a new page unless ``height`` millimetres are left on this one."""
        if self.get_y() + height > self.h - 18:
            self.add_page()

    def ruler(self) -> None:
        """The graduated edge at the top of every part, with a mark for every two millimetres."""
        y = self.get_y()
        self.set_draw_color(*RULE)
        self.set_line_width(0.2)
        self.line(MARGIN, y, MARGIN + WIDTH, y)
        for mark in range(int(WIDTH / 2) + 1):
            self.line(MARGIN + 2 * mark, y, MARGIN + 2 * mark, y + (1.0 if mark % 5 else 2.1))
        self.set_y(y + 4.6)

    def heading(self, text: str) -> None:
        self.room(30)
        if self.get_y() > 21:  # not at the top of a page
            self.ln(6)
        self.ruler()
        self.set_font("title", "", 16)
        self.set_text_color(*TEXT)
        self.multi_cell(WIDTH, 6.5, text, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1.6)

    def paragraph(self, text: str, size: float = 10, colour: tuple[int, int, int] = TEXT, bold: bool = False,
                  width: float = WIDTH) -> None:
        self.set_font("anek", "B" if bold else "", size)
        self.set_text_color(*colour)
        self.multi_cell(width, size * 0.52, text, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    def fit(self, text: str, width: float) -> str:
        """Shorten text that would run into its neighbour."""
        if self.get_string_width(text) <= width:
            return text
        while text and self.get_string_width(text + "…") > width:
            text = text[:-1]
        return text.rstrip() + "…"


def write(report: Report, path: Path) -> None:
    pdf = _Document(report)
    pdf.add_page()
    _title_block(pdf, report)
    for section in report.sections:
        _DRAW[type(section)](pdf, section)
    pdf.output(str(path))


def _title_block(pdf: _Document, report: Report) -> None:
    title, size = report.title.upper(), 46.0
    pdf.set_font("title", "", size)
    while pdf.get_string_width(title) > 103 and size > 20:
        size -= 0.5
        pdf.set_font("title", "", size)
    title = pdf.fit(title, WIDTH)
    pdf.image(_sky(report.module, title, size), 0, 0, pdf.w)
    pdf.set_text_color(*TEXT)
    pdf.text(MARGIN, HORIZON, title)
    pdf.set_xy(MARGIN, 10)
    pdf.paragraph(MODULE_TITLES[report.module], 10.5, bold=True)
    pdf.paragraph(report.subtitle, 10.5, width=108)

    top = HORIZON + 13
    pdf.set_font("anek", "B", 9)
    label, colour = ("Synthetic data", STAMP) if report.synthetic else ("User-supplied data", MUTED)
    width = pdf.get_string_width(label) + 5
    pdf.set_draw_color(*colour)
    pdf.set_text_color(*colour)
    pdf.set_line_width(0.4)
    pdf.rect(MARGIN, top, width, 5.8)
    pdf.set_xy(MARGIN, top)
    pdf.cell(width, 5.8, label, align="C")
    pdf.set_font("anek", "", 9.5)
    pdf.set_text_color(*TEXT)
    pdf.set_xy(MARGIN + width + 3, top)
    pdf.cell(100, 5.8, f"Created {datetime.now().astimezone():%d %b %Y, %H:%M (UTC%:z)}")
    pdf.set_xy(MARGIN, top + 10)
    for label, value in report.facts:
        pdf.set_text_color(*MUTED)
        pdf.cell(34, 5.2, label)
        pdf.set_text_color(*TEXT)
        pdf.multi_cell(WIDTH - 34, 5.2, value, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)
    _notice(pdf, report.origin_notice)
    if report.notice:
        _notice(pdf, report.notice)


def _sky(module: str, title: str, size: float) -> io.BytesIO:
    """The picture at the head. The title throws a shadow on the ground, away from where the sun or the moon stands right now."""
    picture = Image.open(PICTURES / f"{module}.jpg")
    dots = picture.width / 210  # per millimetre
    font = ImageFont.truetype(FONTS / "AnekLatin-Title.ttf", size * 25.4 / 72 * dots)
    now = datetime.now()
    along = ((now.hour + now.minute / 60 + 18) % 12) / 12 * math.pi  # the way from one horizon to the other
    lean, reach = math.tan(math.radians(42 * math.cos(along))), 0.86 * (0.95 - 0.5 * math.sin(along))
    high = -math.floor(font.getbbox(title, anchor="ls")[1])
    letters = Image.new("L", (picture.width, high), 0)
    ImageDraw.Draw(letters).text((MARGIN * dots, high), title, fill=255, font=font, anchor="ls")
    shadow = letters.transform((picture.width, round(high * reach)), Image.Transform.AFFINE,
                               (1, -lean, 0, 0, -1 / reach, high), Image.Resampling.BILINEAR)
    fading = Image.linear_gradient("L").transpose(Image.Transpose.FLIP_TOP_BOTTOM).resize(shadow.size)
    strength = ImageChops.multiply(shadow, fading).point(lambda value: round(value * 0.4))
    picture.paste((42, 20, 32), (0, round(HORIZON * dots)), strength)
    file = io.BytesIO()
    picture.save(file, "JPEG", quality=88, subsampling=0)
    return file


def _notice(pdf: _Document, text: str) -> None:
    """A sign and the words beside it."""
    top = pdf.get_y()
    pdf.set_draw_color(*STAMP)
    pdf.set_text_color(*STAMP)
    pdf.set_line_width(0.45)
    pdf.ellipse(MARGIN + 0.3, top + 0.2, 4.6, 4.6)
    pdf.set_font("anek", "B", 9.5)
    pdf.set_xy(MARGIN + 0.3, top + 0.35)
    pdf.cell(4.6, 4.6, "!", align="C")
    pdf.set_font("anek", "", 9.5)
    pdf.set_text_color(*TEXT)
    pdf.set_xy(MARGIN + 7.5, top)
    pdf.multi_cell(WIDTH - 7.5, 5, text, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1.8)


def _metrics(pdf: _Document, section: Metrics) -> None:
    if section.title:
        pdf.heading(section.title)
    else:
        pdf.ln(4)
    per_row, gap = 4, 4.0
    width = (WIDTH - gap * (per_row - 1)) / per_row
    for start in range(0, len(section.items), per_row):
        pdf.room(24)
        ground = pdf.get_y() + 9.8  # the figures of a row stand on one line, with room for the foot of a comma
        for index, (label, value, note) in enumerate(section.items[start : start + per_row]):
            left, size = MARGIN + index * (width + gap), 23.0
            pdf.set_font("title", "", size)
            while pdf.get_string_width(value) > width and size > 9:
                size -= 0.5
                pdf.set_font("title", "", size)
            pdf.set_text_color(*TEXT)
            pdf.text(left, ground - 1.7, value)
            pdf.set_xy(left, ground + 1.3)
            pdf.set_font("anek", "B", 9)
            pdf.cell(width, 4.4, pdf.fit(label, width))
            pdf.set_xy(left, ground + 5.6)
            pdf.set_font("anek", "", 8)
            pdf.set_text_color(*MUTED)
            pdf.cell(width, 4, pdf.fit(note, width))
        pdf.set_draw_color(*TEXT)
        pdf.set_line_width(0.3)
        pdf.line(MARGIN, ground, MARGIN + WIDTH, ground)
        pdf.set_xy(MARGIN, ground + 11.5)


def _text(pdf: _Document, section: Text) -> None:
    pdf.heading(section.title)
    for text in section.paragraphs:
        pdf.paragraph(text)
        pdf.ln(1.5)
    for text in section.bullets:
        pdf.room(8)
        top = pdf.get_y()
        pdf.set_fill_color(*pdf.ink)
        pdf.ellipse(MARGIN + 1, top + 1.9, 1.4, 1.4, style="F")
        pdf.set_xy(MARGIN + 5, top)
        pdf.set_font("anek", "", 10)
        pdf.set_text_color(*TEXT)
        pdf.multi_cell(WIDTH - 5, 5.2, text, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(0.8)


def _bars(pdf: _Document, section: Bars) -> None:
    if not section.items:
        return
    pdf.room(19 + min(len(section.items), 16) * 6.2)  # a short chart stays in one piece
    pdf.heading(section.title)
    label_width, value_width = 62.0, 30.0
    longest = max(value for _, value, _ in section.items) or 1
    for label, value, text in section.items:
        pdf.room(7)
        top = pdf.get_y()
        pdf.set_font("anek", "", 9.5)
        pdf.set_text_color(*TEXT)
        pdf.set_xy(MARGIN, top)
        pdf.cell(label_width - 3, 5.6, pdf.fit(label, label_width - 3))
        size = max(0.6, (WIDTH - label_width - value_width) * value / longest)
        pdf.set_fill_color(*pdf.ink)
        straight = size
        if size > 2.5:  # the end is rounded, the start stands square on the axis
            pdf.rect(MARGIN + label_width, top + 1, size, 3.8, style="F", round_corners=True, corner_radius=1)
            straight = size - 1.2
        pdf.rect(MARGIN + label_width, top + 1, straight, 3.8, style="F")
        pdf.set_xy(MARGIN + label_width + size + 1.5, top)
        pdf.cell(value_width, 5.6, text)
        pdf.set_xy(MARGIN, top + 6.2)
    if section.note:
        pdf.paragraph(section.note, 8.5, MUTED)


def _nice_ticks(low: float, high: float) -> list[float]:
    """Round axis values that always include zero."""
    low, high = min(low, 0.0), max(high, 0.0)
    rough = ((high - low) or 1.0) / 4
    unit = 10 ** math.floor(math.log10(rough))
    step = next(size * unit for size in (1, 2, 2.5, 5, 10) if size * unit >= rough * 0.999)
    first, last = math.floor(low / step + 1e-9), math.ceil(high / step - 1e-9)
    return [index * step for index in range(first, max(last, first + 1) + 1)]


def _axis_text(value: float, kind: str) -> str:
    if kind == "percent":
        return f"{value:.1%}" if value < 0.1 and value else f"{value:.0%}"
    if kind == "money":
        return rupees_short(value).replace(".00", "").replace(" crore", " cr").replace(" lakh", " L")
    return f"{value:,.0f}"


def _lines(pdf: _Document, section: Lines) -> None:
    if len(section.labels) < 2:
        return
    pdf.room(62)
    pdf.heading(section.title)
    left, width, height = MARGIN + 17, WIDTH - 17, 34.0
    top = pdf.get_y() + (6 if len(section.series) > 1 else 1)
    known = [value for _, values in section.series for value in values if value is not None and not math.isnan(value)]
    if not known:
        return
    ticks = _nice_ticks(min(known), max(known))
    low, span = ticks[0], ticks[-1] - ticks[0]
    colours = [pdf.ink, SECOND, MUTED]

    if len(section.series) > 1:
        x = left
        pdf.set_font("anek", "", 9)
        for (name, _), colour in zip(section.series, colours, strict=False):
            pdf.set_draw_color(*colour)
            pdf.set_line_width(0.6)
            pdf.line(x, top - 3.4, x + 5, top - 3.4)
            pdf.set_text_color(*TEXT)
            pdf.set_xy(x + 5.5, top - 6)
            pdf.cell(pdf.get_string_width(name) + 2, 5, name)
            x += pdf.get_string_width(name) + 15
    pdf.set_font("anek", "", 8)
    pdf.set_text_color(*MUTED)
    for value in ticks:
        y = top + height * (1 - (value - low) / span)
        pdf.set_draw_color(*(MUTED if abs(value) < 1e-12 else HAIRLINE))
        pdf.set_line_width(0.15)
        pdf.line(left, y, left + width, y)
        pdf.set_xy(MARGIN - 1, y - 2)
        pdf.cell(17, 4, _axis_text(value, section.kind), align="R")
    count = len(section.labels)
    for mark in range(5):
        index = round(mark * (count - 1) / 4)
        x = left + width * index / (count - 1)
        pdf.set_xy(x - 12 if mark not in (0, 4) else (x if mark == 0 else x - 24), top + height + 1)
        pdf.cell(24, 4, f"{pd.Timestamp(section.labels[index]):%d %b}", align={0: "L", 4: "R"}.get(mark, "C"))

    for (_, values), colour in zip(section.series, colours, strict=False):
        pdf.set_draw_color(*colour)
        pdf.set_line_width(0.5)
        run: list[tuple[float, float]] = []
        for index, value in enumerate([*values, None]):
            if value is None or math.isnan(value):
                if len(run) > 1:
                    pdf.polyline(run)
                run = []
            else:
                run.append((left + width * index / (count - 1), top + height * (1 - (value - low) / span)))
    pdf.set_xy(MARGIN, top + height + 6)
    if section.note:
        pdf.paragraph(section.note, 8.5, MUTED)


def cell_text(value: Any, kind: str, paise: bool = False) -> str:
    if value is None or value is pd.NaT or (isinstance(value, float) and math.isnan(value)):
        return ""
    if kind == "int":
        return f"{int(value):,}"
    if kind == "money":
        return rupees(float(value), 2 if paise else 0)
    if kind == "percent":
        return f"{float(value):.1%}"
    if kind == "score":
        return f"{float(value):.0f}"
    if kind == "number":
        return f"{float(value):,.2f}"
    if kind == "date":
        return f"{pd.Timestamp(value):%d %b %Y}"
    if kind == "datetime":
        return f"{pd.Timestamp(value):%d %b %Y %H:%M}"
    return str(value)


def _column_texts(values: pd.Series, kind: str) -> list[str]:
    """Paise are shown for a whole column as soon as one amount in it has them."""
    paise = kind == "money" and bool((pd.to_numeric(values).round(2) % 1 > 0).any())
    return [cell_text(value, kind, paise) for value in values]


def _column_widths(pdf: _Document, columns: list[Column], texts: list[list[str]]) -> tuple[float, ...]:
    """Millimetres per column. A number never breaks over two lines; the text columns make room for it."""
    total = sum(column.width for column in columns)
    widths = [WIDTH * column.width / total for column in columns]
    numbers = [column.kind in ("int", "money", "percent", "score", "number") for column in columns]
    needed = [max(map(pdf.get_string_width, cells), default=0) + 3 if number else 0
              for cells, number in zip(texts, numbers, strict=True)]
    missing = sum(max(0, need - width) for need, width in zip(needed, widths, strict=True))
    room = sum(width for width, number in zip(widths, numbers, strict=True) if not number)
    shrink = 1 - min(0.5, missing / room) if room else 1
    return tuple(max(need, width) if number else width * shrink
                 for need, width, number in zip(needed, widths, numbers, strict=True))


def _table(pdf: _Document, section: Table) -> None:
    if not section.in_pdf:
        return
    pdf.room(48)  # the heading stays together with the first rows
    pdf.heading(section.title)
    if section.rows.empty:
        pdf.paragraph("Nothing to list.", 10, MUTED)
        return
    shown = section.rows.head(section.pdf_rows)
    pdf.set_font("anek", "", 8.5)
    pdf.set_text_color(*TEXT)
    pdf.set_draw_color(*HAIRLINE)
    pdf.set_line_width(0.2)
    pdf.set_fill_color(0)  # fpdf2 paints every cell unless the fill is back at its default
    align = tuple("LEFT" if column.kind in ("text", "date", "datetime") else "RIGHT" for column in section.columns)
    texts = [_column_texts(shown[column.key], column.kind) for column in section.columns]
    with pdf.table(col_widths=_column_widths(pdf, section.columns, texts), width=WIDTH, text_align=align,
                   borders_layout=TableBordersLayout.HORIZONTAL_LINES, line_height=4.6, padding=(1.1, 1.2, 1.1, 1.2),
                   headings_style=FontFace(emphasis="BOLD", color=TEXT, fill_color=PALE), align="LEFT") as table:
        _table_row(table, [column.label for column in section.columns])
        for values in zip(*texts, strict=True):
            _table_row(table, list(values))
    pdf.ln(1.5)
    notes = [section.note] if section.note else []
    if len(section.rows) > len(shown):
        notes.append(f"Showing {len(shown)} of {len(section.rows):,} rows. The Excel version has all of them.")
    if notes:
        pdf.paragraph(" ".join(notes), 8.5, MUTED)


def _table_row(table: Any, values: list[str]) -> None:
    row = table.row()
    for value in values:
        row.cell(value)


def _network(pdf: _Document, section: Network) -> None:
    import networkx as nx

    if not section.nodes:
        return
    height = 92.0
    pdf.room(height + 26)
    pdf.heading(section.title)
    top = pdf.get_y()
    graph = nx.DiGraph()
    graph.add_nodes_from(node["id"] for node in section.nodes)
    graph.add_edges_from((link["source"], link["target"]) for link in section.links)
    focus = [node["id"] for node in section.nodes if node.get("focus")]
    if len(focus) >= 3:  # keep the money trail readable as a ring, with everyone else around it
        ring = {name: (0.5 * math.cos(2 * math.pi * i / len(focus)), 0.5 * math.sin(2 * math.pi * i / len(focus)))
                for i, name in enumerate(focus)}
        place = nx.spring_layout(graph.to_undirected(), pos=ring, fixed=focus, seed=3, iterations=80, k=0.35)
    else:
        place = nx.spring_layout(graph.to_undirected(), seed=3, iterations=120, k=1.4 / math.sqrt(len(section.nodes)))
    xs, ys = [p[0] for p in place.values()], [p[1] for p in place.values()]
    scale_x = (WIDTH - 52) / ((max(xs) - min(xs)) or 1)
    scale_y = (height - 18) / ((max(ys) - min(ys)) or 1)
    spot = {name: (MARGIN + 26 + (p[0] - min(xs)) * scale_x, top + 9 + (p[1] - min(ys)) * scale_y)
            for name, p in place.items()}

    pdf.set_draw_color(*HAIRLINE)
    pdf.set_line_width(0.2)
    pdf.rect(MARGIN, top, WIDTH, height)
    for link in sorted(section.links, key=lambda item: item.get("marked", False)):
        marked = link.get("marked", False)
        _arrow(pdf, spot[link["source"]], spot[link["target"]], pdf.ink if marked else (200, 194, 200), 0.55 if marked else 0.18)
    named = set(focus[:14]) | {node["id"] for node in section.nodes if len(section.nodes) <= 14}
    for node in section.nodes:
        x, y = spot[node["id"]]
        radius = 2.1 if node.get("focus") else 1.35
        pdf.set_fill_color(*BANDS[node["band"]])
        pdf.set_draw_color(255, 255, 255)
        pdf.set_line_width(0.35)
        pdf.ellipse(x - radius, y - radius, 2 * radius, 2 * radius, style="FD")
    pdf.set_font("anek", "", 7.5)
    middle = (sum(x for x, _ in spot.values()) / len(spot), sum(y for _, y in spot.values()) / len(spot))
    pdf.set_fill_color(255, 255, 255)
    for name in named:
        _node_label(pdf, name, spot[name], middle, (MARGIN, top, WIDTH, height))

    pdf.set_xy(MARGIN, top + height + 2)
    pdf.set_font("anek", "", 8.5)
    x = MARGIN
    for name, colour in BANDS.items():
        pdf.set_fill_color(*colour)
        pdf.ellipse(x, top + height + 3.2, 2.4, 2.4, style="F")
        pdf.set_text_color(*TEXT)
        pdf.set_xy(x + 3, top + height + 2.2)
        pdf.cell(26, 4.4, f"{name.capitalize()} score")
        x += 29
    pdf.set_xy(MARGIN, top + height + 8)
    if section.note:
        pdf.paragraph(section.note, 8.5, MUTED)


def _node_label(pdf: _Document, name: str, spot: tuple[float, float], middle: tuple[float, float],
                box: tuple[float, float, float, float]) -> None:
    """Write the name on the side that faces away from the diagram's middle, where fewer arrows run."""
    x, y = spot
    wide = pdf.get_string_width(name) + 1.6
    if abs(x - middle[0]) > 0.8 * abs(y - middle[1]):
        left, upper = (x + 2.6 if x > middle[0] else x - 2.6 - wide), y - 1.7
    else:
        left, upper = x - wide / 2, (y + 2.4 if y > middle[1] else y - 5.8)
    left = min(max(left, box[0] + 0.6), box[0] + box[2] - wide - 0.6)
    upper = min(max(upper, box[1] + 0.6), box[1] + box[3] - 4)
    with pdf.local_context(fill_opacity=0.82):
        pdf.rect(left, upper, wide, 3.4, style="F")
    pdf.set_text_color(*TEXT)
    pdf.set_xy(left, upper)
    pdf.cell(wide, 3.4, name, align="C")


def _arrow(pdf: _Document, start: tuple[float, float], end: tuple[float, float], colour: tuple[int, int, int],
           thickness: float) -> None:
    length = math.dist(start, end)
    if length < 5:
        return
    ux, uy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    tip = (end[0] - ux * 2.6, end[1] - uy * 2.6)
    pdf.set_draw_color(*colour)
    pdf.set_fill_color(*colour)
    pdf.set_line_width(thickness)
    pdf.line(start[0] + ux * 2.2, start[1] + uy * 2.2, tip[0] - ux * 1.2, tip[1] - uy * 1.2)
    size = 1.7 if thickness > 0.3 else 1.1
    pdf.polygon([tip, (tip[0] - ux * size - uy * size * 0.5, tip[1] - uy * size + ux * size * 0.5),
                 (tip[0] - ux * size + uy * size * 0.5, tip[1] - uy * size - ux * size * 0.5)], style="F")


_DRAW: dict[type[Section], Any] = {
    Metrics: _metrics, Text: _text, Bars: _bars, Lines: _lines, Table: _table, Network: _network,
}


