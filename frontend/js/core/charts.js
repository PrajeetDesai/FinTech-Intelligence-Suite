/* Charts. Each helper returns a description; figure() turns it into a panel with a legend, a chart and a table. */
/* global Chart */
import { fill, h } from "./dom.js";
import { date, number, percentTick, tick, weekdayDate } from "./format.js";
import { icon } from "./icons.js";
import { calm, fade, FONT, mix, theme } from "./palette.js";
import { table } from "./ui.js";

const fontReady = document.fonts.load(`500 13px ${FONT}`).catch(() => null);

/* ------------------------------------------------------------ drawing on top of Chart.js */
const crosshair = {
  id: "crosshair",
  afterDatasetsDraw(chart, _args, options) {
    const active = chart.tooltip?.getActiveElements?.() ?? [];
    if (!options.color || !active.length) return;
    const { ctx, chartArea } = chart;
    ctx.save();
    ctx.strokeStyle = options.color;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(active[0].element.x, chartArea.top);
    ctx.lineTo(active[0].element.x, chartArea.bottom);
    ctx.stroke();
    ctx.restore();
  },
};

const references = {
  id: "references",
  afterDatasetsDraw(chart, _args, options) {
    const { ctx, chartArea, scales } = chart;
    for (const line of options.lines ?? []) {
      const across = line.axis !== "x";
      const at = (across ? scales.y : scales.x).getPixelForValue(line.value);
      if (across ? at < chartArea.top - 1 || at > chartArea.bottom + 1 : at < chartArea.left - 1 || at > chartArea.right + 1) continue;
      ctx.save();
      ctx.strokeStyle = options.color;
      ctx.lineWidth = 1.5;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      if (across) {
        ctx.moveTo(chartArea.left, at);
        ctx.lineTo(chartArea.right, at);
      } else {
        ctx.moveTo(at, chartArea.top);
        ctx.lineTo(at, chartArea.bottom);
      }
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.font = `500 12px ${FONT}`;
      ctx.lineJoin = "round";
      const width = ctx.measureText(line.label).width;
      const right = across || at + width + 10 > chartArea.right;
      ctx.textAlign = right ? "right" : "left";
      const x = across ? chartArea.right - 4 : right ? at - 6 : at + 6;
      const y = across ? (at - 7 < chartArea.top + 8 ? at + 15 : at - 7) : chartArea.top + 11;
      ctx.lineWidth = 4;
      ctx.strokeStyle = options.halo;
      ctx.strokeText(line.label, x, y);
      ctx.fillStyle = options.color;
      ctx.fillText(line.label, x, y);
      ctx.restore();
    }
  },
};

/** Names each line at its right end, moved apart where two ends would overlap. */
const endLabels = {
  id: "endLabels",
  afterDatasetsDraw(chart, _args, options) {
    if (!options.show) return;
    const { ctx, chartArea } = chart;
    const ends = chart.data.datasets.map((set, index) => {
      const points = chart.getDatasetMeta(index).data;
      for (let last = points.length - 1; last >= 0; last--) if (set.data[last] !== null) return { name: set.label, color: set.borderColor, y: points[last].y };
      return null;
    }).filter((item, index) => item && !chart.data.datasets[index].silent).sort((a, b) => a.y - b.y);
    const gap = 15;
    ends.forEach((item, index) => { item.at = index ? Math.max(item.y, ends[index - 1].at + gap) : Math.max(item.y, chartArea.top + 4); });
    const overflow = ends.length ? ends.at(-1).at - chartArea.bottom : 0;
    if (overflow > 0) ends.forEach((item) => { item.at -= overflow; });
    ctx.save();
    ctx.font = `500 12px ${FONT}`;
    ctx.textBaseline = "middle";
    for (const item of ends) {
      ctx.fillStyle = item.color;
      ctx.fillRect(chartArea.right + 7, item.at - 1, 8, 2.5);
      ctx.fillStyle = options.color;
      ctx.fillText(item.name, chartArea.right + 19, item.at + 1);
    }
    ctx.restore();
  },
};

