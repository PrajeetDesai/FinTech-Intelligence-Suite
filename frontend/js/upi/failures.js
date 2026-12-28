/* Failure patterns: causes, risky combinations and suspected outages. */
import { fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { minutes, moneyShort, number, percent, plural, timeRange } from "../core/format.js";
import { bar, empty, region, stats, table } from "../core/ui.js";
import { filterParams, filterRow } from "./filters.js";
import { strata } from "./overview.js";

export default async function render(host, page) {
  const body = h("div.stack");
  const refresh = region(body, () => get(`upi/datasets/${page.current.id}/patterns`, filterParams(page)), draw);
  fill(host, await filterRow(page, refresh), body);
  refresh();
}

function draw({ reasons, segments, outages }) {
  const total = reasons.reduce((sum, item) => sum + item.count, 0);
  const technical = reasons.filter((item) => item.kind === "Technical").reduce((sum, item) => sum + item.count, 0);
  const found = segments.segments;
  const top = Math.max(...found.map((item) => item.failure_rate), 0.0001);
  return [
    stats([
      total > 0 && { label: "Technical failures", value: percent(technical / total, 0), sub: `${number(technical)} of ${plural(total, "failure")}. A bank, app or network can fix these.` },
      { label: "Risky combinations", value: number(found.length), sub: `out of ${number(segments.tested)} that were tested` },
      { label: "Suspected outages", value: number(outages.length), sub: outages.length ? `about ${number(outages.reduce((sum, item) => sum + item.extra_failures, 0))} extra failures` : "No bank had a sudden burst of failures" },
    ]),
    h("div.grid",
      reasons.length > 0 && h("section.panel", { class: "s5" }, h("div.panel-head", h("h3", "Reasons")), strata(reasons)),
      h("section.panel.flush", { class: reasons.length ? "s7" : "s12" }, h("div.panel-head", h("div", h("h3", "Suspected outages"), h("p", "Short periods in which one bank failed far more often than it usually does"))),
        outages.length ? table([
          { label: "Bank", main: true, cell: (row) => [h("strong", row.bank), h("div.small.quiet", row.side === "payer" ? "paying" : "receiving")] },
          { label: "When", cell: (row) => [timeRange(row.start, row.end), h("div.small.quiet", minutes(row.minutes))] },
          { label: "Failed", align: "right", cell: (row) => [`${row.failed} of ${row.transactions}`, h("div.small.quiet", `usually ${percent(row.usual_rate)}`)] },
          { label: "Main reason", cell: (row) => [row.main_reason ?? "Not recorded", h("div.small.quiet", `${moneyShort(row.value_affected)} affected`)] }], outages, { caption: "Suspected outages" })
          : h("div.empty", h("p", "No bank had a sudden burst of failures in this period.")))),
    found.length ? h("section.panel.flush", h("div.panel-head", h("div", h("h3", "Combinations that fail more often"),
      h("p", `Groups of at least ${segments.min_support} payments whose failure rate is clearly above the average of ${percent(segments.overall_rate)}. Chance findings are filtered out by correcting for the number of groups tested.`))), table([
      { label: "Payments where", main: true, class: "wide", cell: (row) => h("div.conditions", row.conditions.map((item) => h("span.tag", h("span.quiet", `${item.label} `), item.value))) },
      { label: "Payments", align: "right", cell: (row) => number(row.transactions) },
      { label: "Failure rate", cell: (row) => bar(row.failure_rate / top, percent(row.failure_rate)) },
      { label: "Against average", align: "right", cell: (row) => `${row.times_average.toFixed(1)}×` },
      { label: "Extra failures", align: "right", cell: (row) => number(row.extra_failures) }, { label: "Main reason", cell: (row) => row.main_reason ?? "" }], found, { caption: "Combinations that fail more often" }))
      : empty("No combination stands out", "No group of payments fails clearly more often than the average."),
  ];
}
