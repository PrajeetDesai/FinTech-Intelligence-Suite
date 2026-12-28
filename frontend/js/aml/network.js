/* The transfer network as a chart of stars: choose what to look at, then pan, zoom, select and replay. */
import { debounce, fill, h, uid } from "../core/dom.js";
import { get } from "../core/api.js";
import { legendRow } from "../core/charts.js";
import { dateTime, money, moneyShort, number, plural } from "../core/format.js";
import { icon } from "../core/icons.js";
import { button, facts, field, notice, region, segmented, select, table } from "../core/ui.js";
import { BANDS, linkTable, transferGraph } from "./graph.js";
import { amlSettings, analysisOf, bandTag, notAnalysed } from "./shared.js";

const AMOUNTS = [0, 1000, 5000, 10_000, 25_000, 50_000, 100_000, 250_000, 500_000, 1_000_000];

export default async function render(host, page, argument) {
  const [found, settings] = await Promise.all([analysisOf(page), amlSettings()]);
  if (!found) {
    page.raise(null);
    fill(host, notAnalysed(page));
    return undefined;
  }
  const { id } = found.analysis;
  const [kind, ...rest] = argument.split("/");
  const state = { around: ["account", "alert"].includes(kind) ? kind : "top", focus: kind === "account" ? rest.join("/") : "", alert: kind === "alert" ? rest[0] : "", hops: 1, min_risk: 0, min_amount: 0, limit: kind ? 60 : 120, colorBy: "risk" };
  let graph = null;

  const params = () => ({ hops: state.hops, min_risk: state.min_risk, min_amount: state.min_amount, limit: state.limit, ...(state.around === "account" && { focus: state.focus }), ...(state.around === "alert" && { alert_id: state.alert }) });
  const sky = h("div.chart-sky");
  const reading = h("div.chart-reading");
  const side = h("aside.chart-side", { "aria-label": "Selected account" });
  const foot = h("div.chart-foot");
  const list = h("div");
  const refresh = region(list, () => get(`aml/analyses/${id}/network`, params()), draw);
  const again = debounce(refresh, 220);

  /* ---------------------------------------------------------- choices */
  const names = uid("accounts");
  const suggestions = h("datalist", { id: names });
  const account = h("input.input", { value: state.focus, list: names, placeholder: "Account name", autocomplete: "off", oninput: debounce(async () => {
    const { rows } = await get(`aml/analyses/${id}/accounts`, { search: account.value, size: 8 }).catch(() => ({ rows: [] }));
    fill(suggestions, rows.map((row) => h("option", { value: row.account }, `Score ${row.risk_score.toFixed(0)}`)));
  }, 200), onchange: () => {
    state.focus = account.value.trim();
    if (state.focus) refresh();
  } });
  const alerts = await get(`aml/analyses/${id}/alerts`, { size: 200 });
  const alert = select([["", "Choose an alert"], ...alerts.rows.map((row) => [row.id, `${row.code}: ${row.title}`])], state.alert, { onchange: () => {
    state.alert = alert.value;
    if (state.alert) refresh();
  } });
  const slider = (label, key, attributes, show) => {
    const out = h("strong", show(state[key]));
    return h("div.field.slider", h("label", { for: `net-${key}` }, `${label}: `, out), h("input", { type: "range", id: `net-${key}`, ...attributes, value: attributes.values ? attributes.values.indexOf(state[key]) : state[key], oninput: (event) => {
      state[key] = attributes.values ? attributes.values[event.target.value] : Number(event.target.value);
      out.textContent = show(state[key]);
      again();
    } }));
  };
  const target = h("div");
  const drawTarget = () => fill(target, state.around === "account" ? field("Account", account) : state.around === "alert" ? field("Alert", alert) : null);
  const choices = h("div.chart-choices",
    h("div.field", h("span", "Show accounts around"), segmented("Show accounts around", [["top", "Highest scores"], ["account", "One account"], ["alert", "One alert"]], state.around, (value) => {
      state.around = value;
      drawTarget();
      if (value === "top" || (value === "account" && state.focus) || (value === "alert" && state.alert)) refresh();
    }, true)), target, suggestions,
    slider("Steps away", "hops", { min: 1, max: 3, step: 1 }, String), slider("Lowest score", "min_risk", { min: 0, max: 90, step: 5 }, (value) => (value ? String(value) : "any")),
    slider("Smallest link", "min_amount", { min: 0, max: AMOUNTS.length - 1, step: 1, values: AMOUNTS }, (value) => (value ? moneyShort(value) : "any")),
    slider("Most accounts", "limit", { min: 20, max: 300, step: 20 }, String));
  drawTarget();
  page.raise(h("div.chart-scene", sky, h("div.chart-desk", reading, choices), side, foot));
  fill(host, list, notice(settings.disclaimer));
  if (state.around === "top" || state.focus || state.alert) await refresh();
  else {
    fill(reading, h("p.eclipse-word", "Choose an account or an alert to start."));
    fill(list);
  }

  /* ---------------------------------------------------------- picture */
  function draw(data) {
    const colours = segmented("Colour by", [["risk", "Score"], ["group", "Group"]], state.colorBy, (value) => {
      state.colorBy = value;
      graph.set({ colorBy: value });
      drawLegend();
    }, true);
    const legend = h("div");
    graph = transferGraph(sky, data, { before: graph?.leave(), aspect: innerWidth > 1040 ? 2.5 : 0.95, colorBy: state.colorBy, onselect: (node) => drawSide(data, node), room: (width) => (width > 1040 ? { left: 390, right: 330, top: 88, bottom: 138 } : { left: 22, right: 22, top: 26, bottom: 34 }) });
    const drawLegend = () => {
      const marked = data.links.some((link) => link.marked) && [{ label: "Part of the alert", color: "series-1", kind: "line" }];
      const items = state.colorBy === "risk" ? Object.values(BANDS).map((band) => ({ label: `${band.label} score`, color: band.color, kind: "dot" }))
        : [...graph.groups.map((group) => ({ label: `Group ${group.id}`, color: group.color, kind: "dot" })), { label: "Other groups", color: "neutral-mark", kind: "dot" }];
      fill(legend, legendRow([...items, ...(marked || [])]));
    };
    drawLegend();
    drawSide(data, null);
    fill(reading, h("p.chart-count", h("strong", number(data.nodes.length)), " accounts,", h("br"), h("strong", number(data.links.length)), " links"),
      h("p.small.quiet", data.limited ? `The most relevant of ${number(data.total_accounts)} accounts. Larger stars moved more money, arrows show its direction.` : "Larger stars moved more money, arrows show its direction."));
    fill(foot, h("div.chart-tools", legend, h("div.row.tools", h("span.quiet", "Colour by"), colours, button("Zoom in", { icon: "plus", small: true, kind: "ghost", iconOnly: true, onclick: () => graph.zoom(1.35) }), button("Zoom out", { icon: "minus", small: true, kind: "ghost", iconOnly: true, onclick: () => graph.zoom(0.74) }),
      button("Show everything", { icon: "fit", small: true, kind: "ghost", iconOnly: true, onclick: () => graph.fit() }), button("Save as picture", { icon: "download", small: true, kind: "ghost", iconOnly: true, onclick: save }))), replayBar(graph, data));
    if (data.links.length === 0) return h("section.panel", h("div.panel-head", h("h3", "Links in the picture")), h("p.quiet", "No transfers between these accounts match the choices. Lower the smallest link or the lowest score."));
    const { columns, rows } = linkTable(data);
    const links = table(columns, rows, { caption: "Links in this network" });
    links.classList.add("figure-table", "chart-links");
    return h("section.panel", h("div.panel-head", h("div", h("h3", "Links in the picture"), h("p", `${plural(rows.length, "link")}, the largest first. A link adds up every transfer from one account to another.`))), links);
  }

  async function save() {
    const address = URL.createObjectURL(await graph.picture());
    h("a", { href: address, download: `transfer-network-${state.around === "account" ? state.focus : state.around === "alert" ? `alert-${state.alert}` : "highest-scores"}.png` }).click();
    setTimeout(() => URL.revokeObjectURL(address), 5000);
  }

  function drawSide(data, node) {
    side.classList.toggle("chosen", Boolean(node));
    if (!node) {
      fill(side, h("p.small.quiet", "Select a star to see its account here. Drag it to move it, drag the sky to look around. Hold Ctrl and scroll to zoom."));
      return;
    }
    const partners = data.links.filter((link) => link.source === node.id || link.target === node.id).sort((a, b) => b.total - a.total);
    fill(side, h("h2", node.id), h("div.row", bandTag(node.band), h("span", `Score ${node.risk.toFixed(0)} of 100`)), facts([["Sent", moneyShort(node.sent)], ["Received", moneyShort(node.received)], ["Group", String(node.community)]]),
      h("div.row", button("Open account", { small: true, kind: "primary", onclick: () => page.go("accounts", node.id) }), button("Centre here", { small: true, onclick: () => page.go("network", "account", node.id) })),
      partners.length > 0 && h("div", h("h4", "Largest links shown"), h("ul.partners", partners.slice(0, 7).map((link) => {
        const out = link.source === node.id;
        const other = out ? link.target : link.source;
        return h("li", h("button.link-btn", { type: "button", onclick: () => graph.select(other) }, other), h("span.quiet", icon(out ? "right" : "left"), `${out ? "to" : "from"}, ${moneyShort(link.total)}`));
      }))));
  }
  return () => graph?.destroy();
}

