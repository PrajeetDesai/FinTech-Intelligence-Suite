/* UPI trends: volume and value as a landscape with its reflection, and the failure rate split by any column. */
import { fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { columns, figure, lines, timeLabels } from "../core/charts.js";
import { inline, moneyShort, moneyTick, number, percent, percentTick, tick } from "../core/format.js";
import { bar, panel, region, segmented, select, stats, table } from "../core/ui.js";
import { filterParams, filterRow } from "./filters.js";
import { landscape, ranges } from "./ridge.js";

const NAMES = { payer_bank: "Payer bank", payee_bank: "Payee bank", psp_app: "UPI app", txn_type: "Payment type", merchant_category: "Merchant category", network_type: "Network", device_type: "Device",
  state: "State", amount_band: "Amount", hour_band: "Time of day" };

const FEW = 30;
const thin = (item) => item.count < FEW;
const total = (list) => list.reduce((sum, value) => sum + value, 0);

export default async function render(host, page) {
  const body = h("div.stack");
  const state = (page.state.trends ??= { granularity: "auto", dimension: null });
  const refresh = region(body, () => get(`upi/datasets/${page.current.id}/trends`, { ...filterParams(page), ...state }), draw);
  const filters = await filterRow(page, refresh);
  const { columns: usable } = await page.state.options;
  state.dimension ??= usable.includes("psp_app") ? "psp_app" : usable[0];
  const grouping = segmented("Group time by", [["auto", "Automatic"], ["hour", "Hour"], ["day", "Day"], ["week", "Week"]], state.granularity, (value) => {
    state.granularity = value;
    refresh();
  });
  const splitting = h("div.field", select(usable.map((name) => [name, `By ${inline(NAMES[name])}`]), state.dimension, { "aria-label": "Split by", onchange: (event) => {
    state.dimension = event.target.value;
    refresh();
  } }));

  // The two pictures stay when the data changes, so their shapes can move from the old values to the new ones.
  let land = null;
  let range = null;
  function draw(data) {
    const scenery = { land: landOf(data), range: rangeOf(data) };
    if (land) {
      land.update(scenery.land);
      range.update(scenery.range);
    } else {
      land = landscape(scenery.land);
      range = ranges(scenery.range);
      land.figure = figure({ className: "bleed", title: "Payments, and their value below", note: "Red at the foot of the range are the failed payments. The value has its own scale.", tools: grouping, chart: { node: () => land.node, table: () => landTable(land.data) } });
      range.figure = figure({ title: "Failure rate", tools: splitting, chart: { node: () => range.node, table: () => rangeTable(range.data) } });
    }
    [land.data, range.data] = [scenery.land, scenery.range];
    const { split, breakdown, smooth } = { ...data, smooth: { hour: "24 hours", day: "7 days", week: "4 weeks" }[data.series.granularity] };
    const words = range.figure.querySelector(".panel-head");
    words.querySelector("h3").textContent = `Failure rate by ${inline(data.dimension_label)}`;
    (words.querySelector("p") ?? words.firstChild.appendChild(h("p"))).textContent = `Average over ${smooth}. Whatever rises above the usual ${percent(range.data.usual)}, the dashed line, stands in the light.${breakdown.length > split.series.length ? ` The ${split.series.length} largest are shown.` : ""}`;
    for (const item of [land, range]) item.figure.dispatchEvent(new Event("redraw"));
    return [facts(data), land.figure, h("div.grid", h("div", { class: "s7" }, range.figure), h("div", { class: "s5" }, members(data)), ...profile(data))];
  }

  fill(host, filters, body);
  refresh();
}

function landOf({ series }) {
  const unit = series.granularity;
  return { labels: series.labels, when: timeLabels(unit), above: { name: `Payments per ${unit}`, noun: "payments", values: series.count, format: number, tick }, part: { values: series.failed, format: (value) => `${number(value)} failed` },
    below: { name: `Value per ${unit}`, values: series.value, format: moneyShort, tick: moneyTick } };
}
function landTable({ labels, when, above, part, below }) {
  return { rows: labels.map((_label, index) => index), columns: [{ label: "Date", cell: (index) => when.xLong(labels[index]) }, { label: "Payments", align: "right", cell: (index) => number(above.values[index]) },
    { label: "Failed", align: "right", cell: (index) => number(part.values[index]) }, { label: "Value", align: "right", cell: (index) => moneyShort(below.values[index]) }] };
}
function rangeOf({ series, split, breakdown }) {
  const rate = new Map(breakdown.map((item) => [item.name, item.failure_rate]));
  return { labels: split.labels, when: timeLabels(series.granularity), usual: total(series.failed) / Math.max(1, total(series.count)), format: percent, rows: split.series.map((item) => ({ name: item.name, values: item.failure_rate, rate: rate.get(item.name) ?? null })) };
}
const rangeTable = ({ labels, when, rows }) => ({ rows: labels.map((_label, index) => index), columns: [{ label: "Date", cell: (index) => when.xLong(labels[index]) }, ...rows.map((row) => ({ label: row.name, align: "right", cell: (index) => percent(row.values[index]) }))] });

function facts({ series }) {
  const when = timeLabels(series.granularity);
  const unit = series.granularity;
  const best = series.count.indexOf(Math.max(...series.count));
  const costly = series.value.indexOf(Math.max(...series.value));
  return stats([
    { label: `Busiest ${unit}`, value: number(series.count[best]), sub: `payments, ${when.xLong(series.labels[best])}` },
    { label: `Highest value in one ${unit}`, value: moneyShort(series.value[costly]), sub: when.xLong(series.labels[costly]) },
    { label: `Average per ${unit}`, value: number(total(series.count) / series.count.length), sub: `${moneyShort(total(series.value) / series.value.length)} in value` },
    { label: "Failure rate", value: percent(total(series.failed) / total(series.count)), sub: `${number(total(series.failed))} failed payments` },
  ]);
}

function members({ breakdown, dimension_label: name }) {
  const most = Math.max(...breakdown.map((item) => item.count));
  return panel(`Every ${inline(name)}`, breakdown.length === 15 ? "The 15 largest" : null, table([
    { label: name, cell: (row) => row.name }, { label: "Payments", cell: (row) => bar(row.count / most, `${number(row.count)} (${percent(row.share, 0)})`) },
    { label: "Value", align: "right", cell: (row) => moneyShort(row.value) }, { label: "Failure rate", align: "right", cell: (row) => percent(row.failure_rate) }], breakdown));
}

function profile({ profile: day, amounts }) {
  const hours = day.hours.map((hour) => `${String(hour).padStart(2, "0")}:00`);
  const bands = { labels: amounts.map((item) => item.name), xName: "Amount", x: short, xLong: String };
  return [
    figure({ className: "s4", title: "An average day", note: "Payments per hour", height: 250, chart: lines({ labels: hours, xName: "Hour", endLabels: false, format: (value) => number(value, 1),
      series: [{ name: "Weekday", values: day.weekday, color: "series-1" }, { name: "Weekend", values: day.weekend, color: "series-2" }] }) }),
    figure({ className: "s4", title: "Payments by amount", height: 285, chart: columns({ ...bands, series: [{ name: "Payments", values: amounts.map((item) => item.count), color: "series-1" }] }) }),
    figure({ className: "s4", title: "Failure rate by amount", note: amounts.some(thin) ? `Grey columns rest on fewer than ${FEW} payments` : null, height: 260, chart: columns({ ...bands, tick: percentTick, format: percent,
      detail: (index) => `${number(amounts[index].count)} payments`, colorAt: (index) => (thin(amounts[index]) ? "neutral-mark" : null), series: [{ name: "Failure rate", values: amounts.map((item) => item.failure_rate), color: "series-1" }] }) }),
  ];
}

/** "₹500 to 1K" becomes "500–1K" so that every band fits under its column. */
const short = (label) => label.replace("Under ₹", "<").replace("Over ₹", ">").replace("₹", "").replace(" to ", "–");
