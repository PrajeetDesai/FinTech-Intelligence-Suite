/* Reconciliation overview: how much matched, what is still open, and why. */
import { fill, h } from "../core/dom.js";
import { columns, figure, lines, timeLabels } from "../core/charts.js";
import { join, money, moneyShort, moneyTick, number, percent, plural } from "../core/format.js";
import { bar, barList, button, facts, segmented, stats, table } from "../core/ui.js";
import { conjunction } from "./coins.js";
import { recordFlow } from "./flow.js";
import { groupTag, legColor, legOf, legSwitch, runOf } from "./shared.js";

export default async function render(host, page) {
  const run = await runOf(page);
  const { summary } = run;
  const sum = (pick) => run.legs.reduce((total, leg) => total + pick(leg), 0);
  const records = sum((leg) => leg.summary.left_records + leg.summary.right_records);
  const accepted = sum((leg) => leg.review.accepted);
  const decided = sum((leg) => leg.review.decided);
  const open = sum((leg) => leg.review.open);
  const show = (filters) => {
    page.state.results = { ...filters };
    page.go("results");
  };
  const coins = conjunction({ onopen: () => show({ view: "open" }), onmatched: () => show({ view: "matched" }) });
  const body = h("div.stack");
  const draw = () => {
    const leg = legOf(page, run);
    const place = run.legs.indexOf(leg);
    coins.show(leg, place > 0 && legColor(run, leg));
    fill(body, comparison(run, leg, show));
  };
  const choice = legSwitch(page, run, draw);
  page.raise(coins.node(choice && h("div.coins-switch", choice)));
  fill(host, body, h("section.panel", run.legs.length > 1 && h("div.panel-head", h("div", h("h3", `All ${run.legs.length + 1} files together`), h("p", `${summary.files[0].name} against each of the others`))), stats([
    { label: "Records that match", value: percent(summary.match_rate), sub: [plural(summary.groups.matched, "pair"), accepted > 0 && h("div", `${percent((2 * (summary.groups.matched + accepted)) / records)} with the ${number(accepted)} you accepted`)] },
    { label: "Open items", value: number(open), sub: decided ? `${number(decided)} decided, ${number(open - decided)} waiting` : "none decided yet" },
    { label: "Value still open", value: moneyShort(summary.open_value) },
    { label: "Value matched", value: moneyShort(summary.matched_value) },
    { label: "Amount differences", value: number(sum((leg) => leg.summary.amount_differences)), sub: `${moneyShort(sum((leg) => leg.summary.amount_difference_total))} in total` },
    { label: "Date differences", value: number(sum((leg) => leg.summary.date_differences)), sub: `more than ${plural(run.config.date_tolerance_days, "day")} apart` },
    { label: "Duplicates", value: number(summary.groups.duplicate ?? 0), sub: "records that repeat another one" },
  ])), h("div.grid", run.legs.length > 1 && coverage(run),
    h("section.panel", { class: run.legs.length > 1 ? "s6" : "s12" }, h("div.panel-head", h("h3", "Rules of this comparison"), h("a", { href: "#run" }, "Compare with other rules")), rules(run))));
  draw();
}

