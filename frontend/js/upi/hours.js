/* Volume: the days stand above the horizon, and the 24 hours of each day hang below it as discs. The larger a disc, the more payments. */
import { fill, h } from "../core/dom.js";
import { timeLabels } from "../core/charts.js";
import { number, plural, tick, weekdayDate } from "../core/format.js";
import { calm, fade, isDark } from "../core/palette.js";
import { glide, stage } from "../core/stage.js";
import { dates, marks, words } from "./ridge.js";

const [HEAD, AXIS, FOOT] = [40, 42, 34]; // heights: room for the words, the dates on the horizon, the weekdays at the foot
const WEEKDAYS = "SMTWTFS";
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
const largest = (list) => list.reduce((best, value, index, all) => (value > all[best] ? index : best), 0);
const top = (list, start) => list.reduce((most, value) => Math.max(most, value ?? 0), start);

/** update({daily, hourly}) gives it data, each part with {labels, count, low, high, flag}. onpick(day) follows a click or the Enter key. */
export function hourField(onpick) {
  let data = null;
  let cells = []; // the day and the hour of every disc
  let find = new Map(); // the other way round
  let most = { day: 1, hour: 1 };
  let look = { day: 0, hour: null }; // what the line of words describes; without an hour it is the whole day
  let rest = look;
  let picked = 0;
  let from = Infinity; // the first day drawn when there are more than fit
  let said = "";
  const place = { left: 0, cell: 1, fit: 0, top: 0, row: 1 };
  const view = { age: 0, hours: [], days: [], low: [], high: [] };

  const reading = h("p.land-reading");
  const mover = h("input", { type: "range", min: 0, step: 1, "aria-label": "Part of the period shown", oninput: () => {
    from = Number(mover.value);
    scene.wake();
  } });
  const move = h("label.hours-move", { hidden: true }, h("span.quiet.small", "Move the light to see another part of the period."), mover);

  function words_({ day, hour }) {
    const [part, index] = hour === null ? [data.daily, day] : [data.hourly, find.get(day * 24 + hour)];
    const when = weekdayDate(data.daily.labels[day]) + (hour === null ? "" : `, ${hour}:00 to ${hour + 1}:00`);
    if (index === undefined) return [when, "outside the period"];
    return [when, plural(part.count[index], "payment"), `expected ${number(part.low[index])} to ${number(part.high[index])}`, part.flag[index] ? "outside the expected range" : ""];
  }
  function choose(next) {
    if (next.day === look.day && next.hour === look.hour) return;
    look = next;
    const at = find.get(look.day * 24 + (look.hour ?? 0)) ?? 0;
    scene.canvas.setAttribute("aria-valuenow", at + 1);
    scene.canvas.setAttribute("aria-valuetext", words_(look).filter(Boolean).join(", "));
    scene.wake();
  }

  const scene = stage({ className: "hours-canvas", focusable: true, rate: 45, draw(context, { width, height, step, colors }) {
    const small = width < 700;
    const [row, tower] = small ? [15, 118] : [21, 190];
    const tall = HEAD + tower + AXIS + 24 * row + FOOT;
    if (Math.abs(height - tall) > 2) {
      node.style.setProperty("--tall", `${tall}px`);
      return true;
    }
    const { daily, hourly } = data;
    const edge = -parseFloat(getComputedStyle(node).marginLeft) || 0;
    const [left, right] = [Math.max(edge, 48), width - Math.max(edge, 12)];
    const count = daily.labels.length;
    const fit = Math.min(count, Math.max(7, Math.floor((right - left) / (small ? 12.5 : 15))));
    from = clamp(from, 0, count - fit);
    if (fit !== place.fit) {
      move.hidden = fit === count;
      mover.max = count - fit;
      mover.value = from;
    }
    const cell = (right - left) / fit;
    const [horizon, first] = [HEAD + tower, HEAD + tower + AXIS];
    Object.assign(place, { left, cell, fit, top: first, row });
    const x = (day) => left + (day - from + 0.5) * cell;
    const middle = (hour) => first + (hour + 0.5) * row;
    const up = (value) => horizon - (value / most.day) * tower;
    const seen = (day) => day >= from && day < from + fit;
    const last = from + fit - 1;
    const [color, alarm, dark] = [colors.color("series-1"), colors.color("critical"), isDark()];

    view.age = calm ? 9 : view.age + (step || 0.016);
    let moving = false;
    hourly.count.forEach((value, index) => { moving = glide(view.hours, index, value, step, 6) || moving; });
    for (const [key, list] of [["days", daily.count], ["low", daily.low], ["high", daily.high]]) list.forEach((value, index) => { moving = glide(view[key], index, value, step, 6) || moving; });

    // the day that is read, and the seven days that the chart below shows
    if (seen(look.day)) {
      context.fillStyle = fade(colors.ink, dark ? 0.1 : 0.07);
      context.fillRect(x(look.day) - cell / 2, HEAD - 4, cell, height - HEAD - FOOT + 8);
    }
    const week = clamp(picked - 3, 0, Math.max(0, count - 7));
    const [start, end] = [Math.max(from, week), Math.min(last, week + 6)];
    if (end >= start) {
      context.fillStyle = colors.color("accent-fill");
      context.fillRect(x(start) - cell / 2 + 1, height - 5, (end - start + 1) * cell - 2, 4);
    }

    // scales
    context.lineWidth = 1;
    context.strokeStyle = colors.hairline;
    context.beginPath();
    const levels = marks(most.day, 2);
    for (const value of levels) {
      context.moveTo(left, Math.round(up(value)) + 0.5);
      context.lineTo(right, Math.round(up(value)) + 0.5);
    }
    for (const hour of [6, 12, 18, 24]) {
      context.moveTo(left, first + hour * row + 0.5);
      context.lineTo(right, first + hour * row + 0.5);
    }
    context.stroke();
    levels.forEach((value) => words(context, tick(value), left - 12, up(value) + 4.5, { color: colors.ink2, halo: colors.surface, align: "right" }));
    for (let hour = 0; hour < 24; hour += 3) {
      if (look.hour !== null && Math.abs(hour - look.hour) < 2) continue;
      words(context, `${hour}:00`, left - 12, middle(hour) + 4.5, { color: colors.ink2, halo: colors.surface, align: "right" });
    }
    if (look.hour !== null) words(context, `${look.hour}:00`, left - 12, middle(look.hour) + 4.5, { color: colors.ink, halo: colors.surface, align: "right", weight: 700 });

    // the days: a stem with a disc, in front of the range that was expected
    context.beginPath();
    context.moveTo(left, up(view.high[from]));
    for (let day = from; day <= last; day++) context.lineTo(x(day), up(view.high[day]));
    context.lineTo(right, up(view.high[last]));
    context.lineTo(right, up(view.low[last]));
    for (let day = last; day >= from; day--) context.lineTo(x(day), up(view.low[day]));
    context.lineTo(left, up(view.low[from]));
    context.closePath();
    context.fillStyle = fade(color, dark ? 0.34 : 0.24);
    context.fill();
    const knob = clamp(cell * 0.21, 3, 6.5);
    for (const flagged of [false, true]) {
      context.beginPath();
      for (let day = from; day <= last; day++) {
        if (Boolean(daily.flag[day]) !== flagged) continue;
        context.rect(x(day) - 1, up(view.days[day]), 2, horizon - up(view.days[day]));
        context.moveTo(x(day) + knob, up(view.days[day]));
        context.arc(x(day), up(view.days[day]), knob, 0, 7);
      }
      context.fillStyle = flagged ? alarm : color;
      context.fill();
    }

    // the hours: one disc each
    const widest = Math.min(cell * 0.5, row * 0.64);
    const size = (value) => widest * Math.sqrt(Math.max(0, value) / most.hour);
    const rings = [];
    for (const flagged of [false, true]) {
      context.beginPath();
      cells.forEach(({ day, hour }, index) => {
        if (!seen(day) || Boolean(hourly.flag[index]) !== flagged) return;
        const part = clamp((view.age - 0.2 - ((day - from) / fit) * 0.7 - hour * 0.014) / 0.5, 0, 1);
        if (part < 1) moving = true;
        const radius = size(view.hours[index]) * part * (2 - part);
        if (flagged) rings.push([x(day), middle(hour), Math.max(radius + 2.6, size(hourly.low[index]))]);
        if (radius < 0.25) return;
        context.moveTo(x(day) + radius, middle(hour));
        context.arc(x(day), middle(hour), radius, 0, 7);
      });
      context.fillStyle = flagged ? alarm : fade(color, dark ? 0.92 : 0.86);
      context.fill();
    }
    context.strokeStyle = colors.ink;
    context.lineWidth = 1.3;
    context.beginPath();
    for (let day = from; day <= last; day++) if (daily.flag[day]) rings.push([x(day), up(view.days[day]), knob + 2.6]);
    for (const [cx, cy, radius] of rings) {
      context.moveTo(cx + radius, cy);
      context.arc(cx, cy, radius, 0, 7);
    }
    context.stroke();

    // for the hour that is read, two circles show the smallest and the largest size that was expected
    const at = look.hour === null ? undefined : find.get(look.day * 24 + look.hour);
    if (at !== undefined && seen(look.day)) {
      context.setLineDash([3, 2.4]);
      context.beginPath();
      for (const value of [hourly.low[at], hourly.high[at]]) {
        const radius = Math.max(1.5, size(value));
        context.moveTo(x(look.day) + radius, middle(look.hour));
        context.arc(x(look.day), middle(look.hour), radius, 0, 7);
      }
      context.stroke();
      context.setLineDash([]);
    }

    context.fillStyle = colors.ink;
    context.fillRect(left, horizon, right - left, 1.4);
    dates(context, { labels: daily.labels.slice(from, last + 1), when: timeLabels("day"), x: (index) => x(from + index), y: horizon + AXIS / 2 + 1, from: left - 20, to: width, color: colors.ink });
    for (let day = from; day <= last; day++) {
      const weekday = new Date(daily.labels[day]).getDay();
      const free = weekday === 0 || weekday === 6;
      if (cell >= 15.5) words(context, WEEKDAYS[weekday], x(day), first + 24 * row + 19, { color: free ? colors.ink : colors.ink2, halo: colors.surface, align: "center", weight: free ? 720 : 440 });
      else if (free) {
        context.fillStyle = colors.ink;
        context.fillRect(x(day) - cell / 2, first + 24 * row + 9, cell, 3);
      }
    }
    const text = words_(look);
    if (said !== text.join()) {
      said = text.join();
      fill(reading, text.filter(Boolean).map((part, index) => h(index ? "span" : "strong", part)));
    }
    return moving;
  } });

  const { canvas } = scene;
  canvas.removeAttribute("aria-hidden");
  canvas.setAttribute("role", "slider");
  canvas.setAttribute("aria-label", "Hour of the period. Up and down move by an hour, left and right by a day, Enter shows the week.");
  canvas.setAttribute("aria-valuemin", 1);
  canvas.addEventListener("pointermove", (event) => {
    if (!place.fit) return;
    const box = canvas.getBoundingClientRect();
    const down = event.clientY - box.top - place.top;
    choose({ day: from + clamp(Math.floor((event.clientX - box.left - place.left) / place.cell), 0, place.fit - 1), hour: down < -4 ? null : clamp(Math.floor(down / place.row), 0, 23) });
  });
  canvas.addEventListener("pointerleave", () => document.activeElement !== canvas && choose(rest));
  canvas.addEventListener("blur", () => choose(rest));
  function pick() {
    picked = look.day;
    scene.wake();
    onpick(picked);
  }
  canvas.addEventListener("click", pick);
  canvas.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      pick();
      return;
    }
    const by = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: -24, ArrowRight: 24, PageUp: -168, PageDown: 168, Home: -1e6, End: 1e6 }[event.key];
    if (!by) return;
    event.preventDefault();
    const at = find.get(look.day * 24 + (look.hour ?? 12)) ?? 0;
    const next = Math.abs(by) === 24 && !cells[at + by] ? at : clamp(at + by, 0, cells.length - 1);
    const { day, hour } = cells[next];
    if (day < from) from = day;
    else if (day >= from + place.fit) from = day - place.fit + 1;
    mover.value = from;
    choose({ day, hour });
  });

  const node = h("div.land", reading, canvas, move);
  return {
    node,
    get picked() {
      return picked;
    },
    update(next) {
      data = next;
      const { daily, hourly } = data;
      most = { day: top([...daily.count, ...daily.high], 1) * 1.04, hour: top(hourly.count, 1) };
      const days = new Map(daily.labels.map((label, index) => [label.slice(0, 10), index]));
      cells = hourly.labels.map((label) => ({ day: days.get(label.slice(0, 10)) ?? 0, hour: Number(label.slice(11, 13)) }));
      find = new Map(cells.map(({ day, hour }, index) => [day * 24 + hour, index]));
      if (view.hours.length !== hourly.count.length || view.days.length !== daily.count.length) { // another period starts anew, the same one moves to its new values
        Object.assign(view, { age: 0, hours: [...hourly.count], days: daily.count.map((value) => (calm ? value : 0)), low: [...daily.low], high: [...daily.high] });
        from = Infinity;
        place.fit = 0;
        picked = cells[largest(hourly.count)].day;
      }
      rest = cells[largest(hourly.count)];
      look = { day: -1, hour: null };
      canvas.setAttribute("aria-valuemax", cells.length);
      choose(rest);
    },
  };
}
