"""Reading messy files: amounts, dates, headers, personal data and the validation report."""
from __future__ import annotations

import datetime as dt
import zipfile

import pandas as pd
import pytest
from openpyxl import Workbook
from openpyxl.styles import PatternFill

from backend.errors import AppError
from backend.preprocessing import cleaning, column_mapping, file_loader, pipeline, privacy
from backend.preprocessing.schemas import SCHEMAS


def text(*values: object) -> pd.Series:
    return pd.Series(list(values), dtype=object)


def table_from(tmp_path, content: str, name: str = "file.csv", encoding: str = "utf-8") -> pd.DataFrame:
    path = tmp_path / name
    path.write_text(content, encoding=encoding)
    return file_loader.read_table(path)


# --------------------------------------------------------------------------- amounts
@pytest.mark.parametrize(("written", "value"), [
    ("₹1,23,456.78", 123456.78), ("(500.00)", -500), ("1,200.50 Dr", -1200.5), ("1,200.50 Cr.", 1200.5), ("Dr 40", -40),
    ("1.234,56", 1234.56), ("- 1 234,50", -1234.5), ("Rs. 500/-", 500), ("rs.75", 75), ("-₹500", -500), ("500-", -500),
    ("USD 1,000", 1000), ("100INR", 100), ("1'234.50", 1234.5), ("+75", 75), (".5", 0.5), ("0.00", 0), ("12,34,567", 1234567),
])
def test_amounts_are_read_the_way_people_write_them(written, value):
    assert cleaning.parse_amount(text(written)).iloc[0] == pytest.approx(value)


@pytest.mark.parametrize("written", ["01/04/26", "2026-04-01", "12-04-2026", "INV-204", "UTR123", "10:30", "5%", "1.2.3", "Rs", "", "NIL"])
def test_dates_and_references_are_not_amounts(written):
    assert pd.isna(cleaning.parse_amount(text(written)).iloc[0])


# --------------------------------------------------------------------------- dates
@pytest.mark.parametrize(("written", "order", "expected"), [
    (["03/04/2026", "25/04/2026"], "DMY", "2026-04-03"), (["03/04/2026", "03/25/2026"], "MDY", "2026-03-04"),
    (["03/04/2026", "05/04/2026"], "DMY", "2026-04-03"), (["2026-04-03 10:20:30", "2026-04-05 11:00:00"], "ISO", "2026-04-03 10:20:30"),
    (["2026-04-03T10:20:30+05:30", "2026-04-04T00:00:00Z"], "ISO", "2026-04-03 10:20:30"), (["3-Apr-2026", "13-Apr-2026"], "DMY", "2026-04-03"),
    (["01/03/26 09:05 PM", "14/03/26 10:00 AM"], "DMY", "2026-03-01 21:05"),
])
def test_date_order_is_worked_out(written, order, expected):
    parsed, used = cleaning.parse_datetime(text(*written))
    assert used == order
    assert parsed.iloc[0] == pd.Timestamp(expected)
    assert parsed.notna().all()


def test_date_order_is_judged_from_the_whole_file():
    early = text(*["01/05/2026 10:00"] * 5_000)  # 5 January or 1 May: these rows alone cannot tell
    assert cleaning.detect_date_order(early) == "DMY"
    assert cleaning.detect_date_order(pd.concat([early, text("01/25/2026 10:00")], ignore_index=True)) == "MDY"


def test_a_bare_time_is_not_a_date():
    """pandas would read it as that time today."""
    parsed, _ = cleaning.parse_datetime(text("07:01:54 AM", "10:30", "23:59:59.123", dt.time(8, 2)))
    assert parsed.isna().all()


def test_impossible_dates_are_missing_and_excel_serials_are_read():
    parsed, _ = cleaning.parse_datetime(text("2026-02-30", "46024", "1850-01-01"))
    assert parsed.isna().tolist() == [True, False, True]
    assert parsed.iloc[1] == pd.Timestamp("2026-01-02")


# --------------------------------------------------------------------------- other values
def test_status_words():
    words = text("SUCCESS", "Txn Success", "Declined", "U30", "Unsuccessful", "Pending", "", None)
    assert cleaning.parse_status(words).tolist() == ["SUCCESS", "SUCCESS", "FAILED", "FAILED", "FAILED", None, None, None]


def test_references_ignore_punctuation_and_leading_zeros():
    assert cleaning.normalise_reference(text("utr-00123/a", "000123", "0")).tolist() == ["UTR00123A", "123", "0"]


