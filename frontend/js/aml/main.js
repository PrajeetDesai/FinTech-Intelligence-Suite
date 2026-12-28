/* AML Graph Intelligence: its sections and what the frame needs to know about it. */
import { h } from "../core/dom.js";
import { get } from "../core/api.js";
import { dateRange, plural } from "../core/format.js";
import { startProject } from "../core/project-page.js";
import { stamp } from "../core/ui.js";
import { reportsSection } from "../shared/reports-section.js";
import { analysisOf } from "./shared.js";

startProject({
  module: "aml",
  first: "Transfers",
  sections: {
    overview: { load: () => import("./overview.js"), scene: true },
    network: { load: () => import("./network.js"), scene: true },
    alerts: { load: () => import("./alerts.js") },
    accounts: { load: () => import("./accounts.js") },
    rules: { load: () => import("./rules.js") },
    data: { always: true, load: () => import("../shared/data-section.js") },
    reports: { always: true, load: async () => ({ default: reportsSection({
      request: (page) => ({ dataset_id: page.current.id }),
      scope: (page) => (page.current ? `New reports cover the latest analysis of ${page.current.name}. Every report repeats that alerts need human review.` : ""),
      skip: { case: () => ["Open an alert to create its case report. ", h("a", { href: "#alerts" }, "Go to alerts")] },
    }) }) },
  },
  list: () => get("aml/datasets"),
  itemLabel: "Dataset",
  waiting: "Reading the transfers",
  itemName: (item) => item.name,
  sourceLine: (item) => [stamp(item.origin), h("span.serial", `${plural(item.row_count, "transfer")}, ${dateRange(item.period_start, item.period_end)}`)],
  opened: (page) => page.current && analysisOf(page).catch(() => {}),
  find: async (page, text) => {
    const found = await analysisOf(page);
    if (!found) return [];
    const base = `aml/analyses/${found.analysis.id}`;
    const [accounts, alerts] = await Promise.all([get(`${base}/accounts`, { search: text, size: 5 }), get(`${base}/alerts`, { search: text, size: 5 })]);
    return [...accounts.rows.map((row) => ({ label: row.account, hint: `Account, score ${row.risk_score.toFixed(0)}`, run: () => page.go("accounts", row.account) })),
      ...alerts.rows.map((row) => ({ label: row.title, hint: `${row.code}, ${row.pattern_label.toLowerCase()}`, run: () => page.go("alerts", row.id) }))];
  },
  blank: { title: "No transfers yet", text: "Load the bundled sample, or add a CSV or Excel file of synthetic account-to-account transfers." },
});
