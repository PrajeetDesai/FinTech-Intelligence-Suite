/* UPI Transaction Intelligence: its sections and what the frame needs to know about it. */
import { h } from "../core/dom.js";
import { get } from "../core/api.js";
import { dateRange, dateTime, money, plural } from "../core/format.js";
import { startProject } from "../core/project-page.js";
import { stamp } from "../core/ui.js";
import { describeFilters, reportFilters } from "./filters.js";
import { reportsSection } from "../shared/reports-section.js";

startProject({
  module: "upi",
  first: "UPI payments",
  sections: {
    overview: { load: () => import("./overview.js"), scene: true },
    trends: { load: () => import("./trends.js") },
    volume: { load: () => import("./volume.js") },
    banks: { load: () => import("./banks.js") },
    failures: { load: () => import("./failures.js") },
    unusual: { load: () => import("./unusual.js") },
    predict: { load: () => import("./predict.js") },
    payments: { load: () => import("./payments.js") },
    data: { always: true, load: () => import("../shared/data-section.js") },
    reports: { always: true, load: async () => ({ default: reportsSection({
      request: (page) => ({ dataset_id: page.current.id, filters: reportFilters(page) }),
      scope: (page) => (page.current ? `New reports cover ${page.current.name}${describeFilters(page) ? `, filtered by ${describeFilters(page)}` : ""}.` : ""),
    }) }) },
  },
  list: () => get("upi/datasets"),
  itemLabel: "Dataset",
  waiting: "Reading the payments",
  itemName: (item) => item.name,
  sourceLine: (item) => [stamp(item.origin), h("span.serial", `${plural(item.row_count, "payment")}, ${dateRange(item.period_start, item.period_end)}`)],
  find: async (page, text) => {
    const { rows } = await get(`upi/datasets/${page.current.id}/transactions`, { search: text, size: 6 });
    return rows.map((row) => ({ label: row.txn_id, hint: `${money(row.amount)} from ${row.payer_bank} to ${row.payee_bank}, ${dateTime(row.timestamp)}`, run: async () => (await import("./payments.js")).showPayment(row) }));
  },
  blank: { title: "No payments yet", text: "Load the bundled sample, or add a CSV or Excel file of synthetic UPI payments." },
});
