/* AML overview: the alerts around an eclipse, what waits for review, which patterns were found, and how scores are spread. */
import { fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { columns, figure, timeLabels } from "../core/charts.js";
import { date, moneyShort, number, percent, plural, sentence } from "../core/format.js";
import { bar, button, notice, stats, table, tag } from "../core/ui.js";
import { eclipse } from "./eclipse.js";
import { BANDS } from "./graph.js";
import { scaleTable, scoreScale } from "./scale.js";
import { sign } from "./signs.js";
import { accountLink, amlSettings, analysisOf, notAnalysed, scoreBar, scoreParts, STATUS_TONES } from "./shared.js";

export default async function render(host, page) {
  const [found, settings] = await Promise.all([analysisOf(page), amlSettings()]);
  if (!found) {
    page.raise(null);
    fill(host, notAnalysed(page));
    return;
  }
  const { analysis, review } = found;
  const { summary } = analysis;
  const [top, alerts] = await Promise.all([get(`aml/analyses/${analysis.id}/accounts`, { size: 10 }), get(`aml/analyses/${analysis.id}/alerts`, { size: 200 })]);
  const waiting = review.new + review.in_review;
  const openPattern = (row) => {
    page.state.alerts = { pattern: [row.pattern], severity: [], status: [], search: "", sort: "score", descending: true };
    page.go("alerts");
  };
  const openLevel = (name) => {
    page.state.accounts = { band: [name], search: "", sort: "risk_score", descending: true };
    page.go("accounts");
  };
  const levels = settings.bands.filter((band) => band.from > 0).map((band) => `${band.from} (${BANDS[band.name].label.toLowerCase()})`).join(", ");
  const recipe = h("section.panel", h("div.panel-head", h("div", h("h3", "What a score is made of"), h("p", "Each part runs from 0 to 100"))), table([
    { label: "Part", cell: (row) => [h("strong", row.name), h("div.small.quiet", row.help)] }, { label: "Weight", align: "right", cell: (row) => percent(row.weight, 0) }], scoreParts(summary)),
  h("p.quiet.small.top-gap", summary.used_model ? `The model in use is ${summary.model.name}.` : "No trained model was used in this analysis.", ` Levels start at ${levels}.`));
  const next = button("Review the next alert", { kind: "primary", disabled: waiting === 0, onclick: async () => {
    const queue = await get(`aml/analyses/${analysis.id}/alerts`, { status: ["new", "in_review"], size: 5 });
    if (queue.rows.length) page.go("alerts", queue.rows[0].id);
  } });
  page.raise(h("div.eclipse-scene",
    eclipse({ alerts: alerts.rows, patterns: summary.alerts_by_pattern, waiting, statuses: settings.statuses, onalert: (alert) => page.go("alerts", alert.id), onpattern: (pattern) => openPattern({ pattern }) }),
    h("div.eclipse-left", h("p.eclipse-word", settings.disclaimer)),
    h("div.eclipse-right", h("ul.eclipse-key", ["urgent", "high", "medium"].map((key) => h("li", h("i", { vars: { "--key": `var(--${BANDS[key].color})` } }), h("strong", number(summary.alerts_by_severity[key] ?? 0)), h("span", BANDS[key].label.toLowerCase())))),
      h("p.small", `Each ray is an alert${alerts.total > alerts.rows.length ? `; the ${number(alerts.rows.length)} with the highest scores are drawn` : ""}. A longer ray has a higher score, a wider one moved more money. Pale rays have been decided.`),
      h("div.row", next, button("See the network", { icon: "link", onclick: () => page.go("network") })))));
  fill(host,
    stats([
      { label: "Alerts", value: number(summary.alerts), sub: `${number(waiting)} waiting for a person` },
      { label: "Accounts", value: number(summary.accounts), sub: "with at least one transfer" },
      { label: "Accounts with a high score", value: number(summary.bands.urgent + summary.bands.high), sub: `${number(summary.bands.urgent)} urgent, ${number(summary.bands.high)} high` },
      { label: "Transfers", value: number(summary.transfers), sub: `over ${plural(summary.links, "link")} between accounts` },
      { label: "Value moved", value: moneyShort(summary.value) },
      { label: "Groups", value: number(summary.communities), sub: "of accounts that mostly trade with each other" },
      { label: "Last analysed", value: date(analysis.created_at, false), sub: h("a", { href: "#rules" }, "Change the rules or run again") },
    ]),
    summary.alerts_by_pattern.length > 0 && h("section", h("h2", "Patterns in the network"), h("div.atlas", summary.alerts_by_pattern.map((row) => h("button", { type: "button", onclick: () => openPattern(row) },
      sign(row.pattern), h("b", number(row.count)), h("strong", row.label), h("span", settings.patterns[row.pattern].summary))))),
    figure({ title: "Where the accounts stand", note: "Select a level to see its accounts.", chart: { node: () => scoreScale({ histogram: summary.score_histogram, bands: settings.bands, counts: summary.bands, onpick: openLevel }).node, table: () => scaleTable(summary.score_histogram) } }),
    h("div.grid.top",
      h("div.stack", { class: "s7" },
        h("section.panel.flush", h("div.panel-head", h("h3", "Accounts with the highest scores"), h("a", { href: "#accounts" }, "All accounts")), table([
          { label: "Account", main: true, class: "nowrap", cell: (row) => accountLink(row.account) }, { label: "Score", cell: (row) => scoreBar(row.risk_score, row.band) },
          { label: "Main reason", class: "full", cell: (row) => row.reasons[0]?.text ?? "No single reason stands out" }], top.rows, { caption: "Accounts with the highest scores" }))),
      h("div.stack", { class: "s5" },
        h("section.panel", h("div.panel-head", h("div", h("h3", "Review progress"), h("p", "Every alert needs a decision by a person"))),
          h("div.review-list", Object.entries(settings.statuses).map(([key, label]) => h("div", tag(label, ...STATUS_TONES[key]), bar(review[key] / Math.max(1, summary.alerts), number(review[key]))))),
        ),
        figure({ title: "When the flagged activity began", note: "Alerts by the week of their first transfer", height: 230, chart: columns({ ...timeLabels("week"), labels: summary.alert_weeks.map((item) => item.week), series: [{ name: "Alerts", values: summary.alert_weeks.map((item) => item.count), color: "series-1" }] }) }),
        recipe),
      summary.planted && h("div", { class: "s12" }, answerKey(summary.planted))),
    summary.set_aside.length > 0 && notice(`${plural(summary.set_aside.length, "account")} pay the same group again and again, as an employer does. Their bursts of payments were not flagged.`),
    summary.search_capped && notice("The network is so dense that the search for loops and chains stopped early. Raise the smallest amount in the rules for a complete search.", "warning"));
}

/** Synthetic data has a known answer, so the result can be measured. */
function answerKey(planted) {
  const names = { layering: "Rapid chain", circular: "Circular flow", structuring: "Just below threshold", fan_in: "Many to one", fan_out: "One to many", dormant: "Quiet account wakes up" };
  return h("section.panel", h("div.panel-head", h("div", h("h3", "How well did it do?"), h("p", "This synthetic dataset has patterns planted in it, so the result can be checked. Real data has no such answer key."))),
    h("p.lead", h("strong", `${number(planted.found)} of ${number(planted.transfers)} planted transfers`), ` are covered by an alert. ${percent(planted.alert_precision, 0)} of the alerts point at a planted pattern; the others are unusual but ordinary.`),
    table([{ label: "Planted pattern", cell: (row) => names[row.tag] ?? sentence(row.tag) }, { label: "Transfers found", cell: (row) => bar(row.found / row.transfers, `${row.found} of ${row.transfers}`) }], planted.patterns));
}
