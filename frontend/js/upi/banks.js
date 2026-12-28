/* Banks: who pays whom, the ranking of each side, bank pairs and a detail sheet for each bank. */
import { fill, h, svg } from "../core/dom.js";
import { get } from "../core/api.js";
import { figure, lines, timeLabels } from "../core/charts.js";
import { inline, milliseconds, moneyShort, number, percent, percentTick, plural } from "../core/format.js";
import { heatFigure } from "../core/heat.js";
import { bar, empty, loading, panel, region, report, segmented, sheet, stats, table, tag } from "../core/ui.js";
import { filterParams, filterRow } from "./filters.js";
import { strata } from "./overview.js";
import { bankStrings, pairTable } from "./strings.js";

const STANDING = { worse: ["Above average", "serious", "up"], better: ["Below average", "good", "down"], average: ["Average", "", ""] };

export default async function render(host, page) {
  const body = h("div.stack");
  const state = (page.state.banks ??= { side: "payer", sort: "transactions", descending: true });
  const path = `upi/datasets/${page.current.id}/banks`;
  const of = (side) => get(path, { ...filterParams(page), side });
  const refresh = region(body, () => Promise.all([of("payer"), of("payee"), get(`${path}/matrix`, filterParams(page))]), ([payer, payee, matrix]) => {
    if (!payer.banks.length) return empty("No payments match", "Change or clear the filters to see the banks again.");
    const both = { payer, payee };
    const ranking = h("div");
    const drawRanking = () => {
      const data = both[state.side];
      const rows = [...data.banks].sort((a, b) => (state.descending ? -1 : 1) * ((a[state.sort] ?? 0) < (b[state.sort] ?? 0) ? -1 : 1));
      const top = Math.max(...data.banks.map((item) => item.failure_high));
      const peak = Math.max(...data.banks.flatMap((item) => item.weekly_failure_rate.filter((value) => value !== null)));
      fill(ranking, table([
        { label: state.side === "payer" ? "Payer bank" : "Payee bank", main: true, class: "nowrap", cell: (row) => h("strong", row.bank) },
        { label: "Payments", sort: "transactions", align: "right", cell: (row) => [number(row.transactions), h("div.small.quiet", percent(row.share))] },
        { label: "Success", sort: "success_rate", align: "right", cell: (row) => percent(row.success_rate) },
        { label: "Failure rate", sort: "failure_rate", cell: (row) => rangeMark(row, top, data.overall_failure_rate) },
        { label: "Against the rest", cell: (row) => tag(...STANDING[row.standing]) },
        { label: "Technical", sort: "technical_rate", align: "right", cell: (row) => percent(row.technical_rate) },
        { label: "Declined", sort: "business_rate", align: "right", cell: (row) => percent(row.business_rate) },
        { label: "Response", sort: "median_response", align: "right", cell: (row) => milliseconds(row.median_response) },
        { label: "Week by week", cell: (row) => spark(row.weekly_failure_rate, peak) },
      ], rows, { sort: { key: state.sort, descending: state.descending }, caption: "Bank performance", rowLabel: (row) => `Details of ${row.bank}`,
        onsort: (key) => {
          state.descending = key === state.sort ? !state.descending : true;
          state.sort = key;
          drawRanking();
        }, onrow: (row) => detail(state.side, row.bank).catch(report) }));
    };
    drawRanking();
    const flights = matrix.payer_banks.length > 0 && matrix.payee_banks.length > 0 && figure({ className: "bleed", title: "Who pays whom", note: "The thickness of a ribbon is the number of payments, the depth of its colour the failure rate. Select a bank for details.",
      chart: { node: () => bankStrings({ matrix, sides: { payer: payer.banks, payee: payee.banks }, onpick: (side, bank) => detail(side, bank).catch(report) }), table: () => pairTable(matrix) } });
    return [
      flights,
      h("section.panel.flush", h("div.panel-head", h("div", h("h3", "Bank ranking"), h("p", `The bar shows the failure rate, the thin line its likely range, and the dashed mark the overall rate of ${percent(payer.overall_failure_rate)}. Select a bank for details.`)),
        segmented("Side of the payment", [["payer", "Payer banks"], ["payee", "Payee banks"]], state.side, (side) => {
          state.side = side;
          drawRanking();
        })), ranking),
      matrix.payer_banks.length > 1 && heatFigure({ title: "Which bank pairs fail most", note: "Payer banks down the side, payee banks along the top. Blank pairs have too few payments to judge.", rows: matrix.payer_banks, columns: matrix.payee_banks, slanted: true, showNumbers: true,
        views: [{ label: "Failure rate", values: matrix.failure_rate, counts: matrix.count, minimum: matrix.min_count, format: percent, short: (value) => (value * 100).toFixed(1) },
          { label: "Payments", values: matrix.count, format: number, short: number }] }),
    ];
  });

  async function detail(side, bank) {
    const inside = h("div.stack", loading());
    sheet(bank, side === "payer" ? "As the bank the money leaves" : "As the bank the money goes to", inside);
    const data = await get(`${path}/detail`, { ...filterParams(page), bank, side });
    const when = timeLabels(data.series.granularity);
    const other = side === "payer" ? "Payee bank" : "Payer bank";
    const top = data.headline;
    fill(inside, stats([{ label: "Succeeded", value: percent(top.success_rate), sub: plural(top.transactions, "payment") }, { label: "Value", value: moneyShort(top.value), sub: `${moneyShort(top.failed_value)} failed` },
      { label: "Usual response", value: milliseconds(top.median_response), sub: `slowest 5%: ${milliseconds(top.p95_response)}` }]),
    figure({ title: "Failure rate over time", note: "7-day average, or 24 hours in a short period", height: 210, chart: lines({ ...when, labels: data.series.labels, tick: percentTick, format: percent, series: [{ name: "Failure rate", values: data.series.failure_rate_smooth, color: "series-1", area: true }] }) }),
    figure({ title: "Failure rate by hour", note: "Hours with too few payments are left out", height: 220, chart: lines({ labels: data.hours.map((_value, hour) => `${String(hour).padStart(2, "0")}:00`), xName: "Hour", tick: percentTick, format: percent,
      series: [{ name: bank, values: data.hours, color: "series-1" }, { name: "All banks", values: data.overall_hours, color: "neutral-mark", dash: true }] }) }),
    data.reasons.length > 0 && panel("Reasons", null, strata(data.reasons)),
    data.other_banks.length > 0 && panel(`By ${inline(other)}`, null, rates(other, data.other_banks)), data.apps.length > 0 && panel("By UPI app", null, rates("App", data.apps)));
  }

  fill(host, await filterRow(page, refresh), body);
  refresh();
}

