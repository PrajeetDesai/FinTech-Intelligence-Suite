/* One account between those who pay it, on the left, and those it pays, on the right. The width of a stream is the money, each light in it
   is a transfer. Whatever does not belong to a named contact flows with the others, so both sides add up to the totals. */
import { h } from "../core/dom.js";
import { moneyShort, plural } from "../core/format.js";
import { calm, fade, isDark } from "../core/palette.js";
import { glide, stage } from "../core/stage.js";
import { BANDS } from "./graph.js";

const [HEAD, ROW, LOW] = [92, 50, 22]; // heights: the totals, one contact at least, room below
const CROSSING = 3.2; // seconds a light needs from one end of a stream to the other
const MOST = 60; // lights on one side
const SIDES = [["received", -1], ["sent", 1]];
const curve = (part, a, b, c, d) => a * (1 - part) ** 3 + 3 * b * part * (1 - part) ** 2 + 3 * c * part ** 2 * (1 - part) + d * part ** 3;

/** data is the reply for one account, bands the levels of the settings from the highest to the lowest. */
export function passage(data, bands) {
  const sum = (rows, key) => rows.reduce((total, row) => total + row[key], 0);
  const flow = (name) => {
    const rows = data.contacts.filter((item) => item[`${name}_count`] > 0).map((item) => ({ account: item.account, score: item.risk_score, money: item[`${name}_total`], count: item[`${name}_count`] })).sort((a, b) => b.money - a.money);
    const others = { account: null, money: data[name].total - sum(rows, "money"), count: data[name].count - sum(rows, "count") };
    return others.count > 0 ? [...rows, others] : rows;
  };
  const flows = { received: flow("received"), sent: flow("sent") };
  const unit = Math.max(1, Math.ceil(Math.max(data.received.count, data.sent.count) / MOST)); // transfers behind one light
  const narrow = matchMedia("(max-width: 860px)");
  const opening = { grown: calm ? 1 : 0 };
  const plan = { small: null, radius: 0, middle: 0 };
  let chosen = null;
  let time = 0;

  /** Gives every contact as much height as its stream is wide, so that no stream covers another. */
  function arrange() {
    plan.small = narrow.matches;
    plan.radius = plan.small ? 27 : 104;
    const scale = (plan.radius * 1.66) / Math.max(data.received.total, data.sent.total, 1);
    const heights = SIDES.map(([name]) => {
      for (const row of flows[name]) {
        row.thick = Math.max(1.8, row.money * scale);
        row.tall = Math.max(ROW, Math.round(row.thick + 14));
        row.node.style.height = `${row.tall}px`;
      }
      return sum(flows[name], "tall");
    });
    const tall = Math.max(...heights, plan.radius * 2 + 40);
    plan.middle = HEAD + tall / 2;
    node.style.setProperty("--tall", `${HEAD + tall + LOW}px`);
    node.style.setProperty("--middle", `${plan.middle}px`);
    SIDES.forEach(([name], at) => {
      const skip = (tall - heights[at]) / 2;
      sides[at].style.setProperty("--above", `${HEAD + skip}px`);
      let y = HEAD + skip;
      for (const row of flows[name]) {
        row.y = y + row.tall / 2;
        y += row.tall;
      }
    });
  }

  const scene = stage({ className: "passage-canvas", rate: 40, label: `${data.account} received ${moneyShort(data.received.total)} and sent ${moneyShort(data.sent.total)}. The accounts on both sides are listed next to the picture.`, draw(context, { width, height, step, colors }) {
    if (narrow.matches !== plan.small) arrange();
    const { radius, middle: cy } = plan;
    const cx = width / 2;
    const words = sides[0].offsetWidth;
    const dark = isDark();
    time += step;
    glide(opening, "grown", 1, step, 3);

    // the glow around the account
    const reach = Math.min(radius * 2.5, cy, height - cy);
    const light = dark ? "#b9ccff" : "#ffffff";
    const halo = context.createRadialGradient(cx, cy, radius * 0.9, cx, cy, reach);
    halo.addColorStop(0, fade(light, dark ? 0.42 : 0.95));
    halo.addColorStop(0.3, fade(light, dark ? 0.12 : 0.5));
    halo.addColorStop(1, fade(light, 0));
    context.fillStyle = halo;
    context.fillRect(cx - reach, cy - reach, reach * 2, reach * 2);

    const lights = [];
    for (const [name, side] of SIDES) {
      const color = colors.color(side < 0 ? "series-1" : "series-2");
      let inner = cy - (sum(flows[name], "thick") * opening.grown) / 2;
      flows[name].forEach((row, at) => {
        const wide = (row.thick * opening.grown) / 2;
        const middle = inner + wide;
        inner += wide * 2;
        const start = side < 0 ? words + 12 : width - words - 12;
        const end = cx + side * radius * 0.5; // hidden behind the disc
        const edge = cx + side * radius;
        const bend = (start + edge) / 2;
        const strong = !chosen || chosen === row ? 1 : 0.18;
        const paint = context.createLinearGradient(start, 0, edge, 0);
        paint.addColorStop(0, fade(color, (row.thick < 6 ? 0.62 : 0.34) * strong));
        paint.addColorStop(1, fade(color, 0.95 * strong));
        context.fillStyle = paint;
        context.beginPath();
        context.moveTo(start, row.y - wide);
        context.bezierCurveTo(bend, row.y - wide, bend, middle - wide, edge, middle - wide);
        context.lineTo(end, middle - wide);
        context.lineTo(end, middle + wide);
        context.lineTo(edge, middle + wide);
        context.bezierCurveTo(bend, middle + wide, bend, row.y + wide, start, row.y + wide);
        context.closePath();
        context.fill();
        if (strong < 1) return;
        const amount = Math.max(1, Math.round(row.count / unit));
        const round = Math.max(5.5, amount * 0.7);
        for (let index = 0; index < amount; index++) {
          const part = ((time + (index / amount) * round + at * 0.77) % round) / CROSSING;
          if (part > 1) continue;
          const way = side < 0 ? part : 1 - part; // money always travels from the left to the right
          lights.push([curve(way, start, bend, bend, edge), curve(way, row.y, row.y, middle, middle)]);
        }
      });
    }
    context.beginPath();
    for (const [x, y] of lights) {
      context.moveTo(x + 3, y);
      context.arc(x, y, 3, 0, 7);
    }
    context.fillStyle = dark ? "#ffffff" : colors.ink;
    context.fill();
    context.strokeStyle = colors.surface;
    context.lineWidth = 1.2;
    context.stroke();

    const night = context.createRadialGradient(cx - radius * 0.3, cy - radius * 0.35, 0, cx, cy, radius);
    night.addColorStop(0, dark ? "#171826" : "#34354f");
    night.addColorStop(1, dark ? "#07070d" : "#1b1b2e");
    context.fillStyle = night;
    context.beginPath();
    context.arc(cx, cy, radius, 0, 7);
    context.fill();
    context.lineWidth = 2;
    context.strokeStyle = dark ? "#dfe8ff" : "#ffffff";
    context.stroke();
    return data.received.count + data.sent.count > 0;
  } });

  const choose = (row) => () => {
    chosen = row;
    scene.wake();
  };
  const level = (score) => BANDS[(bands.find((band) => score >= band.from) ?? bands.at(-1)).name];
  const name = (row) => {
    const words = [h("strong", h("b", row.account ?? "Other accounts")), h("span", moneyShort(row.money), h("small", `, ${plural(row.count, "transfer")}`))];
    if (row.score !== null && row.account) words[0].append(h("small", h("i", { vars: { "--key": `var(--${level(row.score).color})` } }), row.score.toFixed(0), h("span.sr-only", ` of 100, ${level(row.score).label.toLowerCase()} score`)));
    row.node = row.account ? h("a", { href: `#accounts/${encodeURIComponent(row.account)}`, onpointerenter: choose(row), onpointerleave: choose(null), onfocus: choose(row), onblur: choose(null) }, words) : h("div", words);
    return row.node;
  };
  const sides = SIDES.map(([key, side]) => h("div.passage-side", { class: side < 0 ? "left" : "right" },
    h("p.passage-total", h("strong", moneyShort(data[key].total)), h("span", `${key} in ${plural(data[key].count, "transfer")}`)), flows[key].map(name)));
  const node = h("div.passage", scene.canvas, sides[0], h("div.passage-core", h("strong", data.risk_score.toFixed(0)), h("span", BANDS[data.band].label), h("span.sr-only", " score, out of 100")), sides[1]);
  arrange();
  return { node, unit };
}
