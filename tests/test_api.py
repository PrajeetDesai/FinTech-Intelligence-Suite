"""What the three projects share: safety checks, uploads, sample data, models, reports and history."""
from __future__ import annotations

import csv
import io
import threading
import zipfile
from datetime import datetime, timedelta

import openpyxl
import pandas as pd
import pytest

from backend.config import get_settings
from backend.jobs import MAX_WAITING, runner
from backend.reports import excel_writer, pdf_writer
from backend.reports.excel_writer import _sheet_name
from backend.reports.model import Bars, Column, Metrics, Report, Table
from backend.services.sample_service import GENERATOR_OPTIONS
from datasets.generate import SAMPLE_FILES
from tests.helpers import as_csv, as_excel, bring_in, finish, ok, refused, result_of, send

PAYMENTS = pd.DataFrame({
    "Txn ID": [f"T{number}" for number in range(40)],
    "Date": pd.date_range("2026-10-01 09:00", periods=40, freq="7h").strftime("%Y-%m-%d %H:%M:%S"),
    "Amount": [100 + number for number in range(40)],
    "Status": ["FAILED" if number % 8 == 0 else "SUCCESS" for number in range(40)],
    "Payer Bank": ["Neem Bank", "Banyan Bank"] * 20, "Payee Bank": ["Sandal Bank", "Neem Bank"] * 20,
})


def _damaged_workbook() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types>&unknown;</Types>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
    return buffer.getvalue()


# --------------------------------------------------------------------------- safety
@pytest.mark.parametrize("address", ["/", "/upi.html", "/js/core/ui.js", "/api/health", "/api/docs"])
def test_every_answer_carries_the_safety_headers(client, address):
    reply = client.get(address)
    assert reply.status_code == 200
    assert reply.headers["x-content-type-options"] == "nosniff"
    policy = reply.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in policy
    assert ("unsafe-inline" in policy) == (address == "/api/docs")


def test_other_sites_cannot_change_anything(client):
    body = {"name": "x", "options": {}}
    assert "other sites" in refused(client.post("/api/upi/generate", json=body, headers={"origin": "https://evil.example"}), 403)
    assert client.get("/api/health", headers={"host": "evil.example"}).status_code == 400
    refused(client.post("/api/upi/generate", json={"options": {"rows": 5}}, headers={"origin": "http://127.0.0.1"}), 400)


@pytest.mark.parametrize("address", ["/..%2f..%2frun.py", "/%2e%2e/run.py", "/js/../../run.py", "/.env", "/api/nothing",
                                     "/api/upi/samples/..%2f..%2frun.py", "/api/upi/samples/run.py"])
def test_files_outside_the_site_are_not_served(client, address):
    reply = client.get(address)
    assert reply.status_code == 404 and "reserve_port" not in reply.text


@pytest.mark.parametrize("address", ["/api/upi/datasets/{n}", "/api/aml/alerts/{n}", "/api/recon/runs/{n}", "/api/jobs/{n}"])
def test_a_number_beyond_the_database_is_a_wrong_request_not_a_crash(client, address):
    assert "larger than" in refused(client.get(address.format(n=10**30)), 422)
    assert refused(client.get(address.format(n=999_999)), 404)


def test_misspelt_filters_and_fields_are_refused_instead_of_ignored(client):
    number = bring_in(client, "upi", "payments.csv", as_csv(PAYMENTS))["id"]
    message = refused(client.get(f"/api/upi/datasets/{number}/overview", params={"apps": "Comet Pay"}), 422)
    assert "Unknown parameter: apps" in message and "app," in message
    assert "takes none" in refused(client.get("/api/health", params={"x": 1}), 422)
    assert "Filter: This field is not known here" in refused(
        client.post("/api/upi/reports", json={"dataset_id": number, "kind": "summary", "format": "pdf", "filter": {}}), 422)


@pytest.mark.parametrize("day", ["0001-01-01", "1989-12-31", "2100-01-01", "9999-12-31"])
def test_dates_that_no_import_would_accept_are_refused(client, day):
    payment = {"timestamp": f"{day}T10:00:00", "amount": 500, "payer_bank": "Banyan Bank", "payee_bank": "Neem Bank"}
    report = {"dataset_id": 1, "kind": "summary", "format": "pdf", "filters": {"start": day}}
    for reply in (client.get("/api/upi/datasets/1/overview", params={"end": day}), client.post("/api/upi/datasets/1/predict", json=payment),
                  client.post("/api/upi/reports", json=report)):
        assert "Choose a date from 1990 to 2099." in refused(reply, 422)


