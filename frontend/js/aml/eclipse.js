/* The alerts as rays around an eclipse. Each ray is one alert: its length is the score, its width the money, its colour the priority.
   Rays of the same pattern stand together. In the middle is the number that waits for a person. */
import { fill, h } from "../core/dom.js";
import { moneyShort, number, plural } from "../core/format.js";
import { calm, fade, isDark } from "../core/palette.js";
import { glide, stage } from "../core/stage.js";
import { BANDS } from "./graph.js";

const TURN = Math.PI * 2;
const GAP = 0.085; // between two patterns, in radians

/** options: {alerts, patterns: [{pattern, label, count}], waiting, statuses, onalert(alert), onpattern(pattern)} */
export function eclipse({ alerts, patterns, waiting, statuses, onalert, onpattern }) {
  const shown = patterns.filter((item) => item.count > 0);
  const each = (TURN - GAP * shown.length) / Math.max(1, alerts.length);
  const most = Math.max(...alerts.map((item) => item.amount), 1);
  let from = -Math.PI / 2 + GAP / 2; // two patterns meet at the top, so no name has to stand under the masthead
  const rays = [];
  const sectors = shown.map((item) => {
    const own = alerts.filter((alert) => alert.pattern === item.pattern).sort((a, b) => a.score - b.score);
    // the longest ray stands in the middle of its group, the others fall away to both sides
    const placed = [];
    own.forEach((alert, index) => (index % 2 ? placed.push(alert) : placed.unshift(alert)));
    if (own.length > 2) placed.push(...placed.splice(0, Math.floor(placed.length / 2)));
    const start = from;
    placed.forEach((alert, index) => rays.push({ alert, angle: start + (index + 0.5) * each, grown: 0, lift: 0, done: !["new", "in_review"].includes(alert.status) }));
    from += own.length * each + GAP;
    return { ...item, start, end: start + own.length * each, middle: start + (own.length * each) / 2, score: Math.max(...own.map((alert) => alert.score), 0) };
  });

  /* ------------------------------------------------------------ the middle */
  const middle = h("div.eclipse-core", { role: "status" });
  const say = (figure, text) => fill(middle, h("strong", figure), h("span", text));
  const rest = () => say(number(waiting), waiting === 1 ? "alert waits for a person" : "alerts wait for a person");
  rest();

  let hover = null; // a ray
  let focus = null; // a sector
  let place = { cx: 0, cy: 0, disc: 1, reach: 1 };
  let corona = null; // fine streaks of light, drawn once for each size and theme
  let age = 0;

  function streaks(size, disc, dark) {
    const key = `${size}|${disc}|${dark}`;
    if (corona?.key === key) return corona.canvas;
    const canvas = h("canvas", { width: size, height: size });
    const context = canvas.getContext("2d");
    context.translate(size / 2, size / 2);
    let seed = 41;
    const chance = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const glow = context.createRadialGradient(0, 0, disc * 0.96, 0, 0, size / 2);
    const tint = dark ? "#b9ccff" : "#ffffff";
    [[0, dark ? 0.62 : 0.95], [0.07, dark ? 0.3 : 0.7], [0.25, dark ? 0.11 : 0.36], [0.6, dark ? 0.03 : 0.1], [1, 0]].forEach(([at, alpha]) => glow.addColorStop(at, fade(tint, alpha)));
    context.fillStyle = glow;
    context.beginPath();
    context.arc(0, 0, size / 2, 0, 7);
    context.fill();
    for (let index = 0; index < 1100; index++) {
      const angle = chance() * TURN;
      const swell = 0.55 + 0.45 * Math.sin(angle * 2 + 0.7) ** 2 * (0.6 + 0.4 * Math.sin(angle * 5));
      const length = disc * (0.12 + chance() ** 2.2 * 1.5 * swell);
      context.save();
      context.rotate(angle);
      const light = context.createLinearGradient(disc, 0, disc + length, 0);
      light.addColorStop(0, fade(tint, (dark ? 0.16 : 0.4) * (0.4 + chance())));
      light.addColorStop(1, fade(tint, 0));
      context.fillStyle = light;
      context.beginPath();
      context.moveTo(disc * 0.98, -0.7);
      context.lineTo(disc + length, 0);
      context.lineTo(disc * 0.98, 0.7);
      context.fill();
      context.restore();
    }
    corona = { key, canvas };
    return canvas;
  }

  const scene = stage({ className: "eclipse-canvas", rate: 30, label: `${plural(alerts.length, "alert")} as rays around a disc, grouped by pattern. The buttons around it open the alerts of a pattern; the Alerts section lists every one.`, draw(context, { width, height, step, colors }) {
    const dark = isDark();
    const wide = width > 1040;
    const disc = Math.min(wide ? Math.min(height * 0.176, width * 0.12) : width * 0.25, 210);
    const reach = Math.min(wide ? height * 0.22 : width * 0.22, disc * 1.3);
    const [cx, cy] = [width / 2, wide ? height * 0.522 : height / 2];
    if (place.cx !== cx || place.cy !== cy || place.disc !== disc) {
      place = { cx, cy, disc, reach };
      layLabels();
    }
    age += step || 0.016;
    const size = Math.round(Math.min(disc * 5.2, height * 1.06, wide ? width : width * 1.3));
    const light = streaks(size, disc, dark);
    context.drawImage(light, cx - size / 2, cy - size / 2);

    // the ring that carries the patterns
    const rim = disc + reach + 13;
    for (const sector of sectors) {
      const on = focus === sector || hover?.alert.pattern === sector.pattern;
      context.beginPath();
      context.arc(cx, cy, rim, sector.start + 0.012, sector.end - 0.012);
      context.lineWidth = on ? 3.5 : 1.2;
      context.strokeStyle = on ? colors.ink : colors.rule;
      context.stroke();
      for (let at = sector.start; at <= sector.end + 0.001; at += each) {
        context.beginPath();
        context.moveTo(cx + Math.cos(at) * rim, cy + Math.sin(at) * rim);
        context.lineTo(cx + Math.cos(at) * (rim + 5), cy + Math.sin(at) * (rim + 5));
        context.lineWidth = 1;
        context.stroke();
      }
      if (!wide) continue;
      // a line from the group to its name, along the ring when the name had to move
      const to = Math.atan2(sector.y - cy, sector.x - cx);
      const turn = Math.atan2(Math.sin(to - sector.middle), Math.cos(to - sector.middle));
      context.beginPath();
      context.moveTo(cx + Math.cos(sector.middle) * (rim + 5), cy + Math.sin(sector.middle) * (rim + 5));
      context.arc(cx, cy, rim + 13, sector.middle, sector.middle + turn, turn < 0);
      context.lineTo(sector.x - Math.sign(sector.x - cx) * 2, sector.y);
      context.lineWidth = on ? 1.6 : 1;
      context.stroke();
    }

    let moving = false;
    rays.forEach((ray, index) => {
      if (!calm && age < 0.25 + index * 0.012) moving = true;
      else moving = glide(ray, "grown", 1, step, 5) || moving;
      const apart = focus ? ray.alert.pattern === focus.pattern : hover ? hover === ray : null;
      moving = glide(ray, "lift", apart === null ? 0 : apart ? 1 : -1, step, 11) || moving;
      const length = Math.max(4, reach * (ray.alert.score / 100)) * ray.grown;
      const half = (1.3 + 5.2 * Math.sqrt(ray.alert.amount / most)) * (1 + Math.max(0, ray.lift) * 0.35);
      const color = colors.color(BANDS[ray.alert.severity].color);
      const alpha = (ray.done ? 0.34 : 1) * (1 + Math.min(0, ray.lift) * 0.74);
      context.save();
      context.translate(cx, cy);
      context.rotate(ray.angle);
      const start = disc + 5;
      const wash = context.createLinearGradient(start, 0, start + length, 0);
      wash.addColorStop(0, fade(color, 0.95 * alpha));
      wash.addColorStop(1, fade(color, 0.42 * alpha));
      context.fillStyle = wash;
      context.beginPath();
      context.moveTo(start, -half);
      context.lineTo(start + length, -0.8);
      context.lineTo(start + length, 0.8);
      context.lineTo(start, half);
      context.fill();
      context.globalAlpha = alpha;
      context.fillStyle = color;
      context.beginPath();
      context.arc(start + length, 0, 2.6 + Math.max(0, ray.lift) * 1.8, 0, 7);
      context.fill();
      context.restore();
    });

    // the disc, its lit edge, and one bright point in the direction of the highest score
    const night = context.createRadialGradient(cx - disc * 0.3, cy - disc * 0.35, 0, cx, cy, disc);
    night.addColorStop(0, dark ? "#171826" : "#34354f");
    night.addColorStop(1, dark ? "#07070d" : "#1b1b2e");
    context.fillStyle = night;
    context.beginPath();
    context.arc(cx, cy, disc, 0, 7);
    context.fill();
    context.lineWidth = 2;
    context.strokeStyle = dark ? "#dfe8ff" : "#ffffff";
    context.stroke();
    const top = rays.reduce((best, ray) => (!best || ray.alert.score > best.alert.score ? ray : best), null);
    if (top) {
      const [px, py] = [cx + Math.cos(top.angle) * disc, cy + Math.sin(top.angle) * disc];
      const wide = disc * 0.5;
      const shine = context.createRadialGradient(px, py, 0, px, py, wide);
      [[0, 1], [0.05, 0.95], [0.12, 0.42], [0.3, 0.13], [0.6, 0.035], [1, 0]].forEach(([at, alpha]) => shine.addColorStop(at, `rgb(255 255 255 / ${alpha})`));
      context.fillStyle = shine;
      context.fillRect(px - wide, py - wide, wide * 2, wide * 2);
    }
    return moving;
  } });

  /* ------------------------------------------------------------ the patterns around it */
  const labels = h("div.eclipse-labels", sectors.map((sector) => {
    sector.node = h("button", { type: "button", onclick: () => onpattern(sector.pattern), onpointerenter: () => look(sector), onpointerleave: () => look(null), onfocus: () => look(sector), onblur: () => look(null) },
      h("strong", sector.label), h("span", plural(sector.count, "alert")));
    return sector.node;
  }));
  function look(sector) {
    focus = sector;
    if (sector) say(number(sector.count), sector.label.toLowerCase());
    else rest();
    scene.wake();
  }
  /** Names stand beside the ring, each at the height of its group. Where two would meet, or other words are in the way, they move up or down. */
  function layLabels() {
    const box = scene.canvas.getBoundingClientRect();
    const words = [...document.querySelectorAll(".horizon .where, .horizon .foreground > *, .eclipse-left, .eclipse-right")].map((node) => node.getBoundingClientRect());
    const away = place.disc + place.reach + 36;
    for (const side of [-1, 1]) {
      const own = sectors.filter((sector) => Math.cos(sector.middle) < 0 === side < 0).sort((a, b) => Math.sin(a.middle) - Math.sin(b.middle));
      for (const sector of own) [sector.wide, sector.tall] = [sector.node.offsetWidth, sector.node.offsetHeight];
      const begin = (sector, y) => Math.sqrt(Math.max(0, away ** 2 - Math.max(0, Math.abs(y - place.cy) - sector.tall / 2) ** 2));
      const blocked = (sector, y) => {
        const near = place.cx + side * begin(sector, y);
        const [left, right] = side < 0 ? [near - sector.wide, near] : [near, near + sector.wide];
        return words.some((rect) => right > rect.left - box.left - 12 && left < rect.right - box.left + 12 && y + sector.tall / 2 > rect.top - box.top - 6 && y - sector.tall / 2 < rect.bottom - box.top + 6);
      };
      const room = (one, other) => (one.tall + other.tall) / 2;
      let above = null;
      for (const sector of own) { // downwards from the top
        const height = Math.sin(sector.middle);
        sector.y = Math.max(place.cy + height * away + (height > 0.45 ? 0.5 : height < -0.45 ? -0.5 : 0) * sector.tall, 68 + sector.tall / 2, above ? above.y + room(above, sector) : 0);
        for (let tries = 0; tries < 120 && blocked(sector, sector.y); tries++) sector.y += 4;
        above = sector;
      }
      let below = null;
      for (const sector of [...own].reverse()) { // and back up from the foot
        const limit = below ? below.y - room(sector, below) : box.height - 8 - sector.tall / 2;
        if (sector.y > limit) sector.y = limit;
        for (let tries = 0; tries < 120 && blocked(sector, sector.y); tries++) sector.y -= 4;
        below = sector;
      }
      for (const sector of own) {
        sector.x = place.cx + side * begin(sector, sector.y);
        sector.node.style.setProperty("--x", `${sector.x.toFixed(1)}px`);
        sector.node.style.setProperty("--y", `${sector.y.toFixed(1)}px`);
        sector.node.style.setProperty("--shift-x", side < 0 ? "-100%" : "0%");
        sector.node.classList.toggle("left", side < 0);
      }
    }
    middle.style.setProperty("--x", `${place.cx}px`);
    middle.style.setProperty("--y", `${place.cy}px`);
    middle.style.setProperty("--disc", `${place.disc}px`);
  }

  /* ------------------------------------------------------------ one ray under the pointer */
  const tip = h("div.tip", { hidden: true });
  function find(event) {
    const box = scene.canvas.getBoundingClientRect();
    const [x, y] = [event.clientX - box.left - place.cx, event.clientY - box.top - place.cy];
    const far = Math.hypot(x, y);
    if (far < place.disc || far > place.disc + place.reach + 12) return null;
    const angle = Math.atan2(y, x);
    const apart = (ray) => Math.abs(Math.atan2(Math.sin(angle - ray.angle), Math.cos(angle - ray.angle)));
    const best = rays.reduce((near, ray) => (!near || apart(ray) < apart(near) ? ray : near), null);
    return best && apart(best) < each * 0.62 ? best : null;
  }
  function point(event) {
    const next = find(event);
    scene.canvas.style.cursor = next ? "pointer" : "";
    if (next !== hover) {
      hover = next;
      if (next) {
        const { alert } = next;
        fill(tip, h("b", alert.title), h("div", `${alert.code}, ${alert.pattern_label.toLowerCase()}`), h("div", `${BANDS[alert.severity].label}, score ${alert.score.toFixed(0)} of 100`), h("div", `${moneyShort(alert.amount)}, ${statuses[alert.status].toLowerCase()}`));
        say(alert.score.toFixed(0), "score of this alert");
      } else rest();
      scene.wake();
    }
    tip.hidden = !next;
    if (!next) return;
    tip.style.left = `${Math.min(event.clientX + 16, innerWidth - tip.offsetWidth - 10)}px`;
    tip.style.top = `${event.clientY + 20 + tip.offsetHeight > innerHeight ? event.clientY - tip.offsetHeight - 12 : event.clientY + 20}px`;
  }
  document.fonts.ready.then(() => { // the names are as wide as their letters
    place.disc = 0;
    scene.wake();
  });
  scene.canvas.addEventListener("pointermove", point);
  scene.canvas.addEventListener("pointerleave", () => {
    tip.hidden = true;
    if (!hover) return;
    hover = null;
    rest();
    scene.wake();
  });
  scene.canvas.addEventListener("click", (event) => {
    const ray = find(event);
    if (ray) onalert(ray.alert);
  });
  return h("div.eclipse", scene.canvas, middle, labels, tip);
}
