/* Unusual payments as stars: from left to right by time, higher the larger the amount, bigger and brighter the more unusual.
   Below the horizon hang the numbers of each day. Every star is one payment. */
import { fill, h } from "../core/dom.js";
import { date, dateTime, money, moneyTick, number, parse, plural } from "../core/format.js";
import { calm, fade, FONT, isDark } from "../core/palette.js";
import { glide, stage } from "../core/stage.js";

const [HEAD, SKY, BAND, DEEP] = [62, 372, 30, 82];
const DAY = 86_400_000;

/** options: {points, days: {labels, count}, names, cutoff, period: [first, last], onpick(point)} */
export function paymentSky({ points, days, names, cutoff, period, onpick }) {
  const [first, last] = [new Date(period[0]).setHours(0, 0, 0, 0), new Date(period[1]).setHours(24, 0, 0, 0)];
  const [low, high] = [Math.floor(Math.log10(Math.max(1, Math.min(...points.map((item) => item.amount))))), Math.ceil(Math.log10(Math.max(10, ...points.map((item) => item.amount))))];
  const stars = points.map((item, index) => {
    const strong = Math.max(0, (item.score - cutoff) / Math.max(1, 100 - cutoff));
    const at = (parse(item.timestamp).getTime() - first) / (last - first);
    return { ...item, at, up: (Math.log10(Math.max(1, item.amount)) - low) / (high - low), size: 2 + 4.6 * strong ** 1.2, strong, seen: calm ? 1 : -at * 1.5 - (index % 7) * 0.04, lit: 1, x: 0, y: 0 };
  }).sort((a, b) => a.size - b.size);
  const most = Math.max(...days.count, 1);
  const hanging = days.count.map(() => (calm ? 1 : 0));
  let kind = "";
  let hover = null;
  let kept = null; // the soft light of a star, painted once for each theme

  function halo(color) {
    if (kept?.color === color) return kept.canvas;
    const canvas = h("canvas", { width: 64, height: 64 });
    const context = canvas.getContext("2d");
    const light = context.createRadialGradient(32, 32, 0, 32, 32, 32);
    light.addColorStop(0, fade(color, 0.75));
    light.addColorStop(0.3, fade(color, 0.26));
    light.addColorStop(1, fade(color, 0));
    context.fillStyle = light;
    context.fillRect(0, 0, 64, 64);
    kept = { color, canvas };
    return canvas;
  }

  const reading = h("p.land-reading", { role: "status" });
  function describe() {
    const wanted = kind ? stars.filter((item) => item.category === kind).length : stars.length;
    if (hover) fill(reading, h("strong", names[hover.category]), h("span", money(hover.amount, true)), h("span", dateTime(hover.timestamp)), h("span", `unusualness ${number(hover.score)} of 100`));
    else fill(reading, h("strong", plural(wanted, "star")), h("span", "Each one is a flagged payment. The larger it is, the more unusual. Select one to see why."));
  }

  const scene = stage({ className: "sky-canvas", rate: 40, label: `${plural(points.length, "flagged payment")} by time and amount. The list below holds the same payments.`, draw(context, { width, height, step, colors }) {
    const edge = -parseFloat(getComputedStyle(node).marginLeft) || 0;
    const [left, right] = [edge + 58, width - edge];
    const horizon = HEAD + SKY;
    const x = (at) => left + (right - left) * at;
    const y = (up) => horizon - 14 - up * (SKY - 34);
    const dark = isDark();
    let moving = false;

    // the sky ends at the horizon
    const air = context.createLinearGradient(0, 0, 0, horizon);
    air.addColorStop(0, fade(colors.color("sky-1"), 0));
    air.addColorStop(0.7, fade(colors.color("sky-2"), dark ? 0.34 : 0.42));
    air.addColorStop(1, fade(colors.color("sky-3"), dark ? 0.62 : 0.95));
    context.fillStyle = air;
    context.fillRect(0, 0, width, horizon);

    context.lineWidth = 1;
    context.font = `480 13.5px ${FONT}`;
    context.textBaseline = "middle";
    for (let power = low; power <= high; power++) {
      const line = Math.round(y((power - low) / (high - low))) + 0.5;
      context.strokeStyle = colors.hairline;
      context.beginPath();
      context.moveTo(left - 6, line);
      context.lineTo(right, line);
      context.stroke();
      context.fillStyle = colors.ink2;
      context.textAlign = "left";
      context.fillText(moneyTick(10 ** power), edge, line + 1);
    }

    // how many on each day, hanging below the horizon
    const wide = ((right - left) * DAY) / (last - first);
    const drop = horizon + BAND;
    context.fillStyle = colors.color("series-1");
    days.count.forEach((count, index) => {
      if (stars.length) moving = glide(hanging, index, 1, step, 3.4) || moving;
      context.fillRect(x((index * DAY) / (last - first)) + Math.min(3, wide * 0.12), drop, Math.max(1, wide - Math.min(6, wide * 0.24)), (count / most) * DEEP * hanging[index]);
    });
    context.strokeStyle = colors.ink;
    context.beginPath();
    context.moveTo(0, horizon + 0.5);
    context.lineTo(width, horizon + 0.5);
    context.stroke();
    context.fillStyle = colors.ink;
    context.textAlign = "center";
    const every = Math.max(1, Math.ceil(76 / wide));
    days.labels.forEach((label, index) => {
      const at = x(((index + 0.5) * DAY) / (last - first));
      if (index % every === 0 && at > left + 16 && at < right - 16) context.fillText(date(label, false), at, horizon + BAND / 2 + 2);
    });
    const peak = days.count.indexOf(most);
    context.textBaseline = "top";
    context.font = `640 13.5px ${FONT}`;
    context.fillText(`${most} in one day`, Math.max(left + 50, Math.min(right - 50, x(((peak + 0.5) * DAY) / (last - first)))), drop + DEEP + 5);

    if (hover) { // lines to the time and the amount of the chosen star
      context.strokeStyle = colors.ink;
      context.setLineDash([3, 4]);
      context.beginPath();
      context.moveTo(hover.x, hover.y);
      context.lineTo(hover.x, horizon);
      context.moveTo(hover.x, hover.y);
      context.lineTo(left - 6, hover.y);
      context.stroke();
      context.setLineDash([]);
    }
    const bright = colors.color("accent");
    const quiet = colors.color("neutral-mark");
    const light = halo(dark ? colors.beam : bright);
    for (const star of stars) {
      [star.x, star.y] = [x(star.at), y(star.up)];
      if (star.seen < 1) {
        star.seen = Math.min(1, star.seen + step * 1.5);
        moving = true;
      }
      moving = glide(star, "lit", !kind || star.category === kind ? 1 : 0, step, 7) || moving;
      if (star.seen <= 0) continue;
      const size = star.size * (star.seen < 1 ? star.seen * (2.4 - 1.4 * star.seen) : 1) * (star === hover ? 1.5 : 1);
      if (star.lit > 0.05) {
        const reach = size * (dark ? 5.4 : 4) * star.lit;
        context.globalAlpha = (dark ? 0.35 + 0.65 * star.strong : 0.3) * star.lit;
        context.drawImage(light, star.x - reach, star.y - reach, reach * 2, reach * 2);
      }
      context.globalAlpha = 0.45 + 0.55 * star.lit;
      context.fillStyle = star.lit > 0.5 ? bright : quiet;
      context.beginPath();
      context.arc(star.x, star.y, size, 0, 7);
      context.fill();
      if (star.lit > 0.5) { // a thin edge keeps stars that overlap apart
        context.strokeStyle = colors.surface;
        context.lineWidth = 1;
        context.stroke();
      }
    }
    context.globalAlpha = 1;
    if (hover) {
      context.strokeStyle = colors.ink;
      context.lineWidth = 1.5;
      context.beginPath();
      context.arc(hover.x, hover.y, hover.size * 1.5 + 6, 0, 7);
      context.stroke();
    }
    return moving;
  } });
  const find = (event) => {
    const box = scene.canvas.getBoundingClientRect();
    const [x, y] = [event.clientX - box.left, event.clientY - box.top];
    let best = null;
    let near = 15;
    for (const star of stars) {
      const away = Math.hypot(star.x - x, star.y - y) - (star.lit > 0.5 ? star.size : -3);
      if (away < near) [best, near] = [star, away];
    }
    return best;
  };
  const look = (star) => {
    if (star === hover) return;
    hover = star;
    scene.canvas.style.cursor = star ? "pointer" : "";
    describe();
    scene.wake();
  };
  scene.canvas.addEventListener("pointermove", (event) => look(find(event)));
  scene.canvas.addEventListener("pointerleave", () => look(null));
  scene.canvas.addEventListener("click", (event) => {
    const star = find(event);
    if (star) onpick(star);
  });
  const node = h("div.land", reading, scene.canvas);
  describe();
  return { node, choose(next) {
    kind = next;
    hover = null;
    describe();
    scene.wake();
  } };
}