function comparison(run, leg, show) {
  const { summary } = leg;
  const [left, right] = [summary.left_name, summary.right_name];
  const color = legColor(run, leg);
  const shown = summary.statuses.filter((row) => row.count > 0);
  const most = Math.max(...shown.map((row) => row.count), 1);
  const when = timeLabels(summary.daily.labels.length > 1 && Date.parse(summary.daily.labels[1]) - Date.parse(summary.daily.labels[0]) > 86_400_000 * 2 ? "week" : "day");
  const label = (row) => ({ missing_right: `Only in ${left}`, missing_left: `Only in ${right}`, duplicate_left: `Duplicate in ${left}`, duplicate_right: `Duplicate in ${right}` })[row.status] ?? row.label;
  const short = (row) => ({ matched_exact: ["exact match", "exact matches"], matched_fuzzy: ["fuzzy match", "fuzzy matches"], amount_mismatch: ["with another amount"], date_mismatch: ["with another date"], review: ["possible match", "possible matches"],
    missing_right: ["only in this file"], missing_left: ["only in this file"], duplicate_left: ["duplicate", "duplicates"], duplicate_right: ["duplicate", "duplicates"] })[row.status]?.at(row.count === 1 ? 0 : -1) ?? row.label.toLowerCase();
  const pick = (row) => show({ view: row.group, status: [row.status] });
  const flow = recordFlow({ summary, right: color, label: short, onpick: pick });
  const list = h("div", { hidden: true }, table([
    { label: "Result", class: "long", cell: (row) => groupTag(row.group, label(row)) }, { label: "Count", cell: (row) => bar(row.count / most, number(row.count), row.group === "matched" ? "series-1" : "neutral-mark") },
    { label: "Value", align: "right", cell: (row) => moneyShort(row.value) }], shown, { onrow: pick, rowLabel: (row) => `Show: ${label(row)}`, caption: "Results by kind" }));
  return [
    h("section", h("div.section-title", h("div", h("h2", "Where every record went"), h("p.quiet.top-note", "Pairs meet in the middle, single records end there. Select a stream to see its records.")),
      segmented("View", [["flow", "Flow"], ["table", "Table"]], "flow", (value) => {
        flow.hidden = value === "table";
        list.hidden = value !== "table";
      }, true)), flow, list),
    h("div.grid",
      h("section", { class: "s7" }, h("h2", "What stands out"), h("ul.insights.top-gap", standsOut(leg, show).map(([text, see]) => h("li", text, see)))),
      h("div.stack", { class: "s5" },
        h("section.panel", h("div.panel-head", h("h3", "Totals")), facts([[left, `${money(summary.left_value)} in ${plural(summary.left_records, "record")}`], [right, `${money(summary.right_value)} in ${plural(summary.right_records, "record")}`], ["Difference", h("strong", money(summary.net_difference))]])),
        summary.truth && answerKey(summary.truth))),
    figure({ className: "bleed", title: "Total of each day", note: "Money in less money out", height: 300, chart: lines({ ...when, labels: summary.daily.labels, tick: moneyTick, format: money, endLabels: false,
      series: [{ name: left, values: summary.daily.left, color: "series-1" }, { name: right, values: summary.daily.right, color }] }) }),
    h("div.grid",
      figure({ className: "s12", title: "Running difference", note: `${right} less ${left}, added up from the first day`, height: 250, chart: lines({ ...when, labels: summary.daily.labels, tick: moneyTick, format: money,
        series: [{ name: "Running difference", values: summary.daily.running_difference, color: "series-4", area: true }] }) }),
      causes(leg, () => show({ view: "mismatch", flag: "amount" })),
      figure({ className: "s6", title: "How long unmatched records have been open", note: "Counted back from the last date in the files", height: 230, chart: columns({ labels: summary.ageing.map((row) => row.band), xName: "Open for",
        series: [{ name: `Only in ${left}`, values: summary.ageing.map((row) => row.left), color: "series-1" }, { name: `Only in ${right}`, values: summary.ageing.map((row) => row.right), color }] }) })),
  ];
}

