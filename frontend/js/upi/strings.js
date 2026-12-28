/* Who pays whom: payer banks on the left, payee banks on the right, and one ribbon for each pair. Its thickness is the number of payments,
   its depth of colour the failure rate. Lights cross in the same proportions; those that fail fall to the ground. */
import { fill, h } from "../core/dom.js";
import { number, percent, plural } from "../core/format.js";
import { calm, fade, mix } from "../core/palette.js";
import { stage } from "../core/stage.js";

const [TOP, GROUND, SLOT, SLOT_SMALL] = [18, 74, 45, 37];
const [CROSSING, ROUND] = [3.4, 40]; // seconds for one payment to cross, and for all payments of the period to pass by

/** A round number near the value, for "one light stands for about 50 payments". */
function rounded(value) {
  if (value <= 1) return 1;
  const size = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 5, 10].map((part) => part * size).reduce((best, part) => (Math.abs(part - value) < Math.abs(best - value) ? part : best));
}

/** options: {matrix, sides: {payer, payee}: the figures of each bank, onpick(side, bank)} */
export function bankStrings({ matrix, sides, onpick }) {
  const names = { payer: matrix.payer_banks, payee: matrix.payee_banks };
  const pairs = names.payer.flatMap((_bank, from) => names.payee.map((_name, to) => ({ from, to, count: matrix.count[from][to], rate: matrix.failure_rate[from][to] }))).filter((pair) => pair.count > 0);
  const total = pairs.reduce((sum, pair) => sum + pair.count, 0);
  const worst = Math.max(...pairs.map((pair) => pair.rate ?? 0), 0.0001);
  const known = { payer: new Map(sides.payer.map((item) => [item.bank, item])), payee: new Map(sides.payee.map((item) => [item.bank, item])) };

  let hover = null; // {side, at} for a bank, {pair} for one ribbon
  const touches = (pair) => !hover || (hover.pair ? hover.pair === pair : pair[hover.side === "payer" ? "from" : "to"] === hover.at);

  /* ------------------------------------------------------------ places */
  let layout = null;
  function arrange(width) {
    const small = width < 760;
    const edge = -parseFloat(getComputedStyle(node).marginLeft) || 0;
    const slot = small ? SLOT_SMALL : SLOT;
    const scale = (small ? 250 : 330) / total;
    const column = (side) => {
      const sums = names[side].map((_bank, at) => pairs.filter((pair) => pair[side === "payer" ? "from" : "to"] === at).reduce((sum, pair) => sum + pair.count, 0));
      let y = TOP;
      return sums.map((sum) => {
        const [thick, room] = [sum * scale, Math.max(slot, sum * scale + 12)];
        const place = { y: y + (room - thick) / 2, middle: y + room / 2, thick, sum, next: y + (room - thick) / 2 };
        y += room;
        return place;
      });
    };
    const places = { payer: column("payer"), payee: column("payee") };
    const words = small ? 92 : Math.min(230, width * 0.17);
    const [left, right] = [edge + words, width - edge - words];
    for (const pair of pairs) {
      const from = places.payer[pair.from];
      const to = places.payee[pair.to];
      pair.thick = pair.count * scale;
      [pair.y0, from.next] = [from.next + pair.thick / 2, from.next + pair.thick];
      [pair.y1, to.next] = [to.next + pair.thick / 2, to.next + pair.thick];
    }
    const deep = Math.max(...["payer", "payee"].map((side) => places[side].at(-1).middle + slot / 2));
    layout = { width, left, right, places, ground: deep + GROUND - 26, tall: deep + GROUND };
    node.style.setProperty("--tall", `${layout.tall}px`);
    for (const side of ["payer", "payee"]) labels[side].forEach((label, at) => label.style.setProperty("--y", `${places[side][at].middle}px`));
    node.style.setProperty("--words", `${words - 16}px`);
  }
  const ease = (t) => t * t * (3 - 2 * t);
  const point = (pair, t) => [layout.left + 6 + (layout.right - layout.left - 12) * t, pair.y0 + (pair.y1 - pair.y0) * ease(t)];

  /* ------------------------------------------------------------ drawing */
  let still = null;
  function weave(width, height, colors, ratio) {
    const key = [width, height, ratio, colors.surface, hover?.side, hover?.at, hover?.pair?.from, hover?.pair?.to].join("|");
    if (still?.key === key) return still.canvas;
    const canvas = still?.canvas ?? h("canvas");
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    const context = canvas.getContext("2d");
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    const deep = colors.color("series-1");
    const faint = mix(colors.surface, deep, 0.2);
    const ordered = [...pairs].sort((a, b) => touches(a) - touches(b) || (a.rate ?? -1) - (b.rate ?? -1)); // what matters lies on top
    for (const pair of ordered) {
      const on = touches(pair);
      const color = pair.rate === null ? colors.color("neutral-mark") : mix(faint, deep, Math.min(1, pair.rate / worst) ** 0.8);
      context.fillStyle = fade(color.startsWith("#") ? color : "#888888", hover ? (on ? 0.94 : 0.09) : 0.74);
      const half = Math.max(0.6, pair.thick / 2 - 0.35);
      context.beginPath();
      for (let part = 0; part <= 30; part++) {
        const [x, y] = point(pair, part / 30);
        context.lineTo(x, y - half);
      }
      for (let part = 30; part >= 0; part--) {
        const [x, y] = point(pair, part / 30);
        context.lineTo(x, y + half);
      }
      context.fill();
    }
    context.fillStyle = colors.ink;
    for (const [side, x] of [["payer", layout.left], ["payee", layout.right - 6]]) {
      layout.places[side].forEach((place, at) => {
        context.globalAlpha = !hover || pairs.some((pair) => touches(pair) && pair[side === "payer" ? "from" : "to"] === at) ? 1 : 0.25;
        context.fillRect(x, place.y, 6, Math.max(1.5, place.thick));
      });
    }
    context.globalAlpha = 1;
    still = { key, canvas };
    return canvas;
  }

  const lights = [];
  let due = 0;
  let open = calm ? 1 : 0;
  let chosen = pairs;
  let sum = total;
  let each = rounded(total / 600);
  /** A pair is drawn in proportion to its payments, and fails as often as they do. */
  function launch() {
    let at = Math.random() * sum;
    const pair = chosen.find((item) => (at -= item.count) < 0) ?? chosen.at(-1);
    const failed = Math.random() < (pair.rate ?? 0);
    lights.push({ pair, t: 0, off: (Math.random() - 0.5) * Math.max(0, pair.thick - 4), fall: failed ? 0.36 + Math.random() * 0.28 : null, pace: 0.85 + Math.random() * 0.3, x: 0, y: 0, down: 0, rest: 0 });
  }

  const scene = stage({ className: "strings-canvas", rate: 32, label: "Ribbons from each payer bank to each payee bank. The buttons at both ends hold the figures of the banks; the table lists every pair.", draw(context, { width, height, step, colors }) {
    if (layout?.width !== width) {
      arrange(width);
      still = null;
      if (Math.abs(height - layout.tall) > 2) return true; // the canvas takes its new height first
    }
    const picture = weave(width, height, colors, scene.canvas.width / width);
    open = Math.min(1, open + step / 1.3);
    context.save();
    if (open < 1) { // the ribbons are drawn from left to right once
      context.beginPath();
      context.rect(0, 0, layout.left + (layout.right - layout.left) * ease(open) + 8, height);
      context.clip();
    }
    context.drawImage(picture, 0, 0, width, height);
    context.restore();

    const middle = (layout.left + layout.right) / 2;
    const half = (layout.right - layout.left) * 0.23;
    const floor = context.createLinearGradient(middle - half, 0, middle + half, 0);
    [[0, 0], [0.2, 1], [0.8, 1], [1, 0]].forEach(([at, alpha]) => floor.addColorStop(at, fade(colors.color("critical"), alpha)));
    context.fillStyle = floor;
    context.fillRect(middle - half, layout.ground + 3, half * 2, 1.5);
    if (calm) return false;

    if (open > 0.7) {
      due += (step * sum) / each / ROUND;
      for (; due >= 1; due--) launch();
    }
    const [gold, red, ink] = [colors.beam, colors.color("critical"), colors.surface];
    for (let index = lights.length - 1; index >= 0; index--) {
      const one = lights[index];
      if (one.fall !== null && one.t >= one.fall) { // it fails: gravity takes it
        one.down += 620 * step;
        one.y = Math.min(layout.ground - (one.off % 4 + 4) * 0.5, one.y + one.down * step);
        if (one.y < layout.ground - 5) one.x += one.pace * 26 * step;
        else one.rest += step;
        if (one.rest > 5) {
          lights.splice(index, 1);
          continue;
        }
      } else {
        one.t += (step * one.pace) / CROSSING;
        if (one.t >= 1) {
          lights.splice(index, 1);
          continue;
        }
        [one.x, one.y] = point(one.pair, one.t);
        one.y += one.off;
      }
      if (!touches(one.pair)) continue;
      const falls = one.fall !== null && one.t >= one.fall;
      context.globalAlpha = falls ? Math.min(1, (5 - one.rest) / 2) : Math.min(1, one.t * 12, (1 - one.t) * 12);
      context.fillStyle = falls ? red : gold;
      context.strokeStyle = ink;
      context.lineWidth = 1.2;
      context.beginPath();
      context.arc(one.x, one.y, falls ? 3 : 3.3, 0, 7);
      context.fill();
      context.stroke();
    }
    context.globalAlpha = 1;
    return true;
  } });

  /* ------------------------------------------------------------ choosing */
  const reading = h("p.strings-reading", { role: "status" });
  const other = { payer: "payee", payee: "payer" };
  const usual = (side, at) => {
    const item = known[side].get(names[side][at]);
    return item ? `${number(item.transactions)}, ${percent(item.failure_rate)} failed` : "";
  };
  function describe() {
    const light = each === 1 ? "Each light is one payment." : `Each light stands for about ${each} payments.`;
    if (!hover) fill(reading, h("strong", `${number(total)} payments`), h("span", `between ${names.payer.length} payer banks and ${plural(names.payee.length, "payee bank")}. ${light} Those that fall have failed.`));
    else if (hover.pair) {
      const { from, to, count, rate } = hover.pair;
      fill(reading, h("strong", `${names.payer[from]} to ${names.payee[to]}`), h("span", `${plural(count, "payment")}, ${rate === null ? "too few to judge the failure rate" : `${percent(rate)} failed`}.`));
    } else {
      const item = known[hover.side].get(names[hover.side][hover.at]);
      fill(reading, h("strong", names[hover.side][hover.at]), h("span", `${hover.side === "payer" ? "sent" : "received"} ${plural(item?.transactions ?? sum, "payment")}, ${percent(item?.failure_rate)} failed. ${light}`));
    }
  }
  function look(next) {
    if (next?.pair === hover?.pair && next?.side === hover?.side && next?.at === hover?.at) return;
    hover = next;
    chosen = hover ? pairs.filter(touches) : pairs;
    sum = chosen.reduce((all, pair) => all + pair.count, 0) || 1;
    each = Math.max(1, rounded(sum / 600));
    due = 0;
    for (const side of ["payer", "payee"]) labels[side].forEach((label, at) => {
      const mine = hover?.pair ? hover.pair[side === "payer" ? "from" : "to"] === at : !hover || side !== hover.side || hover.at === at;
      label.classList.toggle("dim", !mine);
      const pair = hover && !hover.pair && side === other[hover.side] && pairs.find((item) => item[side === "payer" ? "from" : "to"] === at && item[hover.side === "payer" ? "from" : "to"] === hover.at);
      label.lastChild.textContent = pair ? `${number(pair.count)}, ${pair.rate === null ? "too few to judge" : `${percent(pair.rate)} failed`}` : usual(side, at);
    });
    describe();
    scene.wake();
  }
  const labels = Object.fromEntries(["payer", "payee"].map((side) => [side, names[side].map((bank, at) => h("button.strings-bank", { type: "button", class: side, title: `Details of ${bank}`, onclick: () => onpick(side, bank),
    onpointerenter: () => look({ side, at }), onpointerleave: () => look(null), onfocus: () => look({ side, at }), onblur: () => look(null) }, h("strong", bank), h("span", usual(side, at))))]));

  scene.canvas.addEventListener("pointermove", (event) => {
    if (!layout) return;
    const box = scene.canvas.getBoundingClientRect();
    const [x, y] = [event.clientX - box.left, event.clientY - box.top];
    const t = (x - layout.left) / (layout.right - layout.left);
    if (t < 0.02 || t > 0.98) {
      look(null);
      return;
    }
    // among the ribbons under the pointer, the one whose middle is nearest
    const near = pairs.map((pair) => [pair, Math.abs(point(pair, t)[1] - y) - pair.thick / 2]).filter(([, away]) => away < 3).sort((a, b) => a[1] - b[1])[0];
    look(near ? { pair: near[0] } : null);
  });
  scene.canvas.addEventListener("pointerleave", () => look(null));

  const node = h("div.strings", reading, h("div.strings-ends", h("span", "Payer banks"), h("span", "Payee banks")), h("div.strings-field", scene.canvas, labels.payer, labels.payee, h("span.strings-ground", "Failed")));
  describe();
  return node;
}

export const pairTable = (matrix) => ({ rows: matrix.payer_banks.flatMap((payer, from) => matrix.payee_banks.map((payee, to) => ({ payer, payee, count: matrix.count[from][to], rate: matrix.failure_rate[from][to] }))).filter((row) => row.count > 0).sort((a, b) => b.count - a.count),
  columns: [{ label: "Payer bank", cell: (row) => row.payer }, { label: "Payee bank", cell: (row) => row.payee }, { label: "Payments", align: "right", cell: (row) => number(row.count) }, { label: "Failure rate", align: "right", cell: (row) => (row.rate === null ? "Too few" : percent(row.rate)) }] });