/** Columns stand on the ground and cast a short shadow, away from the sun. */
const shadows = {
  id: "shadows",
  beforeDatasetsDraw(chart, _args, options) {
    if (!options.color) return;
    const { ctx, chartArea, scales } = chart;
    const sun = Number(getComputedStyle(document.documentElement).getPropertyValue("--sun-x")) || 0;
    const ground = scales.y.getPixelForValue(0);
    const { stacked } = scales.y.options;
    if (ground < chartArea.bottom - 2) return; // columns below the line leave no room for a shadow
    ctx.save();
    ctx.beginPath();
    ctx.rect(chartArea.left, chartArea.top, chartArea.right - chartArea.left, chartArea.bottom - chartArea.top + 12);
    ctx.clip();
    ctx.fillStyle = options.color;
    chart.data.datasets.forEach((set, index) => {
      if (index && stacked) return;
      for (const bar of chart.getDatasetMeta(index).data) {
        const tall = Math.max(0, ground - bar.y);
        if (tall < 2) continue;
        const [half, reach, drop] = [bar.width / 2, sun * Math.min(26, 5 + tall * 0.13), 9];
        ctx.beginPath();
        ctx.moveTo(bar.x - half, ground);
        ctx.lineTo(bar.x + half, ground);
        ctx.lineTo(bar.x + half + reach, ground + drop);
        ctx.lineTo(bar.x - half + reach, ground + drop);
        ctx.fill();
      }
    });
    ctx.restore();
  },
};

/** Colour that is strong at the top of a shape and fades towards the ground. */
function lit(color, top, bottom) {
  return (context) => {
    const { ctx, chartArea } = context.chart;
    if (!chartArea) return color;
    const wash = ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom);
    wash.addColorStop(0, fade(color, top));
    wash.addColorStop(1, fade(color, bottom));
    return wash;
  };
}

/** A column that is a little darker towards the ground. */
const solid = (color, ground) => (context) => {
  const { ctx, chartArea, scales } = context.chart;
  if (!chartArea) return color;
  const line = scales.y.getPixelForValue(0);
  const wash = ctx.createLinearGradient(0, chartArea.top, 0, line);
  wash.addColorStop(0, color);
  wash.addColorStop(0.45, color);
  wash.addColorStop(1, mix(color, ground, 0.3));
  return context.raw < 0 ? color : wash;
};

function setup() {
  if (setup.done) return;
  setup.done = true;
  Chart.register(crosshair, references, endLabels, shadows);
  Chart.defaults.font.family = FONT;
  Chart.defaults.font.size = 13.5;
}

function textWidth(texts) {
  const ctx = document.createElement("canvas").getContext("2d");
  ctx.font = `500 12px ${FONT}`;
  return Math.max(...texts.map((text) => ctx.measureText(text).width));
}

const tooltip = (colors) => ({
  backgroundColor: colors.ink, titleColor: colors.surface, bodyColor: colors.surface, footerColor: colors.surface,
  titleFont: { weight: 640, size: 14.5 }, bodyFont: { size: 14.5 }, footerFont: { weight: 400, size: 13.5 }, padding: { x: 14, y: 10 }, cornerRadius: 3,
  boxWidth: 9, boxHeight: 9, boxPadding: 5, caretSize: 0, caretPadding: 12, multiKeyBackground: colors.ink,
});

