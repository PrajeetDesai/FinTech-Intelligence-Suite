/* The day on a dial of 24 hours, seen from above. Each hour is a column on the ring; a coin goes round as the sun, so every shadow points to the hour.
   The court itself is a rendered picture in two versions, in the light and in the shade. The second one is only shown where a shadow falls. */
import { fill, h } from "../core/dom.js";
import { number, percent, plural } from "../core/format.js";
import { icon } from "../core/icons.js";
import { calm, fade, FONT, isDark, mix } from "../core/palette.js";
import { glide, picture, stage } from "../core/stage.js";
import { button, segmented, table } from "../core/ui.js";

// The camera of the picture looks down at 38 degrees without perspective; 11.6 units span its width.
const FLAT = Math.sin((38 * Math.PI) / 180);
const TALL = Math.cos((38 * Math.PI) / 180);
const SPAN = 11.6;
const [RING, ORBIT, NEEDLE, REACH, COLUMN, HIGHEST] = [4.44, 6.1, 3.2, 1.14, 0.33, 2.35];
const FAR = 15; // the hour at the far side, so that the busy hours stand behind the empty ones and hide nothing
const turn = (hour) => ((hour + 0.5 - FAR) * Math.PI) / 12; // clockwise
const clock = (hour) => `${String(hour).padStart(2, "0")}:00`;
const span = (hour) => `${clock(hour)} to ${clock((hour + 1) % 24)}`;

const NAMES = { Mon: "Mondays", Tue: "Tuesdays", Wed: "Wednesdays", Thu: "Thursdays", Fri: "Fridays", Sat: "Saturdays", Sun: "Sundays" };

/** heat: {weekdays, count[day][hour], failure_rate[day][hour]} */
function read(heat) {
  const days = new Map(heat.weekdays.map((name, day) => [name, heat.count[day].map((count, hour) => ({ count, failed: Math.round(count * (heat.failure_rate[day][hour] ?? 0)) }))]));
  days.set("", Array.from({ length: 24 }, (_item, hour) => heat.weekdays.reduce((sum, name) => ({ count: sum.count + days.get(name)[hour].count, failed: sum.failed + days.get(name)[hour].failed }), { count: 0, failed: 0 })));
  return days;
}

