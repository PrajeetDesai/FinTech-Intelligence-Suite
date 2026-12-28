/* UPI overview: the day on a dial, headline figures, daily volume, causes and weekly rhythm. */
import { fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { columns, figure, lines, timeLabels } from "../core/charts.js";
import { milliseconds, moneyShort, number, percent, percentTick, tick } from "../core/format.js";
import { icon } from "../core/icons.js";
import { heatFigure } from "../core/heat.js";
import { bar, panel, region, stats, table, tally } from "../core/ui.js";
import { dayDial } from "./dial.js";
import { filterParams, filterRow } from "./filters.js";

export default async function render(host, page) {
  const body = h("div.stack");
  let dial = null;
  const words = h("div.dial-words");
  const refresh = region(body, () => get(`upi/datasets/${page.current.id}/overview`, filterParams(page)), (data) => {
    fill(words, headline(data));
    if (dial) dial.update(data.heatmap);
    else {
      dial = dayDial(data.heatmap);
      page.raise(h("div.dial-scene", h("div.dial-side", words, dial.desk), h("div.dial-stage", dial.canvas, dial.list)));
    }
    return draw(data);
  });
  fill(host, await filterRow(page, refresh), body);
  await refresh();
}

/** goodWhen: "up" or "down". unit: how to write the difference. */
function delta(value, text, goodWhen) {
  if (!value) return null;
  const better = goodWhen && (value > 0 === (goodWhen === "up"));
  return h("span.delta", { class: goodWhen ? (better ? "better" : "worse") : "" }, icon(value > 0 ? "up" : "down"), text);
}

function headline({ headline: top, change }) {
  return [
    h("p.giant", h("strong", tally(top.success_rate, percent)), h("span", "of payments succeeded")),
    h("p.dial-note", top.technical_rate === null ? `${percent(top.failure_rate)} failed.` : `${percent(top.failure_rate)} failed: ${percent(top.technical_rate)} for technical reasons, ${percent(top.business_rate)} declined.`,
      change && [" ", delta(change.failure_rate, `Failure rate ${change.failure_rate > 0 ? "up" : "down"} ${Math.abs(change.failure_rate * 100).toFixed(1)} points in the ${change.label}`, "down")]),
  ];
}

function draw(data) {
  const { headline: top, change, series } = data;
  const when = timeLabels(series.granularity);
  const unit = { hour: "hour", day: "day", week: "week" }[series.granularity];
  const share = (value) => `${value > 0 ? "+" : "−"}${Math.abs(value * 100).toFixed(1)}%`;
  const smooth = { hour: "24 hours", day: "7 days", week: "4 weeks" }[series.granularity];
  return [
    stats([
      { label: "Payments", value: number(top.transactions), sub: change && delta(change.transactions, `${share(change.transactions)} on the week before`) },
      { label: "Value", value: moneyShort(top.value), sub: change && delta(change.value, `${share(change.value)} on the week before`) },
      { label: "Average payment", value: moneyShort(top.average_amount) },
      { label: "Failed payments", value: number(top.failed), sub: `worth ${moneyShort(top.failed_value)}` },
      top.median_response !== null && { label: "Usual response time", value: milliseconds(top.median_response), sub: `1 in 20 takes longer than ${milliseconds(top.p95_response)}` },
      top.payers && { label: "Payers", value: number(top.payers), sub: `${number(top.transactions / top.payers, 1)} payments each` },
    ]),
    h("div.grid",
      data.insights.length > 0 && h("section", { class: "s6" }, h("h2", "What stands out"), h("ul.insights.top-gap", data.insights.map((item) => h("li", item.text, h("a", { href: `#${item.section}` }, "See why"))))),
      data.reasons.length > 0 && h("section", { class: "s6" }, h("h2", "What lies under the failures"), h("p.quiet.top-note", "Technical causes belong to a bank, app or network. The others are declines."), strata(data.reasons))),
    figure({ className: "bleed", title: `Payments per ${unit}`, note: "Failed payments hang below the line, on the same scale.", height: 330, chart: columns({ ...when, labels: series.labels, stacked: true, tight: series.labels.length > 60, mirror: true, min: -Math.max(...series.failed) * 1.3,
      tick: (value) => tick(Math.abs(value)), format: (value) => number(Math.abs(value)),
      series: [{ name: "Succeeded", values: series.succeeded, color: "series-1" }, { name: "Failed", values: series.failed.map((value) => -value), color: "critical" }] }) }),
    h("div.grid",
      figure({ className: "s6", title: "Failure rate", note: `Dashed line: average over ${smooth}`, height: 260, chart: lines({ ...when, labels: series.labels, tick: percentTick, format: percent, endLabels: false,
        series: [{ name: `Each ${unit}`, values: series.failure_rate, color: "series-1", area: true }, { name: `Average of ${smooth}`, values: series.failure_rate_smooth, color: "series-2", dash: true }] }) }),
      heatFigure({ className: "s6", title: "The week, hour by hour", rows: data.heatmap.weekdays, columns: Array.from({ length: 24 }, (_item, hour) => hour), wide: true,
        columnName: (hour) => `${String(hour).padStart(2, "0")}:00`, views: [
          { label: "Payments", values: data.heatmap.count, format: (value) => number(value) },
          { label: "Failure rate", values: data.heatmap.failure_rate, counts: data.heatmap.count, minimum: 20, format: (value) => percent(value) }] }),
      data.types.length > 0 && h("div", { class: "s12" }, panel("By payment type", null, table([
        { label: "Type", cell: (row) => row.name }, { label: "Payments", cell: (row) => bar(row.share, `${number(row.count)} (${percent(row.share, 0)})`) },
        { label: "Value", align: "right", cell: (row) => moneyShort(row.value) }, { label: "Failure rate", align: "right", cell: (row) => percent(row.failure_rate) }], data.types)))),
  ];
}

const KINDS = { Technical: "series-2", Business: "series-1" };
/** The causes as layers in the ground: the thicker the layer, the more failures. The colour says who can do something about it. */
export function strata(reasons) {
  const kinds = Object.keys(KINDS).filter((kind) => reasons.some((item) => item.kind === kind));
  const names = { Technical: "Technical", Business: "Declined" };
  return h("div", kinds.length > 1 && h("div.legend", kinds.map((kind) => h("span", h("i", { vars: { "--key": `var(--${KINDS[kind]})` } }), names[kind]))),
    h("ol.strata", reasons.map((item) => h("li", { vars: { "--share": item.share, "--layer": `var(--${KINDS[item.kind] ?? "neutral-mark"})` } }, h("i", { "aria-hidden": "true" }),
      h("span", item.reason, h("small", ` ${names[item.kind] ?? item.kind}`)), h("strong", `${number(item.count)} (${percent(item.share, 0)})`)))));
}