def test_a_flood_of_jobs_is_stopped(client):
    release = threading.Event()
    try:
        for number in range(MAX_WAITING):
            runner.submit("upi", "test", f"Waiting {number}", lambda _progress: release.wait(30) and None)
        assert len(ok(client.get("/api/jobs", params={"active": True, "module": "upi"}))) == MAX_WAITING
        assert ok(client.get("/api/jobs", params={"active": True, "module": "aml"})) == []
        assert "Too many jobs" in refused(client.post("/api/upi/generate", json={"options": {"rows": 2_000, "days": 10}}), 429)
    finally:
        release.set()
    last = runner.submit("upi", "test", "After the flood", lambda _progress: {}) if _all_done(client) else 0
    assert last


def _all_done(client) -> bool:
    limit = datetime.now() + timedelta(seconds=30)
    while ok(client.get("/api/jobs", params={"active": True})):
        assert datetime.now() < limit
    return True


# --------------------------------------------------------------------------- uploads
def test_an_upload_must_be_confirmed_as_test_data(client):
    reply = client.post("/api/upi/uploads", files={"file": ("a.csv", as_csv(PAYMENTS))})
    assert "synthetic or anonymised" in refused(reply)


@pytest.mark.parametrize(("name", "content", "status"), [
    ("notes.txt", b"hello", 400), ("photo.csv", b"\x89PNG\r\n\x1a\n\x00\x00", 400), ("book.xlsx", b"not a workbook", 400),
    ("empty.csv", b"", 400), ("only_names.csv", b"a,b,c\n", 400), ("large.csv", b"a,b\n" + b"1,2\n" * 300_000, 413),
    ("wide.csv", ",".join(f"c{n}" for n in range(301)).encode() + b"\n" + b",".join([b"1"] * 301), 400), ("damaged.xlsx", _damaged_workbook(), 400),
])
def test_unusable_files_are_refused_and_leave_nothing_behind(client, name, content, status):
    before = set(get_settings().upload_dir.iterdir())
    assert refused(send(client, "upi", name, content), status)
    assert set(get_settings().upload_dir.iterdir()) == before


def test_an_uploaded_file_is_removed_once_it_is_imported_or_cancelled(client):
    folder = get_settings().upload_dir
    before = set(folder.iterdir())
    bring_in(client, "upi", "payments.csv", as_csv(PAYMENTS))
    waiting = ok(send(client, "upi", "again.csv", as_csv(PAYMENTS)), 201)["upload_id"]
    assert len(set(folder.iterdir()) - before) == 1
    ok(client.delete(f"/api/upi/uploads/{waiting}"))
    assert set(folder.iterdir()) == before
    refused(client.get(f"/api/upi/uploads/{waiting}"), 404)


def test_a_workbook_sheet_can_be_chosen_and_the_layout_is_remembered(client):
    book = as_excel(Notes=pd.DataFrame({"Read me": ["x"]}), Payments=PAYMENTS.rename(columns={"Txn ID": "Odd name"}))
    upload = ok(send(client, "upi", "book.xlsx", book), 201)
    shown = ok(client.get(f"/api/upi/uploads/{upload['upload_id']}", params={"sheet": "Payments"}))
    mapping = {**shown["mapping"], "txn_id": "Odd name"}
    ok(client.post(f"/api/upi/uploads/{upload['upload_id']}/import", json={"mapping": mapping, "sheet": "Payments"}), 201)
    again = ok(send(client, "upi", "next.xlsx", book), 201)
    assert ok(client.get(f"/api/upi/uploads/{again['upload_id']}", params={"sheet": "Payments"}))["mapping"]["txn_id"] == "Odd name"


def test_without_a_sheet_name_the_import_reads_the_sheet_that_was_shown(client):
    book = as_excel(Cover=pd.DataFrame({"Read me": ["x"]}), Payments=PAYMENTS)
    upload = ok(send(client, "upi", "cover.xlsx", book), 201)
    assert upload["sheet"] == "Payments"
    saved = ok(client.post(f"/api/upi/uploads/{upload['upload_id']}/import", json={"mapping": upload["mapping"]}), 201)
    assert saved["row_count"] == len(PAYMENTS)


