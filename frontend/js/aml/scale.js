/* All accounts on the scale of their scores. Every point is one account; the levels below the scale can be selected. */
import { fill, h } from "../core/dom.js";
import { number, plural } from "../core/format.js";
import { calm, fade, FONT } from "../core/palette.js";
import { stage } from "../core/stage.js";
import { BANDS } from "./graph.js";

const [HEAD, FOOT, WIDTH] = [8, 26, 5]; // WIDTH: points of the score in one pile
const TALLEST = 236;

/** options: {histogram, bands: [{name, from}], counts: {name: accounts}, chosen: [name], onpick(name)} */
export function scoreScale({ histogram, bands, counts, chosen = [], onpick }) {
  const levels = [...bands].sort((a, b) => a.from - b.from).map((band, index, all) => ({ ...band, to: all[index + 1]?.from ?? 100 }));
  const levelAt = (score) => levels.findLast((band) => score >= band.from);
  let picked = new Set(chosen);
  let hover = null;
  let age = calm ? 9 : 0;
  let plan = null;

  function arrange(width) {
    const pile = width / histogram.length;
    const most = Math.max(...histogram, 1);
    let step = 9;
    while (step > 2.2 && Math.ceil(most / Math.max(1, Math.floor((pile - 5) / step))) * step > TALLEST) step -= 0.2;
    const across = Math.max(1, Math.floor((pile - 5) / step));
    const tall = Math.ceil(Math.ceil(most / across) * step) + HEAD + FOOT + 10;
    const dots = histogram.flatMap((count, bin) => Array.from({ length: count }, (_item, index) => {
      const row = Math.floor(index / across);
      const inRow = Math.min(across, count - row * across); // the last row of a pile lies in its middle
      return { bin, x: pile * (bin + 0.5) + (index % across - (inRow - 1) / 2) * step, up: (row + 0.5) * step, late: ((index * 0.618 + bin * 0.27) % 1) * 0.75 + bin * 0.022 };
    }));
    plan = { width, pile, tall, dots, size: step * 0.36 };
    node.style.setProperty("--tall", `${tall}px`);
  }

  const reading = h("p.scale-reading", { role: "status" });
  function describe() {
    if (hover === null) fill(reading, h("strong", plural(histogram.reduce((sum, count) => sum + count, 0), "account")), h("span", "Each point is one account, from no sign of risk on the left to the most on the right."));
    else fill(reading, h("strong", plural(histogram[hover], "account")), h("span", `with a score from ${hover * WIDTH} to ${(hover + 1) * WIDTH}, ${BANDS[levelAt(hover * WIDTH).name].label.toLowerCase()} level`));
  }

  const scene = stage({ className: "scale-canvas", rate: 45, label: `Accounts by score: ${levels.map((band) => `${counts[band.name]} ${BANDS[band.name].label.toLowerCase()}`).join(", ")}.`, draw(context, { width, height, step, colors }) {
    if (plan?.width !== width) {
      arrange(width);
      if (Math.abs(height - plan.tall) > 2) return true;
    }
    age += step || 0.016;
    const ground = height - FOOT;
    const tones = new Map(levels.map((band) => [band.name, colors.color(BANDS[band.name].color)]));
    let moving = false;
    for (const level of levels) {
      const lit = !picked.size || picked.has(level.name);
      for (const strong of [false, true]) { // the pile under the pointer is drawn in a second pass
        context.beginPath();
        for (const dot of plan.dots) {
          if (levelAt(dot.bin * WIDTH) !== level || (dot.bin === hover) !== strong) continue;
          const part = Math.min(1, Math.max(0, (age - dot.late) / 0.55));
          if (part < 1) moving = true;
          if (part <= 0) continue;
          const y = -8 + (ground - dot.up + 8) * part * part; // they fall into place
          context.moveTo(dot.x + plan.size, y);
          context.arc(dot.x, y, strong ? plan.size * 1.3 : plan.size, 0, 7);
        }
        context.fillStyle = fade(tones.get(level.name), lit ? 1 : 0.2);
        context.fill();
      }
    }
    context.strokeStyle = colors.ink;
    context.fillStyle = colors.ink2;
    context.lineWidth = 1;
    context.font = `480 13.5px ${FONT}`;
    context.textBaseline = "alphabetic";
    context.beginPath();
    context.moveTo(0, ground + 0.5);
    context.lineTo(width, ground + 0.5);
    for (let score = 0; score <= 100; score++) {
      const x = Math.min(width - 0.5, Math.round((score / 100) * width) + 0.5);
      if (score % 5 && width < 700) continue;
      context.moveTo(x, ground);
      context.lineTo(x, ground + (score % 10 ? (score % 5 ? 3 : 6) : 9));
    }
    context.stroke();
    for (let score = 0; score <= 100; score += width < 700 ? 20 : 10) {
      context.textAlign = score === 0 ? "left" : score === 100 ? "right" : "center";
      context.fillText(String(score), (score / 100) * width, ground + 23);
    }
    return moving;
  } });
  const at = (event) => Math.max(0, Math.min(histogram.length - 1, Math.floor((event.clientX - scene.canvas.getBoundingClientRect().left) / plan.pile)));
  const look = (bin) => {
    if (bin === hover) return;
    hover = bin;
    describe();
    scene.wake();
  };
  scene.canvas.addEventListener("pointermove", (event) => plan && look(at(event)));
  scene.canvas.addEventListener("pointerleave", () => look(null));
  scene.canvas.addEventListener("click", (event) => plan && onpick(levelAt(at(event) * WIDTH).name));

  const buttons = levels.map((band) => h("button", { type: "button", "aria-pressed": String(picked.has(band.name)), vars: { "--part": band.to - band.from, "--key": `var(--${BANDS[band.name].color})` }, onclick: () => onpick(band.name) },
    h("strong", number(counts[band.name] ?? 0)), h("span", BANDS[band.name].label)));
  const node = h("div.scores", reading, scene.canvas, h("div.scale-levels", { role: "group", "aria-label": "Levels" }, buttons));
  describe();
  return {
    node,
    choose(names) {
      picked = new Set(names);
      buttons.forEach((item, index) => item.setAttribute("aria-pressed", String(picked.has(levels[index].name))));
      scene.wake();
    },
  };
}

export const scaleTable = (histogram) => ({ rows: histogram.map((count, bin) => ({ count, bin })), columns: [{ label: "Score", cell: (row) => `${row.bin * WIDTH} to ${(row.bin + 1) * WIDTH}` }, { label: "Accounts", align: "right", cell: (row) => number(row.count) }] });