def test_spelling_variants_of_a_category_are_merged():
    assert set(cleaning.clean_category(text("HDFC Bank", "hdfc  bank", "HDFC Bank"))) == {"HDFC Bank"}


# --------------------------------------------------------------------------- column suggestions
BANK_FILES = {
    "two amount columns": ("Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance",
                           ["01/04/26,UPI-A,0000123,01/04/26,100.00,,900.00", "02/04/26,UPI-B,0000124,02/04/26,,70.00,970.00"]),
    "amount word in both": ("S No.,Value Date,Transaction Date,Transaction Remarks,Withdrawal Amount(INR),Deposit Amount(INR),Balance(INR)",
                            ["1,01/04/2026,01/04/2026,UPI/123,100.00,0.00,900.00", "2,02/04/2026,02/04/2026,UPI/124,0.00,70.00,970.00"]),
    "marker column": ("Sl. No.,Transaction Date,Description,Chq / Ref No.,Amount,Dr / Cr,Balance",
                      ["1,01-04-2026,UPI/a,UPI-1,100.00,DR,900.00", "2,02-04-2026,UPI/b,UPI-2,70.00,CR,970.00"]),
    "ledger": ("Date,Particulars,Vch Type,Vch No.,Debit,Credit", ["1-Apr-2026,Rent,Payment,12,100.00,", "2-Apr-2026,Sale,Receipt,13,,70.00"]),
    "gateway": ("entity_id,amount,fee,tax,debit,credit,settlement_utr,created_at",
                ["rfnd_1,100.00,0,0,100.00,0.00,UTR1,01/04/2026 10:00:00", "pay_1,71.00,0.80,0.20,0.00,70.00,UTR2,02/04/2026 10:00:00"]),
}


@pytest.mark.parametrize("layout", BANK_FILES)
def test_money_out_is_negative_in_every_bank_layout(tmp_path, layout):
    header, rows = BANK_FILES[layout]
    raw = table_from(tmp_path, "\n".join([header, *rows]))
    mapping, _ = column_mapping.suggest_mapping(raw, SCHEMAS["recon"])
    frame = pipeline.prepare("recon", raw, mapping).frame
    assert frame["amount_minor"].tolist() == [-10000, 7000]
    assert frame["txn_date"].tolist() == [pd.Timestamp("2026-04-01"), pd.Timestamp("2026-04-02")]


def test_date_and_time_in_two_columns_are_joined(tmp_path):
    rows = [f"T{n},{1 + n:02d}-03-2026,07:{n:02d}:00 PM,Rs. {n + 1}/-,ok,SBI,HDFC" for n in range(20)]
    raw = table_from(tmp_path, "\n".join(["UPI Ref,Txn Dt,Txn Time,Amt,Payment Status,Remitter Bank,Beneficiary Bank", *rows]))
    mapping, _ = column_mapping.suggest_mapping(raw, SCHEMAS["upi"])
    assert (mapping["timestamp"], mapping["time_part"]) == ("Txn Dt", "Txn Time")
    frame = pipeline.prepare("upi", raw, mapping).frame
    assert frame["timestamp"].iloc[3] == pd.Timestamp("2026-03-04 19:03")


def test_the_first_of_two_equal_headers_is_the_sender(tmp_path):
    rows = [f"2026/09/01 00:{n % 60:02d},A{n},B{n},100.5,NEFT" for n in range(40)]
    raw = table_from(tmp_path, "\n".join(["Timestamp,Account,Account,Amount Paid,Payment Format", *rows]))
    mapping, _ = column_mapping.suggest_mapping(raw, SCHEMAS["aml"])
    frame = pipeline.prepare("aml", raw, mapping).frame
    assert frame.loc[0, ["from_account", "to_account"]].tolist() == ["A0", "B0"]
    assert frame["txn_id"].iloc[0] == "LINE-2"  # no ID column: the line number is used


def test_an_age_group_is_not_an_account(tmp_path):
    rows = [f"T{n},2026-01-01,5,SUCCESS,{['18-25', '26-35'][n % 2]},SBI,HDFC" for n in range(60)]
    raw = table_from(tmp_path, "\n".join(["transaction id,timestamp,amount,status,sender_age_group,sender_bank,receiver_bank", *rows]))
    assert column_mapping.suggest_mapping(raw, SCHEMAS["upi"])[0]["payer_id"] is None