def test_characters_that_cannot_be_shown_are_dropped(client):
    marked = PAYMENTS.assign(**{"Payer Bank": "Neem\x01 Bank\x0b"})
    number = bring_in(client, "upi", "marks.csv", as_csv(marked))["id"]
    ok(client.patch(f"/api/upi/datasets/{number}", json={"name": "Marked\x02 file"}))
    assert ok(client.get(f"/api/upi/datasets/{number}"))["name"] == "Marked file"
    assert {bank["bank"] for bank in ok(client.get(f"/api/upi/datasets/{number}/banks"))["banks"]} == {"Neem Bank"}


# --------------------------------------------------------------------------- datasets
def test_projects_do_not_see_each_others_data(client):
    number = bring_in(client, "upi", "payments.csv", as_csv(PAYMENTS))["id"]
    for module in ("aml", "recon"):
        refused(client.get(f"/api/{module}/datasets/{number}"), 404)
        refused(client.delete(f"/api/{module}/datasets/{number}"), 404)
    assert ok(client.patch(f"/api/upi/datasets/{number}", json={"name": "  October  "}))["name"] == "October"


def test_a_deleted_dataset_never_shows_up_in_the_next_one(client):
    """Answers are remembered by number, so a number must never be used twice."""
    first = bring_in(client, "upi", "first.csv", as_csv(PAYMENTS))["id"]
    assert ok(client.get(f"/api/upi/datasets/{first}/overview"))["headline"]["transactions"] == 40
    ok(client.delete(f"/api/upi/datasets/{first}"))
    refused(client.get(f"/api/upi/datasets/{first}/overview"), 404)
    second = bring_in(client, "upi", "second.csv", as_csv(PAYMENTS.head(25)))["id"]
    assert second != first
    assert ok(client.get(f"/api/upi/datasets/{second}/overview"))["headline"]["transactions"] == 25


@pytest.mark.parametrize("module", ["upi", "aml", "recon"])
def test_bundled_samples_import_and_say_they_are_synthetic(client, module):
    listed = ok(client.get(f"/api/{module}/samples"))
    assert all(item["available"] for item in listed["files"])
    ids = result_of(client, client.post(f"/api/{module}/samples/import"))["dataset_ids"]
    assert len(ids) == len(SAMPLE_FILES[module])
    for number in ids:
        dataset = ok(client.get(f"/api/{module}/datasets/{number}"))
        assert dataset["origin"] == "synthetic" and dataset["row_count"] > 500 and dataset["quality"]["rows_rejected"] == 0
    name = listed["files"][0]["file"]
    assert "synthetic" in name and client.get(f"/api/{module}/samples/{name}").status_code == 200


@pytest.mark.parametrize("module", ["upi", "aml", "recon"])
def test_generator_limits_are_enforced(client, module):
    for name, (_, low, high, _) in GENERATOR_OPTIONS[module].items():
        for wrong in (low - 1, high + 1):
            assert "between" in refused(client.post(f"/api/{module}/generate", json={"options": {name: wrong}}))
    refused(client.post(f"/api/{module}/generate", json={"options": {"secret": 1}}))


# --------------------------------------------------------------------------- reports
SMALL = {"upi": {"rows": 2_000, "days": 12}, "aml": {"rows": 2_000, "accounts": 200, "days": 60}, "recon": {"events": 200, "days": 20}}


@pytest.fixture(scope="module")
def ready(client) -> dict[str, dict]:
    """A generated dataset per project with its analysis, and the body each report needs."""
    ids = {module: result_of(client, client.post(f"/api/{module}/generate", json={"name": f"Small {module}", "options": options}))["dataset_ids"]
           for module, options in SMALL.items()}
    result_of(client, client.post(f"/api/upi/datasets/{ids['upi'][0]}/anomalies/run", json={}))
    analysis = result_of(client, client.post(f"/api/aml/datasets/{ids['aml'][0]}/analysis", json={"use_model": False}))["analysis_id"]
    alert = ok(client.get(f"/api/aml/analyses/{analysis}/alerts"))["rows"][0]["id"]
    run = result_of(client, client.post("/api/recon/runs", json={"dataset_ids": ids["recon"]}))["run_id"]
    return {"upi": {"dataset_id": ids["upi"][0]}, "aml": {"dataset_id": ids["aml"][0], "alert_id": alert}, "recon": {"run_id": run}}


