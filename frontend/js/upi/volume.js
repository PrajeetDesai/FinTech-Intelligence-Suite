/* Volume monitor: is the number of payments normal for this hour and weekday? */
import { fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { figure, lines, timeLabels } from "../core/charts.js";
import { date, dateRange, dateTime, isoDay, number, percent, sentence, timeRange } from "../core/format.js";
import { empty, region, segmented, stats, table, tag } from "../core/ui.js";
import { filterParams, filterRow } from "./filters.js";
import { hourField } from "./hours.js";

export default async function render(host, page) {
  const body = h("div.stack");
  const week = h("div");
  const state = (page.state.volume ??= { sensitivity: "normal" });
  let data = null;

  // The picture stays when the data changes, so its shapes can move from the old values to the new ones.
  const field = hourField(showWeek);
  const legend = [{ label: "Payments", color: "series-1", kind: "dot" }, { label: "Expected range of a day", color: "series-1", faint: true }, { label: "Outside the expected range", color: "critical", kind: "dot" }];
  let plate = null;
  function showWeek(day) {
    const { daily, hourly } = data;
    const first = Math.max(0, Math.min(day - 3, daily.labels.length - 7));
    const days = daily.labels.slice(first, first + 7);
    const start = hourly.labels.findIndex((label) => isoDay(label) === isoDay(days[0]));
    const part = Object.fromEntries(Object.entries(hourly).map(([key, list]) => [key, list.slice(start, start + days.length * 24)]));
    fill(week, figure({ className: "bleed", title: `Hour by hour, ${dateRange(days[0], days.at(-1))}`, note: daily.labels.length > 7 ? "Select a day above to see the week around it." : null, height: 300, chart: watch(part, "hour") }));
  }
  const refresh = region(body, () => get(`upi/datasets/${page.current.id}/volume`, { ...filterParams(page), ...state }), (next) => {
    data = next;
    field.update(data);
    plate ??= figure({ title: "Every day and every hour", note: "Days stand above the horizon, their 24 hours hang below. A larger disc is an hour with more payments.", height: 700, tools: sensitivity, chart: { legend, node: () => field.node, table: () => everyHour(data) } });
    plate.dispatchEvent(new Event("redraw"));
    showWeek(field.picked);
    return draw(data, plate, week);
  });
  const sensitivity = h("div.row", h("span.quiet", "Sensitivity"), segmented("Sensitivity", [["low", "Low"], ["normal", "Normal"], ["high", "High"]], state.sensitivity, (value) => {
    state.sensitivity = value;
    refresh();
  }));
  fill(host, await filterRow(page, refresh), body);
  refresh();
}

function watch(data, unit) {
  const flagged = data.count.map((value, index) => (data.flag[index] ? value : null));
  const found = data.flag.filter(Boolean).length;
  return lines({ ...timeLabels(unit), labels: data.labels, endLabels: false,
    detail: (index) => `Expected ${number(data.low[index])} to ${number(data.high[index])}`,
    series: [
      { name: "Upper limit", values: data.high, color: "series-1", band: true, legend: false },
      { name: "Expected range", values: data.low, color: "series-1", band: true, fillTo: "-1" },
      { name: "Payments", values: data.count, color: "series-1" },
      ...(found ? [{ name: "Outside the range", values: flagged, color: "critical", marker: true }] : []),
    ] });
}

/** The same picture as a table: a row for each day, a column for each hour. */
function everyHour({ daily, hourly }) {
  const counts = new Map(hourly.labels.map((label, index) => [label.slice(0, 13), index]));
  const cell = (hour) => (day) => {
    const index = counts.get(`${isoDay(daily.labels[day])}T${String(hour).padStart(2, "0")}`);
    if (index === undefined) return "";
    return hourly.flag[index] ? h("strong", number(hourly.count[index]), h("span.sr-only", " outside the expected range")) : number(hourly.count[index]);
  };
  return { rows: daily.labels.map((_label, index) => index), columns: [
    { label: "Day", class: "nowrap", cell: (day) => date(daily.labels[day], false) }, { label: "Payments", align: "right", cell: (day) => number(daily.count[day]) },
    { label: "Expected", align: "right", class: "nowrap", cell: (day) => `${number(daily.low[day])} to ${number(daily.high[day])}` }, { label: "Outside", cell: (day) => (daily.flag[day] ? "Yes" : "") },
    ...Array.from({ length: 24 }, (_item, hour) => ({ label: `${hour}:00`, align: "right", cell: cell(hour) }))] };
}

function draw(data, plate, week) {
  const { events } = data;
  const surges = events.filter((item) => item.direction === "surge").length;
  return [
    stats([
      { label: "Average per day", value: number(data.average_per_day), sub: `${number(data.average_per_hour, 1)} per hour` },
      { label: "Busiest hour", value: number(data.peak_hour.count), sub: `payments, ${dateTime(data.peak_hour.when, false)}` },
      { label: "Unusual periods", value: number(events.length), sub: events.length ? `${surges} above and ${events.length - surges} below the expected range` : "Volume stayed in the expected range" },
    ]),
    plate, week,
    events.length ? h("section.panel.flush", h("div.panel-head", h("div", h("h3", "Unusual periods"), h("p", "Strongest first"))), table([
      { label: "When", main: true, class: "nowrap", cell: (row) => (row.unit === "day" ? dateRange(row.start, row.end) : timeRange(row.start, row.end)) },
      { label: "What", cell: (row) => tag(row.direction === "surge" ? "Surge" : "Drop", "", row.direction === "surge" ? "up" : "down") },
      { label: "Compared per", cell: (row) => sentence(row.unit) },
      { label: "Payments", align: "right", cell: (row) => number(row.count) }, { label: "Expected", align: "right", cell: (row) => number(row.expected) },
      { label: "Ratio", align: "right", cell: (row) => `${row.ratio.toFixed(1)}×` }], events, { caption: "Unusual periods" }))
      : empty("Nothing unusual", "Every hour stayed inside the expected range. Raise the sensitivity to look for smaller changes."),
    accuracy(data.check),
  ];
}

/** How well the expected level predicts weeks it has not seen. */
function accuracy({ hour, day }) {
  const rows = [["Payments per hour", hour], ["Payments per day", day]].filter(([, test]) => test).map(([name, test]) => ({ name, ...test }));
  const title = h("h3", "How close is the expected level?");
  if (!rows.length) return h("section.panel", title, h("p.quiet", "This test needs at least three weeks of payments."));
  const gain = 1 - rows[0].expected.mae / rows[0].last_week.mae;
  return h("section.panel.flush", h("div.panel-head", h("div", title, h("p", `${rows[0].weeks > 1 ? `Each of the last ${rows[0].weeks} weeks` : "The last week"} was predicted from the payments before it and then compared with what happened.`))),
    table([
      { label: "", main: true, cell: (row) => row.name }, { label: "Average level", align: "right", cell: (row) => number(row.average, 1) },
      { label: "Average miss (MAE)", align: "right", cell: (row) => number(row.expected.mae, 1) }, { label: "Miss with large ones counting more (RMSE)", align: "right", cell: (row) => number(row.expected.rmse, 1) },
      { label: "MAE if last week is repeated", align: "right", cell: (row) => number(row.last_week.mae, 1) }, { label: "RMSE if last week is repeated", align: "right", cell: (row) => number(row.last_week.rmse, 1) }], rows, { caption: "Test of the expected level" }),
    h("p.panel-note", gain > 0 ? `Per hour, the expected level misses by ${percent(gain, 0)} less than simply repeating the week before.` : "Per hour, repeating the week before would have been at least as close, so treat the expected range with care."));
}