@pytest.mark.parametrize("module", ["upi", "aml"])
def test_the_time_heading_is_a_date_and_time_or_only_a_time(module):
    def suggested(**columns):
        return column_mapping.suggest_mapping(pd.DataFrame(columns), SCHEMAS[module])[0]

    whole = suggested(**{"Time": ["2026-10-01 10:15:00", "2026-10-02 23:05:10"], "Amount": ["5", "6"]})
    assert (whole["timestamp"], whole["time_part"]) == ("Time", None)
    apart = suggested(**{"Date": ["2026-10-01", "2026-10-02"], "Time": ["10:15:00", "23:05:10"], "Amount": ["5", "6"]})
    assert (apart["timestamp"], apart["time_part"]) == ("Date", "Time")
    alone = suggested(**{"Time": ["10:15:00", "23:05:10"], "Amount": ["5", "6"]})
    assert (alone["timestamp"], alone["time_part"]) == (None, "Time")


@pytest.mark.parametrize(("change", "message"), [
    ({"amount": None}, "Choose a column for: Amount"), ({"amount": "status"}, "more than one field"),
    ({"amount": "nope"}, "no column named 'nope'"), ({"wrong": "amount"}, "Unknown field"),
])
def test_wrong_mappings_say_what_to_change(change, message):
    names = ["timestamp", "amount", "status", "payer_bank", "payee_bank"]
    with pytest.raises(AppError, match=message):
        column_mapping.check_mapping({**{name: name for name in names}, **change}, names, SCHEMAS["upi"])


# --------------------------------------------------------------------------- files
@pytest.mark.parametrize(("content", "message"), [
    ("", "empty"), ("  \n\n", "empty"), ("id\n1\n2\n", "Only one column"), ("id,date,amount\n", "no rows"), ("id,date\n,\n,\n", "no rows"),
])
def test_unusable_files_are_explained(tmp_path, content, message):
    with pytest.raises(AppError, match=message):
        table_from(tmp_path, content)


STATEMENT = [
    ["Sample Bank Ltd.", "", "", "Page No. : 1", "", ""], ["Account name", "Synthetic Traders", "", "Branch", "Demo Road", ""],
    ["Account number", "XXXXXXXX1234", "", "", "", ""], ["", "", "", "", "", ""],
    ["Date", "Narration", "Chq./Ref.No.", "Withdrawal Amt.", "Deposit Amt.", "Closing Balance"],
    ["********", "********", "********", "********", "********", "********"],
    ["01/10/26", "NEFT CR-MARIGOLD TEXTILES", "INV1001", "", "1,500.00", "11,500.00"],
    ["02/10/26", "UPI-KESTREL FOODS", "INV1002", "250.00", "", "11,250.00"],
    ["13/10/26", "NEFT CR-COBALT MOTORS", "INV1003", "", "4,000.00", "15,250.00"],
    ["STATEMENT SUMMARY", "", "", "", "", ""], ["Opening balance", "10,000.00", "", "", "", ""],
]


@pytest.mark.parametrize("kind", ["comma", "semicolon", "workbook"])
def test_a_statement_that_starts_with_account_details(tmp_path, kind):
    """The column names are in row 5, and the row numbers in messages must be those of the file."""
    if kind == "workbook":
        pd.DataFrame(STATEMENT).replace("", None).to_excel(tmp_path / "s.xlsx", index=False, header=False)
        raw = file_loader.read_table(tmp_path / "s.xlsx")
    else:
        mark = "," if kind == "comma" else ";"
        raw = table_from(tmp_path, "\n".join(mark.join(f'"{cell}"' if "," in cell else cell for cell in row) for row in STATEMENT))
    assert raw.columns.tolist() == STATEMENT[4] and raw.attrs["header_row"] == 5
    mapping, _ = column_mapping.suggest_mapping(raw, SCHEMAS["recon"])
    frame = pipeline.prepare("recon", raw, mapping).frame
    assert frame["amount_minor"].tolist() == [150_000, -25_000, 400_000]
    assert frame["row_number"].tolist() == [7, 8, 9]
    assert frame["txn_date"].iloc[2] == pd.Timestamp("2026-10-13")


@pytest.mark.parametrize(("content", "columns", "first_row"), [
    ("Date,Reference,Narration,Amount\n2026-10-01,A,NEFT|X|Y|Z|W,5\n2026-10-02,B,NEFT|X|Y|Z|W,6\n", 4, 2),  # another separator inside a cell
    ("\n\nDate,Reference,Amount\n2026-10-01,A,5\n", 3, 4),  # empty lines first
    ("Date;Reference;Amount\n01.10.2026;A;1.234,50\n02.10.2026;B;99,10\n", 3, 2),  # decimal commas
    ("Date\tReference\tAmount\r2026-10-01\tA\t5\r2026-10-02\tB\t6\r", 3, 2),  # tabs and old line endings
    ("2024,2025,2026\n1,2,3\n4,5,6\n", 3, 2),  # column names without a single letter
])
def test_separator_and_first_row_are_found(tmp_path, content, columns, first_row):
    raw = table_from(tmp_path, content)
    assert raw.shape[1] == columns and raw.index[0] + 2 == first_row