/** Options shared by line and column charts. */
function cartesian(spec, colors, series) {
  const named = series.filter((item) => !item.silent);
  const ends = spec.endLabels ? textWidth(named.map((item) => item.name)) + 24 : 6;
  return {
    responsive: true, maintainAspectRatio: false, animation: calm ? false : { duration: 620, easing: "easeOutQuart" }, normalized: true,
    interaction: { mode: "index", intersect: false }, layout: { padding: { top: 8, right: ends } },
    scales: {
      x: { stacked: spec.stacked, grid: { display: false }, border: { color: colors.rule }, title: { display: Boolean(spec.xTitle), text: spec.xTitle, color: colors.ink2 },
        ticks: { color: colors.ink2, maxRotation: 0, autoSkipPadding: 16, padding: 5, callback: (value) => (spec.x ?? String)(spec.labels[value]) },
        afterBuildTicks: spec.keep && ((axis) => { axis.ticks = axis.ticks.filter((mark) => spec.keep(spec.labels[mark.value], spec.labels.length)); }) },
      y: { stacked: spec.stacked, min: spec.min, max: spec.max, beginAtZero: spec.fromZero !== false, grid: { color: colors.hairline, drawTicks: false }, border: { display: false },
        title: { display: Boolean(spec.yTitle), text: spec.yTitle, color: colors.ink2 },
        ticks: { color: colors.ink2, padding: 8, maxTicksLimit: 6, callback: (value) => (spec.tick ?? tick)(value) },
        afterBuildTicks: spec.mirror && ((axis) => { axis.ticks = axis.ticks.filter((mark) => mark.value >= 0); }) },
    },
    onClick: spec.onpick && ((_event, found) => found.length && spec.onpick(found[0].index)),
    onHover: spec.onpick && ((event, found) => { event.native.target.style.cursor = found.length ? "pointer" : "default"; }),
    plugins: {
      legend: { display: false }, shadows: { color: spec.kind === "bar" && (spec.labels?.length ?? 99) <= 45 ? colors.hairline : null }, crosshair: { color: spec.kind === "line" ? colors.rule : null },
      references: { lines: spec.references, color: colors.ink2, halo: colors.surface }, endLabels: { show: Boolean(spec.endLabels), color: colors.ink2 },
      tooltip: { ...tooltip(colors), filter: (item) => !series[item.datasetIndex].silent && item.raw !== null,
        callbacks: {
          title: (items) => (items.length ? (spec.xLong ?? spec.x ?? String)(spec.labels[items[0].dataIndex]) : ""),
          label: (item) => ` ${item.dataset.label}: ${(series[item.datasetIndex].format ?? spec.format ?? number)(item.raw)}`,
          labelColor: (item) => {
            const color = colors.color(series[item.datasetIndex].color);
            return { backgroundColor: color, borderColor: color, borderRadius: 2 };
          },
          footer: (items) => (items.length ? spec.detail?.(items[0].dataIndex) ?? "" : ""),
        } },
    },
  };
}

/* ------------------------------------------------------------ chart kinds */
const autoTable = (spec) => () => ({
  columns: [{ label: spec.xName ?? "Date", cell: (index) => (spec.xLong ?? spec.x ?? String)(spec.labels[index]) },
    ...spec.series.filter((item) => !item.silent).map((item) => ({ label: item.name, align: "right", cell: (index) => (item.format ?? spec.format ?? number)(item.values[index]) }))],
  rows: spec.labels.map((_label, index) => index),
});

/** series: {name, values, color, area, dash, silent, band: "low"|"high", marks: Set of indexes} */
export function lines(spec) {
  const named = spec.series.filter((item) => !item.silent && !item.band);
  const full = { endLabels: named.length > 1 && named.length <= 4, ...spec, kind: "line" };
  return {
    legend: spec.series.filter((item) => item.legend !== false && !item.silent)
      .map((item) => ({ label: item.name, color: item.color, kind: item.marker ? "dot" : item.band ? "" : item.dash ? "dash" : "line", faint: Boolean(item.band) })),
    table: autoTable(spec),
    config: (colors) => ({
      type: "line",
      data: { labels: spec.labels, datasets: spec.series.map((item) => {
        const color = colors.color(item.color);
        const lone = (context) => (item.values[context.dataIndex - 1] ?? null) === null && (item.values[context.dataIndex + 1] ?? null) === null;
        return { label: item.name, data: item.values, silent: item.silent || item.band || item.marker, borderColor: color, borderWidth: item.band ? 0 : 2.4, borderDash: item.dash ? [5, 4] : [],
          borderJoinStyle: "round", borderCapStyle: "round", showLine: !item.marker, pointRadius: item.marker ? 5 : item.band ? 0 : (context) => (lone(context) ? 3 : 0),
          pointHoverRadius: item.band ? 0 : 5, pointBackgroundColor: color, pointBorderColor: colors.surface, pointBorderWidth: 2, pointHoverBorderWidth: 2, pointHoverBackgroundColor: color,
          pointHoverBorderColor: colors.surface, spanGaps: false, stepped: item.stepped, order: item.marker ? 0 : item.band ? 3 : 1,
          fill: item.fillTo !== undefined ? { target: item.fillTo, above: fade(color, 0.17), below: fade(color, 0.17) } : item.area ? { target: "origin", above: lit(color, 0.42, 0.02), below: lit(color, 0.02, 0.42) } : false };
      }) },
      options: cartesian(full, colors, spec.series),
    }),
  };
}