@pytest.mark.parametrize("module", ["upi", "aml", "recon"])
def test_every_report_in_every_format_is_a_real_file(client, ready, module):
    for kind in ok(client.get(f"/api/{module}/reports"))["kinds"]:
        for form in ("pdf", "xlsx", "csv"):
            asked = client.post(f"/api/{module}/reports", json={**ready[module], "kind": kind["kind"], "format": form})
            if form not in kind["formats"]:
                refused(asked)
                continue
            report = ok(asked, 201)
            content = client.get(f"/api/{module}/reports/{report['id']}/download").content
            where = f"{module} {kind['kind']} {form}"
            assert len(content) == report["size_bytes"] > 0, where
            assert "SYNTHETIC" in report["filename"], where
            if form == "pdf":
                assert content.startswith(b"%PDF") and content.rstrip().endswith(b"%%EOF"), where
            elif form == "xlsx":
                book = openpyxl.load_workbook(io.BytesIO(content))
                words = " ".join(str(cell) for row in book.worksheets[0].iter_rows(values_only=True) for cell in row if cell)
                assert "synthetic" in words.lower(), where
            else:
                rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
                assert len(rows[0]) > 3 and (len(rows) > 1 or kind["kind"] == "failures"), where  # few payments may show no pattern


def test_excel_sheets_get_names_that_excel_accepts():
    used = {"summary", "history"}
    names = [_sheet_name(title, used) for title in ("Open, Payment gateway settlement export", "History", "a/b:c", "", "April", "april")]
    assert names == ["Open, Payment gateway", "History 2", "a b c", "Data", "April", "april 2"]


@pytest.mark.parametrize("module", ["upi", "aml", "recon"])
def test_a_pdf_takes_a_long_title_empty_parts_and_data_from_the_user(tmp_path, module):
    parts = [Metrics([("Records", "1,23,45,67,89,012.00 crore", "a note that is far too long for its column " * 3)]),
             Bars("None", []), Bars("One", [("Only one", 0, "0")]), Table("Empty", [Column("a", "A")], pd.DataFrame({"a": []}))]
    path = tmp_path / "report.pdf"
    pdf_writer.write(Report(module, "test", "A title that does not fit beside the picture " * 4, "", [], False, parts), path)
    content = path.read_bytes()
    assert content.startswith(b"%PDF") and b"/DCTDecode" in content  # the picture at the head


def test_a_workbook_keeps_every_kind_of_value(tmp_path):
    from openpyxl import load_workbook

    rows = pd.DataFrame({
        "name": ["Rao & Sons <Pvt>", " kept spaces ", "=1+1", None, "bad\x01mark"], "when": pd.to_datetime(["2026-02-28 23:59:59", None, "2026-01-01", "2024-02-29 00:00:01", "2026-12-31"], format="mixed"),
        "money": [123456.78, 0.1, -5, float("nan"), 1e9], "count": [1, 0, 250_000, None, 7], "share": [0.5, 1, 0, 0.125, None]})
    table = Table("All kinds", [Column("name", "Name"), Column("when", "When", "datetime"), Column("money", "Money", "money"),
                                Column("count", "Count", "int"), Column("share", "Share", "percent")], rows)
    path = tmp_path / "kinds.xlsx"
    excel_writer.write(Report("upi", "test", "Kinds", "", [], True, [table]), path)
    sheet = load_workbook(path)["All kinds"]
    read = [[cell.value for cell in line] for line in sheet.iter_rows(min_row=2)]
    assert [line[0] for line in read] == ["Rao & Sons <Pvt>", " kept spaces ", "'=1+1", None, "badmark"]
    assert [line[1] for line in read] == [None if pd.isna(value) else value.to_pydatetime() for value in rows["when"]]
    for position, name in ((2, "money"), (3, "count"), (4, "share")):
        assert [line[position] for line in read] == [None if pd.isna(value) else pytest.approx(value) for value in rows[name]]
    assert sheet["C2"].number_format.startswith("[$₹") and sheet["B2"].is_date and sheet.auto_filter.ref == "A1:E6"