export function dayDial(heat) {
  let days = read(heat);
  let day = "";
  let hours = days.get(day);
  let measure = "count";
  const busiest = () => hours.reduce((best, item, hour) => (item.count > hours[best].count ? hour : best), 0);
  const rate = (item) => (item.count ? item.failed / item.count : 0);
  const enough = (item) => item.count >= 20; // a rate from a handful of payments says little

  let hour = busiest();
  let hover = null;
  let playing = false;
  const view = { time: hour - 5, columns: hours.map(() => ({ whole: 0, failed: 0 })), age: 0 };

  function goals() {
    const top = Math.max(...hours.map((item) => (measure === "count" ? item.count : enough(item) ? rate(item) : 0)), 1e-9);
    return hours.map((item) => (measure === "count" ? { whole: (item.count / top) * HIGHEST, failed: (item.failed / top) * HIGHEST } : { whole: enough(item) ? (rate(item) / top) * HIGHEST : 0, failed: enough(item) ? (rate(item) / top) * HIGHEST : 0 }));
  }
  let wanted = goals();

  /* ------------------------------------------------------------ drawing */
  let place = { cx: 0, cy: 0, unit: 1 };
  const scene = stage({ className: "dial-canvas", label: "Payments of each hour as columns on a ring of 24 hours. The slider below the figures chooses an hour; the table lists every value.", draw(context, { width, height, step, colors }) {
    const beside = width > 1040; // the figures stand to the left of the court on a wide window, above it on a narrow one
    const unit = Math.min(beside ? width / 21.4 : width / 13.3, height / 9.5);
    const [cx, cy] = [beside ? width - 7.1 * unit : width / 2, 5 * unit + (height - 9.4 * unit) / 2];
    place = { cx, cy, unit };
    const dark = isDark();
    const lit = picture(`dial-${dark ? "night" : "day"}-lit.webp`, scene.wake);
    const shade = picture(`dial-${dark ? "night" : "day"}-shade.webp`, scene.wake);
    const coin = picture("coin-sun.webp", scene.wake);
    if (!lit || !shade) return false;

    view.age += step || 0.016;
    let moving = false;
    if (playing) {
      view.time += step * 1.55;
      if (Math.floor(((view.time % 24) + 24) % 24) !== hour) choose(Math.floor(((view.time % 24) + 24) % 24), true);
      moving = true;
    } else {
      let gap = (hour - view.time) % 24;
      if (gap > 12) gap -= 24;
      if (gap < -12) gap += 24;
      moving = glide(view, "time", view.time + gap, step, 4.2);
    }
    view.columns.forEach((column, at) => {
      if (!calm && view.age < 0.12 + at * 0.03) moving = true;
      else for (const key of ["whole", "failed"]) moving = glide(column, key, wanted[at][key], step, 6) || moving;
    });

    const point = (x, y, z = 0) => [cx + x * unit, cy - y * unit * FLAT - z * unit * TALL];
    const angle = turn(view.time);
    const away = [Math.sin(angle), Math.cos(angle)]; // the way the shadows fall
    const tallPicture = (SPAN * lit.height) / lit.width;
    const court = [cx - (SPAN / 2) * unit, cy - (tallPicture / 2) * unit, SPAN * unit, tallPicture * unit];
    context.drawImage(lit, ...court);

    // shadows of the columns and of the needle
    context.save();
    context.beginPath();
    const shadow = (x, y, half, length) => {
      const [dx, dy] = [away[0] * length, away[1] * length];
      const [sx, sy] = [-away[1] * half, away[0] * half];
      [[x + sx, y + sy], [x + sx + dx, y + sy + dy], [x - sx + dx, y - sy + dy], [x - sx, y - sy]].forEach(([px, py], at) => context[at ? "lineTo" : "moveTo"](...point(px, py)));
      context.closePath();
      const [ex, ey] = point(x + dx, y + dy);
      context.moveTo(ex + half * unit, ey);
      context.ellipse(ex, ey, half * unit, half * unit * FLAT, 0, 0, 7);
    };
    view.columns.forEach((column, at) => column.whole > 0.01 && shadow(RING * Math.sin(turn(at)), RING * Math.cos(turn(at)), COLUMN, column.whole * REACH));
    shadow(0, 0, 0.055, Math.min(NEEDLE * REACH, 2.9)); // it ends just before the hours, so that they stay readable
    context.clip();
    context.drawImage(shade, ...court);
    context.restore();

    // the chosen hour, and the hours painted on the floor
    const sector = (at, color) => {
      const [from, to] = [turn(at) - Math.PI / 24, turn(at) + Math.PI / 24];
      context.beginPath();
      for (let part = 0; part <= 8; part++) context.lineTo(...point(5 * Math.sin(from + ((to - from) * part) / 8), 5 * Math.cos(from + ((to - from) * part) / 8)));
      for (let part = 8; part >= 0; part--) context.lineTo(...point(3.88 * Math.sin(from + ((to - from) * part) / 8), 3.88 * Math.cos(from + ((to - from) * part) / 8)));
      context.fillStyle = color;
      context.fill();
    };
    if (hover !== null && hover !== hour) sector(hover, fade(colors.beam, 0.2));
    sector(hour, fade(colors.beam, 0.5));
    context.textAlign = "center";
    context.textBaseline = "middle";
    for (let at = 0; at < 24; at++) {
      const way = turn(at);
      context.save();
      context.translate(...point(3.34 * Math.sin(way), 3.34 * Math.cos(way)));
      context.scale(1, FLAT);
      context.rotate(Math.abs(way) > Math.PI / 2 ? way + Math.PI : way);
      context.font = `${at === hour ? 800 : 640} ${(at === hour ? 0.52 : 0.4) * unit}px ${FONT}`;
      context.fillStyle = at === hour ? colors.color(dark ? "beam" : "accent") : fade(dark ? "#f5ece2" : "#3a2620", at === hover ? 0.95 : 0.6);
      context.fillText(at, 0, 0);
      context.restore();
    }

    /* what stands on the court, far things first */
    const sun = [-away[0] * ORBIT, -away[1] * ORBIT];
    const light = [-away[0], -away[1]];
    const round = (deep, bright) => { // light on a round body: brightest where its side faces the coin
      const across = context.createLinearGradient(-COLUMN * unit, 0, COLUMN * unit, 0);
      for (let part = 0; part <= 6; part++) {
        const side = Math.PI + (Math.PI * part) / 6;
        across.addColorStop(part / 6, mix(deep, bright, 0.14 + 0.86 * Math.max(0, Math.cos(side) * light[0] + Math.sin(side) * light[1])));
      }
      return across;
    };
    const stoneTones = dark ? ["#4a4b57", "#efe2d2", "#d9cbbd"] : ["#a08e88", "#fffaf2", "#fffdf8"];
    const goldTones = ["#a85e10", "#ffd079", "#ffc964"];
    const redTones = dark ? ["#7d1f26", "#ff6a6a", "#f0575a"] : ["#8c1f20", "#f05a55", "#e04843"];
    const paint = { stone: [round(stoneTones[0], stoneTones[1]), stoneTones[2]], gold: [round(goldTones[0], goldTones[1]), goldTones[2]], red: [round(redTones[0], redTones[1]), redTones[2]] };
    const [rx, ry] = [COLUMN * unit, COLUMN * unit * FLAT];
    const drum = (low, high, [side, top]) => {
      context.beginPath();
      context.moveTo(-rx, -high);
      context.lineTo(-rx, -low);
      context.ellipse(0, -low, rx, ry, 0, Math.PI, 0, true);
      context.lineTo(rx, -high);
      context.fillStyle = side;
      context.fill();
      context.beginPath();
      context.ellipse(0, -high, rx, ry, 0, 0, 7);
      context.fillStyle = top;
      context.fill();
    };
    const things = view.columns.map((column, at) => ({ y: Math.cos(turn(at)) * RING, draw() {
      if (column.whole < 0.004) return;
      context.save();
      context.translate(...point(RING * Math.sin(turn(at)), RING * Math.cos(turn(at))));
      const [whole, failed] = [column.whole * unit * TALL, column.failed * unit * TALL];
      if (failed > 0.6) drum(0, failed, paint.red); // failures are the foot, on one level for every hour
      if (whole - failed > 0.4) drum(Math.max(0, failed), whole, at === hour ? paint.gold : at === hover ? [paint.gold[0], stoneTones[2]] : paint.stone);
      if (at === hour) {
        context.font = `720 ${Math.max(13, 0.3 * unit)}px ${FONT}`;
        context.lineWidth = 4;
        context.lineJoin = "round";
        context.strokeStyle = colors.surface;
        context.fillStyle = colors.ink;
        context.strokeText(clock(at), 0, -whole - ry - 0.26 * unit);
        context.fillText(clock(at), 0, -whole - ry - 0.26 * unit);
      }
      context.restore();
    } }));
    things.push({ y: 0, draw() { // the needle in the middle
      const [bx, by] = point(0, 0);
      const [, top] = point(0, 0, NEEDLE);
      context.beginPath();
      context.moveTo(bx - 0.13 * unit, by);
      context.quadraticCurveTo(bx, by + 0.12 * unit, bx + 0.13 * unit, by);
      context.lineTo(bx + 0.02 * unit, top);
      context.lineTo(bx - 0.02 * unit, top);
      const side = context.createLinearGradient(bx - 0.13 * unit, 0, bx + 0.13 * unit, 0);
      side.addColorStop(0, light[0] < 0 ? "#ffd98f" : "#8a4a14");
      side.addColorStop(1, light[0] < 0 ? "#8a4a14" : "#ffd98f");
      context.fillStyle = side;
      context.fill();
      context.beginPath();
      context.arc(bx, top - 0.05 * unit, 0.1 * unit, 0, 7);
      context.fillStyle = "#ffcf73";
      context.fill();
    } });
    things.push({ y: sun[1], draw() {
      const [sx, sy] = point(sun[0], sun[1], 0.62);
      const glow = context.createRadialGradient(sx, sy, 0, sx, sy, 2.5 * unit);
      glow.addColorStop(0, fade("#ffb84a", dark ? 0.6 : 0.55));
      glow.addColorStop(0.3, fade("#ff9a3d", dark ? 0.2 : 0.18));
      glow.addColorStop(1, fade("#ff9a3d", 0));
      context.fillStyle = glow;
      context.fillRect(sx - 2.5 * unit, sy - 2.5 * unit, 5 * unit, 5 * unit);
      if (coin) context.drawImage(coin, sx - 0.56 * unit, sy - 0.56 * unit, 1.12 * unit, 1.12 * unit);
    } });
    things.sort((a, b) => b.y - a.y).forEach((thing) => thing.draw());
    return moving;
  } });

  /* ------------------------------------------------------------ choosing an hour */
  const reading = h("p.dial-reading", { role: "status" });
  const slider = h("input", { type: "range", min: 0, max: 23, step: 1, value: hour, "aria-label": "Hour of the day", oninput: () => {
    stop();
    choose(Number(slider.value));
  } });
  function choose(next, quiet = false) {
    hour = next;
    slider.value = hour;
    const now = hours[hour];
    slider.setAttribute("aria-valuetext", `${span(hour)}, ${plural(now.count, "payment")}, ${percent(rate(now))} failed`);
    fill(reading, h("strong", span(hour)), h("span", `${plural(now.count, "payment")}${day ? ` on ${NAMES[day]}` : ""}, `, h("b", `${percent(rate(now))} failed`)));
    reading.setAttribute("aria-live", quiet ? "off" : "polite");
    if (!quiet) scene.wake();
  }
  function change() {
    wanted = goals();
    choose(hour);
    if (asTable) drawTable();
  }
  const play = h("button.btn", { type: "button", onclick: () => {
    playing = !playing;
    drawPlay();
    scene.wake();
  } });
  const drawPlay = () => fill(play, icon(playing ? "pause" : "play"), playing ? "Pause" : "Play the day");
  function stop() {
    if (!playing) return;
    playing = false;
    drawPlay();
  }

  const at = (event) => {
    const box = scene.canvas.getBoundingClientRect();
    const [x, y] = [(event.clientX - box.left - place.cx) / place.unit, (place.cy - (event.clientY - box.top)) / (place.unit * FLAT)];
    return Math.hypot(x, y) < 1 ? null : Math.floor((((Math.atan2(x, y) * 12) / Math.PI + FAR) % 24 + 24) % 24);
  };
  const near = (event) => { // on the court, or on a column that rises above it
    const box = scene.canvas.getBoundingClientRect();
    const [x, y] = [(event.clientX - box.left - place.cx) / place.unit, (event.clientY - box.top - place.cy) / place.unit];
    return Math.abs(x) < 6.7 && Math.hypot(x / 6.7, Math.max(0, y) / 4.4) < 1 && y > -4.9;
  };
  scene.canvas.addEventListener("pointerdown", (event) => {
    const next = at(event);
    if (next === null || !near(event)) return;
    scene.canvas.setPointerCapture(event.pointerId);
    stop();
    choose(next);
  });
  scene.canvas.addEventListener("pointermove", (event) => {
    const next = event.buttons || near(event) ? at(event) : null;
    scene.canvas.style.cursor = next === null ? "" : "pointer";
    if (event.buttons && scene.canvas.hasPointerCapture(event.pointerId) && next !== null && next !== hour) choose(next);
    if (next !== hover) {
      hover = next;
      scene.wake();
    }
  });
  scene.canvas.addEventListener("pointerleave", () => {
    hover = null;
    scene.wake();
  });

  /* ------------------------------------------------------------ the same values as a table */
  let asTable = false;
  const list = h("div.dial-table", { hidden: true });
  const drawTable = () => fill(list, table([{ label: "Hour", cell: (row) => span(row) }, { label: "Payments", align: "right", cell: (row) => number(hours[row].count) }, { label: "Failed", align: "right", cell: (row) => number(hours[row].failed) },
    { label: "Failure rate", align: "right", cell: (row) => (enough(hours[row]) ? percent(rate(hours[row])) : "Too few") }], hours.map((_item, index) => index), { caption: "Payments of each hour" }));
  const toggle = button("Show as table", { icon: "table", kind: "ghost", iconOnly: true, onclick: () => {
    asTable = !asTable;
    list.hidden = !asTable;
    scene.canvas.hidden = asTable;
    if (asTable) drawTable();
    toggle.setAttribute("aria-label", asTable ? "Show as dial" : "Show as table");
    toggle.title = asTable ? "Show as dial" : "Show as table";
  } });

  choose(hour);
  drawPlay();
  return {
    canvas: scene.canvas, list,
    /** Other data, for example after a filter: the columns move to their new heights. */
    update(next) {
      days = read(next);
      hours = days.get(day);
      change();
    },
    desk: h("div.dial-desk", reading, slider,
      h("div.row", play, segmented("Height of the columns", [["count", "Payments"], ["rate", "Failure rate"]], measure, (value) => {
        measure = value;
        change();
      }), toggle),
      h("div.scroll-x", segmented("Day of the week", [["", "Every day"], ...heat.weekdays.map((name) => [name, name])], "", (value) => {
        day = value;
        hours = days.get(day);
        change();
      }, true))),
  };
}
