/* What happened in all projects, and the background jobs with their errors. */
import { debounce, fill, h } from "../core/dom.js";
import { download, get, query } from "../core/api.js";
import { dateTime, number, parse, percent, sentence } from "../core/format.js";
import { glyph } from "../core/icons.js";
import { mountShell, suiteInfo } from "../core/shell.js";
import { button, failure, field, loading, pagedTable, region, select, table, tag } from "../core/ui.js";

const STATES = { queued: ["Waiting", "", "clock"], running: ["Running", "accent", "clock"], done: ["Finished", "good"], failed: ["Failed", "critical"] };

async function start() {
  const host = document.getElementById("content");
  fill(host, loading());
  mountShell("history");
  try {
    const [{ modules }, { actions }] = await Promise.all([suiteInfo(), get("history", { size: 5 })]);
    draw(host, modules, actions);
  } catch (error) {
    fill(host, failure(error, start));
  }
}

function draw(host, modules, actions) {
  const nameOf = (id) => modules.find((item) => item.id === id)?.short ?? id;
  const project = (row) => h("span.project", { data: { module: row.module } }, glyph(row.module), nameOf(row.module));
  const state = { module: "", action: "", search: "" };
  const rows = pagedTable({
    noun: ["entry", "entries"], blank: "Nothing matches these filters.", load: ({ page, size }) => get("history", { ...state, page, size }),
    columns: [{ label: "When", class: "nowrap", cell: (row) => dateTime(row.created_at) }, { label: "Project", class: "nowrap", cell: project }, { label: "Kind", class: "nowrap", cell: (row) => sentence(row.action) },
      { label: "What happened", main: true, class: "wide", cell: (row) => [h("strong", row.title), details(row.detail)] }], caption: "History",
  });
  const pick = (key) => (event) => {
    state[key] = event.target.value;
    rows.restart();
  };
  const search = h("input.input", { type: "search", placeholder: "Any word", oninput: debounce(() => pick("search")({ target: search })) });
  const jobs = h("section.panel.flush");
  const refreshJobs = region(jobs, () => get("jobs", { limit: 25 }), (list) => [
    h("div.panel-head", h("div", h("h3", "Background jobs"), h("p", "Longer work such as training. A failed job says why.")), button("Refresh", { small: true, onclick: () => refreshJobs() })),
    list.length ? table([{ label: "Started", class: "nowrap", cell: (row) => dateTime(row.created_at) }, { label: "Project", class: "nowrap", cell: project }, { label: "Job", main: true, class: "wide", cell: (row) => [h("strong", row.title), row.error && h("div.small.need", row.error)] },
      { label: "Status", cell: (row) => tag(...STATES[row.status]) }, { label: "Took", align: "right", cell: (row) => (row.finished_at ? took(row) : "–") }], list, { caption: "Background jobs" }) : h("div.empty", h("p", "No job has run yet."))]);
  fill(host, h("div.stack",
    h("div.filters", field("Project", select([["", "All"], ...modules.map((item) => [item.id, item.short])], "", { onchange: pick("module") })), field("Kind", select([["", "All"], ...actions.map((name) => [name, sentence(name)])], "", { onchange: pick("action") })),
      field("Search", search), h("div.row.push", button("Download (CSV)", { icon: "download", onclick: () => download(`history/export${query(state)}`) }))),
    rows.node, jobs));
  refreshJobs();
  document.addEventListener("jobdone", () => {
    rows.refresh();
    refreshJobs();
  });
}

function took({ created_at: from, finished_at: to }) {
  const seconds = (parse(to) - parse(from)) / 1000;
  return seconds < 90 ? `${number(Math.max(1, seconds))} s` : `${number(seconds / 60, 1)} min`;
}

function details(detail) {
  const parts = Object.entries(detail ?? {}).filter(([key, value]) => value !== null && value !== "" && !key.endsWith("_id") && typeof value !== "object");
  return parts.length > 0 && h("div.small.quiet", parts.map(([key, value]) => `${key === "roc_auc" ? "ROC AUC" : sentence(key)}: ${typeof value !== "number" ? value : ["match_rate", "probability"].includes(key) ? percent(value) : number(value, Number.isInteger(value) ? 0 : 3)}`).join(" \u2022 "));
}
start();
