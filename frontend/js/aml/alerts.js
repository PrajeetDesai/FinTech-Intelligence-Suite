/* Alerts: the list with its filters, and the review page of a single alert. */
import { debounce, fill, h } from "../core/dom.js";
import { get, post } from "../core/api.js";
import { ago, dateRange, dateTime, money, moneyShort, number, plural } from "../core/format.js";
import { legendRow } from "../core/charts.js";
import { bullets, button, facts, field, notice, pagedTable, panel, picker, segmented, select, table, tag, toast, working } from "../core/ui.js";
import { createReport } from "../shared/reports-section.js";
import { BANDS, linkTable, transferGraph } from "./graph.js";
import { replayBar } from "./network.js";
import { sign } from "./signs.js";
import { accountLink, amlSettings, analysisOf, bandTag, disclaimer, forget, notAnalysed, scoreBar, STATUS_TONES } from "./shared.js";

export default async function render(host, page, alertId) {
  const [found, settings] = await Promise.all([analysisOf(page), amlSettings()]);
  if (!found) {
    fill(host, notAnalysed(page));
    return undefined;
  }
  return alertId ? review(host, page, found.analysis, settings, alertId) : list(host, page, found.analysis, settings);
}

/* ------------------------------------------------------------ the list */
async function list(host, page, analysis, settings) {
  const state = (page.state.alerts ??= { pattern: [], severity: [], status: [], search: "", sort: "score", descending: true });
  const rows = pagedTable({
    noun: ["alert"], sort: state.sort, descending: state.descending,
    load: ({ page: at, size, sort, descending }) => {
      Object.assign(state, { sort, descending });
      return get(`aml/analyses/${analysis.id}/alerts`, { page: at, size, sort, descending, pattern: state.pattern, severity: state.severity, status: state.status, search: state.search });
    },
    columns: [
      { label: "Alert", main: true, class: "wide", cell: (row) => h("div.signed", sign(row.pattern), h("div", h("strong", row.title), h("div.small.quiet", `${row.code}, ${row.pattern_label}`))) }, { label: "Score", sort: "score", cell: (row) => scoreBar(row.score, row.severity) },
      { label: "Priority", cell: (row) => bandTag(row.severity) }, { label: "Value of transfers", sort: "amount", align: "right", cell: (row) => [moneyShort(row.amount), h("div.small.quiet", plural(row.transfers, "transfer"))] },
      { label: "Began", sort: "first_seen", class: "nowrap", cell: (row) => dateTime(row.first_seen, false) }, { label: "Status", cell: (row) => tag(settings.statuses[row.status], ...STATUS_TONES[row.status]) }],
    onrow: (row) => page.go("alerts", row.id), rowLabel: (row) => `Review ${row.code}`, caption: "Alerts" });
  const again = (key) => (value) => {
    state[key] = value;
    rows.restart();
  };
  const search = h("input.input", { type: "search", value: state.search, placeholder: "Account, title or code", oninput: debounce(() => again("search")(search.value)) });
  const report = (format) => (event) => createReport("aml", { dataset_id: page.current.id, kind: "alerts", format }, event.currentTarget);
  const counts = new Map(analysis.summary.alerts_by_pattern.map((item) => [item.pattern, item.count]));
  const patterns = Object.entries(settings.patterns).filter(([key]) => counts.get(key)).map(([key, item]) => h("button", { type: "button", "aria-pressed": String(state.pattern.includes(key)), onclick: (event) => {
    const on = !state.pattern.includes(key);
    event.currentTarget.setAttribute("aria-pressed", String(on));
    again("pattern")(on ? [...state.pattern, key] : state.pattern.filter((name) => name !== key));
  } }, sign(key), h("span", item.label, " ", h("b", number(counts.get(key))))));
  fill(host, await disclaimer(), patterns.length > 0 && h("div.scroll-x", h("div.pattern-strip", { role: "group", "aria-label": "Patterns shown. None chosen means all." }, patterns)), h("div.filters", field("Search", search),
    picker("Priority", ["urgent", "high", "medium", "low"].map((key) => [key, BANDS[key].label]), state.severity, again("severity")), picker("Status", Object.entries(settings.statuses), state.status, again("status")),
    h("div.row.push", button("PDF", { icon: "download", "aria-label": "Download the alert list as PDF", onclick: report("pdf") }), button("Excel", { icon: "download", "aria-label": "Download the alert list as Excel", onclick: report("xlsx") }))),
  h("section.panel.flush", rows.node));
}