def test_a_report_that_does_not_exist_is_refused(client, ready):
    refused(client.post("/api/upi/reports", json={**ready["upi"], "kind": "secrets", "format": "pdf"}))
    refused(client.get("/api/upi/reports/999999/download"), 404)
    report = ok(client.post("/api/upi/reports", json={**ready["upi"], "kind": "banks", "format": "csv"}), 201)
    refused(client.get(f"/api/aml/reports/{report['id']}/download"), 404)
    ok(client.delete(f"/api/upi/reports/{report['id']}"))
    refused(client.get(f"/api/upi/reports/{report['id']}/download"), 404)


def test_formulas_in_a_file_do_not_run_in_a_spreadsheet(client):
    attack = PAYMENTS.assign(**{"Txn ID": [f'=HYPERLINK("http://evil.example/{number}")' for number in range(40)]})
    number = bring_in(client, "upi", "attack.csv", as_csv(attack))["id"]
    for form in ("csv", "xlsx"):
        report = ok(client.post("/api/upi/reports", json={"dataset_id": number, "kind": "transactions", "format": form}), 201)
        content = client.get(f"/api/upi/reports/{report['id']}/download").content
        if form == "csv":
            cells = [cell for row in csv.reader(io.StringIO(content.decode("utf-8-sig"))) for cell in row]
        else:
            book = openpyxl.load_workbook(io.BytesIO(content))
            assert all(cell.data_type != "f" for sheet in book for row in sheet.iter_rows() for cell in row)
            cells = [str(cell) for sheet in book for row in sheet.iter_rows(values_only=True) for cell in row if cell is not None]
        assert any("HYPERLINK" in cell for cell in cells) and not any(cell.startswith("=") for cell in cells)


# --------------------------------------------------------------------------- models, jobs and history
def test_models_can_be_switched_and_deleted(client, ready):
    base = f"/api/upi/datasets/{ready['upi']['dataset_id']}"
    trained = result_of(client, client.post(f"{base}/train", json={"algorithms": ["logistic_regression", "random_forest"]}))
    other = next(number for number in trained["model_ids"].values() if number != trained["best_model_id"])
    assert ok(client.post(f"/api/upi/models/{other}/activate"))["is_active"]
    active = [model["id"] for model in ok(client.get("/api/upi/models")) if model["is_active"]]
    assert active == [other]
    detail = ok(client.get(f"/api/upi/models/{other}"))["details"]
    assert detail["roc"] and detail["importance"]
    refused(client.get(f"/api/aml/models/{other}"), 404)
    for number in trained["model_ids"].values():
        ok(client.delete(f"/api/upi/models/{number}"))
    payment = {"amount": 10, "timestamp": "2026-11-01T10:00:00", "payer_bank": "Neem Bank", "payee_bank": "Neem Bank"}
    assert "Train one first" in refused(client.post(f"{base}/predict", json=payment), 404)


def test_failed_jobs_say_why_and_stay_visible(client):
    number = bring_in(client, "upi", "short.csv", as_csv(PAYMENTS))["id"]
    job = finish(client, client.post(f"/api/upi/datasets/{number}/train", json={}))
    assert job["status"] == "failed" and "1,000 payments" in job["error"]
    assert job["id"] in {item["id"] for item in ok(client.get("/api/jobs", params={"module": "upi", "limit": 50}))}
    refused(client.get("/api/jobs/999999"), 404)


def test_history_records_filters_and_exports(client, ready):
    everything = ok(client.get("/api/history", params={"size": 100}))
    kinds = set(everything["actions"])
    assert {"dataset_imported", "analysis", "reconciliation", "anomaly_run", "report_created", "dataset_deleted"} <= kinds
    aml = ok(client.get("/api/history", params={"module": "aml", "size": 100}))
    assert aml["total"] > 0 and {row["module"] for row in aml["rows"]} == {"aml"}
    assert ok(client.get("/api/history", params={"search": "%_%"}))["total"] == 0
    text = client.get("/api/history/export", params={"module": "aml"}).content.decode("utf-8-sig")
    lines = list(csv.reader(io.StringIO(text)))
    assert len(lines) == aml["total"] + 1
    written = datetime.strptime(lines[1][0], "%Y-%m-%d %H:%M:%S")
    assert timedelta(0) <= datetime.now() - written < timedelta(hours=1), "times in the file are in this computer's time zone"


def test_health_and_settings(client):
    assert ok(client.get("/api/health"))["status"] == "ok"
    info = ok(client.get("/api/info"))
    assert [item["id"] for item in info["modules"]] == ["upi", "aml", "recon"] and info["max_upload_mb"] == 1