/** Play, pause and move through time. */
export function replayBar(graph, data) {
  if (data.replay.length < 2) return null;
  const { replay } = graph;
  const text = h("span.replay-text");
  const position = h("input", { type: "range", min: 0, max: 1000, value: 1000, "aria-label": "Point in time", oninput: () => {
    replay.pause();
    show(replay.first + ((replay.last - replay.first) * position.value) / 1000);
  } });
  const play = h("button.btn.small", { type: "button", onclick: () => {
    if (replay.running) replay.pause();
    else replay.play((time) => describe(time));
    drawButton();
  } });
  const all = button("Whole period", { small: true, kind: "ghost", onclick: () => {
    replay.pause();
    position.value = 1000;
    replay.show(null);
    describe(replay.last, true);
  } });
  const drawButton = () => fill(play, icon(replay.running ? "pause" : "play"), replay.running ? "Pause" : "Replay");
  function describe(time, whole = false) {
    const { count, total } = replay.so_far(time);
    if (!whole) position.value = ((time - replay.first) / Math.max(1, replay.last - replay.first)) * 1000;
    const when = new Date(time - new Date(time).getTimezoneOffset() * 60_000).toISOString().slice(0, 19);
    fill(text, h("strong", whole ? "The whole period" : dateTime(when)), h("span", `${plural(count, "transfer")}${whole ? "" : " so far"}, ${money(total)}`));
    drawButton();
  }
  const show = (time) => {
    replay.show(time);
    describe(time);
  };
  describe(replay.last, true);
  return h("div.replay", play, position, all, text);
}
