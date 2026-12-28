/* Automated Financial Reconciliation: its sections. Here the thing being looked at is a run, not a dataset. */
import { h } from "../core/dom.js";
import { get } from "../core/api.js";
import { ago, money, percent, plural } from "../core/format.js";
import { startProject } from "../core/project-page.js";
import { button, empty, stamp } from "../core/ui.js";
import { reportsSection } from "../shared/reports-section.js";
import { legOf, runOf } from "./shared.js";

startProject({
  module: "recon",
  first: "Reconcile",
  sections: {
    overview: { load: () => import("./overview.js"), scene: true },
    results: { load: () => import("./results.js") },
    run: { always: true, load: () => import("./run.js") },
    model: { always: true, load: () => import("./model.js") },
    data: { always: true, load: () => import("../shared/data-section.js") },
    reports: { always: true, load: async () => ({ default: reportsSection({
      request: (page) => ({ run_id: page.current.id }),
      scope: (page) => (page.current ? `New reports cover every file pair of ${page.current.name}. For one pair, use the buttons on the Results page.` : ""),
    }) }) },
  },
  list: () => get("recon/runs"),
  itemLabel: "Comparison",
  waiting: "Reading the comparison",
  itemName: (item) => item.name,
  sourceLine: (item) => {
    const { files, match_rate: rate } = item.summary;
    const origins = new Set(files.map((file) => file.origin));
    return [[...origins].sort().map(stamp), h("span.serial", `${plural(files.length, "file")}, ${percent(rate)} matched, compared ${ago(item.created_at)}`)];
  },
  opened: (page) => page.current && runOf(page).catch(() => null),
  find: async (page, text) => {
    const leg = legOf(page, await runOf(page));
    const { rows } = await get(`recon/legs/${leg.id}/results`, { search: text, size: 6 });
    return rows.map((row) => {
      const side = row.left_row === null ? "right" : "left";
      return { label: row[`${side}_reference`] ?? `Row ${row[`${side}_row`]}`, hint: `${row.status_label}, ${money(row[`${side}_amount`])}`, run: () => {
        page.state.results = { view: "all", search: text };
        page.go("results");
      } };
    });
  },
  blank: { title: "Nothing to compare yet", text: "Load the bundled bank statement, ledger and gateway files, or add two or more CSV or Excel files of your own." },
  ready: async (page) => {
    const files = await get("recon/datasets");
    return files.length > 1 && empty("Your files are ready to compare", `${plural(files.length, "file")} can be matched against each other. Choose which ones, and how strict the matching should be.`,
      button("Set up a comparison", { kind: "primary", onclick: () => page.go("run") }));
  },
});