function standsOut(leg, show) {
  const { summary, review } = leg;
  const [left, right] = [summary.left_name, summary.right_name];
  const see = (text, filters) => h("button.link-btn", { type: "button", onclick: () => show(filters) }, text);
  const fee = summary.recurring_fee;
  // 18% tax is charged on payment fees in India, so 2.36% is a 2% fee with tax.
  const base = fee && fee.percent / 1.18;
  const plain = fee && Math.abs(base - Math.round(base * 20) / 20) < 0.005;
  const old = summary.ageing.at(-1);
  const top = summary.causes[0];
  return [
    [Math.abs(summary.net_difference) < 0.005 ? "Both files add up to the same total." : `${summary.net_difference > 0 ? right : left} totals ${money(Math.abs(summary.net_difference))} more than ${summary.net_difference > 0 ? left : right}.`],
    review.pending > 0 && [`${plural(review.pending, "possible match", "possible matches")} ${review.pending === 1 ? "waits" : "wait"} for your decision.`, see("Review them", { view: "review", decision: "pending" })],
    fee && [`${number(fee.count)} of ${plural(fee.of, "amount difference")} are ${fee.percent}% of the amount${plain ? `, which is a ${Number(base.toFixed(2))}% fee with 18% tax` : ", which looks like a standard charge"}.`, see("See them", { view: "mismatch", flag: "amount" })],
    !fee && top && [`The most common amount problem is “${top.label.toLowerCase()}” (${plural(top.count, "case")}).`, see("See the differences", { view: "mismatch", flag: "amount" })],
    old.left + old.right > 0 && [`${plural(old.left + old.right, "unmatched record")} ${old.left + old.right === 1 ? "is" : "are"} more than 60 days old.`, see("See unmatched records", { view: "missing", sort: "date" })],
  ].filter(Boolean);
}

function causes(leg, open) {
  const list = leg.summary.causes;
  const top = Math.max(...list.map((row) => row.count), 1);
  return h("section.panel", { class: "s6" }, h("div.panel-head", h("div", h("h3", "Why amounts differ"), h("p", "Likely causes for records with the same reference"))),
    list.length ? [barList(list.map((row) => [row.label, row.count / top, number(row.count)])), h("div.row.top-gap", button("See these records", { small: true, onclick: open }))] : h("p.quiet", "No amount differs between records with the same reference."));
}

function coverage(run) {
  const { coverage: rows, files } = run.summary;
  const total = rows.reduce((sum, row) => sum + row.count, 0);
  const others = files.length - 1;
  return h("section.panel", { class: "s6" }, h("div.panel-head", h("div", h("h3", `Where records of ${files[0].name} were found`), h("p", "Matched or differing pairs, across all files"))),
    barList(rows.map((row) => [row.files.length === 0 ? "In no other file" : row.files.length === others ? (others === 2 ? "In both other files" : "In every other file") : `Only in ${join(row.files)}`,
      row.count / total, `${number(row.count)} (${percent(row.count / total)})`])));
}

function answerKey(truth) {
  return h("section.panel", h("div.panel-head", h("div", h("h3", "How well did it do?"), h("p", "Synthetic files carry hidden match IDs, so the result can be checked. Matching never uses them, and real files have none."))),
    facts([["True pairs found", h("strong", `${number(truth.pairs_found)} of ${number(truth.true_pairs)} (${percent(truth.recall)})`)], ["Wrong automatic matches", h("strong", number(truth.wrong_automatic))], ["Possible matches that are right", percent(truth.review_precision)]]));
}

function rules(run) {
  const { config, summary } = run;
  const amount = [`${money(config.amount_tolerance, config.amount_tolerance % 1 !== 0)}`, config.amount_tolerance_pct > 0 && `${config.amount_tolerance_pct}%`].filter(Boolean).join(" or ");
  return facts([["Amounts may differ by", amount], ["Dates may differ by", plural(config.date_tolerance_days, "day")], ["Search window without a reference", plural(config.search_days, "day")],
    ["Accepted automatically", `score ${config.accept_score.toFixed(2)} or more`], ["Offered for review", `score ${config.review_score.toFixed(2)} or more`], ["Score comes from", summary.model ? `the trained model (${summary.model.name})` : "weighted rules"],
    config.direction !== "all" && ["Records compared", config.direction === "in" ? "money in only" : "money out only"], config.ignore_sign && ["Plus and minus signs", "ignored"]]);
}