/* ------------------------------------------------------------ one alert */
async function review(host, page, analysis, settings, alertId) {
  const alert = await get(`aml/alerts/${alertId}`);
  const older = alert.analysis_id !== analysis.id; // an address that was kept can lead to an alert of another analysis
  const network = await get(`aml/analyses/${alert.analysis_id}/network`, { alert_id: alertId, hops: 0, limit: 60 }).catch(() => null);
  const picture = h("div");
  const list = h("div");
  const graph = network && transferGraph(picture, network, { height: 380, labels: "all", onselect: (node) => node && page.go("accounts", node.id) });
  const desk = h("div");
  const history = h("div");
  const status = h("div.row");

  function drawReview(now) {
    fill(status, bandTag(now.severity), tag(now.pattern_label, "accent"), tag(settings.statuses[now.status], ...STATUS_TONES[now.status]), h("span.quiet", `Score ${now.score.toFixed(0)} of 100`));
    const next = select(Object.entries(settings.statuses), now.status);
    const note = h("textarea", { maxlength: 4000, placeholder: "What did you check, and what did you find?" });
    const author = h("input.input", { maxlength: 80, value: remembered(), placeholder: "Reviewer" });
    fill(desk, h("form.panel", { onsubmit: (event) => {
      event.preventDefault();
      working(event.submitter, async () => {
        const updated = await post(`aml/alerts/${alertId}/review`, { status: next.value, note: note.value, author: author.value });
        remember(author.value);
        forget(page);
        await analysisOf(page);
        drawReview(updated);
        toast("The review was saved.");
      });
    } }, h("div.panel-head", h("div", h("h3", "Your review"), h("p", "Closing an alert needs a short note."))),
    h("div.stack.tight", field("Status", next), field("Note", note), field("Your name", author), h("div.row", h("button.btn.primary", { type: "submit" }, "Save the review")))));
    fill(history, now.notes.length > 0 && panel("Review history", null, h("ol.timeline", now.notes.map((item) => h("li", h("div", h("strong", item.author), h("span.quiet.small", ` ${ago(item.created_at)}`)),
      item.status_to && h("div.small", `Changed from ${settings.statuses[item.status_from]} to ${settings.statuses[item.status_to]}`), item.body && h("p", item.body))))));
  }
  drawReview(alert);

  const report = (format) => (event) => createReport("aml", { dataset_id: page.current.id, kind: "case", format, alert_id: alert.id }, event.currentTarget);
  const nextAlert = button("Next waiting alert", { icon: "right", onclick: (event) => working(event.currentTarget, async () => {
    const { rows } = await get(`aml/analyses/${analysis.id}/alerts`, { status: ["new", "in_review"], size: 200 });
    const place = rows.findIndex((row) => row.id === alert.id);
    const following = rows[(place + 1) % rows.length];
    if (!following || following.id === alert.id) toast("No other alert is waiting.");
    else page.go("alerts", following.id);
  }) });

  fill(host, h("div.row.between", h("a.back", { href: "#alerts" }, "All alerts"), h("div.row", button("Case report (PDF)", { icon: "download", onclick: report("pdf") }), button("Case report (Excel)", { icon: "download", onclick: report("xlsx") }), nextAlert)),
    h("div.item-head", h("div", h("div.quiet", alert.code), h("h2.item-title", alert.title), status, h("p.measure.lead.top-gap", alert.explanation)), sign(alert.pattern)), await disclaimer(),
    older && notice(alert.dataset_id === page.current.id ? "This alert comes from an earlier analysis. The latest one may judge these accounts differently." : "This alert belongs to another dataset than the one named above."),
    h("div.grid.top",
      h("div.stack", { class: "s8" },
        network && h("section.panel", h("div.panel-head", h("div", h("h3", "Who paid whom"), h("p", "Coloured links are the transfers in this alert. Select an account to open it.")), segmented("View", [["picture", "Picture"], ["table", "Table"]], "picture", (value) => {
          picture.hidden = value === "table";
          const { columns, rows } = linkTable(network);
          fill(list, value === "table" && table(columns, rows, { caption: "Links" }));
        }, true)), legendRow([{ label: "In this alert", color: "series-1", kind: "line" }, { label: "Other transfers", color: "neutral-mark", kind: "line" }, ...Object.entries(BANDS).filter(([key]) => network.nodes.some((node) => node.band === key)).map(([, band]) => ({ label: `${band.label} score`, color: band.color, kind: "dot" }))]), picture, list, replayBar(graph, network)),
        h("section.panel.flush", h("div.panel-head", h("h3", "Transfers"), h("span.quiet", `${plural(alert.transfers, "transfer")}, ${money(alert.amount)}`)), table([
          { label: "Time", main: true, class: "nowrap", cell: (row) => dateTime(row.timestamp) }, { label: "From", class: "nowrap", cell: (row) => accountLink(row.from_account) }, { label: "To", class: "nowrap", cell: (row) => accountLink(row.to_account) },
          { label: "Amount", align: "right", cell: (row) => money(row.amount, true) }, { label: "Channel", cell: (row) => row.channel ?? "" }, { label: "Transaction", class: "nowrap", cell: (row) => h("span.quiet", row.txn_id) }], alert.transfer_rows, { caption: "Transfers in this alert" })),
        h("section.panel.flush", h("div.panel-head", h("h3", "Accounts")), table([
          { label: "Account", main: true, cell: (row) => accountLink(row.account) }, { label: "Role", cell: (row) => (row.central ? "At the centre" : "Took part") }, { label: "Score", cell: (row) => scoreBar(row.risk_score, row.band) }], alert.members, { caption: "Accounts in this alert" }))),
      h("div.stack", { class: "s4" }, desk, history,
        panel("Key facts", null, facts([["Period", dateRange(alert.first_seen, alert.last_seen)], ["Value of transfers", moneyShort(alert.amount)], ...alert.measures.map((item) => [item.label, item.value])])),
        panel("Ordinary reasons to rule out", alert.guidance.summary, bullets(alert.guidance.ordinary)), panel("What to check", null, bullets(alert.guidance.checks)))));
  return () => graph?.destroy();
}

/* The reviewer's name is kept for this browser session only. */
function remembered() {
  try {
    return sessionStorage.getItem("fis-reviewer") ?? "";
  } catch {
    return "";
  }
}
function remember(name) {
  try {
    sessionStorage.setItem("fis-reviewer", name);
  } catch {
    /* not kept when storage is switched off */
  }
}