/** Vertical columns, side by side or stacked. */
export function columns(spec) {
  const { series, stacked } = spec;
  const isTop = (index, at) => !stacked || !series.slice(index + 1).some((other) => other.values[at] > 0);
  return {
    legend: series.map((item) => ({ label: item.name, color: item.color })),
    table: autoTable(spec),
    config: (colors) => ({
      type: "bar",
      data: { labels: spec.labels, datasets: series.map((item, index) => ({
        label: item.name, data: item.values, maxBarThickness: 34, categoryPercentage: spec.tight ? 0.94 : 0.82, barPercentage: series.length > 1 && !stacked ? 0.92 : 0.96,
        backgroundColor: (context) => solid(colors.color(spec.colorAt?.(context.dataIndex, index) ?? item.color), colors.surface)(context), hoverBackgroundColor: (context) => mix(colors.color(spec.colorAt?.(context.dataIndex, index) ?? item.color), "#ffffff", 0.22), borderSkipped: false, borderColor: colors.surface,
        // A thin line of the background separates stacked parts.
        borderWidth: (context) => ({ top: spec.mirror && index > 0 && context.raw ? 1.5 : 0, left: 0, right: 0, bottom: stacked && !spec.mirror && index > 0 && context.raw ? 1.5 : 0 }),
        borderRadius: (context) => (spec.mirror || isTop(index, context.dataIndex) ? 2 : 0),
      })) },
      options: cartesian({ ...spec, kind: "bar" }, colors, series),
    }),
  };
}

/** Lines on two numeric axes, such as ROC curves. series: {name, color, points: [{x, y}], dash, dots} */
export function curves(spec) {
  return {
    legend: spec.series.map((item) => ({ label: item.name, color: item.color, kind: item.dash ? "dash" : "line" })),
    table: spec.table,
    config: (colors) => {
      const options = cartesian({ ...spec, labels: [], series: [] }, colors, []);
      const axis = (side) => ({ ...options.scales[side], type: "linear", stacked: false, min: 0, max: spec[`${side}Max`] ?? 1, grid: { color: colors.hairline, drawTicks: false },
        ticks: { ...options.scales[side].ticks, maxTicksLimit: 6, callback: (value) => (spec.tick ?? percentTick)(value) } });
      return {
        type: "line",
        data: { datasets: spec.series.map((item) => {
          const color = colors.color(item.color);
          return { label: item.name, data: item.points, borderColor: color, borderWidth: item.dash ? 1.5 : 2, borderDash: item.dash ? [5, 4] : [], pointRadius: item.dots ? 4 : 0, pointHoverRadius: item.dash ? 0 : 5,
            pointBackgroundColor: color, pointBorderColor: colors.surface, pointBorderWidth: 2, pointHoverBackgroundColor: color, pointHoverBorderColor: colors.surface, silent: item.dash };
        }) },
        options: { ...options, interaction: { mode: "nearest", axis: "xy", intersect: false }, scales: { x: axis("x"), y: axis("y") },
          plugins: { ...options.plugins, crosshair: {}, tooltip: { ...tooltip(colors), filter: (item) => !item.dataset.silent,
            callbacks: { title: (items) => items[0]?.dataset.label ?? "", label: (item) => ` ${spec.label(item.raw)}`, labelColor: (item) => ({ backgroundColor: item.dataset.borderColor, borderColor: item.dataset.borderColor, borderRadius: 2 }) } } } },
      };
    },
  };
}

