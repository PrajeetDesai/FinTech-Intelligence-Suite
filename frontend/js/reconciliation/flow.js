/* Where every record went: from the first file on the left and the second file on the right, all records travel to what became of them.
   Pairs meet in the middle, single records end there. The thickness of a stream is the number of records. */
import { h } from "../core/dom.js";
import { moneyShort, number, plural } from "../core/format.js";
import { icon } from "../core/icons.js";
import { calm, fade, mix } from "../core/palette.js";
import { stage } from "../core/stage.js";
import { GROUPS } from "./shared.js";

const SIDES = { missing_right: "left", duplicate_left: "left", missing_left: "right", duplicate_right: "right" };

/** options: {summary, right: colour name of the second file, label(row): what became of these records, onpick(row)} */
export function recordFlow({ summary, right, label, onpick }) {
  const rows = summary.statuses.filter((row) => row.count > 0).map((row) => ({ ...row, side: SIDES[row.status] ?? "both", glow: 0 }));
  // single records of both files share a lane: one comes from the left, the other from the right
  const lanes = [];
  for (const row of rows) {
    const twin = row.side !== "both" && lanes.find((lane) => lane.rows.length === 1 && lane.rows[0].side !== "both" && lane.rows[0].side !== row.side && lane.rows[0].group === row.group);
    if (twin) twin.rows.push(row);
    else lanes.push({ rows: [row] });
  }
  const totals = { left: 0, right: 0 };
  for (const row of rows) for (const side of ["left", "right"]) if (row.side === "both" || row.side === side) totals[side] += row.count;
  const scale = 330 / Math.max(totals.left, totals.right, 1);
  const thick = (row) => Math.max(2, row.count * scale);

  let y = 62;
  for (const lane of lanes) {
    lane.band = Math.max(...lane.rows.map(thick));
    lane.words = lane.band < 30; // a thin stream has its name above it, a thick one in it
    if (lane.words) y += 25;
    lane.y = y + lane.band / 2;
    lane.at = lane.words ? y - 13 : lane.y;
    y += lane.band + (lane.words ? 11 : 14);
  }
  const tall = y + 10;
  const starts = { left: (tall - totals.left * scale) / 2, right: (tall - totals.right * scale) / 2 };
  for (const side of ["left", "right"]) {
    let from = starts[side];
    for (const lane of lanes) for (const row of lane.rows) {
      if (row.side !== "both" && row.side !== side) continue;
      row[side] = from + (row.count * scale) / 2;
      from += row.count * scale;
      row.lane = lane;
    }
  }

  let hover = null;
  let still = null; // the streams, drawn once for each size, theme and highlight
  let measured = { width: 0, edge: 0 };
  const bend = (from, to, t) => from + (to - from) * t * t * (3 - 2 * t);
  /** A point on the way of a stream. t runs from the file (0) to the middle (1). */
  function way(row, side, t, width, edge) {
    const [start, middle] = [side === "left" ? edge + 12 : width - edge - 12, width / 2];
    const x = start + (middle - start) * t;
    return [x, bend(row[side], row.lane.y, Math.min(1, t / 0.62))];
  }
  function streams(width, height, colors, edge, ratio) {
    const key = [width, height, colors.surface, hover?.status, ratio].join("|");
    if (still?.key === key) return still.canvas;
    const canvas = still?.canvas ?? h("canvas");
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    const context = canvas.getContext("2d");
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    for (const side of ["left", "right"]) {
      const color = colors.color(side === "left" ? "series-1" : right);
      const from = side === "left" ? edge + 12 : width - edge - 12;
      for (const row of rows) {
        if (row[side] === undefined) continue;
        const strong = hover ? (hover === row ? 0.86 : 0.13) : row.group === "matched" ? 0.4 : 0.72;
        const wash = context.createLinearGradient(from, 0, width / 2, 0);
        wash.addColorStop(0, fade(color, strong));
        wash.addColorStop(0.7, fade(color, strong * 0.82));
        wash.addColorStop(1, fade(color, row.side === "both" ? strong * 0.62 : 0));
        context.fillStyle = wash;
        const half = Math.max(1, (row.count * scale) / 2);
        const wide = Math.max(1, thick(row) / 2);
        context.beginPath();
        for (let part = 0; part <= 40; part++) {
          const [x, at] = way(row, side, part / 40, width, edge);
          context.lineTo(x, at - bend(half, wide, Math.min(1, part / 25)));
        }
        for (let part = 40; part >= 0; part--) {
          const [x, at] = way(row, side, part / 40, width, edge);
          context.lineTo(x, at + bend(half, wide, Math.min(1, part / 25)));
        }
        context.fill();
      }
      context.fillStyle = color; // the file itself
      context.fillRect(side === "left" ? edge : width - edge - 12, starts[side], 12, totals[side] * scale);
    }
    still = { key, canvas };
    return canvas;
  }

  // records on their way; their number follows the size of each stream
  const travellers = [];
  const all = totals.left + totals.right;
  rows.forEach((row, index) => ["left", "right"].forEach((side) => {
    if (row[side] === undefined) return;
    const count = Math.max(2, Math.round((130 * row.count) / Math.max(1, all)));
    for (let at = 0; at < count; at++) travellers.push({ row, side, at: ((at + 0.37 * index) / count) % 1, off: (((at * 0.618 + index * 0.31) % 1) - 0.5) * 0.8, pace: 0.09 + 0.05 * ((at * 0.77) % 1) });
  }));

  const scene = stage({ className: "flow-canvas", rate: 30, label: `The records of ${summary.left_name} and ${summary.right_name} as streams that meet in the middle. The buttons on the streams open the records; a table shows the same numbers.`, draw(context, { width, height, step, colors }) {
    if (width !== measured.width) measured = { width, edge: -parseFloat(getComputedStyle(node).marginLeft) }; // the page's own margin
    const { edge } = measured;
    const ratio = scene.canvas.width / width;
    context.drawImage(streams(width, height, colors, edge, ratio), 0, 0, width, height);
    for (const one of travellers) {
      one.at += step * one.pace * (hover === one.row ? 2.2 : 1);
      if (one.at >= 1) one.at -= 1;
      if (hover && hover !== one.row) continue;
      const [x, at] = way(one.row, one.side, one.at, width, edge);
      const color = colors.color(one.side === "left" ? "series-1" : right);
      const meets = one.row.side === "both";
      const seen = Math.min(1, one.at * 9, meets ? 1 : (1 - one.at) * 4);
      context.fillStyle = fade(mix(color, "#ffffff", meets && one.at > 0.93 ? 0.85 : 0.5), 0.95 * seen);
      context.beginPath();
      context.arc(x, at + one.off * Math.max(0, thick(one.row) - 5), meets && one.at > 0.93 ? 3.1 : 2.3, 0, 7);
      context.fill();
    }
    return !calm;
  } });

  const look = (row) => {
    hover = row;
    for (const item of rows) item.node.classList.toggle("dim", Boolean(row) && row !== item);
    scene.wake();
  };
  for (const row of rows) {
    row.node = h("button.flow-lane", { type: "button", class: `${row.side === "both" ? "" : row.side} ${row.lane.band > 90 ? "big" : ""}`, vars: { "--y": `${row.lane.at}px` }, onclick: () => onpick(row), onpointerenter: () => look(row), onpointerleave: () => look(null), onfocus: () => look(row), onblur: () => look(null) },
      icon(GROUPS[row.group].icon), h("span", h("strong", number(row.count)), ` ${label(row)}`, h("span", ` ${moneyShort(row.value)}`)));
  }
  const end = (side) => h("div.flow-end", { class: side, vars: { "--y": `${starts[side] - 10}px` } }, h("strong", summary[`${side}_name`]), h("span.quiet", plural(summary[`${side}_records`], "record")));
  const node = h("div.flow", { vars: { "--tall": `${tall}px` } }, scene.canvas, end("left"), end("right"), rows.map((row) => row.node));
  return node;
}
