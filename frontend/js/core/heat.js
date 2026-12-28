/* Heat maps made of table cells, so each value can be read by eye, pointer or screen reader. */
import { fill, h } from "./dom.js";
import { figure } from "./charts.js";
import { segmented } from "./ui.js";

let tip;
function showTip(event, content) {
  tip ??= document.body.appendChild(h("div.tip", { hidden: true }));
  if (!content) {
    tip.hidden = true;
    return;
  }
  fill(tip, content);
  tip.hidden = false;
  const { width, height } = tip.getBoundingClientRect();
  tip.style.left = `${Math.min(event.clientX + 14, innerWidth - width - 10)}px`;
  tip.style.top = `${event.clientY + 18 + height > innerHeight ? event.clientY - height - 12 : event.clientY + 18}px`;
}

/**
 * views: [{label, values[row][column], format, counts, minimum}]. A cell with fewer than `minimum` cases stays blank,
 * because a rate from a handful of payments says little.
 */
export function heatFigure({ title, note, className, rows, columns, columnName = String, views, showNumbers = false, slanted = false, wide = false, corner = "", foot }) {
  let view = views[0];
  const holder = h("div");
  const usable = (row, column) => view.values[row][column] !== null && (!view.minimum || view.counts[row][column] >= view.minimum);

  function draw() {
    const all = rows.flatMap((_row, r) => columns.map((_column, c) => (usable(r, c) ? view.values[r][c] : null))).filter((value) => value !== null);
    const [low, high] = [view.fromZero === false ? Math.min(...all) : 0, Math.max(...all, 0)];
    const depth = (value) => (high === low ? 0 : (value - low) / (high - low));
    const cell = (r, c) => {
      const value = view.values[r][c];
      const name = `${rows[r]}, ${columnName(columns[c])}`;
      if (!usable(r, c)) return h("td.none", { onpointermove: (event) => showTip(event, [h("b", name), h("div", "Too few payments to judge")]), onpointerleave: () => showTip() }, h("span.sr-only", "Too few"));
      const t = depth(value);
      return h("td", { vars: { "--t": (0.04 + 0.8 * t).toFixed(3) }, onpointerleave: () => showTip(),
        onpointermove: (event) => showTip(event, [h("b", name), h("div", `${view.label}: ${view.format(value)}`), view.counts && h("div", `Based on ${view.counts[r][c].toLocaleString("en-IN")} payments`)]) },
      showNumbers ? view.short(value) : h("span.sr-only", view.format(value)));
    };
    fill(holder,
      h("div.table-wrap", h("table.heat", { class: slanted ? "" : "week", vars: { "--columns": columns.length } }, h("caption.sr-only", `${title}: ${view.label}`),
        h("thead", h("tr", h("th.rowhead", corner), columns.map((column, index) => h("th", { scope: "col", class: slanted ? "slanted" : "colhead" }, h("span", { "aria-label": columnName(column) }, wide && index % 3 ? "" : String(column)))))),
        h("tbody", rows.map((row, r) => h("tr", h("th.rowhead", { scope: "row", title: row }, row), columns.map((_column, c) => cell(r, c))))))),
      h("div.scale", view.format(low), h("i"), view.format(high)));
  }
  draw();
  const table = () => ({ rows: rows.map((_row, index) => index), columns: [{ label: "", cell: (r) => h("strong", rows[r]) }, ...columns.map((column, c) => ({ label: columnName(column), align: "right", cell: (r) => (usable(r, c) ? view.format(view.values[r][c]) : "") }))] });
  return figure({ title, note, className, foot, chart: { node: () => holder, table },
    tools: views.length > 1 && segmented(title, views.map((item) => [item.label, item.label]), view.label, (label) => {
      view = views.find((item) => item.label === label);
      draw();
    }, true) });
}