function rates(name, rows) {
  const top = Math.max(...rows.map((row) => row.failure_rate ?? 0), 0.0001);
  return table([{ label: name, cell: (row) => row.name }, { label: "Payments", align: "right", cell: (row) => number(row.count) }, { label: "Failure rate", cell: (row) => bar((row.failure_rate ?? 0) / top, percent(row.failure_rate)) }], rows);
}

/** Bar for the rate, thin line for its confidence range, dashed mark for the overall rate. */
function rangeMark(row, top, overall) {
  const x = (value) => (value / top) * 120;
  return h("div.range-mark", svg("svg", { viewBox: "0 0 122 18", width: 122, height: 18, "aria-hidden": "true" },
    svg("path", { class: "range-bar", d: `M0 4h${Math.max(0, x(row.failure_rate) - 3)}q3 0 3 3v4q0 3 -3 3H0Z` }),
    svg("line", { class: "range-line", x1: x(row.failure_low), x2: x(row.failure_high), y1: 9, y2: 9 }),
    svg("line", { class: "range-overall", x1: x(overall), x2: x(overall), y1: 0, y2: 18 })), h("span.num", { title: `Likely between ${percent(row.failure_low)} and ${percent(row.failure_high)}` }, percent(row.failure_rate)));
}

function spark(values, peak) {
  const known = values.map((value, index) => [index, value]).filter(([, value]) => value !== null);
  if (known.length < 2) return "";
  const at = ([index, value]) => `${((index / (values.length - 1)) * 84 + 3).toFixed(1)} ${(21 - (value / peak) * 18).toFixed(1)}`;
  return svg("svg.spark", { viewBox: "0 0 90 24", width: 90, height: 24, role: "img", "aria-label": `Weekly failure rate: ${known.map(([, value]) => percent(value)).join(", ")}` },
    svg("path", { d: `M${known.map(at).join("L")}` }), svg("circle", { cx: at(known.at(-1)).split(" ")[0], cy: at(known.at(-1)).split(" ")[1], r: 2.6 }));
}