export function legendRow(items) {
  return h("div.legend", items.map((item) => h("span", h("i", { class: item.kind ?? "", vars: { "--key": item.faint ? `color-mix(in oklab, var(--${item.color}) 24%, var(--surface))` : `var(--${item.color})` } }), item.label)));
}

/* ------------------------------------------------------------ the panel around a chart */
const live = new Set();

function sweep() {
  for (const item of live) {
    if (item.canvas.isConnected || item.fresh) continue;
    item.chart?.destroy();
    live.delete(item);
  }
}
document.addEventListener("themechange", () => {
  sweep();
  live.forEach((item) => item.draw());
});

function canvasFor(chart, height, label) {
  setup();
  sweep();
  const canvas = h("canvas", { role: "img", "aria-label": label });
  const holder = h("div.figure-canvas", canvas);
  holder.style.height = `${height}px`;
  const item = { canvas, chart: null, fresh: true, draw() {
    item.chart?.destroy();
    item.chart = canvas.isConnected ? new Chart(canvas, chart.config(theme(canvas))) : null;
  } };
  live.add(item);
  fontReady.then(() => requestAnimationFrame(() => {
    item.fresh = false;
    if (canvas.isConnected) item.draw();
  }));
  return holder;
}

/** chart: result of lines(), columns() or curves(), or {node, table, legend} for a chart made of HTML. */
export function figure({ title, note, chart, height = 250, tools, className = "", foot }) {
  const body = h("div.figure-body");
  let asTable = false;
  const toggle = h("button.btn.ghost.small.icon-only", { type: "button", onclick: () => {
    asTable = !asTable;
    draw();
  } });
  function draw() {
    const next = asTable ? "Show as chart" : "Show as table";
    toggle.setAttribute("aria-label", `${next}: ${title}`);
    toggle.title = next;
    fill(toggle, icon(asTable ? "chart" : "table"));
    if (asTable) {
      const { columns: heads, rows } = chart.table();
      const list = table(heads, rows, { caption: title });
      list.classList.add("figure-table");
      list.style.maxHeight = `${Math.max(height, 220) + 24}px`;
      fill(body, list);
    } else {
      fill(body, chart.legend?.length > 1 && legendRow(chart.legend), chart.node ? chart.node() : canvasFor(chart, height, note ? `${title}. ${typeof note === "string" ? note : ""}` : title));
    }
  }
  draw();
  // "redraw" is sent by views that keep a figure and give it new data
  return h("figure.panel", { class: className, onredraw: () => asTable && draw() }, h("div.panel-head", h("div", h("h3", title), note && h("p", note)), h("div.row.tools", tools, chart.table && toggle)), body, foot && h("p.figure-foot", foot));
}

/* ------------------------------------------------------------ labels for time axes */
export function timeLabels(granularity) {
  if (granularity === "hour") {
    const hour = (text) => `${Number(text.slice(11, 13))}:00`;
    // Midnights carry the date. A short period also gets its middays.
    const keep = (text, count) => text.slice(11, 13) === "00" || (count <= 120 && text.slice(11, 13) === "12");
    return { keep, x: (text) => (text.slice(11, 13) === "00" ? date(text, false) : hour(text)), xLong: (text) => `${weekdayDate(text)}, ${hour(text)}` };
  }
  if (granularity === "month") return { x: (text) => date(text).split(" ").slice(1).join(" "), xLong: (text) => date(text).split(" ").slice(1).join(" ") };
  if (granularity === "week") return { x: (text) => date(text, false), xLong: (text) => `Week from ${date(text)}` };
  return { x: (text) => date(text, false), xLong: (text) => `${weekdayDate(text)} ${text.slice(0, 4)}` };
}