def test_a_cover_page_does_not_hide_the_table(tmp_path):
    table = pd.DataFrame({"Date": ["2026-10-01"], "Reference": ["A"], "Amount": [5]})
    with pd.ExcelWriter(tmp_path / "book.xlsx") as book:
        pd.DataFrame({"Monthly report": ["For testing"]}).to_excel(book, sheet_name="Cover", index=False)
        pd.DataFrame({"Name": ["x"], "City": ["y"]}).to_excel(book, sheet_name="Staff", index=False)
        table.to_excel(book, sheet_name="Ledger", index=False)
    fit = lambda frame: sum(bool(column) for column in column_mapping.suggest_mapping(frame, SCHEMAS["recon"])[0].values())  # noqa: E731
    assert file_loader.best_sheet(tmp_path / "book.xlsx", fit) == "Ledger"


def test_a_stray_cell_far_away_is_named_and_empty_formatting_is_harmless(tmp_path):
    book = Workbook()
    book.active.append(["Date", "Amount"])
    book.active.append(["2026-10-01", 5])
    book.active.cell(1_048_576, 300).fill = PatternFill("solid", fgColor="FFFF00")
    book.save(tmp_path / "coloured.xlsx")
    assert file_loader.read_table(tmp_path / "coloured.xlsx")["Amount"].tolist() == [5]
    book.active.cell(1_048_576, 300).value = "x"
    book.save(tmp_path / "stray.xlsx")
    with pytest.raises(AppError, match="column KN and row 1,048,576"):
        file_loader.read_table(tmp_path / "stray.xlsx")


