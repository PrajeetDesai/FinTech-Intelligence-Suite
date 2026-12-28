/* Accounts: the ranked list, and one account in detail. */
import { debounce, fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { columns, figure, timeLabels } from "../core/charts.js";
import { moneyShort, moneyTick, number, percent, plural } from "../core/format.js";
import { bar, button, drivers, field, pagedTable, panel, table } from "../core/ui.js";
import { createReport } from "../shared/reports-section.js";
import { passage } from "./passage.js";
import { scoreScale } from "./scale.js";
import { accountLink, amlSettings, analysisOf, bandTag, disclaimer, notAnalysed, scoreBar, scoreParts, STATUS_TONES, statusTag } from "./shared.js";

export default async function render(host, page, account) {
  const found = await analysisOf(page);
  if (!found) fill(host, notAnalysed(page));
  else if (account) await detail(host, page, found.analysis, account);
  else await list(host, page, found.analysis);
}

async function list(host, page, analysis) {
  const state = (page.state.accounts ??= { band: [], search: "", sort: "risk_score", descending: true });
  const withModel = analysis.summary.used_model;
  const rows = pagedTable({
    noun: ["account"], sort: state.sort, descending: state.descending,
    load: ({ page: at, size, sort, descending }) => {
      Object.assign(state, { sort, descending });
      return get(`aml/analyses/${analysis.id}/accounts`, { page: at, size, sort, descending, band: state.band, search: state.search });
    },
    columns: [
      { label: "Account", sort: "account", main: true, class: "nowrap", cell: (row) => h("strong", row.account) }, { label: "Score", sort: "risk_score", cell: (row) => scoreBar(row.risk_score, row.band) }, { label: "Level", cell: (row) => bandTag(row.band) },
      { label: "Patterns", sort: "pattern_score", align: "right", cell: (row) => row.pattern_score.toFixed(0) }, { label: "Unusual", sort: "anomaly_score", align: "right", cell: (row) => row.anomaly_score.toFixed(0) },
      withModel && { label: "Model", sort: "model_score", align: "right", cell: (row) => row.model_score?.toFixed(0) ?? "–" },
      { label: "Main reason", class: "wide", cell: (row) => row.reasons[0]?.text ?? h("span.quiet", "Nothing stands out") }, { label: "Sent", align: "right", cell: (row) => moneyShort(row.sent) }, { label: "Received", align: "right", cell: (row) => moneyShort(row.received) }],
    onrow: (row) => page.go("accounts", row.account), rowLabel: (row) => `Open ${row.account}`, caption: "Accounts" });
  const again = (key) => (value) => {
    state[key] = value;
    rows.restart();
  };
  const search = h("input.input", { type: "search", value: state.search, placeholder: "Account name", oninput: debounce(() => again("search")(search.value)) });
  const report = (format) => (event) => createReport("aml", { dataset_id: page.current.id, kind: "accounts", format }, event.currentTarget);
  const { bands } = await amlSettings();
  const scale = scoreScale({ histogram: analysis.summary.score_histogram, bands, counts: analysis.summary.bands, chosen: state.band, onpick: (name) => {
    const next = state.band.includes(name) ? state.band.filter((item) => item !== name) : [...state.band, name];
    scale.choose(next);
    again("band")(next);
  } });
  fill(host, await disclaimer(), scale.node, h("div.filters", field("Search", search),
    h("div.row.push", button("Excel", { icon: "download", "aria-label": "Download the account list as Excel", onclick: report("xlsx") }), button("CSV", { icon: "download", "aria-label": "Download the account list as CSV", onclick: report("csv") }))),
  h("section.panel.flush", rows.node));
}

async function detail(host, page, analysis, account) {
  const [data, settings] = await Promise.all([get(`aml/analyses/${analysis.id}/accounts/${encodeURIComponent(account)}`), amlSettings()]);
  const alertOf = (code) => data.alerts.find((item) => item.code === code);
  const badges = new Map(await Promise.all(Object.keys(STATUS_TONES).map(async (key) => [key, key in settings.statuses ? await statusTag(key) : null])));
  const parts = scoreParts(data).map((part) => ({ ...part, score: data[`${part.key}_score`] ?? 0 }));
  fill(host, h("div.row.between", h("a.back", { href: "#accounts" }, "All accounts"), button("Show in the network", { icon: "link", onclick: () => page.go("network", "account", account) })),
    h("div", h("h2.item-title", data.account), h("div.row", bandTag(data.band), h("span.quiet", `Group ${data.community}`))),
    streams(data, settings.bands),
    h("div.grid",
      h("div", { class: "s5" }, panel("How the score is made", null, table([
        { label: "Part", cell: (row) => [h("strong", row.name), h("div.small.quiet", row.help)] }, { label: "Weight", align: "right", cell: (row) => percent(row.weight, 0) },
        { label: "Score", align: "right", cell: (row) => row.score.toFixed(0) }, { label: "Adds", align: "right", cell: (row) => (row.weight * row.score).toFixed(1) }], parts))),
      h("section.panel", { class: "s7" }, h("div.panel-head", h("h3", "Why this score")), data.reasons.length ? h("ul.bullets", data.reasons.map((reason) => {
        const alert = reason.code && alertOf(reason.code);
        return h("li", reason.text, reason.central === false && h("span.quiet", " (took part, not at the centre)"), alert && [" ", h("a", { href: `#alerts/${alert.id}` }, reason.code)]);
      })) : h("p.quiet", "Nothing about this account stands out."),
      data.model_drivers.length > 0 && [h("h3.top-gap", "What the trained model looks at"), drivers(data.model_drivers),
        h("p.small.quiet", "Each line shows how far the model’s answer would move if only that measure were typical. The model finds accounts that resemble labelled ones. It proves nothing about this one.")]),
      figure({ className: "s7", title: "Money in and out each week", height: 250, chart: columns({ ...timeLabels("week"), labels: data.weeks.labels, tick: moneyTick, format: moneyShort, series: [{ name: "Received", values: data.weeks.received, color: "series-1" }, { name: "Sent", values: data.weeks.sent, color: "series-2" }] }) }),
      h("section.panel.flush", { class: "s5" }, h("div.panel-head", h("h3", "Alerts it appears in")), data.alerts.length ? table([
        { label: "Alert", cell: (row) => [h("a", { href: `#alerts/${row.id}` }, row.title), h("div.small.quiet", row.code)] }, { label: "Status", cell: (row) => badges.get(row.status).cloneNode(true) }], data.alerts) : h("div.empty", h("p", "None"))),
      comparison(data.measures)));
}

/** Who pays this account and whom it pays, as a picture and as a table. */
function streams(data, bands) {
  const { node, unit } = passage(data, bands);
  const listed = data.contacts.length < data.contact_count ? ` The ${data.contacts.length} with the most money are named.` : "";
  return figure({ title: `Money through this account, ${plural(data.contact_count, "contact")}`, note: `The wider a stream, the more money. Each light is ${unit > 1 ? `about ${unit} transfers` : "one transfer"}.${listed}`,
    chart: { node: () => node, table: () => ({ rows: data.contacts, columns: [
      { label: "Account", main: true, class: "nowrap", cell: (row) => accountLink(row.account) }, { label: "Received from", align: "right", cell: (row) => (row.received_count ? moneyShort(row.received_total) : "–") },
      { label: "Sent to", align: "right", cell: (row) => (row.sent_count ? moneyShort(row.sent_total) : "–") }, { label: "Transfers", align: "right", cell: (row) => number(row.sent_count + row.received_count) },
      { label: "Its score", align: "right", cell: (row) => row.risk_score?.toFixed(0) ?? "–" }] }) } });
}

/** The measures furthest from the middle of all accounts come first; the rest open on request. */
function comparison(measures) {
  const ordered = [...measures].sort((a, b) => Math.abs(b.percentile - 0.5) - Math.abs(a.percentile - 0.5));
  const holder = h("div");
  const draw = (count) => fill(holder, table([
    { label: "Measure", cell: (row) => row.label }, { label: "This account", align: "right", cell: (row) => row.text }, { label: "Higher than", cell: (row) => bar(row.percentile, percent(row.percentile, 0)) }], ordered.slice(0, count)),
  count < ordered.length && h("div.table-foot", h("span", `The ${count} most unusual of ${ordered.length} measures`), button("Show all", { small: true, onclick: () => draw(ordered.length) })));
  draw(11);
  return h("section.panel.flush", h("div.panel-head", h("div", h("h3", "Compared with all accounts"), h("p", "The bar shows the share of accounts with a lower value"))), holder);
}
