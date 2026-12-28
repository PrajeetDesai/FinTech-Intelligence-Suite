/* The list of payments, with search, sorting and export. */
import { debounce, fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { dateTime, milliseconds, money, NONE } from "../core/format.js";
import { button, facts, pagedTable, sheet, tag } from "../core/ui.js";
import { createReport } from "../shared/reports-section.js";
import { filterParams, filterRow, reportFilters } from "./filters.js";
import { route } from "./route.js";

const resultTag = (status) => (status === "FAILED" ? tag("Failed", "critical", "close") : tag("Success", "good"));

export default async function render(host, page) {
  const { id } = page.current;
  let search = "";
  const list = pagedTable({
    noun: ["payment"], sort: "timestamp",
    load: ({ page: at, size, sort, descending }) => get(`upi/datasets/${id}/transactions`, { ...filterParams(page), page: at, size, sort, descending, search }),
    columns: [
      { label: "Time", sort: "timestamp", class: "nowrap", cell: (row) => dateTime(row.timestamp, false) }, { label: "Transaction", main: true, class: "nowrap", cell: (row) => row.txn_id },
      { label: "Amount", sort: "amount", align: "right", cell: (row) => money(row.amount, true) }, { label: "Result", sort: "status", cell: (row) => [resultTag(row.status), row.failure_reason && h("div.small.quiet", row.failure_reason)] },
      { label: "From", sort: "payer_bank", cell: (row) => [row.payer_bank, h("div.small.quiet", row.payer_id)] }, { label: "To", sort: "payee_bank", cell: (row) => [row.payee_bank, h("div.small.quiet", row.payee_id)] },
      { label: "App", cell: (row) => row.psp_app ?? NONE }, { label: "Response", sort: "response_ms", align: "right", cell: (row) => milliseconds(row.response_ms) }],
    onrow: showPayment, rowLabel: (row) => `Details of ${row.txn_id}`, caption: "Payments",
  });
  const box = h("input.input", { type: "search", placeholder: "Search by transaction, payer or payee", "aria-label": "Search payments", oninput: debounce(() => {
    search = box.value;
    list.restart();
  }) });
  const send = (format) => (event) => createReport("upi", { dataset_id: id, kind: "transactions", format, filters: reportFilters(page) }, event.currentTarget);
  fill(host, await filterRow(page, list.restart, { status: true }), h("section.panel.flush", h("div.toolbar", box, h("div.row", button("CSV", { icon: "download", small: true, "aria-label": "Download the filtered payments as CSV", onclick: send("csv") }),
    button("Excel", { icon: "download", small: true, "aria-label": "Download the filtered payments as Excel", onclick: send("xlsx") }))), list.node));
}

export function showPayment(row) {
  sheet(row.txn_id, dateTime(row.timestamp), [route(row, resultTag(row.status)), row.reasons && h("div", h("h3", "Why it was flagged"), h("ul.bullets", row.reasons.map((text) => h("li", text)))),
    facts([row.failure_reason && ["Failure reason", row.failure_reason], row.score !== undefined && ["Unusualness", `${row.score.toFixed(0)} out of 100`], row.psp_app && ["UPI app", row.psp_app], row.txn_type && ["Payment type", row.txn_type],
      row.merchant_category && ["Merchant category", row.merchant_category], row.device_type && ["Device", row.device_type], row.network_type && ["Network", row.network_type], row.state && ["State", row.state],
      row.response_ms !== null && ["Response time", milliseconds(row.response_ms)]])]);
}