@pytest.mark.parametrize("part", ["xl/worksheets/sheet1.xml", "xl/workbook.xml"])
@pytest.mark.parametrize("damage", [None, lambda data: data[: len(data) // 2], lambda _data: b"\xff\x00junk"])
def test_damaged_workbooks_get_a_readable_message(tmp_path, part, damage):
    pd.DataFrame({"Date": ["2026-10-01"] * 40, "Amount": [5] * 40}).to_excel(tmp_path / "good.xlsx", index=False)
    with zipfile.ZipFile(tmp_path / "good.xlsx") as good, zipfile.ZipFile(tmp_path / "bad.xlsx", "w") as bad:
        for item in good.infolist():
            if item.filename != part or damage:
                bad.writestr(item.filename, damage(good.read(item)) if item.filename == part else good.read(item))
    with pytest.raises(AppError, match="could not be"):
        file_loader.read_table(tmp_path / "bad.xlsx")


def test_binary_and_fake_workbooks_are_refused(tmp_path):
    (tmp_path / "a.csv").write_bytes(bytes(range(256)) * 20)
    (tmp_path / "b.xlsx").write_bytes(b"not a workbook")
    with pytest.raises(AppError, match="does not look like a text file"):
        file_loader.read_table(tmp_path / "a.csv")
    with pytest.raises(AppError, match="not a valid .xlsx"):
        file_loader.sheet_names(tmp_path / "b.xlsx")


def test_a_workbook_that_unpacks_to_a_huge_size_is_refused(tmp_path, monkeypatch):
    pd.DataFrame({"a": range(50), "b": range(50)}).to_excel(tmp_path / "a.xlsx", index=False)
    monkeypatch.setattr(file_loader, "_MAX_UNPACKED_BYTES", 1000)
    with pytest.raises(AppError, match="too large once unpacked"):
        file_loader.read_table(tmp_path / "a.xlsx")


def test_empty_lines_do_not_shift_line_numbers(tmp_path):
    raw = table_from(tmp_path, "Date,Reference,Amount,,\n2026-01-01,A,1,,\n\n2026-01-02,B,2,,\nbad,C,3,,\n,,,,\n,,,,\n")
    assert raw.columns.tolist() == ["Date", "Reference", "Amount"]
    prepared = pipeline.prepare("recon", raw, {"txn_date": "Date", "reference": "Reference", "amount": "Amount"})
    assert prepared.frame["row_number"].tolist() == [2, 4]
    assert prepared.report["issues"][0]["lines"] == [5]


@pytest.mark.parametrize(("separator", "encoding"), [(";", "utf-16"), ("\t", "utf-8-sig"), ("|", "cp1252")])
def test_separators_and_encodings(tmp_path, separator, encoding):
    lines = [separator.join(row) for row in (["Date", "Reference", "Amount"], ["2026-01-01", "Café 1", "1.100,25"], ["2026-01-02", "Café 2", "2.200,50"])]
    raw = table_from(tmp_path, "\n".join(lines), encoding=encoding)
    assert raw["Reference"].tolist() == ["Café 1", "Café 2"]
    assert cleaning.parse_amount(raw["Amount"]).tolist() == [1100.25, 2200.50]


# --------------------------------------------------------------------------- validation report
def test_rows_that_cannot_be_used_are_counted_with_a_reason():
    raw = pd.DataFrame({
        "id": ["1", "2", "3", "4", "5", "5", None], "when": ["2026-01-01", "nonsense", *["2026-01-02"] * 5],
        "amount": ["10", "10", "0", "10", "10", "10", "10"], "status": ["ok", "ok", "ok", "pending", "failed", "failed", "ok"],
        "from": ["SBI"] * 6 + [None], "to": ["HDFC"] * 7})
    mapping = {"txn_id": "id", "timestamp": "when", "amount": "amount", "status": "status", "payer_bank": "from", "payee_bank": "to"}
    report = pipeline.prepare("upi", raw, mapping).report
    assert (report["rows_accepted"], report["rows_rejected"]) == (2, 5)
    found = {item["field"]: (item["count"], item["lines"]) for item in report["issues"] if item["severity"] == "error"}
    assert found == {"timestamp": (1, [3]), "amount": (1, [4]), "status": (1, [5]), "txn_id": (1, [8])}
    chosen = pipeline.prepare("upi", raw, mapping, pipeline.ImportOptions(status_values={"pending": "FAILED"}))
    assert chosen.report["rows_accepted"] == 3


def test_currency_names_are_unified_and_a_mix_is_pointed_out():
    raw = pd.DataFrame({"date": ["2026-01-01"] * 4, "ref": list("abcd"), "amount": ["1"] * 4, "ccy": ["₹", "Rs.", "INR", "$"]})
    prepared = pipeline.prepare("recon", raw, {"txn_date": "date", "reference": "ref", "amount": "amount", "currency": "ccy"})
    assert prepared.frame["currency"].tolist() == ["INR", "INR", "INR", "USD"]
    assert any("More than one currency (INR, USD)" in item["message"] for item in prepared.report["issues"])


# --------------------------------------------------------------------------- personal data
def test_personal_identifiers_are_found_and_ordinary_references_are_not():
    frame = pd.DataFrame({
        "vpa": [f"person{n}@okaxis" for n in range(30)], "mail": [f"p{n}@example.com" for n in range(30)],
        "pan": [f"ABCDE{1000 + n}F" for n in range(30)], "phone": [f"+91 98765{43000 + n}" for n in range(30)],
        "card": ["4111 1111 1111 1111", "5555555555554444", "3782 822463 10005"] * 10,
        "aadhaar": ["2341 2341 2346"] * 30,  # a published test number with a valid check digit
        "utr": [f"{612345678900 + n}" for n in range(30)], "account": [f"SYN-AC-{n:04d}" for n in range(30)]})
    assert {item["column"]: item["type"] for item in privacy.scan(frame)} == {
        "vpa": "UPI ID", "mail": "email address", "pan": "PAN number", "phone": "mobile number", "card": "card number",
        "aadhaar": "Aadhaar number"}


def test_masking_hides_the_value_but_keeps_equal_values_equal():
    masked = privacy.mask(text("A@okaxis", "b@okaxis", " a@OKAXIS ", None))
    assert masked[0] == masked[2] != masked[1]
    assert masked[0].startswith("MASK-") and "okaxis" not in masked[0].lower()
    assert masked[3] is None or pd.isna(masked[3])


def test_personal_columns_are_masked_unless_the_user_says_otherwise():
    raw = pd.DataFrame({"when": ["2026-01-01"] * 9, "amount": ["5"] * 9, "status": ["ok"] * 9, "from": ["SBI"] * 9, "to": ["HDFC"] * 9,
                        "payer": [f"person{n}@okaxis" for n in range(9)]})
    mapping = {"timestamp": "when", "amount": "amount", "status": "status", "payer_bank": "from", "payee_bank": "to", "payer_id": "payer"}
    assert pipeline.prepare("upi", raw, mapping).frame["payer_id"].str.startswith("MASK-").all()
    kept = pipeline.prepare("upi", raw, mapping, pipeline.ImportOptions(mask_columns=[]))
    assert kept.frame["payer_id"].iloc[0] == "person0@okaxis"
